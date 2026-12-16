# MIT License
#
# Copyright (c) 2024 Project Beatrice
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""Fill a weight-free, fixed-window rc.0 ONNX graph without importing PyTorch."""
from functools import lru_cache
from pathlib import Path
import zlib

import numpy as np
import onnx

TEMPLATE = Path(__file__).parent
FILES = ("phone_extractor.bin", "pitch_estimator.bin", "waveform_generator.bin",
         "embedding_setter.bin", "speaker_embeddings.bin")
BLOCKS = (80, 160, 200)


@lru_cache(maxsize=4)
def _basis(n):
    basis = np.fft.rfft(np.eye(n, dtype=np.float64))
    scale = np.full((1, n // 2 + 1), 2.0 / n, dtype=np.float32)
    scale[:, [0, -1]] *= .5
    return dict(real=basis.real, imag=basis.imag, inv_real=(basis.real * scale).T,
                inv_imag=(basis.imag * scale).T)


def _speaker(values, count, sid):
    # The archive packs one bank per tensor, each with a speaker axis.
    if not 0 <= sid < count <= 256 or values.size != 2304 + 114944 * count:
        raise ValueError("Invalid speaker bank")
    codes, voices = 65536 * count, 65792 * count
    return np.concatenate((values[:codes].reshape(count, -1)[sid],
                           values[codes:voices].reshape(count, -1)[sid],
                           values[voices:voices + 2304],
                           values[voices + 2304:].reshape(count, -1)[sid]))


def build(folder, count, sid, ms):
    if ms not in BLOCKS:
        raise ValueError("Unsupported Beatrice block size")
    template = (TEMPLATE / f"rc0-{ms}.z").read_bytes()
    model = onnx.load_model_from_string(zlib.decompress(template))
    weights = [np.fromfile(folder / leaf, dtype="<f2") for leaf in FILES]
    weights[-1] = _speaker(weights[-1], count, sid)
    if not all(np.isfinite(w).all() for w in weights):
        raise ValueError("Non-finite Beatrice weight")
    for t in model.graph.initializer:
        if t.name.startswith("weight_"):
            _, file, offset = t.name.split("_")
            start = int(offset)
            values = weights[int(file)][start:start + int(np.prod(t.dims))]
        elif t.name in ("cosine", "hann"):
            continue
        else:
            stage, component = t.name.split(".")
            values = _basis(dict(analysis=560, source=512, noise=480, filter=768)[stage])[component]
        t.raw_data = np.asarray(values, dtype="<f4").reshape(tuple(t.dims)).tobytes()
    onnx.helper.set_model_props(model, {"family": "beatrice-open", "version": "2.0.0-rc.0",
                                      "speaker": str(sid), "block_ms": str(ms)})
    return model.SerializeToString()


# Only accept the fixed rc.0 exporter's exact topology and tensor shapes.
# Hash small constants as well (axes, lengths and strides affect allocation).
_SIGNATURES = {
    80: "02be621957e8b2cb51f2438afc9cf8c47192617a9078e9bb745f3990ab0cf0a5",
    160: "d57c3f35cdde632ae20c60ed132ae628eaa9e4598fa1a726de4a5b0b3c86d3ae",
    200: "22c8463748032abb05a8e06f2ef2ed72974d1e439279001a45e9fbb163d46a19",
}


def inspect(payload, *, allow_other=False):
    import hashlib
    import math
    if not 0 < len(payload) <= 64 * 1024**2:
        raise ValueError('Invalid Beatrice graph size')
    model = onnx.load_model_from_string(payload)
    if allow_other and not any(p.key == "family" and p.value == "beatrice-open" for p in model.metadata_props):
        return None
    if any(t.external_data for t in model.graph.initializer):
        raise ValueError("External tensors are not accepted")
    meta = {p.key: p.value for p in model.metadata_props}
    ms, speaker = int(meta.get("block_ms", -1)), int(meta.get("speaker", -1))
    if (meta.get("family") != "beatrice-open" or meta.get("version") != "2.0.0-rc.0"
            or len(model.metadata_props) != 4 or not 0 <= speaker <= 255):
        raise ValueError("Invalid Beatrice metadata")
    model.ClearField("metadata_props")
    model.ClearField("producer_version")
    for t in list(model.graph.initializer) + [a.t for n in model.graph.node for a in n.attribute if a.HasField("t")]:
        if t.data_type == onnx.TensorProto.FLOAT and len(t.raw_data) >= 64:
            if len(t.raw_data) != math.prod(t.dims) * 4 or not np.isfinite(np.frombuffer(t.raw_data, "<f4")).all():
                raise ValueError("Bad tensor")
            t.ClearField("raw_data")
    if hashlib.sha256(model.SerializeToString(deterministic=True)).hexdigest() != _SIGNATURES.get(ms):
        raise ValueError("Unsupported Beatrice graph")
    return ms, speaker
