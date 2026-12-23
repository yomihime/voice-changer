# <img src="scripts/server_gui/voice-changer.png" width="46" alt=""> Voice Changer · yomihime

[日本語](README.md) · 简体中文 · [English](README.en.md)

**让喜欢的音色陪你聊天、打游戏和直播。** Voice Changer 是一款支持 RVC v2 和 Beatrice V2 rc.0 的 Windows 实时变声器。在原生 C++ 客户端边听边调，想把算力留给游戏时，也能把推理交给局域网里的另一台电脑。

**[下载 Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.4/voice-changer-desktop-1.0.0-rc.4-windows-x64.zip)**　Windows x64 · [v1.0.0-rc.4 预发布版](https://github.com/yomihime/voice-changer/releases/tag/v1.0.0-rc.4)

[首次配置](docs/windows-setup.zh-CN.md) · [安装包与更新](docs/desktop-updates.zh-CN.md) · [常见问题](docs/faq.zh-CN.md) · [反馈与建议](https://github.com/yomihime/voice-changer/issues/new/choose)

## 戴上耳机，先听听自己的声音

1. 把 ZIP 解压到可写目录，打开 `Start.bat`。压缩包里有 Client 和 Server，音色模型需要另行准备。
2. 在 **Server → 组件** 里准备 Python 和 uv。点击「在线获取引擎」，选择 **RVC Hybrid**，再用「安装引擎 ZIP」导入。选好[适合模型的运行环境](docs/windows-setup.zh-CN.md#pth)，使用 RVC 时还要准备 ContentVec 500 和 RMVPE 权重。下载均由你手动开始。
3. 启动服务，等到就绪后，在同一台电脑的 **Client → 模型管理** 里导入音色。选好麦克风和主输出，把监听设为耳机。调低一点音量，开始变声，说一句「欢迎回来」试试吧。

**运行环境怎么选？** RVC v2 PTH 搭配兼容的 RTX，安装 TensorRT-RTX 和 PyTorch CUDA，选择「自动」。RTX 20 系等旧显卡对 TensorRT-RTX 支持不完整，可以切换到 PyTorch CUDA。兼容的 ONNX 或 Beatrice ZIP 可以先试 OpenVINO CPU。

**想让队友也听见？** 把 Client 的主输出设为虚拟音频线的播放端，再把通话软件的麦克风设为这条线的录音端。耳机监听只负责让你自己听见。

<p align="center">
  <img src="docs/images/live-zh-CN.png" width="650" alt="Client 实时变声界面，显示麦克风、主输出、耳机监听和缓冲曲线">
</p>

## 为什么选这个版本

- **玩游戏时也能调节负载。** 先试 Hybrid「自动」＋「质量 E」，分块选 200 ms。游戏中出现断音，可以依次试试「均衡 D」和「性能 F」。[如何选择显卡和 CPU](docs/hybrid.zh-CN.md)
- **导入一次，试听不同引擎。** 兼容的 RVC v2 模型可以在 Hybrid、VCC 和 RVC Official 之间共用。停止服务、切换引擎再启动，就能拿同一段录音听听差别。
- **把变声交给另一台电脑。** 麦克风和耳机留在手边，由[局域网内的另一台电脑](docs/server-gui.zh-CN.md)负责推理。Hybrid 跑 RVC 时[最多支持 5 路连接](docs/server-gui.zh-CN.md#shared-lan)，各自选音色、调音高。配置兼容时可以共享模型权重，省下显存。实际路数取决于硬件和负载。

## 同一段声音，三个引擎

处理 200 ms 音频，**Hybrid 质量 E 的中位耗时为 5.89 ms**，VCClient v3 为 11.00 ms，RVC Official 为 13.69 ms。想给游戏多留些算力，可以试试性能 F。这组测试里，F 的估算计算量比 v3 低约 2%，专用显存少用 69 MiB。

![三个引擎的单块耗时、声音分、性能分和专用显存。深色为中位耗时，浅色末端为 P95](docs/images/rvc-v3-comparison.svg)

深色条表示中位耗时，浅色末端表示 95% 的分块能在这个时间内处理完。**声音分**综合衡量音色、频谱、抑扬和强弱。**性能分**越高，估算所需算力越少，可以超过 100 分。实际耗时还受计算并行度和内存传输影响。

图中使用 Hybrid 开发版，下载页的 RC4 尚未包含这些优化。同一款 RVC v2 模型，RTX 5090 D v2，额外推理 3 秒，交叉淡化 80 ms。结果只适用于这组测试，不能代表主观听感或麦克风到耳机的总延迟。[测试参数、原始数表与评分方法](docs/development/voice-score.zh-CN.md#rvc-benchmarks)

<details>
<summary>展开对比 Hybrid 五档预设（TensorRT-RTX）</summary>

A 细调高音与拼接，E 适合日常交谈，D 和 F 逐步减少重复计算，G 优先减轻负载。每档还会调整解码历史、音高分析和内容编码的范围。 [五档预设怎么选](docs/hybrid.zh-CN.md#presets)

![Hybrid 五档对比。A 档声音分 90.33，G 档单块中位耗时 4.06 ms](docs/images/hybrid-presets.svg)

这里用普通语音、高音和情绪语音三段素材，交叉淡化 85 ms。与上图的条件不同，请在图内比较。[数值与条件](docs/development/voice-score.zh-CN.md#hybrid-presets) · [了解背后的优化方法](docs/development/hybrid-optimizations.zh-CN.md)

</details>

## 想了解更多

[使用指南](docs/README.zh-CN.md) · [架构图](docs/architecture.zh-CN.md) · [Client](https://github.com/yomihime/voice-changer-client) · [Hybrid](https://github.com/yomihime/voice-changer-hybrid) · [RVC 声音实验室 · 交互式教程](https://yomihime.github.io/rvc-sound-lab/zh-CN.html)

本项目由 [如月怜 (yomihime)](https://github.com/yomihime) 基于 w-okada 的 [VCClient](https://github.com/w-okada/voice-changer) 独立开发和维护。我们用 C++ 重写了 Windows 客户端和服务端界面，把推理拆到独立的 Worker，并开发了 Hybrid 引擎。想用自己的录音训练模型，可以看看 [RVC 官方 WebUI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI)。

## 使用须知与免责声明

- 项目代码采用 [MIT 许可证](LICENSE)。音色模型和素材有各自的[使用条款](README.md#利用規約)，用于通话、直播或发布录音前，请确认已获得相应授权。[第三方组件与来源](LICENSE-NOTICE)
- VCC 和 RVC Official 引入部分的版权归原作者及相应权利人所有，沿用原许可证。 [推理引擎来源与版权](docs/engine-sources.zh-CN.md)
- 开启原声直通后，主输出和主输出录音都会包含你的原声。连接另一台电脑时，麦克风原声会发送给那台服务器，请只连接可信设备。
- 软件按现状提供，不作任何保证。有关责任范围，请参阅[免责声明](README.md#免責事項)。
