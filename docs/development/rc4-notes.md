# VCClient v1.0.0-rc.4

[Windows x64 · Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.4/voice-changer-desktop-1.0.0-rc.4-windows-x64.zip) · [Client ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.4/voice-changer-native-1.0.0-rc.4-windows-x64.zip) · [Server ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.4/voice-changer-server-native-1.0.0-rc.4-windows-x64.zip)

[日本語](#ja) · [简体中文](#zh) · [English](#en)

<a id="ja"></a>

## 日本語

まずは「自動」＋「高品質 E」、200 ms で試してみてください。**Hybrid 1.19.0-rc.2** では、対応する RTX で 5 段階すべてに TensorRT-RTX を使えます。標準の 48 kHz・F0 ありの RVC v2 PTH が対象です。RTX 20 シリーズなど、対応が限られる場合は PyTorch CUDA を選べます。

- 最高品質 A は安定した高音をより細かく追い、最速 G は計算量を抑えます。G では子音の聴こえ方が変わる場合があります。
- プリセットの事前準備を拡張し、OpenVINO の CPU と内蔵 GPU でも重複する計算を減らしました。

更新前に変声と録音を止め、[バックアップ](../faq.md#backup)を取ってください。Preview で Client と Server を更新したら、Server の「構成」で [Hybrid](../hybrid.md#runtime) も更新します。VCC 3.0.0 と RVC Official 1.2.0 はそのまま使えます。

<a id="zh"></a>

## 简体中文

建议从「自动」＋「质量 E」、200 ms 开始。**Hybrid 1.19.0-rc.2** 在兼容的 RTX 上为五档提供 TensorRT-RTX 加速，适用于标准 48 kHz、带音高的 RVC v2 PTH。RTX 20 系等旧设备可以选择 PyTorch CUDA。

- 超级质量 A 细化稳定高音，超级性能 G 减少计算量，部分辅音可能有变化。
- 扩展档位预热，减少 OpenVINO CPU 和核显重复计算。

先停止变声和录音并[备份](../faq.zh-CN.md#backup)。通过 Preview 更新 Client 和 Server，再到 Server「组件」单独更新 [Hybrid](../hybrid.zh-CN.md#runtime)。VCC 3.0.0 和 RVC Official 1.2.0 可继续使用。

<a id="en"></a>

## English

Start with Auto, Quality E and 200 ms blocks. **Hybrid 1.19.0-rc.2** supports TensorRT-RTX across all five presets on compatible RTX cards for standard 48 kHz RVC v2 PTH voices with F0. Choose PyTorch CUDA on older cards such as the RTX 20 series.

- Ultra Quality A refines steady high notes. Ultra Performance G reduces compute and can change how some consonants sound.
- Predictive warmup covers more presets. OpenVINO avoids redundant operations on CPUs and integrated GPUs.

Stop conversion and recording and [back up your data](../faq.en.md#backup). Update Client and Server on Preview, then update [Hybrid](../hybrid.en.md#runtime) separately in Server → Components. Keep VCC 3.0.0 and RVC Official 1.2.0.
