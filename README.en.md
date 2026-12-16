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

[Choose a package](docs/desktop-updates.en.md) · [Troubleshooting](docs/faq.en.md)

## Get started

1. Extract the desktop ZIP from [Releases](https://github.com/yomihime/voice-changer/releases) and open `Start.bat`.
2. In **Server → Components**, prepare Python, uv and an engine. Start with RVC Hybrid. Install missing dependencies, add the ContentVec and RMVPE weights, then start the server. You choose when to download each item.
3. In the **Client**, import an RVC v2 model you have permission to use. Choose a microphone and output, then start conversion. Use headphones for monitoring.

## Run voice conversion on a second PC

You can run Client and Server on one PC. To free up resources for a game, [run Server on another PC on your LAN](docs/server-gui.en.md). Keep your microphone and headphones connected to your gaming PC.

![Client sends microphone audio over HTTPS to the remote Host. The Worker converts it and the Host returns the result to Client for output and monitoring.](docs/images/lan-en.svg)

Choose your voice and output device in [Client](https://github.com/yomihime/voice-changer-client). On the server, the Host manages connections and the Worker converts audio. With [Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.en.md), [several clients can share one Worker](docs/server-gui.en.md#shared-lan). You can [update or roll back each engine](docs/desktop-updates.en.md) independently.

## Common settings

- **Quality and speed**　Try CUDA Balanced on NVIDIA, or choose OpenVINO or CPU. [Compare engines](docs/development/voice-score.en.md)
- **Models**　Engines share slots. Switch engines to use an unsupported voice. Hybrid 1.15.0 accepts Beatrice V2 rc.0 ZIP files and prefers OpenVINO CPU. To use integrated graphics, select your OpenVINO GPU in Compute. For the older independent engine, we recommend the faster [original VCClient](https://github.com/w-okada/voice-changer).
- **Experimental ROCm**　Hybrid 1.15.0 can try MIGraphX in exclusive mode. Bring a compatible runtime separately. The standard Windows package omits it. ROCm and NPU remain unverified on hardware. [Testing and feedback](docs/hybrid-reference.md#experimental-devices)
- **Experimental Intel NPU**　Use exclusive mode with Hybrid 1.14 or later. Allow NPU on the server and restart it. The client can select a detected NPU. Return to CPU or GPU if loading fails.
- **Sharing**　Each user can choose a different voice with Hybrid RVC. [Set up sharing](docs/server-gui.en.md#shared-lan)
- **Appearance**　Both apps follow the system language and support Japanese, Simplified Chinese and English. Other languages default to Japanese. Each app saves your language, theme and accent color automatically.

Maintained independently by yomihime, based on w-okada’s VCClient. [User guides](docs/README.en.md) · [Terms of use](README.md#利用規約) · [License](LICENSE)
