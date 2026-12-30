# 第一次变声

[主页](../README.zh-CN.md) · [日本語](windows-setup.md) · 简体中文 · [English](windows-setup.en.md)

将 Windows x64 桌面版 ZIP 解压到可写目录，打开 `Start.bat`。启动后不会自动开始变声。两端默认跟随系统语言，无法匹配时显示日文。在设置中选择语言后会自动保存。

## 需要准备什么？

- **本机变声**　需要 Windows x64 和可写目录。用 RVC v2 PTH 时，推荐兼容的 NVIDIA 显卡和 PyTorch CUDA。手里有兼容的 ONNX，也可以先用 OpenVINO CPU 试试。
- **另一台电脑负责变声**　手边只需安装 Client。Python、模型和推理用的显卡都在 Server 那边准备。
- **用于通话**　准备麦克风和虚拟音频线等能把主输出送进通话软件的设备。想先自己听听，接上耳机就好。

## 准备 Server

1. 在「组件」里准备 Python 和 uv。所有下载都由你手动开始。
2. 点「在线获取引擎」，选择 **RVC Hybrid**，再用「安装引擎 ZIP」导入。需要补装时，点「安装依赖」选择已安装的引擎。
3. 使用 RVC 时，按下表准备对应版本的权重。只用 Beatrice 可以跳过。

使用 Server 1.1.0 添加第二个引擎时，会复用本地已有的相同依赖包。确认界面只计算还需下载的部分。在支持硬链接的磁盘上，相同的大型库文件也会共享。请通过「组件」更新或移除引擎，避免直接修改共享文件。

<a id="pth"></a>
### 按 Hybrid 版本和音色格式选择组件

| 使用的版本 | RVC 基础权重 | 兼容 RTX 上的标准 PTH |
| --- | --- | --- |
| Desktop 1.1.0 · Hybrid 1.20.0 | `hubert_base.pt` + `rmvpe.pt` | 32/40/48 kHz、带 F0 时可单装 TensorRT-RTX |
| Desktop 1.0.0 · Hybrid 1.19 | `content_vec_500.onnx` + `rmvpe.onnx` | PyTorch CUDA，可加装 TensorRT-RTX |

从 1.0.0 升级时，请先[更新两端应用](desktop-updates.zh-CN.md)，然后再换 Hybrid。建议保留原来的 ONNX 权重，方便回退。

| 手里的音色 | 启动服务前准备 |
| --- | --- |
| 标准 RVC v2 PTH | 想直接读取原文件，或使用 RTX 20 系等旧卡，选兼容的 PyTorch CUDA。[如何选择运行时](hybrid.zh-CN.md#runtime) |
| 兼容的 RVC v2 ONNX | 选 ONNX Runtime 或 OpenVINO，无需转换器。 |
| [Beatrice V2 rc.0 ZIP](hybrid.zh-CN.md#beatrice) | 安装 OpenVINO，先试试 CPU。 |

想用 ONNX Runtime 或 OpenVINO 跑 PTH，需要能生成 ONNX 副本的环境。缺少时再补装「PTH 转换器」就好，独立转换器最多下载约 149 MiB。原始 PTH 和随附的 index 都会保留。

## 设置 Client

1. 在 Server 启动服务，等待就绪。在同一台电脑的 Client 中打开「模型管理」，导入有权使用的模型。
2. 选好音色、麦克风和主输出。想先听听自己的声音？把监听设成耳机就好。
3. 开始变声。如有断音，先[调整分块和设备](hybrid.zh-CN.md)。

**连接另一台电脑时**　从已有音色中选择。模型要在运行 Server 的电脑上导入。

[常见问题与数据迁移](faq.zh-CN.md)

<a id="shared-rvc"></a>
## 多窗口与连接

停止变声后将独占改为共享。本机连接时，Hybrid RVC 可打开新共享窗口，分别选择不同声音，最多 5 路，实际数量取决于负载。连接失败时核对两端端口，在 Client 按 F5 重试。跨电脑使用请先[设置局域网](server-gui.zh-CN.md)。

## 我能听见，朋友也能听见吗？

使用虚拟音频线时，Client 的主输出选播放端，通话软件的麦克风选录制端。监听留给耳机。自己听见了，朋友却听不到，先看通话软件的输入电平。

[声音从哪里来，又去了哪里](architecture.zh-CN.md) · [遇到问题](faq.zh-CN.md)


<a id="everyday"></a>
## 通话前，先悄悄试一句

戴上耳机，试着说一句「早上好」。换个音高，再把同一句话说一遍。两次放在一起听，比盯着参数好选多了。

| 想试试 | 怎么做 |
| --- | --- |
| 录下来慢慢听 | 在实时变声里点「录制主输出」，停止后打开「录音目录」。如果开着直通，录音里也会有原声。 |
| 不打开麦克风，比较两种音色 | 在「文件变声」里拖入一份 WAV，确认保存位置，按 F9。 |
| 对比变声前后的音高和强弱 | 把同一次录音的原声和变声结果保存为 48 kHz 单声道 WAV，拖入 [Voice Score Kit](../scoring/README.zh-CN.md)。 |
| 看声音等在了哪里 | 打开「延迟分析」，分别看主输出和监听。声卡和外部降噪软件带来的等待还要另算。 |

最小化到托盘后，变声和录音都会继续。聊完天，记得看看录音和原声直通有没有关掉。

[接着挑音色](hybrid.zh-CN.md) · [遇到问题](faq.zh-CN.md)
