"""Public protocol 2 checks. Run with python -IB test_protocol.py."""
from pathlib import Path
import sys
import unittest

import numpy as np

if __package__:
    from . import score_kit, score_voice, voice_reference
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import score_kit
    import score_voice
    import voice_reference


class ProtocolTests(unittest.TestCase):
    def test_reference_uses_native_context_before_resampling(self):
        for rate in (40000, 48000):
            data = np.zeros(rate * 32, dtype=np.float32)
            data[rate - 1] = data[-rate] = 1
            data[rate * 3] = .5
            result = voice_reference._reference_pcm(data, rate)
            self.assertEqual(result.shape, (30 * 48000,))
            self.assertEqual(np.argmax(abs(result)), 2 * 48000)
            self.assertEqual(np.count_nonzero(result[:48000]), 0)
            self.assertEqual(np.count_nonzero(result[-48000:]), 0)
            if rate == 48000:
                np.testing.assert_array_equal(result, data[rate:-rate])
            with self.assertRaises(ValueError):
                voice_reference._reference_pcm(data[1:], rate)
        with self.assertRaises(ValueError):
            voice_reference._reference_pcm(np.ones(32 * 32000, np.float32), 32000)

    def test_synthetic_reference(self):
        report = score_kit.evaluate(*score_kit.demo())
        self.assertEqual(report["protocol"], 2)
        self.assertEqual(report["mode"], "reference")
        self.assertNotIn("preservation", report)
        for key, expected in dict(voice=98.7457, colour=97.4102, shape=98.9053,
                                  contour=99.9487, rhythm=99.9777).items():
            self.assertAlmostEqual(report[key], expected, delta=0.02, msg=key)
        self.assertNotIn("performance", report)
        self.assertNotIn("p95_ms", report)

    def test_pitch_and_colour(self):
        # Half the voiced frames are missing. All other factors are perfect.
        mel = np.tile(np.linspace(0.1, 0.9, 64), (197, 1))
        hz = np.full(200, 220.0)
        level = np.linspace(0.02, 1.0, 200)
        dry, ref = (mel, hz, level), (mel[:, ::-1], hz, level)
        half = (ref[0], np.where(np.arange(200) < 100, hz, 0), level)
        report = score_voice.acoustic(dry, ref, half)
        self.assertAlmostEqual(report["contour"], 50)
        self.assertAlmostEqual(report["voice"], 100 * 0.5 ** 0.20)
        self.assertAlmostEqual(score_voice.acoustic(dry, ref, dry)["voice"], 0)
        with self.assertRaises(ValueError):
            score_voice.acoustic(dry, dry, ref)

    def test_pair_only_scores_preservation(self):
        source, _, candidate = score_kit.demo()
        paired = score_kit.evaluate(source, candidate)
        self.assertEqual(paired["mode"], "pair")
        self.assertFalse(paired["diagnostics"]["identicalAfterAlignment"])
        for key in ("voice", "colour", "shape"):
            self.assertNotIn(key, paired)
        self.assertAlmostEqual(paired["preservation"],
                               paired["contour"] ** (4/7) * paired["rhythm"] ** (3/7))
        same = score_kit.evaluate(source, candidate=source)
        self.assertTrue(same["diagnostics"]["identicalAfterAlignment"])
        self.assertAlmostEqual(same["preservation"], 100.)
        with self.assertRaises(ValueError):
            score_kit.evaluate(source, candidate, aligned_target=True)

    def test_pair_flags_are_separate_from_weighted_factors(self):
        dry = np.full(4800, .05)
        candidate = dry.copy()
        candidate[480:2400] = 0
        candidate[3500] = .9
        def level(x):
            return np.sqrt((x.reshape(-1, 480)**2).mean(axis=1))
        diag = score_voice.pair_diagnostics(dry, candidate, level(dry), level(candidate))
        self.assertEqual(diag["suspectedGaps"], 1)
        self.assertEqual(diag["suspectedGapMs"], 40)
        self.assertEqual(diag["abruptStepFrames"], 1)

    def test_cost_normalizes_by_audio_duration(self):
        for gmac, ms in [(50, 200), (100, 400)]:
            report = score_voice.cost(gmac * 10**9, ms)
            self.assertEqual(report["tflop_per_audio_second"], 0.5)
            self.assertEqual(report["performance"], 200)

    def test_continuity_is_independent_of_compute(self):
        rows = [dict(blocks=i, chunk=75, passthrough=False, pitch=0, speaker=0, slot=1,
                     backend="test", profile="fixed", rtt=30) for i in range(3, 161)]
        end = dict(blocks=160, recordMatch=True, dropped=0, inputDropped=0, mainDropped=0,
                   mainUnderruns=0, autoResets=0, resetCount=0)
        self.assertTrue(score_voice.timing([*rows, end])["continuous"])
        self.assertFalse(score_voice.timing([*rows, dict(end, mainUnderruns=1)])["continuous"])
        with self.assertRaises(ValueError):
            score_voice.timing([*rows[1:], end])


if __name__ == "__main__":
    unittest.main()
