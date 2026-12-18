# User guide

[Home](../README.en.md) · [日本語](README.md) · [简体中文](README.zh-CN.md) · English

| Task | Guide |
| --- | --- |
| Change your voice for the first time | [Setup, models and devices](windows-setup.en.md) |
| Match a voice to its components | [PTH, ONNX and Beatrice](windows-setup.en.md#pth) |
| Pick a runtime or adjust latency | [Hybrid settings](hybrid.en.md#runtime) |
| Share a server with friends | [Shared sessions](server-gui.en.md#shared-lan) |
| Connect to another PC | [Server and LAN](server-gui.en.md) |
| Update or roll back an engine | [Packages and updates](desktop-updates.en.md) |
| Compare sound and performance | [Engine comparison](development/voice-score.en.md) |
| Compare results before and after optimization | [Hybrid performance and sound quality](development/hybrid-optimizations.en.md) |
| Fix a problem or move to another PC | [Troubleshooting and backups](faq.en.md) |

## Project structure

[Client](https://github.com/yomihime/voice-changer-client) handles audio, recording and model management. The Server launcher manages components and device permissions. The Host manages sessions and routes audio to a Worker. [Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.en.md) supports RVC v2 and Beatrice V2 rc.0. Legacy and Official are optional engines.

For source builds, run `git submodule update --init client/frontend hybrid` in the parent repository to fetch both pinned checkouts. [Build and CLI reference in Japanese](windows-reference.md) · [Alpha build and verification in Japanese](development/alpha.md)
