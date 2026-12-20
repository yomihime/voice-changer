# VCClient

日本語 · [简体中文](README.zh-CN.md) · [English](README.en.md)

<img src="scripts/server_gui/voice-changer.png" width="96" alt="Voice Changer">

今日は、どんな声で「おかえり」って言ってみる？

VCClient は Windows 用のリアルタイムボイスチェンジャーです。マイクでそのままおしゃべりしたり、短い WAV でいくつかの声を聴き比べたり。お気に入りの声を、ゆっくり探してみてね。

Windows x64 · [v1.0.0-rc.1 · Pre-release](https://github.com/yomihime/voice-changer/releases/tag/v1.0.0-rc.1)　｜　[配布物の選び方](docs/desktop-updates.md) · [困ったとき](docs/faq.md)

**[Desktop ZIP をダウンロード](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.1/voice-changer-desktop-1.0.0-rc.1-windows-x64.zip)** · [使い方](docs/README.md) · [しくみ](docs/architecture.md)

[RC 1 の変更点](docs/development/rc1-notes.md#ja)　Client と Server を更新したら、Server の「構成」で Hybrid も **1.18.0-rc.1** に更新してください。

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

## まずは、ひとこと

Windows x64 の PC が 1 台なら、**Desktop ZIP** に Client と Server がそろっています。使いたい声のモデルは、利用が許可されているものをひとつ用意してくださいね。

1. [配布ページ](https://github.com/yomihime/voice-changer/releases) の [`voice-changer-desktop-1.0.0-rc.1-windows-x64.zip`](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.1/voice-changer-desktop-1.0.0-rc.1-windows-x64.zip) を展開し、`Start.bat` を開きます。
2. **Server** の「構成」で Python、uv、**RVC Hybrid** と必要な重みを準備します。必要なものを選んでから、手動でダウンロードしてください。
3. サービスを起動し、**Client** の「モデル管理」で声を追加します。マイクと出力先を選んだら、モニターをヘッドホンにして、音量は小さめに。変声を始めて「おかえり」と言ってみてね。

対応する NVIDIA GPU で標準の RVC v2 PTH を使うなら、まず **PyTorch CUDA** を選んでね。

[初回セットアップ](docs/windows-setup.md) · [音質と速度の比較](docs/development/voice-score.md) · [更新方法](docs/desktop-updates.md)

## おすすめの設定

小さな声が消えてしまうときは、まずノイズゲートをオフに。NVIDIA AFX を使うなら、変声を止めて「入力のみ」の「ささやき」も試してみてね。

最初は 200 ms。ゲームを動かしたまま音が途切れなければ、160 ms、120 ms と短くしてみましょう。

[ゲーム中の音切れや遅れを減らす](docs/hybrid.md) · [困ったとき](docs/faq.md)

## ゲーム用 PC と変声用 PC を分ける

ゲーム中は、マイクとヘッドホンをつないだまま、[変声だけを別の PC におまかせ](docs/server-gui.md)できます。

![Client がマイク音声を HTTPS で別の PC に送り、Host を介して Worker が変換した音声を受け取る](docs/images/lan-ja.svg)

[Client](https://github.com/yomihime/voice-changer-client) ごとに声や音の高さを選べます。[Hybrid](https://github.com/yomihime/voice-changer-hybrid) の RVC なら、[ひとつの Server に最大 5 セッションまで接続](docs/server-gui.md#shared-lan)できます。バッファーも、自分の分だけリセットできます。

<a id="shared-mode"></a>

[声が届くまで](docs/architecture.md) · [声と速さの比較](docs/development/voice-score.md) · [どこを軽くしたの？](docs/development/hybrid-optimizations.md)

## 使い方を選ぶ

| やりたいこと | ガイド |
| --- | --- |
| PTH を読み込む | [モデル別の準備](docs/windows-setup.md#pth) |
| 声や処理速度を調整する | [Hybrid の設定](docs/hybrid.md) |
| 別の PC で変換する | [サーバーと LAN 接続](docs/server-gui.md) |
| 複数の声を同時に使う | [共有モード](docs/windows-setup.md#shared-rvc) |
| ソースから起動する | [ビルドと CLI](docs/README.md#development) |

[Beatrice V2 rc.0](docs/hybrid.md#beatrice) は Hybrid 1.15.0 以降で ZIP のまま使えます。既定では OpenVINO CPU を優先します。内蔵 GPU は「推論設定」で OpenVINO GPU を選んでください。従来の独自エンジンは処理負荷が高いため、そちらを使う場合は [オリジナル版 VCClient](https://github.com/w-okada/voice-changer) をおすすめします。

同じ「あ」なのに、どうして違う人の声に聞こえるんだろう。[RVC Sound Lab](https://yomihime.github.io/rvc-sound-lab/) で、音がニューラルネットを通る様子を追いかけたり、[小さなボイスチェンジャー](https://yomihime.github.io/rvc-sound-lab/#maker)を作ったりできます。ブラウザだけで、気になるところからどうぞ。

本プロジェクトは w-okada 氏の VCClient を基に [yomihime](https://github.com/yomihime) が独自に保守する fork です。[ドキュメント一覧](docs/README.md) · [クライアント](https://github.com/yomihime/voice-changer-client) · [ライセンス](LICENSE)

コードは [MIT](LICENSE) で公開しています。配信や録音の公開前に、使う声の利用条件も確認しておいてくださいね。[同梱物と出典](LICENSE-NOTICE)

## Acknowledgments

以下は、原版の各素材に関するクレジットです。該当する素材を使う場合は、配布元の条件をご確認ください。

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
