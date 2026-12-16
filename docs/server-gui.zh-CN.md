# Voice Changer Server

[主页](../README.zh-CN.md) · [日本語](server-gui.md) · 简体中文 · [English](server-gui.en.md)

打开 `VoiceChangerServer.exe`，完成[首次配置](windows-setup.zh-CN.md)，选择引擎并启动。进度条显示准备状态，出现错误时查看日志。

- **切换引擎**　停止服务，在组件中切换后重新启动。各引擎共享模型槽位。
- **设备权限**　在 Server 允许可用设备，在 Client 选择实际推理设备。
- **托盘**　关闭窗口时选择最小化到托盘，服务会继续运行。
- **语言**　在设置中选择跟随系统、简体中文、日本語或 English。主题、配色和语言自动保存。

## 局域网连接

在可信的局域网内，停止服务，在「局域网」页选择内网地址、设置端口并保存。重新启动服务，把配对信息填入 Client。只用一台 Client 远程变声时，保留「独占」即可。

![麦克风和耳机连接 Client，另一台电脑上的 Server 负责变声](images/lan-zh-CN.svg)

图中使用的是客户端的麦克风和输出设备。控制服务器上的音频设备需要引擎支持和单独授权。

局域网客户端可以选择已登记的音色。导入、编辑和删除模型需要在运行 Server 的电脑上打开 Client，通过本机连接操作。

<a id="shared-lan"></a>
## 多个客户端共用一个 Hybrid Worker

使用支持共享的 Hybrid RVC 配置时，每个人都能单独选音色、调参数和清理自己的缓冲。配置兼容时，Worker 可以复用内容特征提取和音高估计模型，减少重复加载。

![Host 分别转发 A、B 两路音频，Hybrid Worker 为每路保留独立参数和缓冲，共用兼容的前置模型](images/shared-zh-CN.svg)

1. **Server**　启动 Hybrid，在「共享会话」开启「局域网共享」并设置上限。每次重启服务后都要重新开启。
2. **每台 Client**　完成配对，按 F5 刷新。停止变声，从「独占」切到「共享」，选择音色后开始变声。

最多允许 5 路会话，实际可用路数取决于模型、设备和当前负载。Beatrice 仅支持独占。

[Python 与 Linux 启动方式](server-reference.zh-CN.md#linux-源码入口) · [更新引擎](desktop-updates.zh-CN.md)
