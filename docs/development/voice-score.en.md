# Choosing a real-time voice conversion engine

[日本語](voice-score.md) · [简体中文](voice-score.zh-CN.md) · English

[RVC v2 engine comparison](#rvc-benchmarks) · [Hybrid presets (TensorRT-RTX)](#hybrid-presets) · [Choose a preset](../hybrid.en.md#presets) · [Engine sources and credits](../engine-sources.en.md)

**Quality E is the default on supported CUDA setups.** Use E for everyday speech, Balanced D when GPU load rises, and Performance F for more headroom. Saved choices are preserved.

Reserve Ultra Quality A and Ultra Performance G for special cases. Choose A when you have GPU capacity to spare and quality takes priority over speed. Choose G on limited hardware or for many concurrent streams when throughput matters more than sound quality.

<a id="rvc-benchmarks"></a>

## RVC v2 engine comparison

The performance score is 100 divided by estimated TFLOP per second of audio. Higher scores mean less computation and may exceed 100.

One private 48 kHz RVC v2 PTH model with F0, two Japanese utterances, one female and one male. We timed each streaming call from PCM input to converted PCM, excluding startup, block collection, transport and playback. These timings cover the engines only.

| Engine | Voice | Performance | T (TFLOP) | VRAM (MiB) | P50 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Hybrid Quality E · TensorRT-RTX | 89.20 | 211.65 | 0.47247 | 1104 | 5.48 ms | 7.94 ms |
| Hybrid Balanced D · TensorRT-RTX | 88.76 | 220.00 | 0.45454 | 1076 | 4.60 ms | 7.27 ms |
| Hybrid Performance F · TensorRT-RTX | 86.91 | 234.96 | 0.42561 | 1014 | 4.21 ms | 6.98 ms |
| VCClient v3 · DirectML | 84.89 | 229.46 | 0.43581 | 1251 | 11.00 ms | 15.87 ms |
| RVC Official | 84.55 | 222.92 | 0.44860 | 1342 | 13.69 ms | 18.18 ms |

| Engine | Timbre change | Spectral shape | Pitch contour | Dynamics |
| --- | ---: | ---: | ---: | ---: |
| Hybrid Quality E · TensorRT-RTX | 91.98 | 91.07 | 80.50 | 91.33 |
| Hybrid Balanced D · TensorRT-RTX | 90.59 | 90.80 | 80.95 | 91.43 |
| Hybrid Performance F · TensorRT-RTX | 88.02 | 88.73 | 80.41 | 89.77 |
| VCClient v3 · DirectML | 91.20 | 90.51 | 75.86 | 73.40 |
| RVC Official | 91.65 | 90.36 | 74.27 | 72.93 |


- Windows 11 x64 (26300) · i7-12700K · RTX 5090 D v2 (621.47) · Python 3.12.14
- JVNV · `F2_happy_regular_38` + `M1_happy_regular_26` · 48 kHz mono PCM16 · 165 × 9,600 samples (33 s) · silence 1 s + F2 + 0.5 s + M1 + 3.5 s + zero padding
- RVC v2 · L12 · RMVPE 0.03 · speaker 0 · pitch ±0 · index 0 · 200 ms / history 3 s / crossfade 80 ms
- Hybrid · hubert_base.pt (L12) · rmvpe.pt · RMVPE E / D / F 310 ms
- Hybrid 1.20.0-rc.1 · TensorRT-RTX 1.8.2.18 · CUDA Graph · RMS 0.5 · SOLA 12 ms
  - E / D / F · FP16 HuBERT weights · D, F mixed FP16 decoder convolutions · F mixed RMVPE
- [VCClient v.3.0.0](https://github.com/w-okada/voice-changer/tree/ed1be2409e24347e5aa2a73d48a14d807c99c306/src/engines/rvc) · [rvcn / MSVC](../../third_party/rvcn/UPSTREAM.md) · DirectML FP32 · single graph · rolling F0 · SOLA 10 ms
- [RVC Official](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc) · 1.2.0 · PyTorch CUDA FP16 · CUDA Graph · SOLA 12 ms

Standalone TensorRT-RTX used 10 warm-up blocks, rotating preset order for five runs with fresh stream state, 825 timed blocks per preset. VCClient v3 and RVC Official use earlier measurements on the same machine, model, input, history and fade, with nine warm-up blocks and five runs. VRAM is the median dedicated memory of the inference process sampled about every 100 ms during conversion. Startup peaks are excluded. Background load may differ.

We aligned the first 30 seconds. Timbre change and spectral shape use a full-context FP32 conversion from the same model as the reference. Pitch and dynamics use the original recording. We took the weighted geometric mean (35%, 30%, 20%, 15% in table order) and averaged five runs.

Counting each core multiply–accumulate as two operations gives `T = 2 × MACs per block / 0.2 / 10¹²`. We used common L12 and RMVPE graphs and approximated the v3 decoder with Official cropped to the same windows. The Hybrid decoder received 316 frames for E, 180 for D and 100 for F. Hybrid synthesized 600 ms of waveform per block, v3 290 ms and Official 310 ms. The TensorRT-RTX paths run the flow on the last 84 frames. The score excludes precision, memory traffic and parallelism.

### Compare presets with your own recording

Choose **Three tracks** in [Voice Score Kit](../../scoring/README.en.md). Keep the original and [reference conversion](../../scoring/README.en.md#target) fixed. Replace only the conversion under test and export one HTML report per preset. The two-track preservation score omits timbre and cannot be compared with the voice scores above.

Audio alone gives you acoustic metrics. The performance score needs the operation count and duration per block. Round-trip times require a stream log. Engine times and VRAM in the table were measured separately.

[Compute](../../scripts/voice_cost.py) · [Scoring](../../scoring/score_voice.py) · [Reference audio](../../scoring/voice_reference.py) · [Waveforms and scoring rules](../../scoring/PROTOCOL.en.md#waveforms)

Run this from the repository root to package the scoring tools separately.

```sh
python scripts/build_scorekit.py voice-score-kit.zip
```

<a id="hybrid-presets"></a>

## Hybrid presets (TensorRT-RTX)

Same GPU and Hybrid build, 48 kHz RVC v2, 200 ms blocks, 3 s history, 85 ms crossfade, 50% RMS mix, original pitch and no index. Scores weight 30 seconds each of ordinary, high-pitched and expressive speech equally. After ten warm-up blocks per preset, we rotated the order for five rounds. Times pool 2,400 blocks per preset after removing the first block of each clip. The other table uses different audio and a different crossfade. Compare rows within each table.

| Preset | Voice | Performance | P50 (ms) | P95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| A | 90.33 | 205.78 | 8.07 | 11.06 |
| E | 89.18 | 211.65 | 5.47 | 7.98 |
| D | 88.47 | 220.00 | 4.51 | 7.06 |
| F | 87.42 | 234.96 | 4.21 | 6.77 |
| G | 86.51 | 245.01 | 4.13 | 6.69 |

[Optimization methods](hybrid-optimizations.en.md)

<details>
<summary>CUDA comparison · Hybrid 1.17.0 and VCC Legacy</summary>

| Preset | Voice | Timbre | Median time per block |
| --- | ---: | ---: | ---: |
| Hybrid · CUDA Quality E | 89.42 | 92.23 | 10.40 ms |
| Hybrid · CUDA Balanced D | 88.57 | 90.50 | 10.14 ms |
| Hybrid · CUDA Performance F | 87.45 | 88.83 | 9.58 ms |
| Hybrid · CUDA Ultra Quality A | 89.42 | 92.24 | 12.18 ms |
| Hybrid · CUDA Ultra Performance G | 85.87 | 87.03 | 8.32 ms |
| VCC Legacy · CUDA | 85.32 | 91.75 | 88.84 ms |
| RVC Official · CUDA | 84.77 | 91.50 | 14.77 ms |

Measurements used a configuration based on Hybrid 1.17.0. Ultra Quality A permits TF32 only for waveform convolutions. [Hybrid performance and sound quality](hybrid-optimizations.en.md)

Each path used the same RVC v2 model. We timed 330 blocks and scored the first 30 aligned seconds of each run. Times exclude network and playback buffering. RTX 5090 D v2 · 48 kHz · 200 ms blocks · 3 s context · 85 ms crossfade · index mix 0

</details>

<details>
<summary>Earlier measurements and methodology · Hybrid 1.13.0</summary>

## Earlier round-trip and compute measurements · Hybrid 1.13.0

Higher voice and compute efficiency scores are better. **Lower P95 round trips** leave more headroom within the **200 ms** block budget. A dagger (†) means real-time output was interrupted. Only the voice score comes from a complete block replay in those rows.

| Path | Voice | Compute efficiency | P95 round trip | When to use it |
| --- | ---: | ---: | ---: | --- |
| Hybrid · CUDA Balanced D | 85.7 | 167.9 | 19.7 ms | Uses the same pitch precision as A and stays under 20 ms. |
| Hybrid · CUDA Ultra Quality A | 85.7 | 167.9 | 21.5 ms | Full precision throughout. A useful reference for comparing timbre. |
| Hybrid · CUDA Quality E | 85.7 | 167.9 | 20.4 ms | Changes only feature precision and saves about 1 ms versus A. |
| Hybrid · CUDA Performance F | 85.7 | 167.9 | 18.5 ms | Reduces pitch analysis cost, saving about 1 ms versus D. |
| Hybrid · CUDA Ultra Performance G | 85.8 | 167.9 | 16.9 ms | **Fastest here.** About 4.6 ms faster than A with a similar voice score. |
| RVC Official · CUDA | 83.9 | 222.9 | 20.5 ms | Lowest estimated compute cost. Round trip is close to Hybrid E. |
| VCC Legacy · CUDA | 84.0 | 182.4 | 80.2 ms | Keeps existing Legacy settings. One output underrun occurred. |
| Hybrid · CUDA / CPU / CUDA | 85.7 | 167.9 | 34.2 ms | CPU pitch only. A fast mixed configuration with ample headroom. |
| Hybrid · CPU / CUDA / CUDA | 85.0 | 167.9 | 137.2 ms | CPU feature extraction takes longer than offloading only pitch. |
| Hybrid · CUDA / CUDA / CPU | 72.3 | 167.9 | 198.4 ms | **Underruns 1.** CPU decoding. Watch the buffer when other workloads change. |
| Hybrid · CPU / CPU / CUDA | 85.7 | 167.9 | 157.1 ms | CUDA decoding only. Watch CPU load. |
| Hybrid · CUDA / CPU / CPU | 84.2 | 167.9 | 207.0 ms | **Underruns 1.** Accelerates only features. Pitch and decoding use the CPU. |
| Hybrid · CPU / CUDA / CPU | 85.9† | 167.9 | 305.4 ms | **Interrupted.** Accelerates only pitch. Features and decoding use the CPU. |
| Hybrid · OpenVINO dGPU FP32 + CPU | 85.7 | 167.9 | 80.6 ms | Runs without CUDA and offloads pitch to the CPU. |
| Hybrid · OpenVINO dGPU FP32 | 85.7 | 167.9 | 93.4 ms | All three stages on the discrete GPU. The same card is faster with CUDA. |
| Hybrid · OpenVINO CPU | 86.0† | 167.9 | 328.3 ms | **Interrupted.** A starting point to check processing time on CPU-only machines. |
| Hybrid · ORT CPU + OpenVINO CPU | 86.0† | 167.9 | 396.9 ms | **Interrupted.** Uses ORT for features and pitch, OpenVINO for decoding. |
| Hybrid · ORT CPU | 85.9† | 167.9 | 495.5 ms | **Interrupted.** Runs on CPU without OpenVINO. |
| Hybrid · OpenVINO iGPU FP16 + CPU | 85.9† | 167.9 | 354.1 ms | **Interrupted.** CPU pitch reduces the integrated GPU workload. |
| Hybrid · OpenVINO iGPU FP16 | 85.9† | 167.9 | 390.3 ms | **Interrupted.** Faster than FP32 when using only the integrated GPU. |
| Hybrid · OpenVINO iGPU FP32 + CPU | 86.0† | 167.9 | 556.1 ms | **Interrupted.** Moving pitch to the CPU still leaves little headroom. |
| Hybrid · OpenVINO iGPU FP32 | 86.0† | 167.9 | 592.1 ms | **Interrupted.** Uses the integrated GPU at full precision throughout. |

Mixed paths list **features / pitch / decoder** in that order. CPU means OpenVINO unless marked ORT (ONNX Runtime). GPU + CPU paths run only pitch on the CPU. The dGPU is the discrete GPU and the iGPU is the integrated GPU.

## Test configuration

| Item | Setting |
| --- | --- |
| Engines | Hybrid 1.13.0, VCC Legacy 1.2.0, RVC Official 1.2.0 |
| Hardware | Windows x64, Core i7-12700K, integrated UHD 770, discrete RTX 5090 D v2 |
| Hybrid | ONNX Runtime 1.29.0, OpenVINO 2026.5.1, CUDA Graph for CUDA |
| Model | 48 kHz RVC v2 with F0. Legacy and Official use the PTH, Hybrid uses its ONNX export |
| Audio | Mono 48 kHz, 9,600 samples per block (200 ms), 3 s extra context, 85 ms crossfade |
| Conversion | Speaker 0, zero transpose, index rate 0, passthrough off, layer 12 features, RMVPE |
| Connection | Exclusive local session with one client. Software callbacks every 10 ms. About 32 s of output per path, first 30 aligned seconds scored |

## Scoring

### Voice (out of 100)

Render a fixed full-utterance target from the same input and model. Measure timbre and local spectral shape against that target, and pitch and rhythm against the input. Passing through the input unchanged earns zero for timbre change.

| Factor | Exponent | Measurement |
| --- | ---: | --- |
| Timbre change C | 0.35 | In each second with at least 20 active frames, average the target-minus-input and output-minus-input spectral differences. Concatenate them into vectors g and a. Compare direction and magnitude using `2⟨g,a⟩ / (‖g‖² + ‖a‖²)`. |
| Local spectrum S | 0.30 | Average the cosine similarity of mean-centered output and target spectra across active frames. Flat frames contribute zero. |
| Pitch P | 0.20 | Count active frames voiced in either input or output. Average `max(0, 1 − absolute pitch error in cents / 200)` over these frames, assigning zero if only one is voiced. Zero transpose only. |
| Rhythm R | 0.15 | Pearson correlation of the full input and output RMS envelopes at 10 ms intervals. |

Clamp each factor to [0, 1]. The score is `100 × C^0.35 × S^0.30 × P^0.20 × R^0.15`. Silence, no target timbre change, no jointly voiced frames or too little aligned audio invalidate the score.

### Compute efficiency and real-time delivery

- **Compute efficiency = 100 / T**, where T is the estimated TFLOP per second of audio. One TFLOP earns 100 and half a TFLOP earns 200. A graph can earn the same score on different devices or at different precisions.
- **P95 round trip** is the 95th percentile of completed requests. It excludes startup, input collection, playback buffering and physical audio devices. Divide by 200 ms for P95 RTF.
- Continuous delivery here requires at least 159 completed blocks, P95 within 200 ms, and no underruns, drops or resets. Interrupted runs include timings only for completed requests.

## Notes

- One run per path with one model and two excerpts. Small differences between CUDA presets do not establish an audible ranking. This short test does not establish sustained performance or multi-client capacity.
- The synthetic target can favor engines with similar processing. It cannot establish similarity to an actual target speaker or perceived naturalness. See [Voice Conversion Challenge 2020](https://arxiv.org/abs/2008.12527). The [original VCClient comparison](hybrid-score.en.md) uses another reference.
- For † rows we sent all 155 blocks sequentially, waiting for each reply and retaining history, SOLA and crossfade. Timing and fault counts remain those of the live run.
- Coverage includes 14 named configurations and six OpenVINO GPU combinations. GPU.0 is integrated and GPU.1 discrete on this PC only. See [precision settings](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/policy.py).

### Reproducing the measurements

1. Send 1 s of silence, F2_happy_regular_38 and M1_happy_regular_26 with 0.5 s silence after each, then 3 s more silence. Record main output through the native client and local service without physical capture, playback or LAN. Deduplicate by block number and exclude the first two blocks from timings.
2. Legacy uses RMVPE ONNX with silenceFront enabled and rvcQuality off. Official uses its standard RMVPE. Hybrid uses threshold 0.03, 50% RMS mix, 630 ms pitch analysis and 600 ms decoding. It reads pitch 30 ms earlier in the history.
3. For the target, resample the first 30 s to 16 kHz and pad each end with 1 s of silence. Use HuBERT Base L12, RMVPE 0.03 and FP32 PTH decoding with seed 42 and TF32 disabled. Remove padding after full-utterance inference.
4. Align once by cross-correlating 1 ms RMS envelopes. Normalize to RMS 0.075. Active input frames exceed 1% of peak 10 ms RMS. Use a 40 ms Hann window, 10 ms hop, 2,048-point FFT and 64 Mel bands from 80 Hz to 12 kHz. Floor power at 10⁻¹⁰ before converting to dB and centering each frame. Use Praat autocorrelation over 70–600 Hz for pitch.

### Example commands

Scoring requires NumPy, SciPy, SoundFile and praat-parselmouth. Use a trusted checkpoint with CUDA-enabled Torch for the target and OpenVINO to count graph operations. The last two commands illustrate replay for an interrupted CPU path. Match each replay with the live log for the same path.

```sh
python scoring/voice_reference.py source.wav model.pth pretrain target.wav --device cuda
python scripts/voice_cost.py --pretrain pretrain --onnx model.hybrid.onnx --pth model.pth
python scoring/score_kit.py source.wav target.wav live.wav --aligned-target --telemetry progress.jsonl --mac 59558549632
python scripts/voice_replay.py source.wav model.hybrid.onnx pretrain cpu cpu-replay.wav
python scoring/score_kit.py source.wav target.wav cpu-replay.wav --aligned-target --telemetry cpu-progress.jsonl --mac 59558549632 --replay
```

## Measurements

### Timing and continuity

| Path ID | P50 (ms) | P95 (ms) | P95 RTF | Blocks | Underruns | Auto resets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `cuda-all-d` | 15.12 | 19.67 | 0.098 | 160 | 0 | 0 |
| `cuda-all` | 17.19 | 21.51 | 0.108 | 160 | 0 | 0 |
| `cuda-all-e` | 16.75 | 20.45 | 0.102 | 160 | 0 | 0 |
| `cuda-all-f` | 13.67 | 18.52 | 0.093 | 160 | 0 | 0 |
| `cuda-all-g` | 13.11 | 16.94 | 0.085 | 159 | 0 | 0 |
| `official` | 16.09 | 20.47 | 0.102 | 160 | 0 | 0 |
| `legacy` | 68.15 | 80.23 | 0.401 | 160 | 1 | 0 |
| `cuda-vec` | 28.52 | 34.22 | 0.171 | 159 | 0 | 0 |
| `cuda-f0-rvc` | 126.77 | 137.23 | 0.686 | 159 | 0 | 0 |
| `cuda-vec-f0` | 179.50 | 198.43 | 0.992 | 159 | 1 | 0 |
| `cuda` | 144.58 | 157.11 | 0.786 | 159 | 0 | 0 |
| `cuda-vec-only` | 187.08 | 207.03 | 1.035 | 159 | 1 | 0 |
| `cuda-f0` | 282.84 | 305.38 | 1.527 | 86 | 58 | 15 |
| `mix-v1a-c-v1a` | 75.26 | 80.60 | 0.403 | 159 | 0 | 0 |
| `mix-v1a-v1a-v1a` | 86.43 | 93.35 | 0.467 | 159 | 0 | 0 |
| `cpu` | 303.61 | 328.28 | 1.641 | 79 | 51 | 15 |
| `cpu-compact` | 375.23 | 396.94 | 1.985 | 48 | 44 | 23 |
| `ort` | 482.65 | 495.45 | 2.477 | 27 | 27 | 27 |
| `mix-v0h-c-v0h` | 334.54 | 354.06 | 1.770 | 56 | 55 | 23 |
| `mix-v0h-v0h-v0h` | 372.46 | 390.30 | 1.951 | 48 | 47 | 24 |
| `mix-v0a-c-v0a` | 548.44 | 556.10 | 2.780 | 25 | 24 | 24 |
| `mix-v0a-v0a-v0a` | 586.82 | 592.07 | 2.960 | 23 | 19 | 23 |

### Voice factors

| Path ID | Timbre change | Spectrum | Pitch | Rhythm | Voice |
| --- | ---: | ---: | ---: | ---: | ---: |
| `cuda-all-d` | 86.3 | 87.7 | 78.8 | 90.0 | 85.7 |
| `cuda-all` | 86.4 | 87.7 | 78.7 | 90.0 | 85.7 |
| `cuda-all-e` | 86.4 | 87.7 | 78.8 | 89.9 | 85.7 |
| `cuda-all-f` | 86.3 | 87.7 | 79.0 | 89.9 | 85.7 |
| `cuda-all-g` | 86.5 | 87.7 | 79.1 | 90.0 | 85.8 |
| `official` | 91.3 | 90.0 | 72.1 | 73.4 | 83.9 |
| `legacy` | 90.6 | 88.6 | 67.0 | 85.4 | 84.0 |
| `cuda-vec` | 86.3 | 87.6 | 78.9 | 90.0 | 85.7 |
| `cuda-f0-rvc` | 86.3 | 87.0 | 76.5 | 89.9 | 85.0 |
| `cuda-vec-f0` | 85.6 | 69.1 | 51.7 | 83.1 | 72.3 |
| `cuda` | 86.3 | 87.7 | 79.0 | 89.9 | 85.7 |
| `cuda-vec-only` | 86.0 | 85.3 | 76.0 | 89.7 | 84.2 |
| `cuda-f0`† | 86.8 | 87.8 | 79.0 | 89.9 | 85.9 |
| `mix-v1a-c-v1a` | 86.3 | 87.7 | 79.1 | 89.9 | 85.7 |
| `mix-v1a-v1a-v1a` | 86.3 | 87.7 | 78.9 | 89.9 | 85.7 |
| `cpu`† | 86.9 | 87.8 | 79.3 | 90.0 | 86.0 |
| `cpu-compact`† | 86.9 | 87.8 | 79.3 | 90.0 | 86.0 |
| `ort`† | 86.8 | 87.8 | 78.8 | 90.0 | 85.9 |
| `mix-v0h-c-v0h`† | 87.0 | 87.8 | 78.3 | 90.2 | 85.9 |
| `mix-v0h-v0h-v0h`† | 87.3 | 87.9 | 78.3 | 89.4 | 85.9 |
| `mix-v0a-c-v0a`† | 86.9 | 87.8 | 79.3 | 90.0 | 86.0 |
| `mix-v0a-v0a-v0a`† | 86.9 | 87.8 | 79.3 | 90.0 | 86.0 |

Control scores were 93.4 for the target itself, 0.0 for passthrough, 45.7 after a 3.4 kHz low-pass filter, 25.9 after shifting up three semitones and 78.9 after muting seconds 6–9.

### Cost per active block

| Engine | Features (GMAC) | Pitch (GMAC) | Decoder (GMAC) | MACs per block | T | Compute efficiency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Legacy | 23.363 | 1.150 | 30.326 | 54,838,422,656 | 0.5484 | 182.4 |
| Official | 23.484 | 1.150 | 20.226 | 44,859,952,672 | 0.4486 | 222.9 |
| Hybrid | 23.484 | 2.299 | 33.775 | 59,558,549,632 | 0.5956 | 167.9 |

Count one multiply-accumulate as two FLOP. `T = 2 × MACs per block / 0.2 / 10¹²`. Count major convolution, transposed convolution, matrix products, attention products and GRU operations. Exclude transfers, scheduling, backend-specific graph rewrites, resampling and SOLA. See [why operation counts and speed differ](https://arxiv.org/abs/1807.11164).

For Legacy, Official and Hybrid respectively, 16 kHz feature windows are 52,800 / 52,960 / 52,960 samples and pitch windows are 4,800 / 4,960 / 10,080 samples. Use the same ONNX graphs to estimate front-end cost. Legacy processes 328 feature frames with an output crop of 14,400 samples. Official skips 300 of 331 frames and returns 31. Hybrid decodes 60 frames.

SHA-256 prefixes are `1e212ed26c8b5848` for the source WAV, `758e1b4d7b19765f` for the PTH, `afd14c4406f46ee9` for the ONNX export and `5bcfc6d5a6b43360` for little-endian float32 target PCM. Recordings, models and logs are excluded.


</details>
