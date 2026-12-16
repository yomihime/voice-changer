"""Build the fixed, non-streaming 48 kHz RVC v2 acoustic reference for score_voice."""
import argparse
import hashlib
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from voice_changer.DiffusionSVC.pitchExtractor.rmvpe.rmvpe import RMVPE
from voice_changer.RVC.embedder.FairseqHubert import FairseqHubert
from voice_changer.RVC.onnxExporter.SynthesizerTrnMs768NSFsid_ONNX import SynthesizerTrnMs768NSFsid_ONNX


@torch.inference_mode()
def render(source, model, pretrain):
    device = torch.device("cuda:0")
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    torch.set_num_threads(3)
    x, rate = sf.read(source, dtype="float32")
    if rate != 48000 or x.ndim != 1 or len(x) < 30 * rate or not np.isfinite(x).all():
        raise ValueError("Expected at least 30 s of mono 48 kHz audio")
    audio = resample_poly(x[:30 * rate], 1, 3)
    padded = torch.from_numpy(np.pad(audio, 16000)).to(device)
    frames = len(padded) // 160

    encoder = FairseqHubert().loadModel(str(pretrain / "hubert_base.pt"), device, False)
    h = encoder.extractFeatures(torch.nn.functional.pad(padded, (0, 160))[None], 12, False)
    units = h.float().repeat_interleave(2, dim=1)
    estimator = RMVPE(str(pretrain / "rmvpe.pt"), False, device=device)
    f0 = estimator.infer_from_audio_t(padded, thred=.03).astype("f").reshape(-1)[:frames]
    if units.shape != (1, frames, 768) or len(f0) != frames:
        raise ValueError("Unexpected encoder or pitch frame count")
    low, high = np.log1p(np.array([50., 1100.]) / 700)
    bins = 1 + (np.log1p(f0 / 700) - low) * (254 / (high - low))
    pitch = np.rint(np.clip(bins, 1, 255)).astype(np.int64)

    ck = torch.load(model, map_location="cpu", weights_only=True)
    config = ck["config"]
    if int(config[-1]) != rate or not ck.get("f0", 1) or ck.get("version") != "v2":
        raise ValueError("Expected a 48 kHz F0 RVC v2 checkpoint")
    config[-3] = ck["weight"]["emb_g.weight"].shape[0]
    net = SynthesizerTrnMs768NSFsid_ONNX(*config, is_half=False)
    del net.enc_q
    net.load_state_dict({k: v for k, v in ck["weight"].items() if not k.startswith("enc_q.")})
    net.eval()
    net.dec.remove_weight_norm()
    net.flow.remove_weight_norm()
    net.to(device)
    torch.manual_seed(42)
    y = net(units, torch.tensor([frames], device=device), torch.from_numpy(pitch[None]).to(device),
            torch.from_numpy(f0[None]).to(device), torch.zeros(1, dtype=torch.long, device=device))
    wave = y.cpu().numpy().reshape(-1)[rate:-rate]
    if len(wave) != 30 * rate or not np.isfinite(wave).all() or np.max(abs(wave)) < 1e-5:
        raise ValueError("Invalid reference output")
    return wave


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "model", "pretrain", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    wave = render(args.source, args.model, args.pretrain)
    with args.output.open("xb") as out:
        sf.write(out, wave, 48000, subtype="FLOAT", format="WAV")
    print("PCM SHA-256", hashlib.sha256(wave.astype("<f4").tobytes()).hexdigest())


if __name__ == "__main__":
    main()
