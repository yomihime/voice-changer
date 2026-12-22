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

## Prepare your favorite voices

In the Windows **Inference** panel, select up to four extra RVC models by name and format. The current model loads automatically. The next manual service start saves your choices.

Under **Preset cache**, TensorRT-RTX can keep compiled data in RAM. This is off by default. Select a limit from 256 MiB to 64 GiB (default 2 GiB). VRAM auto release ranges from 5 seconds to 60 minutes (default 30 seconds). Low VRAM can release the spare graph earlier, even in Keep mode.

## Remote access

Use remote access only with people you trust. Keep HTTPS and pairing enabled, and do not offer the server as a public service.

Stop the service. In **Network**, choose the IPv4 address of the Ethernet or Wi-Fi adapter connected to your router and set the port. Open **HTTPS · Pairing · WAN**, save your choices and start the service.

- **LAN** starts with HTTPS and pairing enabled. Without pairing, anyone on this LAN can see models and change inference settings. Some changes persist. HTTP sends audio in clear text and cannot use pairing codes.
- **WAN** requires HTTPS and pairing. Enter a domain name or public IPv4 address. Configure DNS and any port forwarding separately. Share codes only with trusted clients.
- **Certificates** can be generated automatically. Export the public certificate and verify its fingerprint before trusting it on the client PC. For your own certificate, select a matching PEM chain and unencrypted key on Server. Never share the private key.

Copy the pairing code into Client, or just the address if pairing is off. Remote control of the server’s audio devices requires a paired LAN connection and explicit permission.

![The microphone and headphones stay on the client PC while Server converts audio on a second PC.](images/lan-en.svg)

This setup uses the client’s audio devices. Controlling audio devices on the server requires a compatible engine and separate permission.

Remote clients can select an existing voice. To import, edit or remove models, open Client on the server PC and connect locally.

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
