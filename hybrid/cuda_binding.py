"""Optional fixed-shape ORT sessions. No model files are rewritten."""
import ctypes
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
import threading

import numpy as np


def _stft(model):
    """Replace the known real one-sided RMVPE STFT with its windowed DFT basis."""
    import onnx
    graph = model.graph
    nodes = [(i, n) for i, n in enumerate(graph.node) if n.op_type == "STFT"]
    if len(nodes) != 1:
        return False
    i, node = nodes[0]
    if (node.name != "/rmvpe/mel_extractor/STFT" or len(node.input) != 4
            or node.domain or any(a.name != "onesided" or a.i != 1 for a in node.attribute)):
        return False
    tensors = {t.name: t for t in graph.initializer}
    if not all(k in tensors for k in node.input[1:]):
        return False
    hop, window, length = (onnx.numpy_helper.to_array(tensors[k]) for k in node.input[1:])
    if (hop.shape or length.shape or int(hop) != 160 or int(length) != 1024
            or window.shape != (1024,) or window.dtype != np.float32):
        return False
    angle = (-2 * np.pi / 1024) * np.outer(np.arange(513), np.arange(1024))
    weights = (np.stack((np.cos(angle), np.sin(angle)), axis=1) * window).astype(np.float32)
    prefix = "vc_dft_"
    if any(k.startswith(prefix) for n in graph.node for k in n.output) or any(
            k.startswith(prefix) for k in tensors):
        return False
    for name, value in (("bank", weights.reshape(1026, 1, 1024)),
                        ("pre", np.array([1, 1, -1], np.int64)),
                        ("post", np.array([1, -1, 513, 2], np.int64))):
        graph.initializer.append(onnx.numpy_helper.from_array(value, prefix + name))
    op = onnx.helper.make_node
    parts = [
        op("Reshape", [node.input[0], prefix+"pre"], [prefix+"wave"]),
        op("Conv", [prefix+"wave", prefix+"bank"], [prefix+"coeff"], strides=[160]),
        op("Transpose", [prefix+"coeff"], [prefix+"time"], perm=[0, 2, 1]),
        op("Reshape", [prefix+"time", prefix+"post"], list(node.output)),
    ]
    del graph.node[i]
    for part in reversed(parts):
        graph.node.insert(i, part)
    return True


def specialize(path, name, frames, shapes, graph):
    import onnx
    model = onnx.load(str(path), load_external_data=False)
    if any(t.external_data for t in model.graph.initializer):
        raise ValueError("External graph data")
    shapes = shapes(name, frames, {x.name for x in model.graph.input})
    for x in model.graph.input:
        dims = x.type.tensor_type.shape.dim
        if len(dims) != len(shapes[x.name]):
            raise ValueError("Invalid input rank")
        for dim, length in zip(dims, shapes[x.name]):
            if dim.HasField("dim_value") and dim.dim_value > 0 and dim.dim_value != length:
                raise ValueError("Incompatible input shape")
            dim.dim_value = length
    rewritten = name == "f0" and graph and _stft(model)
    return model.SerializeToString(), rewritten


def cuda_runtime():
    # Use the runtime already loaded in this process, never search user directories.
    if os.name != "nt":
        return None
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetModuleHandleW.restype = ctypes.c_void_p
    for version in (13, 12):
        name = f"cudart64_{version}.dll"
        handle = kernel.GetModuleHandleW(name)
        if handle:
            dll = ctypes.CDLL(name, handle=handle)
            dll.cudaGetDevice.argtypes = [ctypes.POINTER(ctypes.c_int)]
            dll.cudaSetDevice.argtypes = [ctypes.c_int]
            return dll
    return None


@contextmanager
def cuda_device(dll, device_id):
    """Select on the actual execution thread, including CUDA graph owners."""
    if dll is None:
        # ORT handles its own provider and tensor IDs. Raw copies stay disabled.
        yield
        return
    previous = ctypes.c_int()
    if dll.cudaGetDevice(ctypes.byref(previous)):
        raise RuntimeError("Could not query CUDA device")
    change = previous.value != device_id
    if change and dll.cudaSetDevice(device_id):
        raise RuntimeError(f"Could not select CUDA device {device_id}")
    try:
        yield
    finally:
        if change and dll.cudaSetDevice(previous.value):
            raise RuntimeError("Could not restore CUDA device")


def _copy_device(dll):
    copy = dll.cudaMemcpy2D
    copy.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                     ctypes.c_size_t, ctypes.c_size_t, ctypes.c_int]
    synchronize = dll.cudaStreamSynchronize
    synchronize.argtypes = [ctypes.c_void_p]

    def transfer(dst, stride, src, pitch, width, height):
        # D2D can return before completion. ORT may run on a different
        # stream, and the next lane can overwrite the source on unlock.
        return copy(dst, stride, src, pitch, width, height, 3) or synchronize(None)

    return transfer


class Features:
    """Each stream owns its feature tensor, including when both graphs are shared."""
    dtype = np.dtype(np.float32)

    def __init__(self, frames, device_id=0):
        import onnxruntime as ort
        self.device_id = device_id
        self.shape = (1, frames // 480 + 8, 768)
        with cuda_device(cuda_runtime(), device_id):
            self.tensor = ort.OrtValue.ortvalue_from_shape_and_type(list(self.shape), np.float32, "cuda", device_id)

    def matches(self, n, device_id):
        return (self.device_id == device_id and self.shape == (1, n, 768) and self.tensor.shape() == list(self.shape)
                and self.tensor.data_type() == "tensor(float)" and self.tensor.device_name().lower() == "cuda")


class _GraphOwners:
    """Keep at most one idle capture thread per stage and CUDA device."""

    def __init__(self):
        self.idle = {}
        self.lock = threading.Lock()

    def take(self, key):
        with self.lock:
            owner = self.idle.pop(key, None)
        return owner or ThreadPoolExecutor(1, thread_name_prefix="graph-" + key[0])

    def release(self, key, owner):
        # Repeated CUDA initialization on new threads can leave driver handles
        # behind. Only recycle the thread, never the session or its buffers.
        with self.lock:
            if key not in self.idle:
                self.idle[key] = owner
                return
        owner.shutdown(wait=False)


_owners = _GraphOwners()


class Bound:
    """A captured graph borrows fixed addresses. Never overlap writes or rebind it."""

    def __init__(self, session, output, graph, name, frames, stream, device_id=0):
        self.session, self.output, self.graph = session, output, graph
        self.device_id = device_id
        self.cuda = cuda_runtime()
        self.lock = threading.Lock()
        # ORT keeps CUDA graph capture state per host thread. Dispatch all
        # runs of this session (including warmup) to one stable owner. Stages
        # have different owners so lanes can still pipeline across stages.
        self._owners = _owners
        self.name = name
        self.owner = self._owners.take((name, device_id)) if graph else None
        self.binding = session.io_binding()
        self.stream = stream
        self.inputs = {}
        self.half = any(p.name == "feats" and p.type == "tensor(float16)" for p in session.get_inputs())
        self.copy = _copy_device(self.cuda) if self.cuda and not self.half and name in ("vec", "rvc") else None
        self.n = frames // 480 + 8
        self.result = None

    def _bind(self, feed):
        import onnxruntime as ort
        for key, x in feed.items():
            shape = list(x.shape)
            tensor = ort.OrtValue.ortvalue_from_shape_and_type(shape, x.dtype.type, "cuda", self.device_id)
            self.inputs[key] = tensor
            self.binding.bind_ortvalue_input(key, tensor)
        sizes = {"vec": [1, self.n // 2 + 7, 768], "rvc": [self.n * 480], "f0": [1, self.n]}
        port = next(x for x in self.session.get_outputs() if x.name == self.output)
        dtype = {"tensor(float)": np.float32, "tensor(float16)": np.float16}[port.type]
        self.result = ort.OrtValue.ortvalue_from_shape_and_type(sizes[self.name], dtype, "cuda", self.device_id)
        self.binding.bind_ortvalue_output(self.output, self.result)

    def _upload(self, key, x):
        dest = self.inputs[key]
        if list(x.shape) != dest.shape():
            raise ValueError("Captured input shape changed")
        if isinstance(x, Features):
            if (key != "feats" or not self.copy or not x.matches(self.n, self.device_id)
                    or dest.data_type() != "tensor(float)"):
                raise ValueError("Incompatible CUDA features")
            size = self.n * 768 * 4
            if self.copy(dest.data_ptr(), size, x.tensor.data_ptr(), size, size, 1):
                raise RuntimeError("CUDA feature transfer failed")
        else:
            expected = {np.dtype(np.int64): "tensor(int64)", np.dtype(np.float32): "tensor(float)",
                        np.dtype(np.float16): "tensor(float16)"}
            if expected.get(x.dtype) != dest.data_type():
                raise ValueError("Captured input dtype changed")
            dest.update_inplace(np.ascontiguousarray(x))

    def __call__(self, feed, features=None):
        if self.owner:
            return self.owner.submit(self._execute, feed, features).result()
        return self._execute(feed, features)

    def _execute(self, feed, features):
        if self.half:
            feed = {**feed, "feats": feed["feats"].astype(np.float16)}
        with self.lock, cuda_device(self.cuda, self.device_id):
            if not self.inputs:
                self._bind(feed)
            if feed.keys() != self.inputs.keys():
                raise ValueError("Captured input names changed")
            for key, x in feed.items():
                self._upload(key, x)
            self.binding.synchronize_inputs()
            self.session.run_with_iobinding(self.binding)
            self.binding.synchronize_outputs()
            if features is None:
                return self.result.numpy()
            # Duplicate each of the last N/2 20 ms rows into two 10 ms rows on GPU.
            if (not self.copy or self.name != "vec" or self.result.data_type() != "tensor(float)"
                    or self.result.shape() != [1, self.n // 2 + 7, 768]
                    or not features.matches(self.n, self.device_id)):
                raise ValueError("Unexpected ContentVec output")
            width = 768 * 4
            src = self.result.data_ptr() + 7 * width
            for offset in (0, width):
                if self.copy(features.tensor.data_ptr() + offset, 2 * width, src, width, width, self.n // 2):
                    raise RuntimeError("CUDA feature expansion failed")
            return features

    def __del__(self):
        self.binding = self.result = self.session = None
        if getattr(self, "owner", None):
            self._owners.release((self.name, self.device_id), self.owner)
            self.owner = None
