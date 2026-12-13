import inspect
import json
import os
import torch
import onnx
from const import TMP_DIR, EnumInferenceTypes
from data.ModelSlot import RVCModelSlot
from voice_changer.RVC.deviceManager.DeviceManager import DeviceManager
from voice_changer.RVC.onnxExporter.SynthesizerTrnMs256NSFsid_ONNX import (
    SynthesizerTrnMs256NSFsid_ONNX,
)
from voice_changer.RVC.onnxExporter.SynthesizerTrnMs256NSFsid_nono_ONNX import (
    SynthesizerTrnMs256NSFsid_nono_ONNX,
)
from voice_changer.RVC.onnxExporter.SynthesizerTrnMs768NSFsid_ONNX import (
    SynthesizerTrnMs768NSFsid_ONNX,
)
from voice_changer.RVC.onnxExporter.SynthesizerTrnMs768NSFsid_nono_ONNX import (
    SynthesizerTrnMs768NSFsid_nono_ONNX,
)
from voice_changer.RVC.onnxExporter.SynthesizerTrnMsNSFsidNono_webui_ONNX import (
    SynthesizerTrnMsNSFsidNono_webui_ONNX,
)
from voice_changer.RVC.onnxExporter.SynthesizerTrnMsNSFsid_webui_ONNX import (
    SynthesizerTrnMsNSFsid_webui_ONNX,
)
from voice_changer.VoiceChangerParamsManager import VoiceChangerParamsManager


def export2onnx(gpu: int, modelSlot: RVCModelSlot):
    vcparams = VoiceChangerParamsManager.get_instance().params
    modelFile = os.path.join(vcparams.model_dir, str(modelSlot.slotIndex), os.path.basename(modelSlot.modelFile))

    output_file = os.path.splitext(os.path.basename(modelFile))[0] + ".onnx"
    output_file_simple = os.path.splitext(os.path.basename(modelFile))[0] + "_simple.onnx"
    output_path = os.path.join(TMP_DIR, output_file)
    output_path_simple = os.path.join(TMP_DIR, output_file_simple)
    metadata = {
        "application": "VC_CLIENT",
        "version": "2.1",
        "modelType": modelSlot.modelType,
        "samplingRate": modelSlot.samplingRate,
        "f0": modelSlot.f0,
        "embChannels": modelSlot.embChannels,
        "embedder": modelSlot.embedder,
        "embOutputLayer": modelSlot.embOutputLayer,
        "useFinalProj": modelSlot.useFinalProj,
    }
    gpuMomory = DeviceManager.get_instance().getDeviceMemory(gpu)
    print(f"[Voice Changer] exporting onnx... gpu_id:{gpu} gpu_mem:{gpuMomory}")

    if gpuMomory > 0:
        _export2onnx(modelFile, output_path, output_path_simple, True, metadata)
    else:
        print("[Voice Changer] Warning!!! onnx export with float32. maybe size is doubled.")
        _export2onnx(modelFile, output_path, output_path_simple, False, metadata)
    return output_file_simple


def _export2onnx(input_model, output_model, output_model_simple, is_half, metadata):
    from onnxsim import simplify

    cpt = torch.load(input_model, map_location="cpu", weights_only=True)
    export_graph(cpt, output_model, is_half, metadata, device="cuda:0" if is_half else "cpu")
    model_simp, check = simplify(onnx.load(output_model, load_external_data=False))
    if not check:
        raise ValueError("Invalid simplified ONNX")
    model_simp.metadata_props.add(key="metadata", value=json.dumps(metadata))
    onnx.save(model_simp, output_model_simple)


def export_graph(cpt, output_model, is_half, metadata, *, device="cpu"):
    if metadata["modelType"] == EnumInferenceTypes.pyTorchRVC.value:
        net_g_onnx = SynthesizerTrnMs256NSFsid_ONNX(*cpt["config"], is_half=is_half)
    elif metadata["modelType"] == EnumInferenceTypes.pyTorchWebUI.value:
        net_g_onnx = SynthesizerTrnMsNSFsid_webui_ONNX(**cpt["params"], is_half=is_half)
    elif metadata["modelType"] == EnumInferenceTypes.pyTorchRVCNono.value:
        net_g_onnx = SynthesizerTrnMs256NSFsid_nono_ONNX(*cpt["config"])
    elif metadata["modelType"] == EnumInferenceTypes.pyTorchWebUINono.value:
        net_g_onnx = SynthesizerTrnMsNSFsidNono_webui_ONNX(**cpt["params"])
    elif metadata["modelType"] == EnumInferenceTypes.pyTorchRVCv2.value:
        net_g_onnx = SynthesizerTrnMs768NSFsid_ONNX(*cpt["config"], is_half=is_half)
    elif metadata["modelType"] == EnumInferenceTypes.pyTorchRVCv2Nono.value:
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
