"""Isolate Beatrice pitch decisions and excitation drift on the 160 ms portable template."""
import argparse
import os
from pathlib import Path
import sys
import time
import wave

import numpy as np
import onnx

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "server")]
from hybrid.beatrice import Stream
from hybrid.engine import Options
from hybrid.runtime import open_ort_session
from model_converter.beatrice import portable

from hybrid.beatrice_ov import BINS, PITCH, Session, extract


def runner(graph, mode):
    payload, keys = graph
    if mode == "ov":
        import openvino as ov
        core = ov.Core()
        cfg = dict(PERFORMANCE_HINT="LATENCY", INFERENCE_PRECISION_HINT="f32",
                   INFERENCE_NUM_THREADS=4, NUM_STREAMS=1, ENABLE_CPU_PINNING=False)
        req = core.compile_model(core.read_model(payload, b""), "CPU", cfg).create_infer_request()
        return lambda feed: list(req.infer({k: feed[k] for k in keys}).values())
    session, _ = open_ort_session("beatrice", payload, "ORT" if mode == "cpu" else "CUDA",
                                  os.environ.get("HYBRID_CUDA_DLL_DIR"), tf32=mode == "tf32")
    return lambda feed: session.run(None, {k: feed[k] for k in keys})


class Probe:
    def __init__(self, model, mode, split):
        self.trace = []
        self.front = self.clock = None
        if split:
            precise = "cuda" if mode == "tf32" else "cpu"
            if split == "clock":
                self.front = runner(extract(model, PITCH[:2]), mode)
                self.clock = runner(extract(model, PITCH[2:], [BINS]), precise)
            else:
                self.front = runner(extract(model, PITCH), precise)
            self.render = runner(extract(model, ["audio"], PITCH), mode)
        else:
            self.render = runner(extract(model, ["audio", *PITCH]), mode)

    def run(self, names, feed):
        if self.front:
            values = self.front(feed)
            if self.clock:
                values.extend(self.clock({**feed, BINS: values[0]}))
            audio, = self.render({**feed, **dict(zip(PITCH, values))})
        else:
            audio, *values = self.render(feed)
        bins, _, cycles, phase = values
        self.trace.append((bins.copy(), cycles.copy(), phase.copy()))
        return audio, phase


def compare(pair, ref):
    def rms(x):
        return np.sqrt(np.mean(x ** 2))

    def delta(x, y):
        return abs((x - y + .5) % 1 - .5)

    audio, trace = pair
    original, baseline = ref
    diff = np.array([a[0] != b[0] for a, b in zip(trace, baseline)])
    phase = np.array([delta(a[2], b[2]) for a, b in zip(trace, baseline)])
    local = [np.max(delta(a[1], b[1])) for a, b in zip(trace, baseline)]
    return dict(snr=round(float(20 * np.log10(rms(original) / max(1e-12, rms(audio-original)))), 2),
                corr=round(float(np.corrcoef(audio, original)[0, 1]), 6),
                bins=int(diff.sum()), center=int(diff[..., 24:40].sum()),
                changed=np.flatnonzero(diff[..., 24:40].any(axis=(1, 2))).tolist()[:10],
                phase=float(phase.max()), cycles=float(max(local)))


class GpuProbe(Session):
    """Run the production GPU path with per-node profiling enabled."""
    def __init__(self, payload, device):
        import openvino as ov

        core = ov.Core()
        if device not in core.available_devices or device.split(".")[0] != "GPU":
            raise ValueError(f"Select an OpenVINO GPU from {core.available_devices}")
        print(device, core.get_property(device, "FULL_DEVICE_NAME"))
        super().__init__(payload, "GPU.0" if device == "GPU" else device, profiling=True)

    def report(self):
        for name, req in (("pitch", self.front), ("render", self.render)):
            records = [r for r in req.profiling_info if r.status.name == "EXECUTED"]
            cpu = [r.node_type for r in records if "cpu" in r.exec_type.lower()]
            print(name, len(records), "executed, CPU nodes", cpu)


def compare_devices(payload, blocks, ms, device):
    stream = Stream(ms * 48 // 128, 0)
    options = Options()
    reference = None
    for target in ("ort", "CPU", device):
        start = time.perf_counter()
        if target == "ort":
            session, _ = open_ort_session("beatrice", payload, "ORT")
        elif target == "CPU":
            session = Session(payload)
        else:
            session = GpuProbe(payload, target)
        stream.reset()
        stream.process(session, np.zeros_like(blocks[0]), options)
        setup = time.perf_counter() - start
        stream.reset()
        elapsed, audio = [], []
        for block in blocks:
            start = time.perf_counter()
            audio.append(stream.process(session, block, options))
            elapsed.append(1000 * (time.perf_counter() - start))
        samples = np.concatenate(audio).astype(float)
        if reference is None:
            reference = samples
        if not reference.any():
            raise ValueError("Silent reference")
        error = np.linalg.norm(reference - samples)
        snr = 20 * np.log10(np.linalg.norm(reference) / error) if error else float("inf")
        print(target, "setup_s", round(setup, 3), "p50,p95,max_ms", np.percentile(elapsed, [50, 95, 100]),
              "RTF", np.mean(elapsed) / ms, "SNR", snr, "max_error", abs(reference - samples).max(), flush=True)
        if isinstance(session, GpuProbe):
            session.report()
        del session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="unpacked rc.0 archive")
    parser.add_argument("input", type=Path)
    parser.add_argument("--modes", nargs="+", choices=["ov", "tf32"], default=["ov", "tf32"])
    parser.add_argument("--ov-device", help="Compare the corrected CPU and GPU paths, e.g. GPU.0")
    parser.add_argument("--block-ms", type=int, choices=portable.BLOCKS, default=160)
    args = parser.parse_args()
    if not args.ov_device and args.block_ms != 160:
        parser.error("Use --ov-device for non-160 ms comparisons")
    with wave.open(str(args.input), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (48000, 1, 2):
            raise ValueError("Expected mono PCM16 at 48 kHz")
        signal = np.frombuffer(w.readframes(48000 * 32), "<i2")
    size = args.block_ms * 48
    if len(signal) < size:
        parser.error("Input shorter than one block")
    blocks = signal[:len(signal) // size * size].reshape(-1, size)
    count = ((args.model / portable.FILES[-1]).stat().st_size // 2 - 2304) // 114944
    payload = portable.build(args.model, count, 0, args.block_ms)
    if args.ov_device:
        return compare_devices(payload, blocks, args.block_ms, args.ov_device)
    model = onnx.load_model_from_string(payload)
    stream = Stream(60, 0)
    reference = None
    for mode in ["cpu", *args.modes]:
        for split in ([False] if mode == "cpu" else [False, "clock", "pitch+clock"]):
            stream.reset()
            session = Probe(model, mode, split)
            elapsed, audio = [], []
            for block in blocks:
                start = time.perf_counter()
                audio.append(stream.process(session, block, Options()))
                elapsed.append(1000 * (time.perf_counter() - start))
            pair = np.concatenate(audio).astype(float), session.trace
            if reference is None:
                reference = pair
            metrics = compare(pair, reference) if mode != "cpu" else {}
            print(mode, split, np.percentile(elapsed, [50, 95]), metrics, flush=True)
            del session


if __name__ == "__main__":
    main()
