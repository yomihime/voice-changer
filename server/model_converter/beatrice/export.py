"""Fixed-window Beatrice rc.0 ONNX export, including the waveform generator."""
import argparse
import io
import math
from pathlib import Path

import onnx
import torch
from torch.nn import functional as F

from .network import Network


class Fourier(torch.nn.Module):
    """Real-valued transforms for runtimes without complex FFT kernels."""

    def __init__(self, n):
        super().__init__()
        basis = torch.fft.rfft(torch.eye(n, dtype=torch.float64))
        scale = torch.full((1, n // 2 + 1), 2.0 / n)
        scale[:, [0, -1]] *= 0.5
        self.register_buffer("real", basis.real.float())
        self.register_buffer("imag", basis.imag.float())
        self.register_buffer("inv_real", (basis.real * scale).T.float())
        self.register_buffer("inv_imag", (basis.imag * scale).T.float())

    def forward(self, x):
        return x @ self.real, x @ self.imag

    def inverse(self, real, imag):
        return real @ self.inv_real + imag @ self.inv_imag


def _product(a, b):
    r, i = a
    s, j = b
    return r * s - i * j, r * j + i * s


def _magnitude(r, i):
    return (r.square() + i.square()).sqrt()


def _overlap(frames, kernel):
    # Overlap-add by sub-frame, avoiding duplicate scatter indices.
    parts = F.pad(frames, (0, -kernel % 240)).split(240, dim=-1)
    return sum(F.pad(part, (0, 0, i, len(parts) - i - 1)) for i, part in enumerate(parts)).flatten()


class Graph(torch.nn.Module):
    """One speaker, 240 ms history, 60 ms look-ahead, 10 ms frame grid."""

    def __init__(self, model, speaker, block_ms):
        super().__init__()
        if block_ms not in (80, 160, 200):
            raise ValueError("Expected an 80, 160 or 200 ms block")
        if not 0 <= speaker < model.speaker_count:
            raise ValueError("Speaker out of range")
        self.net = model
        self.speaker = speaker
        self.frames = 30 + block_ms // 10
        self.samples = self.frames * 240
        self.analysis = Fourier(560)
        self.source = Fourier(512)
        self.noise = Fourier(480)
        self.filter = Fourier(768)
        self.register_buffer("cosine", torch.signal.windows.cosine(560))
        self.register_buffer("hann", torch.hann_window(480))

    def _features(self, wave):
        frames = F.pad(wave[:, 0], (200, 200))[:, torch.arange(self.frames)[:, None] * 160 + torch.arange(560)]
        r, i = self.analysis(frames)
        r, i = r[:, :, :64], i[:, :, :64]
        power = (_magnitude(r, i) + 1e-5).log10()
        dr, di = _product((r[:, 1:], i[:, 1:]), (r[:, :-1], -i[:, :-1]))
        norm = _magnitude(dr, di) + 1e-5
        delta = F.pad(torch.cat((dr / norm, di / norm), -1), (0, 0, 1, 0))
        features = torch.cat((power, delta), -1).transpose(1, 2)
        rev = frames.flip(-1)
        ab = _product(self.analysis(rev), self.analysis(F.pad(frames[:, :, -304:], (0, 256))))
        corr = self.analysis.inverse(*ab)[:, :, 304:]
        energy = rev.square().cumsum(-1)
        diff = energy[:, :, 303:304] + (energy[:, :, 304:] - energy[:, :, :-304]) - 2 * corr
        diff = (diff.clamp(min=0) * (2 / 304)).sqrt().transpose(1, 2)
        energy = (frames * self.cosine).square().sum(-1).clamp(min=0.001).log10() * 0.5
        return features, diff, energy[:, None, :]

    def _pulses(self, ir, pitch, phase):
        # Keep the excitation clock in FP64 even for FP32 model weights.
        freq = (pitch.repeat_interleave(240, dim=1) / 24000).double()[0]
        origin = phase - freq[1:5760].sum()
        next_phase = phase + freq[5760:self.samples - 1440].sum()
        origin = (origin - origin.floor()).float().double()
        cycles = torch.cat((origin, freq[1:])).cumsum(0)
        cycles = (cycles - cycles.floor()).float()
        times = torch.where(cycles[:-1] > cycles[1:])[0]
        num = 1 - cycles[times]
        fraction = num / (num + cycles[times + 1])
        indices = times // 240
        delay = torch.arange(257) * (-math.tau / 512)
        angles = F.pad(ir[0, 257:].T, (1, 1)) + (torch.arange(257) % 2).float() * math.pi
        angle = angles[indices] + fraction[:, None] * delay
        amp = ir[0, :257].T[indices].exp()
        impulses = self.source.inverse(amp * angle.cos(), amp * angle.sin()) * self.net.vocoder.window
        pos = times[:, None] + torch.arange(512)
        signal = ir.new_zeros(self.samples + 512).scatter_add(0, pos.reshape(-1), impulses.reshape(-1))
        return signal[:-512], next_phase - next_phase.floor()

    def forward(self, wave, noise, phase, shift_bins):
        n, sid = self.net, self.speaker
        phone = n.phone(wave, n.codebooks[sid])
        pitch, bins, features = n.pitch.predict(*self._features(wave), shift_bins)
        x = n.embedding(phone, bins, features, sid)
        ir, gain, post = n.vocoder.coefficients(x, n.keys[sid])
        pulses, next_phase = self._pulses(ir, pitch, phase)
        r, i = self.noise((noise - 0.5)[:, torch.arange(self.frames)[:, None] * 240 + torch.arange(480)])
        gain = F.pad(gain.transpose(1, 2), (1, 0))
        frames = self.noise.inverse(r * gain, i * gain) * self.hann
        hiss = _overlap(frames, 480)[:self.samples]
        transfer = self.filter(F.pad(post.transpose(1, 2), (0, 256)))

        def filtered(signal):
            spec = self.filter(F.pad(signal.view(1, self.frames, 240), (0, 528)))
            out = self.filter.inverse(*_product(spec, transfer))
            return _overlap(out, 768)[120:120 + self.samples]

        return filtered(pulses) + filtered(hiss), next_phase


def export(folder: Path, output: Path, speaker=0, block_ms=160):
    if output.suffix.lower() != ".onnx":
        raise ValueError("Use an .onnx output")
    if output.exists():
        raise FileExistsError(output)
    graph = Graph(Network(folder), speaker, block_ms).eval()
    inputs = (torch.zeros(1, 1, graph.frames * 160), torch.zeros(1, graph.samples + 240),
              torch.zeros(1, dtype=torch.double), torch.zeros(1, dtype=torch.int64))
    with torch.no_grad(), io.BytesIO() as data:
        torch.onnx.export(graph, inputs, data, opset_version=17, dynamo=False,
                          input_names=["wave", "noise", "phase", "shift_bins"],
                          output_names=["audio", "next_phase"])
        model = onnx.load_model_from_string(data.getvalue())
    onnx.helper.set_model_props(model, {"family": "beatrice-open", "version": "2.0.0-rc.0",
                                      "speaker": str(speaker), "block_ms": str(block_ms)})
    onnx.checker.check_model(model, full_check=True)
    with output.open("xb") as stream:
        stream.write(model.SerializeToString())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--speaker", type=int, default=0)
    parser.add_argument("--block-ms", type=int, default=160, choices=(80, 160, 200))
    args = parser.parse_args()
    torch.set_num_threads(2)
    export(args.folder, args.output, args.speaker, args.block_ms)
