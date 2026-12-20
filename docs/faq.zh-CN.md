# 常见问题与数据迁移

[使用指南](README.zh-CN.md) · [日本語](faq.md) · 简体中文 · [English](faq.en.md)

## 没有声音或听到原声

- **麦克风电平不动**　检查输入设备与 Windows 麦克风权限，重新选择麦克风。
- **自己听不到**　将监听设备设为耳机，从低音量开始。监听和主输出可以分开设置。
- **通话对方听不到**　使用虚拟音频线时，将 Client 主输出设为虚拟线的播放端，通话软件的麦克风设为它的录制端。加入通话前先看通话软件的输入电平。
- **对方听到原声**　关闭原声直通，检查通话软件是否直接选了物理麦克风。

## 断音、爆音或延迟累积

**刚开口就觉得慢**　用 Hybrid 单独跑 RVC 时，把平常玩的游戏也打开。在「模型设置」里从 200 ms 开始，依次试试 160 ms、120 ms，按 F6 应用。额外推理用的是刚说过的话，选 5 秒也不用多等 5 秒。

断音时先将分块调大一档。RTF 持续高于 1 说明推理跟不上实时输入，试试更轻的档位，或减少同时变声的人数。等到说话间隙再按 F7 清理积压的缓冲。出现削波失真时先降低输入和输出增益。

<a id="runtime"></a>
## 模型、设备或连接不可用

- **PTH 导入失败**　在 Server 所在的电脑上导入。需要 ONNX 副本时，先检查 [PTH 转换器](windows-setup.zh-CN.md#pth)。PyTorch CUDA 可以直接读取兼容的 PTH。
- **找不到运行时，或选项是灰色的**　选择栏需要 Hybrid 1.16+ 和配套的应用。确认 Server 已[安装并允许使用](server-gui.zh-CN.md#runtime)，再到 Client 按 F5。只有 PyTorch CUDA 时，还不能用 ONNX 音色。
- **共享时换不了音色**　大家还在说话时，服务可能暂时无法加载新音色或新设置。等其他人结束变声再试一次吧。
- **没有 CUDA 选项**　停止服务，在 Server「组件」检查 Hybrid 的 CUDA 依赖。在「推理策略」中允许需要的阶段使用 CUDA，重启服务后在 Client 按 F5。
- **另一台电脑连不上**　核对[局域网地址、端口和配对信息](server-gui.zh-CN.md)。服务重启后使用新的配对信息，多人使用还需重新开启「局域网共享」。

<a id="backup"></a>
## 更新或换电脑前备份什么

停止变声和录音，退出两端并停止服务后备份。下表为桌面版常用保存位置。自定义数据目录时，以 Server 打开的「数据目录」为准。

| 内容 | 位置 |
| --- | --- |
| 客户端设置和快捷键 | `Client/config/` |
| 录音 | `Client/recordings/` |
| 模型、索引、各引擎设置 | `Server/server/` |
| 共用权重 | `Server/resources/pretrain/` |
| Server 界面设置 | `Server/.runtime/server-gui/settings.json` |

离线迁移包不含个人模型和设置。确认新目录运行正常后再处理旧目录。

<a id="feedback"></a>
## 反馈问题与建议

先[搜一下已有反馈](https://github.com/yomihime/voice-changer/issues?q=is%3Aissue)。没找到相同情况的话，选最接近的一项就好。

[程序故障](https://github.com/yomihime/voice-changer/issues/new?template=01-bug.yml) · [安装更新](https://github.com/yomihime/voice-changer/issues/new?template=02-install.yml) · [声音问题](https://github.com/yomihime/voice-changer/issues/new?template=03-audio.yml) · [延迟和负载](https://github.com/yomihime/voice-changer/issues/new?template=04-performance.yml) · [功能建议](https://github.com/yomihime/voice-changer/issues/new?template=05-feature.yml)

如果声音断断续续，告诉我们是对方听见了，还是只有自己监听时听见。如果越用越慢，记下用了多久、RTF 和缓冲大概从多少变到多少，会很有帮助。

在 Client 顶栏 ⓘ 或 Server「关于」里可以「复制诊断信息」。复制不会自动发送。**反馈会公开显示。** 粘贴前请隐去用户名、文件路径、网络地址、配对码和密钥。请勿上传录音或模型。
