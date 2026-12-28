import unittest
from concurrent.futures import ThreadPoolExecutor

try:
    import numpy as np
except ImportError:
    np = None
else:
    from scripts.rvcn.causal_audio import AttackEnvelope, Preview, Residual, SoftAttack, SpeechPreview, WhisperPresence


@unittest.skipIf(np is None, "requires numpy")
class CausalAudioTests(unittest.TestCase):
    def setUp(self):
        self.random = np.random.default_rng(103)
        self.x = self.random.normal(size=(96, 12)).astype("f")
        self.model = Residual(self.random.normal(size=(60, 12)), np.zeros(12))

    def test_context_is_bounded_and_last_frame_is_original(self):
        with self.assertRaises(ValueError):
            Preview(self.model, 3839)
        p = Preview(self.model, 4080)
        y = p.apply(self.x[:31], 10)
        np.testing.assert_array_equal(y[-1], self.x[30])
        for t in (0, 7, 13, 25):
            p.reset()
            alt = self.x[:31].copy()
            alt[t + 5:] *= -10
            before = alt.copy()
            np.testing.assert_array_equal(p.apply(alt, 10)[:t + 1], y[:t + 1])
            np.testing.assert_array_equal(alt, before)
        self.assertFalse(self.model.matrix.flags.writeable)

    def test_fourth_successor_is_used_without_a_fifth_or_an_extra_packet(self):
        m = np.zeros((5, 1), "f")
        m[4, 0] = 2.
        p = Preview(Residual(m, np.zeros(1)), 4080)
        x = np.arange(20, dtype="f")[:, None]
        y = p.apply(x[:10], 10)
        np.testing.assert_array_equal(y[:6], x[:6] + x[4:10])
        np.testing.assert_array_equal(y[-4:, 0], x[6:10, 0] + 9 * np.array([.75, .5, .25, 0]))
        saved = y.copy()
        # Two new frames complete the first two formerly provisional rows.
        z = p.apply(x[2:12], 2)
        np.testing.assert_array_equal(z[:6], x[2:8] + x[6:12])
        np.testing.assert_array_equal(y, saved)

    def test_state_is_private_and_resettable(self):
        def run(start):
            s = Preview(self.model, 4080)
            values = []
            for i in range(start, start + 50, 10):
                frames = self.x[i:i + 31]
                result = s.apply(frames, 10)
                fresh = Preview(self.model, 4080).apply(frames, 10)
                np.testing.assert_allclose(result, fresh, atol=5.e-6, rtol=5.e-6)
                values.append(result.copy())
                result.fill(5)
            s.reset()
            np.testing.assert_array_equal(s.apply(self.x[start:start + 31], 10), values[0])
            return values
        with ThreadPoolExecutor(3) as pool:
            independent = list(pool.map(run, (0, 3, 6)))
        for i, series in enumerate(independent):
            np.testing.assert_array_equal(run(3 * i), series)

    def test_fit_and_low_rank(self):
        f = self.x.reshape(-1, 2, 12)
        x = f[:, 0]
        y = x + f[:, 1] * .2
        model = Residual.fit(f, y, .005)
        out = Preview(model, 960).apply(self.x, 10)[::2]
        self.assertLess(np.mean((out - y) ** 2), np.mean((x - y) ** 2) / 3)
        with self.assertRaises(ValueError):
            Residual.fit(np.zeros_like(f), y)
        low = Residual(np.eye(12, 4), np.ones(12), np.eye(4, 12))
        y = Preview(low, 0).apply(self.x, 10)
        expected = self.x + .5
        expected[:, :4] += .5 * self.x[:, :4]
        np.testing.assert_allclose(y, expected, atol=1.e-6)
        self.assertEqual(Preview(self.model, 4080).apply(self.x[:1], 1).shape, (1, 12))

    def test_speech_preview_keeps_attack_before_blending_sustained(self):
        a = Residual(np.zeros((5, 1)), np.array([2.]))
        b = Residual(np.zeros((5, 1)), np.array([4.]))
        pipe = SpeechPreview(a, 4080, b)
        f = np.zeros((31, 1), 'f')
        x = np.r_[np.zeros(80 + 40 * 320), np.full(31 * 320, .02)]
        out = pipe.apply(f, 10, x)
        np.testing.assert_array_equal(out[:14], 1.)
        np.testing.assert_allclose(out[14:24, 0], 1 + np.arange(1, 11) / 10.)
        np.testing.assert_array_equal(out[24:27], 2.)
        np.testing.assert_array_equal(out[-4:, 0], [1.5, 1., .5, 0.])
        # An incomplete frame at the end must not move the activity window.
        pipe.reset()
        np.testing.assert_array_equal(pipe.apply(f, 10, np.r_[x, np.zeros(319)]), out)
        # No correction on a stationary bed, even if a previous window was voiced.
        np.testing.assert_array_equal(pipe.apply(f, 10, np.full_like(x, .002)), f)
        np.testing.assert_array_equal(f, 0.)

    def test_speech_preview_respects_future_budget_and_history(self):
        y = np.full(80 + (40 + len(self.x)) * 320, .002)
        y[80 + (40 + 19) * 320:] = .12
        second = Residual(self.model.matrix * .3, self.model.bias)
        stream = SpeechPreview(self.model, 4080, second)
        for i in range(0, 60, 10):
            x = y[i * 320:(i + 40 + 31) * 320 + 80]
            f = self.x[i:i + 31]
            out = stream.apply(f, 10, x)
            once = SpeechPreview(self.model, 4080, second)
            np.testing.assert_allclose(out, once.apply(f, 10, x), atol=5.e-6, rtol=5.e-6)
            if i == 0:
                np.testing.assert_array_equal(out[:15], f[:15])
                self.assertFalse(np.array_equal(out[15], f[15]))
            out.fill(-9.)
        stream.reset()
        np.testing.assert_array_equal(stream.apply(f, 10, x), once.apply(f, 31, x))

    def test_speech_preview_requires_compatible_inputs(self):
        with self.assertRaises(ValueError):
            SpeechPreview(self.model, 4080, Residual(np.eye(12), np.zeros(12)))
        with self.assertRaises(ValueError):
            SpeechPreview(self.model, 4080, Residual(np.zeros((5, 1)), np.zeros(1)))
        pipe = SpeechPreview(self.model, 4080)
        size = 80 + (40 + len(self.x)) * 320
        for bad in (np.zeros(size - 1), np.zeros(size, "i2"), np.full(size, np.nan),
                    np.zeros((1, size))):
            with self.assertRaises(ValueError):
                pipe.apply(self.x, 10, bad)
        f = self.x[:1]
        np.testing.assert_array_equal(pipe.apply(f, 1, np.zeros(size)), f)

    def test_presence_is_wet_only_and_packet_independent(self):
        t = np.arange(48000)
        x = self.random.normal(0., .016, len(t))
        y = np.rint(173 * np.sin(.031 * t) + 28 * np.sin(.62 * t)).astype("i2")
        y[::17] = 0
        x[:14400] = 0.
        y[:14400] = 0
        y[17040:17044] = [32767, -32768, 30000, -30000]
        saved = y.copy()
        stream = WhisperPresence()
        out = stream.apply(x, y)
        self.assertTrue(np.any(y[19200:24000] != out[19200:24000]))
        np.testing.assert_array_equal(y, saved)
        np.testing.assert_array_equal(out[17040:17044], y[17040:17044])
        np.testing.assert_array_equal(np.sign(out), np.sign(y))
        np.testing.assert_array_equal(out[-4800:], y[-4800:])
        for n in (480, 960, 9600):
            stream.reset()
            pieces = [stream.apply(x[i:i+n], y[i:i+n]) for i in range(0, len(y), n)]
            np.testing.assert_array_equal(np.concatenate(pieces), out)
        stream.reset()
        # A dry waveform never reaches a wholly silent or quantized wet block.
        np.testing.assert_array_equal(stream.apply(x, np.zeros_like(y)), 0)
        with self.assertRaises(ValueError):
            stream.apply(x, y.astype("f"))

    def test_presence_requires_a_gap_and_a_weak_output(self):
        x = self.random.normal(0, .01, 9600)
        wet = np.full(9600, 210, 'i2')
        z = np.zeros_like(wet)
        stream = WhisperPresence()
        np.testing.assert_array_equal(stream.apply(x, wet), wet)
        stream.apply(z.astype('f'), z)
        np.testing.assert_array_equal(stream.apply(x, wet), wet)
        for _ in range(2):
            stream.apply(z.astype('f'), z)
        loud = np.full_like(wet, 14000)
        np.testing.assert_array_equal(stream.apply(x, loud), loud)
        stream.reset()
        np.testing.assert_array_equal(stream.apply(x, wet), wet)

    def test_protected_attack_never_fills_gaps_or_raises_peaks(self):
        guard = SoftAttack()
        t = np.arange(9600)
        x = .014 * np.sin(.082 * t)
        y = np.rint(44 * np.sin(.7 * t)).astype('i2')
        def prime():
            for _ in range(2):
                silence = np.zeros_like(y)
                np.testing.assert_array_equal(guard.apply(silence.astype('f'), silence), silence)
        y[::7] = 0
        y[127:129] = [-32768, 32767]
        saved = y.copy()
        prime()
        first = guard.apply(x, y)
        self.assertEqual(first.dtype, np.int16)
        np.testing.assert_array_equal(first[127:129], y[127:129])
        np.testing.assert_array_equal(np.sign(first), np.sign(y))
        np.testing.assert_array_equal(y, saved)
        a = np.abs(first[:1920].astype('i4'))
        b = np.abs(y[:1920].astype('i4'))
        self.assertGreater(np.count_nonzero(a > b), 100)
        guard.reset()
        np.testing.assert_array_equal(guard.apply(x, y), y)
        prime()
        np.testing.assert_array_equal(guard.apply(x, y), first)
        np.testing.assert_array_equal(guard.apply(x, np.zeros_like(y)), 0)

    def test_soft_attack_keeps_steady_floor_unchanged(self):
        guard = SoftAttack()
        q = np.full(9600, 8, 'i2')
        z = np.zeros_like(q)
        for _ in range(4):
            guard.apply(z.astype('f'), z)
        for _ in range(4):
            np.testing.assert_array_equal(guard.apply(np.full(len(q), .0004), q), q)
        with self.assertRaises(ValueError):
            guard.apply(q.astype('f'), q[:-1])

    def test_attack_does_not_mix_dry_or_trigger_on_background(self):
        state = AttackEnvelope()
        z = np.zeros(9600, "i2")
        for _ in range(2):
            np.testing.assert_array_equal(state.apply(z.astype('f'), z), z)
        np.testing.assert_array_equal(state.apply(np.ones(9600) * .1, z), z)
        state.reset()
        for _ in range(4):
            wet = np.full(9600, 20, "i2")
            np.testing.assert_array_equal(state.apply(np.ones(9600) * .0002, wet), wet)
        with self.assertRaises(ValueError):
            state.apply(z[:-1].astype('f'), z)
        with self.assertRaises(ValueError):
            state.apply(z, z)

    def test_attack_needs_a_gap_and_releases_during_speech(self):
        state = AttackEnvelope()
        silence = np.zeros(9600, "i2")
        dry = np.full(9600, .05, "f")
        wet = np.full(9600, 120, "i2")
        state.apply(silence.astype("f"), silence)
        np.testing.assert_array_equal(state.apply(dry, wet), wet)
        for _ in range(2):
            state.apply(silence.astype("f"), silence)
        first = state.apply(dry, wet)
        self.assertGreater(int(first.max()), 120)
        tail = state.apply(dry, wet)
        self.assertLessEqual(abs(int(tail[0]) - int(first[-1])), 1)
        state.apply(dry, wet)
        np.testing.assert_array_equal(state.apply(dry, wet), wet)

    def test_reject_invalid_coefficients_and_reset_short_history(self):
        with self.assertRaises(ValueError):
            Residual(np.full((12, 12), np.nan), np.zeros(12))
        with self.assertRaises(ValueError):
            Residual(np.ones((72, 12)), np.zeros(12))
        with self.assertRaises(ValueError):
            Residual(np.ones((12, 6)), np.zeros(12), np.eye(12))
        for right in (0, 2, 4):
            model = Residual(np.ones(((right + 1) * 12, 12)), np.zeros(12))
            pipe = Preview(model, right * 960)
            pipe.apply(self.x[:50], 12)
            for count in (31, 2, 1):
                result = pipe.apply(self.x[:count], 10)
                np.testing.assert_array_equal(result, Preview(model, 4080).apply(self.x[:count], 10))

    def test_protect_breath_and_leave_transient_untouched(self):
        z = np.zeros(9600, "i2")
        x = .055 * np.cos(np.arange(9600) * .051)
        y = np.rint(x * 3000).astype("i2")
        y[5762:5766] = [-15600, 31200, -32768, 32000]
        state = AttackEnvelope()
        for _ in range(2):
            state.apply(z.astype('f'), z)
        before = y.copy()
        out = state.apply(x, y)
        a, b = np.abs(out.astype("i4")), np.abs(y.astype("i4"))
        self.assertEqual(out.shape, y.shape)
        self.assertEqual(out.dtype, y.dtype)
        self.assertTrue(np.any(a > b))
        self.assertTrue(np.all(a >= b))
        self.assertTrue(np.all(a <= np.rint(b * 10 ** (4.5 / 20))))
        np.testing.assert_array_equal(np.sign(out), np.sign(y))
        np.testing.assert_array_equal(y, before)
        np.testing.assert_array_equal(out[5762:5766], y[5762:5766])
        state.reset()
        np.testing.assert_array_equal(state.apply(x, y), y)
