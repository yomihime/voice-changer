import unittest

import numpy as np

from scripts.score_voice import acoustic, cost, timing


class VoiceScore(unittest.TestCase):
    def setUp(self):
        # Positive, time-varying synthetic spectra with a distinct target tilt.
        bands = np.linspace(.1, .9, 64)
        src = np.tile(bands, (197, 1))
        env = np.linspace(.02, 1., 200)
        pitch = np.full(200, 220.)
        self.dry = src, pitch, env
        self.target = src[:, ::-1], pitch, env

    def test_identity_and_passthrough(self):
        self.assertAlmostEqual(acoustic(self.dry, self.target, self.target)["voice"], 100.)
        self.assertEqual(acoustic(self.dry, self.target, self.dry)["voice"], 0.)
        with self.assertRaises(ValueError):
            acoustic(self.dry, self.dry, self.target)

    def test_pitch_and_voicing(self):
        mel, pitch, rms = self.target
        self.assertEqual(acoustic(self.dry, self.target, (mel, pitch * 2, rms))["voice"], 0.)
        pitch = pitch.copy()
        pitch[100:] = 0.
        self.assertAlmostEqual(acoustic(self.dry, self.target, (mel, pitch, rms))["contour"], 50.)
        with self.assertRaises(ValueError):
            acoustic(self.dry, self.target, (mel, pitch * 0, rms))

    def test_cost(self):
        self.assertAlmostEqual(cost(50_000_000_000)["performance"], 200.)
        self.assertAlmostEqual(cost(100_000_000_000)["tflop_per_audio_second"], 1.)
        for invalid in (0, -1, np.inf, np.nan):
            with self.assertRaises(ValueError):
                cost(invalid)

    def test_continuity_and_deduplication(self):
        events = [dict(blocks=i, pitch=0, speaker=0, slot=1, profile="cpu", backend="hybrid",
                       chunk=75, passthrough=False, rtt=600 if i <= 2 else 40) for i in range(161)]
        final = dict(blocks=160, recordMatch=True, mainDropped=0, dropped=0, inputDropped=0,
                     mainUnderruns=0, autoResets=0, resetCount=0)
        stats = timing([*events, *([events[-1]] * 80), final])
        self.assertTrue(stats["continuous"])
        slow = timing([*[dict(e, rtt=220) for e in events], final])
        self.assertIs(slow["continuous"], False)
        self.assertAlmostEqual(stats["p95_rtf"], .2)
        quick = [dict(e, chunk=15, rtt=42 if 9 <= i <= 11 else 10) for i, e in enumerate(events)]
        short = timing([*quick, final], 40)
        self.assertEqual(short["late_blocks"], 3)
        self.assertEqual(short["longest_late_run"], 3)
        self.assertFalse(short["continuous"])
        self.assertAlmostEqual(short["p95_rtf"], .25)
        self.assertAlmostEqual(cost(20_000_000_000, 40)["tflop_per_audio_second"], 1.)
        self.assertFalse(timing([*events, dict(final, mainUnderruns=1)])["continuous"])
        self.assertFalse(timing([*events[:26], dict(final, blocks=25)])["continuous"])
        with self.assertRaises(ValueError):
            timing([*events[4:], final])
        for edits in (dict(profile="ort"), dict(passthrough=True), dict(pitch=1), dict(chunk=30)):
            with self.assertRaises(ValueError):
                timing([*events[:-1], dict(events[-1], **edits), final])


if __name__ == "__main__":
    unittest.main()
