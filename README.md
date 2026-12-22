# VCClient

日本語 · [简体中文](README.zh-CN.md) · [English](README.en.md)

<img src="scripts/server_gui/voice-changer.png" width="96" alt="Voice Changer">

今日は、どんな声で「おかえり」って言ってみる？

**VCClient（yomihime 版）** は、RVC v2 と Beatrice V2 rc.0 に対応した Windows 用リアルタイムボイスチェンジャーです。ゲーム中の通話や配信に、いつものマイクで。短い WAV でいくつかの声を聴き比べることもできます。

Windows x64 · [v1.0.0-rc.3 · Pre-release](https://github.com/yomihime/voice-changer/releases/tag/v1.0.0-rc.3)　｜　[配布物の選び方](docs/desktop-updates.md) · [困ったとき](docs/faq.md) · [報告と提案](https://github.com/yomihime/voice-changer/issues/new/choose)

**[Desktop ZIP をダウンロード](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.3/voice-changer-desktop-1.0.0-rc.3-windows-x64.zip)** · [使い方](docs/README.md) · [しくみ](docs/architecture.md) · [RVC のしくみを学ぶ（体験型チュートリアル）](https://yomihime.github.io/rvc-sound-lab/)

[RC 3 の変更点](docs/development/rc3-notes.md#ja)　Client と Server を更新したら、Server の「構成」で Hybrid も **1.19.0-rc.1** に更新してください。

## オリジナルの VCClient や RVC WebUI との違いは？

自分の声を学習させるなら、まずは [RVC 公式 WebUI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI) へ。お気に入りの声でゲーム中におしゃべりしたり、友だちと 1 枚の GPU を共有したり。そんな使い方なら、**yomihime 版** がおすすめです。

[w-okada 版 VCClient（VCC）](https://github.com/w-okada/voice-changer) から派生し、Windows 向けに操作画面を C++ で作り直しました。オリジナルの v3 は Windows で CPU と DirectML に対応しています。こちらの **Hybrid** では、環境に合わせて PyTorch CUDA、ONNX Runtime、OpenVINO を選べます。

| こんなとき | yomihime 版でできること |
| --- | --- |
| 友だちと GPU を共有したい | Hybrid では [RVC を最大 5 人で同時に利用](docs/server-gui.md#shared-lan)できます。人数の目安は機材と負荷次第。設定が合えばモデルの重みを共有して VRAM を節約でき、声の選択もピッチ調整もバッファーのクリアも一人ずつ行えます。 |
| 同じ声でエンジンを聴き比べたい | 対応する RVC v2 モデルを一度登録すれば、Hybrid・VCC・RVC Official で同じスロットを使えます。Server でサービスを停止し、エンジンを切り替えてから再開します。 |
| ゲームに合わせて負荷を調整したい | 対応する NVIDIA GPU なら PyTorch CUDA で標準の RVC v2 PTH を直接読み込めます。[Hybrid のプリセット](docs/hybrid.md)はゲームの画質設定のように 5 段階。普段は「高品質」、重いときは「バランス」や「高速」を試してみてください。 |

### 同じ 200 ms の声を、3 つのエンジンで

対応する RTX なら、まずは **自動＋高品質 E** でどうぞ。200 ms の音声を処理する時間の中央値は E が **7.58 ms**、VCClient v3 が **14.54 ms** でした。最高品質 A はこの比較では PyTorch CUDA で測定し、**15.34 ms** でした。RC 3 では A も TensorRT-RTX に対応します。TensorRT-RTX を使えない NVIDIA GPU では、PyTorch CUDA の高速 F も試してみてね。

![Hybrid 最高品質 A、高品質 E、バランス D、高速 F、VCClient v3、RVC Official の音声スコア、性能スコア、専用 VRAM と処理時間。数値は下の表にあります。](docs/images/rvc-v3-comparison.svg)

**音声スコア**は声色やスペクトルの変化と、話し方の抑揚や強弱がどれだけ残るかを見ています。

**性能スコアは、必要な計算量の目安です。** 音声 1 秒あたりの推定演算量を T（TFLOP）として `100 ÷ T` で表します。高いほど計算量が少なく、100 を超える場合もあります。GPU 使用率や VRAM の消費量は含みません。

テンソル演算の並列化やメモリ転送で処理時間は変わるので、点数だけでは遅延はわかりません。速さは右端の実測値を見てね。

> この結果は下記の機材、モデル、音源、バージョン、設定での測定に限ります。聴いたときの好みや、マイクから耳までの遅延は含みません。

<details>
<summary>測定条件、スコアの読み方、VCC のバージョン</summary>

同じ 48 kHz の RVC v2 PTH（F0 あり、非公開の 1 モデル）と日本語の男女各 1 発話を使いました。上流アプリ全体ではなく、各エンジンに PCM を順に渡し、変換済み PCM が戻るまでを測定。起動、ブロックがたまる時間、通信、再生は含みません。

| エンジン | 音声 | 性能 | T (TFLOP) | VRAM (MiB) | P50 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Hybrid 最高品質 A · PyTorch CUDA | 89.02 | 161.31 | 0.61993 | 1522 | 15.34 ms | 18.24 ms |
| Hybrid 高品質 E · TensorRT-RTX | 89.39 | 197.58 | 0.50612 | 1334 | 7.58 ms | 9.68 ms |
| Hybrid バランス D · TensorRT-RTX | 88.44 | 207.80 | 0.48124 | 1296 | 6.37 ms | 8.84 ms |
| Hybrid 高速 F · TensorRT-RTX | 87.30 | 210.72 | 0.47456 | 1138 | 5.39 ms | 7.28 ms |
| Hybrid 高速 F · PyTorch CUDA | 87.27 | 169.72 | 0.58922 | 1336 | 11.18 ms | 12.67 ms |
| VCClient v3 · DirectML | 84.89 | 229.46 | 0.43581 | 1251 | 14.54 ms | 17.50 ms |
| RVC Official | 84.79 | 222.92 | 0.44860 | 1344 | 17.98 ms | 21.66 ms |

| エンジン | 音色の変化 | スペクトル | 音高 | 強弱 |
| --- | ---: | ---: | ---: | ---: |
| Hybrid 最高品質 A · PyTorch CUDA | 92.24 | 91.07 | 79.81 | 90.54 |
| Hybrid 高品質 E · TensorRT-RTX | 92.21 | 91.23 | 81.43 | 90.41 |
| Hybrid バランス D · TensorRT-RTX | 90.57 | 90.79 | 80.29 | 90.33 |
| Hybrid 高速 F · TensorRT-RTX | 88.64 | 89.35 | 80.20 | 90.09 |
| Hybrid 高速 F · PyTorch CUDA | 88.73 | 89.34 | 79.86 | 90.16 |
| VCClient v3 · DirectML | 91.18 | 90.51 | 75.96 | 73.32 |
| RVC Official | 91.69 | 90.53 | 75.11 | 72.88 |

クロスフェードは v3 に合わせて全経路 80 ms にそろえました。最高品質 A だけを Hybrid の初期値 85 ms で別に 1 回測ると、同じ音源で音声スコアは 89.41 でした。

- Windows 11 x64 (26300) · i7-12700K · RTX 5090 D v2 (621.47) · Python 3.12.14 · PyTorch 2.11.0+cu130
- JVNV · `F2_happy_regular_38` + `M1_happy_regular_26` · 48 kHz mono PCM16 · 165 × 9,600 samples (33 s) · 無音 1 s + F2 + 0.5 s + M1 + 3.5 s + 末尾のゼロ埋め
- RVC v2 · HuBERT Base L12 · RMVPE 0.03 · speaker 0 · pitch ±0 · index 0 · 200 ms / 履歴 3 s / クロスフェード 80 ms
- Hybrid RMVPE · A, E 630 ms / D, F 310 ms
- Hybrid [1.19.0-rc.1](https://github.com/yomihime/voice-changer-hybrid/commit/02a3d516d5cb042630a0e2037287ada7db7f717d) · CUDA Graph · RMS 0.5 · SOLA 12 ms
  - E / D / F (Auto) · TensorRT-RTX 1.8.2.18 · FP16 HuBERT weights · D, F mixed FP16 decoder convolutions · F mixed RMVPE
  - A / F · PyTorch CUDA · mixed RMVPE · A TF32 waveform convolutions · F TF32 / mixed FP16 decoder convolutions
- [VCClient v.3.0.0](https://github.com/w-okada/voice-changer/tree/ed1be2409e24347e5aa2a73d48a14d807c99c306/src/engines/rvc) · [rvcn / MSVC](third_party/rvcn/UPSTREAM.md) · DirectML FP32 · single graph · rolling F0 · SOLA 10 ms
- [RVC Official](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc) · 1.2.0 · PyTorch CUDA FP16 · CUDA Graph · SOLA 12 ms

測定前の GPU 使用率は約 10〜40% でした。ほかのアプリの負荷も処理時間に影響します。7 経路を各 9 ブロックずつウォームアップし、順番を変えて 7 周、毎周ストリームをリセットしました。各 1,155 ブロックの中央値（P50）と 95 パーセンタイル（P95）を示します。専用 VRAM はウォームアップ後、変換中の各推論プロセスと子プロセスの使用量を Windows で約 100 ms ごとに測った中央値です。起動時のピークや必要な最低容量とは異なります。

先頭 30 秒を時間合わせし、音色とスペクトルは同じモデルの一括 FP32 変換、音高と強弱は原音と比べます。4 項目の重み付き幾何平均（表の順に 35 / 30 / 20 / 15%）を取り、7 周で平均しました。

主要な積和演算を 1 回あたり 2 演算として、`T = 2 × MAC / 0.2 / 10¹²`。共通の L12 と RMVPE を使い、V3 のデコーダは同じ範囲に切り出した Official で近似しました。A と E はともに 316 フレームの内容特徴を受け取り、D は 180、F は 100 フレームです。波形の生成範囲は Hybrid が 600 ms、v3 が 290 ms、Official が 310 ms です。A と TensorRT-RTX ではフローの計算を末尾 84 フレームに絞っています。精度や並列度、メモリ転送は点数に含まれません。

[計算量の見積もり](scripts/voice_cost.py) · [スコアの計算式](scripts/score_voice.py) · [基準音声の生成](scripts/voice_reference.py) · [各プリセットの測定条件](docs/development/voice-score.md)

VCC 3.0.0 は別途導入するエンジンパックです。標準の RVC v2 PTH と RMVPE では 200 ms からお試しください。85 ms の重なりは V3 では 80 ms になります。非対応のモデルやブロック長には従来の処理を使います。旧版から更新した場合は、サービス停止後に Server のコンポーネントから VCC だけを戻せます。

</details>

![Client で音声機器、推論時間、バッファーの推移を確認](docs/images/live-ja.png)

画面のモデル名や数値は一例です。

<details>
<summary>モデル管理、推論設定、Server、製品情報の画面を見る</summary>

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

1. ZIP を書き込みできるフォルダーに展開して、`Start.bat` を開きます。
2. **Server** の「構成」で Python、uv、**RVC Hybrid** と必要な重みを準備します。必要なものを選んでから、手動でダウンロードしてください。
3. サービスを起動し、**Client** の「モデル管理」で声を追加します。マイクと出力先を選んだら、モニターをヘッドホンにして、音量は小さめに。変声を始めて「おかえり」と言ってみてね。

**Hybrid 1.19.0-rc.1 以降**では、対応する RTX なら「自動」＋最高品質 A・高品質 E・バランス D・高速 F のいずれかで **TensorRT-RTX** を優先します。RTX 20 シリーズや RTX 以外の NVIDIA GPU では、対応する **PyTorch CUDA** を選んでください。初回のコンパイル後は[キャッシュ](docs/hybrid.md#runtime)を再利用します。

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

[Beatrice V2 rc.0](docs/hybrid.md#beatrice) は Hybrid 1.15.0 以降で ZIP のまま使えます。既定では OpenVINO CPU を優先します。内蔵 GPU は「推論設定」で OpenVINO GPU を選んでください。従来の独自エンジンは処理負荷が高いため、そちらを使う場合は [オリジナル版 VCClient v2](https://github.com/w-okada/voice-changer/tree/v.2) をおすすめします。

Intel NPU と AMD ROCm への対応は実験段階です。実機では未確認のため、試す前に[必要な環境](docs/hybrid-reference.md#experimental-devices)をご覧ください。

同じ「あ」なのに、どうして違う人の声に聞こえるんだろう。[RVC Sound Lab](https://yomihime.github.io/rvc-sound-lab/) で、音がニューラルネットを通る様子を追いかけたり、[小さなボイスチェンジャー](https://yomihime.github.io/rvc-sound-lab/#maker)を作ったりできます。ブラウザだけで、気になるところからどうぞ。 [教材とサンプルコード](https://github.com/yomihime/rvc-sound-lab/tree/main)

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
