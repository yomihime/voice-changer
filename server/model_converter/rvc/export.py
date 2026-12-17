import inspect

import torch

from .SynthesizerTrnMs256NSFsid_ONNX import (
    SynthesizerTrnMs256NSFsid_ONNX,
)
from .SynthesizerTrnMs256NSFsid_nono_ONNX import (
    SynthesizerTrnMs256NSFsid_nono_ONNX,
)
from .SynthesizerTrnMs768NSFsid_ONNX import (
    SynthesizerTrnMs768NSFsid_ONNX,
)
from .SynthesizerTrnMs768NSFsid_nono_ONNX import (
    SynthesizerTrnMs768NSFsid_nono_ONNX,
)
from .SynthesizerTrnMsNSFsidNono_webui_ONNX import (
    SynthesizerTrnMsNSFsidNono_webui_ONNX,
)
from .SynthesizerTrnMsNSFsid_webui_ONNX import (
    SynthesizerTrnMsNSFsid_webui_ONNX,
)


def inference_model(cpt, is_half, metadata, *, device="cpu"):
    if metadata["modelType"] == "pyTorchRVC":
        net_g_onnx = SynthesizerTrnMs256NSFsid_ONNX(*cpt["config"], is_half=is_half)
    elif metadata["modelType"] == "pyTorchWebUI":
        net_g_onnx = SynthesizerTrnMsNSFsid_webui_ONNX(**cpt["params"], is_half=is_half)
    elif metadata["modelType"] == "pyTorchRVCNono":
        net_g_onnx = SynthesizerTrnMs256NSFsid_nono_ONNX(*cpt["config"])
    elif metadata["modelType"] == "pyTorchWebUINono":
        net_g_onnx = SynthesizerTrnMsNSFsidNono_webui_ONNX(**cpt["params"])
    elif metadata["modelType"] == "pyTorchRVCv2":
        net_g_onnx = SynthesizerTrnMs768NSFsid_ONNX(*cpt["config"], is_half=is_half)
    elif metadata["modelType"] == "pyTorchRVCv2Nono":
        net_g_onnx = SynthesizerTrnMs768NSFsid_nono_ONNX(*cpt["config"])
    else:
        raise ValueError("Unsupported RVC model type")

    # Training-only posterior encoder is absent from inference checkpoints.
    del net_g_onnx.enc_q
    weights = {k: v for k, v in cpt["weight"].items() if not k.startswith("enc_q.")}
    net_g_onnx.load_state_dict(weights, strict=True)
    net_g_onnx.eval()
    # Fold in float32 before casting. Otherwise every block normalizes all
    # decoder weights on providers without a half-precision ReduceL2 fold.
    net_g_onnx.dec.remove_weight_norm()
    net_g_onnx.flow.remove_weight_norm()
    net_g_onnx.to(device)
    if is_half:
        net_g_onnx = net_g_onnx.half()

    return net_g_onnx


def export_graph(cpt, output_model, is_half, metadata, *, device="cpu"):
    net_g_onnx = inference_model(cpt, is_half, metadata, device=device)
    # Trace just above the encoder's 11-frame relative attention window.
    frames = 12
    dtype = torch.float16 if is_half else torch.float32
    feats = torch.zeros(1, frames, metadata["embChannels"], dtype=dtype, device=device)
    p_len = torch.tensor([frames], device=device)
    sid = torch.tensor([0], device=device)
    axes = {"feats": {1: "frames"}, "audio": {0: "samples"}}
    if metadata["f0"] is True:
        pitch = torch.zeros(1, frames, dtype=torch.int64, device=device)
        pitchf = torch.full((1, frames), 120.0, dtype=torch.float32, device=device)
        input_names = ["feats", "p_len", "pitch", "pitchf", "sid"]
        inputs = (feats, p_len, pitch, pitchf, sid)
        axes.update(pitch={1: "frames"}, pitchf={1: "frames"})
    else:
        input_names = ["feats", "p_len", "sid"]
        inputs = (feats, p_len, sid)

    torch.onnx.export(
        net_g_onnx,
        inputs,
        output_model,
        dynamic_axes=axes,
        do_constant_folding=False,
        opset_version=17,
        verbose=False,
        input_names=input_names,
        output_names=["audio"],
        **({"dynamo": False} if "dynamo" in inspect.signature(torch.onnx.export).parameters else {}),
    )
