"""Normalized RVC core MACs for the 200 ms workload, before backend fusion."""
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


def graphs(pretrain, decoder, *, comparison=False):
    import openvino as ov

    core = ov.Core()
    vec = core.read_model(pretrain / "content_vec_500.onnx")
    f0 = core.read_model(pretrain / "rmvpe.onnx")
    # Use the same L12 and pitch networks as cost proxies for the Torch front ends.
    result = {}
    # V3 sees context + chunk + fade + SOLA = 3290 ms. Its rolling
    # pitch network rounds the 200 ms block plus 50 ms up to 32 frames.
    first = ("vcc-v3", 52640, 4960) if comparison else ("legacy", 52800, 4800)
    for name, audio, pitch in (first, ("official", 52960, 4960), ("hybrid", 52960, 10080)):
        vec.reshape({"audio": [1, audio]})
        f0.reshape({"waveform": [1, pitch], "threshold": [1]})
        units = ov.Model([vec.output("unit12")], vec.get_parameters())
        result[name] = dict(vec=graph_mac(units), f0=graph_mac(f0))
    if comparison:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        for tier in "AEDFG":
            win = comparison_window(tier)
            f0.reshape({"waveform": [1, win.pitch_window * 160], "threshold": [1]})
            result["torch-" + tier.lower()] = dict(vec=result["hybrid"]["vec"], f0=graph_mac(f0))
        if decoder:
            from hybrid import rtx, runtime
            for tier in "AEDFG":
                win = comparison_window(tier, rtx=True)
                frames = win.decoder_graph_frames
                # Count the actual trimmed decoder. The precision casts
                # don't change MACs, but history and RMVPE windows do.
                level = {"A": "a", "E": None, "D": "d", "F": "d", "G": "g"}[tier]
                source = rtx.stage_source(runtime, "rvc", decoder, frames, win.waveform, level)
                model, _, _ = runtime.read_model(core, "rvc", source, frames)
                count = dict(result["torch-" + tier.lower()], rvc=graph_mac(model))
                if win.pitch_window != comparison_window(tier).pitch_window:
                    f0.reshape({"waveform": [1, win.pitch_window * 160], "threshold": [1]})
                    count["f0"] = graph_mac(f0)
                path = pretrain / "content_vec_500.onnx"
                query = rtx.query_level("cuda-all-" + tier.lower(), path, win.graph_frames, frames, win.waveform)
                if query:
                    source = rtx.stage_source(runtime, "vec", path, win.graph_frames, None, query)
                    model, _, _ = runtime.read_model(core, "vec", source, win.graph_frames)
                    count["vec"] = graph_mac(model)
                result["rtx-" + tier.lower()] = count
        return result
    model = core.read_model(decoder)
    model.reshape(dict(feats=[1, 60, 768], p_len=[1], pitch=[1, 60], pitchf=[1, 60],
                       sid=[1], noise=[1, 192, 60], excitation=[1, 28800, 1], phase=[1, 1, 1]))
    result["hybrid"]["rvc"] = graph_mac(model)
    return result


def comparison_window(tier, *, rtx=False):
    from hybrid.runtime import short_pitch_enabled
    from hybrid.stream import TIER_HISTORY_MS, Window

    win = Window(9600, 144000, 3840, TIER_HISTORY_MS[tier] * 48, fast_waveform=tier == "G",
                 short_pitch_tier=tier if short_pitch_enabled(tier, rtx=rtx) else None)
    if win.full != 331 or win.pitch_window not in (31, 63):
        raise ValueError("Recheck the comparison front-end geometry.")
    return win


def decoders(checkpoint, *, comparison=False):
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
    # rvcn uses the Official cropping geometry: encode the whole window,
    # keep 24 extra flow frames and synthesize only the requested tail.
    first = (("vcc-v3", Official, 329, dict(skip_head=300, return_length=29, return_length2=29))
             if comparison else ("legacy", Legacy, 328, dict(convert_length=14400)))
    for name, cls, frames, options in (
        first,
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
    if comparison:
        from hybrid.torch_backend import _decoder

        for tier in "AEDFG":
            win = comparison_window(tier)
            # Precision alone does not change MACs, but A's strict path
            # crops the flow input while retaining the full content encoder.
            run, _ = _decoder(checkpoint, torch.device("cpu"), None, win.waveform,
                              cuda_graph=True, strict=tier == "A")
            n = win.decoded
            trace = Trace()
            with torch.no_grad(), trace:
                run(torch.zeros(1, n, 768), torch.tensor([n]), torch.tensor([0]),
                    torch.ones(1, n, dtype=torch.long), torch.full((1, n), 200.),
                    torch.zeros(1, 192, n), torch.zeros(1, win.waveform * 480, 1), torch.zeros(1, 1, 1))
            result["torch-" + tier.lower()] = trace.mac
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pretrain", type=Path)
    parser.add_argument("--onnx", type=Path)
    parser.add_argument("--pth", type=Path)
    parser.add_argument("--comparison", action="store_true",
                        help="README workload: VCC v3, Official and Hybrid A/E/D/F/G (200/3000/80 ms). "
                             "Add --onnx with --pretrain for the Hybrid RTX decoder.")
    args = parser.parse_args()
    # Allow separate OpenVINO and Torch environments.
    result = {}
    if args.comparison and args.onnx and not args.pretrain:
        parser.error("--comparison --onnx requires --pretrain")
    if args.pretrain and (args.onnx or args.comparison):
        result["graph_mac"] = graphs(args.pretrain, args.onnx, comparison=args.comparison)
    if args.pth:
        result["decoder_mac"] = decoders(args.pth, comparison=args.comparison)
    if not result or (not args.comparison and bool(args.onnx) != bool(args.pretrain)):
        parser.error("Use --pretrain DIR --onnx FILE and/or --pth FILE")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
