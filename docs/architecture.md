# 現在の構成と開発方針

## Windows 版の構成

配布用のデスクトップ ZIP は `Client/` と `Server/` に独立した C++ アプリを置き、同梱の `Start.bat` で両方の画面を開きます。各アプリから起動する [update.exe](desktop-updates.md) はローカルの検証と起動、手動ダウンロード、更新を担当します。Host と Worker の起動や音声セッションは管理しません。

### ソース版の起動

ソース版も `Start.bat` から両方の C++ アプリを開きます。Host の起動は管理画面で行います。`Start.bat -Tauri` を選ぶと、[従来の起動制御](../scripts/launch.py) がローカル Host と Worker の状態を確認して Tauri 版に接続先を渡します。

```mermaid
flowchart TD
    Start[Start.bat] --> Server[StartServer.bat]
    Start --> Native
    Server --> Panel[VoiceChangerServer.exe]
    Tauri[Start.bat -Tauri] --> Launcher[scripts/launch.py]
    Panel --> Control[vcctl]
    Control -->|起動と終了管理| Host
    Panel -->|状態と Worker 操作| Host
    Qt[StartServer.bat -Python] --> Control
    Qt -->|準備完了後にポートを渡す| Native
    Native -->|LAN HTTPS| LAN[LAN Gateway] --> Host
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
        PCM[バイナリ PCM] --> Manager
        API[既存の REST / Socket.IO] --> Manager[VoiceChangerManager]
        ServerDevice[Server Device] --> Manager
        Manager --> Audio[VoiceChangerV2 / RVCr2]
        Audio --> Legacy
        Audio --> Official
        Official --> Upstream[third_party/rvc]
    end
    Host -->|ローカル転送| API
    Host -->|音声 WebSocket| PCM
    Supervisor -->|起動・状態取得・終了| WorkerProcess
    Supervisor -->|選択時| OfficialWorker[Official RVC Worker]
    Supervisor -->|選択時| HybridWorker[Hybrid Worker]
    OfficialWorker --> Upstream
    HybridWorker --> Pipeline[ContentVec / RMVPE / ONNX デコーダー]
```

### サーバー管理画面

[StartServer.bat](../StartServer.bat) で C++ 版、`StartServer.bat -Python` で Qt 版を開きます。両方とも `vcctl` と同じネットワーク設定を使います。ソース版のデータは `.runtime/offline/` 以下に保存します。管理画面で停止や再起動、接続コードの発行ができるのは、その画面から起動した Host に限ります。LAN は初期状態で無効です。有効にすると、選択した IP で HTTPS を提供し、ローカル管理用 HTTP はループバックのまま維持します。[LAN 設定と権限](windows-setup.md#native-lan)を参照してください。

[システム資源の計測](../scripts/server_gui/diagnostics.py)と Worker の推論統計は別の情報です。前者は PC 全体の負荷と NVIDIA の GPU 0 を対象とします。後者は Worker が報告した推論時間や確保済み VRAM を示します。音声が遅れる場合は C++ 版のバッファー推移と RTF も確認してください。

### クライアント

[voice-changer-hybrid](https://github.com/yomihime/voice-changer-hybrid) は `hybrid/` に配置する推論 Worker です。Host は接続とセッションを管理し、音声処理を Worker に渡します。エンジンの版は `hybrid/VERSION`、モデル変換と共通のスロット管理は親リポジトリの `server/` で管理します。

[voice-changer-client](https://github.com/yomihime/voice-changer-client) は `client/frontend/` に配置する独立した Git サブモジュールです。

- [C++ 版](https://github.com/yomihime/voice-changer-client/blob/e83e1e6e58771c28fe3843c3f3d258209b71355b/native/README.md) は WASAPI で入出力を管理し、WinHTTP でローカルまたは LAN の Host のセッション API を呼び出します。音声処理と画面は別スレッドで動作します。
- [Tauri 版](https://github.com/yomihime/voice-changer-client/blob/e83e1e6e58771c28fe3843c3f3d258209b71355b/TAURI.md) は復元した 2.1.4-alpha の UI、状態管理、API に接続管理と VCC 互換層を追加しています。単独起動時には localhost:18888 を先に調べます。`--connect` がある場合は指定先に接続し、失敗時は再試行またはアドレス変更が可能です。

従来のブラウザー経路は `client/demo/dist/` と `client/lib/` です。配布済み UI を使うため、旧クライアントのビルドは不要です。Electron は製品に含めません。[Build.bat](../Build.bat) は C++ 版のデスクトップ ZIP と個別のアプリ・エンジン ZIP を作成します。Tauri 版もビルドする場合は `-WithTauri` を指定します。

[軽量版](windows-setup.md#offline-launcher)では、C++ の管理画面から Host 用の Python を準備します。各エンジンは実行環境の要件と使用するウェイトを宣言します。管理画面と `vcctl` は同じ導入処理を使い、エンジンを `plugins/`、Worker の依存環境を `envs/`、共通ウェイトを `resources/pretrain/` に分けて保存します。Worker の起動と通信を確認した後に、エンジンと環境の組み合わせを一括で切り替えます。

[Windows ネイティブ版](../native-server/)は C++ で描画し、Python の準備後は `vcctl` と Host の制御 API を使用します。管理画面を起動するだけでネットワークから依存関係を取得することはありません。Qt 版の起動経路も維持しています。

軽量版では `vcc`、`rvc-official`、`rvc-hybrid` を別々に登録できます。選択されるエンジンは一つで、環境の要件が一致する場合に限り同じ実行環境を共有します。切り替えは停止中に行い、更新前の設定と版をエンジンごとに保持します。

### Host と推論 Worker

Host API v1 の状態にはアプリの配布版 `server_version` と各エンジンの `engines[].version` が含まれます。これらは表示用で、取得できない場合は `null`、古い Host では省略されます。バージョンの表示に更新サーバーへの問い合わせは不要です。

[Host](../host/__main__.py) は既定で `127.0.0.1:18888` を使用します。[Supervisor](../host/supervisor.py) が選択中のマニフェストと起動先を確認し、[VCC](../server/vcc_worker.py)、[Official RVC](../server/official_worker.py)、[Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/hybrid_worker.py) のうち一つを別プロセスで起動します。エンジン未導入でも Host の管理 API を利用できます。

管理画面から起動する場合、[Host の実行環境](../host/requirements.txt) と各エンジンの推論環境を分けます。直接起動する場合は `python -m host --worker-python <推論用のpython.exe>` で推論側の Python を指定できます。Host と Worker の通信には専用パイプで交換した接続情報とループバックを使います。管理情報を取得できない間は古い値を現在値として表示しません。

| 接続先 | 役割 |
| --- | --- |
| `GET /api/v1/hello`、`GET /api/v1/status` | Host の識別、Worker の世代・状態、モデルと音声の状態 |
| `POST /api/v1/session/acquire`、`release` | 現在の Host インスタンスと Worker 世代に紐づく音声セッションの取得・解放 |
| `POST /api/v1/session/{reset_audio,test,update_settings,update_model_info}` | 所有者による音声リセット、互換変換、設定やモデル情報の変更。モデル情報の変更はローカルのみ |
| `GET /api/v1/engines` | エンジンの検出結果と対応機能 |
| `WS /api/v1/audio` | ローカルの音声セッション専用。モノラル 48 kHz、Int16 PCM |
| `WS /api/v1/events` | 音声と独立した状態・負荷情報の購読 |
| `POST /api/v1/worker/start`、`stop`、`restart` | 状態取得時の `instance_id` を `X-VCC-Instance` に指定して操作 |
| `/info`、`/update_settings`、`/test`、`/reset_audio`、`/socket.io/` など | Worker が処理する既存の VCC 通信 |

複数の画面で状態を確認できます。通常の変換では 1 系統が音声入力を占有します。ローカルの C++ 版と Tauri 版は変換時にセッションを取得します。旧 REST には終了通知がないため、設定変更や再リセットは音声送信を停止してから 12 秒後に行ってください。ストリーム識別子のない旧クライアント同士は区別できないため、同時に送信しないでください。管理者による Worker 停止・再起動は引き続き可能です。

Host が `audio_session.shared_capacity` を公開しているときは最大 5 件の共有セッションを受け付けます。Hybrid では [C++ 版のリアルタイム変声とファイル変換](hybrid.md#複数のクライアントで変声する) で利用できます。実際に処理できる件数はモデル、ブロック長、計算資源に依存します。`POST /api/v1/session/acquire` でインスタンスと世代に加えて `X-VCC-Mode: shared-v1` を指定し、応答の `mode` を確認します。以後は状態取得、`/info`、PCM の接続時にも `X-VCC-Session` を付けます。共有と独占の併用はできません。通信が途絶えた場合は処理中の音声を待ち、通常 12 秒のアイドル時間を経て Worker が解放を確認した枠から再利用します。初回の準備に時間がかかるローカル Legacy 共有に限り、最初のブロックを送るまで取得時から 60 秒の猶予があります。

Worker が停止していても管理 API は使用できます。変声処理を再開する際は Worker とモデルの準備を確認し、新しいストリームを開始します。既存の直接起動と LAN 用の手順は [Windows ガイド](windows-setup.md) を参照してください。

### C++ 版の LAN 接続

[LAN 入口](../host/lan.py)は明示的に指定したプライベート IPv4 で HTTPS を待ち受け、ローカルの Gateway とセッションを共有します。管理画面では接続コードをコピーする際に発行し、Worker に転送しません。認証後も状態、`/info`、セッション取得・解放、音声、許可された設定変更だけに制限します。サーバーの実機制御はネットワーク設定で明示的に許可します。[接続手順](windows-setup.md#native-lan)も参照してください。

### 音声の処理と終了

| モード | 入出力と停止 |
| --- | --- |
| C++ / WASAPI | 変換と再生に独立したキューを使用。トレイ格納後も処理を継続し、終了時に変換と録音を停止 |
| Tauri / Client Device | Tauri 内の Web Audio と AudioWorklet が入力、主出力、モニターを管理。Client を閉じるとそのストリームが終了 |
| Server Device | Worker の ServerDevice が入出力を管理。制御画面を閉じても継続し、明示停止、デバイス障害、Worker 終了で停止 |

ローカルの Client Device では、双方が対応する場合にバイナリ WebSocket を使用します。LAN と旧版との互換通信では引き続き HTTP で Base64 形式の PCM を送ります。バッファーを消去するとストリームが更新され、古い音声は破棄されます。

処理 RTF はサーバーの音声処理時間、往復 RTF はクライアントから送信して応答を受け取るまでの時間を、それぞれ入力音声の長さで割った値です。1 を超える状態が続くと遅延が蓄積しやすくなります。再生待ちの時間は別に表示します。

VCC の音声処理では `VoiceChangerV2` が SOLA とクロスフェードを担当します。VCC 内の Legacy / Official の選択と、管理画面でのエンジン選択は別の設定です。独立版 Official RVC は専用のエントリと保存設定を持ち、VCC と通信処理やモデル管理を共有します。[Hybrid](hybrid.md) は独自のストリーム処理を使います。

## 共有できるモデル

- [Hybrid](hybrid.md) は `X-VCC-Slot`（CLI の `--slot`）でセッションごとにスロットを指定できます。省略すると現在のモデルを使用します。事前に読み込んでいない追加のデコーダーは最後の利用者が終了すると解放されます。
- [Hybrid の実行ポリシー](hybrid.md#inference-policy) は `policy.py` が起動時に確定します。クライアントは `pipelineInfo.inference` の許可範囲から選び、共有セッションの取得時に `X-VCC-Profile` を送ります。Host と Worker が選択結果を確認します。専用モードでは `hybridProfile` を変更できます。利用中のセッションに影響する新規ロードは制限されます。従来の固定構成では `cuda-vec` に限り `serial`、`threads`、`streams` を指定できます。
- モデルのカバーは `GET /api/v1/cover/{slot}` で取得します。サーバー全体の負荷は許可した場合だけ `audio_session.load` に公開します。各セッションの処理時間と待ち時間は個別に計測します。
- VCC Legacy と Official（独立版を含む）は、ローカルで現在の PyTorch RVC モデル（`.pth`）を CUDA で動かし、音高抽出が `rmvpe`、入出力が 48 kHz のときに共有できます。サーバー側の音声デバイス、録音と原音の直通は停止してください。指定できるのは読み込み済みのスロットだけです。重みは同じ Worker 内で共有し、音声履歴、音高、乱数の状態、SOLA、処理統計は個別に保持します。1.1.0 以降は各セッションの処理を別スレッドで進めます。Legacy は共有する処理段階ごとに排他制御を行います。Official は入力処理と出力処理を並行して進め、CUDA Graph を使う推論区間は順番に実行します。従来の順次処理は起動前に `VCC_SHARED_EXECUTION=serial` を指定します。
- モデル管理、デバイスやブロック長の変更には独占が必要です。Hybrid の LAN 共有は HTTPS ペアリングとローカル管理者の許可が必要です。LAN の音声は HTTPS のリクエストで送信し、ローカル専用の PCM WebSocket は公開しません。

Hybrid のローカル管理画面は `audio_session.shared_pool` を参照します。上限の変更、LAN 共有の許可と取り消し、個別の停止はホストのインスタンス ID を付けて `/api/v1/shared/limit/{1～5}`、`/api/v1/shared/lan/{0|1}`、`/api/v1/shared/stop/{id}` に POST します。停止用 ID はセッションごとに発行し、音声送信用トークンとは別に管理します。

## ネイティブ版のモデル管理

管理画面から C++ 版を開くか、`StartServer.bat`、`StartClient.bat` の順に起動します。[操作手順](https://github.com/yomihime/voice-changer-client/blob/e83e1e6e58771c28fe3843c3f3d258209b71355b/native/README.md)も参照してください。

- Worker が `/info` の `clientCapabilities.modelFormats` で登録可能な形式を通知します。各スロットの `descriptor` にモデルの種類、形式、バージョン、精度、対応バックエンド、調整項目、変換可能な精度を返します。実行中のプロバイダーと入力の受け渡し方法は `pipelineInfo.inferencer` で確認できます。
- C++ 版はモデルとバックエンドの組み合わせに応じて操作を制限します。Legacy は対応する RVC PTH と ONNX、Official は対応する RVC PTH と RVC v2 ONNX、Hybrid は 32 / 40 / 48 kHz の RVC v2 を扱います。選択したモデルで無効な設定はプリセットからも復元しません。古いサーバーには従来の操作だけを表示します。
- モデル管理には Host の排他セッションと `POST /api/v1/session/models` を使用します。変換時には Worker が元スロットのリビジョンと出力先の空きを確認し、CPU で変換します。専用の作業ディレクトリでモデルと関連ファイルを検査した後、再度両スロットを確認して新しいスロットに登録します。元の登録と読み込み中のモデルを保持します。
- [モデル種別の登録表](../server/voice_changer/model_families.py)には RVC と BeatriceV2 があります。追加時には種別ごとにメタデータ、ファイル検査、関連リソース、変換可否を定義します。推論側の読み込みとストリーム処理、クライアント側のモデル選択とパラメーター表示も個別に実装・検証してください。未対応のスロットは占有中として扱います。

### RVC の埋め込み設定

[Hybrid](hybrid.md#埋め込みモデルの選択) は `hybridEmbedder` をスロットに保存します。Worker が許可したローカルの ONNX だけを選択できます。再利用するグラフの識別子には特徴抽出モデルのファイル情報が含まれます。

Legacy では、入力音声から特徴を抽出するモデルをスロットごとに変更できます。変換用の重みや検索インデックスは書き換えません。学習時と異なる特徴を使うと音色や発音が変わるため、通常はモデルの既定値から試してください。

1. Worker が[候補の定義](../server/voice_changer/RVC/embedder/profiles.py)とローカルのファイルを照合し、`embedderOptions` で通知します。標準と日本語の HuBERT は 256 次元で L9 と最終射影、768 次元で L12 を使います。ContentVec 500 は両方、Whisper Tiny と Applio HuBERT は 768 次元に対応します。
2. C++ 版は選択した識別子とスロットのリビジョンを送ります。[モデル管理処理](../server/voice_changer/model_library.py)が現在のスロットとバックエンドを確認します。ウェイトのパスは Worker が決定します。
3. [Legacy](../server/voice_changer/RVC/backend/legacy.py) は検索インデックスの次元を確認し、変換履歴を分離して合成音で試験します。成功後に `override_embedder` を保存して切り替え、クライアントが保存値と実際の適用値を再取得します。試験に失敗した場合は変更前の設定を維持します。

再読み込み時に保存済みの候補が使えない場合はモデルの標準設定で動作します。再度使うには必要なファイルを[共通ウェイトの配置先](windows-setup.md)に戻して読み込み直します。上書きを解除するには既定値を選んで保存します。

### 静的 INT8 と Beatrice 2

> **Beatrice V2 を使う方へ**　従来の Worker では、公開トレーナーを参考に独自に実装した CPU 用の `beatrice-open`（PyTorch 実験版）を使います。Hybrid は下記の専用経路を使います。オリジナル版 VCClient の推論エンジンは継承していません。従来の PyTorch 版は処理性能が大幅に劣るため、そちらを使う場合はオリジナル版 VCClient を推奨します。

- RVC の静的 INT8 変換には、元の PTH と利用者が選んだ校正用 WAV を使います。クライアントは `begin` で元のスロットとリビジョンを指定し、`calibration` のみを分割送信します。`commit` で出力先と `precision=int8` を渡します。校正音声は通常終了時・変換失敗時に一時ディレクトリとともに削除されます。モデルの構成ファイルには含めません。
- Worker の子プロセスが CPU で FP32 グラフを作成し、HuBERT と必要に応じて RMVPE で実音声から校正入力を生成します。最大 12 区間の MinMax 校正後、Conv を S8S8 QDQ で量子化し、CPU で出力の長さと有限性を検査します。音声処理全体が INT8 になるわけではありません。初期デバイスは CPU で、選択を `rvcInt8Gpu` に保持します。
- BeatriceV2 は 2.0.0-rc.0 用です。ZIP 内の TOML、話者数、固定名の重み 5 個を検査し、重みだけを一時展開します。モデルから DLL やコードは読み込みません。両エンジンとも 48 kHz モノラルの連続入力を処理し、VoiceChangerV2 での SOLA は省きます。
- `beatrice-open` は CPU 用の実験版です。[公開トレーナー](https://huggingface.co/fierce-cats/beatrice-trainer/blob/f34836de014b86956096878aecb8d3b17feaaa0b/trainer.py)の処理をもとに、[PyTorch の推論処理](../server/model_converter/beatrice/network.py)と[連続音声の処理](../server/voice_changer/Beatrice/open_stream.py)を実装しています。トレーナーの MIT ライセンス表示はソースにあります。追加の DLL は不要です。履歴 240 ms、先読み 60 ms、つなぎ目 10 ms を使い、リセット時は入力履歴、合成の位相とノイズ、出力の重なり部分を破棄します。先読みと入出力機器の遅延は RTF に含まれません。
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

## Hybrid Worker

[Beatrice V2 rc.0](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/beatrice.py) は専用セッションのみ。ZIP の場合、[変換モジュール](../server/model_converter/beatrice/portable.py)が選んだ話者の重みを固定長のテンプレートに入れ、メモリ上で ONNX を構築します。テンプレートには話者の重みが含まれません。単体 ONNX は入出力、演算とテンソル形状を含む既知のグラフ構造を照合します。実行には ONNX Runtime または OpenVINO を使用します。PyTorch と公式 DLL は不要です。

1.15.0-rc.5 から OpenVINO CPU（`cpu`）を優先します。ONNX CPU（`ort`）、CUDA FP32、OpenVINO GPU FP32 も選べます。GPU は両ネットワークで同じデバイスを指定し、実行先を照合します。全段階で同じデバイスを許可する必要があります。[OpenVINO 経路](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/beatrice_ov.py)では音高推定と波形生成を分け、間の位相計算を NumPy の FP64 で行います。このため OpenVINO 単独の構成でも利用できます。RVC の推論経路とブロック長は別に保持します。話者、デバイス、ブロック長の変更時は候補で 1 ブロックを処理してから切り替えます。

[Hybrid](hybrid.md) は `rvc-hybrid` として Host に登録した独立 Worker です。VCC、Official と同じランチャーから一つの Worker を選択します。切り替え時は Host を停止し、候補の Worker と空のデータ領域で通信できることを確認してから選択を保存します。モデルの初回推論は通常起動時またはクライアントでの選択時に行います。

新規セットアップでは Hybrid を優先し、保存済みのエンジン選択を維持します。Worker は実行環境、サーバーの許可、モデルの互換性に応じて利用できる構成を提示します。全段 CUDA の各構成では、同じモデルファイル・デバイス種別・GPU 番号・入力形状・精度変換の実行グラフを段階ごとに再利用します。音声の履歴と設定はセッションごとに分離します。

Hybrid は専用の依存関係を持ち、CPU 版と CUDA 版の実行環境やプロファイルを区別します。モデルは共有の `server/model_dir/` に保存します。`library.py` は共通のモデル管理処理を使用し、登録元を `modelFile`、必要に応じて生成したグラフを `hybridFile` に記録します。Official の ONNX アダプターは上流の特徴抽出と音高推定を使用します。移動や削除では各エンジンが最後に選んだスロットの参照も更新します。

`cuda_binding.py` は CUDA Graph が有効な場合に入力形状を固定し、対応する RMVPE の STFT を同じ窓関数の畳み込みにメモリ上で置換します。各グラフは固定アドレスと専用の実行スレッドを使います。グラフの解放後は、デバイスと処理段階の組み合わせごとに空きスレッドを最大 1 本だけ再利用します。セッションや音声バッファーは引き継ぎません。特徴量の受け渡しには各セッション専用の GPU バッファーを使用します。音声の整形、音高履歴、励振信号の生成や SOLA は CPU で処理します。

`catalog.py` がモデルスロットを読み取り、`hybrid_worker.py` がモデルとパラメーターを管理します。`transport.py` は HTTP と PCM v1 の音声履歴をセッション単位で管理します。CPU、CUDA、OpenVINO GPU の共有スレッド方式では特徴抽出と音高抽出のグラフを全セッションで、デコーダーをモデル単位で再利用し、推論リクエスト、F0、SOLA、調整値、処理統計をセッションごとに分離します。`scheduling.py` が最近の処理時間とキュー待ち、メモリの余裕を調べ、新しい接続とモデル切り替えを制御します。切り替え時は音程と RMS 混合を引き継ぎ、話者と検索設定を初期化します。準備後も最初の音声ブロックに成功するまで旧モデルを保持し、失敗時は元に戻します。処理中の異常では該当ブロックを無音にし、音声履歴を破棄して失敗数を増やします。

`engine.py` は明示的なファイルパスと PCM を受け取り、UI やスロット管理には依存しません。`runtime.py` が ContentVec、RMVPE、RVC の各セッションを構築します。`stream.py` は単一ストリームの FIR、音高、励振源、SOLA の履歴を保持します。120 / 200 ms の入力では音高履歴をそれぞれ 35 / 43 フレーム保持し、デコーダーに渡す部分だけ 20 / 28 フレームに切り出します。SOLA は Worker で 1 回だけ適用します。

OpenVINO GPU はデバイス名やメーカーではなく、OpenVINO の列挙結果と各デバイスの精度情報に基づいて選択します。CUDA の番号とは独立しています。`ov_gpu.py` は RVC の補間と相対位置の行列積を GPU 用に整形し、RMVPE の GRUSequence をコンパイルできない場合は対応する固定長の演算に展開します。モデルファイルは変更しません。

CPU のモデル切り替えでは、ファイルと実行条件が一致する共通の特徴抽出・音高モデルを再利用します。OpenVINO の固定形状はブロック長ごとに区別し、推論リクエストはストリームごとに作り直します。`cpu-compact` は可変長の ORT 前処理を共有できるため、ブロック長の変更時もデコーダーだけを再準備します。直前の OpenVINO CPU デコーダーは 1 件だけ、次回の切り替えまたは 30 秒経過まで保持します。音声、音高、SOLA の履歴や検索インデックスは保存しません。

### 入力の強弱と出力ゲイン

同じモデルでも出力ゲインの決め方によって、強く発声した部分と語尾の音量差が変わります。[Legacy](../server/voice_changer/RVC/backend/legacy.py) は入力の実効値をもとに `sqrt(vol)` を出力に掛けます。[Official のアダプター](../server/voice_changer/RVC/backend/upstream.py) にはこの段階の補正がありません。全体のラウドネスをそろえても、短い区間の強弱には差が残ります。

Hybrid では推論後に 10 ms ごとの実効値を 50 ms 幅で平滑化し、対応する入力と変換音の比から補正量を計算します。ゲインをサンプル単位で補間し、増幅は最大 4 倍に制限します。変換音が無音に近い区間では増幅しません。

Hybrid 1.14 から、Intel NPU は OpenVINO を導入した専用モードで試験提供します。起動時の許可とデバイスの検出が必要です。各段階の指定は `mix-n-c-c` などで表し、CPU への暗黙の切り替えは行いません。実機動作と省電力効果は未確認です。共有モードでは NPU を選択できません。

モデルの保存先は共通です。実行可能なスロットと表示専用の情報を分離し、Hybrid では非対応のスロット番号、種類、名前を `unavailableModelSlots` で返します。クライアントはエンジンの対応情報を確認し、非対応のモデルを選択や書き込みの対象から外します。

[次の最適化候補と対応範囲](development/hybrid-next.md)

## 詳細

- [Official 統合仕様](rvc-upstream-integration.md)
- [固定上流の更新手順](rvc-upstream-update.md)
