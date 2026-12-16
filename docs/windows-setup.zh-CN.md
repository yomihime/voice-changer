# 第一次变声

[主页](../README.zh-CN.md) · [日本語](windows-setup.md) · 简体中文 · [English](windows-setup.en.md)

将 Windows x64 桌面版 ZIP 解压到可写目录，打开 `Start.bat`。启动后不会自动开始变声。两端默认跟随系统语言，无法匹配时显示日文。在设置中选择语言后会自动保存。

## 准备 Server

1. 在「组件」中准备 Python 和 uv。下载都需要手动确认。
2. 选择 RVC Hybrid，安装所需依赖。已有完整包可从本地 ZIP 安装。
3. 使用 RVC 时添加 ContentVec 500 和 RMVPE 权重，启动服务并等待就绪。

## 设置 Client

1. 在模型管理中导入可信的 RVC v2 PTH、ONNX 或 [Beatrice V2 rc.0 ZIP](hybrid.zh-CN.md#beatrice)。没有 PTH 转换环境时使用兼容 ONNX。
2. 选中声音、麦克风和主输出。监听建议使用耳机。
3. 开始变声。如有断音，先[调整分块和设备](hybrid.zh-CN.md)。

**有 PTH 文件时**　Hybrid 会保留原始 PTH 和可选的 index，首次转换时生成 ONNX。桌面版需要在 Server 安装 VCC Legacy 或 RVC Official 及其依赖，供转换使用。装好后选回 Hybrid，重启服务。直接导入兼容的 ONNX 可以跳过这一步。

**连接另一台电脑时**　从已有音色中选择。模型要在运行 Server 的电脑上导入。

[常见问题与数据迁移](faq.zh-CN.md)

<a id="shared-rvc"></a>
## 多窗口与连接

停止变声后将独占改为共享。本机连接时，Hybrid RVC 可打开新共享窗口，分别选择不同声音，最多 5 路，实际数量取决于负载。连接失败时核对两端端口，在 Client 按 F5 重试。跨电脑使用请先[设置局域网](server-gui.zh-CN.md)。
