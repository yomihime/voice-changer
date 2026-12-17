# First voice conversion

[Home](../README.en.md) · [日本語](windows-setup.md) · [简体中文](windows-setup.zh-CN.md) · English

Extract the Windows x64 desktop ZIP to a writable folder and open `Start.bat`. Conversion starts only when you choose to start it. Both apps follow the system language, falling back to Japanese. Both remember the language you choose in Settings.

## Prepare Server

1. Set up Python and uv in Components. You choose when to start each download.
2. Choose **Get engine**, download **RVC Hybrid**, then use **Install ZIP**. To add packages later, open **Dependencies** and select the installed engine.
3. For RVC, add the ContentVec 500 and RMVPE weights. Skip this step if you only use Beatrice.

<a id="pth"></a>
### Which voice file do you have?

| Model | What to prepare before starting the service |
| --- | --- |
| RVC v2 PTH on Alpha 1 | Check **Components → PTH converter**. If it’s ready, you’re all set. |
| Standard RVC v2 PTH on the Hybrid 1.16 development build | On a compatible NVIDIA GPU, choose PyTorch CUDA to open the file directly. No separate converter needed. |
| Compatible RVC v2 ONNX | Choose ONNX Runtime or OpenVINO. Skip the converter. |
| [Beatrice V2 rc.0 ZIP](hybrid.en.md#beatrice) | Install OpenVINO and try the CPU first. |

To use PTH with ONNX Runtime or OpenVINO, you’ll need an environment that can make an ONNX copy. If you don’t have one, add **PTH converter**. The standalone download is up to 149 MiB. Your original PTH and optional index stay in place.

[Runtime selection](hybrid.en.md#runtime) in the development build also needs matching Client and Server versions.

## Set up Client

1. Start the service in Server. Once it is ready, use Client on the same PC to import a model you have permission to use.
2. Choose your voice, microphone and main output. Pick your headphones as the monitor for a quiet first listen.
3. Start conversion. If audio drops out, [adjust the block size or device](hybrid.en.md).

**Connecting to another PC**　Choose an existing voice. Import models locally on the server PC.

[Troubleshooting and backups](faq.en.md)

<a id="shared-rvc"></a>
## Multiple windows and connections

Stop conversion and switch from exclusive to shared mode. With a local connection, Hybrid RVC lets you open separate windows with different voices. Up to five connections are possible, depending on load. If connection fails, check the ports and press F5 in Client. For another PC, [configure LAN access](server-gui.en.md).
