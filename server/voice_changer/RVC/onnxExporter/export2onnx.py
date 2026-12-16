import json
import os
import torch
import onnx
from const import TMP_DIR
from data.ModelSlot import RVCModelSlot
from voice_changer.RVC.deviceManager.DeviceManager import DeviceManager
from model_converter.rvc.export import (
    export_graph,
    SynthesizerTrnMs256NSFsid_nono_ONNX,
    SynthesizerTrnMs256NSFsid_ONNX,
    SynthesizerTrnMs768NSFsid_nono_ONNX,
    SynthesizerTrnMs768NSFsid_ONNX,
    SynthesizerTrnMsNSFsid_webui_ONNX,
    SynthesizerTrnMsNSFsidNono_webui_ONNX,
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
