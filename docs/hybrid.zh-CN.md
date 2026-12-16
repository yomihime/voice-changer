# Hybrid 模型与推理设置

[主页](../README.zh-CN.md) · [日本語](hybrid.md) · 简体中文 · [English](hybrid.en.md)

RVC v2 和 Beatrice V2 rc.0 使用同一套模型槽位。更换引擎后，不兼容的模型仍可见。移动或删除会影响所有引擎。

<a id="beatrice"></a>
## Beatrice ONNX

使用 Hybrid 1.15.0，在 Client 导入原始 ZIP 并选择独占模式。ZIP 会保留，可以更换说话人和分块长度（80、160、200 ms）。已导出的兼容 ONNX 固定使用导出时的说话人与分块。

默认优先使用 OpenVINO CPU。使用核显时，先安装 OpenVINO，在 Server 的推理策略里允许全部三个阶段的 OpenVINO GPU，再启动服务。Client 可按名称选显卡，初次编译可能需要数十秒。也可选 ONNX CPU 或 CUDA。Beatrice 与 RVC 的选择分开保存。

## RVC 与延迟

- NVIDIA 显卡可先试 CUDA 均衡档。OpenVINO 用户按名称选择显卡。CPU 用户先用短音频确认能否跟上实时处理。
- 吐字不完整时，先试 3 秒额外推理与 85 ms 交叉淡化。断音时增大分块，延迟积累时在静音处重置缓冲。声音不符时检查模型训练时使用的嵌入器。
- Intel NPU 和 ROCm 属于实验性独占路径，尚未实机验证。ROCm 需要另备 MIGraphX。请在 Server 放行后重启服务，异常时改用 CPU 或 GPU。

[多窗口](windows-setup.zh-CN.md#shared-rvc) · [音质和速度](development/voice-score.zh-CN.md) · [引擎仓库](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.zh-CN.md)
