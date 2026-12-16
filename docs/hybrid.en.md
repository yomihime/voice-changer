# Hybrid models and inference

[Home](../README.en.md) · [日本語](hybrid.md) · [简体中文](hybrid.zh-CN.md) · English

RVC v2 and Beatrice V2 rc.0 use shared model slots. Incompatible models remain visible after an engine change. Moving or deleting a slot affects every engine.

<a id="beatrice"></a>
## Beatrice ONNX

With Hybrid 1.15.0, import the original ZIP in Client and use exclusive mode. The ZIP is retained so you can change speakers and block sizes (80, 160 or 200 ms). Compatible exported ONNX models keep the speaker and block size chosen at export.

OpenVINO CPU is preferred. To use integrated graphics, install OpenVINO, allow OpenVINO GPU for all three stages in Server and start the service. Select your GPU by name in Client. First compilation can take tens of seconds. ONNX CPU and CUDA are also available. Beatrice settings are saved separately from RVC settings.

## RVC and latency

- On NVIDIA, start with CUDA Balanced. For OpenVINO, choose your GPU by name. On CPU, test a short clip first.
- For clipped syllables, try three seconds of extra context and an 85 ms crossfade. Increase the block size for dropouts. Reset accumulated buffering during silence. If the voice sounds wrong, check the embedder used during training.
- Intel NPU and ROCm are experimental, exclusive-mode options without hardware validation. ROCm requires a separate MIGraphX runtime. Enable the device in Server and restart. Switch back to CPU or GPU if necessary.

[Shared windows](windows-setup.en.md#shared-rvc) · [Sound and performance](development/voice-score.en.md) · [Engine repository](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.en.md)
