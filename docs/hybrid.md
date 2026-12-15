# Hybrid で変声する

Hybrid は RVC v2 系の F0 付き ONNX を変換するエンジンです。対応モデルは 48 kHz、768 次元、出力層 12 です。音声の入出力にはネイティブクライアントを使用します。サーバー側の音声デバイスと複数クライアントの同時変換には対応していません。

## 準備と起動

1. Windows 版のサーバー管理画面を開きます。配布版では `VoiceChangerServer.exe`、ソース版では `StartServer.bat` です。Python / Qt 版も利用できます。初回は [Host 用 Python と uv](windows-setup.md#offline-launcher) を準備します。
2. サービスを停止し、「構成」で信頼できる `rvc-hybrid-engine-…-cpu.zip` を指定します。軽量版で依存関係が未導入の場合は、取得先とダウンロード量を確認してから取得を開始し、作成された wheel 入り ZIP をインストールします。オフラインでは最初から wheel 入り ZIP を指定できます。起動時に自動ダウンロードは行いません。
3. 「重みを管理」から `content_vec_500.onnx` と `rmvpe.onnx` を個別に取得するか、データフォルダーの `resources/pretrain/` に配置します。既に導入済みの重みは再利用できます。
4. `RVC Hybrid` を選び、最初は `cpu` でサービスを起動します。ネイティブクライアントで接続し、モデル管理画面から信頼できる ONNX を空きスロットに登録して選択します。既定の接続先は `127.0.0.1:18888` です。

モデルはデータフォルダーの `server/model_dir/` で共有されます。ソース版の管理画面は通常 `.runtime/offline/` をデータフォルダーにします。対応しないモデルのスロットは上書きできません。名前、説明、カバーの変更、エクスポート、移動、削除は他のエンジンからも見える操作です。使用中のモデルを移動・削除する前に別のモデルを選択してください。削除したモデルは `server/.model_dir-trash/` に移動します。

再起動時は最後に選んだ対応スロットを優先し、未選択なら対応する最小番号のスロットを使います。エンジンや実行環境の変更にはサービスの停止が必要です。同じ依存関係の更新には軽量 ZIP を使えます。以前のバージョンがある場合は管理画面から戻せます。

```bat
vcctl.bat engines list
vcctl.bat engines select rvc-hybrid
vcctl.bat engines profile cpu-compact
vcctl.bat host run
```

## 音声設定

最初は 200 ms（75）で使い、余裕があれば 120 ms（45）に変更してください。RTF が 1 を超え続ける場合は 200 ms に戻してください。変更時にはモデルを再準備するため、一時的に無音になります。主出力に原音を送るには、クライアントで明示的に直通を有効にします。

音高、話者、RMS 混合を調整できます。RMS 混合は 0 で入力の強弱に追従し、1 でモデルの出力レベルを維持します。初期値は 0.5 です。信頼できるインデックスが登録済みで、専用環境に `faiss-cpu` があるときのみ、検索率と無声音保護を利用できます。変更は Worker 内で保持し、モデルファイルや VCC の保存設定は書き換えません。

## 実行環境

| `--profile` | 特徴抽出 | 音高抽出 | デコード |
| --- | --- | --- | --- |
| `cpu`（既定） | OpenVINO CPU | OpenVINO CPU | OpenVINO CPU |
| `cpu-compact` | ORT CPU | ORT CPU | OpenVINO CPU |
| `ort` | ORT CPU | ORT CPU | ORT CPU |
| `cuda` | OpenVINO CPU | OpenVINO CPU | ORT CUDA |
| `cuda-vec` | ORT CUDA | OpenVINO CPU | ORT CUDA |
| `cuda-all` | ORT CUDA | ORT CUDA | ORT CUDA |

CPU の標準構成は PyTorch を必要としません。CPU 版には ONNX Runtime（ORT）が含まれます。CUDA の項目を使用する場合は [CUDA 版のオフラインパッケージ](windows-setup.md#hybrid-のオフライン導入) を導入します。CUDA では対応する CUDA と cuDNN が必要です。DLL の場所は `HYBRID_CUDA_DLL_DIR` で指定できます。CUDA を選択しても一部の演算は CPU で動作します。

メモリ使用量を抑えたい場合は、サービスを停止し、管理画面で `cpu-compact` を選んで起動します。CPU の処理時間が増える場合があるので、最初は 200 ms で RTF を確認してください。

CPU だけで変換する場合、ネイティブクライアントは音声出力の開始時に 100 ms の余裕を取ります。原音直通と原音モニターは 20 ms のままです。モデルを切り替えると、直前の OpenVINO CPU デコーダーを 1 件だけ最大 30 秒保持します。同じブロック長で直前のモデルに戻るときは再コンパイルを省けます。音声履歴は引き継ぎません。

Intel NPU は実機での動作を確認できていません。開発用の `npu-vec`、`npu-f0`、`npu-decoder` は対象の 1 段だけ、`npu` は 3 段を NPU に指定します。既定では指定先が使えないと起動に失敗します。開発用スクリプトで `--fallback-cpu` を明示した場合だけ、初期化失敗時に全段を OpenVINO CPU で再構築します。実行中のエラーで原音に切り替えることはありません。

## ソースからの単独起動

開発時は Python 3.12 x64 と uv を用意し、リポジトリ直下から `scripts\launchers\StartHybrid.bat --setup` で専用環境を準備します。ORT CPU も使用する場合は `--setup-compact` を指定します。`scripts\launchers\StartHybrid.bat --check` で確認し、`scripts\launchers\StartHybrid.bat --slot 1 --profile cpu` で起動できます。こちらの既定パスは `server/model_dir/` と `server/pretrain/` です。管理画面とは保存場所が異なります。

## WAV ファイルの変換

モノラル 48 kHz の整数 PCM（16 / 24 / 32 bit）から、同じサンプル数の 16 bit WAV を作成します。出力先には新しいファイル名を指定します。`--report` は任意です。モデルと音声のハッシュ、処理時間、音声レベルなどを含むため、共有時は内容を確認してください。

```bat
.runtime\hybrid\Scripts\python.exe -m hybrid.convert input.wav output.wav --model voice.onnx --block 200 --report timing.json
```

`onnx` を別途導入すると、対応するエクスポート形式に限り `python -m hybrid.prepare voice.onnx stream.onnx` で励振源を外部入力にしたコピーを作れます。このコピーは Hybrid 専用です。元のモデルを置き換えないでください。
