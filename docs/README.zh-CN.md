# 使用指南

[主页](../README.zh-CN.md) · [日本語](README.md) · 简体中文 · [English](README.en.md)

| 想做什么 | 从这里开始 |
| --- | --- |
| 第一次变声 | [安装、模型和音频设备](windows-setup.zh-CN.md) |
| 手里的音色该装什么 | [PTH、ONNX 与 Beatrice](windows-setup.zh-CN.md#pth) |
| 选运行时或调整延迟 | [Hybrid 设置](hybrid.zh-CN.md#runtime) |
| 和朋友共用一台服务器 | [共享会话](server-gui.zh-CN.md#shared-lan) |
| 连接另一台电脑 | [Server 与局域网](server-gui.zh-CN.md) |
| 单独升级引擎或回滚 | [安装包与更新](desktop-updates.zh-CN.md) |
| 比较音质与性能 | [引擎对比](development/voice-score.zh-CN.md) |
| 查看优化前后的实测数据 | [Hybrid 的速度与音质优化](development/hybrid-optimizations.zh-CN.md) |
| 排查问题或换电脑 | [常见问题与数据迁移](faq.zh-CN.md) |

## 项目结构

[Client](https://github.com/yomihime/voice-changer-client) 负责音频输入输出、模型管理与录音。Server 启动器管理组件和设备权限，Host 管理会话并将音频交给 Worker 处理。[Hybrid](https://github.com/yomihime/voice-changer-hybrid/blob/main/README.zh-CN.md) 支持 RVC v2 和 Beatrice V2 rc.0。另有 Legacy 和 Official 引擎可选。

源码开发时，在主仓库运行 `git submodule update --init client/frontend hybrid` 获取匹配的两个子模块。[构建和命令行（日文）](windows-reference.md) · [Python 启动器](server-reference.zh-CN.md) · [Alpha 构建与校验（日文）](development/alpha.md)
