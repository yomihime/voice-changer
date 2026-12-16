# Voice Changer Server

[Home](../README.en.md) · [日本語](server-gui.md) · [简体中文](server-gui.zh-CN.md) · English

Open `VoiceChangerServer.exe`, complete [initial setup](windows-setup.en.md), select an engine and start the service. The progress bar shows startup activity. Check Logs if startup fails.

- **Engines**　Stop the service, switch engines in Components and restart. Engines share model slots.
- **Devices**　Allow devices in Server, then choose the inference device in Client.
- **Tray**　Choose minimize to tray when closing the window to keep the service running.
- **Language**　Select System, Simplified Chinese, Japanese or English in Settings. Language, theme and accent preferences are saved automatically.

## Free up disk space

Stop the service and open **Components → Storage**. Safe cleanup removes cached downloads and unused versions. It keeps models, settings, installed engines and rollback versions. Reinstalling may require another download.

The native Windows app can also clear the GPU cache separately. The first inference may take longer afterward. Shared files count once.

## LAN access

Use a trusted LAN. Stop the service, select the server’s private IP address on the LAN page, set the port and save. Restart the service and enter the pairing information in Client. For a single client, leave **Exclusive** selected.

![The microphone and headphones stay on the client PC while Server converts audio on a second PC.](images/lan-en.svg)

This setup uses the client’s audio devices. Controlling audio devices on the server requires a compatible engine and separate permission.

Over LAN you can select an existing voice. To import, edit or remove models, open Client on the server PC and connect locally.

<a id="shared-lan"></a>
## ROCm (experimental)

For dedicated Hybrid RVC sessions, prepare a separate MIGraphX environment and allow ROCm in Server. Select the stages in Client advanced settings. The option requires a detected GPU. AMD hardware testing is pending. [Diagnostics](https://github.com/yomihime/voice-changer-hybrid/blob/2b3b6dd670cd4fcae7ee6ad168d1feee98e74395/BUILD.md#rocm)

## Share one Hybrid Worker across clients

With a compatible Hybrid RVC configuration, each user can choose a voice, adjust settings and clear their own buffer. When settings match, the Worker can reuse the content and pitch models instead of loading a copy for each user.

![The Host routes two audio streams to one Hybrid Worker. Each voice has its own settings and buffer, and the streams share compatible models.](images/shared-en.svg)

1. **Server**　Start Hybrid. In **Sessions**, enable **LAN sharing** and set the session limit. Enable sharing again after each service restart.
2. **Each client**　Pair with the server and press F5 to refresh. Stop conversion, switch from **Exclusive** to **Shared**, choose a voice and start conversion.

The limit is five sessions. Actual capacity depends on the models, hardware and current load. Beatrice requires exclusive mode.

[Python and Linux instructions in Chinese](server-reference.zh-CN.md#linux-源码入口) · [Engine updates](desktop-updates.en.md)
