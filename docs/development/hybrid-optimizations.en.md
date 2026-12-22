# Hybrid performance and sound quality

[日本語](hybrid-optimizations.md) · [简体中文](hybrid-optimizations.zh-CN.md) · English

**Start with Quality E for everyday speech.** Median processing time was **10.40 ms** per 200 ms block, **29.6%** below RVC Official. E scored **4.10 points** above VCC Legacy overall.

| Standard path | P50 (ms) | P95 (ms) | P50 ratio (Official = 1) | Voice | Timbre |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hybrid A | 12.18 | 15.36 | 0.82× | 89.42 | 92.24 |
| Hybrid E | 10.40 | 13.53 | 0.70× | 89.42 | 92.23 |
| Hybrid D | 10.14 | 13.02 | 0.69× | 88.57 | 90.50 |
| Hybrid F | 9.58 | 12.34 | 0.65× | 87.45 | 88.83 |
| Hybrid G | 8.32 | 11.16 | 0.56× | 85.87 | 87.03 |
| RVC Official | 14.77 | 18.21 | 1.00× | 84.77 | 91.50 |
| VCC Legacy | 88.84 | 101.82 | 6.01× | 85.32 | 91.75 |

A lower time ratio is faster. A and E scored almost identically on this clip. D, F and G scored higher overall than Legacy and lower on timbre.

**Ultra Quality A** now permits TF32 only for cuDNN waveform convolutions and uses FP16 for the middle RMVPE convolutions on PyTorch CUDA. Against strict FP32, P50 changed from 16.66 to 12.18 ms, process VRAM from 1,824 to 1,630 MiB and the voice score from 89.41 to 89.42.

## Long histories and GPU transfers

Keep the full 16 kHz analysis window and just enough 48 kHz audio for the envelope and filter. Batch the uploads and reuse each buffer once the GPU has finished reading it. At 160 ms with 10 s of history, the two audio arrays together fell from **2.51 to 0.89 MiB** per stream.

RTX 5090 D v2 · PyTorch CUDA Graph · 48 kHz · +16 st · 85 ms · `Engine.process`

| Setting | Block / history | Blocks | P50 (ms) | P99 (ms) |
| --- | --- | ---: | ---: | ---: |
| E | 40 ms / 3 s | 819 | 9.89 → 9.40 | 14.12 → 13.78 |
| E | 80 ms / 5 s | 409 | 10.91 → 10.55 | 16.51 → 16.40 |
| E | 160 ms / 10 s | 204 | 12.49 → 11.65 | 17.29 → 15.53 |
| A | 160 ms / 10 s | 204 | 16.74 → 16.71 | 21.03 → 21.58 |
| E + index 50% | 160 ms / 5 s | 204 | 14.68 → 14.63 | 18.10 → 18.38 |

One paired comparison on the same audio, alternating every 10 blocks after a 12-block warm-up. At 160 ms, E cut median time by 6.7% and P99 by 10.2%. P99 rose slightly on A and with an index. All 7,843,200 samples matched under deterministic execution. In ordinary execution the join varied by up to one sample.

## Where the time went

| Change | Measured benefit | Conditions and costs |
| --- | --- | --- |
| Extend A's decoder history from 400 to 2,960 ms at a fixed 3 s of context | Mean across 2 clips, timbre 88.18 → 92.31, voice 86.28 → 88.72 | On the main clip P50 rose from 17.25 to 28.15 ms |
| Keep long context but generate only the last 600 ms of waveform | E P50 fell from 19.28 to 12.92 ms (33.0%) | 200 ms blocks, 3 s of context. Voice score 88.948 → 89.342 |
| Keep content features on the GPU and use half precision only in the middle of RMVPE | E P50 fell from 11.82 to 10.65 ms (9.9%) | Compared with 1.16.0, 3 s of context, index off. Voice score 89.341 → 89.343 |
| Fuse HuBERT Q, K and V projections and limit decoder convolutions to the required tail | A P50 fell from 22.96 to 19.48 ms (15.1%) | 10 s of context. Each block still sees both directions and accumulates phase over the full window |
| Align with SOLA and carry the unplayed overlap into the next block | Main output 353 → 183 ms, monitor 350 → 179 ms | E, switching from 200 to 40 ms blocks with the same 85 ms crossfade. Estimated with simulated device callbacks |
| Accept another request while data is in transit | Requests exceeding 40 ms fell from 161 to 15 out of 960 | Five synchronized E streams. Optional pitch batching brought this to 0. Its extra graph used about 194 MiB, so it defaults to off |
| Keep more RMVPE layers in half precision and change the convolution layout in G | G P50 fell from 9.55 to 8.14 ms (14.7%) | 200 ms blocks, 3 s of context. Voice score 85.86 → 85.87 |

Each row compares a change against its own baseline. The savings do not add up across workloads. Shorter blocks reduce the wait for input but require more calls per second.

The oscillator uses FP64 only for two phase accumulations. In a separate ONNX CUDA comparison with TF32 disabled, waveform SNR against the PyTorch decoder rose from 58.81 to 86.81 dB. This measures numerical agreement and does not quantify an audible improvement.

## Residual convolutions in the decoder

The unfold comparison uses strict FP32 for A. Both unfold and grouped convolutions default to off.

| Preset | P50 (ms) | Time saved | P95 (ms) | Voice |
| --- | ---: | ---: | ---: | ---: |
| A | 16.87 → 15.23 | 9.7% | 20.01 → 18.39 | 89.412 → 89.412 |
| D | 10.08 → 9.47 | 6.0% | 12.38 → 12.27 | 88.576 → 88.574 |
| F | 9.43 → 8.75 | 7.2% | 11.88 → 11.31 | 87.453 → 87.452 |
| G | 8.20 → 7.77 | 5.3% | 11.08 → 10.39 | 85.874 → 85.874 |

- **A keeps strict FP32.** With TF32 disabled, the decoder unfolds the input at the original kernel widths and uses matrix multiplication and addition. This needs temporary GPU memory. A still takes about 1 ms longer per block than Official.
- **D, F and G keep every residual branch.** Symmetric zero padding gives kernels of width 3, 7 and 11 a common width of 11. The branches share the first input and then run in 3 groups. This increases arithmetic but cuts convolution calls from 72 to 24. Dropping the width 3 branch at every stage lowered G from 85.87 to 72.13 points.
- **Streams share read-only weights.** With D, F and G resident on the same GPU for one model, packing weights separately used 2,268 MiB. Sharing used 2,206 MiB. Ordinary convolutions used 2,100 MiB. Each stream keeps its own audio history, phase and splice position.

With five streams submitted together and the next set sent as soon as all five returned, G's median time per set fell from 29.85 to 27.82 ms. Sampled process VRAM stayed at 1,390 MiB for 1–5 G streams using one voice and reached 1,762 MiB for 5 streams using 3 voices. Peaks may be higher. In the same stress test F was about 1% slower with 3 streams.

To reproduce this comparison, set `VC_HYBRID_A_UNFOLD=1` for A or `VC_HYBRID_GROUPED=1` for D, F and G before starting the Worker.

## Trimming convolution history on TensorRT-RTX

How much of the preceding waveform does each layer need to produce the next block? Kernel widths and spacing determine that input range, or receptive field. Quality E keeps 240 ms of history for the first residual stage and 180 ms for each of the other three. Pitch and phase calculations stay intact. The envelope and crossfade still have all the samples they need. Unrecognized layouts skip progressive trimming.

We tested two 48 kHz RVC v2 models with Hybrid 1.19.0-rc.1 on TensorRT-RTX 1.8.2.18 and an RTX 5090 D v2. We alternated two passes per setting with 200 ms blocks, 3 s of context, an 80 ms crossfade, no pitch shift and no index. Median time per block fell from **7.02 to 6.20 ms and 7.52 to 6.74 ms**. The two voice scores stayed at 89.39 and 87.74 to two decimal places. Small waveform differences remain.

Estimated decoder work fell from 36.21 to 24.83 GMAC per block. Total estimated compute fell from 0.620 to 0.506 TFLOP per second of audio. These measurements are separate from the PyTorch benchmarks in this article.

With retrieval off, HuBERT features stay on the GPU and expand directly into the decoder input. Streams share the model and keep their own feature buffers. This saved about 1.41 MiB of host–GPU traffic per block in this setup, with identical PCM samples.

## Three TensorRT-RTX presets and their VRAM use

These measurements are separate from the [README benchmarks](../../README.en.md). Quality E, Balanced D and Performance F took **5.88, 4.96 and 4.31 ms** per block at the median and used **1,512, 1,468 and 1,306 MiB** of dedicated VRAM. We used an RTX 5090 D v2 with 200 ms blocks, 3 s of history, an 80 ms crossfade and no index.

All three use the same HuBERT graph. D and F use FP16 for decoder convolutions. F also uses FP16 in the middle of the RMVPE U-Net, which accounts for most of the memory savings over D. Phase accumulation and voicing decisions stay in FP32.

Estimated work per block was 50.61 GMAC for E and 43.58 GMAC for VCClient v3. The decoder accounted for 5.74 GMAC of the difference and pitch estimation for 1.15 GMAC. Hybrid generates 600 ms of waveform to leave room for stitching and trims redundant work layer by layer. The v3 window covers 290 ms. We estimated v3 decoder work with Official cropped to matching windows and measured processing time separately.

## Pitch at block boundaries

For 200 ms blocks, D, F and G shorten the RMVPE window from 630 to 310 ms. The 32 frames including the endpoint reduce pitch estimation from about 2.30 to 1.15 GMAC. D keeps the previous estimate for the first 30 ms of the window. F and G blend previous and current estimates 60/40 only where both detect voicing and differ by less than 8%. Newly arrived audio receives no smoothing.

Across both models on PyTorch CUDA, median processing time fell by 0.04–0.14 ms per block. Pitch contour scores changed by −0.004 to +1.43 points and overall acoustic scores by −0.10 to +0.32. Other block sizes and tiers A and E retain their previous windows.

## CPU and integrated graphics

**On a Core i7-12700K, start with OpenVINO CPU, Quality E and 280 ms blocks.** All 64 blocks also finished on time at 240 ms, but 280 ms leaves more room for other applications.

| Block | P50 | P95 | Late blocks |
| --- | ---: | ---: | ---: |
| 200 ms | 197.56 ms | 216.07 ms | 25 / 64 |
| 240 ms | 205.66 ms | 226.85 ms | 0 / 64 |
| 280 ms | 223.00 ms | 246.45 ms | 0 / 64 |
| 400 ms | 252.57 ms | 288.40 ms | 0 / 64 |

At 200 ms, trimming old samples at successive waveform synthesis stages reduced median time from 230.56 to 197.56 ms on OpenVINO CPU and from 397.37 to 335.61 ms on ONNX Runtime CPU. Both retained a voice score of 89.33. On UHD 770 alone, median time fell from 374.33 to 317.67 ms with the same 88.46 score. With disk caching enabled, GPU setup and warm-up took 30.1 seconds on the first run and 4.2–5.2 seconds in fresh processes with cache hits.

**Quiet speech keeps inference active.** Only a completely zero input history allows the engine to skip work. It maintains the pitch history, oscillator phase, noise sequence and pending output. Even faint breaths and consonants in the input keep the normal path active.

Windows x64, OpenVINO 2026.5.1, ONNX Runtime 1.29.0, RVC v2 ONNX, 48 kHz, 3 s of extra context, 85 ms crossfade, no index. We requested FP32 on CPU and FP16 on the integrated GPU. Each path ran separately with one stream and six warm-up blocks followed by a history reset. Scores use 12 seconds of aligned audio. Long-term stability and audio device latency require separate checks. NPU and ROCm are experimental and unverified on hardware.

## Retrieval and response time

**If you use an index, try a 25% mix first.** These scores cover three clips on Quality E with unvoiced protection set to 0.33. Adaptive retrieval blends up to four neighbors and reduces the mix when the match is weak.

| Clip | No index | Fixed 25% | Fixed 50% | Adaptive up to 50% |
| --- | ---: | ---: | ---: | ---: |
| Speech | 89.42 | 89.50 | 88.55 | 89.58 |
| High pitch | 89.86 | 89.77 | 89.11 | 89.72 |
| Soft speech | 88.55 | 88.36 | 87.89 | 88.38 |

Adaptive retrieval scored within 0.08 points of a fixed 25% mix on every clip. It added 0.60–1.16 ms to median processing time per block compared with a fixed 50% mix. Period-based octave correction did not trigger on these clips. Both options default to off.

With an 85 ms crossfade on one PC, shortening blocks from 200 to 40 ms reduced round-trip P95 from 17.33 to 14.14 ms. Estimated output latency fell from 353 to 182 ms and monitor latency from 349 to 179 ms. Simulated audio callbacks exclude microphone and headphone latency.

Five streams sharing one model submitted synchronized 200 ms blocks. Time from scheduled submission to completion was 41.88 ms at P95 and 44.75 ms at P99. The engine met all 9,000 deadlines across six minutes per stream. This measurement excludes transport.

A separate 30-minute run sent 45,000 blocks through the local Host across five streams. One changed pitch every minute and another used adaptive retrieval. Including loopback transport, P95 was 65.81 ms and P99 was 75.32 ms. No requests exceeded 200 ms and no inference failures were reported.

## Measurement and scoring (CUDA)

- Windows x64, RTX 5090 D v2, PyTorch 2.11.0+cu130. Hybrid with the optimizations described here applied to 1.17.0, RVC Official 1.2.0 and VCC Legacy 1.2.0. Hybrid used PyTorch CUDA Graph with pitch batching off.
- One stream, the same RVC v2 PTH, 48 kHz mono, 200 ms blocks, 3 s of context, 85 ms crossfade, RMVPE, pitch shift 0 and index mix 0. Hybrid used a voicing threshold of 0.03 and RMS mix of 0.5. Each engine kept its own volume and precision settings.
- After 9 warm-up blocks, each path ran twice for 165 blocks with audio state reset before each run. Engines ran separately. Hybrid rotated preset order each block. P50 and P95 pool all 330 blocks. Timing includes each engine's wrapper from a complete input block to returned PCM. It excludes input accumulation, network and playback buffering. Percentages use unrounded times.
- We aligned each output, normalized the first 30 seconds to a common RMS and averaged the two scores. Divide each factor by 100 before applying `100 × C^0.35 × S^0.30 × P^0.20 × R^0.15`. Timbre and local spectrum use a [fixed full-utterance render](../../scripts/voice_reference.py) from the same model. Pitch and rhythm use the original input. [Scoring method](voice-score.en.md) · [Scoring code](../../scripts/score_voice.py)

| Standard path | Timbre C | Local spectrum S | Pitch P | Rhythm R |
| --- | ---: | ---: | ---: | ---: |
| A | 92.24 | 91.26 | 81.50 | 90.36 |
| E | 92.23 | 91.26 | 81.50 | 90.36 |
| D | 90.50 | 90.83 | 80.85 | 90.48 |
| F | 88.83 | 89.56 | 80.19 | 90.24 |
| G | 87.03 | 87.82 | 78.16 | 90.24 |
| RVC Official | 91.50 | 90.79 | 75.12 | 72.63 |
| VCC Legacy | 91.75 | 89.65 | 69.11 | 86.41 |

**The original VCClient and VCC Legacy have separate results.** One archived VCClient 2.1.4-alpha recording of the same input scored 74.88 overall, 86.49 for timbre and 45.58 for pitch. Its software playback queue and different volume processing put it outside the table above. [Similarity to the original output](hybrid-score.en.md) is a separate metric. One model and clip cannot establish speaker identity, naturalness or listener preference.

[Implementation notes in Japanese](hybrid-next.md) · [Build and tests](https://github.com/yomihime/voice-changer-hybrid/blob/main/BUILD.md)
