# Windows で使う

[ホーム](../README.md) · [简体中文](windows-setup.zh-CN.md) · [English](windows-setup.en.md)

## 初回の準備

Windows x64 では `voice-changer-desktop-<version>-windows-x64.zip` を書き込み可能な場所に展開し、`Start.bat` を開きます。すでにサーバーがある場合は [クライアント単体](desktop-updates.md) でも使えます。

<a id="offline-launcher"></a>
<a id="voice-changer-server-gui"></a>
<a id="hybrid-のオフライン導入"></a>
### Server で準備する

1. 「構成」で Python と uv を用意します。ダウンロードは自分で開始します。
2. エンジンを選びます。初めてなら **RVC Hybrid** を選び、不足する依存関係を導入します。手元に完全版 ZIP がある場合は「ZIP から導入」を使えます。
3. Hybrid で RVC を使う場合は「重みを追加」で ContentVec 500 と RMVPE を用意し、サービスを起動します。進捗表示が消え、準備完了になるまで待ちます。

### Client で試す

1. 「モデル管理」で信頼できる RVC v2 の PTH または ONNX、または [Beatrice V2 rc.0 の ZIP](hybrid.md#beatrice) を登録します。PTH の変換環境がない場合は対応する ONNX を使ってください。
2. 変声する声を選び、マイクと出力先を指定します。自分の声を確認するにはモニターにヘッドホンを選びます。
3. 変声を開始します。音が途切れる場合は [速度と音質を調整](hybrid.md) してください。

**PTH を使う場合**　Hybrid は元の PTH と任意の index を残し、初回に ONNX を生成します。デスクトップ版では変換用に VCC Legacy または RVC Official とその依存関係を Server に導入し、Hybrid を選び直してサービスを再起動します。対応する ONNX を直接使う場合はこの作業は不要です。

**別の PC に接続する場合**　登録済みの声を選びます。モデルの登録はサーバー側の PC で行います。

[困ったとき・データの移行](faq.md)

<a id="shared-rvc"></a>
## 複数のクライアントで使う

変声を停止して「専用」を「共有」に切り替えます。同じ PC で別の声を同時に使うには Hybrid の RVC で「新しい共有ウィンドウ」を選びます。上限は 5 接続で、負荷によっては接続できない場合があります。

<a id="native-lan"></a>
## 接続できないとき

両方のポート番号を確認してからクライアントで F5 を押します。別の PC を使う場合は [LAN 接続](server-gui.md) を設定してください。

<a id="コマンドライン"></a>
[ソース版・CLI](windows-reference.md#コマンドライン) · [オフライン導入](windows-reference.md#offline-launcher)


[詳細な手順・技術資料](windows-reference.md)
