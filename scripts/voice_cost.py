"""Normalized RVC core MACs for the score v2 200 ms workload, before backend fusion."""
import argparse
import json
import math
import sys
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


def graphs(pretrain, decoder):
    import openvino as ov

    core = ov.Core()
    vec = core.read_model(pretrain / "content_vec_500.onnx")
    f0 = core.read_model(pretrain / "rmvpe.onnx")
    # Use the same L12 and pitch networks as cost proxies for the Torch front ends.
    result = {}
    for name, audio, pitch in (("legacy", 52800, 4800), ("official", 52960, 4960),
                               ("hybrid", 52960, 10080)):
        vec.reshape({"audio": [1, audio]})
        f0.reshape({"waveform": [1, pitch], "threshold": [1]})
        units = ov.Model([vec.output("unit12")], vec.get_parameters())
        result[name] = dict(vec=graph_mac(units), f0=graph_mac(f0))
    model = core.read_model(decoder)
    model.reshape(dict(feats=[1, 60, 768], p_len=[1], pitch=[1, 60], pitchf=[1, 60],
                       sid=[1], noise=[1, 192, 60], excitation=[1, 28800, 1], phase=[1, 1, 1]))
    result["hybrid"]["rvc"] = graph_mac(model)
    return result


def decoders(checkpoint):
    import torch
    from torch.utils._python_dispatch import TorchDispatchMode

    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "server"), str(root)]
    from voice_changer.RVC.inferencer.rvc_models.infer_pack.models import SynthesizerTrnMs768NSFsid as Legacy
    from third_party.rvc.infer.module.models import SynthesizerTrnMs768NSFsid as Official

    class Trace(TorchDispatchMode):
        mac = 0

        def __torch_dispatch__(self, func, types, args=(), kwargs=None):
            out = func(*args, **(kwargs or {}))
            name = str(func).split(".")[1]
            if name in ("mm", "bmm", "addmm", "baddbmm"):
                self.mac += out.numel() * args[int("add" in name)].shape[-1]
            elif name in ("convolution", "_convolution"):
                self.mac += (args[0] if args[6] else out).numel() * math.prod(args[1].shape[1:])
            elif name.startswith("_scaled_dot_product"):
                q, k, v = args[:3]
                self.mac += math.prod(q.shape[:-1]) * k.shape[-2] * (q.shape[-1] + v.shape[-1])
            return out

    torch.set_num_threads(2)
    data = torch.load(checkpoint, map_location="cpu", weights_only=True)
    cfg = data["config"]
    if int(cfg[-1]) != 48000 or data.get("version") != "v2" or not data.get("f0", 1):
        raise ValueError("Expected 48 kHz RVC v2 with F0")
    cfg[-3] = data["weight"]["emb_g.weight"].shape[0]
    result = {}
    for name, cls, frames, options in (
        ("legacy", Legacy, 328, dict(convert_length=14400)),
        ("official", Official, 331, dict(skip_head=300, return_length=31, return_length2=31)),
    ):
        model = cls(*cfg, is_half=False).eval()
        model.load_state_dict(data["weight"], strict=False)
        trace = Trace()
        with torch.no_grad(), trace:
            model.infer(torch.zeros(1, frames, 768), torch.tensor([frames]),
                        torch.ones(1, frames, dtype=torch.long), torch.full((1, frames), 200.),
                        torch.tensor([0]), **options)
        result[name] = trace.mac
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pretrain", type=Path)
    parser.add_argument("--onnx", type=Path)
    parser.add_argument("--pth", type=Path)
    args = parser.parse_args()
    # Allow separate OpenVINO and Torch environments.
    result = {}
    if args.onnx and args.pretrain:
        result["graph_mac"] = graphs(args.pretrain, args.onnx)
    if args.pth:
        result["decoder_mac"] = decoders(args.pth)
    if not result or bool(args.onnx) != bool(args.pretrain):
        parser.error("Use --pretrain DIR --onnx FILE and/or --pth FILE")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
