# User guide

[Home](../README.en.md) · [日本語](README.md) · [简体中文](README.zh-CN.md) · English

| Task | Guide |
| --- | --- |
| Change your voice for the first time | [Setup, models and devices](windows-setup.en.md) |
| Choose a model or adjust latency | [Hybrid settings](hybrid.en.md) |
| Connect to another PC | [Server and LAN](server-gui.en.md) |
| Update or roll back an engine | [Packages and updates](desktop-updates.en.md) |
| Compare sound and performance | [Engine comparison](development/voice-score.en.md) |
| Fix a problem or move to another PC | [Troubleshooting and backups](faq.en.md) |

## Project structure

[Client](https://github.com/yomihime/voice-changer-client) handles audio, recording and model management. The Server launcher manages components and device permissions. The Host manages sessions and routes audio to a Worker. [Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.en.md) supports RVC and Beatrice ONNX. Legacy and Official are optional engines.

For source builds, run `git submodule update --init client/frontend hybrid` in the parent repository to fetch both pinned checkouts. [Build and CLI reference in Japanese](windows-reference.md) · [Alpha build and verification in Japanese](development/alpha.md)
