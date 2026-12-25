# Voice Score Kit · Protocol 2

[Usage](README.en.md) · [日本語](PROTOCOL.md) · [简体中文](PROTOCOL.zh-CN.md) · English

## Read the mode first

- `pair` takes dry and candidate tracks. Normalize the existing 20:15 weights for pitch and dynamics to get `preservation = 100 × P^(4/7) × R^(3/7)`, using the clipped 0–1 factors below. It omits colour, shape and the full voice score.
- `reference` adds a fixed target and uses all four factors below. Keep the two scores separate. [Renderer](voice_reference.py) · [Sources](reference_rvc/NOTICE.md)

After alignment and normalization, pair diagnostics flag runs of at least 30 ms where the dry voice is active and output RMS drops below 5% of dry RMS. They count 10 ms windows where the absolute sample step exceeds the corresponding dry step by more than 0.25. Timbre changes or noise suppression can trigger these flags. They cannot establish audible clicks. Neither these flags nor high-band changes affect the score. Exact matches set `identicalAfterAlignment`.

## Freeze the three-track comparison

Use the same dry recording, words and destination voice. Pick the target conversion before comparing candidates and keep it fixed. Save the dry and target SHA-256 values, pitch shift, speaker, index, block size, history, fade and environment. For multiple clips, score each separately and average their scores equally.

This measures relative timbre change and preservation of expression. It cannot establish speaker identity, naturalness or listener preference. Use zero pitch shift because the contour factor penalizes deliberate transposition too.

## Voice score

[Preprocessing](score_hybrid.py) uses mono 48 kHz. Take 1 ms RMS envelopes of the first 30 seconds of dry input and each recording, raise them to 0.65, subtract their means and find the peak cross-correlation. Take 30 seconds without time warping and normalize to 0.075 RMS. With `--aligned-target`, only the target starts directly at sample zero.

Use a 40 ms window, 10 ms hop and 2048-point FFT. Sum power in 64 triangular filters spaced on log(f + 700) from 80 Hz to 12 kHz. Convert to dB and remove the band mean per frame. Estimate pitch with Praat autocorrelation over 70–600 Hz. A frame is active if dry 10 ms RMS exceeds 1% of its maximum.

```text
C = 2 ⟨T − S, Y − S⟩ / (‖T − S‖² + ‖Y − S‖²)
H = mean(cosine(t, y))
P = Σ max(0, 1 − |1200 log₂(f_out / f_in)| / 200) / N
R = Pearson(RMS_in, RMS_out)
voice = 100 × C^0.35 × H^0.30 × P^0.20 × R^0.15
```

- **Colour C** compares the direction and magnitude of timbre change. Average dry S, target T and candidate Y spectra over active frames in each second. Concatenate only seconds with at least 20 active frames.
- **Shape H** averages target t and candidate y spectral cosine similarity over active frames. Silent candidate frames contribute zero.
- **Contour P** counts N active frames with pitch in at least one of the dry and candidate tracks. Only jointly voiced frames contribute to the numerator. Errors of 200 cents or more earn zero.
- **Rhythm R** correlates RMS envelopes across the entire 30 seconds, including silence.

[The implementation](score_voice.py) clips each factor to 0–1 before combining them. Displayed factors are multiplied by 100. A target with no timbre change or tracks with no jointly voiced frames cannot be scored. [Diagnostics](score_continuity.py) carry no weight. Running the legacy `score_hybrid.py` CLI gives protocol 1 results on a different scale.

<a id="waveforms"></a>

## Reading the waveform display

The plot shows the same 30 seconds used for scoring. Each track is scaled as a whole, preserving changes in emphasis within a phrase.

The HTML stores 3,000 min/max pairs per track. Each pair spans 10 ms (480 samples). Look for missing onsets or early fades. The plot cannot tell you the original level difference, device latency or sample-level phase.

Before comparing reports, check that `mode` and `sourceSha256` match under **Score data and hashes**. For three tracks, also compare `targetSha256` and `alignedTarget`.

## Compute and response time

```text
T = 2 × MAC / (block_ms / 1000) / 10¹²
performance = 100 / T
50 GMAC / 200 ms → T = 0.5 → 200
```

[Operation counts](score_mac.py) cover core multiply-accumulates per block. T is theoretical TFLOP per second of audio. Precision and transfers are excluded. The score predicts neither latency nor GPU utilization. Omit it when MACs are unknown.

With telemetry, skip the first two blocks and keep the last positive round-trip time per block number. Require one route, original pitch, speaker 0, no passthrough, complete numbering and matching recorded output. `continuous` requires at least 31.8 seconds, P95 within one block and zero drops, main output underruns or resets. Round trips exclude device playback latency.

## Reproduction check

Run inside a Python 3.12 virtual environment.

```sh
python -m pip install -r requirements-reference.txt
python -IB test_protocol.py
```

The synthetic check should score 98.7457 ±0.02. It also checks all four factors and compute normalization. Change the protocol number when modifying the formula, preprocessing or weights. Report different protocols separately.
