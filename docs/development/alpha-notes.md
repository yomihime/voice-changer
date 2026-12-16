# VCClient v0.1.0-alpha.1

Windows x64 向けのポータブル版です。マイクの声をリアルタイムで変換できます。推論を別の PC に任せることもできます。

## ダウンロード

- **初めて使う方**　[voice-changer-desktop-0.1.0-alpha.1-windows-x64.zip](https://github.com/yomihime/voice-changer/releases/download/v0.1.0-alpha.1/voice-changer-desktop-0.1.0-alpha.1-windows-x64.zip) を展開し、`Start.bat` を開きます。
- **LAN のサーバーに接続する方**　Client 単体の [voice-changer-native-0.1.0-alpha.1-windows-x64.zip](https://github.com/yomihime/voice-changer/releases/download/v0.1.0-alpha.1/voice-changer-native-0.1.0-alpha.1-windows-x64.zip) を選びます。
- **推論用 PC**　Server 単体の [voice-changer-server-native-0.1.0-alpha.1-windows-x64.zip](https://github.com/yomihime/voice-changer/releases/download/v0.1.0-alpha.1/voice-changer-server-native-0.1.0-alpha.1-windows-x64.zip) を選びます。

Server の「構成」で Python、uv、エンジンと必要なファイルを用意します。モデルは別途ご用意ください。ダウンロードは手動です。RVC v2 の PTH を読み込む場合は「PTH 変換」を追加できます。対応する ONNX をお持ちの場合は不要です。

[初回セットアップ](https://github.com/yomihime/voice-changer/blob/v0.1.0-alpha.1/docs/windows-setup.md) · [简体中文](https://github.com/yomihime/voice-changer/blob/v0.1.0-alpha.1/docs/windows-setup.zh-CN.md) · [English](https://github.com/yomihime/voice-changer/blob/v0.1.0-alpha.1/docs/windows-setup.en.md)

## エンジン

標準は Hybrid 1.15.0 です。RVC v2 と Beatrice V2 rc.0 に対応します。RVC Official 1.2.0 と VCC Legacy 1.2.0 も選べます。NPU と ROCm は試験対応です。

この Alpha は未署名です。配布元と [SHA256SUMS](https://github.com/yomihime/voice-changer/releases/download/v0.1.0-alpha.1/SHA256SUMS) を確認してからご利用ください。既存環境とは別のフォルダーに展開してください。モデルや音声は利用条件を確認したものをお使いください。
