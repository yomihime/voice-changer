# Hybrid の次の改善候補

次の最適化に着手する前に、位相の累積誤差と index 利用時の転送を再確認する。以下の比較は実装を選ぶための資料で、出荷設定には反映していない。

## 位相の累積精度と GPU 内での処理

RVC v2 の発振器では、小さな加算誤差が積み重なると波形の位相がずれる。重みが一致していても出力の差は大きくなりうる。比較用の ONNX グラフでは `/dec/m_source/l_sin_gen/` の 2 個の `CumSum`（長さ 60 と 28,800）の前後だけで FP32 → FP64 → FP32 と変換した。重みと畳み込みの設定は各行で共通。

| ONNX Runtime の復号経路 | FP32 累積の SNR | FP64 累積の SNR | 復号時間の中央値（FP32 → FP64） | 95 パーセンタイル |
| --- | ---: | ---: | ---: | ---: |
| CPU | 12.03 dB | 75.98 dB | 未計測 | 未計測 |
| CUDA、TF32 無効 | 58.81 dB | 86.81 dB | 17.99 → 18.29 ms | 22.41 → 21.58 ms |
| CUDA、TF32 有効 | 56.31 dB | 59.77 dB | 17.33 → 17.80 ms | 20.59 → 22.07 ms |

**比較条件**　RTX 5090 D v2、ONNX Runtime 1.29.0、PyTorch 2.11.0+cu130。RVC v2 で 1 モデル・1 素材、48 kHz、8 秒を 200 ms × 40 ブロックで処理。追加推論 3 秒、クロスフェード 85 ms、index 混合率 0.5。CPU と CUDA は別の試行で、それぞれ同じデバイスの PyTorch FP32（TF32 無効）を基準にした。各試行内で特徴量、音高、話者、検索結果、ノイズ、励振と初期位相を揃えた。

**指標**　SOLA 前の 600 ms の復号窓を重複も含めて連結し、基準波形 x と比較波形 y から `20 log10(‖x‖₂ / ‖x−y‖₂)` を求めた。値は数値の一致度を表す。最終音声の雑音量や聴感上の改善は未評価。時間は CUDA Graph を使わず、最後の窓の入出力を GPU に固定し、同期を含めて測定した。各条件で 10 回のウォームアップ後に順序を交互に変え、100 回ずつ測定。単発の比較であり、実際の配信遅延や小さな速度差の再現性は未確認。

**転送**　TF32 無効時の実行記録では、累積和 2 個と追加した Cast 4 個はいずれも CUDA 上で実行された。CPU に割り当てられた演算の実行回数は両方とも 470 回で、明示的な Memcpy ノードの追加は観測されなかった。[ORT の CUDA 実装](https://github.com/microsoft/onnxruntime/blob/main/onnxruntime/core/providers/cuda/math/cumsum.cc)が CPU 上で読む軸は、このモデルでは定数 1。波形全体を CPU に戻す必要はない。PCIe の実転送量は未計測。

**次の確認項目**

1. CPU と CUDA の高精度設定を優先し、長い有声音や複数のモデルで 2 箇所の寄与を個別に測る。CPU の処理時間、CUDA Graph の成立、同時接続時の遅延、SOLA 後の波形を確認する。
2. [現行の index 検索](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/engine.py)は混合率が正のときに特徴量と音高の GPU 常駐経路を使わず、NumPy と FAISS を経由する。混合率 0 と 0.5 でホスト・デバイス間の転送量、回数、同期待ちを分けて測る。検索結果と無声区間の保護を維持できるかも確認する。

## 音質を維持したまま待ち時間を減らす

現状は長い文脈と発音の安定を優先する。音高は短い区間で更新し、履歴から時刻を合わせる。内容特徴量の抽出と復号の区間は維持する。

| 内容特徴量 / 復号 | ブロック中央値 | 95 パーセンタイル | 音声スコア差 | 推定演算量の削減 |
| --- | ---: | ---: | ---: | ---: |
| 3310 / 600 ms（基準） | 11.97 ms | 15.12 ms | — | — |
| 1830 / 600 ms | 11.52 ms | 14.53 ms | +0.15 | 17.9% |
| 1030 / 400 ms | 11.06 ms | 14.10 ms | −1.29 | 46.3% |
| 630 / 360 ms | 10.85 ms | 14.25 ms | −1.98 | 54.8% |

Hybrid 1.13 系の音高補正を含む比較用実装、RTX 5090 D V2、CUDA バランス、200 ms 単位のストリーム再生。2 素材ごとの集計値を平均した。過去の特徴量と出力波形を再利用しても、区間を短くすると境界の発音が変わりうる。1830 ms でも対数メル差は約 3 dB。演算量から実時間の短縮は予測できない。

次は同期と転送の待ち時間を計測し、出力が変わらない演算から再利用する。区間の短縮は子音、高音、無音の境界での差と同時接続時の遅延を再確認してから判断する。モデルや設定を切り替えたら、ストリームごとの履歴を破棄する。

## モデル変換と元ファイルの保存

[model_converter](../../server/model_converter/) は単体で使用できる Python パッケージ。Server がスロットと原本を管理する。RVC の書き出し、検証、ストリーム用入力の追加、静的量子化を分離した。INT8 の較正音声からの特徴量抽出は既存の Server アダプターを使用する。

- Hybrid は自身のパッケージ内の変換コードを別プロセスで実行する。変換には PyTorch、NumPy、ONNX が必要。現行ランチャーは開発用環境か登録済みの Legacy / Official の Python を利用する。専用環境のインストールは未対応。
- 元の PTH と任意の index は保持する。標準の FP32 ONNX は推論用の派生ファイル。変換に失敗しても元のスロットや設定は変更しない。元の PTH があればそのまま返す。
- ONNX だけから元の PTH を復元できるとは限らない。[エクスポート時](../../server/model_converter/rvc/export.py)に重み正規化を展開し、学習専用の層を除外する。同じ構造・設定が既知の場合に限り推論互換の PTH を再構成できる可能性がある。元ファイルの復元とは区別する。
- 検証した RVC v2 の 1 モデルでは、正規化の展開後の 353 個の推論用テンソルは FP32 ONNX と完全に一致した。元の設定とパラメーター名がある場合は推論用の重みを再構成できた。第三者の ONNX や量子化済みモデルへの一般化は未確認。
- [Beatrice V2](../../server/model_converter/beatrice/network.py) の 128 次元の音素表現、話者別の符号帳、波形生成器には、RVC v2 の 768 次元の特徴量や index から直接復元できる対応関係がない。逆方向でも RVC の生成器の重みは得られない。両形式のスロット管理を共通化し、変換や再学習を介さず各モデルを専用の経路で実行する。

## モデルと実行環境を分ける

Beatrice は音声の処理手順を、ROCm は演算の実行先を増やす。最初は Beatrice と CPU、RVC と ROCm の組み合わせを別々に検証する。両方に合格しても Beatrice と ROCm の組み合わせには個別の検証が必要になる。

### Beatrice V2

[試作用エクスポーター](../../server/model_converter/beatrice/export.py) は `2.0.0-rc.0` の 5 個の重みファイルを読み、話者とブロック長ごとに 1 個の ONNX を作る。160 ms で約 48.2 MiB。モデル一式は保持し、必要な組み合わせだけ生成する。これは Beatrice の計算グラフであり、RVC スロットの検証には通さない。Hybrid 1.15.0-rc.3 から、専用セッションで元の ZIP または対応する単体 ONNX を選べる。

| 160 ms、移調なし | 中央値 | 95 パーセンタイル | 平均 RTF | 波形 SNR | 相対スペクトル誤差 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Beatrice-open、PyTorch CPU | 32.82 ms | 38.45 ms | 0.206 | 基準 | 基準 |
| ONNX Runtime CPU | 20.44 ms | 23.14 ms | 0.128 | 76.32 dB | 約 0.007% |
| ONNX Runtime CUDA、TF32 無効 | 26.48 ms | 30.93 ms | 0.165 | 77.60 dB | 約 0.006% |
| ONNX Runtime CUDA、TF32 有効 | 25.44 ms | 31.67 ms | 0.161 | 6.83 dB | 4.20% |
| OpenVINO CPU、FP32 指定 | 12.43 ms | 15.47 ms | 0.081 | 12.91 dB | 3.07% |

Core i7-12700K、RTX 5090 D v2、PyTorch 2.11.0（2 スレッド）、ONNX Runtime 1.29.0 と OpenVINO 2026.5.1（CPU は各 4 スレッド）。同じ 32 秒の 48 kHz モノラル音声を 200 ブロックに分けた。6 回の準備実行後に履歴を初期化し、再サンプリング、240 ms の履歴、10 ms の重ね合わせを含む処理時間を測定した。RTF は平均処理時間をブロック長で割った値。先読み 60 ms、入出力機器、通信、初期化時間は含まない。

比較対象は [Beatrice-open](../../server/voice_changer/Beatrice/open_stream.py) の最終 PCM16。公式 DLL との比較や聴感評価は行っていない。SNR は上記の式、スペクトル誤差は振幅スペクトル差の L2 ノルムを基準の L2 ノルムで割った値（Hann 窓 2,048、ホップ 480、0～12 kHz）。試した 80 / 160 / 200 ms、別話者の 160 ms と +3 半音の 160 ms で、ORT CPU と CUDA（TF32 無効）は 73.9～78.3 dB。TF32 有効時には約 9 秒後から発振位相にずれが見られた。OpenVINO CPU の原因は下記の切り分けを参照。分割前のグラフでは UHD 770 でコンパイル時に次元エラーとなった。分割後の結果は下記を参照。

**再利用できる部分**　[Hybrid のセッション生成とデバイス確認](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/runtime.py)を共有した。整数の音高の反射パディングをスライスと結合で表し、160 ms の CUDA で全 1,768 ノードの割り当てを確認。実行記録上、グラフ内の明示的な Memcpy は消えた。入出力の転送は残る。新しいプロセスで CUDA の最初の呼び出しが約 15.5 秒かかったため、接続前の準備実行が必要。

#### Hybrid 実装と波形差の切り分け

[Worker](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/beatrice.py) は履歴 240 ms、先読み 60 ms、重ね合わせ 10 ms を維持する。ZIP からロードし、PyTorch のない環境で同じ 32 秒を変換した。160 ms のブロック処理の中央値 / p95 は ONNX CPU で 22.58 / 27.07 ms、CUDA FP32 で 30.89 / 39.20 ms。PyTorch 版に対する PCM16 の SNR はそれぞれ 76.31 / 77.59 dB。起動・通信・音声デバイスの遅延は含まない。CUDA の初回準備には約 16 秒かかった。

次の表は **ZIP 用テンプレートの ONNX CPU 出力** を基準とする。上の単体 ONNX とはグラフの定数畳み込みと比較対象が異なる。話者 0、移調なし、160 ms × 200 ブロック。時刻・音高の中間出力を取得する診断用グラフで計測した。各行の処理時間は初回を含む中央値。分割した CUDA セッション間はホストメモリ経由。

| 実行先 | 高精度で実行する部分 | 中央値 | SNR | 最大の次ブロック位相差（周期） |
| --- | --- | ---: | ---: | ---: |
| OpenVINO CPU | なし | 13.28 ms | 12.91 dB | 0.02287 |
| OpenVINO CPU | 発振位相のみ ORT CPU | 14.30 ms | 91.35 dB | 0 |
| OpenVINO CPU | 音高と発振位相を ORT CPU | 17.08 ms | 91.27 dB | 0 |
| CUDA TF32 | なし | 30.89 ms | 3.23 dB | 0.45853 |
| CUDA TF32 | 発振位相のみ CUDA FP32 経路 | 31.94 ms | 3.23 dB | 0.45853 |
| CUDA TF32 | 音高と発振位相を CUDA FP32 経路 | 31.90 ms | 38.97 dB | 0.00000224 |

- OpenVINO CPU の音高ビンは全窓で一致した。読込時に FP64 だった位相用の ReduceSum 2 個と CumSum がコンパイル後の実行グラフでは f32 になった。位相計算だけを ORT に残すとずれが消えた。この結果に基づき、製品では位相を NumPy で計算する。
- TF32 では窓全体で 13 個、実際に位相を進める 3,200 フレーム中 7 個の音高ビンが変化した。最初はブロック 56（0 起算、8.96 秒）。離散的な音高の選択が変わると次の区間にも位相差が残る。音高を FP32 に戻しても他の演算の誤差が残り、今回の機材で速度面の利点も小さい。通常の CUDA は TF32 無効を維持する。
- ORT を併用する分割と TF32 は診断専用。別モデル、長時間運転、聴感、公式 DLL との比較は別途確認する。

#### OpenVINO CPU と UHD 770

1.15.0-rc.4 の [OpenVINO CPU](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/beatrice_ov.py) は、音高の選択と波形生成を別のネットワークに分ける。448 個の音高ビンから FP32 の位相増分を引き、FP64 で積算する。次のブロックには履歴と先読みを除いた区間だけを引き継ぐ。3 種のブロック長でランダムな音高を 100 ブロックずつ入力し、元の ONNX CPU の位相系列と次の位相の完全一致を確認した。

同じ 32 秒の素材、話者 0、160 ms × 200 ブロック。準備時間はセッション作成と無音 1 ブロックを含み、モデルの展開は含まない。SNR は ONNX CPU の PCM16 を基準とする。GPU のみ実行プロファイルを取得した。

| 実行先 | 初回準備 | 中央値 | p95 | 平均 RTF | SNR |
| --- | ---: | ---: | ---: | ---: | ---: |
| ONNX CPU | 0.94 秒 | 17.56 ms | 19.81 ms | 0.111 | 基準 |
| OpenVINO CPU | 1.98 秒 | 10.74 ms | 13.37 ms | 0.069 | 91.35 dB |
| OpenVINO UHD 770（計測有効） | 24.39 秒 | 34.37 ms | 37.31 ms | 0.216 | 91.09 dB |

両ネットワークの実行先は UHD 770（GPU.0）。最終ブロックの記録では音高側 143 件、波形側 709 件のうち ShapeOf 1 件が CPU 実行。位相、リサンプリングとクロスフェードも CPU に残る。プロファイルなしの別実行では中央値 29.29 ms、p95 31.31 ms。80 / 200 ms の GPU 平均 RTF はそれぞれ 0.395 / 0.172。ZIP、単体 ONNX、別話者でも試し、基準との差は各試行の最大で PCM16 の 1 段階。GPU は起動費用が大きく、この機材の CPU より遅い。1.15.0-rc.5 では OpenVINO CPU を既定とし、GPU は手動選択とした。

OpenVINO GPU は 3 段階すべてに許可があり、FP32 が利用可能なデバイスだけを列挙する。CUDA の番号とは独立して扱う。たとえば GPU.0 は `mix-v0a-v0a-v0a`。音高と波形生成でそれぞれ実行先を確認し、準備に失敗した場合は元のセッションを維持する。Worker 内に直近のコンパイル結果を保持し、再利用時にはデバイスと各グラフのハッシュを照合する。

リポジトリのルートから、展開済みのモデルと手元の素材を指定する。下記の比較は一時ファイルを使い、モデルと音声を書き換えない。

```powershell
.venv/Scripts/python.exe -B -m server.model_converter.beatrice.export MODEL_DIR voice.onnx --speaker 0 --block-ms 160
.venv/Scripts/python.exe -I -B scripts/benchmark_beatrice.py MODEL_DIR input.wav --devices cpu cuda tf32
# ONNX Runtime と、実行対象の OpenVINO / CUDA がある環境で実行
python -I -B scripts/diagnose_beatrice.py MODEL_DIR input.wav --modes ov tf32
# GPU.0 は手元の OpenVINO デバイス ID に合わせる
python -I -B scripts/diagnose_beatrice.py MODEL_DIR input.wav --ov-device GPU.0 --block-ms 160
```

### AMD GPU（試験提供）

Server が許可したときだけ Worker が [MIGraphX とデバイスを検出](https://github.com/yomihime/voice-changer-hybrid/blob/2b3b6dd670cd4fcae7ee6ad168d1feee98e74395/rocm.py)する。先頭の対応 GPU を選び、専用セッションに割り当てる。プラグインの登録とデバイスの選択は独立して行う。段ごとの `stageOptions` で `r` を提示し、`mix-r-o-o` は内容特徴量だけを ROCm、残りを ORT CPU で実行する。`mix-r-r-r` は全段を指定する。変換の初期化時に各対象段の割り当てを検証し、全演算が CPU に回った場合は失敗として扱う。実機での検証は未実施。NPU と同様、検出だけで正式対応とはしない。

[ONNX Runtime 1.23 で従来の ROCm EP が削除された](https://onnxruntime.ai/docs/execution-providers/ROCm-ExecutionProvider.html)ため、RVC の ONNX モデルは [MIGraphX](https://rocm.docs.amd.com/projects/ai-ecosystem/en/latest/inference/onnxruntime.html) を第一候補とする。[Windows 版 PyTorch の対応表](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/compatibility/compatibilityrad/windows/windows_compatibility.html)だけでは ONNX モデルの実行可否は判断できない。

1. **実機と環境。** 対応する Linux と Radeon の組み合わせで、まず単独の Worker を検証する。専用の依存環境を使い、既存の Windows 用 CUDA 環境を変更しない。配布前にプラットフォーム判定と起動処理を分け、Windows クライアントから LAN 接続も確認する。
2. **演算の配置。** [実行環境](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/runtime.py)の処理を実機で確認する。固定長・FP32 で内容特徴量、音高、復号を個別に確認し、実際の演算の配置と CPU への転送を記録する。今後はモデルごとに利用できる処理を事前に判定する。未対応の組み合わせで暗黙に全処理を CPU へ移さない。
3. **判定。** 各経路で初回コンパイルと定常時の遅延を分け、同じモデル・入力・設定で CPU 基準と音声を比較する。単独と同時接続で 30 分以上、処理時間の 95・99 パーセンタイル、期限超過、音切れ、メモリ増加を確認する。FP16 やキャッシュの再利用はその後に評価する。

### Intel NPU

Intel NPU は Hybrid の OpenVINO 経路で試験提供する。実機での安定性と消費電力は未確認。検出、コンパイル、リアルタイム動作を別々に確認する。
