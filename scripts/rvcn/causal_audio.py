"""CPU replay helpers for evaluating a causal ContentVec encoder.

One projection and envelope per stream. Share only the read-only coefficients.
For a discontinuity reset both objects, including when replacing the encoder.
No encoder weights, voice samples or calibration data are bundled here.
"""
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, eq=False)
class Residual:
    """Predict a correction to the current embedding using up to four successors."""

    matrix: np.ndarray
    bias: np.ndarray
    output: np.ndarray | None = None

    def __post_init__(self):
        for field in ("matrix", "bias", "output"):
            arr = getattr(self, field)
            if arr is not None:
                value = np.array(arr, dtype=np.float32, order="C", copy=True)
                if not np.isfinite(value).all():
                    raise ValueError("Non-finite coefficient")
                value.setflags(write=False)
                object.__setattr__(self, field, value)
        width = self.bias.size
        if self.bias.shape != (width,) or not width or self.matrix.ndim != 2:
            raise ValueError("Expected a matrix and a channel vector")
        rows, cols = self.matrix.shape
        if rows % width or not width <= rows <= 5 * width or not cols:
            raise ValueError("Expected one to five concatenated ContentVec frames")
        if (self.output is None and cols != width) or (
                self.output is not None and self.output.shape != (cols, width)):
            raise ValueError("Incompatible output projection")

    @classmethod
    def fit(cls, windows, target, penalty=.5):
        """Fit on aligned [examples, 1+right, channels] and [examples, channels]."""
        x, y = (np.asarray(a, dtype=np.float32) for a in (windows, target))
        if (x.ndim != 3 or not 1 <= x.shape[1] <= 5 or not x.shape[2] or
                y.shape != x[:, 0].shape or len(y) < 2 or not np.isfinite(penalty) or penalty <= 0):
            raise ValueError("Invalid calibration windows, targets or regularization")
        diff = y - x[:, 0]
        flat = x.reshape(len(x), -1)
        center = flat.mean(0)
        a = flat - center
        gram = a.T @ a
        variance = gram.trace() / len(gram)
        if not np.isfinite(variance) or variance <= 0:
            raise ValueError("Calibration input has no variation")
        gram.flat[::len(gram) + 1] += penalty * variance
        mean = diff.mean(0)
        matrix = np.linalg.solve(gram, a.T @ (diff - mean))
        return cls(matrix, mean - center @ matrix)


class Preview:
    """Refine already available frames without queuing another packet.

    Apply half the fitted residual. Fade it toward zero at the open edge
    where fewer successor frames are available. One step is 20 ms.
    """

    def __init__(self, residual: Residual, overlap_samples: int):
        self.model = residual
        self.right = residual.matrix.shape[0] // residual.bias.size - 1
        # The encoder advances 20 ms per embedding. PCM runs at 48 kHz.
        if not isinstance(overlap_samples, (int, np.integer)) or self.right * 960 > overlap_samples:
            raise ValueError("Right context exceeds the existing overlap")
        self.taper = np.linspace(1, 0, self.right + 1, dtype=np.float32)[1:, None]
        self.reset()

    def reset(self):
        self._last = None

    def apply(self, frames, advance: int):
        """Read an unmodified L12 window. Advance counts new rows since the last call.

        Consecutive windows must agree on the unmodified, overlapping
        rows. Reset after a discontinuity or any change of projection.
        """
        f = np.asarray(frames, dtype=np.float32)
        model = self.model
        if (f.ndim != 2 or not len(f) or f.shape[1] != model.bias.size
                or not isinstance(advance, (int, np.integer)) or advance < 1):
            raise ValueError("Invalid feature window or hop")
        # Reuse only mature rows. The last few previously provisional rows
        # can now use real context. PCM returned to the caller stays final.
        r = self.right
        out = np.empty_like(f)
        count = 0
        if self._last is not None and self._last.shape == f.shape:
            count = max(0, len(f) - advance - r)
            out[:count] = self._last[advance:advance + count]
        tail = f[count:]
        if r:
            extended = np.pad(tail, ((0, r), (0, 0)), mode="edge")
            frames = np.lib.stride_tricks.sliding_window_view(extended, r + 1, axis=0)
            features = np.ascontiguousarray(frames.swapaxes(1, 2)).reshape(len(tail), -1)
        else:
            features = tail
        adjustment = features @ model.matrix
        if model.output is not None:
            adjustment = adjustment @ model.output
        adjustment += model.bias
        if r:
            adjustment[-r:] *= self.taper[-len(tail):]
        out[count:] = tail + .5 * adjustment
        self._last = out.copy()
        return out


class SpeechPreview:
    """Choose the correction from past activity, without mixing any dry signal.

    The input is a chronological 16 kHz window ending at the current packet.
    The embeddings are its last N complete rows (400 samples, stride 320).
    Keep the attack model on a quiet restart and fade to the sustained model
    only after the attack. A stationary noise floor needs neither correction.
    """

    def __init__(self, attack: Residual, overlap_samples: int, sustained: Residual | None = None):
        self.attack = Preview(attack, overlap_samples)
        self.sustained = Preview(sustained, overlap_samples) if sustained is not None else None
        if self.sustained and (self.attack.right != self.sustained.right
                               or attack.bias.size != sustained.bias.size):
            raise ValueError("Incompatible preview models")

    def reset(self):
        self.attack.reset()
        if self.sustained:
            self.sustained.reset()

    def _activity(self, audio, rows):
        x = np.asarray(audio)
        if x.ndim != 1 or x.dtype.kind != "f" or not np.isfinite(x).all():
            raise ValueError("Expected a mono float window")
        end = len(x) - (len(x) - 400) % 320
        first = end - (rows + 40) * 320
        if first < 0:
            raise ValueError("Need 40 preceding frames for activity estimation")
        waves = x[first:end].reshape(-1, 320).astype(np.float64)
        db = 10 * np.log10(np.mean(waves * waves, axis=1) + 1.e-14)
        slide = np.lib.stride_tricks.sliding_window_view

        # Disable the *correction*, never the encoder, on a very flat bed
        # below -42 dBFS. Unlock before an attack within the same right budget.
        levels = slide(db[-rows - 9:], 8)
        flat = np.clip((3. - np.ptp(levels, axis=1)) / 1.8, 0., 1.)
        flat *= np.clip((-42. - levels[:, -1]) / 6., 0., 1.) * np.clip((levels[:, -1] + 75) / 10, 0., 1.)
        bed = np.minimum(np.convolve(flat, [.50, .33, .17], mode="valid"), flat[2:])
        r = self.attack.right
        active = np.asarray(1. - bed, np.float32)
        if r:
            active = slide(np.pad(active, (0, r), mode="edge"), r + 1).max(1)
        if not self.sustained:
            return active, None

        # Require 200 ms of quiet. Protect the first 280 ms and interpolate
        # over the next 200 ms. This estimate never uses a successor frame.
        quiet = slide(db < -46., 10).all(1)
        age = np.argmax(np.pad(slide(quiet, 32)[:, ::-1], ((0, 0), (0, 1)), constant_values=True), axis=1)
        return active, np.clip((age - 14) / 10., 0., 1.).astype(np.float32)

    def apply(self, frames, advance: int, audio):
        f = np.asarray(frames, dtype=np.float32)
        if f.ndim != 2 or not len(f):
            raise ValueError("Expected a non-empty feature window")
        active, age = self._activity(audio, len(f))
        a = self.attack.apply(f, advance)
        # Even in silence both preview rings must advance by the same amount.
        if self.sustained:
            b = self.sustained.apply(f, advance)
            a += age[:, None] * (b - a)
        return np.where(active[:, None] == 1, a, f + active[:, None] * (a - f))


def _matched_pcm(aligned_dry, pcm):
    y, x = np.asarray(pcm), np.asarray(aligned_dry)
    if (y.ndim != 1 or not len(y) or len(y) % 480 or y.dtype != np.int16
            or x.shape != y.shape or x.dtype.kind != "f" or not np.isfinite(x).all()):
        raise ValueError("Expected matching 48 kHz mono blocks")
    return x, y


class AttackEnvelope:
    """Restore quiet attacks on the wet signal alone. No gate or dry bypass."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._history = np.zeros((2, 4))
        self._quiet, self._age = 0, 40
        self._gain = self._end = self._previous = 0.

    @staticmethod
    def _goal(dry, wet):
        def ramp(x):
            return max(0., min(1., x))
        weak = ramp((dry + 53) / 8) * ramp((wet + 69) / 9) * ramp((-wet - 33) / 10)
        lift = weak * min(4.5, max(0., .72 * (dry + 2 - wet)))
        gentle = 1.2 * ramp((dry + 45) / 9) * ramp((dry + 8 - wet) / 4) * ramp((-wet - 9) / 6)
        return max(lift, gentle)

    def apply(self, aligned_dry, pcm):
        """Take a matching float dry reference and PCM16 output on a 10 ms grid."""
        x, y = _matched_pcm(aligned_dry, pcm)
        wet = y / 32768.
        energy = np.mean(np.stack((x, wet)).reshape(2, -1, 480) ** 2, axis=2)
        history = np.concatenate((self._history, energy), axis=1)
        self._history = history[:, -4:].copy()
        frames = np.lib.stride_tricks.sliding_window_view(history, 5, axis=1)
        levels = 10 * np.log10(frames.mean(2) + 1.e-15)
        gains = [self._gain]
        for dry_db, wet_db in levels.T:
            if dry_db < -56:
                self._quiet += 1
            else:
                if self._quiet >= 24:
                    self._age = 0
                self._quiet = 0
            goal = 0.
            if self._age < 40 and wet_db > -69:
                goal = self._goal(dry_db, wet_db) * min(1., (40 - self._age) / 12)
            self._age += 1
            self._gain += (.42 if goal > self._gain else .24) * (goal - self._gain)
            if self._gain < 1.e-4:
                self._gain = 0.
            gains.append(self._gain)
        previous, self._previous = self._previous, wet[-1]
        if not any(gains):
            self._end = 0.
            return y

        # Limit the extra gain around existing transients. Use only the
        # current packet. Carry the boundary gain without a discontinuity.
        peaks = np.max(np.abs(wet.reshape(-1, 480)), axis=1)
        slopes = np.max(np.abs(np.diff(wet, prepend=previous)).reshape(-1, 480), axis=1)
        pressure = np.maximum(peaks / .18, slopes / .08)
        allowed = np.clip(-20 * np.log10(np.maximum(pressure, 1.e-6)), 0., 4.5)
        cap = np.minimum(np.r_[4.5, allowed], np.r_[allowed, 4.5])
        cap[0] = self._end
        slope = np.arange(len(cap)) * 1.5
        cap = np.minimum.accumulate(cap - slope) + slope
        cap = np.minimum.accumulate((cap + slope)[::-1])[::-1] - slope
        cap = np.maximum(cap, self._end - slope)
        self._end = min(cap[-1], self._gain)
        t = np.arange(1, len(y) + 1)
        knots = np.arange(len(cap)) * 480
        db = np.minimum(np.interp(t, knots, gains), np.interp(t, knots, cap))
        mag = np.abs(y.astype(np.float64))
        lift = mag * np.expm1(db * (np.log(10.) / 20))
        lift = np.minimum(lift, np.maximum(0., (.9 * 32768 - mag) * .5))
        return (np.sign(y) * np.rint(mag + lift)).astype(np.int16)


class WhisperPresence:
    """Optional high shelf on a faint, dull attack, after AttackEnvelope.

    Only the converted signal feeds the filter. Its strength depends on the
    energy and first differences of aligned dry/wet audio. This can restore
    spectral balance, but cannot recover a missing consonant from silence.
    """

    def __init__(self):
        self._lowpass = np.exp((-2 * np.pi * 920 / 48000) * np.arange(64))
        self._lowpass /= self._lowpass.sum()
        self.reset()

    def reset(self):
        self._tail = np.zeros(len(self._lowpass) - 1)
        self._history = np.zeros((4, 4))
        self._gain = 0.
        self._quiet, self._age = 0, 40

    def _strength(self, x, wet):
        dry, converted = x.reshape(-1, 480), wet.reshape(-1, 480)

        def power(signal):
            return np.mean(signal * signal, axis=1)

        # Estimate brightness from 50 ms of energy on a 10 ms grid. Avoid a
        # shelf on already bright, loud, or barely audible output.
        energy = np.stack((power(dry), power(converted),
                           power(np.diff(dry)), power(np.diff(converted))))
        history = np.concatenate((self._history, energy), axis=1)
        self._history[:] = history[:, -4:]
        frames = np.lib.stride_tricks.sliding_window_view(history, 5, axis=1)
        d, w, dh, wh = 10 * np.log10(frames.mean(-1) + 1.e-14)

        def ramp(level):
            return np.clip(level, 0., 1.)

        soft = ramp((d + 53) / 9) * ramp((-d - 20) / 10) * ramp((w + 65) / 10) * ramp((-w - 14) / 12)
        bright = ramp((dh - d + 19) / 13)
        dull = ramp((dh - d - wh + w + 9) / 10)
        weak = ramp((d - w + 6) / 5)
        return d, soft * bright * dull * weak

    def apply(self, aligned_dry, pcm):
        x, y = _matched_pcm(aligned_dry, pcm)
        wet = y / 32768.
        levels, strength = self._strength(x, wet)
        gains = [self._gain]
        for level, goal in zip(levels, strength):
            if level < -55:
                self._quiet += 1
            else:
                if self._quiet >= 24:
                    self._age = 0
                self._quiet = 0
            goal *= max(0., min(1., (40 - self._age) / 12))
            self._age += 1
            self._gain += (.48 if goal > self._gain else .2) * (goal - self._gain)
            if self._gain < 1.e-5:
                self._gain = 0.
            gains.append(self._gain)
        if not any(gains):
            self._tail[:] = wet[-len(self._tail):]
            return y
        smooth = np.convolve(np.concatenate((self._tail, wet)), self._lowpass, "valid")
        self._tail[:] = wet[-len(self._tail):]
        ramp = np.interp(np.arange(1, len(y) + 1), np.arange(len(gains)) * 480, gains)
        # Never reverse a sample, fill in digital zero or raise a large peak.
        mag = np.abs(wet)
        cap = np.minimum(np.maximum(0., mag - 1 / 32768) * .55, np.maximum(0., .82 - mag) * .23)
        delta = np.clip(.48 * ramp * (.96 * wet - smooth), -cap, cap)
        return np.rint(32768 * (wet + delta)).astype(np.int16)


class SoftAttack:
    """Compare protected weak attacks with the original envelope in replay.

    A short second time scale helps when the first 40 ms are nearly missing
    but the following vowel already has enough energy. All three operations
    affect only the rendered voice. Reset them together with the encoder.
    """

    def __init__(self):
        self.envelope = AttackEnvelope()
        self.presence = WhisperPresence()
        self.reset()

    def reset(self):
        self.envelope.reset()
        self.presence.reset()
        self._gain = 0.
        self._quiet, self._age = 0, 7

    def apply(self, aligned_dry, pcm):
        out = self.envelope.apply(aligned_dry, pcm)
        out = self.presence.apply(aligned_dry, out)
        wet = out / 32768.
        frames = np.stack((aligned_dry, wet)).reshape(2, -1, 240)
        dry_db, wet_db = 10 * np.log10(np.mean(frames * frames, axis=-1) + 1.e-14)

        def ramp(x):
            return np.clip(x, 0., 1.)

        # Only address a deficit larger than 8 dB in an audible, very quiet
        # output. Leave loud consonants and the noise floor alone.
        confidence = ramp((dry_db + 54) / 10) * ramp((wet_db + 70) / 10) * ramp((-wet_db - 44) / 10)
        gains = [self._gain]
        for level, goal in zip(dry_db, np.clip(dry_db - wet_db - 8, 0., 6.) * confidence):
            if level < -59:
                self._quiet += 1
            else:
                if self._quiet >= 48:  # 240 ms
                    self._age = 0
                self._quiet = 0
            # Seven 5 ms steps, tapering over the last 65% of the attack.
            goal *= min(1., max(0., (7 - self._age) / (7 * .65)))
            self._age += 1
            self._gain += (.92 if goal > self._gain else .44) * (goal - self._gain)
            if self._gain < .001:
                self._gain = 0.
            gains.append(self._gain)
        if not any(gains):
            return out
        db = np.interp(np.arange(1, len(out) + 1), np.arange(len(gains)) * 240, gains)
        mag = np.abs(wet)
        extra = np.minimum(mag * np.expm1(db * (np.log(10.) / 20)), .6 * np.maximum(0., .09 - mag))
        return np.rint((wet + np.sign(wet) * extra) * 32768).astype(np.int16)
