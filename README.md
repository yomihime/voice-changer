# <img src="scripts/server_gui/voice-changer.png" width="46" alt=""> Voice Changer · yomihime

日本語 · [简体中文](README.zh-CN.md) · [English](README.en.md)

**いつもの通話や配信に、好きな声で。** Voice Changer は、RVC v2 と Beatrice V2 rc.0 に対応した Windows 用リアルタイムボイスチェンジャーです。C++ 製のクライアントで声を聴きながら調整できます。ゲームに余裕を残したい日は、同じ LAN の別の PC に推論を任せることもできます。

**[Desktop ZIP をダウンロード](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.4/voice-changer-desktop-1.0.0-rc.4-windows-x64.zip)**　Windows x64 · [v1.0.0-rc.4（プレビュー版）](https://github.com/yomihime/voice-changer/releases/tag/v1.0.0-rc.4)

[初回セットアップ](docs/windows-setup.md) · [ダウンロードと更新](docs/desktop-updates.md) · [よくある質問](docs/faq.md) · [不具合の報告・ご提案](https://github.com/yomihime/voice-changer/issues/new/choose)

## まずはヘッドホンで、ひとこと

1. ZIP を書き込みできるフォルダーに展開して、`Start.bat` を開きます。Client と Server が入っています。使いたい声のモデルは別に用意してください。
2. **Server → 構成** で Python と uv を準備し、「エンジンを取得」から **RVC Hybrid** を選んで「ZIP から導入」へ。[モデルに合う実行環境](docs/windows-setup.md#pth)を選び、RVC なら ContentVec 500 と RMVPE も用意します。ダウンロードは手動です。
3. サービスを開始したら、同じ PC の **Client → モデル管理** で声を追加します。マイクと主出力を選び、モニターをヘッドホンに。音量を少し下げて変声を始めたら、いつもの声で「おかえり」と言ってみてください。

**実行環境に迷ったら**　RVC v2 PTH と対応する RTX なら TensorRT-RTX と PyTorch CUDA を入れ、「自動」を選びます。RTX 20 シリーズなど、TensorRT-RTX に十分対応していない GPU では PyTorch CUDA に切り替えてください。対応する ONNX や Beatrice の ZIP には OpenVINO の CPU も使えます。

**通話に届けるには**　仮想オーディオケーブルの再生側を Client の主出力に、録音側を通話アプリのマイクに指定します。モニターは自分で聴くための出力です。

<p align="center">
  <img src="docs/images/live-ja.png" width="650" alt="マイク、主出力、モニターとバッファーの推移を表示する Client">
</p>

## この版でできること

- **ゲームに合わせて負荷を調整。** まずは Hybrid の「自動」＋「高品質 E」、200 ms で。ゲーム中に音が途切れたら「バランス D」「高速 F」の順に試せます。[GPU と CPU の選び方](docs/hybrid.md)
- **一度の登録で聴き比べ。** 対応する RVC v2 の声は Hybrid、VCC、RVC Official で共有できます。サービスを停止してエンジンを切り替え、同じ録音を聴いてみてください。
- **変声だけ別の PC に。** マイクとヘッドホンは手元のまま、[同じ LAN の PC](docs/server-gui.md) に変換を任せられます。Hybrid の RVC は負荷に応じて[最大 5 接続](docs/server-gui.md#shared-lan)。声や音高は各自で選べます。設定が合えばモデルの重みを共有して、VRAM も節約できます。

## 同じ声を 3 つのエンジンで比べると

200 ms の音声を処理する時間の中央値は **Hybrid E で 5.89 ms**、VCClient v3 で 11.00 ms、RVC Official で 13.69 ms でした。ゲーム用に少し余裕を残したいときは F も試してみてください。この条件では、F の推定演算量は v3 より約 2% 少なく、専用 VRAM も 69 MiB 少なく済みました。

![3 エンジンの処理時間、音声スコア、性能スコア、専用 VRAM。濃い部分が中央値、薄い部分の先端が P95](docs/images/rvc-v3-comparison.svg)

濃い棒は中央値、薄い部分の先端は 95% のブロックが処理を終える時間です。**音声スコア**は音色・スペクトル・抑揚・強弱を評価します。**性能スコア**は高いほど必要な演算が少なく、100 を超えることもあります。実際の処理時間は並列度やメモリ転送にも左右されます。

図の Hybrid は開発版です。配布中の RC4 とは数値が異なります。同一の RVC v2 モデル、RTX 5090 D v2、履歴 3 秒、フェード 80 ms での測定です。聴こえ方やマイクから耳までの遅延は環境によって変わります。[測定条件・数値・採点方法](docs/development/voice-score.md#rvc-benchmarks)

<details>
<summary>Hybrid の 5 段階を比較する（TensorRT-RTX）</summary>

声の高さを細かく追う A、普段の会話に E、ゲームと一緒なら D や F。G は短い履歴で負荷を抑えます。演算精度に加えて、声をどこまで聴き返すか、音のつなぎ目をどう整えるかも変わります。 [声に合わせて選ぶ 5 段階](docs/hybrid.md#presets)

![Hybrid の 5 段階。A の音声スコアは 90.33、G の処理時間の中央値は 4.06 ms](docs/images/hybrid-presets.svg)

会話・高音・感情表現の 3 区間、フェード 85 ms で別に測定しました。上の図とは直接比較できません。[数値と測定条件](docs/development/voice-score.md#hybrid-presets) · [計算を減らすしくみ](docs/development/hybrid-optimizations.md)

</details>

## もう少し知りたいときに

[使い方](docs/README.md) · [構成図](docs/architecture.md) · [Client](https://github.com/yomihime/voice-changer-client) · [Hybrid](https://github.com/yomihime/voice-changer-hybrid) · [RVC Sound Lab で声のしくみを体験する](https://yomihime.github.io/rvc-sound-lab/)

[如月怜 (yomihime)](https://github.com/yomihime) が w-okada 氏の [VCClient](https://github.com/w-okada/voice-changer) から派生したこのプロジェクトを独立して開発・保守しています。Windows 用の Client と Server の画面を C++ で作り直し、推論を担う Worker と独自の Hybrid エンジンを開発しました。自分の音声からモデルを学習したい方には [RVC 公式 WebUI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI) もあります。

## 利用規約

- コードは [MIT](LICENSE) です。モデルや素材にはそれぞれの条件があります。通話・配信・録音の公開には、許可を得た声を使ってください。[同梱物と出典](LICENSE-NOTICE)
- VCC と RVC Official の上流コードは、各原著作者・権利者に著作権があり、各ライセンスに従います。 [推論エンジンの出典と権利表示](docs/engine-sources.md)
- 原音のバイパスを有効にすると、主出力とその録音に元の声が入ります。別の PC で変換するときは、マイクの原音を送る相手も確認してください。

<details>
<summary>原版の素材クレジットと音声ごとの利用条件</summary>

### Acknowledgments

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

### 音声ごとの利用条件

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

</details>

## 免責事項

本ソフトウェアの使用または使用不能により生じたいかなる直接損害・間接損害・波及的損害・結果的損害 または特別損害についても、一切責任を負いません。
