# Similarity to the original VCClient

[日本語](hybrid-score.md) · [简体中文](hybrid-score.zh-CN.md) · English

| Path | Similarity | Real-time headroom | Interpretation |
| --- | ---: | ---: | --- |
| Hybrid 1.13.0 · CUDA A | 72.1 | 89.2 | Pitch changes follow the input more closely, increasing the difference from the original output. |

This measures how closely Hybrid reproduces VCClient 2.1.4-alpha. For device selection, see the [engine comparison](voice-score.en.md). The two pages use different references and formulas. Similarity does not measure naturalness or speaker identity.

## Conditions

One CUDA A main-output recording from the [same workload](voice-score.en.md). Windows x64, RTX 5090 D v2, driver 621.47, 48 kHz mono, 200 ms blocks, 3 s context and 85 ms crossfade. The original used HuBERT Base L12, RMVPE and square-root gain. The first of three original recordings is the reference. Two repeats estimate its variability.

## Scoring

Align once by cross-correlating 1 ms RMS envelopes. Normalize each recording to 0.075 RMS. Compare the first 30 seconds, using active frames where the reference 10 ms RMS exceeds 1% of its peak. Use 64 Mel bands with a floor 70 dB below the reference peak and Praat autocorrelation over 70–600 Hz.

Sum `weight × clamp(1 − (E − B) / D, 0, 1)` across the rows. Headroom is `100 × max(0, 1 − P95 round trip / 200 ms)`, or zero on drops, underruns or resets.

## Measurements

| Error | Weight | Original variation B | Hybrid error E | Range D |
| --- | ---: | ---: | ---: | ---: |
| Mean absolute log-Mel difference | 40 | 2.649 dB | 5.361 dB | 12 dB |
| Median pitch error on jointly voiced frames (cents) | 25 | 7.743 | 72.413 | 100 |
| 1 − RMS envelope correlation | 20 | 0.0210 | 0.0636 | 0.50 |
| Voicing disagreement (percentage points) | 15 | 6.265 | 9.639 | 50 |

160 blocks, no drops, underruns or resets. Round trip was 17.19 ms at P50 and 21.51 ms at P95.

```sh
python scoring/score_hybrid.py source.wav reference.wav repeat1.wav repeat2.wav candidate.wav progress.jsonl
```
