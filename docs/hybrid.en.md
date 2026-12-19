# Hybrid models and inference

[Home](../README.en.md) · [日本語](hybrid.md) · [简体中文](hybrid.zh-CN.md) · English

Gaming or streaming with RVC? Start with **200 ms** blocks. Keep your usual apps running while you listen and watch the buffer graph. If the sound stays smooth and the buffer doesn't keep growing, try 160 ms and then 120 ms. Go back up one step if you hear even occasional gaps.

You can keep an 85 ms crossfade with 40 or 80 ms blocks, but sudden load spikes leave less room for recovery. Server can batch pitch estimation across concurrent streams. This uses extra GPU memory and is off by default.

RVC v2 and Beatrice V2 rc.0 use shared model slots. Incompatible models remain visible after an engine change. Moving or deleting a slot affects every engine.

<a id="runtime"></a>
## Which runtime suits your voice?

1. **Set up Server.** For a standard RVC v2 PTH voice on a compatible NVIDIA GPU, PyTorch CUDA is enough. Add ONNX Runtime or OpenVINO for ONNX voices or a custom embedder.
2. **Choose Compute → Runtime → Auto in Client.** With the standard embedder, CUDA Graph enabled and all stages on one compatible GPU, Auto prefers PyTorch for PTH. Hybrid makes an ONNX copy only when needed and keeps your original.
3. **Curious how they sound?** Pick a runtime and confirm. It applies to your next live session or file conversion. If your choice is unavailable, Client asks you to pick again. Try Auto or [check the available options](faq.en.md#runtime).

<a id="beatrice"></a>
## Beatrice ONNX

With Hybrid 1.15.0 or later, import the original ZIP in Client and use exclusive mode. The ZIP is retained so you can change speakers and block sizes (80, 160 or 200 ms). Compatible exported ONNX models keep the speaker and block size chosen at export.

OpenVINO CPU is preferred. To use integrated graphics, install OpenVINO, allow OpenVINO GPU for all three stages in Server and start the service. Select your GPU by name in Client. First compilation can take tens of seconds. ONNX CPU and CUDA are also available. Beatrice settings are saved separately from RVC settings.

## RVC and latency

- **Quality E is the default on supported CUDA setups.** Use E for everyday speech, Balanced D when GPU load rises, and Performance F for more headroom. Saved choices are preserved.
- With a compatible Server, you can also choose any of the five RVC quality levels on CPU, OpenVINO GPU, NPU or ROCm. Start with Quality E. Precision and speed depend on your device.
- Reserve Ultra Quality A and Ultra Performance G for special cases. Choose A when you have GPU capacity to spare and quality takes priority over speed. Choose G on limited hardware or for many concurrent streams when throughput matters more than sound quality.
- For OpenVINO, choose your GPU by name. On CPU, test a short clip first.
- For clipped syllables, try three seconds of extra context and an 85 ms crossfade. Increase the block size for dropouts. Reset accumulated buffering during silence. If the voice sounds wrong, check the embedder used during training.
- Intel NPU and ROCm are experimental. On Windows, install [AMD PyTorch](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/install/installryz/windows/install-pytorch.html) manually in the separate Hybrid environment. Allow ROCm in Server, restart the service and select it in Client. Use the standard content and pitch models and the original RVC v2 PTH. ONNX-only voices still need MIGraphX for ROCm decoding. Dedicated sessions only. AMD hardware validation is pending.

[Shared windows](windows-setup.en.md#shared-rvc) · [Sound and performance](development/voice-score.en.md) · [Engine repository](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.en.md)
