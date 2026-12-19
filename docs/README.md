# 使い方

[ホーム](../README.md) · [简体中文](README.zh-CN.md) · [English](README.en.md)

- [はじめてのセットアップ](windows-setup.md)
- [PTH・ONNX・Beatrice の準備](windows-setup.md#pth)
- [声とランタイムの選び方](hybrid.md#runtime) · [音切れ対策](hybrid.md#埋め込みモデルの選択)
- [みんなで変声する](server-gui.md#shared-lan)
- [サーバーの起動と LAN 接続](server-gui.md)
- [アプリの追加と更新](desktop-updates.md)
- [困ったとき・データの移行](faq.md)
- [音質と速度の比較](development/voice-score.md) · [简体中文](development/voice-score.zh-CN.md) · [English](development/voice-score.en.md)
- [Hybrid の処理速度と音質の改善](development/hybrid-optimizations.md)

<a id="development"></a>
## 開発・保守

[ビルドと CLI](windows-reference.md) · [Hybrid リファレンス](hybrid-reference.md) · [音声合成と性能の分析](development/hybrid-next.md) · [Server 詳細（中文）](server-reference.zh-CN.md)

- [現在の構成と開発方針](architecture.md)
- [Windows 版の配布単位と更新方針](development/release-plan.md) · [初回 Alpha のビルドと検証](development/alpha.md)
- [Official RVC の統合仕様（英語）](rvc-upstream-integration.md)
- [Official RVC の更新手順](rvc-upstream-update.md)
- [Hybrid 推論エンジン](https://github.com/yomihime/voice-changer-hybrid) · [ビルド手順](https://github.com/yomihime/voice-changer-hybrid/blob/main/BUILD.md)
- [独立クライアント voice-changer-client](https://github.com/yomihime/voice-changer-client)
- [既存 Server 用の互換 UI](legacy-client-layout.md)
- [上流コードの固定バージョンと変更点](../third_party/rvc/UPSTREAM.md)

統合仕様は実装上の詳細を保持しています。新規の案内は日本語を基本とします。

## ディレクトリ案内

| 場所 | 内容 |
| --- | --- |
| `client/frontend/` | 独立リポジトリの Git submodule。開発・ビルドはその中で実行。C++ 版はローカル Host と LAN 接続、Tauri 版は既存 VCC と 2.x に対応 |
| `client/demo/` | 上流原版の互換 UI と配布済み dist。fork 独自変更は撤回 |
| `client/lib/` | 上流原版のブラウザ音声処理、通信、React hooks |
| `native-server/` | Windows 用 C++ サーバー管理画面 |
| `host/` | ローカル API、LAN 接続、セッション管理、Worker の監視と状態配信 |
| `hybrid/` | 独立した Git サブモジュール。Hybrid Worker、ストリーム処理、RVC v2 と Beatrice の推論 |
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
