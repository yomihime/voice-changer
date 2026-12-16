"""Score recorded real-time streams, without running an inference engine."""
import argparse
import json
from pathlib import Path

import numpy as np
import parselmouth
import soundfile as sf
from scipy import signal


RATE = 48000
LENGTH = RATE * 30
WEIGHTS = np.array([40, 25, 20, 15])
SPAN = np.array([12., 100., .5, 50.])


def samples(path):
    x, rate = sf.read(path)
    if rate != RATE or x.ndim != 1 or len(x) < LENGTH or not np.isfinite(x).all():
        raise ValueError("Expected at least 30 seconds of finite mono 48 kHz audio")
    return x


def envelope(x, hop):
    frames = x[:len(x) // hop * hop].reshape(-1, hop)
    return np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)


def aligned(source, output):
    a, b = (envelope(x, 48) ** .65 for x in (source[:LENGTH], output))
    delay = signal.correlate(b - b.mean(), a - a.mean(), method="fft").argmax() - len(a) + 1
    start = int(delay) * 48
    if start < 0 or start + LENGTH > len(output):
        raise ValueError("Incomplete recording after alignment")
    x = output[start:start + LENGTH].astype(np.float32)
    rms = np.sqrt(np.mean(x * x))
    if rms < 1e-6:
        raise ValueError("Silent recording")
    return x * (.075 / rms)


def features(x):
    freq, _, stft = signal.stft(x, fs=RATE, nperseg=1920, noverlap=1440,
                                nfft=2048, boundary=None)
    centers = np.linspace(np.log(780.), np.log(12700.), 66)
    distance = np.log(freq[None, :] + 700) - centers[1:-1, None]
    banks = np.maximum(0, 1 - np.abs(distance) / (centers[1] - centers[0]))
    mel = (banks @ abs(stft) ** 2).T
    pitch = parselmouth.Sound(x, RATE).to_pitch_ac(time_step=.01, pitch_floor=70, pitch_ceiling=600)
    hz = np.interp(np.arange(len(x) // 480) * .01 + .005, pitch.xs(),
                   pitch.selected_array["frequency"], left=0, right=0)
    return mel, hz, envelope(x, 480)


def errors(reference, recording):
    mel, hz, env = reference
    other, f0, level = recording
    active = env > env.max() * .01
    voiced = active & (hz > 0) & (f0 > 0)
    if not voiced.any() or min(level.std(), env.std()) == 0:
        raise ValueError("Missing voiced speech or energy variation")
    mask = active[2:len(mel) + 2]
    floor = mel.max() * 1e-7
    diff = 10 * np.log10(np.maximum(other[mask], floor) / np.maximum(mel[mask], floor))
    return np.array([
        np.abs(diff).mean(),
        np.median(1200 * abs(np.log2(f0[voiced] / hz[voiced]))),
        1 - np.corrcoef(level, env)[0, 1],
        100 * np.mean((f0[active] > 0) != (hz[active] > 0)),
    ])


def similarity(delta, baseline):
    return float(WEIGHTS @ np.clip(1 - (delta - baseline) / SPAN, 0, 1))


def performance(events):
    # Progress callbacks repeat the last measurement until the next reply.
    final = events[-1]
    times = {e["blocks"]: e["rtt"] for e in events[:-1] if e["blocks"] > 2 and e["rtt"] > 0}
    if (final["blocks"] < 150 or set(times) != set(range(3, final["blocks"] + 1))
            or not final["recordMatch"] or not np.isfinite(list(times.values())).all()
            or any(e["chunk"] != 75 or e["passthrough"] for e in events[:-1] if e["blocks"] > 2)):
        raise ValueError("Incomplete telemetry or wrong stream settings")
    p50, p95 = np.percentile(list(times.values()), [50, 95])
    clean = all(final[key] == 0 for key in
                ("dropped", "inputDropped", "mainDropped", "mainUnderruns", "autoResets", "resetCount"))
    return dict(blocks=final["blocks"], clean=clean, p50_ms=p50, p95_ms=p95,
                performance=100 * max(0, 1 - p95 / 200) if clean else 0.)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "reference", "repeat1", "repeat2", "candidate", "telemetry"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    source = samples(args.source)
    ref = features(aligned(source, samples(args.reference)))
    repeats = [errors(ref, features(aligned(source, samples(p)))) for p in (args.repeat1, args.repeat2)]
    baseline = np.mean(repeats, axis=0)
    delta = errors(ref, features(aligned(source, samples(args.candidate))))
    events = [json.loads(line) for line in args.telemetry.read_text(encoding="utf8").splitlines()]
    print(json.dumps(dict(protocol=1, fields=["mel_db", "cents", "1-r", "voicing_pp"],
                          baseline=baseline.tolist(), errors=delta.tolist(),
                          similarity=similarity(delta, baseline), **performance(events)),
                     allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
