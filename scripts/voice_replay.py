"""Collect complete Hybrid block output without callback deadlines, for acoustic scoring only."""
import argparse
import json
import sys
import wave
from pathlib import Path

import numpy as np


def read_blocks(path):
    with wave.open(str(path), "rb") as stream:
        if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (48000, 1, 2):
            raise ValueError("Expected 48 kHz mono PCM16 WAV")
        # Include one second to flush SOLA, decoder history and resampling delay.
        pcm = np.frombuffer(stream.readframes(31 * 48000), dtype="<i2")
        if pcm.size != 31 * 48000:
            raise ValueError("Need 31 seconds of input")
    return pcm.reshape(155, 9600)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "onnx", "pretrain"):
        parser.add_argument(key, type=Path)
    parser.add_argument("profile")
    parser.add_argument("output", type=Path)
    parser.add_argument("--plugin-root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    sys.path.insert(0, str(args.plugin_root.resolve()))
    from hybrid.engine import Engine, Options

    blocks = read_blocks(args.source)
    engine = Engine(args.onnx, args.pretrain, profile=args.profile, seed=0)
    try:
        options = Options(extra=144000, overlap=4080, rms_mix=.5, rmvpe_threshold=.03)
        output = np.concatenate([engine.process(x, options) for x in blocks])
        info = engine.runtime.info()
        if (info["fallback"] or info["profile"] != args.profile or output.size != blocks.size
                or output.dtype != np.int16):
            raise ValueError("Unexpected route or incomplete output")
        with args.output.open("xb") as out, wave.open(out, "wb") as stream:
            stream.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            stream.writeframes(output.astype("<i2").tobytes())
        print(json.dumps(info, indent=2))
    finally:
        engine.close()


if __name__ == "__main__":
    main()
