"""Voice conversion score v2. Compare to the dry input and a frozen target, without VCC."""
import argparse
import json
from pathlib import Path

import numpy as np

if __package__:
    from .score_hybrid import aligned, features, samples
    from .score_continuity import detail
else:
    from score_hybrid import aligned, features, samples
    from score_continuity import detail


def spectrum(mel):
    db = 10 * np.log10(np.maximum(mel, 1e-10))
    return db - db.mean(axis=1, keepdims=True)


def pooled(delta, groups):
    intervals = [delta[groups == i].mean(axis=0) for i in np.unique(groups)
                 if np.count_nonzero(groups == i) >= 20]
    if not intervals:
        raise ValueError("Not enough active speech")
    return np.stack(intervals)


def acoustic(dry, target, output):
    """Return a bounded engineering index and its four factors, all on a 0–100 scale."""
    src, hz, env = dry
    ref = target[0]
    mel, pitch, level = output
    active = env > env.max() * .01
    voiced = active & (hz > 0)
    joint = voiced & (pitch > 0)
    if not joint.any() or min(level.std(), env.std()) == 0:
        raise ValueError("Missing voiced speech or energy variation")
    mask = active[2:len(src) + 2]
    s, t, y = (spectrum(m)[mask] for m in (src, ref, mel))
    # Compare the direction AND size of the desired colour change in 1 s intervals.
    groups = np.flatnonzero(mask) // 100
    goal, actual = pooled(t - s, groups), pooled(y - s, groups)
    if np.linalg.norm(goal) < 1e-5:
        raise ValueError("No spectral change in target")
    colour = 2 * np.sum(goal * actual) / (np.sum(goal ** 2) + np.sum(actual ** 2))
    # Local log-spectral envelope correlation. Silent candidate frames contribute zero.
    norms = np.linalg.norm(t, axis=1) * np.linalg.norm(y, axis=1)
    shape = np.mean(np.sum(t * y, axis=1) / np.maximum(norms, 1e-9))
    cents = 1200 * np.abs(np.log2(pitch[joint] / hz[joint]))
    union = active & ((hz > 0) | (pitch > 0))
    contour = np.maximum(0., 1 - cents / 200).sum() / union.sum()
    rhythm = np.corrcoef(env, level)[0, 1]
    factors = np.clip([colour, shape, contour, rhythm], 0., 1.)
    if not np.isfinite(factors).all():
        raise ValueError("Non-finite acoustic factors")
    score = np.prod(factors ** [.35, .30, .20, .15])
    return dict(voice=100 * score, **dict(zip(("colour", "shape", "contour", "rhythm"), 100 * factors)))


def timing(events, block_ms=200):
    if block_ms not in range(40, 1001, 40):
        raise ValueError("Invalid streaming block")
    if not events:
        raise ValueError("Missing stream telemetry")
    final = events[-1]
    times = {}
    routes = set()
    for e in events[:-1]:
        if e.get("blocks", 0) <= 2:
            continue
        if e["chunk"] * 128 != block_ms * 48 or e["passthrough"] or e["pitch"] or e["speaker"]:
            raise ValueError("Wrong stream settings")
        routes.add((e["backend"], e["profile"], e["slot"]))
        if e["rtt"] > 0:
            times[e["blocks"]] = e["rtt"]
    n = final["blocks"]
    if (n < 4 or len(routes) != 1 or set(times) != set(range(3, n + 1)) or not final["recordMatch"]
            or not np.isfinite(list(times.values())).all()):
        raise ValueError("Incomplete timing evidence")
    ordered = np.array([times[i] for i in range(3, n + 1)])
    p50, p95, p99 = np.percentile(ordered, [50, 95, 99])
    late = ordered > block_ms
    breaks = np.flatnonzero(np.r_[True, ~late, True])
    faults = {k: final[k] for k in ("dropped", "inputDropped", "mainDropped", "mainUnderruns",
                                      "autoResets", "resetCount")}
    backend, profile, slot = routes.pop()
    return dict(backend=backend, profile=profile, slot=slot,
                blocks=n, block_ms=block_ms, p50_ms=p50, p95_ms=p95, p99_ms=p99, p95_rtf=p95 / block_ms,
                late_blocks=int(late.sum()), longest_late_run=int(np.diff(breaks).max() - 1),
                continuous=n * block_ms >= 31800 and float(p95) <= block_ms and not any(faults.values()), **faults)


def cost(mac, block_ms=200):
    if not np.isfinite(mac) or mac <= 0 or block_ms not in range(40, 1001, 40):
        raise ValueError("Expected positive MACs per selected block")
    tf = 2 * mac / (block_ms / 1000) / 1e12
    return dict(tflop_per_audio_second=tf, performance=100 / tf)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "target", "candidate", "telemetry"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--mac", type=int, required=True)
    parser.add_argument("--block-ms", type=int, choices=range(40, 1001, 40), default=200)
    parser.add_argument("--replay", action="store_true", help="Candidate is a complete block replay")
    args = parser.parse_args()
    events = [json.loads(line) for line in args.telemetry.read_text(encoding="utf8").splitlines()]
    metrics = timing(events, args.block_ms)
    if not args.replay and (metrics["blocks"] * args.block_ms < 31800 or any(metrics[k] for k in
            ("dropped", "inputDropped", "mainDropped", "resetCount", "autoResets"))):
        parser.error("Need a complete block replay for interrupted streams")
    source = samples(args.source)
    dry, target, candidate = (features(aligned(source, x)) for x in
                              (source, samples(args.target), samples(args.candidate)))
    print(json.dumps(dict(protocol=2, replay=args.replay, **acoustic(dry, target, candidate),
                          **metrics, **cost(args.mac, args.block_ms), diagnostics=detail(dry, candidate)),
                     allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
