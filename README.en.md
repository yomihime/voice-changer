# VCClient

[日本語](README.md) · [简体中文](README.zh-CN.md) · English

How would you like your “Welcome home” to sound today?

**VCClient by yomihime** is a real-time voice changer for Windows that supports RVC v2 and Beatrice V2 rc.0. Use your regular microphone for gaming, voice chat or streaming, or try a few voices on the same short WAV clip.

Windows x64 · [v1.0.0-rc.3 · Pre-release](https://github.com/yomihime/voice-changer/releases/tag/v1.0.0-rc.3)　｜　[Choose a package](docs/desktop-updates.en.md) · [Troubleshooting](docs/faq.en.md) · [Feedback](https://github.com/yomihime/voice-changer/issues/new/choose)

**[Download Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.3/voice-changer-desktop-1.0.0-rc.3-windows-x64.zip)** · [User guide](docs/README.en.md) · [How it fits together](docs/architecture.en.md) · [Interactive RVC tutorial](https://yomihime.github.io/rvc-sound-lab/en.html)

[RC 3 notes](docs/development/rc3-notes.md#en)　After updating Client and Server, update Hybrid separately to **1.19.0-rc.1** in Server → Components.

## Why choose this fork over the original VCClient or RVC WebUI?

Want to train a voice model? Start with the [official RVC WebUI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI). Already have a model? **VCClient by yomihime** is especially useful for voice chat while gaming or sharing one GPU with friends.

This fork of [w-okada’s VCClient (VCC)](https://github.com/w-okada/voice-changer) has a native Windows interface rewritten in C++. Upstream VCClient v3 offers CPU and DirectML inference on Windows. In this fork, **Hybrid** lets you choose PyTorch CUDA, ONNX Runtime or OpenVINO to suit your hardware.

| What you want to do | How it works here |
| --- | --- |
| Share one GPU with friends | Hybrid supports [up to five concurrent RVC sessions](docs/server-gui.en.md#shared-lan), depending on hardware and load. Compatible sessions reuse model weights to save VRAM. Each person can choose a voice, adjust pitch and clear their own buffer. |
| Compare engines with the same voice | Import a compatible RVC v2 model once. Hybrid, VCC and RVC Official share model slots. Stop the service in Server, switch engines and restart the service to try the same recording with each one. |
| Leave room for a game | On compatible NVIDIA GPUs, PyTorch CUDA loads standard RVC v2 PTH files directly. Pick one of [five Hybrid presets](docs/hybrid.en.md) as you would a graphics setting. Start with Quality and try Balanced or Performance when your game needs more GPU time. |

### The same 200 ms of speech, three engines

On supported RTX cards, start with **Auto and Quality E**. Median processing time per 200 ms block was **7.58 ms** for E and **14.54 ms** for VCClient v3. We measured Ultra Quality A at **15.34 ms** using PyTorch CUDA. RC 3 also supports TensorRT-RTX for A. If your NVIDIA card supports PyTorch CUDA but lacks TensorRT-RTX support, try Performance F on PyTorch CUDA.

![Voice, performance, dedicated VRAM and processing time for Hybrid Ultra Quality A, Quality E, Balanced D, Performance F, VCClient v3 and RVC Official. Values are in the tables below.](docs/images/rvc-v3-comparison.svg)

**Voice** measures timbre change, spectral shape and how well the original pitch and dynamics survive.

**Performance estimates how much compute the hardware needs to provide.** We use `100 ÷ T`, where T is the estimated TFLOP per second of audio. Less work earns more points, with no cap at 100. The score excludes GPU utilization and VRAM usage.

Parallel tensor operations and memory transfers affect latency, so the score alone cannot predict wait times. See the last column for measured processing time per block.

> These results apply only to the hardware, model, clips, versions and settings below. They cannot predict listening preference or microphone-to-headphone latency.

<details>
<summary>Test settings, score breakdown and VCC versions</summary>

One private 48 kHz RVC v2 PTH model with F0, two Japanese utterances, one female and one male. We timed each streaming call from PCM input to converted PCM, excluding startup, block collection, transport and playback. These timings cover the engines only.

| Engine | Voice | Performance | T (TFLOP) | VRAM (MiB) | P50 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Hybrid Ultra Quality A · PyTorch CUDA | 89.02 | 161.31 | 0.61993 | 1522 | 15.34 ms | 18.24 ms |
| Hybrid Quality E · TensorRT-RTX | 89.39 | 197.58 | 0.50612 | 1334 | 7.58 ms | 9.68 ms |
| Hybrid Balanced D · TensorRT-RTX | 88.44 | 207.80 | 0.48124 | 1296 | 6.37 ms | 8.84 ms |
| Hybrid Performance F · TensorRT-RTX | 87.30 | 210.72 | 0.47456 | 1138 | 5.39 ms | 7.28 ms |
| Hybrid Performance F · PyTorch CUDA | 87.27 | 169.72 | 0.58922 | 1336 | 11.18 ms | 12.67 ms |
| VCClient v3 · DirectML | 84.89 | 229.46 | 0.43581 | 1251 | 14.54 ms | 17.50 ms |
| RVC Official | 84.79 | 222.92 | 0.44860 | 1344 | 17.98 ms | 21.66 ms |

| Engine | Timbre change | Spectral shape | Pitch contour | Dynamics |
| --- | ---: | ---: | ---: | ---: |
| Hybrid Ultra Quality A · PyTorch CUDA | 92.24 | 91.07 | 79.81 | 90.54 |
| Hybrid Quality E · TensorRT-RTX | 92.21 | 91.23 | 81.43 | 90.41 |
| Hybrid Balanced D · TensorRT-RTX | 90.57 | 90.79 | 80.29 | 90.33 |
| Hybrid Performance F · TensorRT-RTX | 88.64 | 89.35 | 80.20 | 90.09 |
| Hybrid Performance F · PyTorch CUDA | 88.73 | 89.34 | 79.86 | 90.16 |
| VCClient v3 · DirectML | 91.18 | 90.51 | 75.96 | 73.32 |
| RVC Official | 91.69 | 90.53 | 75.11 | 72.88 |

All paths in the chart use an 80 ms crossfade to match v3. In one separate run on the same audio with Hybrid’s default 85 ms crossfade, Ultra Quality A scored 89.41.

- Windows 11 x64 (26300) · i7-12700K · RTX 5090 D v2 (621.47) · Python 3.12.14 · PyTorch 2.11.0+cu130
- JVNV · `F2_happy_regular_38` + `M1_happy_regular_26` · 48 kHz mono PCM16 · 165 × 9,600 samples (33 s) · silence 1 s + F2 + 0.5 s + M1 + 3.5 s + zero padding
- RVC v2 · HuBERT Base L12 · RMVPE 0.03 · speaker 0 · pitch ±0 · index 0 · 200 ms / history 3 s / crossfade 80 ms
- Hybrid RMVPE · A, E 630 ms / D, F 310 ms
- Hybrid [1.19.0-rc.1](https://github.com/yomihime/voice-changer-hybrid/commit/02a3d516d5cb042630a0e2037287ada7db7f717d) · CUDA Graph · RMS 0.5 · SOLA 12 ms
  - E / D / F (Auto) · TensorRT-RTX 1.8.2.18 · FP16 HuBERT weights · D, F mixed FP16 decoder convolutions · F mixed RMVPE
  - A / F · PyTorch CUDA · mixed RMVPE · A TF32 waveform convolutions · F TF32 / mixed FP16 decoder convolutions
- [VCClient v.3.0.0](https://github.com/w-okada/voice-changer/tree/ed1be2409e24347e5aa2a73d48a14d807c99c306/src/engines/rvc) · [rvcn / MSVC](third_party/rvcn/UPSTREAM.md) · DirectML FP32 · single graph · rolling F0 · SOLA 10 ms
- [RVC Official](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc) · 1.2.0 · PyTorch CUDA FP16 · CUDA Graph · SOLA 12 ms

GPU utilization was roughly 10–40% before timing began. Background activity can affect comparisons across runs. After nine warm-up blocks per path, we ran seven rounds in rotating order and reset the streams each round. P50 and P95 are the median and 95th percentile across 1,155 blocks per path. Dedicated VRAM is the median for each inference process and its children during conversion after warm-up. Windows sampled approximately every 100 ms. Startup peaks and minimum memory requirements are outside this measurement.

We aligned the first 30 seconds. Timbre change and spectral shape use a full-context FP32 conversion from the same model as the reference. Pitch and dynamics use the original recording. We took the weighted geometric mean (35%, 30%, 20%, 15% in table order) and averaged seven runs.

Counting each core multiply–accumulate as two operations gives `T = 2 × MACs per block / 0.2 / 10¹²`. We used common L12 and RMVPE graphs and approximated the v3 decoder with Official cropped to the same windows. The Hybrid decoder received 316 frames for both A and E, 180 for D and 100 for F. Hybrid synthesized 600 ms of waveform per block, v3 290 ms and Official 310 ms. A and the TensorRT-RTX paths run the flow on the last 84 frames. The score excludes precision, memory traffic and parallelism.

[Work estimate](scripts/voice_cost.py) · [Scoring formula](scripts/score_voice.py) · [Reference audio](scripts/voice_reference.py) · [Other benchmarks](docs/development/voice-score.en.md)

VCC 3.0.0 is a separate engine package. Try a standard RVC v2 PTH with RMVPE and 200 ms blocks. V3 rounds an 85 ms crossfade down to 80 ms. Incompatible models or block sizes use the older pipeline. After upgrading, stop the service and roll back VCC alone in Server’s component manager if needed.

</details>

![Live view showing audio devices, inference time and buffer history](docs/images/live-en.png)

Voice names and performance readings are examples.

<details>
<summary>View model management, inference settings, Server and both About screens</summary>

**Model management**

![Model management](docs/images/models-en.png)

**Inference settings**

![Inference settings](docs/images/compute-en.png)

**Server components**

![Server components](docs/images/components-en.png)

**About Client**

![About Client](docs/images/client-about-en.png)

**About Server**

![About Server](docs/images/server-about-en.png)

</details>

## Try a few words

On one Windows x64 PC, the **Desktop ZIP** gives you both Client and Server. Have a voice model you’re allowed to use handy.

1. Extract the ZIP to a writable folder and open `Start.bat`.
2. In **Server → Components**, prepare Python, uv, **RVC Hybrid** and the required weights. You start each download yourself.
3. Start the service. In **Client**, add your voice in Model Manager and choose your microphone and main output. Set your headphones as the monitor, turn the volume down a little and start conversion. Try saying “Welcome home.”

**Hybrid 1.19.0-rc.1 and later** prefer **TensorRT-RTX** on compatible RTX GPUs when you pair Auto with Ultra Quality A, Quality E, Balanced D or Performance F. For RTX 20 series or non-RTX NVIDIA GPUs, choose **PyTorch CUDA** if the build supports your card. Later runs reuse the [local cache](docs/hybrid.en.md#runtime).

[First setup](docs/windows-setup.en.md) · [Compare quality and speed](docs/development/voice-score.en.md) · [Updates](docs/desktop-updates.en.md)

## Fine-tune your voice

Losing the ends of quiet words? Try turning off the noise gate. With NVIDIA AFX you can also stop conversion and try Soft voice with Input only.

Start at 200 ms with your usual games running. If the sound stays clear, try 160 ms, then 120 ms.

[Tune latency while gaming](docs/hybrid.en.md) · [Troubleshooting](docs/faq.en.md)

## Run voice conversion on a second PC

Want a little more room for your game? Leave your mic and headphones where they are and [run Server on a second PC on your LAN](docs/server-gui.en.md).

![Client sends microphone audio over HTTPS to the remote Host. The Worker converts it and the Host returns the result to Client for output and monitoring.](docs/images/lan-en.svg)

With [Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.en.md) and RVC, [up to five sessions can share a server](docs/server-gui.en.md#shared-lan). Each [Client](https://github.com/yomihime/voice-changer-client) can pick a voice, change pitch and clear its own buffer.

[Where your voice goes](docs/architecture.en.md) · [Compare engines](docs/development/voice-score.en.md) · [What made Hybrid faster?](docs/development/hybrid-optimizations.en.md)

## Common settings

- **Models**　Engines share slots. Switch engines to use an unsupported voice. Hybrid 1.15.0 and later accept Beatrice V2 rc.0 ZIP files and prefer OpenVINO CPU. To use integrated graphics, select your OpenVINO GPU in Compute. For the older independent engine, we recommend the faster [original VCClient v2](https://github.com/w-okada/voice-changer/tree/v.2).
- **Experimental devices**　Intel NPU and AMD ROCm support is experimental and untested on hardware. [See requirements](docs/hybrid-reference.md#experimental-devices)
- **Appearance**　Both apps follow the system language and support Japanese, Simplified Chinese and English. Other languages default to Japanese. Each app saves your language, theme and accent color automatically.

How can the same “ah” sound like two different people? Visit [RVC Sound Lab](https://yomihime.github.io/rvc-sound-lab/en.html) to follow a sound through a neural network or [build a little voice changer](https://yomihime.github.io/rvc-sound-lab/en.html#maker) in your browser. [Tutorial and sample code](https://github.com/yomihime/rvc-sound-lab/tree/main)

Maintained independently by yomihime, based on w-okada’s VCClient. [User guides](docs/README.en.md) · [Terms of use](README.md#利用規約) · [License](LICENSE)

Project code uses the [MIT license](LICENSE). Before streaming or sharing a recording, check the terms for your chosen voice. [Component notices](LICENSE-NOTICE)
