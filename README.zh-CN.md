# VCClient

[日本語](README.md) · 简体中文 · [English](README.en.md)

今天，想用什么声音说一句「欢迎回来」呢？

**VCClient（yomihime 版）** 是一款支持 RVC v2 和 Beatrice V2 rc.0 的 Windows 实时变声器。可以用平时的麦克风开黑、语音聊天或直播，也可以拿同一小段 WAV 换几种音色听听。

Windows x64 · [v1.0.0-rc.3 · Pre-release](https://github.com/yomihime/voice-changer/releases/tag/v1.0.0-rc.3)　｜　[安装包选择](docs/desktop-updates.zh-CN.md) · [常见问题](docs/faq.zh-CN.md) · [反馈与建议](https://github.com/yomihime/voice-changer/issues/new/choose)

**[下载 Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.3/voice-changer-desktop-1.0.0-rc.3-windows-x64.zip)** · [使用指南](docs/README.zh-CN.md) · [简单架构](docs/architecture.zh-CN.md) · [RVC 互动教程 · 从声音到神经网络](https://yomihime.github.io/rvc-sound-lab/zh-CN.html)

[RC 3 更新说明](docs/development/rc3-notes.md#zh)　更新 Client 和 Server 后，记得在 Server 的「组件」里单独把 Hybrid 更新到 **1.19.0-rc.1**。

## 和原版 VCClient、RVC WebUI 相比，为什么选这个版本？

想训练自己的音色，可以从 [RVC 官方 WebUI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI) 开始。已经有模型，常常边打游戏边语音，或想和朋友共用一张显卡？这正是 **yomihime 版** 擅长的场景。

本项目基于 [w-okada 的 VCClient（VCC）](https://github.com/w-okada/voice-changer) 独立开发，用 C++ 重写了 Windows 界面。原版 v3 在 Windows 上提供 CPU 和 DirectML 推理。这里的 **Hybrid** 还可以按硬件选用 PyTorch CUDA、ONNX Runtime 或 OpenVINO。

| 使用场景 | yomihime 版能做什么 |
| --- | --- |
| 几个人共用一张显卡 | Hybrid 支持[最多 5 路 RVC 同时变声](docs/server-gui.zh-CN.md#shared-lan)，实际路数取决于硬件和负载。配置兼容时能共享模型权重，节省显存。每个人都能独立选音色、调音高、清缓冲。 |
| 用同一个音色对比引擎 | 兼容的 RVC v2 模型只需导入一次，Hybrid、VCC 和 RVC Official 共用模型槽。在 Server 停止服务、切换引擎再启动，就可以用同一段录音试听差别。 |
| 边玩游戏边控制负载 | 在兼容的 NVIDIA 显卡上，PyTorch CUDA 可以直接读取标准 RVC v2 PTH。用 [Hybrid 的五档预设](docs/hybrid.zh-CN.md)就像调游戏画质一样，平时先用「质量」，游戏吃紧时切到「均衡」或「性能」。 |

### 同一段 200 毫秒的声音，交给三个引擎

有兼容的 RTX 显卡，建议从**自动＋质量 E** 开始。处理 200 ms 音频，E 档的中位耗时是 **7.58 ms**，VCClient v3 是 **14.54 ms**。这次对比中，超级质量 A 使用 PyTorch CUDA 测得 **15.34 ms**。RC 3 的 A 档也支持 TensorRT-RTX。显卡不支持 TensorRT-RTX 时，可以试试 PyTorch CUDA 的性能 F。

![Hybrid 超级质量 A、质量 E、均衡 D、性能 F、VCClient v3 和 RVC Official 的声音分、性能分、专用显存与单块处理耗时。下表列出具体数值。](docs/images/rvc-v3-comparison.svg)

**声音分**看音色变化、频谱形状，以及原声的抑扬和轻重保留了多少。

**性能分反映对硬件算力的需求。** 每秒音频需要的估算计算量为 T（TFLOP），按 `100 ÷ T` 计分。分数越高，需要的计算量越少，可以超过 100 分。它不直接衡量 GPU 利用率或显存占用。

张量运算的并行度、内存传输等都会影响实际延迟，单凭性能分无法推算等待时间。想知道每块处理有多快，请看最右列的实测值。

> 结果只适用于下列硬件、模型、素材、版本和参数，不能代表其他配置、主观听感或麦克风到耳机的端到端延迟。

<details>
<summary>展开看测试参数、评分和 VCC 版本</summary>

用同一个带 F0 的 48 kHz RVC v2 PTH 私有模型，输入一男一女各一句日语。逐块送入 PCM，计时到引擎返回变声 PCM。只比较流式处理，未计入应用启动、等待凑块、网络和播放延迟。

| 引擎 | 声音分 | 性能分 | T (TFLOP) | VRAM (MiB) | P50 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Hybrid 超级质量 A · PyTorch CUDA | 89.02 | 161.31 | 0.61993 | 1522 | 15.34 ms | 18.24 ms |
| Hybrid 质量 E · TensorRT-RTX | 89.39 | 197.58 | 0.50612 | 1334 | 7.58 ms | 9.68 ms |
| Hybrid 均衡 D · TensorRT-RTX | 88.44 | 207.80 | 0.48124 | 1296 | 6.37 ms | 8.84 ms |
| Hybrid 性能 F · TensorRT-RTX | 87.30 | 210.72 | 0.47456 | 1138 | 5.39 ms | 7.28 ms |
| Hybrid 性能 F · PyTorch CUDA | 87.27 | 169.72 | 0.58922 | 1336 | 11.18 ms | 12.67 ms |
| VCClient v3 · DirectML | 84.89 | 229.46 | 0.43581 | 1251 | 14.54 ms | 17.50 ms |
| RVC Official | 84.79 | 222.92 | 0.44860 | 1344 | 17.98 ms | 21.66 ms |

| 引擎 | 音色变化 | 频谱形状 | 音高轮廓 | 强弱节奏 |
| --- | ---: | ---: | ---: | ---: |
| Hybrid 超级质量 A · PyTorch CUDA | 92.24 | 91.07 | 79.81 | 90.54 |
| Hybrid 质量 E · TensorRT-RTX | 92.21 | 91.23 | 81.43 | 90.41 |
| Hybrid 均衡 D · TensorRT-RTX | 90.57 | 90.79 | 80.29 | 90.33 |
| Hybrid 性能 F · TensorRT-RTX | 88.64 | 89.35 | 80.20 | 90.09 |
| Hybrid 性能 F · PyTorch CUDA | 88.73 | 89.34 | 79.86 | 90.16 |
| VCClient v3 · DirectML | 91.18 | 90.51 | 75.96 | 73.32 |
| RVC Official | 91.69 | 90.53 | 75.11 | 72.88 |

为与 v3 对齐，图中各条路径的交叉淡化统一为 80 ms。另用 Hybrid 默认的 85 ms 单独测了一轮超级质量 A，同一段音频的声音分为 89.41。

- Windows 11 x64 (26300) · i7-12700K · RTX 5090 D v2 (621.47) · Python 3.12.14 · PyTorch 2.11.0+cu130
- JVNV · `F2_happy_regular_38` + `M1_happy_regular_26` · 48 kHz mono PCM16 · 165 × 9,600 samples (33 s) · 静音 1 s + F2 + 0.5 s + M1 + 3.5 s + 尾部补零
- RVC v2 · HuBERT Base L12 · RMVPE 0.03 · speaker 0 · pitch ±0 · index 0 · 200 ms / 额外推理 3 s / 交叉淡化 80 ms
- Hybrid RMVPE · A, E 630 ms / D, F 310 ms
- Hybrid [1.19.0-rc.1](https://github.com/yomihime/voice-changer-hybrid/commit/02a3d516d5cb042630a0e2037287ada7db7f717d) · CUDA Graph · RMS 0.5 · SOLA 12 ms
  - E / D / F (Auto) · TensorRT-RTX 1.8.2.18 · FP16 HuBERT weights · D, F mixed FP16 decoder convolutions · F mixed RMVPE
  - A / F · PyTorch CUDA · mixed RMVPE · A TF32 waveform convolutions · F TF32 / mixed FP16 decoder convolutions
- [VCClient v.3.0.0](https://github.com/w-okada/voice-changer/tree/ed1be2409e24347e5aa2a73d48a14d807c99c306/src/engines/rvc) · [rvcn / MSVC](third_party/rvcn/UPSTREAM.md) · DirectML FP32 · single graph · rolling F0 · SOLA 10 ms
- [RVC Official](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc) · 1.2.0 · PyTorch CUDA FP16 · CUDA Graph · SOLA 12 ms

测试前整卡利用率约 10%～40%，后台负载会影响不同批次的耗时。七条路径各预热 9 块，逐条运行，轮换顺序测 7 轮。每轮重置流状态，每条路径共 1,155 块。P50 是中位数，P95 表示 95% 的块在这个时间内处理完。显存取预热后各推理进程及其子进程在转换期间的专用显存中位数。Windows 约每 100 ms 采样一次，不含启动峰值，不能用作最低显存要求。

对齐前 30 秒。音色变化和频谱形状参照同一模型的整句 FP32 输出，音高和强弱参照原声。按表格顺序取四项的加权几何平均（35%、30%、20%、15%），再对 7 轮取平均。

每次核心乘加按两次运算计，`T = 2 × 每块 MAC ÷ 0.2 ÷ 10¹²`。前端统一用 L12 和 RMVPE 估算，V3 解码器用相同裁剪范围的 Official 近似。Hybrid A 和 E 的解码器均接收 316 帧，D 为 180 帧，F 为 100 帧。每块生成的波形长度为 Hybrid 600 ms、v3 290 ms、Official 310 ms。A 档和 TensorRT-RTX 各档的流模型只计算末尾 84 帧。性能分不计精度、访存和并行效率。

[估算计算量](scripts/voice_cost.py) · [评分公式](scripts/score_voice.py) · [参照音频生成](scripts/voice_reference.py) · [各档位的测试条件](docs/development/voice-score.zh-CN.md)

VCC 3.0.0 是单独安装的引擎包。标准 RVC v2 PTH 搭配 RMVPE 可以先用 200 ms 分块。V3 会把 85 ms 淡化取到 80 ms。遇到不兼容的模型或分块会沿用旧路径。从旧版升级后，停止服务就能在 Server 组件管理里单独回退 VCC。

</details>

![Client 实时变声界面，显示输入输出设备、推理耗时和缓冲曲线](docs/images/live-zh-CN.png)

截图中的音色和负载数据仅作示例。

<details>
<summary>查看模型管理、推理设置、Server 和两端的关于页面</summary>

**模型管理**

![模型管理](docs/images/models-zh-CN.png)

**推理设置**

![推理设置](docs/images/compute-zh-CN.png)

**Server 组件**

![Server 组件](docs/images/components-zh-CN.png)

**关于 Client**

![关于 Client](docs/images/client-about-zh-CN.png)

**关于 Server**

![关于 Server](docs/images/server-about-zh-CN.png)

</details>

## 先试着说一句吧

一台 Windows x64 电脑，下载 **Desktop ZIP** 就有 Client 和 Server 了。再准备一个你有权使用的音色模型，跟着下面三步试试吧。

1. 把 ZIP 解压到可写目录，打开 `Start.bat`。
2. 在 **Server** 的「组件」里准备 Python、uv、**RVC Hybrid** 和所需权重。所有下载都由你手动开始。
3. 启动服务，在 **Client** 的「模型管理」里导入音色。选好麦克风和主输出，监听选耳机，音量调小一点。开始变声，试着说一句「欢迎回来」吧。

**Hybrid 1.19.0-rc.1 起**，在兼容的 RTX 显卡上，选择「自动」搭配超级质量 A、质量 E、均衡 D 或性能 F 时，优先使用 **TensorRT-RTX**。RTX 20 系和非 RTX 的 NVIDIA 显卡请选兼容的 **PyTorch CUDA**。首次编译后可以复用[本机缓存](docs/hybrid.zh-CN.md#runtime)。

[首次配置](docs/windows-setup.zh-CN.md) · [音质与速度对比](docs/development/voice-score.zh-CN.md) · [更新方法](docs/desktop-updates.zh-CN.md)

## 想把声音调得更合心意

轻声说话时总有几个字不见了？先关掉噪声门。使用 NVIDIA AFX 的话，停止变声后也可以试试「仅输入」里的「轻声保护」。

先选 200 ms。让平常玩的游戏一起运行，声音连贯再试试 160 ms、120 ms。

[边玩游戏边调延迟](docs/hybrid.zh-CN.md) · [遇到问题](docs/faq.zh-CN.md)

## 把变声交给另一台电脑

想给游戏多留一点算力？麦克风和耳机继续接在游戏电脑上，把[变声交给局域网里的另一台电脑](docs/server-gui.zh-CN.md)就好。

![Client 通过 HTTPS 发送麦克风原声，另一台电脑的 Host 交给 Worker 变声，再将结果送回 Client 输出和监听](docs/images/lan-zh-CN.svg)

用 [Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.zh-CN.md) 跑 RVC 时，[最多可以同时连接 5 路](docs/server-gui.zh-CN.md#shared-lan)。每个 [Client](https://github.com/yomihime/voice-changer-client) 都能自己选音色、调音高，清缓冲也只会清掉自己这一份。

[声音从哪里来，又去了哪里](docs/architecture.zh-CN.md) · [声音和速度对比](docs/development/voice-score.zh-CN.md) · [哪些地方变快了](docs/development/hybrid-optimizations.zh-CN.md)

## 常用设置

- **模型**　各引擎共享槽位。标为“不支持”的模型需换用兼容引擎。Hybrid 1.15.0 起支持直接导入 Beatrice V2 rc.0 ZIP，默认优先 OpenVINO CPU，核显可在「推理设置」中选择 OpenVINO GPU。旧版自研引擎较慢，使用旧版时建议改用[原版 VCClient v2](https://github.com/w-okada/voice-changer/tree/v.2)。
- **实验性设备**　Intel NPU 和 ROCm 仍为实验性适配，尚未实机验证。[查看条件](docs/hybrid-reference.md#experimental-devices)
- **外观**　两端默认跟随系统语言，支持简体中文、日文和英文，其他语言回退到日文。手动选择的语言、明暗和配色会分别自动保存。

同样一声「啊」，怎么就换了一副嗓音？来 [RVC 声音实验室](https://yomihime.github.io/rvc-sound-lab/zh-CN.html) 看看声音怎样穿过神经网络，或是动手[做一台小变声器](https://yomihime.github.io/rvc-sound-lab/zh-CN.html#maker)。打开浏览器就能试。 [教材与示例代码](https://github.com/yomihime/rvc-sound-lab/tree/main)

本项目由 yomihime 基于 w-okada 的 VCClient 独立维护。[使用指南](docs/README.zh-CN.md) · [使用条款](README.md#利用規約) · [许可证](LICENSE)

项目代码使用 [MIT 许可证](LICENSE)。想把喜欢的声音用在直播或作品里，也请先看一眼音色自己的使用条款。[组件与来源](LICENSE-NOTICE)
