"""RVC ONNX explicit sources for rolling inference. Requires only ONNX."""
import json
from pathlib import Path


def prepare_stream_graph(source, destination):
    import onnx
    from onnx import TensorProto, helper

    graph_model = onnx.load(source, load_external_data=False)
    graph = graph_model.graph
    meta = {p.key: p.value for p in graph_model.metadata_props}
    info = json.loads(meta.get("metadata", "{}"))
    if (any(t.data_location == TensorProto.EXTERNAL for t in graph.initializer)
            or info.get("samplingRate") != 48000 or info.get("embChannels") != 768
            or info.get("f0") is not True
            or {p.name for p in graph.input} != {"feats", "p_len", "pitch", "pitchf", "sid"}):
        raise ValueError("Expected a self-contained 48 kHz RVC v2 F0 export")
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
    for name, shape in (("noise", [1, 192, "frames"]), ("excitation", [1, "samples", 1]),
                        ("phase", [1, 1, 1])):
        graph.input.append(helper.make_tensor_value_info(name, TensorProto.FLOAT, shape))
    # Preserve the existing source scales and pitch interpolator. The rolling
    # phase offset is in radians, added after the graph's phase integration.
    updated = []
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
    payload = graph_model.SerializeToString()
    with Path(destination).open("xb") as out:
        out.write(payload)
