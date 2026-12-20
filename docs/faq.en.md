# Troubleshooting and backups

[User guide](README.en.md) · [日本語](faq.md) · [简体中文](faq.zh-CN.md) · English

## No sound or the wrong voice

- **The input meter stays flat.** Check the input device and Windows microphone permissions, then select the microphone again.
- **You cannot hear yourself.** Choose headphones for monitoring and start at low volume. The monitor and main output are independent.
- **Others cannot hear you.** With a virtual audio cable, send the main output to its playback endpoint and select its recording endpoint as the microphone in your chat app. Check the chat app’s meter before joining a call.
- **Others hear your original voice.** Turn off passthrough and check whether the chat app is using your physical microphone directly.

## Dropouts, clipping or growing delay

**If your voice feels late from the start**, try Hybrid RVC in a dedicated session with your usual games open. Start at 200 ms in Model settings and try 160 ms, then 120 ms. Press F6 to apply. A five-second history uses audio you already sent, so it adds no five-second wait.

For dropouts, increase the block size one step. If RTF stays above 1, inference cannot keep up. Try a faster preset or fewer simultaneous streams. Press F7 between phrases to clear the backlog. For clipping, lower the input and output gains.

<a id="runtime"></a>
## Models, devices and connections

- **PTH import fails.** Import on the server PC. With a setup that needs an ONNX copy, [check the converter](windows-setup.en.md#pth). PyTorch CUDA can read compatible PTH files directly.
- **Runtime is missing or greyed out.** The selector needs Hybrid 1.16+ and matching apps. Check [installation and permissions](server-gui.en.md#runtime), then press F5 in Client. PyTorch CUDA alone can’t run an ONNX voice.
- **Can’t switch voices while sharing?** Server may need an idle moment to prepare a new voice or setting. Try again once the other sessions have ended.
- **CUDA is missing.** Stop the service and check the Hybrid CUDA dependencies in Server under Components. Allow CUDA for the required stages in Inference, restart the service and press F5 in Client.
- **Another PC cannot connect.** Check the [LAN address, port and pairing details](server-gui.en.md). After a restart, pair again with the new details and enable LAN sharing again for multiple users.

<a id="backup"></a>
## Before updating or moving to a new PC

Stop conversion, recording and the service, then close both apps before making a backup. These are the usual Desktop locations. For a custom server data directory, use the data folder shown by Server.

| Data | Location |
| --- | --- |
| Client settings and shortcuts | `Client/config/` |
| Recordings | `Client/recordings/` |
| Models, indexes and engine settings | `Server/server/` |
| Shared weights | `Server/resources/pretrain/` |
| Server interface preferences | `Server/.runtime/server-gui/settings.json` |

Offline engine bundles exclude personal models and settings. Keep the old folder until the new copy works.

<a id="feedback"></a>
## Reports and suggestions

[Search existing reports](https://github.com/yomihime/voice-changer/issues?q=is%3Aissue) first. If yours is new, choose the closest match.

[Bug](https://github.com/yomihime/voice-changer/issues/new?template=01-bug.yml) · [Setup and updates](https://github.com/yomihime/voice-changer/issues/new?template=02-install.yml) · [Audio](https://github.com/yomihime/voice-changer/issues/new?template=03-audio.yml) · [Performance](https://github.com/yomihime/voice-changer/issues/new?template=04-performance.yml) · [Feature request](https://github.com/yomihime/voice-changer/issues/new?template=05-feature.yml)

For dropouts, tell us whether the other person hears them too, or only you hear them in your headphones. If delay builds up, it helps to know how long it took and how the RTF and buffer readings changed.

Choose **Copy diagnostics** in Client’s ⓘ panel or Server’s About screen. Copying sends nothing. **Reports are public.** Remove usernames, paths, network addresses, pairing codes and secrets before posting. Please leave out recordings and models.
