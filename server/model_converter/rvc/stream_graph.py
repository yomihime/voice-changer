"""RVC ONNX explicit sources for rolling inference. Requires only ONNX."""
import json
from pathlib import Path


def prepare_stream_graph(source, destination):
    import onnx
    graph_model = onnx.load(source, load_external_data=False)
    prepare_stream_model(graph_model)
    payload = graph_model.SerializeToString()
    with Path(destination).open("xb") as out:
        out.write(payload)


def prepare_stream_model(graph_model):
    """Add explicit sources in place. A failed conversion must discard the model."""
    import onnx
    from onnx import TensorProto, helper

    graph = graph_model.graph
    meta = {p.key: p.value for p in graph_model.metadata_props}
    info = json.loads(meta.get("metadata", "{}"))
    if (any(t.data_location == TensorProto.EXTERNAL for t in graph.initializer)
            or info.get("samplingRate") not in (32000, 40000, 48000) or info.get("embChannels") != 768
            or info.get("f0") is not True
            or {p.name for p in graph.input} != {"feats", "p_len", "pitch", "pitchf", "sid"}):
        raise ValueError("Expected a self-contained RVC v2 F0 export")
    prefix = "/dec/m_source/l_sin_gen/"
    sources = {"/RandomNormalLike": "noise", prefix + "RandomNormalLike": "excitation"}
    nodes = {n.name: n for n in graph.node}
    for name in sources:
        if name not in nodes or nodes[name].op_type != "RandomNormalLike":
            raise ValueError("Unsupported latent or excitation noise source")
        attrs = {a.name: helper.get_attribute_value(a) for a in nodes[name].attribute}
        if attrs.get("mean", 0) != 0 or attrs.get("scale", 1) != 1 or attrs.get("dtype", 1) != 1:
            raise ValueError("Expected standard normal FP32 noise")
    phase = prefix + "RandomUniformLike"
    sine = prefix + "Sin"
    if (phase not in nodes or nodes[phase].op_type != "RandomUniformLike"
            or sine not in nodes or nodes[sine].op_type != "Sin"
            or sum(n.op_type.startswith("Random") for n in graph.node) != 3):
        raise ValueError("Unsupported oscillator export")
    # A previously imported decoder may already have a fixed input length.
    dims = next(p for p in graph.input if p.name == "feats").type.tensor_type.shape.dim
    if len(dims) != 3:
        raise ValueError("Expected a rank-three RVC feature input")
    frames = dims[1].dim_value
    for name, shape in (("noise", [1, 192, frames or "frames"]),
                        ("excitation", [1, frames * 480 if frames else "samples", 1]),
                        ("phase", [1, 1, 1])):
        graph.input.append(helper.make_tensor_value_info(name, TensorProto.FLOAT, shape))
    # Preserve the existing source scales and pitch interpolator. The rolling
    # phase offset is in radians, added after the graph's phase integration.
    updated = []
    hop = info["samplingRate"] // 100
    if hop != 480:
        # The lane advances its white noise on a 48 kHz clock. Select independent
        # samples within each hop so successive overlapping windows agree exactly.
        def constant(name, values):
            tensor = helper.make_tensor(name, TensorProto.INT64, [len(values)], values)
            updated.append(helper.make_node("Constant", [], [name], value=tensor))
        constant("vc_grid_shape", [1, -1, 480])
        constant("vc_samples", [i * 480 // hop for i in range(hop)])
        constant("vc_flat_shape", [1, -1, 1])
        updated.extend([
            helper.make_node("Reshape", ["excitation", "vc_grid_shape"], ["vc_excitation_grid"]),
            helper.make_node("Gather", ["vc_excitation_grid", "vc_samples"], ["vc_noise"], axis=2),
            helper.make_node("Reshape", ["vc_noise", "vc_flat_shape"], ["vc_flat_noise"]),
        ])
        sources[prefix + "RandomNormalLike"] = "vc_flat_noise"
    for node in graph.node:
        if node.name in sources:
            updated.append(helper.make_node("Identity", [sources[node.name]], list(node.output)))
        elif node.name == phase:
            graph.initializer.append(helper.make_tensor(node.output[0], TensorProto.FLOAT, [1, 1], [0.]))
        else:
            if node.name == sine:
                updated.append(helper.make_node("Add", [node.input[0], "phase"], ["hybrid_phase"]))
                node.input[0] = "hybrid_phase"
            updated.append(node)
    del graph.node[:]
    # Replacing the generators also removes the only consumer of some
    # shape subgraphs. Do not ship unused operators in a library import.
    needed = {port.name for port in graph.output}
    kept = []
    for node in reversed(updated):
        if needed.intersection(node.output):
            kept.append(node)
            needed.update(node.input)
    graph.node.extend(reversed(kept))
    onnx.checker.check_model(graph_model)
