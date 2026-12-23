# Hybrid models and inference

[Home](../README.en.md) · [日本語](hybrid.md) · [简体中文](hybrid.zh-CN.md) · English

Gaming or streaming with RVC? Start with **200 ms** blocks. Keep your usual apps running while you listen and watch the buffer graph. If the sound stays smooth and the buffer doesn't keep growing, try 160 ms and then 120 ms. Go back up one step if you hear even occasional gaps.

You can keep an 85 ms crossfade with 40 or 80 ms blocks, but sudden load spikes leave less room for recovery. Server can batch pitch estimation across concurrent streams. This uses extra GPU memory and is off by default.

RVC v2 and Beatrice V2 rc.0 use shared model slots. Incompatible models remain visible after an engine change. Moving or deleting a slot affects every engine.

<a id="runtime"></a>
## Which runtime suits your voice?

1. In Server, select **TensorRT-RTX** and **PyTorch CUDA**, then confirm the download. Both are preselected on compatible RTX GPUs (Ampere or newer, Windows WDDM). Add ONNX Runtime or OpenVINO for ONNX voices or a custom embedder.
2. Choose Auto with Ultra Quality A, Quality E, Balanced D, Performance F or Ultra Performance G in Client. Hybrid prioritizes TensorRT-RTX for standard 48 kHz RVC v2 PTH voices with F0, the default embedder, CUDA Graph enabled and pitch batching off. The first run converts and compiles a copy, keeping your PTH. Later runs reuse the cache. If preparation fails, Hybrid falls back to PyTorch CUDA. Select PyTorch CUDA manually to run the original PTH directly.
3. **Curious how they sound?** Pick a runtime and confirm. It applies to your next live session or file conversion. If your choice is unavailable, Client asks you to pick again. Try Auto or [check the available options](faq.en.md#runtime).

<a id="presets"></a>

## What changes across the five presets?

Start on E with a familiar phrase. Listen for the first consonant, a sustained high note and the breath at the end. Along with precision, each preset chooses how much history to use and which parts to recompute.

| Preset | Best for | Decoder history cap | Processing |
| --- | --- | ---: | --- |
| **A** Ultra quality | High notes and expressive speech | 9.96 s | Refine steady high notes, track quick changes in level and try period-aligned joins |
| **E** Quality (default) | Everyday calls and streams | 2.96 s | Keep the full content window and shorten pitch analysis |
| **D** Balanced | Gaming while chatting | 1.6 s | Keep the last 91 queries in the final content layer only |
| **F** Performance | More headroom for other apps | 0.8 s | Reduce queries in three steps to 128 → 88 → 51. Quiet breaths may soften |
| **G** Ultra performance | Limited hardware or multiple streams | 0.4 s | Keep 96 → 56 → 31 queries and synthesize a shorter tail. Check consonant onsets |

Examples use Hybrid 1.19.0 with resident ContentVec on TensorRT-RTX, 200 ms blocks and 3 s of extra context. The cap refers to past audio and adds no equivalent wait. At 3 s, A and E both use at most 2.96 s of decoder history. At 10 s, E progressively trims the last three content layers. Other settings and runtimes may use different paths.

[Compute and voice quality](development/hybrid-optimizations.en.md) · [RVC Sound Lab](https://yomihime.github.io/rvc-sound-lab/en.html#presets)

## Switching back to a favorite voice

Filter the Client model list by the original **PTH** or **ONNX** file. Automatically converted copies share the original slot, number and cover.

For TensorRT-RTX, stop the service and open **Inference → Preset cache** in Server. Your choices are saved and applied on the next start.

- **VRAM** keeps one spare graph for 30 seconds by default. Even “Keep previous” releases it when VRAM runs low.
- **Prewarm** lets an idle engine prepare a preset when a local, exclusive client connects or confirms a selection. This works with Auto and presets A, E, D, F and G. Starting immediately or compiling for the first time can still take a while.
- **Disk and system RAM** store compiled data. Disk is on by default and survives restarts. RAM caching is off by default. Its limit is adjustable from 256 MiB to 64 GiB and defaults to 2 GiB. Stopping the service frees this memory. Running a graph still requires VRAM.

<a id="beatrice"></a>
## Beatrice ONNX

With Hybrid 1.15.0 or later, import the original ZIP in Client and use exclusive mode. The ZIP is retained so you can change speakers and block sizes (80, 160 or 200 ms). Compatible exported ONNX models keep the speaker and block size chosen at export.

OpenVINO CPU is preferred. To use integrated graphics, install OpenVINO, allow OpenVINO GPU for all three stages in Server and start the service. Select your GPU by name in Client. First compilation can take tens of seconds. ONNX CPU and CUDA are also available. Beatrice settings are saved separately from RVC settings.

## How much history should the index cover?

Choose an RVC voice with an index file and open **Inference → Index scope** in Client. The default, **Use preset**, searches the full decoder history on A, the most recent 42 frames on E and D, or 16 frames on F and G. Each frame spans about 20 ms. Longer blocks automatically extend the range to cover the join.

A shorter range reduces the number of lookups. If the voice sounds different, try **Full history** and compare. With Index mix at 0%, all settings skip retrieval.

## RVC and latency

- **Quality E is the default on supported CUDA setups.** Use E for everyday speech, Balanced D when GPU load rises, and Performance F for more headroom. Saved choices are preserved.
- With a compatible Server, you can also choose any of the five RVC quality levels on CPU, OpenVINO GPU, NPU or ROCm. Start with Quality E. Precision and speed depend on your device.
- Reserve Ultra Quality A and Ultra Performance G for special cases. Choose A when you have GPU capacity to spare and quality takes priority over speed. Choose G on limited hardware or for many concurrent streams when throughput matters more than sound quality.
- For OpenVINO, choose your GPU by name. On CPU, test a short clip first.
- For clipped syllables, try three seconds of extra context and an 85 ms crossfade. Increase the block size for dropouts. Reset accumulated buffering during silence. If the voice sounds wrong, check the embedder used during training.
- Intel NPU and ROCm are experimental. On Windows, install [AMD PyTorch](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/install/installryz/windows/install-pytorch.html) manually in the separate Hybrid environment. Allow ROCm in Server, restart the service and select it in Client. Use the standard content and pitch models and the original RVC v2 PTH. ONNX-only voices still need MIGraphX for ROCm decoding. Dedicated sessions only. AMD hardware validation is pending.

[Shared windows](windows-setup.en.md#shared-rvc) · [Sound and performance](development/voice-score.en.md) · [Engine repository](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.en.md)
