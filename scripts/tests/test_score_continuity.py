import unittest

import numpy as np

from scripts.score_continuity import attacks, detail


class Continuity(unittest.TestCase):
    def test_wake_cannot_hide_in_an_average(self):
        x = np.zeros(19200, np.int16)
        x[0:400] = 100
        x[9601:9800] = 1
        x[9800:14500] = 800
        self.assertTrue(attacks(x, x, 1920)["identicalWake"])
        y = x.copy()
        y[9601:9800] = 0
        y[9600] = -32768
        result = attacks(x, y, 1920)
        self.assertFalse(result["identicalWake"])
        self.assertEqual(result["events"][1]["delaySamples"], 199)
        self.assertEqual(result["onsetDriftSamples"], 199)
        self.assertEqual(result["newClips"], 1)
        self.assertEqual(result["maxNewBoundaryStep"], 1.)
        with self.assertRaises(ValueError):
            attacks(x, x[1:], 1920)
        self.assertFalse(attacks(x[9600:], x[9600:], 1920)["identicalWake"])

    def test_separate_voicing_and_octaves(self):
        ref = np.ones((7, 64)), np.full(10, 200.), np.ones(10)
        hz = np.array([0., 400., 100., 200., 200.] * 2)
        summary = detail(ref, (ref[0], hz, ref[2]))
        self.assertEqual(summary["voicingErrorPct"], 20.)
        self.assertEqual(summary["octaveErrorPct"], 50.)
        self.assertEqual(summary["highBandErrorP95Db"], 0.)
