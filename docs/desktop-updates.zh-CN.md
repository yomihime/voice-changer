# 安装包与更新

[主页](../README.zh-CN.md) · [日本語](desktop-updates.md) · 简体中文 · [English](desktop-updates.en.md)

第一次用，选 **Desktop** 就好。已经有一台电脑在跑 Server 的话，手边这台只需要 **Client**。

从[发布页](https://github.com/yomihime/voice-changer/releases)选择 Windows x64 ZIP，解压至可写目录并保留文件结构。

| 使用方式 | 压缩包 | 启动入口 |
| --- | --- | --- |
| 本机变声 | Desktop · `voice-changer-desktop-<version>-windows-x64.zip` | `Start.bat` |
| 连接已有服务 | Client · `voice-changer-native-<version>-windows-x64.zip` | `VoiceChangerNative.exe` |
| 单独提供服务 | Server · `voice-changer-server-native-<version>-windows-x64.zip` | `VoiceChangerServer.exe` |

首次使用请先[准备运行环境](windows-setup.zh-CN.md)。只连接远端的客户端无需安装 Python。缺少另一端时可在更新窗口选择下载，或定位已有程序。

## 选择引擎

Desktop 包含两端应用。引擎和依赖在 Server「组件」中按需安装，一次运行一个引擎。

| 引擎 | 适用场景 |
| --- | --- |
| **Hybrid** | 首次使用推荐。支持 RVC v2、Beatrice V2 rc.0 和跨电脑共享 RVC 推理。 |
| **VCC v3** | 标准 RVC v2 PTH 搭配 RMVPE 可走 VCC v3，不兼容的组合沿用旧版处理。 |
| **RVC Official** | 用上游 RVC 实现对比同一个音色。 |

[准备模型](windows-setup.zh-CN.md) · [音质与性能](development/voice-score.zh-CN.md) · [备份](faq.zh-CN.md)

### 从旧版本升级

先停止变声和录音，按[备份清单](faq.zh-CN.md#backup)保存设置、模型和录音。

- **正式版 1.0.0**　先停止服务，将 Client 和 Server 都更新至 1.1.0，顺序不限。任一端仍为 1.0.0 时，请继续使用 Hybrid 1.19.0。
- **Alpha、Beta 或 RC**　将正式版 ZIP 解压到新目录，在首次启动前迁移设置和模型。

两端更新后，在 Server「组件」中选择 Hybrid 1.20.0，并准备[两份 PT 权重](windows-setup.zh-CN.md#pth)。跨电脑连接时，请一并确认远端 Client 的版本。轻量包文件名中的 `cpu` 表示分发形式，安装时仍可选择支持的 GPU 运行时。

## 引擎更新和回滚

Hybrid 可以单独更新。组件中心会在所选通道里找出当前 Client 能使用的最新版本。下载前可以看到最低 Client 版本。独立部署 Server 时，如果没有检测到本机 Client，请对照连接它的电脑确认版本。只有点击并确认下载后才会传输安装包。

第一次用新档位，Server 可能需要一些时间。Client 底部会显示编译、载入设备和预热进度。比如「RVC 2/3」表示前两个阶段已经载入，正在处理第三个阶段。看到后台准备提示时可以继续操作。

在 Server 的组件页选择获取引擎，确认来源和版本后下载。停止服务，再安装选中的 ZIP。更新其他已安装引擎不会改变当前选择。使用「回退」选择引擎，可恢复其上一次安装和对应设置，模型保留。

## 更新应用

打开组件中心后，会先读取本机的安装信息。点「检查更新」才会查询线上版本。进度条来回移动时正在检查或验证，下载时会显示百分比。

Client 和 Server 的「关于」分别显示本机安装的版本和按本地时区换算的发布日期。旧包没有日期时只显示版本。引擎版本来自当前连接的 Server。

更新由你手动发起。更新清单长期有效，暂不更新也能正常启动已安装的应用。

在 Client 顶栏 ⓘ 或 Server「关于」中选择「检查更新」。需要添加另一端时打开「应用管理」。

从 Beta 起，更新器会验证更新清单的签名和文件哈希。Windows 显示的 EXE 发布者由另一套代码签名机制验证。

Alpha 未签名，请核实来源。SHA-256 可以检查文件完整性，不能确认发布者身份。下载后关闭目标应用，更新 Server 前同时停止服务，再应用更新。可以暂缓更新。离线更新时，将单体 ZIP 与同一发布者提供的 `manifest.json` 放在一起，不同仓库的包分目录保存。

## 更新通道与旧版迁移

- **正式版更新**　Client、Server 和 Hybrid 各自维护版本列表。选中组件后，更新器会匹配可用的最新版本。首次从预发布版迁到正式版时，请手动下载新包，解压到单独目录。
- **从旧版迁移**　把新包解压到单独目录，退出两端应用并停止服务。首次启动前，分别打开新包 `Client` 和 `Server` 里的 `update.exe`，点击「从旧版迁移」，选择自己旧安装里对应的同名文件夹。
- **遇到问题**　Client「关于」里可以打开使用指南。两端的「复制诊断信息」只复制到剪贴板，确认内容后再决定是否分享。

迁移会复制 Client 设置、Server 显示偏好和模型，跳过已有的配置文件和已占用的模型槽。录音和运行环境保留在原处。记得在新 Server 中准备好运行环境，确认变声正常再整理旧目录。
