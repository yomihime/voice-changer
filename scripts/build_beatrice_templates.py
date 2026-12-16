"""Build weight-free Beatrice ONNX templates from the local rc.0 implementation."""
import io
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import zlib

import onnx
import torch
import numpy as np
import soxr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
from model_converter.beatrice import network
from model_converter.beatrice.export import Graph
from voice_changer.beatrice_library import WEIGHTS, EMBEDDINGS
from model_converter.beatrice.portable import FILES, TEMPLATE


def build(folder, ms):
    leaves = FILES
    original = network._Weights.__init__
    take = network._Weights.take
    tensors = {}

    def init(self, path, size):
        original(self, path, size)
        self.file = leaves.index(path.name)

    def record(self, *shape):
        t = take(self, *shape)
        tensors[f"weight_{self.file}_{t.storage_offset()}"] = t
        return t

    with patch.object(network._Weights, "__init__", init), patch.object(network._Weights, "take", record):
        graph = Graph(network.Network(folder), 0, ms).eval()
    # The reference selects the neutral formant vector before tracing.
    del tensors["weight_4_65792"]
    tensors["weight_4_66816"] = graph.net.formant
    for name, value in tensors.items():
        graph.register_buffer(name, value)
    inputs = (torch.zeros(1, 1, graph.frames * 160), torch.zeros(1, graph.samples + 240),
              torch.zeros(1, dtype=torch.double), torch.zeros(1, dtype=torch.int64))
    with torch.no_grad(), io.BytesIO() as data:
        torch.onnx.export(graph, inputs, data, opset_version=17, dynamo=False, do_constant_folding=False,
                          input_names=["wave", "noise", "phase", "shift_bins"],
                          output_names=["audio", "next_phase"])
        model = onnx.load_model_from_string(data.getvalue())
    # Never distribute a traced voice. The template contains graph wiring,
    # shapes, scalar constants and windows, with all learned parameters empty.
    actual = {t.name for t in model.graph.initializer if t.name.startswith("weight_")}
    if actual != tensors.keys():
        raise RuntimeError("Not all weight buffers were traced")
    for t in model.graph.initializer:
        if t.name not in ("cosine", "hann"):
            t.ClearField("raw_data")
    return zlib.compress(model.SerializeToString(),9)


def main():
    torch.set_num_threads(2)
    # Finite impulse responses for the two fixed rate changes in open_stream.
    # Include all three decimator phases, with sample zero at the centre.
    signals = np.zeros((4800, 3), np.float32)
    signals[2400:2403] = np.eye(3)
    down = soxr.resample(signals, 48000, 16000)[672:929].T.copy()
    up = soxr.resample(signals[:, 0], 24000, 48000)[4544:5058].reshape(-1, 2).T.copy()
    np.savez(TEMPLATE / "filters.npz", down=down, up=up)
    rng = torch.Generator().manual_seed(33)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        for name, size in {**WEIGHTS, EMBEDDINGS: 4608 + 229888}.items():
            (torch.randn(size // 2, generator=rng) * .01).half().numpy().tofile(folder / name)
        for ms in (80, 160, 200):
            payload = build(folder, ms)
            print(ms,len(payload))
            (TEMPLATE / f'rc0-{ms}.z').write_bytes(payload)


if __name__ == "__main__":
    main()
