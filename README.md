# VCClient

<img src="scripts/server_gui/voice-changer.png" width="96" height="96" alt="Voice Changer Server">

Windows 向けのリアルタイム変声アプリです。C++ 版では、自分の PC または LAN 上のサーバーで RVC モデルを使って声を変換できます。複数のウィンドウで同じサーバーを使う場合は、[共有モード](#shared-mode)を選んでください。

## はじめに

Windows で両方のアプリを使う場合は、`voice-changer-desktop-windows-x64.zip` を書き込み可能な場所に展開し、同梱の `Start.bat` を開きます。クライアントとサーバー管理画面が開きます。初回はサーバーの「構成」で Python とエンジンを準備してください。新規セットアップでは [Hybrid](docs/hybrid.md) を最初に案内します。48 kHz の RVC v2 F0 ONNX に対応し、対応する CUDA 環境では品質と速度を 5 段階で選べます。OpenVINO が検出した GPU も、サーバーで許可すると選べます。PTH をそのまま使う場合は VCC（Legacy）または Official を選んでください。既に選んだエンジンは変更しません。ダウンロードは項目ごとに自分で開始します。

[初回の準備・オフライン移行](docs/windows-setup.md#offline-launcher) ・ [片方だけ使う場合とアプリの更新](docs/desktop-updates.md)

モデルと共通ウェイトは別途用意してください。[Windows の準備とモデルの配置](docs/windows-setup.md) にインストール手順があります。ソースから使う場合は、リポジトリのルートで次のコマンドを実行してクライアントも取得します。

```bat
git submodule update --init client/frontend
```

| 目的 | ルートで実行するファイル |
| --- | --- |
| C++ 版をビルド・更新し、配布用 ZIP を作成 | [Build.bat](Build.bat) |
| サーバー管理画面とクライアントを開く | [Start.bat](Start.bat) を実行し、管理画面でサービスを開始 |
| サーバー管理画面だけを開く | [StartServer.bat](StartServer.bat) |
| クライアントだけを開く | [StartClient.bat](StartClient.bat) |
| 別の PC から接続 | 管理画面の「ネットワーク」でアドレスとポートを指定し、[証明書と接続コード](docs/windows-setup.md#native-lan)を確認 |
| 自動化・コンソール起動 | `StartServer.bat -Console` または [vcctl](docs/windows-setup.md#コマンドライン) |
| Tauri 版とサーバーを同時に起動 | `Start.bat -Tauri` |
| C++ クライアントのポータブル ZIP を作成 | `Build.bat -NativeOnly` |
| C++ 版のサーバー管理画面だけをビルド | `Build.bat -NativeServer` |
| Windows 版サーバーと VCC、Official RVC、Hybrid のエンジン ZIP を作成 | `Build.bat -Lightweight` |
| Python / Qt 版を手動で利用 | `StartServer.bat -Python` または `Build.bat -PythonLauncher` |
| 実行環境を含むオフライン導入用 ZIP 一式を作成 | `Build.bat -Offline` |
| 使用中のエンジンと実行環境を移行用 ZIP に書き出す | `Build.bat -Bundle -DataDir C:\VC` |
| Tauri 版 EXE とインストーラーも作成 | `Build.bat -WithTauri` |

起動時、接続確認時、モデルの読み込み時に依存パッケージやウェイトを自動取得しません。ソース版のネイティブ管理画面は `.runtime/offline/` のプラグインを使用します。従来のソース版で推論を使う前に `scripts/windows/install-windows.bat` を実行してください。Linux で環境を自分で用意する場合は [Python 版の起動方法](docs/server-gui.md#linux-源码入口)を参照してください。

**サーバー管理画面**　「クライアントを開く」でローカルのクライアントを起動できます。自動起動の設定は Python 版で利用できます。推論が止まったときは、[管理画面の使い方](docs/windows-setup.md#voice-changer-server-gui)に沿ってログと環境を確認し、必要に応じて Worker だけを再起動できます。

**C++ 版**　ポータブル ZIP は書き込み可能な場所に展開して `VoiceChangerNative.exe` を実行します。ソースからの初回ビルドには Visual Studio の C++ ビルド環境が必要です。F5 で接続を確認し、「模型设置」でモデルを選んで F6 で適用します。「实时变声」でマイクと出力先を確認してから変換を開始します。トレイに格納しても変声・録音は継続します。[操作ガイド](https://github.com/yomihime/voice-changer-client/blob/e83e1e6e58771c28fe3843c3f3d258209b71355b/native/README.md) ではバッファーの調整や RVC の埋め込み設定も説明しています。

**サーバー側の音声デバイス**　C++ 版の歯車から「サーバー接続と音声デバイス」を開きます。サーバー側で開始した音声はクライアント終了後も続きます。終了するには同じ画面から明示的に停止してください。

**Tauri 版**　「音声設定」で実行デバイスを確認し、「Client Device」で入力・主出力・モニターを選んで「変換を開始」を押します。モニターの初期音量は 0 です。ファイル入力では再生終了後も「変換を停止」を押してください。[Tauri の起動オプション](https://github.com/yomihime/voice-changer-client/blob/e83e1e6e58771c28fe3843c3f3d258209b71355b/TAURI.md) も参照してください。

クライアントを終了してもサーバーは動作を続けます。サーバーを止めるには、管理画面で停止するか、起動したコンソールで Enter を押します。

<a id="shared-mode"></a>
### 1 台のサーバーを複数人で使う

C++ 版で変声を停止し、画面下の「専用」を「共有」に切り替えます。同じ PC で 2 つ目を開くときは「新しい共有ウィンドウ」を選びます。各ウィンドウで音程や入出力を設定し、リアルタイム変声またはファイル変換を開始してください。

| エンジン | 共有できる範囲 | 接続先 |
| --- | --- | --- |
| [Hybrid](docs/hybrid.md#複数のクライアントで変声する) | 対応する ONNX モデルと推論設定を個別に選択 | 同じ PC、または共有を許可した LAN |
| VCC（Legacy / Official）・独立版 Official RVC | CUDA で読み込み済みの同じ PTH モデル | 同じ PC |

共有は最大 5 件です。処理が追いつかない場合は新しい接続を制限します。専用モードやサーバー側の音声デバイスと同時には使えません。[準備と接続できないときの確認事項](docs/windows-setup.md#shared-rvc) を参照してください。

### 日本語表示に切り替える

初期表示はどちらも簡体字中国語です。「界面语言」で「日本語」を選ぶと、以降は日本語で表示されます。

| アプリ | 設定の場所 | 保存先 |
| --- | --- | --- |
| サーバー管理画面 | 「启动设置」→「使用偏好」 | `.runtime/server-gui/settings.json` |
| C++ 版 | 変換を停止し、右上の歯車を開く | 実行ファイルの隣の `config/client.json` |

簡体字中国語・日本語・英語の選択と、テーマ（システムに従う・ライト・ダーク）はアプリごとに自動保存されます。各画面の ⓘ から動作環境とライセンスを確認できます。

> **Beatrice V2 を使う方へ**　本プロジェクトの標準エンジンは、公開トレーナーを参考に独自に実装した CPU 用の `beatrice-open`（PyTorch 実験版）です。オリジナル版 VCClient の推論エンジンは継承していません。現時点では処理性能が大幅に劣るため、Beatrice モデルの常用にはオリジナル版 VCClient を推奨します。

## この fork について

本リポジトリは、w-okada 氏の [VCClient / voice-changer](https://github.com/w-okada/voice-changer) を基に、[yomihime](https://github.com/yomihime) が独自に保守・開発する fork です。

- Windows / NVIDIA GPU を優先し、RVC の音質・遅延・安定性の改善を目指します。
- 既存の Legacy と RVC 公式実装を利用する Official を提供します。Official の変更は入出力などの必要な調整にとどめ、上流の推論処理をできるだけ維持します。
- 原作者の 2.1.4-alpha 配布版の使い勝手を参考に、デスクトップ起動、依存環境の導入、ポータブル配布を整備します。
- [Hybrid](docs/hybrid.md) は 48 kHz の RVC v2 F0 ONNX を扱う独立した Worker です。サーバーの管理画面で環境を選び、共通のネイティブクライアントでモデルを管理できます。CPU 版は PyTorch を必要としません。

旧 Docker・学習・録音ツールは [legacy/](legacy/README.md) にまとめています。既存のブラウザー版と新しいデスクトップ版の関係は [互換 UI の構成](docs/legacy-client-layout.md) を参照してください。

## ドキュメント

- [デスクトップ版 voice-changer-client](https://github.com/yomihime/voice-changer-client)：`client/frontend` 子モジュールで参照し、開発・ビルド・Tauri 2 パッケージ作成はそのリポジトリ内で行います。
- [インストール・起動・パッケージ作成](docs/windows-setup.md)
- [ドキュメント一覧・ディレクトリ案内](docs/README.md)
- [現在の構成と開発方針](docs/architecture.md)
- [上流の紹介・リリース情報](docs/archive/upstream-readme.md) / [翻訳・旧開発手順](docs/archive/README.md)

上流の配布物や対応表は、この fork のリリース・動作保証とは区別してください。

## Acknowledgments

- [立ちずんだもん素材](https://seiga.nicovideo.jp/seiga/im10792934)
- [いらすとや](https://www.irasutoya.com/)
- [つくよみちゃん](https://tyc.rei-yumesaki.net/)

```
  本ソフトウェアの音声合成には、フリー素材キャラクター「つくよみちゃん」が無料公開している音声データを使用しています。
  ■つくよみちゃんコーパス（CV.夢前黎）
  https://tyc.rei-yumesaki.net/material/corpus/
  © Rei Yumesaki
```

- [あみたろの声素材工房](https://amitaro.net/)
- [れぷりかどーる](https://kikyohiroto1227.wixsite.com/kikoto-utau)

## 利用規約

- リアルタイムボイスチェンジャーつくよみちゃんについては、つくよみちゃんコーパスの利用規約に準じ、次の目的で変換後の音声を使用することを禁止します。

```

■人を批判・攻撃すること。（「批判・攻撃」の定義は、つくよみちゃんキャラクターライセンスに準じます）

■特定の政治的立場・宗教・思想への賛同または反対を呼びかけること。

■刺激の強い表現をゾーニングなしで公開すること。

■他者に対して二次利用（素材としての利用）を許可する形で公開すること。
※鑑賞用の作品として配布・販売していただくことは問題ございません。
```

- リアルタイムボイスチェンジャーあみたろについては、あみたろの声素材工房様の次の利用規約に準じます。詳細は[こちら](https://amitaro.net/voice/faq/#index_id6)

```
あみたろの声素材やコーパス読み上げ音声を使って音声モデルを作ったり、ボイスチェンジャーや声質変換などを使用して、自分の声をあみたろの声に変換して使うのもOKです。

ただしその場合は絶対に、あみたろ（もしくは小春音アミ）の声に声質変換していることを明記し、あみたろ（および小春音アミ）が話しているわけではないことが誰でもわかるようにしてください。
また、あみたろの声で話す内容は声素材の利用規約の範囲内のみとし、センシティブな発言などはしないでください。
```

- リアルタイムボイスチェンジャー黄琴まひろについては、れぷりかどーるの利用規約に準じます。詳細は[こちら](https://kikyohiroto1227.wixsite.com/kikoto-utau/ter%EF%BD%8Ds-of-service)

## 免責事項

本ソフトウェアの使用または使用不能により生じたいかなる直接損害・間接損害・波及的損害・結果的損害 または特別損害についても、一切責任を負いません。
