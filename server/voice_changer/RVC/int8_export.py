"""One-shot CPU calibration. Never attach to the live voice or device managers."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from model_converter.rvc.quantize import read_pcm, quantize as _quantize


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
    _worker(*sys.argv[1:])
