# Reducing real-time voice conversion work while preserving speech onsets

[日本語](hybrid-optimizations.md) · [简体中文](hybrid-optimizations.zh-CN.md) · English

Suppose every 200 ms packet comes with three seconds of history. Shortening that history saves work but can change articulation. Hybrid separates three decisions. **How much speech does the encoder need to hear? How much waveform must the decoder synthesize? How many samples can we commit to playback?**

## Work backward from the output

At 48 kHz, a 200 ms block contains 9,600 samples. Adding an 85 ms crossfade and a 12 ms alignment search brings the minimum for stitching to **14,256 samples**. Loudness interpolation and convolution kernels also read outside that interval.

1. Trace the required samples backward. For a 1D convolution with stride s, left padding p, dilation d and kernel width k, the inclusive output interval [a, b] reads from `[a·s − p, b·s − p + d·(k−1)]`. Take the union across residual branches.
2. For a transposed convolution, find every input position that can contribute to the required output. Map the excitation branch to the same clock before dropping a prefix. Slicing the final output alone still pays for every upstream multiply.
3. Consider the 600 ms waveform window in TensorRT-RTX preset E. The four upsampling stages have 12, 120, 240 and 480 positions per 10 ms. They can skip **240, 3,013, 6,148 and 12,417** leading positions respectively. Each count uses a different grid. The decoder keeps its regular path if the generator structure does not match.

For D, this reduces decoder work from 23.49 to 21.47 GMAC, saving 4.19% across the pipeline. On an i7-12700K running OpenVINO CPU, removing unused history reduced G's P95 processing time for 320 ms packets from **314.29 to 213.21 ms**. At 200 ms, P95 still reached 202.70 ms. Leave room for other applications.

### How much can a 40 kHz decoder skip?

A standard 40 kHz RVC v2 voice with F0 generates 400 samples every 10 ms. The four stages upsample by 10, 10, 2 and 2. They skip the first 100, 1,600, 3,400 and 6,800 positions on their respective grids. Pitch and phase retain their full history. If the graph cannot guarantee enough context for resampling, level matching and crossfades, the decoder keeps the original length.

On TensorRT-RTX at quality E with 200 ms blocks and 3 s of history, decoder work per full refresh fell from **148.89 to 24.94 GMAC**. The total fell from **173.32 to 49.37 GMAC**. G starts with a short window, so fewer operations can leave processing time almost unchanged.

OpenVINO pads the first two 16-tap kernels on the right, splits them into ten phases and combines adjacent inputs in a matrix multiplication. The output still starts at offset 3. CPU preset G can also apply INT8 quantization, which may slightly change the timbre.

## Why cached HuBERT outputs go stale

Bidirectional attention changes past features when new speech enters the window. With three seconds of history, we aligned adjacent windows in time and compared the center of the overlap. The median relative L2 difference rose from 8.16% at layer 1 to 20.19% at layer 12. This measures feature drift, not perceived quality loss.

Later layers compute queries, residuals and feed-forward outputs only for positions near the end. Each retained query still sees keys and values from the entire input to that layer. Trimming before the final layer shortens the history available to subsequent layers.

With standard resident ContentVec on TensorRT-RTX, a 200 ms block and 3 s of history give 165 positions. A and E keep all of them.

- **D** keeps the last 91 positions at layer 12 only. Encoder work falls from 23.48 to 23.03 GMAC. The voice score stays at 88.38 to two decimal places. Median processing time went from 5.69 to 5.75 ms.
- **F** retains 128, 88 and 51 positions at layers 7, 10 and 12. Encoder work falls from 23.48 to 20.80 GMAC and the voice score shifts from 87.50 to 87.40. Quiet breaths and speech onsets can soften.
- **G** keeps 96, 56 and 31 positions at the same layers, bringing the encoder to 19.50 GMAC. Combined with convolution trimming, this reduced median GPU board energy per second of audio by 7.29% during continuous inference.

**With 10 s of history, E** starts with 515 positions and keeps 320, 240 and 159 at layers 10, 11 and 12. The decoder still receives 316 frames. Total work falls from 101.68 to 95.46 GMAC, the voice score changes from 88.83 to 88.67 and median processing time drops from 9.15 to 8.93 ms. Unmatched shapes keep full content encoding.

**Revise the end of the history at speech onset.** With G on OpenVINO CPU, a 400 ms packet adds 20 feature frames. When the encoder also revisits the preceding 32 frames, the ring buffer writes 52 frames together and advances the clock by 20. This converts each value to FP16 once and leaves the older history in place.

We replayed the same input in both execution orders on four P-cores of a Core i7-12700K, with 3 seconds of history and an 85 ms crossfade. Output samples and SOLA offsets matched exactly. The median time saved per packet was **3.28 ms** across all 312 pairs and **9.78 ms** for the 122 pairs with an extended refresh.

## Optimize arithmetic and call count separately

**Shorter pitch windows.** At 200 ms with 3 s of history, TensorRT-RTX E joins D, F and G in reducing the RMVPE window from 630 to 310 ms. E uses this shortcut only at that setting. The 32 frames including both endpoints reduce work from 2.30 to 1.15 GMAC. E’s voice score went from 89.33 to 89.17 and its median time from 7.63 to 7.32 ms in alternating runs. E and D keep the previous estimate for the first 30 ms. F and G blend old and new estimates 60∶40 only where both are voiced and differ by less than 8% in the overlap. New input remains unsmoothed.This comparison isolates the shorter window. The standalone runtime also skips convolution work outside the receptive field, bringing short-window pitch estimation to 0.95 GMAC in the table below.

**Grouped residual branches.** On PyTorch CUDA, center the width 3, 7 and 11 kernels, pad them to 11 and run three groups. Arithmetic increases but convolution calls fall from 72 to 24. D's median time per 200 ms packet fell from 10.08 to 9.47 ms. Removing the width 3 branch altogether dropped G's voice score from 85.87 to 72.13. To compare, replace the preset argument below with `--tier d --residuals grouped` and run again with `stock` on D. Grouping is off by default.

## Protect the fundamental when transposing upward

A 16-semitone shift multiplies frequency by `2^(16/12) ≈ 2.52`. A 110 Hz speaking voice reaches about 277 Hz, while a sustained 330 Hz vowel reaches 832 Hz. Triggering a filter on the semitone setting alone would also affect the lower voice.

- A stores pitch history in the original key. When a continuous pitch track is available, a 40 ms autocorrelation window refines stable high notes before transposition. Unvoiced frames, abrupt changes and window edges keep their existing estimates.
- For stable raised vowels, filtering fades in at 600 Hz and reaches full strength at 840 Hz. For a period `T = 48000 / F0`, one full-strength pass computes `0.25x[n−T] + 0.5x[n] + 0.25x[n+T]`. The fundamental lines up one period away, while the half-frequency component reverses sign. Linear interpolation handles fractional periods. Three passes are followed by smooth gain compensation capped at 2×.
- A smooths energy every 2.5 ms with weights 1∶2∶3∶2∶1. Separating the slower 162.5 ms contour helps preserve the attack. E and D use 1∶2∶1 weights at 10 ms intervals. A requires room for the crossfade and alignment search within one packet to apply the fine corrections.

At original pitch, A's contour score rose from 82.30 to 84.36, rhythm rose from 94.13 to 98.07 and timbre fell from 92.37 to 92.20. In a high-register +16 stress test with 2,407 eligible windows targeting at least 700 Hz, half-frequency energy dominated in **117 windows versus 1,284** without the corrections. The low speaking voices never activated that filter.

## Crossfade across multiple packets

A 40 ms packet has 1,920 samples, while an 85 ms crossfade spans 4,080. SOLA compares normalized correlations and penalizes candidates that drift far from the previous offset. Mix the full overlap, commit just 1,920 samples and carry the unplayed tail into the next mix. The clock still advances by 40 ms.

For stable vowels A also tries a fade spanning a whole number of periods. It retains the regular fade if the candidate increases either the PCM peak or the largest adjacent sample step. Quiet attacks, abrupt level changes and regions already repaired by local WSOLA skip this step. With simulated device callbacks and an 85 ms crossfade, reducing the block from 200 to 40 ms cut estimated main output latency from **353 to 182 ms**. Calls per second rose from 5 to 25.

### Why a whisper can dip at a join

Mix two equally loud breaths at half amplitude each. If their waveforms are uncorrelated, power at the centre falls by half, about 3 dB. After SOLA alignment, we apply gain only to sustained, level-matched signals with low correlation. For fade coefficient `f` and correlation `ρ`, the gain is `1 / √(1 − 2(1 − ρ) f (1 − f))`. Both endpoints stay at unity. Detected attacks, quiet backgrounds and peaks with little headroom keep the original fade.

Across five presets at 48 kHz, with 3 s of history, 120–200 ms blocks and an 85 ms fade, 391 of 54,600 joins qualified. For those joins, the mean absolute deviation from the interpolated input power in the centre 10 ms fell from **2.20 to 0.31 dB**. In the region 5–20 ms from the centre, two joins had an increase greater than 0.1 dB. This metric describes only the join.

[TPU Voice Quality v1](https://isd.pu-toyama.ac.jp/~parham/sp_TPUVQ_v1.html) · Parham Mokhtari & Daisuke Morikawa (2022), “Introducing a Japanese multi-talker database of laryngeal voice qualities,” *Proceedings of the Spring Meeting of the Acoustical Society of Japan*, 2-3Q-10, pp. 1165–1166. [ESC-50](https://github.com/karolpiczak/ESC-50) · Karol J. Piczak (2015).

## Share GPU resources without sharing speech state

- **Weights can be shared.** Keep pitch, phase, random excitation and pending overlap separate per stream. Schedule output copies into each stream's own storage before the next graph replay overwrites the output. Reuse input storage only after the device finishes reading it.
- **Share workspaces according to dependencies.** Content and pitch run in separate CUDA streams. The decoder reuses the content workspace once encoding finishes. CPU index retrieval runs alongside pitch estimation with staged execution.
- **Separate analysis and playback rates.** Keep the full 16 kHz window but only the 48 kHz tail needed for filtering and loudness. With PyTorch CUDA, 160 ms blocks and 10 s history, the two audio arrays per stream fell from 2.51 to 0.89 MiB. E's median fell from 12.49 to 11.65 ms while A's P99 rose from 21.03 to 21.58 ms.
- **Spend precision where errors accumulate.** Use FP64 for the oscillator's two phase sums and keep casts on the GPU. On ONNX CUDA with TF32 disabled, waveform SNR against PyTorch rose from 58.81 to 86.81 dB. This measures numerical agreement.

## Preserving quiet onsets while reducing startup work

**Reuse exact silence.** With incremental inference on OpenVINO CPU in F and G, the graph shape check uses zeros and retains a read-only 495 KiB result per graph. Streams share it only during the initial guard interval when the entire input window is zero and no history write is due. Any nonzero signal, including a breath or a consonant, takes the original path. Pitch, phase and overlap advance as usual.

On four P-core threads of an i7-12700K at 48 kHz, with 200 ms blocks, 3 s of history and an 85 ms crossfade, median processing time for the first silent block in G fell from 176.5 to 64.0 ms and from 184.2 to 63.6 ms for two voices. All 40 paired F and G runs produced identical 16-bit PCM, including whispers, breathing and speech after 4.2 seconds of silence. The timing gain applies only to silent starts.

**Move index loading into warmup.** At 0% mix, a single zero-vector query primes a nonempty index up to 64 MiB. Its result never enters the audio. On PyTorch CUDA F with a 30 MiB index and 50% mix, median first-use index time fell from 16.26 to 0.63 ms. Warmup took an extra 13.46 ms. This shifts work away from the first query without reducing steady-state work.

## Reproducing the measurements

Hybrid 1.20.0-rc.1, standalone TensorRT-RTX, RTX 5090 D v2, 48 kHz RVC v2, 200 ms blocks, 3 s history, 85 ms fade, original pitch, index off, 50% RMS mix. Each stage and total are in GMAC per block, rounded independently. Savings are relative to A. Voice scores give equal weight to 30 seconds each of ordinary, high-pitched and expressive speech.

| Preset | Content | Pitch | Decoder | Total | Compute saved | Performance score | Voice score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 23.48 | 2.30 | 22.81 | 48.60 | 0.00% | 205.78 | 90.33 |
| E | 23.48 | 0.95 | 22.81 | 47.25 | 2.77% | 211.65 | 89.18 |
| D | 23.03 | 0.95 | 21.47 | 45.45 | 6.46% | 220.00 | 88.47 |
| F | 20.80 | 0.95 | 20.81 | 42.56 | 12.42% | 234.96 | 87.42 |
| G | 19.50 | 0.95 | 20.36 | 40.82 | 16.01% | 245.01 | 86.51 |

A fade change can reuse the GPU graph when window geometry, phase anchor and local mixing still match. The actual overlap and blend happen outside graph replay.

Counting two floating-point operations per multiply-accumulate gives a performance score of `10000 / GMAC per block` at 200 ms. This estimates the main networks' compute demand. Postprocessing, transfers and parallel execution also affect elapsed time. Each section uses a separate comparison. Savings cannot be added.

Change one setting before starting the Worker. Use `VC_HYBRID_F_QUERIES=0` for full encoding on F (substitute E, D or G as needed), `VC_HYBRID_SHORT_PITCH=0` to disable short pitch windows or `VC_HYBRID_TRIM_RESIDUALS=1` for regular convolution trimming. Verify the runtime, warm up, reset the audio history and alternate runs on identical input. Log onsets, breaths, alignment offsets and missed deadlines.

This command runs a separate PyTorch CUDA stream benchmark with a 48 kHz mono PCM16 WAV. It does not generate the TensorRT-RTX table.

```powershell
.\.venv\Scripts\python.exe -B -m hybrid.tests.benchmark_stream voice.pth pretrain input.wav --tier e --extra 3 --block 200 --fade-ms 85 --lanes 1
```

[Voice metrics](voice-score.en.md) · [Compute estimator](../../scripts/voice_cost.py) · [Phase and memory (Japanese)](hybrid-next.md) · [Test setup](https://github.com/yomihime/voice-changer-hybrid/blob/main/BUILD.md) · [Explore all five presets](https://yomihime.github.io/rvc-sound-lab/en.html#presets)
