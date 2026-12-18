# Troubleshooting and backups

[User guide](README.en.md) · [日本語](faq.md) · [简体中文](faq.zh-CN.md) · English

## No sound or the wrong voice

- **The input meter stays flat.** Check the input device and Windows microphone permissions, then select the microphone again.
- **You cannot hear yourself.** Choose headphones for monitoring and start at low volume. The monitor and main output are independent.
- **Others cannot hear you.** With a virtual audio cable, send the main output to its playback endpoint and select its recording endpoint as the microphone in your chat app. Check the chat app’s meter before joining a call.
- **Others hear your original voice.** Turn off passthrough and check whether the chat app is using your physical microphone directly.

## Dropouts, clipping or growing delay

**If your voice sounds delayed from the start**, try a 120 ms block in Model Settings and press F6 to apply it. With a dedicated Hybrid RVC session, try 80 ms if playback stays smooth. Extra inference uses past audio, so a five-second history does not add five seconds of delay.

For dropouts, increase the block size one step. If RTF stays above 1, inference cannot keep up. Try a faster preset or fewer simultaneous streams. Press F7 between phrases to clear the backlog. For clipping, lower the input and output gains.

<a id="runtime"></a>
## Models, devices and connections

- **PTH import fails.** Import on the server PC. With Alpha 1 or a setup that needs an ONNX copy, [check the converter](windows-setup.en.md#pth). PyTorch CUDA can read compatible PTH files directly.
- **Runtime is missing or greyed out.** The selector needs Hybrid 1.16+ and matching apps. Check [installation and permissions](server-gui.en.md#runtime), then press F5 in Client. PyTorch CUDA alone can’t run an ONNX voice.
- **Can’t switch voices while sharing?** Server may need an idle moment to prepare a new voice or setting. Try again once the other sessions have ended.
- **CUDA is missing.** Stop the service and check the Hybrid CUDA dependencies in Server under Components. Allow CUDA for the required stages in Inference, restart the service and press F5 in Client.
- **Another PC cannot connect.** Check the [LAN address, port and pairing details](server-gui.en.md). After a restart, pair again with the new details and enable LAN sharing again for multiple users.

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

## Report an issue

Open ⓘ in Client or About in Server and choose **Copy diagnostics**. Review the text, then paste it with steps to reproduce in [Issues](https://github.com/yomihime/voice-changer/issues). Nothing is submitted automatically. Leave out pairing codes and private models.
