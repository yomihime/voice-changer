"""Compare DRY [TARGET] CANDIDATE. Two tracks score expression, three also score timbre."""
import argparse
import csv
import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path
import sys

import numpy as np

if __package__:
    from . import score_voice as metrics
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import score_voice as metrics


evaluate = metrics.evaluate


def fingerprint(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def demo():
    """Short voiced pulses with changing vocal-tract resonances. No recorded material."""
    from scipy.signal import iirpeak, lfilter

    t = np.arange(32 * 48000) / 48000
    phase = np.cumsum(123 + 15 * np.sin(4 * t) + 4 * np.cos(13 * t)) / 48000
    pulses = np.diff(np.floor(phase), prepend=0.)
    env = np.maximum(0., np.sin(t * 9) + .6 * np.sin(t * 17) + .55)

    def voice(scale):
        y = sum(lfilter(*iirpeak(freq * scale, 6, fs=48000), pulses)
                for freq in (560, 1460, 2450))
        return y * env

    return voice(1), voice(1.2), voice(1.16)


def score_files(audio, *, telemetry=None, mac=None, block_ms=200, replay=False,
                aligned_target=False, synthetic=False, pair=False, waveforms=None):
    events = None
    if telemetry:
        events = [json.loads(line) for line in telemetry.read_text(encoding="utf-8-sig").splitlines()]
        if not all(isinstance(row, dict) for row in events):
            raise ValueError("Expected one telemetry object per line")
    if synthetic:
        source, target, candidate = demo()
        tracks = (source, candidate) if pair else (source, target, candidate)
    else:
        if len(audio) not in (2, 3):
            raise ValueError("Expected two or three WAV files")
        tracks = map(metrics.samples, audio)
    report = evaluate(*tracks, events=events, mac=mac, block_ms=block_ms,
                      replay=replay, aligned_target=aligned_target, waveforms=waveforms)
    report["demo"] = synthetic
    report["alignedTarget"] = aligned_target
    roles = ("source", "candidate") if len(audio) == 2 else ("source", "target", "candidate")
    for name, path in zip(roles, audio):
        report[name + "Sha256"] = fingerprint(path)
    if telemetry:
        report["telemetrySha256"] = fingerprint(telemetry)
    for package in ("numpy", "scipy", "soundfile", "praat-parselmouth"):
        report[package + "Version"] = version(package)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", nargs="*", type=Path, metavar="WAV",
                        help="DRY [TARGET] CANDIDATE (mono 48 kHz)")
    parser.add_argument("--demo", action="store_true", help="Run a synthetic self-check")
    parser.add_argument("--aligned-target", action="store_true", help="Target starts on the exact dry sample clock")
    parser.add_argument("--telemetry", type=Path, help="Native realtime_test JSON lines")
    parser.add_argument("--replay", action="store_true", help="Audio is from a complete block replay")
    units = parser.add_mutually_exclusive_group()
    units.add_argument("--mac", type=int, help="Multiply-accumulates per block")
    units.add_argument("--gmac", type=float, help="Billions of multiply-accumulates per block")
    parser.add_argument("--block-ms", type=int, default=200)
    parser.add_argument("--output", type=Path, help="New .json, .html or .csv file")
    args = parser.parse_args(argv)
    if args.demo and (args.aligned_target or args.audio or args.telemetry or args.replay or args.mac is not None or args.gmac is not None):
        parser.error("--demo accepts only output settings")
    if not args.demo and len(args.audio) not in (2, 3):
        parser.error("Provide DRY CANDIDATE, DRY TARGET CANDIDATE or --demo")
    if args.aligned_target and len(args.audio) != 3:
        parser.error("--aligned-target requires DRY TARGET CANDIDATE")
    if args.block_ms not in range(40, 1001, 40):
        parser.error("--block-ms must be a multiple of 40 between 40 and 1000")
    if args.gmac is not None and not math.isfinite(args.gmac * 1e9):
        parser.error("Expected finite GMACs")
    mac = args.mac if args.gmac is None else round(args.gmac * 1e9)
    dest = args.output
    if dest and dest.suffix.lower() not in (".json", ".csv", ".html"):
        parser.error("Use .json, .html or .csv")
    try:
        waves = {} if dest and dest.suffix.lower() == ".html" else None
        report = score_files(args.audio, telemetry=args.telemetry, mac=mac, block_ms=args.block_ms,
                             replay=args.replay, aligned_target=args.aligned_target, synthetic=args.demo,
                             waveforms=waves)
        if report["diagnostics"].get("identicalAfterAlignment"):
            print("Warning: identical audio after alignment. A passthrough can score 100 for preservation.",
                  file=sys.stderr)
        data = json.dumps(report, allow_nan=False, indent=2)
        if dest and dest.suffix.lower() == ".csv":
            flat = {k: v for k, v in report.items() if k != "diagnostics"}
            flat.update(report["diagnostics"])
            with dest.open("x", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(flat))
                writer.writeheader()
                writer.writerow(flat)
        elif waves is not None:
            if __package__:
                from .score_web import report_html
            else:
                from score_web import report_html
            page = report_html(report, waves)
            with dest.open("x", encoding="utf-8") as f:
                f.write(page)
        elif dest:
            with dest.open("x", encoding="utf-8") as f:
                print(data, file=f)
        print(data)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
