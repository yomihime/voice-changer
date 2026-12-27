# Hybrid models and inference

[Home](../README.en.md) · [日本語](hybrid.md) · [简体中文](hybrid.zh-CN.md) · English

Using Desktop 1.0.0? Follow the [Hybrid 1.19 setup](windows-setup.en.md#pth). Features marked 1.20 require both Client and Server 1.1.0-rc.1 or later.

Gaming or streaming with RVC? Start with **200 ms** blocks. Keep your usual apps running while you listen and watch the buffer graph. If the sound stays smooth and the buffer doesn't keep growing, try 160 ms and then 120 ms. Go back up one step if you hear even occasional gaps.

You can keep an 85 ms crossfade with 40 or 80 ms blocks, but sudden load spikes leave less room for recovery. Server can batch pitch estimation across concurrent streams. This uses extra GPU memory and is off by default.

RVC v2 and Beatrice V2 rc.0 use shared model slots. Incompatible models remain visible after an engine change. Moving or deleting a slot affects every engine.

Starting with Hybrid 1.20, Server reuses matching `hubert_base.pt` and `rmvpe.pt` files. PyTorch reads them directly. TensorRT-RTX converts them in memory. OpenVINO and ONNX Runtime generate and cache only the graphs they need on first use.

<a id="runtime"></a>
## Which runtime suits your voice?

With Hybrid 1.20, a supported RTX card and a standard 32/40/48 kHz RVC v2 PTH voice with F0, **TensorRT-RTX** alone runs all five presets. Select both components to switch to PyTorch CUDA as well.

The first run compiles graphs. Follow the stages in Server or Client and keep the disk cache for later starts. On a local connection, Prewarm prepares the selected preset while the engine is idle. It keeps at most one spare set of graphs and releases it when VRAM runs low.

1. Select **TensorRT-RTX** in Server. Standalone is preselected on compatible RTX GPUs (Ampere or newer, Windows WDDM, CUDA 13 capable driver). For a custom embedder or a general ONNX voice, check ONNX Runtime or OpenVINO.
2. With both installed, Auto prefers TensorRT-RTX for standard 40 or 48 kHz RVC v2 PTH voices with F0. Keep the default embedder, enable CUDA Graph and turn off pitch batching. The first run keeps your PTH and caches a converted copy. Auto falls back to PyTorch CUDA if preparation fails.
3. **Curious how they sound?** Pick a runtime and confirm. It applies to your next live session or file conversion. If your choice is unavailable, Client asks you to pick again. Try Auto or [check the available options](faq.en.md#runtime).

Auto selects the runtime. You choose the quality preset, and it stays put even when a game gets busy.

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

## Trying other weights

Start with both original files. For an easy listening comparison, change just one at a time.

1. Stop the service. In Server → Components → Manage weights, select a file and choose **Generate from original**. This can take a few minutes on the CPU. Both originals stay in place. You can also import an existing Hybrid compact file.
2. Start the service. In Client → Models → Compute, choose ContentVec and RMVPE separately. If your setup supports live switching, you can change the pair while speaking. Your choice applies only to your session and stays selected when you change presets.

| Option | File | What to listen for |
| --- | --- | --- |
| ContentVec Compact 384 | `contentvec_384.pth` | Consonants and articulation |
| RMVPE Compact 256 | `rmvpe_256.pth` | High notes and inflection |
| RMVPE 32-frame core | `rmvpe_core32.pth` | Only used for an internal pitch window of 32 frames. All other windows require the original `rmvpe.pt`. |

A slot's embedder override takes precedence. Direct downloads of the compact files are currently unavailable. If a shared session needs a cold build, try again once other sessions have stopped.

## Leaving some CPU time for other apps

In Server, open **Inference → CPU settings** to limit Hybrid’s inference threads or choose a core type. Start with Auto for both. The list depends on which core types Windows can distinguish. The next time you start the service manually, it saves and applies the settings, including to CPU work on GPU routes.

If Windows reports several last-level cache groups, you can pick one. Setting only a thread limit also favors cores of the same type in one group. If you usually play while talking, check the buffer with your game running too.

With RVC running entirely on OpenVINO CPU, try **Incremental inference**. With the standard `hubert_base.pt`, E / D / F / G support 200 ms blocks and 3 or 10 seconds of history. Turn it off if the voice sounds different or speech starts late after a pause. G also supports 400 ms with 3 seconds of history. Try 200 ms first, as some models run more efficiently at that size.

RVC starts at G on CPU to leave more room for other apps. Your saved preset takes priority. On G with OpenVINO CPU at every stage, 200 or 400 ms blocks and 3 seconds of history, supported models accelerate parts of feature extraction, pitch estimation and 48 kHz synthesis. First-use calibration needs no microphone. If high notes sound unsteady, try F.

## Using a laptop’s integrated GPU

For RVC, try **G, 200 ms blocks and 3 seconds of history** first. Allow OpenVINO GPU for all three stages in Server, then choose the same integrated GPU for each stage in Client. If you have headroom, try F and then D.

- The first compilation may take a few minutes. When you start a session, wait for setup to finish before speaking.
- The GPU shares memory with the CPU. Watch the buffer while gaming, sharing your screen or running on battery, too. If RTF stays near 1 or the buffer keeps growing, go back to G or try 400 ms blocks. Longer blocks add delay.
- The [integrated GPU optimizations](https://github.com/yomihime/voice-changer-hybrid/blob/main/BUILD.md) are off by default. Support varies by device and driver. If the start of a word or a high note sounds different, turn the optimizations off and compare the same phrase.

## Switching back to a favorite voice

Filter the Client model list by the original **PTH** or **ONNX** file. Automatically converted copies share the original slot, number and cover.

While using Hybrid locally, open **Compute** to change the preset, block size, extra history, crossfade and installed ContentVec and RMVPE weights together. TensorRT-RTX, PyTorch CUDA, OpenVINO and ONNX Runtime show the options available on your current devices and runtime.

To change voices, choose a compatible RVC model and press **F6**. Keep talking in your current voice while the new one loads. It takes over after the first successful audio block. If preparation fails, your current voice stays active. Changing models resets the speaker to 0 and the index mix to 0%. On a shared server, only your session changes.

First-time compilation can take a while. If the audio skips, try a longer block. This adds some delay.

### TensorRT-RTX cache

For TensorRT-RTX, stop the service and open **Inference → Preset cache** in Server. Your choices are saved and applied on the next start. Enable disk caching to compile new configurations during a stream.

- **VRAM** In Auto, each stream keeps one previous preset for 30 seconds by default. After that, it frees resources no longer in use by other streams or the server. Even “Keep previous” releases it when VRAM runs low.
- **Fast disk cache** is available for standalone RTX. New entries load faster and use more space, so fewer presets fit within the same budget. Existing entries still work.
- **Prewarm** lets an idle engine prepare a preset when a local, exclusive client connects or confirms a selection. This works with Auto and presets A, E, D, F and G. Starting immediately or compiling for the first time can still take a while.
- **Disk and system RAM** store compiled data. Disk is on by default and survives restarts. RAM caching is off by default. Its limit is adjustable from 256 MiB to 64 GiB and defaults to 2 GiB. Stopping the service frees this memory. Running a graph still requires VRAM.

<a id="beatrice"></a>
## Beatrice ONNX

With Hybrid 1.15.0 or later, import the original ZIP in Client and use exclusive mode. The ZIP is retained so you can change speakers and block sizes (80, 160 or 200 ms). Compatible exported ONNX models keep the speaker and block size chosen at export.

OpenVINO CPU is preferred. To use integrated graphics, install OpenVINO, allow OpenVINO GPU for all three stages in Server and start the service. Select your GPU by name in Client. First compilation can take tens of seconds. ONNX CPU and CUDA are also available. Beatrice settings are saved separately from RVC settings.

## How much history should the index cover?

Choose an RVC voice with an index file and open **Inference → Index scope** in Client. The default, **Use preset**, searches the full decoder history on A, the most recent 42 frames on E and D, or 16 frames on F and G. Each frame spans about 20 ms. Longer blocks automatically extend the range to cover the join.

If the voice changes, try **Full history** and compare. At 0% mix, the index has no effect on your voice. Hybrid 1.20 may preload a small index to reduce the pause when you first raise the mix.

## RVC and latency

- **Quality E is the default on supported CUDA setups.** Use E for everyday speech, Balanced D when GPU load rises, and Performance F for more headroom. Saved choices are preserved.
- With a compatible Server, you can also choose any of the five RVC quality levels on CPU, OpenVINO GPU, NPU or ROCm. Try G on CPU and Quality E on GPU. Precision and speed depend on your device.
- Reserve Ultra Quality A and Ultra Performance G for special cases. Choose A when you have GPU capacity to spare and quality takes priority over speed. Choose G on limited hardware or for many concurrent streams when throughput matters more than sound quality.
- For OpenVINO, choose your GPU by name. On CPU, test a short clip first.
- For clipped syllables, try three seconds of extra context and an 85 ms crossfade. Increase the block size for dropouts. Reset accumulated buffering during silence. If the voice sounds wrong, check the embedder used during training.
- Intel NPU and ROCm are experimental. On Windows, install [AMD PyTorch](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/install/installryz/windows/install-pytorch.html) manually in the separate Hybrid environment. Allow ROCm in Server, restart the service and select it in Client. Use the standard content and pitch models and the original RVC v2 PTH. ONNX-only voices still need MIGraphX for ROCm decoding. Dedicated sessions only. AMD hardware validation is pending.

[Shared windows](windows-setup.en.md#shared-rvc) · [Sound and performance](development/voice-score.en.md) · [Engine repository](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.en.md)
