# 声音从哪里来，又去了哪里

[使用指南](README.zh-CN.md) · [日本語](architecture.md) · 简体中文 · [English](architecture.en.md)

麦克风和耳机留在手边。想把算力留给游戏，也可以把变声交给另一台电脑。

![声音从哪里来，又去了哪里](images/lan-zh-CN.svg)

1. **Client**　接收麦克风声音，把返回的声音分别送到通话软件和耳机。选模型和录音也在这里。
2. **Server**　准备引擎和组件，决定允许使用的设备与连接数量。
3. **Host**　把每个连接的音频交给对应的 Worker，再把结果送回原来的窗口。
4. **Worker**　用选中的模型合成声音。Hybrid 共享模式可以复用相同的权重，音高和前一句的声音历史仍各自保存。

在同一台电脑上用，整条声音链路都在本机。使用局域网时，对方的 Server 会收到变声前的音频，只和可信任的电脑配对。

## 我能听见，朋友也能听见吗？

使用虚拟音频线时，Client 的主输出选播放端，通话软件的麦克风选录制端。监听留给耳机。自己听见了，朋友却听不到，先看通话软件的输入电平。

![连接另一台电脑，或和朋友共用](images/shared-zh-CN.svg)

[连接另一台电脑，或和朋友共用](server-gui.zh-CN.md) · [边玩游戏边调延迟](hybrid.zh-CN.md) · [哪些地方变快了](development/hybrid-optimizations.zh-CN.md) · [引擎来源与版权](engine-sources.zh-CN.md)
