import unittest

import numpy as np

from scripts.score_hybrid import LENGTH, SPAN, aligned, performance, similarity


class HybridScore(unittest.TestCase):
    def test_repeat_floor_and_limits(self):
        floor = np.array([3., 8., .03, 5.])
        self.assertEqual(similarity(floor, floor), 100.)
        self.assertEqual(similarity(np.zeros(4), floor), 100.)
        self.assertEqual(similarity(floor + SPAN * 2, floor), 0.)
        self.assertAlmostEqual(similarity(floor + SPAN / 2, floor), 50.)

    def test_constant_latency_and_gain(self):
        x = np.zeros(LENGTH)
        x[4000:24000] = .1
        y = np.pad(2 * x, (4800, 0))
        np.testing.assert_allclose(aligned(x, y), aligned(x, x))
        with self.assertRaises(ValueError):
            aligned(x, y[:-1])

    def test_duplicate_snapshots_and_missing_data(self):
        rows = [dict(blocks=i, chunk=75, rtt=20, passthrough=False) for i in range(1, 151)]
        end = dict(blocks=150, recordMatch=True, dropped=0, inputDropped=0,
                   mainDropped=0, mainUnderruns=0, autoResets=0, resetCount=0)
        extra = [dict(rows[4], rtt=200)] * 100
        self.assertEqual(performance(extra + rows + [end])["performance"], 90.)
        self.assertEqual(performance(rows + [dict(end, mainUnderruns=1)])["performance"], 0.)
        with self.assertRaises(ValueError):
            performance(rows[:-1] + [end])
