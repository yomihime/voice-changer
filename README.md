# VCClient

日本語 · [简体中文](README.zh-CN.md) · [English](README.en.md)

<img src="scripts/server_gui/voice-changer.png" width="96" alt="Voice Changer">

Windows 用のリアルタイムボイスチェンジャーです。好きな声を選んでマイクの音声を変換したり、WAV ファイルで仕上がりを試したりできます。

![Client で音声機器、推論時間、バッファーの推移を確認](docs/images/live-ja.png)

<details>
<summary>モデル管理、推論設定、Server、製品情報の画面を見る</summary>

モデル名や負荷は表示例です。

**モデル管理**

![モデル管理](docs/images/models-ja.png)

**推論設定**

![推論設定](docs/images/compute-ja.png)

**Server の構成**

![Server の構成](docs/images/components-ja.png)

**Client の製品情報**

![Client の製品情報](docs/images/client-about-ja.png)

**Server の製品情報**

![Server の製品情報](docs/images/server-about-ja.png)

</details>

Windows x64 · [v0.1.0-alpha.1 · Pre-release](https://github.com/yomihime/voice-changer/releases/tag/v0.1.0-alpha.1)　｜　[配布物の選び方](docs/desktop-updates.md) · [困ったとき](docs/faq.md)

## はじめての変声

**Windows x64 の PC 1 台で使うなら、Desktop ZIP ひとつで始められます。** 音声モデルは別途ご用意ください。

1. [配布ページ](https://github.com/yomihime/voice-changer/releases) の [`voice-changer-desktop-0.1.0-alpha.1-windows-x64.zip`](https://github.com/yomihime/voice-changer/releases/download/v0.1.0-alpha.1/voice-changer-desktop-0.1.0-alpha.1-windows-x64.zip) を展開し、`Start.bat` を開きます。
2. **Server** の初期設定に沿って、Python と uv、**RVC Hybrid**、必要な重みを用意します。ダウンロードは手動です。
3. サービスを起動し、**Client** の「モデル管理」でモデルを登録します。マイクと出力先を選んで変声を開始します。

RVC v2 の **PTH** を使う場合は、起動前に Server の「構成」で [PTH 変換](docs/windows-setup.md#pth) を追加します。対応する ONNX ならこの手順は不要です。

[初回セットアップ](docs/windows-setup.md) · [音質と速度の比較](docs/development/voice-score.md) · [更新方法](docs/desktop-updates.md)

## ゲーム用 PC と変声用 PC を分ける

1 台で使うときは Client と Server を同じ PC で起動します。ゲーム用 PC の負荷を減らしたいときは、マイクとヘッドホンはそのままで、[Server を同じ LAN 内の別の PC で起動](docs/server-gui.md)できます。

![Client がマイク音声を HTTPS で別の PC に送り、Host を介して Worker が変換した音声を受け取る](docs/images/lan-ja.svg)

[Client](https://github.com/yomihime/voice-changer-client) で声と出力先を選びます。Server では Host が接続を管理し、Worker が音声を変換します。[Hybrid](https://github.com/yomihime/voice-changer-hybrid) では [複数の Client で 1 つの Worker を共有](docs/server-gui.md#shared-lan)できます。エンジンは個別に[更新・復元](docs/desktop-updates.md)できます。

<a id="shared-mode"></a>
## 使い方を選ぶ

| やりたいこと | ガイド |
| --- | --- |
| PTH を読み込む | [PTH 変換の準備](docs/windows-setup.md#pth) |
| 声や処理速度を調整する | [Hybrid の設定](docs/hybrid.md) |
| 別の PC で変換する | [サーバーと LAN 接続](docs/server-gui.md) |
| 複数の声を同時に使う | [共有モード](docs/windows-setup.md#shared-rvc) |
| ソースから起動する | [開発者向け資料](docs/README.md#development) |

[Beatrice V2 rc.0](docs/hybrid.md#beatrice) は Hybrid 1.15.0 で ZIP のまま使えます。既定では OpenVINO CPU を優先します。内蔵 GPU は「推論設定」で OpenVINO GPU を選んでください。従来の独自エンジンは処理負荷が高いため、そちらを使う場合は [オリジナル版 VCClient](https://github.com/w-okada/voice-changer) をおすすめします。

本プロジェクトは w-okada 氏の VCClient を基に [yomihime](https://github.com/yomihime) が独自に保守する fork です。[ドキュメント一覧](docs/README.md) · [クライアント](https://github.com/yomihime/voice-changer-client) · [ライセンス](LICENSE)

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
