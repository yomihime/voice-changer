# Hybrid 模型与推理设置

[主页](../README.zh-CN.md) · [日本語](hybrid.md) · 简体中文 · [English](hybrid.en.md)

用 RVC 边玩游戏边变声，或是开直播时，建议先选 **200 ms** 分块。让平时用的程序一起运行，听听有没有断音，再看看缓冲曲线。如果声音连贯、缓冲没有持续增长，就可以依次试试 160 ms 和 120 ms。偶尔断音也建议退回长一档。

40 ms 和 80 ms 分块也能保留 85 ms 交叉淡化，但更容易受瞬时负载影响。多人共用时，Server 可以合并处理音高估计。这个选项会额外占用显存，默认关闭。

RVC v2 和 Beatrice V2 rc.0 使用同一套模型槽位。更换引擎后，不兼容的模型仍可见。移动或删除会影响所有引擎。

<a id="runtime"></a>
## 我的音色适合哪一种？

1. 在 Server 勾选 **TensorRT-RTX** 和 **PyTorch CUDA**，确认后再下载。兼容的 RTX（Ampere 及以后，Windows WDDM）会默认推荐这两项。使用 ONNX 音色或自定义嵌入器时，再加装 ONNX Runtime 或 OpenVINO。
2. Client 选择「自动」搭配超级质量 A、质量 E、均衡 D、性能 F 或超级性能 G。48 kHz、带 F0 的标准 RVC v2 PTH 使用默认嵌入器、开启 CUDA Graph 并关闭音高微批时，优先使用 TensorRT-RTX。首次会保留原始 PTH，另做转换和编译，之后复用缓存。准备失败时自动回到 PyTorch CUDA。想直接从原始 PTH 推理，手动选择 PyTorch CUDA 即可。
3. **想听听差别，手动选一次试试。** 确认后，下次变声或转换文件时生效。指定的运行时无法使用时，Client 会停下来提示你。可以切回「自动」，或[检查可用选项](faq.zh-CN.md#runtime)。

## 想快一点切回熟悉的声音

在 Client 的模型列表里，可以按原始文件筛选 **PTH** 和 **ONNX**。自动转换的副本沿用原模型的槽位、编号和封面。

使用 TensorRT-RTX 时，停止服务，打开 Server「推理策略」→「推理档位缓存」。设置会在下次启动服务时保存并生效。

- **显存**　默认自动保留上一档 30 秒，只留一套备用计算图。即使选了「保留上一档」，显存紧张时也会自动释放。
- **预测预热**　本机独占连接时，空闲引擎会在连接或确认选档后提前准备。适用于「自动」运行时的 A、E、D、F、G 档。首次编译或连上就点启动，仍然需要等待。
- **磁盘和系统内存**　磁盘默认开启，重启后可以复用编译结果。系统内存默认关闭，上限可设为 256 MiB～64 GiB，默认 2 GiB，停止服务时释放。运行计算图仍需要显存。

<a id="beatrice"></a>
## Beatrice ONNX

使用 Hybrid 1.15.0 或更高版本，在 Client 导入原始 ZIP 并选择独占模式。ZIP 会保留，可以更换说话人和分块长度（80、160、200 ms）。已导出的兼容 ONNX 固定使用导出时的说话人与分块。

默认优先使用 OpenVINO CPU。使用核显时，先安装 OpenVINO，在 Server 的推理策略里允许全部三个阶段的 OpenVINO GPU，再启动服务。Client 可按名称选显卡，初次编译可能需要数十秒。也可选 ONNX CPU 或 CUDA。Beatrice 与 RVC 的选择分开保存。

## 索引范围怎么选？

选中有配套索引的 RVC 模型，在 Client 的「推理与衔接」里就能看到「索引范围」。默认跟随档位，A 完整检索，E、D 查询最近 42 帧，F、G 查询最近 16 帧。每帧约 20 ms，长分块会自动扩大查询范围，覆盖拼接区域。

缩短范围可以减轻检索负担。如果觉得音色变了，可以切回「完整检索」听听差异。索引混合为 0% 时，任何范围都不会触发检索。

## RVC 与延迟

- **支持 CUDA 质量预设时，默认使用质量 E。** 日常使用选 E，负载较高时选均衡 D，需要进一步提速时选性能 F。手动保存的选择会保留。
- 超级质量 A 和超级性能 G 面向特殊需求，不建议日常使用。A 适合硬件充裕、愿意用更多算力追求音质的用户。G 适合低配设备或多路并发，优先保障处理速度，允许牺牲部分音质。
- 服务端提供五档预设时，CPU、OpenVINO GPU、NPU 和 ROCm 也可以在「推理设置」里选择质量。建议先试质量 E。各设备实际使用的精度和速度有所不同。旧设置仍然有效。
- OpenVINO 用户按名称选择显卡。CPU 用户先用短音频确认能否跟上实时处理。
- 吐字不完整时，先试 3 秒额外推理与 85 ms 交叉淡化。断音时增大分块，延迟积累时在静音处重置缓冲。声音不符时检查模型训练时使用的嵌入器。
- Intel NPU 和 ROCm 均为实验性功能。Windows 下在 Hybrid 独立环境手动安装 [AMD 版 PyTorch](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/install/installryz/windows/install-pytorch.html)。在 Server 允许 ROCm 并重启服务，再到 Client 选择。支持标准内容特征、音高提取和原始 RVC v2 PTH 解码。仅有 ONNX 的音色若要在 ROCm 上解码，仍需 MIGraphX。限独占会话，尚未在 AMD 硬件上验证。

[多窗口](windows-setup.zh-CN.md#shared-rvc) · [音质和速度](development/voice-score.zh-CN.md) · [引擎仓库](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.zh-CN.md)
