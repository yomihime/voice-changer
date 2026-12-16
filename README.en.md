# VCClient

[日本語](README.md) · [简体中文](README.zh-CN.md) · English

Change your voice live on Windows or try a voice with a WAV file first.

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

Windows x64 · [v0.1.0-alpha.1 · Pre-release](https://github.com/yomihime/voice-changer/releases/tag/v0.1.0-alpha.1)　｜　[Choose a package](docs/desktop-updates.en.md) · [Troubleshooting](docs/faq.en.md)

## Get started

**For one Windows x64 PC, start with the Desktop ZIP.** Bring a voice model you have permission to use.

1. Choose [`voice-changer-desktop-0.1.0-alpha.1-windows-x64.zip`](https://github.com/yomihime/voice-changer/releases/download/v0.1.0-alpha.1/voice-changer-desktop-0.1.0-alpha.1-windows-x64.zip) on the [Releases page](https://github.com/yomihime/voice-changer/releases), extract it and open `Start.bat`.
2. Follow the setup guide in **Server** to prepare Python, uv, **RVC Hybrid** and the required weights. You choose when to start each download.
3. Start the service. Import your model in **Client**, select your microphone and output device, then start conversion.

For RVC v2 **PTH** files, install the [PTH converter](docs/windows-setup.en.md#pth) in Server → Components before starting the service. Skip this step for compatible ONNX files.

[First setup](docs/windows-setup.en.md) · [Compare quality and speed](docs/development/voice-score.en.md) · [Updates](docs/desktop-updates.en.md)

## Run voice conversion on a second PC

You can run Client and Server on one PC. To free up resources for a game, [run Server on another PC on your LAN](docs/server-gui.en.md). Keep your microphone and headphones connected to your gaming PC.

![Client sends microphone audio over HTTPS to the remote Host. The Worker converts it and the Host returns the result to Client for output and monitoring.](docs/images/lan-en.svg)

Choose your voice and output device in [Client](https://github.com/yomihime/voice-changer-client). On the server, the Host manages connections and the Worker converts audio. With [Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.en.md), [several clients can share one Worker](docs/server-gui.en.md#shared-lan). You can [update or roll back each engine](docs/desktop-updates.en.md) independently.

## Common settings

- **Quality and speed**　Try CUDA Balanced on NVIDIA, or choose OpenVINO or CPU. [Compare engines](docs/development/voice-score.en.md)
- **Models**　Engines share slots. Switch engines to use an unsupported voice. Hybrid 1.15.0 accepts Beatrice V2 rc.0 ZIP files and prefers OpenVINO CPU. To use integrated graphics, select your OpenVINO GPU in Compute. For the older independent engine, we recommend the faster [original VCClient](https://github.com/w-okada/voice-changer).
- **Experimental devices**　Intel NPU and ROCm require a compatible setup. [See requirements](docs/hybrid-reference.md#experimental-devices)
- **Sharing**　Each user can choose a different voice with Hybrid RVC. [Set up sharing](docs/server-gui.en.md#shared-lan)
- **Appearance**　Both apps follow the system language and support Japanese, Simplified Chinese and English. Other languages default to Japanese. Each app saves your language, theme and accent color automatically.

Maintained independently by yomihime, based on w-okada’s VCClient. [User guides](docs/README.en.md) · [Terms of use](README.md#利用規約) · [License](LICENSE)
