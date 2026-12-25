# Reference renderer

These sources are frozen separately from the live engine so that changes to streaming inference do not silently change the benchmark target.

- RVC v2 decoder and supporting layers from this project's `server/model_converter/rvc`.
- Pitch model from `server/voice_changer/DiffusionSVC/pitchExtractor/rmvpe/rmvpe.py`, with standard logging and explicit weights-only loading.
- [VCClient](https://github.com/w-okada/voice-changer/tree/d8ef15799470193f7c8176ef471245753a656626/server) · Copyright (c) 2022 Wataru Okada.
- [RVC](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI) · Copyright (c) 2023 liujing04, 源文雨, Ftps.
- [MIT notices](../LICENSE). The separate model weights, input voices and software dependencies retain their own terms. No checkpoints, recordings or third-party binaries are bundled.
