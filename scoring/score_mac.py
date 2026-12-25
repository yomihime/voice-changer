"""Estimate MACs of fixed-shape core operations before backend fusion."""
import argparse
import json
import math
from pathlib import Path


def graph_mac(model):
    total = 0
    for op in model.get_ordered_ops():
        kind = op.get_type_name()
        if kind not in ("Convolution", "GroupConvolution", "ConvolutionBackpropData",
                        "MatMul", "GRUSequence"):
            continue
        inputs = [list(t.shape) for t in op.input_values()]
        a, w = inputs[:2]
        y = list(op.output(0).shape)
        if kind == "ConvolutionBackpropData":
            total += math.prod(a) * math.prod(w[1:])
        elif kind == "GRUSequence":
            total += a[0] * a[1] * (math.prod(inputs[3]) + math.prod(inputs[4]))
        elif kind == "MatMul":
            total += math.prod(y) * a[-2 if op.get_attributes()["transpose_a"] else -1]
        else:
            total += math.prod(y) * math.prod(w[2 if kind == "GroupConvolution" else 1:])
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="+", type=Path, help="Static ONNX or OpenVINO IR graphs for one block")
    args = parser.parse_args()
    try:
        import openvino as ov
    except ImportError:
        parser.error("Graph analysis requires the optional openvino package")
    core = ov.Core()
    parts = []
    for path in args.models:
        if path.suffix.lower() not in (".onnx", ".xml"):
            parser.error("Use a fixed-shape ONNX or IR (.xml) graph")
        try:
            model = core.read_model(path)
            if model.is_dynamic():
                parser.error(f"Export with fixed input shapes first: {path}")
            count = graph_mac(model)
        except (RuntimeError, ValueError, TypeError) as exc:
            parser.error(str(exc))
        if count <= 0:
            parser.error(f"No supported operations: {path}")
        parts.append({"graph": path.name, "mac": count})
    print(json.dumps({"mac": sum(row["mac"] for row in parts), "parts": parts}, indent=2))


if __name__ == "__main__":
    main()
