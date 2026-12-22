# Windows でのインストール・起動・パッケージ作成

## 動作環境

- Windows x64。対応する ONNX モデルを [Hybrid CPU 版](hybrid.md) で使う場合、NVIDIA GPU は不要です。
- VCC / Official RVC の CUDA 13.0 環境には対応する NVIDIA ドライバーが必要です。Hybrid 1.19.0-rc.2 の PyTorch CUDA も CUDA 13.0 対応ドライバーを使用します。ONNX Runtime CUDA だけを導入する場合は対応する CUDA と cuDNN を別途用意します。
- オンラインで導入する場合はインターネット接続が必要です。[オフラインでの導入](#offline-launcher)には必要なファイルを事前に用意してください。
- CUDA 環境の空き容量の目安は 15 GB 以上です。パッケージ作成には追加の作業領域が必要です。

## まず起動する

> **Beatrice V2 を使う方へ**　本プロジェクトの標準エンジンは、公開トレーナーを参考に独自に実装した CPU 用の `beatrice-open`（PyTorch 実験版）です。オリジナル版 VCClient の推論エンジンは継承していません。現時点では処理性能が大幅に劣るため、Beatrice モデルの常用にはオリジナル版 VCClient を推奨します。

C++ 版は[サーバー管理画面](#voice-changer-server-gui)から起動できます。個別に起動するときは [StartServer.bat](../StartServer.bat) の起動後に [StartClient.bat](../StartClient.bat) を実行します。[変換中の操作と録音方法](https://github.com/yomihime/voice-changer-client/blob/e83e1e6e58771c28fe3843c3f3d258209b71355b/native/README.md#リアルタイムモード)もご覧ください。

ソース版では `git submodule update --init client/frontend hybrid` で Client と Hybrid のソースを取得します。
**配布用のデスクトップ ZIP** では、展開先の `Start.bat` で C++ クライアントとサーバー管理画面を開きます。準備が済んだら管理画面からサービスを起動します。[アプリの追加と更新](desktop-updates.md)も参照してください。

ソース版は初回と更新時に両方のアプリを終了して **Build.bat** を実行します。次回から **Start.bat** で両方の画面を開けます。サーバー管理画面でサービスを開始し、クライアントで接続を確認してから変換を開始します。クライアントを閉じてもサービスは継続します。

| コマンド | 用途 |
| --- | --- |
| `Start.bat` | サーバー管理画面と C++ クライアントを開く。保存済みのローカルポートを使用 |
| `StartServer.bat` | サーバー管理画面だけを開く |
| `StartClient.bat` | C++ クライアントだけを開く。ポートは `--port 18889` で指定可能 |
| `StartServer.bat -Python` | Qt 版の管理画面を開く |
| `StartServer.bat -Console` | 管理対象の Host を前面で起動。Enter で停止 |
| `Start.bat -Tauri` | 従来のローカル Host と Tauri 版を起動 |
| `Start.bat -ClientOnly` | Tauri 版のみ起動 |
| `Start.bat -Port 18889` | ポートを指定して両方を起動 |
| `Start.bat -Browser` | Host と上流互換 UI をブラウザーで開く |
| `Start.bat -DryRun` | 起動先を表示。ダウンロードや起動は行わない |
| `Build.bat` または `Build.bat -Desktop` | C++ 版のデスクトップ ZIP、単体 ZIP、エンジン、署名付き一覧、SHA-256 を作成 |
| `Build.bat -WithTauri` | Tauri 版の EXE とインストーラーも作成 |
| `Build.bat -NativeOnly` | C++ クライアントの ZIP、署名付き一覧と SHA-256 を作成 |

初期状態では `127.0.0.1:18888` で待ち受けます。別の PC から接続するには [LAN 接続](#native-lan) を有効にしてください。既存のサービスは元の起動元で停止します。
Worker の状態は `http://127.0.0.1:18888/api/v1/status`、ログはデータディレクトリ内の `.runtime/launcher/host-18888.log` で確認できます。
Worker が失敗しても診断できるよう Host は稼働を続けます。`ready` はモデルの準備完了や音声出力の確認を意味しません。

管理画面から起動する場合、モデルと設定はデータディレクトリの `server/`、共通ウェイトは `resources/pretrain/` にあります。ソース版のデータディレクトリは `.runtime/offline/` です。従来の `-Tauri` モードでは `server/` と `server/pretrain/` を使います。起動時にウェイトは取得しません。

| 用途 | `pretrain/` 以下のファイル |
| --- | --- |
| Legacy の一般的な HuBERT / ContentVec | `hubert_base.pt`。標準の埋め込みモデルを先にロードするため、上書きする場合も必要です。 |
| Legacy で ContentVec 500 を明示的に選択 | `content_vec_500.onnx`。音声変換モデルの ONNX 対応とは別です。 |
| Applio HuBERT（任意） | `applio_japanese_hubert_base_l12/`、`applio_chinese_hubert_base_l12/`、`applio_korean_hubert_base_l12/` の各フォルダーに `config.json` と `model.safetensors` |
| 日本語 HuBERT / Whisper を使用するモデル | それぞれ `rinna_hubert_base_jp.pt` / `whisper_tiny.pt` |
| RMVPE / RMVPE ONNX | それぞれ `rmvpe.pt` / `rmvpe.onnx` |
| Official の HuBERT | `rvc-upstream-hubert-base/` 内の `config.json`、`preprocessor_config.json`、`pytorch_model.bin` |

互換サーバーでも起動時やモデル読み込み時にサンプルやウェイトを取得しません。使用するモデルに必要なファイルを事前に用意してください。
カスタム `-DataDir` では必要なファイルをその下の `pretrain/` に別途用意してください。
共有する設定やモデルを複数のサーバーから同時に変更しないでください。

RVC の特徴抽出を変更する場合は、C++ 版で変換と原音の直通を止め、Legacy または [Hybrid 1.10 以降](hybrid.md#埋め込みモデルの選択) で対象のモデルを読み込みます。「モデル」→「埋め込み設定」には、必要なファイルがそろい、モデルの入力次元に合う候補が表示されます。「検証して保存」で試験に成功すると、そのスロットにだけ設定が保存されます。[対応する次元と復旧動作](hybrid-reference.md#埋め込みモデルの選択)も確認してください。

テスト時は未使用ポートと新規の空ディレクトリを指定できます。`-DataDir` 指定時は既存サービスを再利用せず、
共通ウェイトの読み取り先もそのディレクトリ内の `pretrain/` になります。相対パスの基準はプロジェクトルートです。
`-ProfileDir` で Client の設定も分離できます。`-Hidden` は `-DenyMedia` と併用してください。

```bat
Start.bat -Port 18889 -DataDir "D:\VC Test\server" -ProfileDir "D:\VC Test\client" -DenyMedia
```

<a id="shared-rvc"></a>
## 複数のクライアントで使う

C++ 版で変声を停止し、「専用」から「共有」に切り替えます。同じ PC で 2 件目を使うときは「新しい共有ウィンドウ」を開いてください。音声履歴、音程、バッファーのリセットはウィンドウごとに独立しています。最大 5 件まで接続できますが、同時に処理できる件数は音声ブロックの長さやモデルで変わります。

- [Hybrid](hybrid.md) では対応する RVC v2 モデルで、クライアントごとに音色や推論設定を選べます。LAN 共有には管理者の許可が必要です。
- VCC と独立版 Official RVC のエンジン 1.1.0 以降では、同じ PC で現在の PTH スロットを共有できます。専用モードで CUDA、RMVPE、入出力 48 kHz を設定してから、サーバー側の音声デバイス、録音と原音直通を停止します。音程と、読み込み済みのインデックスの検索率を個別に調整できます。モデルやデバイスを切り替えるには全員が変声を停止してください。

### 共有で接続できないとき

1. 専用モードの変換とサーバー側の音声デバイスを停止し、クライアントで F5 を押します。モデルの登録やブロック長の変更は全員の停止後に行います。
2. Hybrid ではサーバーの「共有セッション」で使用数と待ち時間を確認します。他の人が変換中の場合は読み込み済みのモデルと構成を選んでください。よく使う構成は[推論ポリシー](hybrid.md#inference-policy)で事前に読み込めます。
3. 別の PC から使う場合は [HTTPS でペアリング](#native-lan) し、サーバーの「共有セッション」で「LAN 共有」を許可します。サーバーを再起動した場合はもう一度許可してください。

## ソース版の初回準備

サーバーは Python と依存関係を `.runtime/` と `.venv/` に用意します。
推論環境をダウンロードして準備するには `scripts\windows\install-windows.bat` を実行してください。
初回はダウンロードと CUDA 検証に時間がかかります。インターネット接続のない環境では、依存関係を含む配布用 ZIP を利用してください。

**C++ 版** には Visual Studio C++ Build Tools（x64）、Windows SDK、CMake 3.24 以上、Ninja、テスト用の Python 3.10 以上が必要です。`StartClient.bat` はビルド済み EXE を開きます。`Build.bat` は両方のアプリを更新します。クライアント単体を開発する場合は、クライアントを終了してから `client\frontend\native\Build.bat` を実行してください。開発用の出力先は `client/frontend/build/native-x64/` です。配布用の `Build.bat -NativeOnly` は `.runtime/native-release-x64/` で別途ビルドし、CTest に合格した Release 版を ZIP にまとめます。Node.js、Rust、CUDA は不要です。

**Tauri 版** の初回ビルドには Node.js 24.20 以降の 24.x、npm 11、Rust 1.94 以降 (MSVC x64)、
Visual Studio C++ Build Tools と Windows SDK が必要です。
`.runtime/node-v24.20.0-win-x64`、`.runtime/cargo`、`.runtime/rustup` の既存ツールを優先し、
なければ PATH 上の環境を使用します。Tauri CLI がなければ `npm ci` を実行します。
Client の実行には WebView2 Runtime が必要です。起動時のビルドや依存パッケージの取得は行いません。初回とソース更新後は `Build.bat -ClientOnly` を実行してください。HTTP の既定ポート 80 は指定できません。

## 従来の直接起動

`scripts/windows/` に従来の起動コマンドをまとめています。以下は Host を経由しない既存サーバーの例です。
`-Lan` は明示的に全インターフェースへ公開します。LAN 用の HTTPS、allowed-origins を確認してください。

```bat
scripts\windows\start-windows.bat -- -p 18889
scripts\windows\start-windows.bat -- --skip-downloads
scripts\windows\start-client-windows.bat -Port 18889 -Lan
scripts\windows\start-client-windows.bat -SkipDownloads -NoBrowser
```

## 独立した新フロントエンドの開発

2.1.4-alpha 由来の新フロントエンドは
[voice-changer-client](https://github.com/yomihime/voice-changer-client) で管理します。
このリポジトリでは `client/frontend` を Git submodule として参照します。
Server のインストール、起動、パッケージ作成には子モジュールの取得もビルドも不要です。
ブラウザ用の[互換 UI](legacy-client-layout.md)は `client/demo/dist/` に収録しています。

```powershell
git submodule update --init client/frontend hybrid
cd client/frontend
npm ci
npm run build
npm run dev
```

接続設定と必要な Node 環境は新リポジトリの README を参照してください。
ブラウザ出力は新リポジトリ内の `dist/` に置きます。デスクトップ版は Tauri 2 の EXE / NSIS インストーラーとして独立してビルドします。EXE を開くと localhost:18888 を先に確認し、失敗時はアドレスを入力できます。既存 VCC の制御は集中アダプターで変換します。詳細は [TAURI.md](https://github.com/yomihime/voice-changer-client/blob/e83e1e6e58771c28fe3843c3f3d258209b71355b/TAURI.md) を参照してください。

## Voice Changer Server GUI

Windows では [StartServer.bat](../StartServer.bat) から C++ 版を開きます。ソース版の初回は `Build.bat -NativeServer` を実行してください。モデルと設定の保存先は `.runtime/offline/server/`、共通ウェイトは `.runtime/offline/resources/pretrain/` です。従来のソース版とは独立しています。初回は[エンジンを導入](#offline-launcher)し、サーバーを起動したら `StartClient.bat` で接続します。

右上の「中 / JA / EN」または「設定」から、簡体字中国語・日本語・英語を切り替えられます。表示言語、テーマ、ウィンドウを閉じるときの動作は選択時に自動保存されます。ダウンロード元やプロキシの変更は「取得設定を保存」で確定します。

起動時からタスクトレイにアイコンが表示されます。「×」を押すと、トレイに格納するか終了するかを選べます。格納するとサービスは継続し、終了するとこの画面から起動したサービスだけが停止します。「次回から確認しない」を選んだ後も、「設定」またはトレイの右クリックメニューで「毎回確認」に戻せます。

### Python / Qt 版を手動で使う

`StartServer.bat -Python` で Qt 版を開きます。以下は Qt 版の操作です。
表示言語はシステムに従い、非対応の言語では日本語を使います。「起動設定」→「環境設定」で言語とテーマを変更すると自動保存されます。ログやライセンス本文は原文で表示します。

以下は簡体字中国語での表示例です。「启动服务」を押すとローカル Host と推論プロセスが起動します。準備ができたら「打开 C++ 客户端」または「网页版」を選択します。「启动设置」で準備完了時の自動起動を選べます。初期設定ではどちらも自動で開きません。

C++ 版には現在のポートを渡します。初回は `client\frontend\native\Build.bat` を実行してください。サーバー配布版では別途用意した `VoiceChangerNative.exe` を起動用 BAT と同じディレクトリに置きます。サーバーを停止してもクライアントは終了しません。

通知領域にアイコンがある場合、管理画面の「×」はウィンドウを隠します。サービスはそのまま動作します。終了するにはアイコンを右クリックして「退出控制台」を選び、この画面から起動したサービスの停止を確認します。

推論プロセスの起動失敗や異常終了時には「Host / Worker」ログを確認してください。この画面で起動した Host であれば「重启推理进程」で推論プロセスだけを起動できます。変換中だった場合はクライアントから変換を開始し直してください。

「启动设置」の右上にある ⓘ から、動作環境、プロジェクトと主要な GUI ライブラリのバージョンやライセンスを確認できます。

「控制台」では PC 全体の CPU、メモリと NVML の GPU 0 の使用率、VRAM を 2 秒ごとに表示します。GPU 0 は推論デバイスと異なる場合があります。別欄の平均・P95 推論時間、失敗回数、確保済み VRAM は Worker の報告値です。音声デバイスとバッファの遅延は含みません。未取得の値は「—」になります。

「运行日志」で検索すると更新が一時停止します。「继续更新」で再開できます。「环境检查」では依存パッケージのバージョン、Worker、重みファイル、C++ 版の有無を確認できます。サービスを停止し、「验证 CUDA 和 ONNX」を押すと合成データで GPU 動作を検証します。

ソース版では同じ仮想環境を使う他のプロセスを閉じてから「修复依赖…」を選べます。確認後に uv が不足分とバージョンの異なる依存パッケージをロックファイルに合わせてインストールし、再検証します。数 GB の通信が発生する場合があります。ドライバーや重みは対象外です。ポータブル版は完全な配布パッケージから復元してください。

UI は PyQt6 / qfluentwidgets のコミュニティ版を使用し、設定、プロセス管理、
トレイ、ログ表示を提供します。新 Tauri Client とは別のサービス管理アプリです。

Qt の依存関係は `server/requirements/windows-gui.lock`、Host は `host/requirements.txt` と `server/requirements/windows-cuda.lock` 内の該当項目で固定しています。
ソース版で Python や GUI ライブラリが不足する場合、確認画面で同意したときだけ Python、uv、Host と GUI の依存パッケージを取得します。サーバーの起動操作では推論環境を導入しません。
ポータブル版には Qt ランタイム、plugins と依存ライセンスを含みます。
GPLv3 / 商用ライセンスの条件と構成の詳細は [Server GUI](server-gui.md) を参照してください。

```powershell
.venv\Scripts\python.exe scripts/server_gui.py --self-test
.venv\Scripts\python.exe scripts/server_gui.py --preview .runtime/server-gui-fluent-preview.png
```

この確認は UI のみを実行し、推論サービス、モデル、音声入力は起動しません。
旧 `scripts/server-gui.ps1 -SelfTest` 入口も Python の確認へ転送します。
表示設定は `.runtime/server-gui/settings.json`、管理画面と CLI で共有するポートと LAN 設定はデータディレクトリの `state/listener.json` に保存します。
管理画面は既に動作中のサービスを検出した場合、そのサービスの停止や再起動を行いません。LAN の設定を変更するには、先に起動元からサービスを停止してください。

`.venv` は単独で移動しないでください。ソースディレクトリを移動した場合は環境を作り直すか、下記のポータブルパッケージを使用してください。

<a id="native-lan"></a>
### C++ 版を別の PC から接続する

以下は信頼できる LAN 内の 2 台で HTTPS とペアリングを使う手順です。[外部からの接続](server-gui.md)には HTTPS とペアリングが必要です。不特定多数には公開しないでください。サーバーの Python 環境、モデルとウェイトは先に用意してください。既に同じポートで動作中のサービスがあれば、そちらの起動元で停止するか、別のポートを選びます。

1. [StartServer.bat](../StartServer.bat) を開き、「ネットワーク」で「LAN 接続を許可」を有効にします。サーバー PC のプライベート IPv4 とポートを選び、保存します。Qt 版では「起動設定」で指定します。通常はクライアントのマイクと出力を使います。サーバー側の実機も操作する場合だけ Server Device の遠隔操作を許可します。
2. 管理画面からサービスを開始し、接続先と証明書を確認します。選択した IP は HTTPS、同じ PC の `127.0.0.1` は HTTP です。保存した IP が使えない場合はアドレスを選び直してください。
3. 自己署名の場合は、表示された `server.cer` **だけ**をクライアント PC に渡します。`Get-FileHash .\server.cer -Algorithm SHA256` の値とサーバー画面の指紋を別経路で照合し、発行元と用途を確認した場合だけ Windows の現在のユーザーの信頼済みルートに登録します。信頼設定は自動変更しません。秘密鍵と `password.dpapi` は渡さないでください。不要になった証明書は同じ指紋を確認して信頼を解除します。
4. 「ペアコードをコピー」で `IP:ポート 接続コード` をコピーし、信頼できる経路で渡します。C++ 版の右上のポート番号または歯車 →「サーバー接続と音声デバイス」→「リモート接続コードを貼付」を押し、接続先を確認します。コードはクライアント設定に保存されません。
5. 接続コードの再発行、ペアリングの解除、サービスの再起動で以前のコードは無効になります。サーバー側で実行中の音声処理は別途停止してください。次回からローカルだけに戻す場合はサービスを停止し、LAN を無効にして保存します。

接続コードを持つユーザーは音声の変換、モデルの選択とパラメーターの変更ができ、モデル名・設定・パス情報・デバイス名を参照できます。コードをログやスクリーンショットで公開しないでください。モデルの登録・削除・ダウンロード、Worker の再起動は LAN から行えません。自動生成した証明書の有効期間は 365 日です。再発行時はサービスを停止し、`%LOCALAPPDATA%\VoiceChanger\LAN\<IP>` の対象フォルダーを退避してから再起動し、新しい指紋を照合してください。

### 実行環境のチェック

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows.ps1 -Action check
```

Legacy / Official のモジュール読み込み、リサンプリング、HTTPS 証明書の生成、Torch CUDA 演算、ONNX CUDA セッションを確認します。モデルの音質や音声デバイス、長時間動作の確認は別途必要です。初回は Numba のコンパイルに時間がかかる場合があります。

<a id="offline-launcher"></a>
## 軽量版とオフラインプラグイン

Windows x64 では、次のどちらか一方を短い書き込み可能なパス（例 `C:\VC`）に展開します。ほかの版の起動用 ZIP と同じフォルダーに上書きしないでください。

| 管理画面 | 最初に開くファイル | Host 用 Python |
| --- | --- | --- |
| `voice-changer-server-native-<version>-windows-x64.zip` | `VoiceChangerServer.exe` | 画面を開いた後、取得方法を選択 |
| `voice-changer-launcher-windows-x64.zip` | `StartServer.bat` | 同梱 |

ネイティブ版は Python がなくても開けます。コンポーネント画面で CPython 3.12.14 x64 のダウンロード、指定の `install_only_stripped.tar.gz` の読み込み、または既存の `python.exe` の利用を選んでください。既存の Python を使う場合、専用の仮想環境がその場所を参照します。元の Python を移動しないでください。修復もこの画面から行えます。

新規セットアップでは Hybrid を優先して案内します。既存の選択やモデルは引き継ぎます。Hybrid 1.19.0-rc.2 で標準の RVC v2 PTH を直接使う場合は [PyTorch CUDA](hybrid.md#runtime) を選びます。対応する ONNX を NVIDIA GPU で使う場合は [Hybrid の品質と速度](hybrid.md#全段-cuda-の品質と速度) を参照してください。

VCC 3.0.0 は従来の `vcc` と同じ枠に入ります。標準の RVC v2 PTH と RMVPE なら、まずは 200 ms で試してみてください。GPU では DirectML、CPU では CPU 版の処理を使います。ZIP 名の `cuda` は従来の処理と共有する実行環境を指します。更新前のバージョンが残っていれば、サービス停止後にコンポーネント画面で VCC だけを戻せます。

1. 信頼できる `vcc-engine-…zip`、`rvc-official-engine-…zip`、`rvc-hybrid-engine-…zip` のいずれかを用意します。実行コードを含むため、配布元の `SHA256SUMS` と照合してください。
2. 対応する実行環境 ZIP がある場合は、エンジン ZIP と一緒に `packages\` に置いてエンジンをインストールします。既に一致する環境があればそれを再利用します。
3. 実行環境がない場合は、先に uv を用意します。管理画面でエンジン ZIP を選び、依存パッケージの件数、取得先、必要なダウンロード量を確認します。取得を開始し、生成された wheel 入り ZIP を別途インストールしてください。起動、スキャン、インストール、モデル変更の際に不足ファイルを自動取得することはありません。
4. ウェイトを個別に取得するか `resources\pretrain\` に置き、サーバーを起動します。クライアントでモデルを登録してください。

VCC の標準構成は `hubert_base.pt` と `rmvpe.onnx` を使います。独立版 Official RVC は RVC の PTH と対応する RVC v2 ONNX を扱い、`rmvpe.pt` と `rvc-upstream-hubert-base\` 配下の `config.json`、`preprocessor_config.json`、`pytorch_model.bin` を使用します。[Hybrid](hybrid.md) は標準の RVC v2（32 / 40 / 48 kHz）に対応し、`content_vec_500.onnx` と `rmvpe.onnx` を使います。3 種類のエンジンを同時にインストールできます。サーバーを停止してから、使用するエンジンを一つ選びます。切り替え時は新しい Worker の応答を確認します。モデルは共通で、設定は VCC の `stored_setting.json` 、Official の `stored_setting.rvc-official.json`、Hybrid の `stored_setting.rvc-hybrid.json` に分かれます。

データ保存先は通常、起動用 ZIP の展開先です。モデルは `server\model_dir\`、サーバー設定は `server\stored_setting.json` に保存されます。更新はサーバーを停止してから「更新…」を選びます。Python のバージョン、依存関係のロックと環境のリビジョンが一致すれば、エンジンの ZIP だけで更新できます。起動確認に失敗すると現在の版が残ります。「前の版に戻す…」では環境と更新前の設定も復元されます。モデルと共通ウェイトはそのまま残ります。旧形式の環境一体型プラグインも利用できます。

### コマンドライン

配布版のサーバーフォルダーで `StartServer.bat -Console` を実行すると、Enter キーで停止できます。自動化には `vcctl.bat` を使います。ソース版では `.venv\Scripts\python.exe scripts\vcctl.py` に読み替えてください。

LAN を管理する場合は、サービスを停止してからアドレスを設定します。次の例では `192.168.1.10` を実際のアドレスに置き換えてください。接続コードを含む出力はログに残さないでください。

```powershell
.\vcctl.bat lan get
.\vcctl.bat lan set --ip 192.168.1.10 --port 18888 --server-device off
.\vcctl.bat host start
.\vcctl.bat lan pair
```

再発行は `lan rotate`、解除は `lan disconnect` です。終了時は `host stop`、次回以降もローカル専用にするには `lan set --ip off` を実行します。設定を保存せず一度だけローカル専用で起動するには `host run --local-only` を使います。

コンポーネントの準備は以下のように PowerShell で実行します。計画ファイルには新しい名前を指定してください。

```powershell
.\vcctl.bat doctor --offline --no-input --json
.\vcctl.bat components scan --offline --json
.\vcctl.bat install plan --package packages\vcc-engine-3.0.0-windows-x64-cuda.zip --out offline-plan.json --offline --no-input --json
$job = .\vcctl.bat install apply --plan offline-plan.json --offline --no-input --json --background | ConvertFrom-Json
.\vcctl.bat operations wait --id $job.operation_id --timeout 600 --no-input --json
```

各コマンドの `ok` が `true` であることを確認してから次に進みます。候補が複数ある場合は `install plan` に `--runtime <環境のZIP>` を指定します。エンジンと環境の ZIP はそれぞれ `--sha256` と `--runtime-sha256` で検証できます。バックグラウンドで起動した Host は同じデータ保存先の `host stop` で停止できます。`verify` は Worker との通信とモデルの準備状態を表示します。

```powershell
.\vcctl.bat host start --port 18888 --json --no-input
.\vcctl.bat verify --level protocol --port 18888 --json --no-input
.\vcctl.bat host stop --port 18888 --json --no-input
```

### 依存パッケージの取得と移行

`recipes plan` はローカルで計画を作成します。内容を確認し、取得を開始する場合だけ `recipes fetch` を実行します。出力先には未使用のファイル名を指定します。

```powershell
$engine = "packages\vcc-engine-3.0.0-windows-x64-cuda.zip"
.\vcctl.bat recipes plan --package $engine --out dependencies.json --json
.\vcctl.bat recipes fetch --package $engine --plan dependencies.json --out engine-with-wheels.zip --online
```

移行時は、サーバーを停止して使用中のエンジンをエクスポートします。移行先で起動用 ZIP と Host 用 Python を用意し、移行ファイルを読み込みます。wheel から構築した環境では uv が必要です。検証済みの uv アーカイブがキャッシュにない場合は別途用意してください。個人の設定、プロキシ情報、録音、モデル、共通ウェイトは移行用 ZIP に含まれません。

```powershell
.\vcctl.bat engines list
.\vcctl.bat engines select rvc-official
.\vcctl.bat bundle export --out D:\transfer\engine.zip
```

移行先では、エクスポート時の SHA-256 も照合できます。

```powershell
.\vcctl.bat bundle import --package D:\transfer\engine.zip --sha256 <SHA-256> --offline
```

### Hybrid のオフライン導入

1.3.0 以降では、軽量 ZIP から[推論コンポーネント](hybrid.md#推論コンポーネントの選択)を選んで、必要な wheel だけを含む ZIP を作成できます。ダウンロードできる PC で準備し、導入先に ZIP をコピーしてください。Python、uv、モデルと共通ウェイトは別途用意します。

以下は ONNX Runtime CUDA のみを使う例です。Hybrid 1.19.0-rc.2 で PyTorch CUDA のみを使うには、両方のコマンドで `cuda-only` を `torch-cuda` に変更します。[ランタイムの組み合わせ一覧](hybrid-reference.md#推論コンポーネントの選択)を参照してください。`plan` と `fetch` には同じ `--variant` を指定します。`plan` では通信しません。依存関係とダウンロード量を確認してから、必要な場合のみ `--online` を付けて取得します。

```powershell
$engine = ".\rvc-hybrid-engine-1.6.0-windows-x64-cpu.zip"
.\vcctl.bat recipes plan --package $engine --variant cuda-only --out hybrid-plan.json --json
.\vcctl.bat recipes fetch --package $engine --variant cuda-only --plan hybrid-plan.json --out hybrid-cuda-only.zip --online
```

CPU 版は `Build.bat -HybridOnly -WheelDir <フォルダー>`、CUDA 版は `Build.bat -HybridCudaOnly -WheelDir <フォルダー>` で作成します。それぞれ `server/requirements/windows-hybrid.lock`、`windows-hybrid-cuda.lock` に対応する wheel 一式を用意してください。GPU ドライバーや CUDA、cuDNN は同梱されません。

### 軽量版をビルドする

ソース版の Windows CUDA と GUI の依存関係を用意し、用途に応じてビルドします。生成先は `dist\` です。ネイティブ版には Visual Studio の x64 C++、CMake、Ninja と `.runtime/native-deps/json/nlohmann/json.hpp`（nlohmann/json 3.12.0 の単一ヘッダー）が必要です。

| 用途 | コマンド | 出力 |
| --- | --- | --- |
| Windows ネイティブ版 | `Build.bat -NativeServer` | 起動用 ZIP（Python・Qt なし） |
| 軽量版と 3 種類のエンジン | `Build.bat -Lightweight` | ネイティブ版の起動用 ZIP とエンジン ZIP 3 個 |
| Python / Qt 版のみ | `Build.bat -PythonLauncher` | Python と Qt を含む起動用 ZIP |
| ローカルのオフライン導入用 | `Build.bat -Offline` | Host 用 Python を含むネイティブ版、VCC、Official、実行環境の ZIP。`-HybridWheelDir <フォルダー>` を付けると Hybrid CPU 版と uv も同梱 |
| インストール済み環境から移行 | `Build.bat -Bundle -DataDir C:\VC` | 現在のエンジンと実行環境をまとめた ZIP |

Qt 版の起動用 ZIP には Qt の管理画面と Host を動かす専用の Python が含まれます。PythonWin、IDLE、Tcl/Tk は省いています。初回の音声変換には別途、対応する推論環境が必要です。実行環境の ZIP や wheel を同梱したパッケージはローカルで作成し、GitHub Releases には掲載しません。個別に作成する場合は `-LauncherOnly`（ネイティブ版）、`-PluginOnly`（VCC）、`-OfficialOnly`（Official RVC）、`-HybridOnly`（Hybrid CPU 版）、`-RuntimeOnly` を指定します。

### ローカルの wheel から環境を作る場合

通常の実行環境 ZIP には uv は不要です。代わりにすべての依存パッケージを含むエンジンを作るには、`Build.bat -PluginOnly -WheelDir C:\VC\wheels` を使用します。ソース配布物から作成した wheel など、標準ロックに対象の SHA-256 がない場合は、信頼できるビルド元が検証した全依存分のロックを `-WheelLock C:\VC\wheels.lock` で指定します。パッケージ名とバージョンは標準ロックと一致する必要があります。

互換性のある導入済み環境や実行環境 ZIP がない場合、同梱の wheel から専用の仮想環境を作ります。起動用 ZIP の Python と、起動用フォルダー内またはデータ保存先で管理する uv を優先します。足りないツールは `install apply` に `--uv`、`--python` で絶対パスを指定できます。対応する組み合わせは Windows x64 の CPython 3.12.14 と uv 0.12.7 です。システム環境の変更や自動ダウンロードは行いません。仮想環境は元の Python のパスに依存するため、移動先で使う場合は新しいフォルダーで再作成してください。

### uv を準備する

サーバーを停止し、起動用フォルダーで `vcctl.bat tools plan uv` を実行すると、対象のバージョン、保存先、キャッシュの有無を確認できます。必要な場合だけ、次のいずれかを実行してください。

| 操作 | コマンド |
| --- | --- |
| キャッシュだけで導入・修復 | `vcctl.bat tools install uv --offline` |
| 手元の公式 ZIP を使う | `vcctl.bat tools install uv --archive C:\VC\uv-x86_64-pc-windows-msvc.zip --offline` |
| キャッシュにない場合に公式配布元から取得 | `vcctl.bat tools install uv --online` |

ZIP と実行ファイルの SHA-256 を確認してからデータ保存先に配置します。`--data-dir` を使う場合は、エンジンを導入するときも同じ保存先を指定してください。

### PTH 変換を追加する

PTH から ONNX への変換が必要で、変換環境がない場合は、サービスを停止して「構成」→「PTH 変換」を選びます。準備済みなら既存の環境を使えます。Hybrid 1.19.0-rc.2 の PyTorch CUDA で直接読み込む場合、別の変換ツールは不要です。対応する ONNX や Beatrice ZIP の登録には不要です。

コマンドラインでは Python と uv の準備後に `vcctl.bat converter install --online` を実行します。確認済みの依存ファイルがすべてキャッシュにある場合は `--offline` を使えます。導入後はサービスを起動し、Server と同じ PC の Client で登録してください。[モデル形式別の準備](windows-setup.md#pth)

### コンポーネントのダウンロード設定

管理画面の「コンポーネントのダウンロード」で取得先を選択できます。既定は公式配布元です。Qt 版の Python は起動用 ZIP に含まれます。「Python アーカイブを取得」または「uv を確認して取得」を押したときだけ、不足分をダウンロードします。Qt 版では Python アーカイブはキャッシュに保存し、使用中の Python は置き換えません。中止後に再度ボタンを押すと、配布元が対応していれば途中から再開します。

| 対象 | 既定 | 選択できる別の配布元 |
| --- | --- | --- |
| Python | Astral | GitHub、中国科学技術大学、南京大学 |
| uv | Astral の GitHub Releases | Astral CDN |
| Python パッケージ | PyPI | 清華大学、中国科学技術大学、Alibaba Cloud、上海交通大学、Kakao |
| CUDA 版 PyTorch | PyTorch の専用インデックス | CUDA のバージョンに合わせて固定 |

「指定プロキシのみ」では、HTTP または HTTPS の URL とポートを指定します。認証情報を含む URL は使用できません。プロキシが使えない場合は直接接続せずに停止します。設定はデータ保存先の `state\downloads.json` に保存され、システムのネットワーク設定や音声通信には影響しません。

コマンドごとに `--source` と `--proxy` で変更できます。`--proxy` を指定するとそのプロキシだけを使います。`--proxy-only` は保存済みのプロキシを必須にします。次の例では利用中のプロキシのポートに合わせてください。

```powershell
.\vcctl.bat tools install uv --online --proxy http://127.0.0.1:7890
.\vcctl.bat tools plan python --source nju
.\vcctl.bat tools fetch python --online --proxy-only
```

### VCC の共通ウェイトを準備する

軽量版に VCC を導入した後、サーバーを停止し、起動設定の「コンポーネントのダウンロード」で必要なファイルだけを選びます。既定の検出器は `rmvpe.onnx` を使用します。PyTorch 版 RMVPE には `rmvpe.pt` を選びます。インストールやモデル切り替えだけでダウンロードが始まることはありません。既存のファイルは上書きしません。

CLI では `resources plan` で配布元、サイズ、SHA-256、キャッシュの状態を確認できます。手元のファイルを使う場合は `--archive`、配布元から取得する場合は `--online` を指定します。

```powershell
.\vcctl.bat resources plan hubert_base.pt
.\vcctl.bat resources install hubert_base.pt --archive D:\weights\hubert_base.pt --offline
.\vcctl.bat resources install rmvpe.onnx --online
```

## ポータブルパッケージを作成する

ルートで **Build.bat** を実行します。ビルドごとに `dist/windows-日時/` を新規作成し、既存の配布物を保持します。

各リポジトリの最新ブランチを試すときは `Build.bat -Latest`、以前の組み合わせでビルドするときは `Build.bat -Tag v1.0.0-rc.2` を使います。どちらも作業中のソースを切り替えず、`dist/snapshot-windows-日時/` にローカル版を作成します。[バージョン別のソース一覧と使い方](../releases/sources/README.md)

| ファイル | 内容 |
| --- | --- |
| `voice-changer-desktop-<version>-windows-x64.zip` | C++ クライアントとサーバー管理画面、共通の起動用 BAT |
| `desktop.json` | 単体 ZIP とエンジンを取得・検証するための署名付き一覧 |
| `voice-changer-server-native-<version>-windows-x64.zip` | C++ 版の管理画面、Host、管理ツール |
| `vcc-engine-…zip`、`rvc-official-engine-…zip`、`rvc-hybrid-engine-…zip` | 各エンジンのコードと依存関係の定義 |
| `voice-changer-native-<version>-windows-x64.zip` | C++ 版の `VoiceChangerNative.exe` と `licenses/VoiceChangerNative/` 内のライセンス・第三者表記 |
| `voice-changer-client.exe` | Tauri 版（`-WithTauri` または `-ClientOnly`） |
| `Voice Changer Client_*_x64-setup.exe` | Tauri 版の NSIS インストーラー（同上） |
| `SHA256SUMS` | 生成ファイルの SHA-256 |

各 ZIP の作成後にファイル名と SHA-256 を照合します。サーバー用の配布ファイルにユーザーモデル、設定、録音、共通ウェイト、CUDA 環境は含まれません。

**クライアント** は C++ 版の ZIP を展開して `VoiceChangerNative.exe` を実行します。Tauri 版を使う場合は `voice-changer-client.exe` を選びます。

**サーバー** は [軽量版の手順](#offline-launcher) に従って管理画面を開き、使用するエンジンをインストールします。

対象を絞る場合は、サーバーだけなら `-ServerOnly`、C++ 版だけなら `-NativeOnly`、Tauri 版だけなら `-ClientOnly` を指定します。`-DryRun` は出力予定を表示するだけです。

```bat
Build.bat -Desktop
Build.bat -ServerOnly
Build.bat -NativeOnly
Build.bat -ClientOnly
Build.bat -DryRun
scripts\windows\build-windows.bat --output dist\vcclient-test.zip
```

Official RVC の実機受入では、通常のモデルスロットを選択してから次のツールを
使います。デバイス試験はサーバー側のマイク→変換→出力コールバックを監視し、
途中で chunk サイズを変更します。LAN 試験は loopback ではなくサーバーの LAN
アドレスを指定し、複数の PCM shape を実時間ペースで送信します。

```powershell
python server/tools/soak_rvc_runtime.py device `
  --duration 600 --json test-output\device-soak.json

python server/tools/soak_rvc_runtime.py lan `
  --wav server\test.wav --duration 600 `
  --json test-output\lan-soak.json `
  --url http://192.168.1.10:18888
```

レポートには初回パケット観測、推論回数、P50/P95、エラー、shape 切替、
CUDA allocated/reserved/peak の推移が保存されます。同一 PC の LAN NIC を使う
場合だけ `--same-host-lan-interface` を付け、別端末試験と区別してください。

ビルドはソース環境で実行してください。ポータブルパッケージは起動と環境チェックに対応しています。

## 依存ライブラリの方針

起動時にライブラリを自動更新することはありません。

Python の全依存バージョンと SHA-256 は `server/requirements/windows-cuda.lock`、ツールのバージョンとダウンロード検証値は `scripts/runtime-versions.json` に記録しています。

| 項目 | 採用バージョン | 互換性について |
| --- | --- | --- |
| Python | 3.12.14 | Legacy で使用する fairseq の Windows wheel に合わせています。 |
| Torch / torchaudio | 2.11.0 + CUDA 13.0 | 対応する組み合わせを使用します。 |
| ONNX Runtime GPU | 1.29.0 | CUDA 13 環境でセッションを実行して確認します。 |
| NumPy / SciPy / librosa | 2.5.2 / 1.18.1 / 1.0.0 | 数値計算と音声処理の依存を更新します。 |
| Transformers | 5.16.1 | 既存の Official HuBERT の呼び出しを使用し、vendor のアルゴリズムは変更しません。 |
| fairseq | fairseq-fixed 0.12.3.1 | CPython 3.12 の Windows wheel を提供するサードパーティー互換版です。Meta 公式の新バージョンや fairseq2 ではありません。 |
| Hydra / OmegaConf | 1.3.2 / 2.3.0 | fairseq-fixed の固定依存に合わせています。 |
| pyworld | 0.3.5 | 0.3.6 には CPython 3.12 の Windows wheel がないため、利用者側でのコンパイルを避けています。 |
| Node.js | 新 Client の開発環境に従う | Server の導入・互換 UI のコピーには不要です。 |

参考：[PyTorch](https://docs.pytorch.org/get-started/locally/)、[torchaudio](https://docs.pytorch.org/audio/stable/installation.html)、[ONNX CUDA](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html)、[fairseq-fixed](https://pypi.org/project/fairseq-fixed/)、[互換版ソース](https://github.com/JackismyShephard/fairseq)、[pyworld](https://pypi.org/project/pyworld/)、[Node.js](https://nodejs.org/dist/v24.20.0/)。

Legacy HuBERT の読み込みでは、既知の fairseq Dictionary メタデータのみを局所的に許可します。Torch の weights-only 制限をプロセス全体で無効にしません。別形式の checkpoint が読み込めない場合は、その内容を確認して個別に対応してください。

互換 UI は `client/demo/dist` から `.runtime/frontend` にコピーし、以前の出力は `.runtime/frontend-backup-*` に残します。新 Client の依存・ロックファイルは独立リポジトリで管理します。

## 更新・トラブルシューティング

- Python の更新：`server/requirements/windows-cuda.in` を編集し、lock を再生成します。環境チェックと実モデルの確認後に反映してください。lock のバージョンやハッシュだけを手作業で書き換えないでください。
- フロントエンドの更新：新 Client は独立リポジトリでビルド・テストします。上流互換 UI の更新は上流の原版 dist を確認して反映し、旧 demo/lib に独自修正を追加しません。
- ダウンロード失敗：ターミナルのエラーと接続先を確認して再実行してください。検証に失敗したキャッシュは削除して取得し直し、ハッシュ検証は無効にしないでください。
- GPU チェック失敗：選択した CUDA バージョンにドライバーと GPU が対応しているか確認してください。CPU への暗黙の切り替えは行いません。
- インストール中断：ビルドと環境チェックがすべて成功した後にだけ完了マーカーを書きます。再実行して続行できます。
- モデルと設定：依存ライブラリを再インストールしても、既存のモデルと設定ディレクトリは消去しません。
- ポート使用中：起動は失敗コードを返して終了します。別のポートを指定するか、そのポートを使用しているアプリケーションを終了してください。
