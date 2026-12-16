# MIT License
#
# Copyright (c) 2024 Project Beatrice
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""Inference-only CPU adaptation of Project Beatrice trainer.py, rc.0.

https://huggingface.co/fierce-cats/beatrice-trainer/blob/f34836de014b86956096878aecb8d3b17feaaa0b/trainer.py
SHA256 c191a4fabdb63730b749fc2fbbe27384223fc27862a06a0d9db713bdee688e83

The export folds normalization affine parameters, residual gains and weight
standardization into the projections. Read tensors in export order directly,
without initializing random parameters or deserializing Python objects.
"""

import math
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F


class _Weights:
    def __init__(self, path: Path, size: int):
        if path.stat().st_size != size:
            raise ValueError(f"Invalid Beatrice weight size: {path.name}")
        values = np.fromfile(path, dtype="<f2", count=size // 2).astype(np.float32)
        if values.nbytes != 2 * size or not np.isfinite(values).all():
            raise ValueError(f"Invalid Beatrice weights: {path.name}")
        self.remaining = torch.from_numpy(values)

    def take(self, *shape):
        count = math.prod(shape)
        tensor = self.remaining[:count].view(shape)
        self.remaining = self.remaining[count:]
        return tensor

    def layer(self, out_channels, *shape, bias=True):
        return self.take(out_channels, *shape), self.take(out_channels) if bias else None

    def check_end(self):
        if self.remaining.numel():
            raise ValueError("Unexpected Beatrice weights")


def _gelu(x):
    return F.gelu(x, approximate="tanh")


def _norm(x, affine=()):
    return F.layer_norm(x, (int(x.size(-1)),), *affine)


def _conv(x, layer, delay=0, groups=1):
    # Keep the same time axis, using 'delay' frames of lookahead.
    padding = layer[0].size(-1) - 1 - delay
    return F.conv1d(x, *layer, padding=padding, groups=groups)[:, :, : x.size(2)]


class _Block:
    def __init__(self, w, channels, expansion, kernel, normalized, attention, kv):
        self.normalized = normalized
        self.attention = attention
        if attention == "self":
            self.qkv = w.layer(3 * channels, channels)
            self.out = w.layer(channels, channels)
        elif attention == "speaker":
            self.query = w.layer(128, channels)
            self.out = w.layer(channels, 128)
            self.kv = kv.layer(256, 128)
        self.depthwise = w.layer(channels, 1, kernel)
        self.expand = w.layer(channels * expansion, channels)
        self.project = w.layer(channels, channels * expansion)

    def _attend(self, x, speaker):
        # Q and K already include the head_dim**(-1/4) export scaling.
        # Head-major packing interleaves Q/K/V (or K/V) inside each head.
        _, channels, length = x.shape
        if self.attention == "self":
            frames = x.view(1, channels, length // 4, 4).permute(0, 3, 2, 1).squeeze(0)
            packed = F.linear(_norm(frames), *self.qkv)
            q, k, v = packed.view(4, length // 4, 4, 3, -1).transpose(1, 2).unbind(3)
            y = F.scaled_dot_product_attention(q, k, v, is_causal=True, scale=1.0)
            y = F.linear(y.transpose(1, 2).reshape(4, length // 4, channels), *self.out)
            return y.permute(2, 1, 0).reshape_as(x)
        q = F.linear(_norm(x.transpose(1, 2)), *self.query).view(1, length, 4, 32).transpose(1, 2)
        k, v = F.linear(speaker, *self.kv).view(1, 384, 4, 2, 32).transpose(1, 2).unbind(3)
        y = F.scaled_dot_product_attention(q, k, v, scale=1.0)
        return F.linear(y.transpose(1, 2).reshape(1, length, 128), *self.out).transpose(1, 2)

    def __call__(self, x, speaker):
        if self.attention:
            x = x + self._attend(x, speaker)
        y = _conv(x, self.depthwise, groups=x.size(1)).transpose(1, 2)
        if self.normalized:
            y = _norm(y)
        y = F.linear(_gelu(F.linear(y, *self.expand)), *self.project)
        return x + y.transpose(1, 2)


class _Stack:
    def __init__(
        self,
        w,
        channels,
        blocks,
        *,
        delay=0,
        embed=3,
        kernel=33,
        expansion=2,
        normalized=True,
        attention=None,
        kv=None,
    ):
        self.delay = delay
        self.strided_attention = attention == "self"
        self.embed = w.layer(channels, channels, embed)
        self.before = w.layer(channels) if normalized else None
        self.blocks = [
            _Block(w, channels, expansion, kernel, normalized, attention, kv) for _ in range(blocks)
        ]
        self.after = w.layer(channels) if normalized else None

    def __call__(self, x, speaker=None):
        length = x.size(2)
        x = _conv(x, self.embed, delay=self.delay)
        if self.before:
            x = _norm(x.transpose(1, 2), self.before).transpose(1, 2)
        if self.strided_attention and length % 4:
            x = F.pad(x, (0, -length % 4))
        for block in self.blocks:
            x = block(x, speaker)
        x = x[:, :, :length]
        if self.after:
            x = _norm(x.transpose(1, 2), self.after).transpose(1, 2)
        return x


class _Phone:
    def __init__(self, w):
        channels = (1, 16, 32, 64, 128, 128, 128)
        self.layers = [w.take(b, a, k) for a, b, k in zip(channels, channels[1:], (10, 3, 3, 3, 3, 2))]
        self.stack = _Stack(w, 128, 20, embed=9, kernel=17, expansion=3, attention="self")
        self.head = w.layer(128, 128, 1)
        w.check_end()

    def __call__(self, x, codebook):
        x = F.pad(x, (40, 40))
        for i, weight in enumerate(self.layers):
            x = _gelu(F.conv1d(x, weight, stride=5 if i == 0 else 2))
        x = _norm(x.transpose(1, 2)).transpose(1, 2)
        phone = F.conv1d(_gelu(self.stack(x)), *self.head)
        # The trainer attaches a vector quantizer hook to the phone head.
        similarity = F.normalize(phone, dim=1, eps=1e-6).transpose(1, 2) @ codebook.T
        codes = codebook[similarity.topk(4).indices].mean(2).transpose(1, 2)
        return codes * (codes.square().mean(1, keepdim=True) + torch.finfo(torch.float32).eps).rsqrt()


def _pitch_features(wave):
    frames = F.pad(wave.squeeze(1), (200, 200)).unfold(-1, 560, 160).transpose(-2, -1)
    spec = torch.fft.rfft(frames, dim=1)[:, :64]
    power = (spec.abs() + 1e-5).log10()
    delta = spec[:, :, 1:] * spec[:, :, :-1].conj()
    delta = F.pad(delta / (delta.abs() + 1e-5), (1, 0))
    features = torch.cat((power, delta.real, delta.imag), dim=1)
    reverse = frames.flip(1)
    a = torch.fft.rfft(reverse, dim=1)
    b = torch.fft.rfft(frames[:, -304:], n=560, dim=1)
    correlation = torch.fft.irfft(a * b, dim=1)[:, 304:]
    energy = reverse.square().cumsum(1)
    diff = energy[:, 303:304] + (energy[:, 304:] - energy[:, :-304]) - 2 * correlation
    diff = (diff.clamp(min=0) * (2 / 304)).sqrt()
    weighted = frames * torch.signal.windows.cosine(560, device=wave.device)[:, None]
    energy = weighted.square().sum(1, keepdim=True).clamp(min=0.001).log10() * 0.5
    return features, diff, energy


class _Pitch:
    def __init__(self, w):
        self.frequency = w.layer(192, 192, 1), w.layer(192, 192, 1)
        self.correlation = w.layer(192, 256, 1), w.layer(192, 192, 1)
        self.stack = _Stack(w, 192, 9, delay=1)
        self.head = w.layer(448, 192, 1)
        w.check_end()

    def __call__(self, wave, shift):
        return self.predict(*_pitch_features(wave), round(shift * 8))

    def predict(self, freq, diff, energy, shift_bins):
        freq = F.conv1d(_gelu(F.conv1d(freq, *self.frequency[0])), *self.frequency[1])
        diff = F.conv1d(_gelu(F.conv1d(diff, *self.correlation[0])), *self.correlation[1])
        logits = F.conv1d(self.stack(_gelu(freq + diff)), *self.head)
        prob = logits.softmax(1)
        unvoiced = prob[:, :1]
        prob = torch.cat((torch.full_like(unvoiced, -100), prob[:, 1:]), dim=1)
        prob = prob.transpose(1, 2).contiguous().view(-1, 1, 448)
        bands = F.conv1d(prob, prob.new_ones(1, 1, 4)).squeeze(1)
        start = bands.argmax(1, keepdim=True)
        peak = bands.gather(1, start) + 1e-6
        lower = bands.gather(1, (start - 96).clamp(min=1)).masked_fill(start <= 96, 0)
        upper = bands.gather(1, (start + 96).clamp(max=444)).masked_fill(start > 348, 0)
        features = torch.cat([unvoiced, (lower / peak).view(1, 1, -1), (upper / peak).view(1, 1, -1)], 1)
        bins = torch.arange(448, device=prob.device)
        quantized = (prob.squeeze(1) * ((start <= bins) & (bins < start + 4))).argmax(1)[None]
        quantized = torch.where(quantized == 0, quantized, (quantized + shift_bins).clamp(1, 447))
        pitch = 55.0 * 2.0 ** (quantized.float() / 96)
        energy = F.pad(energy[:, :, :-1], (1, 0), mode="reflect")
        # Reflect the first two bins explicitly. ORT CUDA cannot pad INT64 on device.
        quantized = torch.cat((quantized[:, 2:3], quantized[:, 1:2], quantized[:, :-2]), dim=1)
        features = F.pad(features[:, :, :-2], (2, 0), mode="reflect")
        return pitch, quantized, torch.cat((energy, features), 1)


def _periodic(ir, window, pitch, excitation):
    length = ir.size(2)
    amplitude = ir[:, :257].exp()
    angle = F.pad(ir[:, 257:], (0, 0, 1, 1))
    angle[:, 1::2] += math.pi
    frequency = pitch.repeat_interleave(240, dim=1) / 24000
    frequency[:, 0] = excitation.phase_origin(frequency)
    phase = (frequency.double().cumsum(1) % 1.0).float()[0]
    times = torch.where(phase[:-1] > phase[1:])[0]
    numerator = 1 - phase[times]
    fraction = numerator / (numerator + phase[times + 1])
    frames = times // 240
    delay = torch.arange(257, device=ir.device, dtype=ir.dtype) * (-math.tau / 512)
    spec = torch.polar(amplitude[0, :, frames].T, angle[0, :, frames].T + delay * fraction[:, None])
    impulses = torch.fft.irfft(spec, n=512, dim=1) * window
    positions = times[:, None] + torch.arange(512, device=ir.device)
    signal = ir.new_zeros(length * 240 + 512)
    signal.index_add_(0, positions.ravel(), impulses.ravel())
    return signal[:-512]


def _fold(x, length, kernel):
    size = (length - 1) * 240 + kernel
    return F.fold(x, (1, size), (1, kernel), stride=(1, 240)).flatten()


def _aperiodic(gain, excitation):
    length = gain.size(2)
    noise = excitation.noise((length + 1) * 240) - 0.5
    spec = torch.stft(
        noise, n_fft=480, hop_length=240, window=noise.new_ones(480), center=False, return_complex=True
    )
    spec[:, 0] = 0
    spec[:, 1:] *= gain
    frames = torch.fft.irfft(spec, n=480, dim=1)
    frames *= torch.hann_window(480, device=gain.device)[None, :, None]
    return _fold(frames, length, 480)[:-240]


def _filter(signal, transfer):
    frames = signal.view(1, -1, 240)
    filtered = torch.fft.irfft(torch.fft.rfft(frames, n=768) * transfer, n=768)
    return _fold(filtered.transpose(1, 2), frames.size(1), 768)[120 : 120 + signal.numel()]


class _Vocoder:
    def __init__(self, w, kv):
        self.pre = _Stack(w, 256, 4, delay=2, embed=7, attention="speaker", kv=kv)
        kv.check_end()
        self.ir = _Stack(w, 256, 2, normalized=False)
        self.ir_post = w.layer(512, 256, 1)
        self.window = w.take(512)
        self.noise = _Stack(w, 256, 1, normalized=False)
        self.noise_post = w.layer(240, 256, 1, bias=False)
        self.post = _Stack(w, 256, 1, normalized=False)
        self.post_filter = w.layer(512, 256, 1, bias=False)
        w.check_end()

    def coefficients(self, x, speaker):
        x = self.pre(x, speaker)
        ir = F.conv1d(F.silu(self.ir(x)), *self.ir_post)
        gain = F.conv1d(F.silu(self.noise(x)), *self.noise_post)
        post = F.conv1d(F.silu(self.post(x)), *self.post_filter)
        return ir, gain, torch.cat((post[:, :1] + 1, post[:, 1:]), dim=1)

    def __call__(self, x, pitch, speaker, excitation):
        ir, gain, post = self.coefficients(x, speaker)
        periodic = _periodic(ir, self.window, pitch, excitation)
        noise = _aperiodic(gain, excitation)
        transfer = torch.fft.rfft(post.transpose(1, 2), n=768)
        return _filter(periodic, transfer) + _filter(noise, transfer)


class Network:
    """Single-example rc.0 model with all tensors on the CPU."""

    def __init__(self, path: Path):
        embeddings = path / "speaker_embeddings.bin"
        size = embeddings.stat().st_size
        count, remainder = divmod(size - 4608, 229888)
        if remainder or not 1 <= count <= 256:
            raise ValueError("Invalid Beatrice speaker embeddings size")
        self.speaker_count = count
        e = _Weights(embeddings, size)
        self.codebooks = e.take(count, 512, 128)
        self.speakers = e.take(count, 256)
        self.formant = e.take(9, 256)[4]  # Neutral formant shift
        self.keys = e.take(count, 384, 128)
        e.check_end()
        self.phone = _Phone(_Weights(path / "phone_extractor.bin", 7244608))
        self.pitch = _Pitch(_Weights(path / "pitch_estimator.bin", 3499136))
        w = _Weights(path / "waveform_generator.bin", 7921664)
        self.embed_phone = w.layer(256, 128, 1)
        self.embed_pitch = w.take(448, 256)
        self.embed_features = w.layer(256, 4, 1)
        self.vocoder = _Vocoder(w, _Weights(path / "embedding_setter.bin", 264192))

    def __call__(self, wave, speaker, shift, excitation):
        phone = self.phone(wave, self.codebooks[speaker])
        pitch, bins, features = self.pitch(wave, shift)
        x = self.embedding(phone, bins, features, speaker)
        return self.vocoder(x, pitch, self.keys[speaker], excitation)

    def embedding(self, phone, bins, features, speaker):
        x = (
            F.conv1d(phone, *self.embed_phone)
            + F.embedding(bins, self.embed_pitch).transpose(1, 2)
            + F.conv1d(features, *self.embed_features)
            + (self.speakers[speaker] + self.formant)[None, :, None]
        )
        return F.silu(x)
