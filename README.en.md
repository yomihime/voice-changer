# <img src="scripts/server_gui/voice-changer.png" width="46" alt=""> Voice Changer · yomihime

[日本語](README.md) · [简体中文](README.zh-CN.md) · English

**Try a new voice on your next call or stream.** Voice Changer is a real-time voice changer for Windows with RVC v2 and Beatrice V2 rc.0 support. Listen as you adjust your voice in the native C++ client, or run inference on another PC on your LAN to leave more room for a game.

**[Download Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.1.0/voice-changer-desktop-1.1.0-windows-x64.zip)**　Windows x64 · [v1.1.0](https://github.com/yomihime/voice-changer/releases/tag/v1.1.0)

[First-time setup](docs/windows-setup.en.md) · [Downloads and updates](docs/desktop-updates.en.md) · [FAQ](docs/faq.en.md) · [Report an issue or suggest a feature](https://github.com/yomihime/voice-changer/issues/new/choose)

## Hear your first voice

1. Extract the ZIP to a writable folder and open `Start.bat`. The download includes Client and Server. Bring a voice model you have permission to use.
2. In **Server → Components**, prepare Python and uv. Choose **Get engine**, select **RVC Hybrid**, then use **Install ZIP**. Pick a [runtime for your model](docs/windows-setup.en.md#pth). For RVC, add the two weights shown in Server. You start each download yourself.
3. Start the service and wait for it to be ready. In **Client → Model Manager** on the same PC, import your voice. Choose a microphone and main output, then monitor through headphones. Turn the volume down a little, start conversion and say “Welcome home.”

**Where to start?** With Desktop 1.1 and Hybrid 1.20, a compatible RTX card can run standard RVC v2 PTH voices with TensorRT-RTX alone. Try PyTorch CUDA on older cards such as the RTX 20 series, or OpenVINO CPU for ONNX and Beatrice. [Choose components for your version](docs/windows-setup.en.md#pth)

**Want your teammates to hear it too?** Choose the playback end of a virtual audio cable as the main output in Client. Select its recording end as the microphone in your call app. Monitoring lets you listen privately.

<p align="center">
  <img src="docs/images/live-en.png" width="650" alt="Client showing microphone, output, headphone monitoring and the live buffer graph">
</p>

## Why choose this edition?

- **Leave room for your game.** Start with Auto, Hybrid Quality E and 200 ms blocks. If the audio breaks up while playing, try Balanced D, then Performance F. [Choose a GPU or CPU](docs/hybrid.en.md)
- **Import once and compare engines.** Hybrid, VCC and RVC Official share compatible RVC v2 models. Stop the service, switch engines and restart to compare the same recording.
- **Run conversion on another PC.** Keep your microphone and headphones where you play. [Another PC on your LAN](docs/server-gui.en.md) can do the processing. Hybrid supports [up to five RVC sessions](docs/server-gui.en.md#shared-lan), each with its own voice and pitch, depending on your hardware. Compatible sessions can share model weights to save VRAM.

## One recording, three engines

**Hybrid Quality E took 5.48 ms** at the median per 200 ms block. To leave more room for a game, try Performance F.

![Processing time, voice score, performance score and dedicated VRAM for three engines. Dark bars show median time and light tips mark P95.](docs/images/rvc-v3-comparison.svg)

The dark bar marks the median. The lighter tip marks the time by which 95% of blocks had finished. **Voice** scores timbre, spectrum, pitch and dynamics. A higher **performance score** means less estimated computation and can exceed 100. Parallel execution and memory transfers also affect processing time.

Hybrid 1.20.0-rc.1 uses standalone TensorRT-RTX. VCClient v3 and RVC Official use earlier measurements with the same PC, model and source. These results apply only to this setup. Listening preference and end-to-end latency vary. [Settings, data and scoring](docs/development/voice-score.en.md#rvc-benchmarks)

Try [Voice Score Kit](scoring/README.en.md) with your own voice. Drop the original and its conversion into the local browser app to compare pitch and dynamics. Add a reference conversion to get the voice score used in the chart.

<details>
<summary>Compare all five Hybrid presets (TensorRT-RTX)</summary>

A refines high notes and joins. E suits conversation. D and F progressively reduce repeated work. G favors the lowest compute budget. Presets also adjust decoder history, pitch tracking and which features the encoder computes. [What changes across the five presets?](docs/hybrid.en.md#presets)

![Five Hybrid presets. A scored 90.33 for voice and G took 4.13 ms per block at the median.](docs/images/hybrid-presets.svg)

This separate test used ordinary, high-pitched and expressive speech with an 85 ms crossfade. Compare presets within this chart only. [Data and settings](docs/development/voice-score.en.md#hybrid-presets) · [How the optimizations work](docs/development/hybrid-optimizations.en.md)

</details>

## Explore

[User guide](docs/README.en.md) · [Architecture](docs/architecture.en.md) · [Client](https://github.com/yomihime/voice-changer-client) · [Hybrid](https://github.com/yomihime/voice-changer-hybrid) · [RVC Sound Lab interactive tutorial](https://yomihime.github.io/rvc-sound-lab/en.html)

[如月怜 (yomihime)](https://github.com/yomihime) develops and maintains this independent fork of w-okada’s [VCClient](https://github.com/w-okada/voice-changer). The fork introduces native C++ interfaces for Client and Server, separate inference workers and the Hybrid engine. To train a model with your own recordings, see the [official RVC WebUI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI).

## Usage and disclaimer

- The [MIT license](LICENSE) covers project code. Check the [terms for individual voices](README.md#利用規約) before calls, streams or publishing recordings. [Third-party notices](LICENSE-NOTICE)
- Upstream portions of VCC and RVC Official retain their original copyrights and licenses. [Engine sources and copyright](docs/engine-sources.en.md)
- Bypass sends your original voice to the main output and its recordings. Remote conversion sends your microphone audio to the server. Connect only to a computer you trust.
- The software is provided as is, without warranty. See the [disclaimer](README.md#免責事項) for limitations of liability.
