"""One-shot CPU calibration. Never attach to the live voice or device managers."""

import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile


def read_pcm(path: Path):
    """Accept one bounded RIFF PCM16 stream. Reject inconsistent frame counts."""
    limit = 16 * 1024**2
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if (not 44 <= len(data) <= limit or data[:4] != b"RIFF" or data[8:12] != b"WAVE"
            or int.from_bytes(data[4:8], "little") != len(data) - 8):
        raise ValueError("Invalid calibration WAV")
    offset = 12
    fmt = pcm = None
    for _ in range(128):
        if offset + 8 > len(data):
            break
        tag, size = struct.unpack_from("<4sI", data, offset)
        offset += 8
        end = offset + size
        if end > len(data):
            raise ValueError("Truncated calibration WAV")
        if tag == b"fmt ":
            if fmt is not None or size < 16:
                raise ValueError("Invalid calibration format")
            fmt = struct.unpack_from("<HHIIHH", data, offset)
            code, channels, rate, byte_rate, stride, bits = fmt
            if code == 1 and size != 16 and (size != 18 or data[offset + 16:end] != b"\0\0"):
                raise ValueError("Invalid PCM format length")
            if code == 0xFFFE and size == 40:
                # WAVE_FORMAT_EXTENSIBLE with 16 valid bits and PCM subtype.
                if (data[offset + 16:offset + 20] == b"\x16\x00\x10\x00"
                        and data[offset + 24:end] == bytes.fromhex("0100000000001000800000aa00389b71")):
                    code = 1
            if (code != 1 or channels not in (1, 2) or bits != 16 or stride != channels * 2
                    or not 16000 <= rate <= 96000 or byte_rate != stride * rate):
                raise ValueError("Calibration requires mono/stereo 16-bit PCM at 16–96 kHz")
        elif tag == b"data":
            if fmt is None or pcm is not None or size % stride or not 3 * byte_rate <= size <= 30 * byte_rate:
                raise ValueError("Calibration requires 3–30 seconds of PCM")
            pcm = memoryview(data)[offset:end]
        offset = end + size % 2
    if offset != len(data) or pcm is None:
        raise ValueError("Invalid calibration chunks")
    return pcm, channels, rate


def convert_int8(source: Path, destination: Path, calibration: Path):
    from voice_changer.VoiceChangerParamsManager import VoiceChangerParamsManager

    read_pcm(calibration)
    params = VoiceChangerParamsManager.get_instance().params
    if not params or not Path(params.hubert_base).is_file():
        raise ValueError("Missing HuBERT calibration weights")
    rmvpe = getattr(params, "rmvpe_onnx", None)
    # Resolve the configured DataDir paths before switching to the disposable
    # working directory. Do not inherit a model slot, settings or Python path.
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".int8-") as temp:
        folder = Path(temp).resolve()
        env = dict(os.environ, CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS="4", MKL_NUM_THREADS="4",
                   OPENBLAS_NUM_THREADS="4", NUMBA_CACHE_DIR=str(folder / "numba"),
                   TMP=str(folder), TEMP=str(folder), TMPDIR=str(folder))
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        subprocess.run(
            [sys.executable, "-I", "-B", "-W", "ignore", str(Path(__file__).resolve()), str(source.resolve()),
             str(calibration.resolve()), str(Path(params.hubert_base).resolve()),
             str(Path(rmvpe).resolve()) if rmvpe else ""],
            check=True, timeout=180, cwd=folder, env=env, creationflags=flags,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        )
        with (folder / "static.onnx").open("rb") as src, destination.open("xb") as dst:
            shutil.copyfileobj(src, dst)


def _feeds(slot, calibration, hubert, rmvpe):
    import numpy as np
    import soxr
    import torch
    from voice_changer.RVC.embedder.FairseqHubert import FairseqHubert
    from voice_changer.RVC.pipeline.Pipeline import Pipeline
    from voice_changer.RVC.pitchExtractor.RMVPEOnnxPitchExtractor import RMVPEOnnxPitchExtractor

    pcm, channels, rate = read_pcm(calibration)
    mono = np.frombuffer(pcm, dtype="<i2").reshape(-1, channels).mean(axis=1, dtype=np.float32) / 32768
    audio = soxr.resample(mono, rate, 16000)
    # Sample at most 12 short windows distributed over the recording. Prefer
    # speech over pauses in each interval and bound encoder attention memory.
    size = 6400
    blocks = np.lib.stride_tricks.sliding_window_view(audio, size)[::1600]
    samples = []

    class Capture:
        def infer(self, feats, p_len, pitch, pitchf, sid, out_size):
            feed = dict(feats=feats.numpy(), p_len=p_len.numpy(), sid=sid.numpy())
            if slot.f0:
                feed.update(pitch=pitch.numpy(), pitchf=pitchf.numpy())
            samples.append(feed)
            return torch.empty(0)

    cpu = torch.device("cpu")
    encoder = FairseqHubert().loadModel(hubert, cpu, False)
    detector = RMVPEOnnxPitchExtractor(rmvpe, -1) if slot.f0 else None
    pipeline = Pipeline(encoder, Capture(), detector, None, slot.samplingRate, cpu, False)
    for group in np.array_split(blocks, 12):
        energy = group.std(axis=1)
        if energy.max() > 1e-4:
            pipeline.exec(
                sid=0, audio=torch.tensor(group[energy.argmax()]), pitchf=np.zeros(size // 160, np.float32),
                feature=None, f0_up_key=0, index_rate=0, if_f0=slot.f0, silence_front=0,
                embOutputLayer=slot.embOutputLayer, useFinalProj=slot.useFinalProj, repeat=0,
            )
    if not samples:
        raise ValueError("Silent calibration audio")
    return samples


def _quantize(source, output, feeds, options):
    import onnxruntime as ort
    from onnxruntime.quantization import CalibrationDataReader, QuantType
    from onnxruntime.quantization.calibrate import MinMaxCalibrater
    from onnxruntime.quantization.qdq_quantizer import QDQQuantizer
    from onnxruntime.quantization.quant_utils import load_model_with_shape_infer

    class Reader(CalibrationDataReader):
        def __init__(self):
            self.inputs = iter(feeds)

        def get_next(self):
            return next(self.inputs, None)

    # The convenience quantize_static API creates a machine-wide thread pool.
    # Use its MinMax + QDQ steps with the desktop's bounded CPU session instead.
    ranges_path = str(source.with_name("ranges.onnx"))
    calibrator = MinMaxCalibrater(source, ["Conv"], augmented_model_path=ranges_path)
    calibrator.augment_graph()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    calibrator.infer_session = ort.InferenceSession(ranges_path, options, providers=["CPUExecutionProvider"])
    calibrator.collect_data(Reader())
    ranges = calibrator.compute_data()
    del calibrator
    # Torch aliases identical parameters through Identity, e.g. zero-initialized
    # coupling layers. ORT needs literal initializers for per-channel weights.
    model = load_model_with_shape_infer(source)
    graph = model.graph
    weights = {w.name: w for w in graph.initializer}
    params = {name for n in graph.node if n.op_type == "Conv" for name in n.input[1:]}
    size = model.ByteSize()
    for node in list(graph.node):
        if node.op_type == "Identity" and node.output[0] in params and node.input[0] in weights:
            original = weights[node.input[0]]
            size += original.ByteSize()
            if size > 512 * 1024**2:
                raise ValueError("Oversized expanded graph")
            copy = graph.initializer.add()
            copy.CopyFrom(original)
            copy.name = node.output[0]
            graph.node.remove(node)
    quantizer = QDQQuantizer(
        model, per_channel=True, reduce_range=False,
        weight_qType=QuantType.QInt8, activation_qType=QuantType.QInt8, tensors_range=ranges,
        nodes_to_quantize=[], nodes_to_exclude=[], op_types_to_quantize=["Conv"], extra_options={},
    )
    quantizer.quantize_model()
    quantizer.model.save_model_to_file(str(output), False)


def _worker(source, calibration, hubert, rmvpe):
    import numpy as np
    import onnxruntime as ort
    import torch
    from voice_changer.RVC.deviceManager.DeviceManager import DeviceManager
    from voice_changer.RVC.onnx_tools import convert_onnx, inspect_onnx

    torch.set_num_threads(4)
    fp32 = Path("base.onnx")
    output = Path("static.onnx")
    convert_onnx(Path(source), fp32, "fp32")
    slot = inspect_onnx(fp32)
    feeds = _feeds(slot, Path(calibration), hubert, rmvpe)
    providers = ["CPUExecutionProvider"]
    _quantize(fp32, output, feeds, DeviceManager.onnx_options(providers))
    if inspect_onnx(output).precision != "int8":
        raise ValueError("Invalid quantized graph")
    session = ort.InferenceSession(str(output), DeviceManager.onnx_options(providers), providers=providers)
    audio, = session.run(["audio"], feeds[0])
    expected = int(feeds[0]["p_len"][0]) * (slot.samplingRate // 100)
    if audio.shape != (expected,) or not np.isfinite(audio).all():
        raise ValueError("Invalid INT8 decoder output")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    _worker(*sys.argv[1:])
