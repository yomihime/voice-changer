# Voice Score Kit

[日本語](README.md) · [简体中文](README.zh-CN.md) · English

**How much of your expression survives conversion?** Start with your recording and one conversion of it. Scoring runs locally without Voice Changer, a GPU or a model.

| What you want to check | Mode and score | WAV files |
|---|---|---|
| Pitch and dynamics | Two tracks · Preservation | Original and its conversion |
| Timbre and spectral shape as well | Three tracks · Voice score | Both files plus a [reference conversion](#target) of the same original |

Unchanged audio can earn a perfect preservation score. Compare results within the same mode.

[Scoring rules and reference tests](PROTOCOL.en.md) · [MIT](LICENSE)

## Open the browser app

Copy the entire `scoring` folder or extract the kit ZIP. For the first run, install 64-bit Python 3.12 and run these two commands in the folder containing `ScoreGUI.bat`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On Windows, **double-click [ScoreGUI.bat](ScoreGUI.bat)**. The synthetic example disappears as soon as you select a file.

1. Choose **Two tracks**. Drop the original and its conversion into the matching areas, or click to browse. Each file must be mono 48 kHz WAV, up to 64 MiB. Record at least 33 seconds to leave 30 full seconds after alignment.
2. For **Three tracks**, add a reference. Leave automatic alignment on for recordings. When reusing an unedited `target.wav` from this kit, check **Reference already aligned**.
3. Choose **Analyze**. Use **Stack** to spot gaps and **Overlay** to compare how phrases taper off. Zoom in and move the slider to inspect an interval.
4. Choose **Export HTML** to keep [waveforms and scores](PROTOCOL.en.md#waveforms) in one file. Open it offline in a browser with JavaScript enabled to zoom in again. Reports contain no recordings or models. Check file hashes and any details derived from logs before sharing.

If the browser does not open, copy the full terminal URL including the part after `#` into a browser on this PC. Keep that URL private. The app connects only to `127.0.0.1` and clears temporary copies after each request. Press Ctrl+C in the terminal to stop it.

<details>
<summary>macOS / Linux</summary>

On macOS and Linux, use the commands below. Replace `Score.bat` in later examples with `.venv/bin/python -IB score_kit.py`.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -IB score_web.py
```

</details>

## Start with one recording

| File | How to make it | Required |
|---|---|---|
| `dry.wav` | Record your unmodified voice | Both modes |
| `candidate.wav` | Save the output of the converter being tested on that recording | Both modes |
| `target.wav` | Convert the same recording to the same voice with a fixed high-quality setup | Three tracks only |

### 1. Record dry.wav once

Record speech with pauses and changes in emphasis. Leave about half a second at the start and a few seconds at the end. Aim for at least 33 seconds with plenty of speech in the first 30. Save **mono 48 kHz WAV**, preferably PCM16. An existing recording works too.

### 2. Capture the conversion as candidate.wav

Disable dry passthrough and use speaker 0 with zero pitch shift. Use the exact recording from step 1 instead of repeating the sentence.

- For a file converter, import `dry.wav` and save the output as `candidate.wav`.
- For streaming, route a player's output through a virtual audio cable to the converter's input. Start conversion and recording of the main output, then play `dry.wav` once. Wait for the tail before stopping the recording. Export the main output to WAV and name it `candidate.wav`. Keep dry and monitor mixes out of the recording. Disconnect calls using these devices during testing.
- Save mono 48 kHz. Keep the leading delay and the tail. The kit aligns the tracks and takes 30 seconds. Compare file conversion and streaming separately.

```powershell
.\Score.bat dry.wav candidate.wav --output pair.json
```

In `mode: pair`, **`preservation`** measures pitch contour and dynamics only. Even passthrough can score 100. Identical aligned waveforms trigger a warning. Suspected gaps and abrupt steps are diagnostic only. You can stop here for two-track scoring.

<a id="target"></a>

### 3. Optionally make a reference target.wav

Freeze one conversion of the same dry file to the same destination voice for all candidates. Another sentence by the target speaker or a copy of the candidate cannot serve as a reference.

**Using an existing converter.** Convert the exact same `dry.wav` with your preferred high-quality settings and save the mono 48 kHz result. Run `.\Score.bat dry.wav target.wav candidate.wav` for automatic alignment. No extra dependencies are needed.

**Using this kit.** Supply a trusted 40 or 48 kHz RVC v2 inference checkpoint with F0, named `model.pth`. Create a `pretrain` folder inside the kit and place these two original files there. Reuse matching files if available. The script checks SHA-256 and never downloads weights. Obtain models and weights separately under their respective terms.

The example uses files in the kit folder. Substitute your own checkpoint name and quote paths containing spaces.

```text
scoring/
├── dry.wav
├── candidate.wav
├── model.pth
├── voice_reference.py
└── pretrain/
    ├── hubert_base.pt
    └── rmvpe.pt
```

[hubert_base.pt](https://huggingface.co/lj1995/VoiceConversionWebUI/blob/e6d0c1a17da07c33557852f9dfa2bd44cc75737d/hubert_base.pt) · [rmvpe.pt](https://huggingface.co/lj1995/VoiceConversionWebUI/blob/e6d0c1a17da07c33557852f9dfa2bd44cc75737d/rmvpe.pt)

**To render in the browser**, install the extra dependencies once.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-target.txt
```

Choose **Three tracks**, add the original, then open **Generate from a model** and pick the PTH. If the weights are missing, choose both PT files under **Select weights**. Click **Generate** to attach the aligned reference. Click **Save target.wav** before resetting or closing the page. Replace only the conversion to test another preset.

To render from the command line instead, run these two commands after installation.

```powershell
.\.venv\Scripts\python.exe -IB voice_reference.py dry.wav model.pth pretrain target.wav --device auto
.\Score.bat dry.wav target.wav candidate.wav --aligned-target --output reference.json
```

The renderer processes the first 30 seconds in one FP32 pass and writes mono 48 kHz float WAV. Use the same model, speaker 0, zero pitch shift and no index for the candidate. Use `--aligned-target` only for a sample-aligned reference like this one. The candidate is still aligned automatically. For a 40 kHz model, the renderer removes one second of context at each end at the native rate, then resamples to 48 kHz at a 6:5 ratio.

`auto` selects CUDA if available and CPU otherwise. You can request `--device cpu` or `--device cuda`. GPU rendering requires matching PyTorch and torchaudio builds. Even the same GPU can give slightly different samples on a repeat run. CPU and GPU renders may differ more. **Keep one target.wav and its hash for every comparison group.** Start a new group when changing the dry recording or model. Existing files are never overwritten.

In `mode: reference`, **`voice`** also includes timbre and spectral shape. Compare it separately from the two-track preservation score.

## Export HTML from the command line

Double-click `Score.bat` for a synthetic self-check. For three tracks the argument order is **original → reference → conversion under test**. Omit `--aligned-target` for recorded references.

```powershell
.\Score.bat dry.wav candidate.wav --output pair.html
.\Score.bat dry.wav target.wav candidate.wav --aligned-target --output reference.html
```

## Optional compute counts and real-time logs

Open **Compute & logs (optional)** to enter GMAC per block and the block duration, or add a JSONL stream log. Leave GMAC blank if unknown.

Replace the illustrative 50 GMAC with measured counts. Use the second command only if you have a matching log.

```powershell
.\Score.bat dry.wav target.wav candidate.wav --aligned-target --block-ms 200 --gmac 50 --output test.csv
.\Score.bat dry.wav candidate.wav --telemetry stream.jsonl --mac 50000000000
```

## Reading the result

- `voice` combines colour change (35%), spectral shape (30%), pitch contour (20%) and dynamics (15%) as a weighted geometric mean. Compare only like-for-like runs. A high score cannot guarantee natural sound.
- `diagnostics` covers voicing disagreement, octave errors and high-frequency differences.
- Performance is 100 divided by estimated TFLOP per audio second. Supply MACs per block from a consistent model analysis, or omit them. The example of 50 GMAC per 200 ms gives 200 points. Measure hardware utilization and latency separately.
- Optional `--telemetry` reads native realtime test JSON Lines for post-warmup P50, P95 and P99 block round trips. These exclude device playback. For interrupted runs, use complete replay audio and specify `--replay`.

Choose new output filenames. Keep the source details, model, settings, environment and package versions with the result. Check permissions before sharing audio.

## Optional graph analysis

For static ONNX or OpenVINO IR graphs, optionally install OpenVINO. Pass each graph executed once per block and supply the resulting total mac to --mac. Counts convolutions, grouped and transposed convolutions, matrix products and GRU sequences. Dynamic shapes, caching, audio processing and transfers are outside this estimate.

```
.\.venv\Scripts\python.exe -m pip install openvino
.\.venv\Scripts\python.exe -IB score_mac.py encoder.onnx pitch.onnx decoder.onnx
```
