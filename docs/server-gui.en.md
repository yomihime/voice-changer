# Voice Changer Server

[Home](../README.en.md) · [日本語](server-gui.md) · [简体中文](server-gui.zh-CN.md) · English

Open `VoiceChangerServer.exe`, complete [initial setup](windows-setup.en.md), select an engine and start the service. The progress bar shows startup activity. Check Logs if startup fails.

- **Engines**　Stop the service, switch engines in Components and restart. Engines share model slots.
- **Devices**　Allow devices in Server, then choose the inference device in Client.
- **Tray**　Choose minimize to tray when closing the window to keep the service running.
- **Language**　Select System, Simplified Chinese, Japanese or English in Settings. Language, theme and accent preferences are saved automatically.

<a id="runtime"></a>
## Found another voice you like?

The **Hybrid 1.16+ and matching Server** let you add runtimes later. If you already use PyTorch for PTH and want to try an ONNX voice, here’s how.

1. Stop the service and choose Hybrid under **Components → Dependencies**.
2. Keep PyTorch selected if you still want it. Add ONNX Runtime or OpenVINO, check the download size and confirm the plan.
3. Allow the runtime and device in **Inference**, then start the service. Turning a permission off leaves the files installed.
4. Press F5 in Client and open [Compute](hybrid.en.md#runtime).

## Free up disk space

Stop the service and open **Components → Storage**. Safe cleanup removes cached downloads and unused versions. It keeps models, settings, installed engines and rollback versions. Reinstalling may require another download.

The native Windows app can also clear the GPU cache separately. The first inference may take longer afterward. Shared files count once.

## LAN access

Use a trusted LAN. Stop the service, select the server’s private IP address on the LAN page, set the port and save. Restart the service and enter the pairing information in Client. For a single client, leave **Exclusive** selected.

![The microphone and headphones stay on the client PC while Server converts audio on a second PC.](images/lan-en.svg)

This setup uses the client’s audio devices. Controlling audio devices on the server requires a compatible engine and separate permission.

Over LAN you can select an existing voice. To import, edit or remove models, open Client on the server PC and connect locally.

## ROCm (experimental)

For dedicated RVC sessions on Windows, allow ROCm and restart after installing AMD PyTorch. AMD hardware validation is pending. [Requirements](hybrid.en.md)

<a id="shared-lan"></a>
## Share one Hybrid Worker across clients

Everyone can pick a voice, adjust pitch and clear their own buffer. Compatible sessions share loaded models to save memory. Sharing also works with PyTorch CUDA.

If several voices arrive together and requests queue up, stop the service, turn on **Inference → Pitch batching**, then start it again. This option requires compatible Hybrid and Server versions, PyTorch CUDA for every stage and CUDA Graph. It uses extra VRAM, so leave it off by default for a single voice.

![The Host routes two audio streams to one Hybrid Worker. Each voice has its own settings and buffer, and the streams share compatible models.](images/shared-en.svg)

1. **Server**　Start Hybrid. In **Sessions**, enable **LAN sharing** and set the session limit. Enable sharing again after each service restart.
2. **Each client**　Pair with the server and press F5 to refresh. Stop conversion, switch from **Exclusive** to **Shared**, choose a voice and start conversion.

The limit is five sessions. Actual capacity depends on the models, hardware and current load. Beatrice requires exclusive mode.

[Python and Linux instructions in Chinese](server-reference.zh-CN.md#linux-源码入口) · [Engine updates](desktop-updates.en.md)

[Where your voice goes](architecture.en.md) · [Troubleshooting](faq.en.md)
