# VCClient v0.4.0-beta · Beta 3

[Windows x64 · Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v0.4.0-beta/voice-changer-desktop-0.4.0-beta-windows-x64.zip) · [日本語](#ja) · [简体中文](#zh) · [English](#en)

<a id="ja"></a>

## 日本語

Client と Server を更新したら、Server で Hybrid 1.17.0 も選んでね。

- Hybrid の RVC では、40 ms や 80 ms のブロックでもクロスフェードを 85 ms に保てます。
- PyTorch CUDA で長めの追加推論や最速 G の処理を軽くしました。高音の細かな違いが気になるときは、高品質 E がおすすめです。
- 複数人で使うときは、Server で音高の推定をまとめて処理できます。ビデオメモリーを多く使うため、初期設定ではオフです。

<a id="zh"></a>

## 简体中文

更新 Client 和 Server 后，记得在 Server 里单独更新 Hybrid 1.17.0。

- Hybrid 的 RVC 用 40 或 80 ms 分块时，也可以保留 85 ms 交叉淡化。
- PyTorch CUDA 优化了长上下文和超级性能 G 的处理速度。在意高音细节的话，推荐使用质量 E。
- 多人共用时，Server 可以合并处理音高估计。这个选项会额外占用显存，默认关闭。

<a id="en"></a>

## English

Update Client and Server, then update Hybrid to 1.17.0 in Server.

- Hybrid RVC can keep an 85 ms crossfade with 40 or 80 ms blocks.
- PyTorch CUDA speeds up long contexts and Ultra Performance G. Choose Quality E if high notes sound different.
- Server can batch pitch estimation across concurrent streams. This uses extra GPU memory and is off by default.

Hybrid 1.17.0 · Windows x64 · Pre-release · Signed update catalog · Unsigned Windows executables
