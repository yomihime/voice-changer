"""Single-file, clipped VC_CLIENT RVC graphs used by the desktop library."""

import io
import json
import math
from pathlib import Path
import zipfile

import onnx
from onnx import TensorProto


_LIMIT = 512 * 1024**2
_RATES = (32000, 40000, 48000)
_TYPES = {
    (256, True): "pyTorchRVC",
    (256, False): "pyTorchRVCNono",
    (768, True): "pyTorchRVCv2",
    (768, False): "pyTorchRVCv2Nono",
}


def _metadata(channels, f0, rate, version="2.1"):
    if (type(channels) is not int or channels not in (256, 768)
            or type(f0) is not bool or type(rate) is not int or rate not in _RATES
            or version not in ("2.1", "2.2")):
        raise ValueError("Unsupported RVC metadata")
    return dict(application="VC_CLIENT", version=version, samplingRate=rate, f0=f0,
                embChannels=channels, embOutputLayer=9 if channels == 256 else 12,
                embedder="hubert_base", useFinalProj=channels == 256,
                modelType=_TYPES[channels, f0])


def _signature(graph, metadata, *, hybrid=False):
    def signature(value):
        tensor = value.type.tensor_type
        return tensor.elem_type, tuple(
            None if d.dim_param else d.dim_value for d in tensor.shape.dim
        )

    inputs = {v.name: signature(v) for v in graph.input}
    dtype = inputs.get("feats", (None,))[0]
    expected = {"feats": (dtype, (1, None, metadata["embChannels"])),
                "p_len": (TensorProto.INT64, (1,)), "sid": (TensorProto.INT64, (1,))}
    if metadata["f0"]:
        expected.update(pitch=(TensorProto.INT64, (1, None)), pitchf=(TensorProto.FLOAT, (1, None)))
    if hybrid and "noise" in inputs:
        if (metadata["samplingRate"] not in _RATES or metadata["embChannels"] != 768
                or not metadata["f0"] or dtype != TensorProto.FLOAT):
            raise ValueError("Unsupported Hybrid decoder")
        expected.update(noise=(dtype, (1, 192, None)), excitation=(dtype, (1, None, 1)),
                        phase=(dtype, (1, 1, 1)))
    if (dtype not in (TensorProto.FLOAT16, TensorProto.FLOAT)
            or len(graph.input) != len(expected) or inputs != expected
            or len(graph.output) != 1 or graph.output[0].name != "audio"
            or signature(graph.output[0]) != (dtype, (None,))):
        raise ValueError("Invalid RVC ONNX tensor signature")
    return dtype


_OPS = frozenset("""
    Add Cast Clip Concat Constant ConstantOfShape Conv ConvTranspose CumSum Div Equal
    Exp Expand Floor Gather Gemm Greater Identity LayerNormalization LeakyRelu Less
    MatMul Mul Neg Pad Pow RandomNormalLike RandomUniformLike Range ReduceL2 Relu
    Reshape Resize ScatterND Shape Sigmoid Sin Slice Softmax Split Sub Tanh Transpose
    Unsqueeze Where
""".split())


def _check_graph(model, metadata, dtype):
    graph = model.graph
    if (model.functions or model.training_info or graph.sparse_initializer
            or [(op.domain, op.version) for op in model.opset_import] != [("", 17)]
            or not 1 <= len(graph.node) <= 12000 or len(graph.initializer) > 5000):
        raise ValueError("Unsupported RVC ONNX graph")

    # Reject subgraphs, tensor lists, sparse constants and custom domains before
    # invoking the checker. The only tensors left are initializers and attr.t.
    def inline(tensor):
        if tensor.data_location != TensorProto.DEFAULT or tensor.external_data:
            raise ValueError("External ONNX data is not supported")
        if len(tensor.dims) > 8 or any(not 0 <= d <= _LIMIT for d in tensor.dims):
            raise ValueError("Invalid ONNX tensor dimensions")
        if math.prod(tensor.dims) > _LIMIT:
            raise ValueError("Oversized ONNX tensor")

    weights = {}
    for tensor in graph.initializer:
        inline(tensor)
        weights[tensor.name] = tensor
    # Quantized graphs retain float32 I/O. Only admit Q/DQ nodes after tracing
    # the complete signed, static, per-channel Conv pattern to inline weights.
    operations = _OPS
    quantized = {}
    if any(n.op_type in ("QuantizeLinear", "DequantizeLinear") for n in graph.node):
        from .int8_graph import check_qdq

        if dtype != TensorProto.FLOAT:
            raise ValueError("Invalid INT8 I/O type")
        quantized = check_qdq(graph, weights)
        operations = operations | {"QuantizeLinear", "DequantizeLinear"}
    # Require the speaker lookup and encoder, coupling and decoder convolutions
    # to contribute to the sole audio output, even after ONNX simplification.
    lookups = {("emb_g.weight", "sid")}
    if metadata["f0"]:
        lookups.add(("enc_p.emb_pitch.weight", "pitch"))
    convolutions = {"enc_p.proj.weight", "flow.flows.0.pre.weight",
                    "dec.conv_pre.weight", "dec.conv_post.weight"}
    if quantized:
        convolutions = {name + "_quantized" for name in convolutions}
    required = {name: dtype for name, _ in lookups}
    required.update(dict.fromkeys(convolutions, TensorProto.INT8 if quantized else dtype))
    used = {"audio"}
    hop = 1
    for node in reversed(graph.node):
        if (node.domain or node.op_type not in operations or not used.intersection(node.output)
                or ("audio" in node.output and node.op_type != "Clip")):
            raise ValueError("Unsupported RVC ONNX operation")
        used.update(node.input)
        if node.op_type == "Gather":
            lookups.discard(tuple(node.input))
        if node.op_type == "Conv" and len(node.input) >= 2:
            convolutions.discard(quantized.get(node.input[1], node.input[1]))
        for attr in node.attribute:
            if (attr.HasField("g") or attr.graphs or attr.tensors
                    or attr.HasField("sparse_tensor") or attr.sparse_tensors):
                raise ValueError("Unsupported nested ONNX data")
            if attr.HasField("t"):
                inline(attr.t)
            if node.op_type == "ConvTranspose" and attr.name == "strides":
                if len(attr.ints) != 1 or not 1 <= attr.ints[0] <= 16:
                    raise ValueError("Invalid RVC stride")
                hop *= attr.ints[0]
    if (convolutions or lookups
            or any(name not in weights or weights[name].data_type != kind for name, kind in required.items())
            or any(v.name not in used for v in graph.input)
            or hop * 100 != metadata["samplingRate"]):
        raise ValueError("Inconsistent RVC ONNX network")
    onnx.checker.check_model(model, full_check=True)
    return "int8" if quantized else "fp16" if dtype == TensorProto.FLOAT16 else "fp32"


def inspect_onnx(path: Path, *, hybrid=False) -> dict:
    if not 0 < path.stat().st_size <= _LIMIT:
        raise ValueError("Invalid ONNX size")
    # Parse bytes only. Never pass an uploaded path to an external-data resolver.
    model = onnx.load_model_from_string(path.read_bytes())
    entries = [p.value for p in model.metadata_props if p.key == "metadata"]
    if len(entries) != 1 or len(entries[0]) > 8192:
        raise ValueError("Missing or ambiguous RVC metadata")
    meta = json.loads(entries[0])
    if not isinstance(meta, dict):
        raise ValueError("Invalid RVC metadata")
    expected = _metadata(meta.get("embChannels"), meta.get("f0"), meta.get("samplingRate"), meta.get("version"))
    if any(type(meta.get(k)) is not type(v) or meta[k] != v for k, v in expected.items()):
        raise ValueError("Mismatched RVC metadata")
    dtype = _signature(model.graph, meta, hybrid=hybrid)
    precision = _check_graph(model, meta, dtype)
    if meta.get("precision", precision) != precision:
        raise ValueError("Mismatched RVC precision")
    slot = dict(
        modelFile=path.name, isONNX=True, samplingRate=meta["samplingRate"], f0=meta["f0"],
        modelType="onnxRVC" if meta["f0"] else "onnxRVCNono",
        embChannels=meta["embChannels"], embOutputLayer=meta["embOutputLayer"],
        useFinalProj=meta["useFinalProj"], embedder=meta["embedder"],
        version="v1.1" if meta["embChannels"] == 256 else "v" + meta["version"],
    )
    speakers = next(t for t in model.graph.initializer if t.name == "emb_g.weight")
    if len(speakers.dims) == 2 and 1 < speakers.dims[0] <= 256:
        slot["speakers"] = {i: f"#{i}" for i in range(speakers.dims[0])}
    slot["precision"] = precision
    return slot


def _checkpoint_metadata(cpt):
    version = cpt.get("version", "v1")
    f0 = cpt["f0"]
    config = cpt["config"]
    if (version not in ("v1", "v2") or type(f0) not in (int, bool) or f0 not in (0, 1)
            or not isinstance(config, (list, tuple)) or len(config) != 18):
        raise ValueError("Unsupported RVC checkpoint")
    # Validate sizes before constructing any modules from untrusted dimensions.
    def sizes(values, limits):
        return (isinstance(values, (list, tuple)) and len(values) == len(limits)
                and all(type(n) is int and 0 < n <= limit for n, limit in zip(values, limits)))

    kernels, dilations, rates, initial, widths, speakers, gin, sr = config[10:]
    if (not sizes(config[:8], (2049, 1024, 256, 256, 1024, 8, 12, 7))
            or type(config[8]) not in (int, float) or not 0 <= config[8] <= 1
            or config[9] not in ("1", "2")
            or not sizes([initial, speakers, gin], (512, 65536, 512))
            or not 1 <= len(kernels) == len(dilations) <= 3
            or not sizes(kernels, [11] * len(kernels))
            or not all(sizes(d, [16] * 3) for d in dilations)
            or not 3 <= len(rates) <= 5 or not sizes(rates, [16] * len(rates))
            or not sizes(widths, [32] * len(rates))
            or any(k < r or (k - r) % 2 for k, r in zip(widths, rates))
            or math.prod(rates) * 100 != sr):
        raise ValueError("Invalid RVC network configuration")
    return _metadata(256 if version == "v1" else 768, bool(f0), sr)


def load_checkpoint(source: Path):
    """Shared, weights-only checkpoint loader for inference and conversion."""
    if not 0 < source.stat().st_size <= _LIMIT:
        raise ValueError("Invalid RVC conversion request")

    import torch

    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > _LIMIT:
                raise ValueError("Oversized checkpoint")
    cpt = torch.load(source, map_location="cpu", weights_only=True)
    metadata = _checkpoint_metadata(cpt)
    if any(not isinstance(weight, torch.Tensor) or weight.layout != torch.strided
           or weight.dtype not in (torch.float16, torch.float32)
           for weight in cpt["weight"].values()):
        raise ValueError("Unsupported RVC weight type")
    return cpt, metadata


def convert_onnx(source: Path, destination: Path, precision: str = "fp32") -> None:
    """Export using CPU only. The caller validates before publishing."""
    if precision not in ("fp16", "fp32"):
        raise ValueError("Invalid RVC conversion request")
    if destination.exists():
        raise FileExistsError(destination)
    cpt, metadata = load_checkpoint(source)
    from .export import export_graph

    with io.BytesIO() as buffer:
        export_graph(cpt, buffer, precision == "fp16", metadata)
        model = onnx.load_model_from_string(buffer.getvalue())
    model.metadata_props.add(key="metadata", value=json.dumps(metadata))
    with destination.open("xb") as target:
        onnx.save(model, target)
