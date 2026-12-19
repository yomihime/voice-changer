# Windows 版の配布方針

[Beta 1 の準備](beta1.md) · [ビルド・署名・復旧](../updates-reference.md) · [利用者向けの選び方](../desktop-updates.md)

## Beta から正式版へ

| バージョン | 目的 | 配布先 |
| --- | --- | --- |
| `v0.2.0-beta` | Beta 1。Hybrid 1.16.0、実行環境の選択、署名付き更新一覧 | Preview |
| `v0.3.0-beta` | Beta 2。配布・移行と初回セットアップの改善 | Preview |
| `v0.4.0-beta` | Beta 3。Hybrid 1.17.0 の独立配布、短いブロックと同時接続の改善 | Preview |
| `v1.0.0-rc.1` | Hybrid 1.18.0-rc.1 と音声処理・更新の最終確認 | Preview |
| `v1.0.0` | 最初の正式版 | Stable |

Beta 2 までの作業は、共通ビルド（B0）、更新チャンネルと移行（B1）、Hybrid の独立配布（B2）、初回案内と更新画面（B3）、診断と復旧（B4）、実機・長時間の確認（B5）、配布物と案内の最終確認（B6）の順で進めます。

RC では利用者向けの新機能を見送ります。操作方法や出力の仕様を変えない内部の性能改善は、音質・遅延・互換性の回帰確認を条件に取り込めます。

## ローカルでの配布準備

直近の配布に使った `desktop.json` を指定します。Beta 1 のときだけ Alpha 1 の原本と同じフォルダーに Legacy と Official の ZIP が必要です。以降は署名済みの一覧を使います。チャンネルをまたぐ場合も配布番号は共通です。同じ一覧から複数の版を同時に公開しないでください。

```powershell
# 計画の確認のみ
.\Release.bat v1.0.0-rc.1 --previous .\previous\desktop.json
# ローカルでビルドし、公開鍵で検証
.\Release.bat v1.0.0-rc.1 --previous .\previous\desktop.json --build --notes "RC 1"
# 配布時のソースと公開鍵を使って再確認
.\Release.bat v1.0.0-rc.1 --previous .\previous\desktop.json --verify .\dist\windows-xxxx
```

通常の開発には引き続き `Build.bat` を使います。`Release.bat` はタグ作成・アップロード・公開を行いません。変更のないエンジンは URL、配布番号、日時を引き継ぎます。Hybrid のバージョンが上がった場合だけ新しい軽量 ZIP を作成します。

### Hybrid だけを配布する場合

Hybrid の `VERSION` を更新し、参照するコミットを確定します。前回と同じバージョンは再配布できません。

```powershell
.\Release.bat hybrid --previous .\previous\desktop.json --build --notes "Hybrid の更新"
.\Release.bat hybrid --previous .\previous\desktop.json --verify .\dist\windows-xxxx --stage .\out\new-release
```

`--stage` は検証した ZIP、署名付き一覧、ハッシュを新しいフォルダーにリポジトリとタグ別にまとめます。デスクトップ版にも使えます。Hybrid は `voice-changer-hybrid`、アプリは `voice-changer` に配置し、公開 URL から取得できることを確認してから `updates` の一覧を切り替えます。Beta 1 の Hybrid 1.16.0 は元の URL のままです。

Preview 版は Preview のみ、正式版は Stable と Preview の両方に反映します。別チャンネルにより新しい一覧があるときは、両方の最大値を超える `--sequence` を計画・ビルド・検証で共通に指定してください。

## ダウンロード画面

**推奨は Windows x64 デスクトップ版の 1 リンク。** LAN 用 Client と Server 単体版はその下に置く。エンジンの ZIP は手動導入用として折りたたみ、通常は Server の「構成」から選んでもらう。初回のダウンロード量には Python、uv、実行環境やモデルを含めない。サービスの起動、ダウンロード、更新確認は独立した操作にする。

| 利用方法 | 最初に入手するもの | 準備 |
| --- | --- | --- |
| 1 台で変換 | Desktop | 展開後に `Start.bat`。Server で必要なものだけを導入 |
| 別の PC のサービスを使う | Client | 接続先を設定。ローカルの推論環境は不要 |
| 専用機でサービスを提供 | Server | 環境とエンジンを準備し、必要なら LAN を有効化 |
| オフライン | 事前に用意したローカル一式 | 通信できる PC で組み立てて移す。公開対象から除外 |

### 展開後の主要ファイル

```text
Start.bat
Client/
  VoiceChangerNative.exe
  update.exe
  desktop-app.json
  licenses/
Server/
  VoiceChangerServer.exe
  update.exe
  desktop-app.json
  StartServer.bat
  vcctl.bat
  packages/
  scripts/
  _support/
```

Desktop にエンジンや単体 ZIP を入れ子にしない。各アプリの単体 ZIP と同じファイルを収録する。単体版も相互起動と手動更新を行えるよう、両方のフォルダーに同じ `update.exe` を入れる。アップデーター専用のダウンロードは設けない。

## 初回の公開

デスクトップ版は Client と Server をまとめた配布用 ZIP。各アプリに同梱する `update.exe` が起動と手動更新を担当する。案内の先頭にデスクトップ版のリンクを置く。通常はこの ZIP だけを展開し、Server の「構成」から使うエンジンと依存関係を手動で取得する。クライアントのソースと履歴は引き続き独立して管理する。

| 配布物 | 用途 |
| --- | --- |
| `voice-changer-desktop-<version>-windows-x64.zip` | 初回用。Client、Server と両方を開く Start.bat |
| `voice-changer-native-<version>-windows-x64.zip` | LAN 利用と Client の単体更新 |
| `voice-changer-server-native-<version>-windows-x64.zip` | サーバー専用機と Server の単体更新 |
| `rvc-hybrid-engine-<version>-windows-x64-cpu.zip` | 推奨の軽量エンジン。ファイル名の cpu は初期構成。対応する依存関係を別途選択できる |
| `vcc-engine-<version>-windows-x64-cuda.zip` | Legacy は 1 回だけ公開し、以降は初回の更新一覧から参照する |
| `rvc-official-engine-<version>-windows-x64-cuda.zip` | 固定した上流コードと本プロジェクトの接続処理を含む軽量エンジン |
| `desktop.json` | 単体アプリ 2 種とエンジン 3 種の更新一覧。初回用 ZIP は一覧に含めない |
| `SHA256SUMS` | その回に配布する ZIP と一覧の照合 |

ZIP 名にはバージョンを入れる。OS や CPU に依存する場合はプラットフォームとアーキテクチャも含める。ローカル版のアプリには `0.0.0-local` を使用する。

エンジンのバージョンは個別に管理する。環境入り ZIP、wheel 一式、学習済み重み、ユーザーのモデルや設定、録音、開発用の鍵は公開対象外。オフライン用の完全版は必要な利用者がローカルで組み立てる。配布前に各エンジンの同梱物と第三者の許諾・表示条件を確認する。

## 何を個別に更新するか

- **[Hybrid](https://github.com/yomihime/voice-changer-hybrid)** は独立したリポジトリで管理する。[変換モジュール](hybrid-next.md)は現リポジトリ内で管理し、RVC の変換コードを同梱する。PTH 変換には任意の CPU 専用環境を追加できる。元の PTH と任意の index は保存し、変換した ONNX は再生成可能な派生ファイルとして扱う。
- **Official** は[上流からの再構築](../rvc-upstream-update.md)に対応。並行処理、入出力、機器管理、必要な互換処理は本プロジェクトで保守する。
- **Beatrice V2 rc.0** の ONNX 処理と重みを含まないテンプレートは、初回は Hybrid に同梱する。1.15.0 から OpenVINO CPU が優先され、内蔵 GPU も選べる。従来の PyTorch 版 `beatrice-open` は Legacy にのみ同梱して初回で更新を終了する。Hybrid は ONNX 版を使う。将来独立して配布する場合は、Hybrid と互換性を確認できる任意コンポーネントとして扱う。公式 DLL、音声モデル、学習機能は同梱しない。
- **CUDA、OpenVINO、ROCm** は実行環境。デバイスごとのエンジン ZIP を増やさない。ROCm は試験提供で、標準の Windows 用依存関係には含めない。
- **独立したエンジン** は別の Worker、互換性管理、単独での更新・復帰が必要になったときに追加する。現行の更新ツールは上表の 5 ID だけを受理する。未知の ID を加えると既存アプリが一覧全体を拒否する。

## バージョンと配布先の設計案

初回は親リポジトリの `v<desktop-version>` に単体 ZIP とエンジンを集約する。Client は親が参照するコミットからビルドする。リリースノートには対応する Client のコミット、各エンジンのバージョンと互換条件を記載する。Client 側に同じ ZIP を再掲しない。

初回の Alpha は未署名。ZIP の SHA-256、サイズ、ファイル一覧と展開先を検証する。取得は利用者の操作で始まり、確認時に未署名であることを表示する。署名版とは一覧の形式と取得先を分ける。初回は [v0.1.0-alpha.1](https://github.com/yomihime/voice-changer/releases/tag/v0.1.0-alpha.1) とし、[公開手順](alpha.md)に従って固定 URL の一覧を最後に更新する。

## 差分配布

`desktop.json` の schema 2 は一覧の世代と各項目の配布番号を分ける。エンジンの更新時は対象 ZIP と一覧、`SHA256SUMS` だけを用意する。変更のない Client、Server、他のエンジンは URL、ハッシュ、版、配布番号を維持する。旧 schema 1 を読むときは一覧の番号を各項目の初期値とする。

| 更新対象 | 手順 |
| --- | --- |
| Desktop | 前回一覧を指定して両アプリと合本を作る |
| Hybrid | サブモジュールの `VERSION` と固定コミットから軽量 ZIP を作成 |
| Official | 固定コミットを再構築。最新 HEAD は検証用の候補として分離 |
| Legacy と Beatrice-open | 初回の固定 URL を保持。タグ、リリース、アセットを削除・上書きしない |
| 更新一覧 | ZIP の配置後に公開。定期的な再生成は不要 |

更新・復元はサービス停止中に行う。各エンジンの直前の導入状態と設定を別々に保持する。新しい候補は Host と Worker の検査が成功してから反映する。詳細は [ビルド手順](../updates-reference.md) を参照。

### 公開候補の確認

- 開発用の `0.0.0-local`、空の配布 URL、依存環境入り ZIP は公開しない。初回の Legacy は `VC_VCC_RELEASE=first` で生成し、初回の更新一覧を保管する。
- ZIP の整合性と `SHA256SUMS` を照合し、更新一覧と両アプリの `desktop-app.json` を検証する。Desktop 内の Client と Server を対応する単体 ZIP とファイル単位で照合する。
- 新規導入、更新を見送った起動、署名の異なる ZIP の拒否、更新中断からの復帰、旧版の設定・モデル保持を確認する。
- 公開後は利用者と同じ URL で一覧と各 ZIP を再検証する。差し替えが必要なら新しいバージョンと配布番号を使う。同じ URL の ZIP を上書きしない。
