# 現在の構成と開発方針

## Windows 版の構成

`Start.bat` が [起動制御](../scripts/launch.py) を呼び出します。新規起動では Host の応答と Worker の起動結果を確認してから、独立した Tauri 2 クライアントに接続先を渡します。モデルが未選択でも管理用の画面を開けます。既に識別済みの互換サービスがある場合は、それを再利用します。

```mermaid
flowchart TD
    Start[Start.bat] --> Launcher[scripts/launch.py]
    Server[StartServer.bat / Python GUI ローカル] --> Launcher
    Native[C++ / WASAPI] -->|WinHTTP / セッション| Host
    Launcher -->|新規起動と終了管理| Host
    Launcher -->|接続先を指定| Client[Tauri 2 / WebView2]
    Client --> Backend[BackendClient / LegacyVccAdapter]
    Backend --> Proxy[Rust ローカルプロキシ]
    Proxy -->|制御と音声| Host
    Browser[互換 UI] -->|REST / Socket.IO| Host
    subgraph HostProcess[Host プロセス]
        Host[Gateway] --> Supervisor[Supervisor]
        Supervisor --> Manifest[worker.json]
    end
    subgraph WorkerProcess[VCC Worker プロセス]
        API[既存の REST / Socket.IO] --> Manager[VoiceChangerManager]
        ServerDevice[Server Device] --> Manager
        Manager --> Audio[VoiceChangerV2 / RVCr2]
        Audio --> Legacy
        Audio --> Official
        Official --> Upstream[third_party/rvc]
    end
    Host -->|ローカル転送| API
    Supervisor -->|起動・状態取得・終了| WorkerProcess
```

### クライアント

[voice-changer-client](https://github.com/yomihime/voice-changer-client) は `client/frontend/` に配置する独立した Git サブモジュールです。

- [C++ 版](https://github.com/yomihime/voice-changer-client/blob/39f54b087b7131cc06004f6d4e80277cdf6841f0/native/README.md) は WASAPI で入出力を管理し、WinHTTP でローカル Host のセッション API を呼び出します。音声処理と画面は別スレッドで動作します。
- [Tauri 版](https://github.com/yomihime/voice-changer-client/blob/39f54b087b7131cc06004f6d4e80277cdf6841f0/TAURI.md) は復元した 2.1.4-alpha の UI、状態管理、API に接続管理と VCC 互換層を追加しています。単独起動時には localhost:18888 を先に調べます。`--connect` がある場合は指定先に接続し、失敗時は再試行またはアドレス変更が可能です。

従来のブラウザー経路は `client/demo/dist/` と `client/lib/` です。配布済み UI を使うため、旧クライアントのビルドは不要です。Electron は製品に含めません。[Build.bat](../Build.bat) はサーバー ZIP と Tauri の EXE・インストーラーを別々に作成します。

### Host と VCC Worker

[Host](../host/__main__.py) は既定で `127.0.0.1:18888` を使用します。推論ライブラリはインポートせず、[マニフェスト](../server/worker.json) を確認して [VCC Worker](../server/vcc_worker.py) を別プロセスで起動します。Worker はデータディレクトリを作業場所とし、モデル、設定、サーバー側の入出力を管理します。現在は VCC 用のエントリのみを認識します。

標準のローカル起動では同じ Python 環境の別プロセスを使います。軽量な実行環境を使う場合は [Host の直接依存](../host/requirements.txt) を用意し、`python -m host --worker-python <推論用のpython.exe>` で推論側の Python を指定できます。Host と Worker の通信には専用パイプで交換した接続情報とループバックを使います。管理情報を取得できない間は古い値を現在値として表示しません。

| 接続先 | 役割 |
| --- | --- |
| `GET /api/v1/hello`、`GET /api/v1/status` | Host の識別、Worker の世代・状態、モデルと音声の状態 |
| `POST /api/v1/session/acquire`、`release` | 現在の Host インスタンスと Worker 世代に紐づく音声セッションの取得・解放 |
| `POST /api/v1/session/{reset_audio,test,update_settings}` | 所有者のリクエストのみを Worker の互換 API に転送 |
| `GET /api/v1/engines` | エンジンの検出結果と対応機能 |
| `WS /api/v1/events` | 状態スナップショットの購読 |
| `POST /api/v1/worker/start`、`stop`、`restart` | 状態取得時の `instance_id` を `X-VCC-Instance` に指定して操作 |
| `/info`、`/update_settings`、`/test`、`/reset_audio`、`/socket.io/` など | Worker が処理する既存の VCC 通信 |

C++ クライアントは設定の適用または変換時にセッションを取得します。Host は処理中の通信を保護し、解放後も最後の応答が完了するまで次の取得を待たせます。旧 REST の変換とリセットには明示的な終了通知がないため、最後の通信後も 12 秒間保護します。Socket.IO では接続中も保護します。旧クライアント同士の通信には従来の世代管理を使います。管理者による Worker 停止・再起動は引き続き可能です。

Worker が停止していても管理 API は使用できます。変声処理を再開する際は Worker とモデルの準備を確認し、新しいストリームを開始します。既存の直接起動と LAN 用の手順は [Windows ガイド](windows-setup.md) を参照してください。

### 音声の処理と終了

| モード | 入出力と停止 |
| --- | --- |
| C++ / WASAPI | 変換と再生に独立したキューを使用。トレイ格納後も処理を継続し、終了時に変換と録音を停止 |
| Tauri / Client Device | Tauri 内の Web Audio と AudioWorklet が入力、主出力、モニターを管理。Client を閉じるとそのストリームが終了 |
| Server Device | Worker の ServerDevice が入出力を管理。制御画面を閉じても継続し、明示停止、デバイス障害、Worker 終了で停止 |

Client Device の VCC 互換通信はモノラル Int16 PCM を Base64 にして HTTP で送ります。事前処理と実際の入力を分け、ストリームの世代と連番で古い応答や重複を検出します。主出力とモニターにはそれぞれ独立したゲインがあります。メーターはアプリ内の電平を示し、機器から聞こえる音量は測定しません。

RVC の音声処理では `VoiceChangerV2` が SOLA とクロスフェードを担当します。Legacy / Official は推論実装の選択です。現在の Official は VCC Worker 内のアダプターで、独立した配布用プラグインの作成は今後の課題です。QFluent 管理画面はローカル接続で Host を経由し、LAN モードで互換サーバーを直接起動します。

## ネイティブ版のモデル管理

起動順は `StartServer.bat`、`StartClient.bat` です。[操作手順](https://github.com/yomihime/voice-changer-client/blob/39f54b087b7131cc06004f6d4e80277cdf6841f0/native/README.md)も参照してください。

- Worker が `/info` の `clientCapabilities.modelFormats` で登録可能な形式を通知します。各スロットの `descriptor` にモデルの種類、形式、バージョン、精度、対応バックエンド、調整項目、変換可能な精度を返します。実行中のプロバイダーと入力の受け渡し方法は `pipelineInfo.inferencer` で確認できます。
- C++ 版はモデルとバックエンドの組み合わせに応じて操作を制限します。Legacy は対応する RVC PTH と ONNX、Official は対応する RVC PTH を扱います。選択したモデルで無効な設定はプリセットからも復元しません。古いサーバーには従来の操作だけを表示します。
- モデル管理には Host の排他セッションと `POST /api/v1/session/models` を使用します。変換時には Worker が元スロットのリビジョンと出力先の空きを確認し、CPU で変換します。専用の作業ディレクトリでモデルと関連ファイルを検査した後、再度両スロットを確認して新しいスロットに登録します。元の登録と読み込み中のモデルを保持します。
- [モデル種別の登録表](../server/voice_changer/model_families.py)には RVC と BeatriceV2 があります。追加時には種別ごとにメタデータ、ファイル検査、関連リソース、変換可否を定義します。推論側の読み込みとストリーム処理、クライアント側のモデル選択とパラメーター表示も個別に実装・検証してください。未対応のスロットは占有中として扱います。

### 静的 INT8 と Beatrice 2

> **Beatrice V2 を使う方へ**　本プロジェクトの標準エンジンは、公開トレーナーを参考に独自に実装した CPU 用の `beatrice-open`（PyTorch 実験版）です。オリジナル版 VCClient の推論エンジンは継承していません。現時点では処理性能が大幅に劣るため、Beatrice モデルの常用にはオリジナル版 VCClient を推奨します。

- RVC の静的 INT8 変換には、元の PTH と利用者が選んだ校正用 WAV を使います。クライアントは `begin` で元のスロットとリビジョンを指定し、`calibration` のみを分割送信します。`commit` で出力先と `precision=int8` を渡します。校正音声は通常終了時・変換失敗時に一時ディレクトリとともに削除されます。モデルの構成ファイルには含めません。
- Worker の子プロセスが CPU で FP32 グラフを作成し、HuBERT と必要に応じて RMVPE で実音声から校正入力を生成します。最大 12 区間の MinMax 校正後、Conv を S8S8 QDQ で量子化し、CPU で出力の長さと有限性を検査します。音声処理全体が INT8 になるわけではありません。初期デバイスは CPU で、選択を `rvcInt8Gpu` に保持します。
- BeatriceV2 は 2.0.0-rc.0 用です。ZIP 内の TOML、話者数、固定名の重み 5 個を検査し、重みだけを一時展開します。モデルから DLL やコードは読み込みません。両エンジンとも 48 kHz モノラルの連続入力を処理し、VoiceChangerV2 での SOLA は省きます。
- `beatrice-open` は CPU 用の実験版です。[公開トレーナー](https://huggingface.co/fierce-cats/beatrice-trainer/blob/f34836de014b86956096878aecb8d3b17feaaa0b/trainer.py)の処理をもとに、[PyTorch の推論処理](../server/voice_changer/Beatrice/open_network.py)と[連続音声の処理](../server/voice_changer/Beatrice/open_stream.py)を実装しています。トレーナーの MIT ライセンス表示はソースにあります。追加の DLL は不要です。履歴 240 ms、先読み 60 ms、つなぎ目 10 ms を使い、リセット時は入力履歴、合成の位相とノイズ、出力の重なり部分を破棄します。先読みと入出力機器の遅延は RTF に含まれません。
- `beatrice` は任意の互換アダプターです。通常は無効で、DLL とモデルは同梱しません。Windows x64 / AVX2 で、利用者が信頼できる `vc_beatrice_rc0.dll` を `server/plugins/beatrice/` に置くか、環境変数 `VC_BEATRICE_DLL` に絶対パスを明示した場合に限り、サーバー再起動後に検出できます。環境変数を優先し、ビルド先 `.runtime/beatrice/` は自動探索しません。必要なエクスポートは `vc_beatrice_open`、`vc_beatrice_reset`、`vc_beatrice_process`、`vc_beatrice_close` です。VST や静的ライブラリをそのまま使うことはできません。[上流のライセンスに関する注意](https://github.com/prj-beatrice/beatrice-vst/blob/main/LICENSES_BUNDLED.txt)と各モデルの利用条件を確認してください。どちらのエンジンも使えない場合、既存の ZIP とスロット情報は保持し、新規登録と選択は無効にします。

| エンジン | ブロック長の保存先 | 初期値（128 フレーム単位） | 時間 |
| --- | --- | ---: | ---: |
| PyTorch（実験版） | `beatriceOpenReadChunkSize` | 60 | 160 ms |
| 任意の DLL | `beatriceReadChunkSize` | 30 | 80 ms |

クライアントは `/info` の各スロットの `descriptor.backends` から候補を取得します。初回は PyTorch の実験版を優先します。利用可能なエンジンが 1 つだけなら選択メニューは表示しません。停止中に排他セッションの `update_settings` で `key=beatriceSelection` と `val=31:beatrice-open` のようにスロット番号とエンジンを一緒に渡します。新しいモデルを読み込んでから切り替え、同一スロットでは現在の話者と音程を引き継ぎます。選択したエンジンは `beatriceBackend` に保存され、動作中のエンジンは `pipelineInfo.backend` で確認できます。RVC のブロック長とデバイス設定は保持します。推論の統計、排他制御、バッファーの監視とリセットには既存の経路を使います。

## 保守の範囲

- Windows / NVIDIA GPU と RVC を優先します。デスクトップ起動、導入、更新時のデータ保持、配布の再現性を整えます。
- Legacy は既存経路として維持します。Official は固定上流の処理をできるだけ保ち、必要な入出力・リソース・ライフサイクルの調整に限定します。
- Recorder は保守対象外です。学習・旧 Docker・他モデルの資材は現存しますが、Windows / RVC と同じ検証状況とはみなしません。
- 操作説明と機能の実装状態を分け、未実装・未検証の内容を対応済みとして表示しません。

## 今後の独自バックエンド

Hybrid は現在、将来の実装場所を示す予約です。選択可能なバックエンドではありません。

独自バックエンドでは音質・遅延・安定性を検証しながら、必要な音声処理と実行環境を開発する方針です。Intel NPU はこの新バックエンドのみで検討し、Legacy / Official には追加しません。狙いは独立 GPU の負荷軽減と消費電力の削減です。ハードウェア対応・性能は未検証です。

新バックエンドの独立リポジトリ化は検討中です。分離する場合は、モデル・リソースの明示的なパスと音声データを受け取るエンジンとし、VCClient の UI・モデルスロット・ダウンローダーには依存させません。現在の共有 RVC ディレクトリをそのまま移動する計画ではありません。

## 詳細

- [Official 統合仕様](rvc-upstream-integration.md)
- [固定上流の更新手順](rvc-upstream-update.md)
