# Hybrid 模型与推理设置

[主页](../README.zh-CN.md) · [日本語](hybrid.md) · 简体中文 · [English](hybrid.en.md)

用 RVC 边玩游戏边变声，或是开直播时，建议先选 **200 ms** 分块。让平时用的程序一起运行，听听有没有断音，再看看缓冲曲线。如果声音连贯、缓冲没有持续增长，就可以依次试试 160 ms 和 120 ms。偶尔断音也建议退回长一档。

40 ms 和 80 ms 分块也能保留 85 ms 交叉淡化，但更容易受瞬时负载影响。多人共用时，Server 可以合并处理音高估计。这个选项会额外占用显存，默认关闭。

RVC v2 和 Beatrice V2 rc.0 使用同一套模型槽位。更换引擎后，不兼容的模型仍可见。移动或删除会影响所有引擎。

<a id="runtime"></a>
## 我的音色适合哪一种？

1. **在 Server 准备组件。** 标准 RVC v2 PTH 搭配兼容的 NVIDIA 显卡，先装 PyTorch CUDA 就够了。想用 ONNX 音色或更换嵌入器，再补装 ONNX Runtime 或 OpenVINO。
2. **在 Client 选「推理设置 → 运行时 → 自动」。** 如果用的是默认嵌入器，已开启 CUDA Graph，且所有阶段都能在同一张显卡上运行，Client 就会优先用 PyTorch 读取 PTH。需要 ONNX 时才生成副本，原文件会留着。
3. **想听听差别，手动选一次试试。** 确认后，下次变声或转换文件时生效。指定的运行时无法使用时，Client 会停下来提示你。可以切回「自动」，或[检查可用选项](faq.zh-CN.md#runtime)。

<a id="beatrice"></a>
## Beatrice ONNX

使用 Hybrid 1.15.0 或更高版本，在 Client 导入原始 ZIP 并选择独占模式。ZIP 会保留，可以更换说话人和分块长度（80、160、200 ms）。已导出的兼容 ONNX 固定使用导出时的说话人与分块。

默认优先使用 OpenVINO CPU。使用核显时，先安装 OpenVINO，在 Server 的推理策略里允许全部三个阶段的 OpenVINO GPU，再启动服务。Client 可按名称选显卡，初次编译可能需要数十秒。也可选 ONNX CPU 或 CUDA。Beatrice 与 RVC 的选择分开保存。

## RVC 与延迟

- **支持 CUDA 质量预设时，默认使用质量 E。** 日常使用选 E，负载较高时选均衡 D，需要进一步提速时选性能 F。手动保存的选择会保留。
- 超级质量 A 和超级性能 G 面向特殊需求，不建议日常使用。A 适合硬件充裕、愿意用更多算力追求音质的用户。G 适合低配设备或多路并发，优先保障处理速度，允许牺牲部分音质。
- 服务端提供五档预设时，CPU、OpenVINO GPU、NPU 和 ROCm 也可以在「推理设置」里选择质量。建议先试质量 E。各设备实际使用的精度和速度有所不同。旧设置仍然有效。
- OpenVINO 用户按名称选择显卡。CPU 用户先用短音频确认能否跟上实时处理。
- 吐字不完整时，先试 3 秒额外推理与 85 ms 交叉淡化。断音时增大分块，延迟积累时在静音处重置缓冲。声音不符时检查模型训练时使用的嵌入器。
- Intel NPU 和 ROCm 均为实验性功能。Windows 下在 Hybrid 独立环境手动安装 [AMD 版 PyTorch](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/install/installryz/windows/install-pytorch.html)。在 Server 允许 ROCm 并重启服务，再到 Client 选择。支持标准内容特征、音高提取和原始 RVC v2 PTH 解码。仅有 ONNX 的音色若要在 ROCm 上解码，仍需 MIGraphX。限独占会话，尚未在 AMD 硬件上验证。

[多窗口](windows-setup.zh-CN.md#shared-rvc) · [音质和速度](development/voice-score.zh-CN.md) · [引擎仓库](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.zh-CN.md)
