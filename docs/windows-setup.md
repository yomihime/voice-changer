# Windows で使う

[ホーム](../README.md) · [简体中文](windows-setup.zh-CN.md) · [English](windows-setup.en.md)

## 初回の準備

Windows x64 では `voice-changer-desktop-<version>-windows-x64.zip` を書き込み可能な場所に展開し、`Start.bat` を開きます。すでにサーバーがある場合は [クライアント単体](desktop-updates.md) でも使えます。

Client と Server はシステムの言語に合わせて起動します。日本語・簡体字中国語・英語以外の場合は日本語になります。言語、明るさ、配色は各アプリの「設定」で変更でき、次回も引き継がれます。

<a id="offline-launcher"></a>
<a id="voice-changer-server-gui"></a>
<a id="hybrid-のオフライン導入"></a>
### Server で準備する

1. 「構成」で Python と uv を用意します。ファイルの取得は手動です。
2. 「エンジンを取得」で **RVC Hybrid** を選び、「ZIP から導入」でインストールします。足りないパッケージは「依存関係を導入」から後で追加できます。
3. RVC を使う場合は ContentVec 500 と RMVPE の重みを用意します。Beatrice だけなら不要です。

<a id="pth"></a>
### モデルに合わせて選ぶ

| 手元のファイル | サービスを起動する前に |
| --- | --- |
| RVC v2 PTH | 「構成」→「PTH 変換」を選びます。✓ が付いていればそのまま使えます。 |
| 対応する RVC v2 ONNX | 変換環境は不要です。 |
| [Beatrice V2 rc.0 ZIP](hybrid.md#beatrice) | 初めてなら OpenVINO を導入し、CPU を選びます。 |

PTH 変換を追加すると CPU 用パッケージを最大約 149 MiB 取得します。Legacy や Official の導入は不要です。Hybrid は登録時に ONNX を作成し、元の PTH と任意の index を残します。

### Client で試す

1. Server でサービスを起動します。準備ができたら、同じ PC の Client で「モデル管理」を開き、利用許可のあるモデルを登録します。
2. 変声する声を選び、マイクと出力先を指定します。自分の声を確認するにはモニターにヘッドホンを選びます。
3. 変声を開始します。音が途切れる場合は [速度と音質を調整](hybrid.md) してください。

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
