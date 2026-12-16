"""Inspect staged desktop imports without initializing a model or a device."""

import struct
import zipfile
from pathlib import PureWindowsPath

from const import EnumInferenceTypes
from data.ModelSlot import RVCModelSlot


formats = ("pth", "onnx")
STANDARD_TYPES = (
    EnumInferenceTypes.pyTorchRVC.value, EnumInferenceTypes.pyTorchRVCNono.value,
    EnumInferenceTypes.pyTorchRVCv2.value, EnumInferenceTypes.pyTorchRVCv2Nono.value,
)


def official_onnx(params):
    return (params.get("isONNX") is True and params.get("embChannels") == 768
            and params.get("version") in ("v2.1", "v2.2") and type(params.get("f0")) is bool
            and params.get("samplingRate") in (32000, 40000, 48000)
            and params.get("modelType") == (EnumInferenceTypes.onnxRVC.value if params["f0"]
                                             else EnumInferenceTypes.onnxRVCNono.value)
            and params.get("embOutputLayer") == 12 and params.get("useFinalProj") is False
            and PureWindowsPath(params.get("modelFile", "")).suffix.lower() == ".onnx")


def describe(params, indexed, backend):
    """Use catalog metadata only. Browsing must never initialize an inference session."""
    extension = PureWindowsPath(params["modelFile"]).suffix.lower()[1:]
    if extension not in formats or bool(params.get("isONNX")) != (extension == "onnx"):
        raise ValueError("Inconsistent model format")
    version = params.get("version", "v2")
    precision = params.get("precision", "auto") if extension == "onnx" else "auto"
    f0 = params.get("f0", True)
    standard = extension == "pth" and params.get("modelType") in STANDARD_TYPES
    convertible = (standard and backend == "legacy" and version in ("v1", "v2")
                   and params.get("samplingRate") in (32000, 40000, 48000))
    return {
        "family": "RVC", "format": extension, "version": version,
        "precision": precision if precision in ("fp16", "fp32", "int8") else "auto",
        "backends": ["legacy", "official"] if standard or official_onnx(params) else ["legacy"],
        "parameters": [key for key, enabled in (
            ("pitch", f0), ("index", indexed), ("protect", backend == "legacy" and f0 and indexed), ("detector", f0)
        ) if enabled],
        "convertTo": ["fp32", "fp16", "int8"] if convertible else [],
    }


def inspect_model(path):
    if path.suffix.lower() == ".onnx":
        from voice_changer.RVC.onnx_tools import inspect_onnx

        return inspect_onnx(path, hybrid=True)
    if path.suffix.lower() != ".pth":
        raise ValueError("Unsupported RVC format")
    import torch
    from voice_changer.RVC.RVCModelSlotGenerator import RVCModelSlotGenerator

    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 512 * 1024**2:
                raise ValueError("Oversized checkpoint")
    # Do not retry with unrestricted pickle, even for older checkpoints.
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    config = checkpoint["config"]
    version = checkpoint.get("version", "v1")
    if (version not in ("v1", "v2") or checkpoint["f0"] not in (0, 1)
            or not isinstance(config, (list, tuple)) or len(config) != 18
            or type(config[-1]) is not int or not 8000 <= config[-1] <= 96000):
        raise ValueError("Unsupported RVC configuration")
    weights = checkpoint["weight"]
    phone = weights["enc_p.emb_phone.weight"]
    speakers = weights["emb_g.weight"]
    if (not all(isinstance(value, torch.Tensor) for value in weights.values())
            or phone.ndim != 2 or phone.shape != (config[3], 256 if version == "v1" else 768)
            or speakers.ndim != 2 or speakers.shape != (config[-3], config[-2])
            or not speakers.numel() or not phone.numel()):
        raise ValueError("Invalid RVC weights")
    slot = RVCModelSlot(modelFile=path.name, version=version)
    slot = RVCModelSlotGenerator.from_checkpoint(checkpoint, slot)
    # Partial legacy checkpoints can be registered but cannot be exported.
    slot.can_prepare_stream = "dec.conv_pre.weight" in weights
    return slot


def validate_calibration(path):
    from voice_changer.RVC.int8_export import read_pcm

    read_pcm(path)


def convert(source, destination, precision, params, calibration=None):
    from voice_changer.RVC.onnx_tools import convert_onnx, inspect_onnx

    if calibration is None:
        convert_onnx(source, destination, precision)
    else:
        convert_onnx(source, destination, precision, calibration=calibration)
    model = inspect_onnx(destination)
    if (not model.isONNX or model.precision != precision or model.modelFile != destination.name
            or any(getattr(model, key) != params.get(key) for key in ("samplingRate", "embChannels", "f0"))):
        raise ValueError("Converted RVC model does not match the source catalog")
    for key in ("credit", "termsOfUseUrl", "speakers", "defaultTune", "defaultIndexRatio", "defaultProtect"):
        if key in params:
            setattr(model, key, params[key])
    return model


def inspect_retrieval(path, model):
    inspect_index(path, model.embChannels)
    model.indexFile = path.name


def inspect_index(path, channels):
    """Check the RVC FlatL2/IVFFlat envelope before any native FAISS load.

    Only support in-memory arrays. In particular, a submitted index must
    never tell FAISS to open a separate on-disk inverted-list file.
    """
    size = path.stat().st_size
    with path.open("rb") as stream:
        def unpack(fmt):
            return struct.unpack(fmt, stream.read(struct.calcsize(fmt)))

        def header():
            kind, dim, count, trained, metric = unpack("<4siq16xBi")
            if dim != channels or not 0 < count <= size // (4 * channels) or trained != 1 or metric != 1:
                raise ValueError("Invalid dimensions or metric")
            return kind, count

        kind, count = header()
        if kind == b"IxF2":
            if unpack("<Q")[0] != count * channels or stream.tell() + count * channels * 4 != size:
                raise ValueError("Invalid flat index")
            return
        if kind != b"IwFl":
            raise ValueError("Unsupported index")
        lists, probes = unpack("<QQ")
        if (not 1 <= probes <= lists <= count or header() != (b"IxF2", lists)
                or unpack("<Q")[0] != lists * channels):
            raise ValueError("Invalid quantizer")
        stream.seek(lists * channels * 4, 1)
        direct, entries, storage, nlist, width, encoding, length = unpack("<BQ4sQQ4sQ")
        if (direct or entries or storage != b"ilar" or nlist != lists or width != channels * 4
                or length > lists or encoding not in (b"full", b"sprs")
                or (encoding == b"full" and length != lists)
                or (encoding == b"sprs" and length % 2)):
            raise ValueError("Invalid inverted lists")
        numbers = unpack(f"<{length}Q")
        if encoding == b"sprs":
            keys = numbers[::2]
            if any(key >= lists for key in keys) or len(set(keys)) != len(keys):
                raise ValueError("Invalid list numbers")
            numbers = numbers[1::2]
        if sum(numbers) != count or stream.tell() + count * (width + 8) != size:
            raise ValueError("Invalid index length")
