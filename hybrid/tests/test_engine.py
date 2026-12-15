"""Deterministic synthetic checks for the Hybrid timeline and file renderer."""
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
import wave

import numpy as np

from hybrid.convert import pcm16, render
from hybrid.engine import Engine, Options
from hybrid.stream import BLOCKS, DELAY, HOP, OVERLAP, SEARCH, Timeline, Window, match_level


class Sessions:
    def info(self):
        return {"stages": {"rvc": {"inputs": {"noise": []}}}}

    def configure(self, frames):
        self.window = Window(frames)
        self.bad = None

    def run(self, stage, feed):
        w = self.window
        if stage == self.bad:
            return np.array([np.nan])
        if stage == "vec":
            return np.zeros((1, w.full // 2, 768))
        if stage == "f0":
            hz = np.full(w.pitch_window + 1, 220.)
            hz[-1] = 999
            return hz
        self.feed = {k: v.copy() for k, v in feed.items()}
        return feed["excitation"].reshape(-1) * .02

    def close(self):
        pass


class SingleStream(unittest.TestCase):
    def setUp(self):
        self.sessions = Sessions()
        self.engine = Engine(None, None, runtime=self.sessions)
        self.addCleanup(self.engine.close)

    def test_fixed_history_sources_and_reset(self):
        for size in BLOCKS:
            signal = np.full(size, 1000, np.int16)
            win = Window(size)
            self.engine.warmup(size)
            self.assertIsNone(self.engine.timeline)
            first = self.engine.process(signal)
            prev = self.sessions.feed
            for _ in range(80):
                block = self.engine.process(signal, Options(pitch=12))
                feed = self.sessions.feed
                self.assertEqual(block.shape, signal.shape)
                self.assertEqual(self.engine.last["historyFrames"], win.full)
                self.assertEqual(self.engine.timeline.pitch[-1], 220.)
                self.assertEqual(feed["feats"].shape, (1, win.decoded, 768))
                np.testing.assert_array_equal(feed["pitchf"], 440.)
                np.testing.assert_array_equal(prev["noise"][:, :, win.hop:], feed["noise"][:, :, :-win.hop])
                np.testing.assert_array_equal(prev["excitation"][:, size:], feed["excitation"][:, :-size])
                prev = feed
            self.engine.reset()
            np.testing.assert_array_equal(first, self.engine.process(signal))

    def test_phase_advances_only_by_hop(self):
        win = Window(5760)
        timeline = Timeline(win, 1)
        pitch = np.full(win.decoded, 213.)
        self.assertEqual(timeline.sources(pitch)["phase"].item(), 0)
        self.assertAlmostEqual(timeline.sources(pitch)["phase"].item(), 2 * np.pi * .56, places=5)

    def test_failure_cannot_leak_history(self):
        signal = np.full(9600, 5000, np.int16)
        first = self.engine.process(signal)
        for bad in ("vec", "f0", "rvc"):
            self.sessions.bad = bad
            with self.assertRaises(ValueError):
                self.engine.process(signal)
            self.assertIsNone(self.engine.timeline)
            self.sessions.bad = None
            np.testing.assert_array_equal(first, self.engine.process(signal))
        self.engine.reset()
        np.testing.assert_array_equal(self.engine.process(signal * 0), 0)
        with self.assertRaises(ValueError):
            self.engine.process(signal, Options(index_rate=.1))
        self.engine.close()
        with self.assertRaises(RuntimeError):
            self.engine.process(signal)

    def test_invalid(self):
        for kwargs in (dict(speaker=.1), dict(pitch=49), dict(rms_mix=np.nan), dict(protect=1)):
            with self.assertRaises(ValueError):
                Options(**kwargs)
        for pcm in (np.zeros(9600), np.zeros(9601, np.int16), np.zeros((5760, 1), np.int16)):
            with self.assertRaises(ValueError):
                self.engine.process(pcm)

    def test_fir_and_gain(self):
        for freq in (400., 12000.):
            t = Timeline(Window(9600), 0)
            x = np.sin(2*np.pi*freq*np.arange(9600)/48000)
            t.push(np.rint(16000*x).astype(np.int16))
            samples = t.audio[-3000:]
            if freq == 400:
                self.assertGreater(samples.std(), .3)
            else:
                self.assertLess(samples.std(), .001)
        wet = np.full(10 * HOP, .2, np.float32)
        np.testing.assert_allclose(match_level(wet, wet / 4, .5), wet / 2)
        np.testing.assert_array_equal(match_level(wet, wet * 0, 0), 0)
        np.testing.assert_array_equal(match_level(wet * 0, wet, .5), 0)

    def test_exact_file_length_and_tail(self):
        class Delayed:
            def reset(self):
                self.buf = np.zeros(DELAY + OVERLAP + SEARCH, np.int16)

            def process(self, pcm, options):
                data = np.concatenate((self.buf, pcm))
                self.buf = data[len(pcm):]
                return data[:len(pcm)]

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for size in BLOCKS:
            for n in (1, size - 1, size, size + 1, size * 2 + 3053):
                source = root / "input.wav"
                x = np.arange(n, dtype="<i2") + 1
                with wave.open(str(source), "wb") as f:
                    f.setparams((1, 2, 48000, len(x), "NONE", ""))
                    f.writeframes(x.tobytes())
                dest = BytesIO()
                render(Delayed(), Options(), source, dest, size)
                dest.seek(0)
                with wave.open(dest, "rb") as f:
                    self.assertEqual(f.getnframes(), n)
                    self.assertEqual(f.readframes(n), x.tobytes())
        for width in (2, 3, 4):
            values = [-32768, -12000, 0, 32767]
            data = b"".join((i << (8 * (width - 2))).to_bytes(width, "little", signed=True) for i in values)
            np.testing.assert_array_equal(pcm16(data, width), values)
