# First voice conversion

[Home](../README.en.md) · [日本語](windows-setup.md) · [简体中文](windows-setup.zh-CN.md) · English

Extract the Windows x64 desktop ZIP to a writable folder and open `Start.bat`. Conversion starts only when you choose to start it. Both apps follow the system language, falling back to Japanese. Both remember the language you choose in Settings.

## What do I need?

- **Local conversion** requires Windows x64 and a writable folder. For an RVC v2 PTH, we recommend PyTorch CUDA on a compatible NVIDIA GPU. With a compatible ONNX model, you can start with OpenVINO CPU.
- **Remote conversion** only needs Client on the PC at your desk. Python, models and any GPU used for inference belong on the Server PC.
- **Voice calls** need a microphone and a way to route the main output into your call, such as a virtual audio cable. To try a voice on your own, start with headphones.

## Prepare Server

1. Set up Python and uv in Components. You choose when to start each download.
2. Choose **Get engine**, download **RVC Hybrid**, then use **Install ZIP**. To add packages later, open **Dependencies** and select the installed engine.
3. For RVC, match the weights to your engine in the table below. Skip this step for Beatrice alone.

When you add another engine, Server 1.1.0 reuses matching packages already on your PC. The confirmation shows how much is left to download. On drives that support hard links, engines can also share identical large libraries. Use **Components** to update or remove engines so shared files stay intact.

<a id="pth"></a>
### Match the components to your Hybrid version and voice model

| Version | RVC weights | Standard PTH on a compatible RTX card |
| --- | --- | --- |
| Desktop 1.1.0 · Hybrid 1.20.0 | `hubert_base.pt` + `rmvpe.pt` | Standalone TensorRT-RTX for 32/40/48 kHz voices with F0 |
| Desktop 1.0.0 · Hybrid 1.19 | `content_vec_500.onnx` + `rmvpe.onnx` | PyTorch CUDA with optional TensorRT-RTX |

Upgrading from 1.0.0? [Update both apps](desktop-updates.en.md) before replacing Hybrid. Keep the existing ONNX weights in case you want to switch back.

| Model | What to prepare before starting the service |
| --- | --- |
| Standard RVC v2 PTH | To read the original PTH directly or use an older card such as an RTX 20 series, choose a compatible PyTorch CUDA build. [Runtime guide](hybrid.en.md#runtime) |
| Compatible RVC v2 ONNX | Choose ONNX Runtime or OpenVINO. Skip the converter. |
| [Beatrice V2 rc.0 ZIP](hybrid.en.md#beatrice) | Install OpenVINO and try the CPU first. |

To use PTH with ONNX Runtime or OpenVINO, you’ll need an environment that can make an ONNX copy. If you don’t have one, add **PTH converter**. The standalone download is up to 149 MiB. Your original PTH and optional index stay in place.

## Set up Client

1. Start the service in Server. Once it is ready, use Client on the same PC to import a model you have permission to use.
2. Choose your voice, microphone and main output. Pick your headphones as the monitor for a quiet first listen.
3. Start conversion. If audio drops out, [adjust the block size or device](hybrid.en.md).

**Connecting to another PC**　Choose an existing voice. Import models locally on the server PC.

[Troubleshooting and backups](faq.en.md)

<a id="shared-rvc"></a>
## Multiple windows and connections

Stop conversion and switch from exclusive to shared mode. With a local connection, Hybrid RVC lets you open separate windows with different voices. Up to five connections are possible, depending on load. If connection fails, check the ports and press F5 in Client. For another PC, [configure LAN access](server-gui.en.md).

## Can your friends hear it too?

With a virtual cable, select its playback end for Client’s main output and its recording end as your call app’s microphone. Monitor through headphones. If only you can hear the voice, check the input meter in the call app.

[Where your voice goes](architecture.en.md) · [Troubleshooting](faq.en.md)


<a id="everyday"></a>
## Before you call

Try saying “Good morning” into your headphones. Change the pitch and say it again. Two takes of the same line make the little differences easier to hear.

| Try this | How |
| --- | --- |
| Listen back | Record the main output on the live page. Stop recording and open the recordings folder. With bypass on, the recording also includes your original voice. |
| Compare voices without a microphone | Drop one WAV into file conversion, check the destination and press F9. |
| Compare pitch and dynamics | Save the original and its conversion as mono 48 kHz WAV files and drop both into [Voice Score Kit](../scoring/README.en.md). |
| Find the delay | Open the latency breakdown to compare the main output and monitor. Audio devices and external noise removal add their own delay. |

Conversion and recording keep running in the tray. When the call ends, check whether recording or bypass is still on.

[Choose a voice](hybrid.en.md) · [Troubleshooting](faq.en.md)
