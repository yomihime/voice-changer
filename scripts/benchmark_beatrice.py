"""Compare a locally exported Beatrice graph with the CPU stream, without audio devices."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter

import numpy as np
import soundfile as sf
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "server")]

from hybrid.runtime import open_ort_session
from model_converter.beatrice.export import export
from voice_changer.Beatrice.open_stream import Stream


class Decoder:
    """Use the same windowing, noise and phase state as the reference stream."""

    def __init__(self, graph, device, speaker, block_ms):
        self.speaker_count = speaker + 1
        self.speaker = speaker
        self.advance = block_ms * 24
        self.session, self.nodes = open_ort_session(
            "beatrice", str(graph), "ORT" if device == "cpu" else "CUDA",
            Path(torch.__file__).parent / "lib" if sys.platform == "win32" else None,
            tf32=device == "tf32",
        )

    def __call__(self, wave, speaker, shift, excitation):
        if speaker != self.speaker or excitation.advance != self.advance:
            raise ValueError("Speaker or block size differs from the exported graph")
        audio, phase = self.session.run(["audio", "next_phase"], {
            "wave": wave.numpy(),
            "noise": excitation.noise(wave.size(-1) * 3 // 2 + 240).numpy(),
            "phase": np.array([excitation.phase], dtype=np.float64),
            "shift_bins": np.array([round(shift * 8)], dtype=np.int64),
        })
        if not np.isfinite(phase).all():
            raise RuntimeError("Invalid oscillator state")
        excitation.phase = float(phase[0])
        return torch.from_numpy(audio)


def measure(stream, blocks):
    try:
        start = perf_counter()
        stream.process(blocks[0])
        first = perf_counter() - start
        for block in blocks[1:6]:
            stream.process(block)
        stream.reset()
        times, output = [], []
        for block in blocks:
            start = perf_counter()
            output.append(stream.process(block))
            times.append(1000 * (perf_counter() - start))
        p50, p95 = np.percentile(times, (50, 95))
        return np.concatenate(output).astype(np.float64), dict(
            blocks=len(blocks), first_ms=first * 1000, p50_ms=p50, p95_ms=p95,
            rtf=np.mean(times) * 48 / blocks.shape[1], overruns=sum(t > blocks.shape[1] / 48 for t in times),
        )
    finally:
        stream.close()


def compare(reference, output):
    def magnitude(x):
        frames = np.lib.stride_tricks.sliding_window_view(x, 2048)[::480]
        return np.abs(np.fft.rfft(frames * np.hanning(2048)))[:, :513]

    norm = np.linalg.norm
    a, b = magnitude(reference), magnitude(output)
    if not norm(a) or not norm(b):
        raise ValueError("Cannot compare silence")
    delta = norm(reference - output)
    return dict(snr_db=20 * np.log10(norm(reference) / delta) if delta else "identical",
                correlation=np.corrcoef(reference, output)[0, 1], relative_spectrum_error=norm(a - b) / norm(a),
                peak_pcm_error=np.max(np.abs(reference - output)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("audio", type=Path, help="48 kHz mono WAV")
    parser.add_argument("--speaker", type=int, default=0)
    parser.add_argument("--pitch", type=float, default=0)
    parser.add_argument("--block-ms", type=int, default=160, choices=(80, 160, 200))
    parser.add_argument("--devices", nargs="+", choices=("cpu", "cuda", "tf32"), default=["cpu"])
    args = parser.parse_args()
    torch.set_num_threads(2)
    size = args.block_ms * 48
    pcm, rate = sf.read(args.audio, frames=48000 * 32, dtype="int16")
    if rate != 48000 or pcm.ndim != 1 or len(pcm) < 6 * size:
        parser.error("Expected at least six blocks of mono 48 kHz audio")
    blocks = pcm[:len(pcm) // size * size].reshape(-1, size)
    params = (args.model, args.speaker, args.pitch)
    reference, timing = measure(Stream(*params), blocks)
    report = dict(torch=timing, block_ms=args.block_ms, speaker=args.speaker, pitch=args.pitch)
    with tempfile.TemporaryDirectory() as temp:
        graph = Path(temp) / "voice.onnx"
        export(args.model, graph, args.speaker, args.block_ms)
        report["bytes"] = graph.stat().st_size
        for device in args.devices:
            start = perf_counter()
            decoder = Decoder(graph, device, args.speaker, args.block_ms)
            setup = 1000 * (perf_counter() - start)
            output, timing = measure(Stream(*params, network_factory=lambda _: decoder), blocks)
            report[device] = dict(setup_ms=setup, nodes=decoder.nodes, **timing, **compare(reference, output))
            del decoder
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
