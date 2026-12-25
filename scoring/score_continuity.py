"""Compare paired 48 kHz PCM streams on the original clock, without time warping."""
import argparse
import json
from pathlib import Path
import wave

import numpy as np


def read(path):
    with wave.open(str(path), "rb") as f:
        if (f.getframerate(), f.getnchannels(), f.getsampwidth()) != (48000, 1, 2):
            raise ValueError("Expected mono 48 kHz PCM16")
        data = np.frombuffer(f.readframes(f.getnframes()), "<i2")
        if len(data) != f.getnframes():
            raise ValueError("Truncated audio")
        return data


def attacks(reference, candidate, block):
    """Pair every audible restart, including quiet fricatives before voicing."""
    if (reference.shape != candidate.shape or reference.ndim != 1 or block <= 0
            or len(reference) < block or len(reference) % block
            or reference.dtype != np.int16 or candidate.dtype != np.int16):
        raise ValueError("Expected complete, equal PCM16 streams")
    x, y = (a.astype(np.float64) / 32768 for a in (reference, candidate))
    if not x.any():
        raise ValueError("Silent reference cannot establish wake safety")
    # No normalisation. One bit after 100 ms of exact silence counts.
    positions = np.flatnonzero(x)
    starts = positions[np.diff(positions, prepend=-4801) > 4800]
    events = []
    gaps = []
    for end in starts:
        prior = np.searchsorted(positions, end) - 1
        begin = int(positions[prior]) + 1 if prior >= 0 else 0
        if end > begin:
            gaps.append(float(abs(y[begin:end]).max()))
    if len(y) - positions[-1] > 4800:
        gaps.append(float(abs(y[positions[-1] + 1:]).max()))
    for start in starts:
        stop = start + 4800
        a, b = x[start:stop], y[start:stop]
        changed = np.count_nonzero(a != b)
        pos = np.flatnonzero(b)
        events.append(dict(sample=int(start), changed=int(changed),
                           delaySamples=int(pos[0]) if pos.size else None,
                           levelDb=float(10 * np.log10((b @ b + 1e-15) / (a @ a + 1e-15)))))
    dx, dy = np.diff(x), np.diff(y)
    excess = np.maximum(0., abs(dy) - abs(dx))
    seams = excess[block - 1::block]
    delays = [e["delaySamples"] for e in events if e["delaySamples"] is not None]
    return dict(events=events, restarts=len(events) - 1,
                changedSamples=int(np.count_nonzero(x != y)),
                maxNewStep=float(excess.max(initial=0.)),
                maxNewBoundaryStep=float(seams.max(initial=0.)),
                newClips=int(np.count_nonzero((abs(y) >= 32767/32768) & (abs(x) < 32767/32768))),
                newSilencePeak=max(gaps, default=0.),
                onsetDriftSamples=delays[-1] - delays[0] if len(delays) > 1 else None,
                identicalWake=bool(len(events) > 1 and np.array_equal(x, y)))


def detail(reference, candidate):
    """Supplement the original voice score with local failure rates."""
    (m, h, env), (n, k, _) = reference, candidate
    active = env > env.max() * .01
    joint = active & (h > 0) & (k > 0)
    octaves = np.abs(np.log2(k[joint] / h[joint]))
    mask = active[2:2 + len(m)]
    # The upper 16 of the 64 log-spaced mel bands track consonant energy.
    def db(x):
        return 10 * np.log10(np.maximum(1e-12, x[mask, -16:].sum(axis=1)))

    if not mask.any():
        raise ValueError("No active spectrum")
    delta = db(n) - db(m)
    return dict(voicingErrorPct=float(100 * np.mean((h[active] > 0) != (k[active] > 0))),
                octaveErrorPct=float(100 * np.mean(abs(octaves - 1) < .1)) if joint.any() else None,
                highBandDeltaDb=float(np.median(delta)),
                highBandErrorP95Db=float(np.percentile(abs(delta), 95)))


def pair_diagnostics(dry_pcm, out_pcm, dry_level, out_level):
    """Heuristic flags on aligned, normalized audio. These do not alter the score."""
    active = dry_level > dry_level.max() * .01
    quiet = active & (out_level < .05 * dry_level)
    edges = np.diff(np.r_[0, quiet, 0])
    runs = np.flatnonzero(edges < 0) - np.flatnonzero(edges > 0)
    gaps = runs[runs >= 3]
    # Count 10 ms windows with an unusually large new sample step, once per window.
    extra = np.abs(np.diff(out_pcm, prepend=out_pcm[0])) - np.abs(np.diff(dry_pcm, prepend=dry_pcm[0]))
    peaks = extra.reshape(-1, 480).max(axis=1)
    return dict(identicalAfterAlignment=bool(np.array_equal(dry_pcm, out_pcm)),
                suspectedGaps=len(gaps), suspectedGapMs=10 * int(gaps.sum()),
                abruptStepFrames=int(np.count_nonzero(peaks > .25)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Continuous inference with idle skipping off")
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--block-ms", type=int, required=True)
    parser.add_argument("--require-identical-wake", action="store_true")
    args = parser.parse_args()
    result = attacks(read(args.reference), read(args.candidate), args.block_ms * 48)
    print(json.dumps(result, indent=2, allow_nan=False))
    if args.require_identical_wake and not result["identicalWake"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
