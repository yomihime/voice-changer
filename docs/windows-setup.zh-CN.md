# 第一次变声

[主页](../README.zh-CN.md) · [日本語](windows-setup.md) · 简体中文 · [English](windows-setup.en.md)

将 Windows x64 桌面版 ZIP 解压到可写目录，打开 `Start.bat`。启动后不会自动开始变声。两端默认跟随系统语言，无法匹配时显示日文。在设置中选择语言后会自动保存。

## 准备 Server

1. 在「组件」里准备 Python 和 uv。所有下载都由你手动开始。
2. 点「在线获取引擎」，选择 **RVC Hybrid**，再用「安装引擎 ZIP」导入。需要补装时，点「安装依赖」选择已安装的引擎。
3. 使用 RVC 时准备 ContentVec 500 和 RMVPE 权重。只使用 Beatrice 可跳过。

<a id="pth"></a>
### 按模型格式准备

| 手里的文件 | 启动服务前要做什么 |
| --- | --- |
| RVC v2 PTH | 打开「组件」→「PTH 转换器」。已显示 ✓ 时直接使用现有环境。 |
| 兼容的 RVC v2 ONNX | 无需安装转换器。 |
| [Beatrice V2 rc.0 ZIP](hybrid.zh-CN.md#beatrice) | 首次使用建议安装 OpenVINO，选择 CPU。 |

独立转换器最多下载约 149 MiB 的 CPU 依赖，无需安装 Legacy 或 Official。Hybrid 导入时生成 ONNX，并保留原始 PTH 和可选的 index。

## 设置 Client

1. 在 Server 启动服务，等待就绪。在同一台电脑的 Client 中打开「模型管理」，导入有权使用的模型。
2. 选中声音、麦克风和主输出。监听建议使用耳机。
3. 开始变声。如有断音，先[调整分块和设备](hybrid.zh-CN.md)。

**连接另一台电脑时**　从已有音色中选择。模型要在运行 Server 的电脑上导入。

[常见问题与数据迁移](faq.zh-CN.md)

<a id="shared-rvc"></a>
## 多窗口与连接

停止变声后将独占改为共享。本机连接时，Hybrid RVC 可打开新共享窗口，分别选择不同声音，最多 5 路，实际数量取决于负载。连接失败时核对两端端口，在 Client 按 F5 重试。跨电脑使用请先[设置局域网](server-gui.zh-CN.md)。
