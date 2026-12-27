# Voice Score Kit

日本語 · [简体中文](README.zh-CN.md) · [English](README.en.md)

**同じひと言、変換したあとも抑揚は残っているかな。** まずは原音と変換結果を 1 本ずつ用意してみてください。採点はこの PC だけで完結します。変声アプリや GPU、モデルは不要です。

| 知りたいこと | 選ぶモード | 読み込む WAV |
|---|---|---|
| 話し方がどれだけ残ったか | 2 本で比較 · 保持スコア | 原音と、その変換結果 |
| 目指す音色にも近づいたか | 3 本で比較 · 音声スコア | 上の 2 本と、同じ原音から作った[お手本](#target) |

保持スコアは原音をそのまま通しても満点になり得ます。2 種類の点数は別々に比べてください。

[採点のしくみと再現用テスト](PROTOCOL.md) · [MIT](LICENSE)

## ブラウザーで始める

`scoring` フォルダーを丸ごとコピーするか、キットの ZIP を展開します。初回は 64 ビット版 Python 3.12 を用意し、`ScoreGUI.bat` のあるフォルダーで次の 2 行を実行します。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Windows では **[ScoreGUI.bat](ScoreGUI.bat) をダブルクリック**。最初に表示されるのは合成サンプルです。音声を選ぶと自分の比較に切り替わります。

1. 「2 本で比較」で原音と変換結果をそれぞれの枠にドロップします。クリックでも選べます。48 kHz モノラル WAV、各 64 MiB まで。位置合わせのあとに 30 秒残るよう、録音は 33 秒以上がおすすめです。
2. 「3 本で比較」ではお手本も選びます。録音したお手本は自動で位置を合わせます。キットで作った `target.wav` をそのまま読み直すときは「お手本は原音と整列済み」にチェックします。
3. 「採点する」を押します。「上下」で声の途切れを探し、「重ねる」で語尾の強弱を見比べてみてください。拡大するとスライダーで移動できます。
4. 「HTML を保存」で[波形とスコア](PROTOCOL.md#waveforms)を 1 ファイルに。JavaScript が有効なブラウザーなら、オフラインでも拡大できます。音声やモデルは含みません。共有前にハッシュや実行ログ由来の情報を確認してください。

ブラウザーが開かないときは、起動画面の URL を `#` 以降も含めてこの PC で開きます。URL は共有しないでください。通信先は `127.0.0.1` のみ。一時ファイルは処理ごとに削除します。終了時は起動画面で Ctrl+C を押します。

<details>
<summary>macOS / Linux</summary>

macOS / Linux では以下を実行します。以降の `Score.bat` は `.venv/bin/python -IB score_kit.py` に読み替えてください。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -IB score_web.py
```

</details>

## 一度録った声から始めます

| ファイル | 作り方 | 使う場面 |
|---|---|---|
| `dry.wav` | 変換前の自分の声を録る | 共通 |
| `candidate.wav` | 調べたい変声ソフトに原音を通して出力を保存する | 共通 |
| `target.wav` | 同じ原音を同じ声で高品質に変換し、お手本として固定する | 3 本のときだけ |

### 1. 原音 dry.wav

強弱や間のある話し声を一度だけ録ります。冒頭に約 0.5 秒、末尾に数秒の余白を入れて、全体で 33 秒以上が目安です。最初の 30 秒に十分な発話を入れてください。**48 kHz・モノラルの WAV** で保存します。PCM16 がおすすめです。手元の録音でも大丈夫です。

### 2. 調べたい変換結果 candidate.wav

原音の直通を切り、移調なし、話者 0 にします。もう一度読み上げずに、さっきのファイルをそのまま使います。

- ファイル変換を測るなら `dry.wav` を読み込んで、出力を `candidate.wav` に保存します。
- リアルタイム変換を測るなら、再生ソフトの出力を仮想オーディオケーブルにつなぎ、変声ソフトの入力にします。変声とメイン出力の録音を始めてから原音を一度再生し、語尾が終わってから録音を停止。WAV に書き出して `candidate.wav` とします。原音やモニターの音が混ざらないようにします。テスト中は同じ機器を使う通話を切ってください。
- こちらも 48 kHz モノラルです。自動で位置を合わせて 30 秒を使うので、最初の一音や末尾の余白を切らずに残してください。ファイル変換とリアルタイム変換は分けて比べます。

```powershell
.\Score.bat dry.wav candidate.wav --output pair.json
```

`mode: pair` の **保持スコア `preservation`** は抑揚と強弱だけを見ます。原音がそのまま出ても 100 点になり得ます。位置合わせ後に波形が完全に一致すると警告が出ます。音切れや急な変化の候補は診断用です。ここまでで 2 本の採点は完了です。

<a id="target"></a>

### 3. 必要なら、お手本 target.wav

複数の設定を比べるときは、同じ原音と同じ音色で作ったお手本を 1 本だけ用意し、すべての候補で使い回します。別の台詞や、候補をコピーしたものは使えません。

**お手本がある場合。** 気に入っている高品質設定で同じ `dry.wav` を変換し、48 kHz モノラルで保存します。`.\Score.bat dry.wav target.wav candidate.wav` で自動整列できます。追加のライブラリは不要です。

**キットで作る場合。** 信頼できる 40 kHz または 48 kHz・F0 ありの RVC v2 推論用 `model.pth` を用意します。キット内の `pretrain` フォルダーに以下の 2 ファイルを入れます。手元に同じものがあればそのまま使えます。SHA-256 を確認します。自動ダウンロードはありません。モデルと重みはそれぞれの利用条件をご確認ください。

次の例ではファイルをキット直下に置きます。モデル名やパスは手元のものに読み替えてください。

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

**ブラウザーで作るには**、初回だけ次のコマンドを実行します。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-target.txt
```

「3 本で比較」に原音を入れ、「モデルからお手本を作る」で PTH を選びます。重みが見つからないときは「基本の重みを選ぶ」で PT を 2 つ指定します。「お手本を作成」を押すと整列済みでセットされます。リセットや終了の前に「target.wav を保存」を押してください。次の候補を試すときは変換結果だけを入れ替えます。

コマンドで作る場合は、導入後に次の 2 行を実行します。

```powershell
.\.venv\Scripts\python.exe -IB voice_reference.py dry.wav model.pth pretrain target.wav --device auto
.\Score.bat dry.wav target.wav candidate.wav --aligned-target --output reference.json
```

原音の冒頭 30 秒を一度に FP32 で変換し、48 kHz モノラルの浮動小数点 WAV に保存します。候補も同じモデル、話者 0、移調なし、索引なしでそろえます。`--aligned-target` はこのように原音と先頭がそろっているお手本専用です。候補は自動で整列します。40 kHz のモデルでは、前後 1 秒ずつの余白を元のサンプリング周波数で取り除いてから、48 kHz に変換します。

`auto` は CUDA が使えれば CUDA、それ以外は CPU です。`--device cpu` や `--device cuda` も選べます。GPU には対応する PyTorch と torchaudio が必要です。同じ GPU でも再生成すると波形が少し変わる場合があり、CPU と GPU では差が大きくなることもあります。**比較中は同じ target.wav とハッシュを保存して使います。** 原音やモデルを変えたら新しい組を作ります。既存の出力ファイルは上書きしません。

`mode: reference` の **音声スコア `voice`** には音色とスペクトルも含みます。保持スコアとは別々に比べてください。

## コマンドから HTML を作る

`Score.bat` のダブルクリックで合成音の動作確認ができます。3 本のときは **原音 → お手本 → 変換結果** の順です。録音したお手本には `--aligned-target` を付けません。

```powershell
.\Score.bat dry.wav candidate.wav --output pair.html
.\Score.bat dry.wav target.wav candidate.wav --aligned-target --output reference.html
```

## 演算量とログを添える場合

「演算量と実行ログ（任意）」で 1 ブロックの GMAC とブロック長を指定できます。実行ログは JSONL 形式です。演算量がわからないときは空欄のままで採点できます。

50 GMAC は入力例です。実際に求めた演算量に置き換え、ログがあるときだけ 2 行目を使います。

```powershell
.\Score.bat dry.wav target.wav candidate.wav --aligned-target --block-ms 200 --gmac 50 --output test.csv
.\Score.bat dry.wav candidate.wav --telemetry stream.jsonl --mac 50000000000
```

## 数字の読み方

- `voice` は音色変化 35%、スペクトル形状 30%、音高の流れ 20%、強弱のリズム 15% の加重幾何平均です。同じ素材とお手本で比較しましょう。聴き心地のすべてを表すものではありません。
- `diagnostics` で有声区間のずれ、オクターブの誤り、高域の差を確認できます。
- 性能スコアは 100 ÷ 音声 1 秒あたりの推定 TFLOP。例の 50 GMAC / 200 ms なら 200 点です。演算量はモデルの計測値を別途指定します。不明なら省略してください。実際の使用率や遅延は別に測ります。
- `--telemetry` は任意です。ネイティブのリアルタイムテストの JSON Lines から、準備後のブロック往復時間 P50 / P95 / P99 を求めます。再生機器の遅延は含みません。中断があれば、全ブロックを再処理した音声に `--replay` を付けます。

出力には新しいファイル名を指定します。音源、モデル、実行環境、変換設定、依存バージョンも記録しておくと後で比べられます。共有の前にそれぞれの利用条件をご確認ください。

## ブロックあたりの演算量を調べる

固定形状の ONNX または OpenVINO IR をお持ちなら、任意で OpenVINO を導入できます。1 ブロックで実際に通るグラフを各 1 回指定し、合計の mac を --mac に渡します。畳み込み、グループ畳み込み、転置畳み込み、行列積、GRU の概算です。動的形状、キャッシュの効果、音声処理、データ転送は対象外です。

```
.\.venv\Scripts\python.exe -m pip install openvino
.\.venv\Scripts\python.exe -IB score_mac.py encoder.onnx pitch.onnx decoder.onnx
```
