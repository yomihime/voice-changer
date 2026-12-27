"""Render a fixed 30 s FP32 reference from a 40 or 48 kHz F0 RVC v2 checkpoint."""
import argparse
import hashlib
import pickle
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

WEIGHTS = {
    "hubert_base.pt": "f54b40fd2802423a5643779c4861af1e9ee9c1564dc9d32f54f20b5ffba7db96",
    "rmvpe.pt": "6d62215f4306e3ca278246188607209f09af3dc77ed4232efdd069798c4ec193",
}


def render(source, model, pretrain, device="auto"):
    for name, expected in WEIGHTS.items():
        with (pretrain / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"Unexpected {name}. See the pinned RVC weights in README.md.")
    import torch

    selected = ("cuda:0" if torch.cuda.is_available() else "cpu") if device == "auto" else device
    if selected.startswith("cuda") and not torch.cuda.is_available():
        raise ValueError("CUDA unavailable. Install CUDA-enabled PyTorch or use --device cpu.")
    print(f"Reference device: {selected}, torch {torch.__version__}", file=sys.stderr)
    with torch.inference_mode():
        return _render(source, model, pretrain, torch.device(selected))


def _reference_pcm(decoded, model_rate):
    """Remove both one-second context pads on the native clock, then align to 48 kHz."""
    import numpy as np
    from scipy.signal import resample_poly

    if model_rate not in (40000, 48000) or len(decoded) != 32 * model_rate:
        raise ValueError("Unexpected reference sample rate or length")
    wave = decoded[model_rate:-model_rate]
    if model_rate == 40000:
        wave = resample_poly(wave, 6, 5)
    if len(wave) != 30 * 48000 or not np.isfinite(wave).all() or np.max(abs(wave)) < 1e-5:
        raise ValueError("Invalid reference output")
    return wave


def _render(source, model, pretrain, device):
    import numpy as np
    import soundfile as sf
    import torch
    from scipy.signal import resample_poly
    from fairseq import checkpoint_utils
    from fairseq.data.dictionary import Dictionary

    if __package__:
        from .reference_rvc.rmvpe import RMVPE
        from .reference_rvc.SynthesizerTrnMs768NSFsid_ONNX import SynthesizerTrnMs768NSFsid_ONNX
    else:
        from reference_rvc.rmvpe import RMVPE
        from reference_rvc.SynthesizerTrnMs768NSFsid_ONNX import SynthesizerTrnMs768NSFsid_ONNX

    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False
    torch.set_num_threads(3)
    x, rate = sf.read(source, dtype="float32")
    if rate != 48000 or x.ndim != 1 or len(x) < 30 * rate or not np.isfinite(x).all():
        raise ValueError("Expected at least 30 s of mono 48 kHz audio")
    ck = torch.load(model, map_location="cpu", weights_only=True)
    if not isinstance(ck, dict) or "config" not in ck or "weight" not in ck:
        raise ValueError("Expected an exported RVC inference .pth, not a training checkpoint")
    config = list(ck["config"])
    if (len(config) != 18 or int(config[-1]) not in (40000, 48000)
            or int(ck.get("f0", 1)) != 1 or ck.get("version") != "v2"):
        raise ValueError("Expected a 40 or 48 kHz F0 RVC v2 checkpoint")
    model_rate = int(config[-1])
    config[-3] = ck["weight"]["emb_g.weight"].shape[0]
    audio = resample_poly(x[:30 * rate], 1, 3)
    padded = torch.from_numpy(np.pad(audio, 16000)).to(device)
    frames = len(padded) // 160

    with torch.serialization.safe_globals([Dictionary]):
        models, _, _ = checkpoint_utils.load_model_ensemble_and_task([str(pretrain / "hubert_base.pt")], suffix="")
    encoder = models[0].eval().to(device)
    x16 = torch.nn.functional.pad(padded, (0, 160))[None]
    h = encoder.extract_features(source=x16, padding_mask=torch.zeros_like(x16, dtype=torch.bool),
                                 output_layer=12)[0]
    del encoder, models
    units = h.float().repeat_interleave(2, dim=1)
    estimator = RMVPE(str(pretrain / "rmvpe.pt"), False, device=device)
    f0 = estimator.infer_from_audio_t(padded, thred=.03).astype("f").reshape(-1)[:frames]
    del estimator
    if units.shape != (1, frames, 768) or len(f0) != frames:
        raise ValueError("Unexpected encoder or pitch frame count")
    low, high = np.log1p(np.array([50., 1100.]) / 700)
    bins = 1 + (np.log1p(f0 / 700) - low) * (254 / (high - low))
    pitch = np.rint(np.clip(bins, 1, 255)).astype(np.int64)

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
    return _reference_pcm(y.cpu().numpy().reshape(-1), model_rate)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Dry mono 48 kHz WAV, at least 30 seconds")
    parser.add_argument("model", type=Path, help="Trusted 40 or 48 kHz RVC v2 F0 inference .pth")
    parser.add_argument("pretrain", type=Path, help="Folder with hubert_base.pt and rmvpe.pt")
    parser.add_argument("output", type=Path, help="New target.wav")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    args = parser.parse_args(argv)
    if args.output.suffix.lower() != ".wav" or args.output.exists():
        parser.error("Choose a new .wav output path")
    if args.model.suffix.lower() != ".pth":
        parser.error("Expected a 40 or 48 kHz RVC v2 F0 .pth model")
    for path in (args.source, args.model, *(args.pretrain / k for k in WEIGHTS)):
        if not path.is_file():
            parser.error(f"Missing file: {path}")
    try:
        import soundfile as sf
        wave = render(args.source, args.model, args.pretrain, args.device)
        with args.output.open("xb") as out:
            sf.write(out, wave, 48000, subtype="FLOAT", format="WAV")
    except ImportError as exc:
        parser.error(f"{exc}. Install requirements-target.txt for reference rendering.")
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, IndexError, pickle.UnpicklingError, EOFError) as exc:
        parser.error(str(exc))
    print("PCM SHA-256", hashlib.sha256(wave.astype("<f4").tobytes()).hexdigest())


if __name__ == "__main__":
    main()
