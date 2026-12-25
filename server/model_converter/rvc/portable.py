"""Read standard RVC v2 inference ZIPs as data. No pickle VM or torch import."""
from math import prod
from pathlib import Path
import pickletools
from zipfile import ZipFile
import zlib

import numpy as np
import onnx

from .codec import _checkpoint_metadata, _LIMIT

_CONFIG = [192, 192, 768, 2, 6, 3, 0, "1", [3, 7, 11], [[1, 3, 5]] * 3,
           [12, 10, 2, 2], 512, [24, 20, 4, 4]]
_CONFIGS = {
    32000: [*_CONFIG[:-3], [10, 8, 2, 2], 512, [20, 16, 4, 4]],
    40000: [*_CONFIG[:-3], [10, 10, 2, 2], 512, [16, 16, 4, 4]],
    48000: _CONFIG,
}
_TYPES = {"torch HalfStorage": "<f2", "torch FloatStorage": "<f4"}
_ORDERED = "collections OrderedDict"
_REBUILD = "torch._utils _rebuild_tensor_v2"


def _decode(data):
    # Only inert scalar/container operations and two explicit tensor records.
    # Do not import GLOBAL names, invoke reducers or accept object constructors.
    marks, stack, memo = [], [], {}
    storage = object()
    for i, (op, arg, pos) in enumerate(pickletools.genops(data)):
        if i > 60000 or len(marks) > 32:
            raise ValueError("RVC metadata too complex")
        k = op.name
        if k == "PROTO" and not i and arg in (2, 3, 4):
            continue
        if k == "FRAME" and 0 <= arg <= len(data) - pos - 9:
            continue
        if k == "MARK":
            marks.append(len(stack))
        elif k in ("BININT", "BININT1", "BININT2", "BINUNICODE", "SHORT_BINUNICODE", "BINFLOAT"):
            stack.append(arg)
        elif k in ("NEWFALSE", "NEWTRUE"):
            stack.append(k == "NEWTRUE")
        elif k == "MEMOIZE":
            memo[len(memo)] = stack[-1]
        elif k == "STACK_GLOBAL":
            name, module = stack.pop(), stack.pop()
            if type(name) is not str or type(module) is not str or module + " " + name not in (_ORDERED, _REBUILD, *_TYPES):
                raise ValueError("Unknown RVC symbol")
            stack.append(module + " " + name)
        elif k == "GLOBAL" and arg in (_ORDERED, _REBUILD, *_TYPES):
            stack.append(arg)
        elif k in ("BINPUT", "LONG_BINPUT"):
            memo[arg] = stack[-1]
        elif k in ("BINGET", "LONG_BINGET"):
            stack.append(memo[arg])
        elif k == "EMPTY_TUPLE":
            stack.append(())
        elif k == "EMPTY_DICT":
            stack.append({})
        elif k == "EMPTY_LIST":
            stack.append([])
        elif k in ("TUPLE1", "TUPLE2", "TUPLE3"):
            n = int(k[-1])
            stack[-n:] = [tuple(stack[-n:])]
        elif k in ("TUPLE", "APPENDS", "SETITEMS"):
            n = marks.pop()
            items = stack[n:]
            del stack[n:]
            if k == "TUPLE":
                stack.append(tuple(items))
            elif k == "APPENDS" and type(stack[-1]) is list:
                stack[-1].extend(items)
            elif k == "SETITEMS" and type(stack[-1]) is dict:
                for key, value in zip(items[::2], items[1::2], strict=True):
                    if type(key) is not str or key in stack[-1]:
                        raise ValueError("Invalid RVC field")
                    stack[-1][key] = value
            else:
                raise ValueError("Invalid RVC container")
        elif k == "BINPERSID":
            kind, dtype, index, location, count = stack.pop()
            if (kind != "storage" or dtype not in _TYPES or type(index) is not str or
                    not index.isascii() or not index.isdecimal() or type(count) is not int or count <= 0):
                raise ValueError("Invalid RVC storage")
            stack.append((storage, index, _TYPES[dtype], count))
        elif k == "REDUCE":
            args, name = stack.pop(), stack.pop()
            if name == _ORDERED and args == ():
                stack.append({})
            elif name == _REBUILD:
                record, start, dims, strides, grad, hooks = args
                marker, index, dtype, count = record
                if (marker is not storage or start != 0 or grad is not False or hooks != {} or
                        type(dims) is not tuple or not 1 <= len(dims) <= 3 or
                        any(type(d) is not int or d <= 0 for d in dims) or prod(dims) != count or
                        strides != tuple(prod(dims[j+1:]) for j in range(len(dims)))):
                    raise ValueError("Expected a contiguous RVC tensor")
                stack.append((storage, index, dtype, dims))
            else:
                raise ValueError("Unknown RVC record")
        elif k == "STOP" and len(stack) == 1 and not marks and pos == len(data)-1:
            cpt = stack[0]
            meta = _checkpoint_metadata(cpt)
            config = cpt["config"]
            rate = meta["samplingRate"]
            if (meta["modelType"] != "pyTorchRVCv2" or config[2:15] != _CONFIGS.get(rate)
                    or config[16:] != [256, rate]):
                raise ValueError("Expected a standard 32/40/48 kHz RVC v2 F0 voice")
            weights = cpt["weight"]
            if type(weights) is not dict or len(weights) > 700:
                raise ValueError("Invalid RVC weights")
            for rec in weights.values():
                if type(rec) is not tuple or rec[0] is not storage or type(rec[-1]) is not tuple:
                    raise ValueError("Invalid RVC tensor record")
            return weights, config[15], rate
        else:
            raise ValueError(f"Unsupported RVC metadata operation {k}")
    raise ValueError("Truncated RVC metadata")


def read(source):
    if not 0 < Path(source).stat().st_size <= _LIMIT:
        raise ValueError("Invalid RVC file size")
    with ZipFile(source) as z:
        names = z.namelist()
        roots = [n[:-8] for n in names if n.endswith("/data.pkl")]
        if (len(roots) != 1 or len(names) > 1024 or len(set(names)) != len(names)
                or sum(f.file_size for f in z.infolist()) > _LIMIT):
            raise ValueError("Invalid RVC archive")
        root, = roots
        if z.getinfo(root + "data.pkl").file_size > 2**20:
            raise ValueError("Oversized RVC metadata")
        if root+"byteorder" in names and z.read(root+"byteorder") != b"little":
            raise ValueError("Expected little-endian weights")
        try:
            records, speakers, rate = _decode(z.read(root + "data.pkl"))
        except (TypeError, KeyError, AttributeError, IndexError, OverflowError) as exc:
            raise ValueError("Malformed RVC metadata") from exc
        weights = {}
        used = set()
        for key, (_, index, dtype, shape) in records.items():
            name = root + "data/" + index
            if index in used or name not in names or z.getinfo(name).file_size != prod(shape)*np.dtype(dtype).itemsize:
                raise ValueError("Invalid RVC tensor size or alias")
            used.add(index)
            if not key.startswith("enc_q."):
                weights[key] = np.frombuffer(z.read(name), dtype).reshape(shape).astype(np.float32, copy=False)
        return weights, speakers, rate


def _fold(v, g):
    # Match the FP32 accumulation order of the Windows AVX2 reference export.
    # A different reduction tree changes the last bits of convolution weights.
    rows = v.reshape(len(v), -1, 8)
    sums = np.cumsum(rows * rows, axis=1)[:, -1].cumsum(axis=1)[:, -1]
    if not np.all(sums > 0) or not np.isfinite(sums).all():
        raise ValueError("Invalid weight normalization")
    return v * (g / np.sqrt(sums).reshape(g.shape))


def build(source):
    """Return a Hybrid stream graph, never a generic training checkpoint."""
    weights, speakers, rate = read(source)
    data = Path(__file__).with_name(f"rvc{rate // 1000}.z").read_bytes()
    model = onnx.load_from_string(zlib.decompress(data))
    for t in model.graph.initializer:
        if t.name == "/dec/m_source/l_sin_gen/RandomUniformLike_output_0":
            continue
        if t.name == "emb_g.weight":
            t.dims[0] = speakers
        shape = tuple(t.dims)
        if t.name in weights:
            w = weights.pop(t.name)
        else:
            v = weights.pop(t.name + "_v", None)
            g = weights.pop(t.name + "_g", None)
            if (v is None or g is None or v.shape != shape or
                    g.shape != (shape[0],) + (1,) * (len(shape) - 1)):
                raise ValueError(f"Missing or mismatched RVC weights for {t.name}")
            w = _fold(v, g)
        if w.shape != shape or not np.isfinite(w).all():
            raise ValueError(f"Invalid RVC weight {t.name}")
        t.raw_data = w.astype("<f4", copy=False).tobytes()
    if weights:
        raise ValueError("Unexpected RVC weights")
    onnx.checker.check_model(model)
    return model


def export(source, destination):
    model = build(source)
    with Path(destination).open("xb") as f:
        f.write(model.SerializeToString())
