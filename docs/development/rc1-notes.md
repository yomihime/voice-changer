# VCClient v1.0.0-rc.1

[Windows x64 · Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.1/voice-changer-desktop-1.0.0-rc.1-windows-x64.zip) · [日本語](#ja) · [简体中文](#zh) · [English](#en)

<a id="ja"></a>

## 日本語

Client と Server を更新したら、Server で Hybrid 1.18.0-rc.1 も選んでね。

- 小さな声や息づかいを残したいときは、変声を止めて「NVIDIA AFX」の「入力のみ」で「ささやき」を試してみてください。キーボードやマウスの音も少し抑えます。
- Hybrid の RVC で、GPU メモリの使い方を見直し、CPU や Intel 内蔵 GPU での処理も軽くしました。
- 無音が続くと計算の一部を休ませ、話し始めに必要な音の履歴は残します。

正式版の前にお試しいただける Preview 版です。Intel NPU と AMD ROCm は実験的な対応で、実機では未確認です。

<a id="zh"></a>

## 简体中文

更新 Client 和 Server 后，请在 Server 里单独更新 Hybrid 1.18.0-rc.1。

- 想保留耳语和呼吸声时，先停止变声，在 NVIDIA AFX 中选择「仅输入」和「轻声保护」。它也会稍微减轻说话时的键鼠点击声。
- Hybrid 的 RVC 优化了显存使用，也减轻了 CPU 和 Intel 核显的计算负担。
- 长时间静音时会暂停部分计算，保留重新开口需要的声音历史。

本次为 Preview 预发布版。Intel NPU 和 AMD ROCm 仍为实验性适配，尚未实机验证。

<a id="en"></a>

## English

Update Client and Server, then update Hybrid to 1.18.0-rc.1 in Server.

- To keep more whispers and breaths, stop conversion and choose Soft voice with input only in NVIDIA AFX. It also softens keyboard and mouse clicks while you speak.
- Hybrid RVC uses GPU memory more efficiently and reduces work on the CPU and Intel integrated graphics.
- During sustained silence, Hybrid pauses some calculations and keeps the audio history needed when speech resumes.

This release candidate is on Preview. Intel NPU and AMD ROCm remain experimental and unverified on hardware.

Windows x64 · Pre-release · Signed update catalog · Unsigned Windows executables
