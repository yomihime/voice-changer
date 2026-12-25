"""Developer-only rebuild of the weight-free RVC v2 F0 template using the reference exporter."""
import json
from pathlib import Path
import tempfile
import zlib

import onnx

from . import codec, stream_graph
from .portable import _CONFIGS


def generate(rate=48000):
    import torch
    from . import export

    torch.manual_seed(125)
    config = [1025, 32, *_CONFIGS[rate], 109, 256, rate]
    metadata = codec._metadata(768, True, rate)
    net = export.SynthesizerTrnMs768NSFsid_ONNX(*config, is_half=False)
    del net.enc_q
    # A different synthetic tensor at each port prevents trace-time aliasing.
    weights = {k: torch.randn_like(v) * .05 for k, v in net.state_dict().items()}
    with tempfile.TemporaryDirectory() as tmp:
        graph = Path(tmp) / "base.onnx"
        target = Path(tmp) / "stream.onnx"
        export.export_graph(dict(config=config, weight=weights), graph, False, metadata)
        model = onnx.load(graph)
        model.metadata_props.add(key="metadata", value=json.dumps(metadata))
        onnx.save(model, graph)
        stream_graph.prepare_stream_graph(graph, target)
        model = onnx.load(target)
    unused = set(weights)
    for tensor in model.graph.initializer:
        if tensor.name == "/dec/m_source/l_sin_gen/RandomUniformLike_output_0":
            if onnx.numpy_helper.to_array(tensor).any():
                raise ValueError("Unexpected phase initializer")
            continue
        if tensor.name in unused:
            unused.remove(tensor.name)
        else:
            unused.remove(tensor.name + "_g")
            unused.remove(tensor.name + "_v")
        if not tensor.raw_data or tensor.data_type != onnx.TensorProto.FLOAT or tensor.float_data:
            raise ValueError("Unexpected RVC tensor layout")
        tensor.ClearField("raw_data")
    if unused:
        raise ValueError("Unmapped RVC parameters")
    return zlib.compress(model.SerializeToString(), 9)


if __name__ == "__main__":
    for rate in _CONFIGS:
        Path(__file__).with_name(f"rvc{rate // 1000}.z").write_bytes(generate(rate))
