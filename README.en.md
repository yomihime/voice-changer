# VCClient

[日本語](README.md) · [简体中文](README.zh-CN.md) · English

How would you like your “Welcome home” to sound today?

VCClient changes your voice in real time on Windows. Chat through your microphone, or try a few voices on the same little WAV clip and see which one feels like you.

Windows x64 · [v1.0.0-rc.2 · Pre-release](https://github.com/yomihime/voice-changer/releases/tag/v1.0.0-rc.2)　｜　[Choose a package](docs/desktop-updates.en.md) · [Troubleshooting](docs/faq.en.md)

**[Download Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.2/voice-changer-desktop-1.0.0-rc.2-windows-x64.zip)** · [User guide](docs/README.en.md) · [How it fits together](docs/architecture.en.md)

[RC 2 notes](docs/development/rc2-notes.md#en)　After updating Client and Server, update Hybrid separately to **1.18.0-rc.2** in Server → Components.

![Live view showing audio devices, inference time and buffer history](docs/images/live-en.png)

<details>
<summary>View model management, inference settings, Server and both About screens</summary>

Voice names and load readings are examples.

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

1. Choose [`voice-changer-desktop-1.0.0-rc.2-windows-x64.zip`](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.2/voice-changer-desktop-1.0.0-rc.2-windows-x64.zip) on the [Releases page](https://github.com/yomihime/voice-changer/releases), extract it and open `Start.bat`.
2. In **Server → Components**, prepare Python, uv, **RVC Hybrid** and the required weights. You start each download yourself.
3. Start the service. In **Client**, add your voice in Model Manager and choose your microphone and main output. Set your headphones as the monitor, turn the volume down a little and start conversion. Try saying “Welcome home.”

For a standard RVC v2 PTH voice on a compatible NVIDIA GPU, start with **PyTorch CUDA**.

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

- **Models**　Engines share slots. Switch engines to use an unsupported voice. Hybrid 1.15.0 and later accept Beatrice V2 rc.0 ZIP files and prefers OpenVINO CPU. To use integrated graphics, select your OpenVINO GPU in Compute. For the older independent engine, we recommend the faster [original VCClient](https://github.com/w-okada/voice-changer).
- **Experimental devices**　Intel NPU and ROCm require a compatible setup. [See requirements](docs/hybrid-reference.md#experimental-devices)
- **Appearance**　Both apps follow the system language and support Japanese, Simplified Chinese and English. Other languages default to Japanese. Each app saves your language, theme and accent color automatically.

How can the same “ah” sound like two different people? Visit [RVC Sound Lab](https://yomihime.github.io/rvc-sound-lab/en.html) to follow a sound through a neural network or [build a little voice changer](https://yomihime.github.io/rvc-sound-lab/en.html#maker) in your browser.

Maintained independently by yomihime, based on w-okada’s VCClient. [User guides](docs/README.en.md) · [Terms of use](README.md#利用規約) · [License](LICENSE)


Project code uses the [MIT license](LICENSE). Before streaming or sharing a recording, check the terms for your chosen voice. [Component notices](LICENSE-NOTICE)
