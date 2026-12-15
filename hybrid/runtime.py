"""Single-stream ONNX sessions for fixed-size, 48 kHz RVC blocks."""

import os
import re
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import numpy as np


PROFILES = {
    "cpu": ("CPU", "CPU", "CPU"),
    "cpu-compact": ("ORT", "ORT", "CPU"),
    "ort": ("ORT", "ORT", "ORT"),
    "cuda": ("CPU", "CPU", "CUDA"),
    "cuda-vec": ("CUDA", "CPU", "CUDA"),
    "cuda-all": ("CUDA", "CUDA", "CUDA"),
    "npu": ("NPU", "NPU", "NPU"),
    "npu-vec": ("NPU", "CPU", "CPU"),
    "npu-f0": ("CPU", "NPU", "CPU"),
    "npu-decoder": ("CPU", "CPU", "NPU"),
}
OUTPUTS = {"vec": "unit12", "f0": "pitchf", "rvc": "audio"}


def model_paths(model, pretrain):
    return {
        "vec": Path(pretrain) / "content_vec_500.onnx",
        "f0": Path(pretrain) / "rmvpe.onnx",
        "rvc": Path(model),
    }


def input_shapes(name, frames, ports):
    if frames not in (5760, 9600):
        raise ValueError("Expected 5760 or 9600 frames at 48 kHz")
    # 80 ms of decoder context. RMVPE produces one extra frame at the right edge.
    n = frames // 480 + 8
    shapes = {
        "vec": {"audio": [1, frames // 3 + 3680]},
        "f0": {"waveform": [1, (n - 1) * 160], "threshold": [1]},
        "rvc": {"feats": [1, n, 768], "p_len": [1], "pitch": [1, n],
                "pitchf": [1, n], "sid": [1]},
    }[name]
    if name == "rvc" and "noise" in ports:
        shapes.update(noise=[1, 192, n], excitation=[1, n * 480, 1], phase=[1, 1, 1])
    if set(shapes) != ports:
        raise ValueError(f"Unexpected {name} inputs {ports}, expected {list(shapes)}")
    return shapes


def _rewrite_flow(model, ov, length):
    """Rewrite only the complete set of four RVC channel reversals in memory."""
    names = {f"/flow/flows.{i}/Slice" for i in (1, 3, 5, 7)}
    ops = model.get_ordered_ops()
    if any(op.get_type_name() == "FakeQuantize" for op in ops):
        return 0  # Keep the original QDQ graph.
    targets = [op for op in ops if op.friendly_name in names]
    if len(targets) != len(names) or {op.friendly_name for op in targets} != names:
        return 0
    reverse = np.arange(191, -1, -1, dtype=np.int64)
    for op in targets:
        if op.get_type_name() != "Slice" or len(op.input_values()) != 5:
            return 0
        x = op.input_value(0)
        if x.partial_shape.is_dynamic or list(x.shape) != [1, 192, length]:
            return 0
        args = [value.get_node() for value in op.input_values()[1:]]
        if any(arg.get_type_name() != "Constant" for arg in args):
            return 0
        values = [arg.get_data() for arg in args]
        if any(a.shape != (1,) or a.dtype.kind != "i" for a in values):
            return 0
        start, end, step, axis = (int(a[0]) for a in values)
        if axis != 1 or step != -1 or not np.array_equal(np.arange(192)[start:end:step], reverse):
            return 0
    for op in targets:
        gather = ov.opset13.gather(op.input_value(0), reverse, np.int64(1))
        op.output(0).replace(gather.output(0))
    return len(targets)


def read_model(core, name, path, frames):
    """Prepare identical graphs for live sessions and the offline NPU check."""
    import openvino as ov

    model = core.read_model(path)
    shapes = input_shapes(name, frames, {port.any_name for port in model.inputs})
    model.reshape(shapes)
    rewrites = 0
    if name == "vec":
        model = ov.Model([model.output("unit12")], model.get_parameters())
    elif name == "rvc":
        rewrites = _rewrite_flow(model, ov, shapes["feats"][1])
    model.output(OUTPUTS[name])
    if len(model.outputs) != 1 or model.output().partial_shape.is_dynamic:
        raise ValueError(f"{name} requires a single static {OUTPUTS[name]} output")
    return model, shapes, rewrites


class _Request:
    """A new infer request per engine, even when the compiled graph is shared."""

    def __init__(self, compiled):
        self.compiled = compiled
        self.request = compiled.create_infer_request()

    def __call__(self, feed):
        return self.request.infer(feed, share_inputs=True, share_outputs=False)[0]


@dataclass(frozen=True)
class _Graph:
    key: tuple
    handle: object
    metadata: dict

    def bind(self, name, frames):
        info = dict(self.metadata)
        if info["runtime"] == "openvino":
            return _Request(self.handle), info
        # ORT front ends have dynamic time axes and no stream state. Only
        # one writer runs them, and every replacement still runs warmup.
        info["inputs"] = input_shapes(name, frames, set(info["inputs"]))
        return self.handle, info


def _graph_key(name, device, path, frames):
    if device != "CPU" and not (device == "ORT" and name != "rvc"):
        return None
    stat = path.stat()
    return (name, device, path.resolve(), stat.st_ino, stat.st_size, stat.st_mtime_ns,
            frames if device == "CPU" else None)


def _openvino(core, name, path, frames, device):
    import openvino as ov

    model, shapes, rewrites = read_model(core, name, path, frames)
    cfg = {"PERFORMANCE_HINT": "LATENCY"}
    if device != "NPU":
        cfg["INFERENCE_PRECISION_HINT"] = "f32"
    if device == "CPU":
        cfg.update(INFERENCE_NUM_THREADS=4, NUM_STREAMS=1, ENABLE_CPU_PINNING=False)
    compiled = core.compile_model(model, device, cfg)
    actual = list(compiled.get_property("EXECUTION_DEVICES"))
    if len(actual) != 1 or not (actual[0] == device or actual[0].startswith(device + ".")):
        raise RuntimeError(f"Requested {device} for {name}, OpenVINO reports {actual}")
    return _Request(compiled), dict(device=actual[0], runtime="openvino", version=ov.get_version(),
                                    inputs=shapes, rewrites=rewrites, options=cfg)


def _ort(name, path, frames, device, cuda_dll_dir):
    import onnxruntime as ort

    providers = ["CPUExecutionProvider"]
    if device == "CUDA":
        if "CUDAExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("CUDA requires an ONNX Runtime build with CUDAExecutionProvider")
        if cuda_dll_dir:
            ort.preload_dlls(directory=str(Path(cuda_dll_dir).resolve(strict=True)))
        # Shape operations may be assigned to CPU even when CUDA is active.
        providers.insert(0, "CUDAExecutionProvider")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    if device == "CUDA":
        options.add_session_config_entry("session.record_ep_graph_assignment_info", "1")
    for kind in ("intra", "inter"):
        options.add_session_config_entry(f"session.{kind}_op.allow_spinning", "0")
    session = ort.InferenceSession(str(path), sess_options=options, providers=providers)
    session.disable_fallback()
    actual = session.get_providers()
    if actual != providers:
        raise RuntimeError(f"Requested {providers} for {name}, ONNX Runtime reports {actual}")
    assigned = {}
    if device == "CUDA" and hasattr(session, "get_provider_graph_assignment_info"):
        for group in session.get_provider_graph_assignment_info():
            assigned[group.ep_name] = assigned.get(group.ep_name, 0) + len(group.get_nodes())
        if not assigned.get("CUDAExecutionProvider"):
            raise RuntimeError(f"No nodes assigned to CUDA for {name}")
    ports = {port.name: port.type for port in session.get_inputs()}
    shapes = input_shapes(name, frames, ports.keys())
    if OUTPUTS[name] not in {port.name for port in session.get_outputs()}:
        raise ValueError(f"Missing {OUTPUTS[name]} output for {name}")

    def run(feed):
        if ports.get("feats") == "tensor(float16)":
            feed = {**feed, "feats": feed["feats"].astype(np.float16)}
        return session.run([OUTPUTS[name]], feed)[0]

    return run, dict(device="CPU" if device == "ORT" else "CUDA", runtime="onnxruntime",
                     version=ort.__version__, inputs=shapes, providers=actual, assigned_nodes=assigned)


class Runtime:
    """One synchronous stream. Serialize configure/run/close in the owning engine."""

    def __init__(self, model, pretrain, profile="cpu", *, devices=None, fallback=None, cuda_dll_dir=None):
        if profile not in PROFILES or fallback not in (None, "cpu"):
            raise ValueError("Invalid Hybrid profile or fallback")
        self.paths = model_paths(model, pretrain)
        self.profile = profile
        self.devices = dict(zip(OUTPUTS, PROFILES[profile]))
        for name, device in (devices or {}).items():
            if name not in OUTPUTS or not re.fullmatch(r"CPU|GPU\.\d+|NPU|CUDA|ORT", device):
                raise ValueError(f"Invalid Hybrid device mapping {name}={device}")
            self.devices[name] = device
        self.cuda_dll_dir = cuda_dll_dir or os.environ.get("HYBRID_CUDA_DLL_DIR")
        self.fallback = fallback
        self.close()

    def close(self):
        self._sessions = {}
        self._stages = {}
        self._graphs = {}
        self._reuse = {}
        self._reason = None
        self.frames = None

    def reuse_from(self, active, standby):
        if active.profile == self.profile and not active._reason:
            self._reuse = dict(active._graphs)
            if standby:
                self._reuse["rvc"] = standby

    def decoder(self):
        return self._graphs.get("rvc") if not self._reason else None

    def _load(self, frames, devices, reuse=None):
        ov_devices = set(devices.values()) - {"ORT", "CUDA"}
        if ov_devices:
            import openvino as ov

            core = ov.Core()
            if "NPU" in ov_devices and not any(d.split(".")[0] == "NPU" for d in core.available_devices):
                raise RuntimeError("No physical NPU reported by OpenVINO. Select the cpu profile to use CPU.")
        for name, device in devices.items():
            start = perf_counter()
            path = self.paths[name]
            key = _graph_key(name, device, path, frames)
            cached = reuse.get(name) if reuse else None
            hit = cached is not None and cached.key == key
            if hit:
                run, info = cached.bind(name, frames)
            elif device in ov_devices:
                run, info = _openvino(core, name, path, frames, device)
            else:
                run, info = _ort(name, path, frames, device, self.cuda_dll_dir)
            if key and (isinstance(run, _Request) or device == "ORT"):
                handle = run.compiled if isinstance(run, _Request) else run
                self._graphs[name] = _Graph(key, handle, info)
            self._sessions[name] = run
            self._stages[name] = dict(info, init_ms=1000 * (perf_counter() - start), runs=0, reused=hit)
        self.frames = frames

    def configure(self, frames):
        if frames not in (5760, 9600):
            raise ValueError("Expected 5760 or 9600 frames at 48 kHz")
        if frames == self.frames:
            return
        for path in self.paths.values():
            if not path.is_file():
                raise FileNotFoundError(path)
        reuse = self._reuse
        self.close()
        try:
            self._load(frames, self.devices, reuse)
        except Exception as exc:
            self.close()
            if not self.fallback or set(self.devices.values()) == {"CPU"}:
                raise
            # /info is public to the client. Exceptions can contain local paths.
            self._reason = f"Initialization failed ({type(exc).__name__}), switched to CPU"
        if self._reason is not None:
            try:
                self._load(frames, dict.fromkeys(OUTPUTS, "CPU"))
            except Exception:
                self.close()
                raise

    def run(self, name, feed):
        if self.frames is None:
            raise RuntimeError("Configure Hybrid before inference")
        info = self._stages[name]
        if {key: list(x.shape) for key, x in feed.items()} != info["inputs"]:
            raise ValueError(f"Invalid {name} feed, expected {info['inputs']}")
        for key, value in feed.items():
            dtype = np.int64 if key in ("pitch", "p_len", "sid") else np.float32
            if value.dtype != dtype:
                raise ValueError(f"{name}.{key} requires {np.dtype(dtype)}")
        result = self._sessions[name](feed)
        if not result.size or not np.isfinite(result).all():
            raise RuntimeError(f"Invalid {name} output")
        info["runs"] += 1
        return result

    def info(self):
        devices = dict.fromkeys(stage["device"] for stage in self._stages.values())
        return dict(profile=self.profile, frames=self.frames, device="+".join(devices) or "unloaded",
                    requested=self.devices.copy(), stages=deepcopy(self._stages), fallback=self._reason)
