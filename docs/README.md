# ドキュメント

この fork の利用・保守手順は、以下を参照してください。主な対象は Windows / NVIDIA GPU と RVC です。

## 利用する

- [Windows のインストール・起動・パッケージ作成](windows-setup.md)
- [VCClient の紹介と保守方針](../README.md)
- [C++ 版のモデル管理・埋め込み設定・変声・録音](https://github.com/yomihime/voice-changer-client/blob/fa5f8fd721264582793c764400780a0c3fbf6724/native/README.md)
- [Tauri 版の接続・音声設定](https://github.com/yomihime/voice-changer-client/blob/fa5f8fd721264582793c764400780a0c3fbf6724/TAURI.md)
- [サーバー管理画面の起動・表示言語・障害時の復旧](windows-setup.md#voice-changer-server-gui) / [ログ・環境チェックの詳細（中国語）](server-gui.md)

## 開発・保守する

- [現在の構成と開発方針](architecture.md)
- [Official RVC の統合仕様（英語）](rvc-upstream-integration.md)
- [Official RVC の更新手順](rvc-upstream-update.md)
- [独立クライアント voice-changer-client](https://github.com/yomihime/voice-changer-client)
- [既存 Server 用の互換 UI](legacy-client-layout.md)
- [上流コードの固定バージョンと変更点](../third_party/rvc/UPSTREAM.md)

統合仕様は実装上の詳細を保持しています。新規の案内は日本語を基本とします。

## ディレクトリ案内

| 場所 | 内容 |
| --- | --- |
| `client/frontend/` | 独立リポジトリの Git submodule。開発・ビルドはその中で実行。C++ 版はローカル Host、Tauri 版は既存 VCC と 2.x に対応 |
| `client/demo/` | 上流原版の互換 UI と配布済み dist。fork 独自変更は撤回 |
| `client/lib/` | 上流原版のブラウザ音声処理、通信、React hooks |
| `host/` | ローカル API、Worker の監視と状態配信 |
| `server/` | VCC Worker、既存 API、音声処理、モデル管理、推論バックエンド |
| `third_party/rvc/` | 固定した Official RVC の推論コード |
| `scripts/`、ルートの Windows `.bat` | 現行のインストール・起動・検証・パッケージ作成 |
| `docs/` | 現行ドキュメントと資料索引 |
| `docs/archive/` | 上流説明、旧 README、翻訳、Notebook |
| [docs/archive/tutorials/](archive/tutorials/README.md) | 上流の旧操作チュートリアル |
| [legacy/](../legacy/README.md) | 旧 Recorder、Docker、学習環境、シェルスクリプト |
| `reverse_engineering/` | 復元時の資料。通常起動・配布の対象外 |

## ローカルの生成物

`.runtime/`、`.venv/`、`build/`、`dist/` は実行環境・ビルド・配布物です。モデルや設定は [Windows ガイド](windows-setup.md)の保存先に従います。これらはソースコードではありません。

## 過去の資料

[アーカイブ一覧](archive/README.md)を参照してください。上流のリリース番号・対応モデル・配布先は、本 fork の実装や検証範囲とは区別します。
