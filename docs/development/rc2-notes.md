# VCClient v1.0.0-rc.2

[Windows x64 · Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.2/voice-changer-desktop-1.0.0-rc.2-windows-x64.zip) · [日本語](#ja) · [简体中文](#zh) · [English](#en)

<a id="ja"></a>

## 日本語

いつもの声でもう少し早く話し始められるように、起動時のファイル確認とモデルの準備を見直しました。

- 更新画面で、今どこまで進んだかがわかります。画面の切り替えは Windows のアニメーション設定に合わせました。
- 短いブロックでの再生を調整しました。音が途切れるときは、まず 200 ms で試してみてください。
- Hybrid は長めの音声履歴を使うときのコピーを減らし、複数の接続で推論結果を個別に扱うようにしました。

Preview 版です。Client と Server を更新したら、Server の「構成」で **Hybrid 1.18.0-rc.2** も選んでください。Intel NPU と AMD ROCm は実験的な対応で、実機では未確認です。

<a id="zh"></a>

## 简体中文

这次调整了启动时的文件校验和模型准备顺序，让常用的音色更早就绪。

- 组件中心会显示检查、下载、验证和应用更新的进度。界面过渡跟随 Windows 动画设置。
- 调整了短分块播放。如果偶尔听见断音，可以先从 200 ms 分块试起。
- Hybrid 减少了长历史音频的重复拷贝，改进了多路推理的调度和输出隔离。

这是 Preview 预发布版。更新 Client 和 Server 后，请在 Server 的「组件」里单独更新 **Hybrid 1.18.0-rc.2**。Intel NPU 和 AMD ROCm 仍为实验性适配，尚未实机验证。

<a id="en"></a>

## English

Your preferred voice can be ready sooner thanks to changes in the order of file checks and model warm-up.

- The component center shows progress as it checks, downloads, verifies and applies updates. Transitions follow your Windows animation settings.
- Playback timing has been adjusted for short blocks. If you hear gaps, try a 200 ms block first.
- Hybrid copies less audio when using long histories and keeps concurrent sessions’ inference results separate.

This is a Preview release. After updating Client and Server, update **Hybrid 1.18.0-rc.2** separately in Server under Components. Intel NPU and AMD ROCm remain experimental and untested on hardware.
