# Voice Changer · RVC Official integration

## Scope and pinned upstream

The Voice Changer Host routes sessions to Workers. The VCC and RVC Official Workers use the inherited VCClient integration. Official RVC is an inference backend;
it never opens audio devices, handles LAN transport, owns model slots, or
chooses a GPU. The vendored runtime is pinned to
`81eed5e8f68b6bed1789f682fe78cdd324495afc` (2026-08-04). Metadata and local
patch rationale live in `third_party/rvc/UPSTREAM.md`.

The standalone `rvc-official` package runs the pinned inference code in its own
Worker. It shares the model library with VCC and saves its settings separately.
Stop the Host before selecting an installed engine. The standalone Worker
accepts RVC PTH models and requires the three HuBERT files listed in the
[Windows guide](windows-setup.md#offline-launcher).

## Windows Client and LAN sessions

```mermaid
flowchart LR
    Client[Native Client] -->|PCM blocks| Host[Server Host]
    Host -->|session| Worker[VCC or Official Worker]
    Worker --> Model[RVCr2]
    Model --> Factory[RVC backend factory]
    Factory -->|legacy, compatible PTH and DLL| Native[NativeRvcBackend / rvcn]
    Factory -->|legacy, other configurations| Legacy[LegacyRvcBackend]
    Factory -->|official| Official[UpstreamRvcBackend]
    Worker -->|converted PCM and timing| Host
    Host --> Client
```

The Client handles local capture, playback and monitoring. The Host routes
each session to its Worker. Models, indexes and inference dependencies live
on the server. The historical browser UI is not required.

Within VCC, `rvcBackend` is an application setting independent of the model
slot. The default `legacy` selector can use VCClient v3's CPU or DirectML
implementation. The [factory](../server/voice_changer/RVC/backend/factory.py)
checks for an installed DLL and [model compatibility](../server/voice_changer/RVC/backend/native.py)
before choosing the native path. Otherwise it selects the inherited Python
pipeline. The `official` selector invokes the pinned RVC runtime. The standalone
Official package omits rvcn. Hybrid has its own Worker outside this factory.

[Source paths, copyrights and licenses](engine-sources.en.md) ·
[VCClient v3 subset](../third_party/rvcn/UPSTREAM.md) ·
[RVC file map](../third_party/rvc/vendor-manifest.json)

### Server Device

```mermaid
flowchart LR
    Input[SoundDevice input] --> SD[ServerDevice]
    SD -->|mono int16 PCM| Manager[VoiceChangerManager]
    Manager --> Host[VoiceChangerV2]
    Host --> RVC[RVCr2 / selected backend]
    Host -->|one SOLA/crossfade stage| SD
    SD --> Output[Output device]
    SD --> Monitor[Monitor device]
```

`ServerDevice` keeps input/output/monitor ids, gain, sample rate, buffering,
and exclusive-mode behavior. Backends receive only audio arrays and stream
geometry; they never receive device ids.

## Backend boundary

`server/voice_changer/RVC/backend/base.py` defines the narrow contract:

- load/unload/close model resources;
- infer one VCClient chunk with explicit sample rates and overlap geometry;
- update runtime settings;
- rebuild on an explicit GPU change;
- expose backend/model diagnostics.

`RVCr2` owns the existing `RVCSettings`, selects a backend, and delegates. It
does not import HuBERT, RMVPE, FAISS, synthesizers, or CUDA Graph code.

`LegacyRvcBackend` contains the previous `RVCr2` buffer, resample, Pipeline,
Embedder, PitchExtractor, Inferencer, index, and precision-fallback behavior.

`UpstreamRvcBackend` loads `infer/rtrvc.py` from a private package namespace.
It supplies a small config object containing only the selected `torch.device`,
precision, and CUDA Graph result; it does not instantiate upstream's global
`Config` singleton.

## Setting mapping

| VCClient setting | Official realtime mapping |
| --- | --- |
| `tran` | `RVC.change_key` / `f0_up_key` |
| `indexRatio` | `RVC.change_index_rate` / `index_rate` |
| `protect` | unsupported by the pinned Official realtime entry point; rejected and hidden while Official is active |
| `gpu=N` | exact `torch.device("cuda:N")`; invalid ids fail visibly |
| `gpu<0` | `torch.device("cpu")` |
| `dstId` | realtime synthesizer speaker tensor |
| `f0Detector` | `rmvpe`, `fcpe`, or `pm` only |
| formant | fixed to `0` |

When switching to Official from a legacy-only detector (for example
`rmvpe_onnx`), the host selects `rmvpe` and reports that decision in the log.
The UI filters the Official list instead of pretending other detectors work.

## Streaming and sample-rate ownership

```text
Device/client PCM (input SR, int16)
  -> backend input normalization
  -> one input resample to 16 kHz
  -> Official feature/F0/index/synth context
  -> model sample-rate audio
  -> backend output resample to VCClient output SR when required
  -> VoiceChangerV2 SOLA/crossfade and output-size normalization
  -> device/client output
```

Official の音声時刻は、入力の累積サンプル数 `N` と、出力の累積サンプル数
`floor(N * outputSR / inputSR)` で管理します。コールバックごとの長さを丸めて
足し合わせません。入力はグローバルな 10 ms 境界にそろえたフィルター履歴と
10 ms の先読みを使って 16 kHz にリサンプルし、完全な 160 サンプル単位で
上流へ渡します。`block_frame_16k` は今回進める入力と pitch cache の量です。
`skip_head` は extra context、`return_length` は今回の出力と本物の重複区間を
含むモデル窓の長さで、どちらも 10 ms フレーム単位です。モデルと特徴抽出は固定上流に準拠します。

[Official の検索処理](../server/voice_changer/RVC/backend/official_index.py) は
L2 の IVF-Flat で全ベクトルの複製を省き、選ばれた行だけ復元します。
たとえば 768 次元の float32 を 1 万件収めた場合、約 29.3 MiB の配列が不要になります。
インデックス本体と ID を引くためのマップ、検索中の作業領域は別に必要です。
8 件そろった通常のフレームでは上流と同じ順序で重みを計算します。
不足したフレームだけ探索リスト数を最大 8 まで段階的に増やし、共有インデックスの設定は変えません。
距離ゼロなら完全一致した候補だけを均等に使い、一件も見つからなければ元の特徴を残します。

入力単位の設定 overlap/search は、それぞれ `floor(samples * outputSR / inputSR)`
で出力単位に変換します。出力 overlap を `C`、search を `S` とすると、固定遅延は
`D = C + S + outputSR / 50` サンプルです。最後の 20 ms は、リサンプルの先読み
10 ms と、未完成 pitch フレームを待つための 10 ms です。旧実装の 10 ms キューに
旧 PCM を付け足す方式は廃止しました。入力のフィルター先読みをなくせば遅延を
減らせますが、任意のコールバック境界をまたぐ波形の一致は保証できません。

今回の出力位置を `P`、今回の出力サンプル数を `B` とすると、バックエンドは
`[P - D, P + B + C + S - D)` を**今回の推論で生成**します。過去に出力した PCM
を先頭にコピーすることはありません。モデル出力が短い・非有限の場合は失敗とし、
補完で成功扱いにしません。負の入力時刻だけが明示的な開始時の無音です。
VoiceChangerV2 はこの窓に一度だけ SOLA を適用し、`B` サンプルを返します。
最初の応答も要求に対応する長さで、固定 4096 サンプルの捨てブロックはありません。
SOLA の検索オフセット `o` により、混合区間後の実際の位置は `P - D + o`、
`0 <= o <= S` です。これは累積ドリフトとは区別します。

設定 overlap はコールバックの長さによらず推論窓に確保します。短いコールバック
では実際の混合長を `min(C, B)` とし、宿主が前回予測の未使用の重複区間を保持します。
4097/4001 のように長さが変わっても時刻の原点を変更しません。設定 overlap/search、
サンプルレート、`extraConvertSize` が変わるとストリームを再構築し、開始遅延が再発生します。
入力・出力レートは 16000/24000/32000/40000/44100/48000/88200/96000 Hz、
モデルレートは 32000/40000/48000 Hz を受け付けます。入力は mono、1 ブロックは
10 ms 以上です。上流 pitch cache の 1024 フレームを超える窓は明示的に拒否します。
これらの受け付け範囲すべてを実モデルで検証したという意味ではありません。
CPU 上のリサンプル最適化は別途計測して判断します。

### ストリーム再構築と設定の受け付け

`RVCr2.update_settings()` の bool は設定を受け付けたかを表します。
`get_stream_generation()` はそれとは独立した `(hostGeneration, backendGeneration)`
で、モデル再初期化、成功した置換、失敗後の復旧、復旧失敗による停止、
レート・コンテキストの変更を宿主へ通知します。VoiceChangerV2 は設定更新時と
推論直後にこの値を確認し、古い SOLA 履歴を破棄します。失敗した候補設定は
引き続き `False`、選択値は以前のまま、原因は `backendError` に残ります。
復旧も失敗した場合は `ready=false` です。通常の設定拒否と同値更新では、
実際の再構築がなければ音声履歴を消去しません。

Legacy の既存音声アルゴリズムと既定選択は維持します。Legacy の zero-crossfade
に関する既知の問題は今回の Official 修正の対象外です。

## Resource and dependency compatibility

Current Official RVC uses a local Transformers-format HuBERT directory, not
VCClient's historical fairseq `hubert_base.pt`. Supply it with
`--rvc_upstream_hubert`; the default is
`pretrain/rvc-upstream-hubert-base` and must contain `config.json`,
`preprocessor_config.json`, and `pytorch_model.bin`. The existing
`--rmvpe pretrain/rmvpe.pt` resource is reused. Use the files from the model repository
linked by the Official RVC README, revision
`e6d0c1a17da07c33557852f9dfa2bd44cc75737d`.

Startup and model selection only use local files. Supply the complete
directory before selecting Official. The server never downloads or replaces
these files. The legacy `--skip-downloads` flag is accepted for compatibility.
A missing or invalid Official resource leaves
the previously ready backend selected and reports `backendError`.

Windows NVIDIA の現行環境は [Windows セットアップ](windows-setup.md) と
`server/requirements/windows-cuda.lock` を参照してください。Official の WebUI
全体ではなく vendored runtime slice だけをホスト環境で動かすため、上流の
requirements の範囲外でも、実際に使用する import、モデルロード、推論経路を
検証したバージョンを固定しています。

| Dependency | Official upstream | Windows NVIDIA resolution | Reason / boundary |
| --- | --- | --- | --- |
| Python | 3.12 x64 | 3.12.14 | Matches the upstream runtime generation and the available Windows fairseq wheel. |
| torch / torchaudio | 2.7.1 + CUDA 11.8 or 12.8 | 2.11.0 + CUDA 13.0 | Host-wide pair; Torch CUDA execution and both real RVC backends were exercised together. |
| numpy / scipy | NumPy 1.26.x, SciPy 1.x | 2.5.2 / 1.18.1 | Host-wide numerical stack; the imported runtime path passed model inference, while excluded WebUI paths are not claimed compatible. |
| faiss-cpu | 1.13.x | 1.15.0 | Same public index API used by realtime retrieval. |
| transformers | 4.49.x | 5.16.1 | The local `HubertModel.from_pretrained` path was exercised with the pinned assets; unrelated WebUI APIs are excluded. |
| onnxruntime-gpu | 1.18/1.19 by CUDA profile | 1.29.0 | Host and Legacy ONNX support only; the Official first-stage backend is PyTorch-only. |
| librosa | 0.10.x | 1.0.0 | Host/other-model audio utility; not part of the selected Official realtime call path. |
| FastAPI / Uvicorn / Socket.IO | WebUI-specific old ranges | 0.141.1 / 0.52.4 / 5.16.4 | The VCClient compatibility layer provides HTTP, Socket.IO, and static hosting; upstream WebUI and Gradio are not imported. |
| sounddevice | 0.5.x | 0.5.6 | VCClient Server Device only; Official receives PCM arrays, never device ids. |
| praat-parselmouth / torchfcpe | 0.4.5+ / 0.0.4+ | 0.4.7 / 0.0.4 | Used for the Official `pm` and `fcpe` options. |

The upstream WebUI requirements are intentionally not installed wholesale.
Gradio, upstream FastAPI pins, sounddevice, and application packages are not
part of the inference adapter.

## Changes relative to the pinned runtime

| Current delta | Decision | Behavior |
| --- | --- | --- |
| Package-relative imports and package `__init__.py` files | Keep as required embedding adaptation | Vendor boundary; avoids `sys.path`, `os.chdir`, and generic `infer`/`tools` collisions. |
| Explicit HuBERT and RMVPE resource paths | Keep as required embedding adaptation | Adapter supplies host-owned paths; no process working-directory dependency. |
| Constructor failures re-raised | Keep as required error adaptation | Adapter translates initialization failures into typed backend errors. |
| Realtime speaker id instead of upstream's fixed speaker zero | Keep as required model-slot adaptation | VCClient already exposes `dstId`; validate the checkpoint range before inference. |
| Per-device CUDA Graph enablement, teardown, and replay fallback | Keep provisionally as host lifecycle adaptation | Verify device switching, resource release, and graph replay when updating the runtime. |
| Realtime `protect` feature blending added to `infer/rtrvc.py` | Removed | Official rejects the setting and the UI hides the Legacy-only control. |
| FAISS retrieval | Host adapter | Read matched IVF-Flat rows on demand. Retry incomplete rows locally without changing the shared index. |
| Adapter silence short-circuit and `sqrt(volume)` output shaping | Removed | Official always advances upstream inference and keeps only PCM unit conversion. |
| Adapter-owned window and resampling geometry | Adapter boundary | A frame accumulator and output queue bridge arbitrary host chunks to upstream's fixed 10 ms contract. |

The runtime resource contract is intentionally small:

- vendored `infer/`, `configs/`, `i18n/`, `tools/`, upstream license, and pin metadata;
- a Transformers HuBERT directory containing `config.json`,
  `preprocessor_config.json`, and `pytorch_model.bin`;
- `rmvpe.pt` when RMVPE is selected, and installed FCPE/Parselmouth packages
  for their corresponding detectors;
- the selected `.pth` checkpoint and optional `.index` from the VCClient model
  slot;
- one explicit CPU or `cuda:N` device selected by VCClient.

Missing Official-only resources must make Official unavailable without
preventing Legacy startup. Resources are prepared on demand.

## Errors and fallback

Backend exceptions distinguish configuration, model, index, device, inference,
and CUDA Graph failures. Full tracebacks remain in server logs; `backendError`
in server info carries the human-readable initialization error. Selecting
Official never silently falls back to Legacy. Backend and GPU changes are
transactional: the previous model is released under the lifecycle lock to avoid
double VRAM allocation, and a candidate must load and warm before the new
setting becomes visible. On failure the previous backend is rebuilt, the
requested setting is not persisted, and `backendError` describes the failed
request. Model inference, backend/device replacement, sampling-rate changes, and outer
SOLA/crossfade state reset share lifecycle locks so an in-flight block cannot
observe partially released resources.

## Validation boundaries and current limitations

Unit tests cover the boundary, selector, config mapping, device selection, and
checkpoint metadata without requiring a GPU or large model fixture. Verify
GPU inference, retrieval and audio quality separately with your own model.

Shape-specific CUDA Graph capture occurs on the first matching live block.
Shared HuBERT/RMVPE reuse across different `RVCr2` instances is not yet enabled;
device correctness is prioritized over cross-model load speed.

## Runtime diagnostics and A/B measurement

Run the dependency, native-library, CUDA-device, vendor, and asset checks before
starting a real model test:

```powershell
python server/tools/check_rvc_runtime.py --gpu 0 --strict
```

The probe imports native packages in isolated child processes using VCClient's
NumPy-then-Torch application order, and separately reports whether a direct
Torch import is fragile. It reports an OpenMP/DLL crash or import timeout
without applying unsafe environment-variable workarounds to the server process.

For a direct Official-backend smoke test before starting the server, use the
read-only model/index paths with `server/tools/smoke_rvc_official.py`. The tool
writes output only when `--output` is supplied and reports load/warmup time,
per-block latency, CUDA memory, and per-owner CUDA Graph capture statistics.

On a VCC instance exposing the compatibility REST API, select an RVC slot
and compare the two selectors. Check the active backend before interpreting
`legacy` results. This measures the REST path, excluding audio devices.

```powershell
python server/tools/benchmark_rvc_backends.py `
  --url http://127.0.0.1:18888 `
  --wav server/test.wav `
  --backends legacy official `
  --warmup 20 --requests 200 `
  --output-dir test_output `
  --json test_output/report.json
```

The tool restores the previously selected backend. It records REST round-trip
Mean/P50/P95, backend-local Mean/P50/P95, output length, VCClient performance,
selected device, and process-level CUDA allocated/reserved/peak memory. CUDA
memory values are process-wide readings for the selected device, not exclusive
ownership accounting for one backend. Backend metrics are reset after the
requested warmup calls, so their percentiles cover the same measured request
window as the REST statistics. The WAV sample rate must match VCClient's current
input sample rate.

## 実行時メトリクスと長時間検証

`inferenceCount` は推論の試行回数であり、成功を意味しない。`inferenceSuccessCount` と `inferenceFailureCount` の合計が試行回数になり、入力サンプルは `inferenceInputSamples`、Official が生成したコンテキストを含む出力は `inferenceOutputSamples` に記録される。実際にホストから返したサンプルは `hostRuntimeInfo.outputSamples`、失敗時の短いフォールバックは `fallbackSamples` として分離する。

`serverDeviceRuntimeInfo` は PortAudio のストリーム状態、入力コールバック、推論済みブロック、出力書き込み、コールバック例外、underflow/overflow/unknown status、キュー破棄、メインループ例外を別々に報告する。`active` は開始要求 (`serverAudioStated`) と独立した実ストリーム状態である。未取得の項目は 0 で埋めず unknown として扱う。

`server/tools/soak_rvc_runtime.py` は成功推論とホスト出力の継続進行、epoch/generation の不変性、失敗・例外・状態イベント、HTTP 応答と出力長の整合を検査する。報告の `errors` は人間向けメッセージ、`errorTypes` は `runtime`、`stalled`、`counter_reset`、`device_callback`、`http`、`output_length`、`unknown_metric` などの診断分類である。
