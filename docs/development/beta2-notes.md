# v0.3.0-beta · Beta 2

[Windows x64 · Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v0.3.0-beta/voice-changer-desktop-0.3.0-beta-windows-x64.zip) · [简体中文](#zh) · [English](#en)

<a id="ja"></a>
## はじめての一声まで、もう少しスムーズに

初めての方は Desktop ZIP を新しいフォルダーに展開して、`Start.bat` を開いてね。Server が次の手順を案内します。

- **声を聴きながら。** ローカルの Hybrid を専用モードですべて CUDA で動かすとき、再生前の待ち時間を短くしました。自動クリアは話の切れ目を待ち、出力とモニターを別々に調整します。
- **マイクの雑音が気になったら。** 対応する NVIDIA GPU では「音声処理」から AFX を追加できます。初期設定はオフ。まずは入力だけで試してね。入力と出力の併用は遅延が増えるためおすすめしません。
- **声を選びやすく。** 切り替えたときにモデル画像が消える不具合を修正。画面の切り替えや更新画面の表示も滑らかになりました。

Beta 1 からは Client と Server をそれぞれ更新してください。Server の更新前にサービスを停止します。Alpha からは新しいフォルダーに展開し、初回起動前に各フォルダーの `update.exe` で設定やモデルを移行できます。更新チャンネルはアプリごとに選べます。

<a id="zh"></a>
## 从第一句开始

首次使用请把 Desktop ZIP 解压到新目录，打开 `Start.bat`，跟着 Server 的提示准备环境。

- 本机独占 Hybrid 全 CUDA 模式降低了播放预缓冲。自动清理会等到说话间隙，主输出和监听分别处理。
- 兼容的 NVIDIA 显卡可在「音频处理」中按需安装 AFX。默认关闭，建议先用输入降噪。输入和输出同时处理会叠加延迟。
- 修复切换音色后封面消失，改善页面过渡和组件中心显示。两端均可选择更新通道和复制诊断信息。

Beta 1 请分别更新 Client 和 Server，更新 Server 前先停止服务。从 Alpha 迁移时请解压到新目录，在首次启动前分别打开两端的 `update.exe` 导入设置和模型。

<a id="en"></a>
## Getting started

Extract the Desktop ZIP to a new folder and open `Start.bat`. Server will guide you through setup.

- All-CUDA Hybrid sessions in local exclusive mode start playback with less buffering. Automatic cleanup waits for pauses and handles the main output and monitor independently.
- Optional NVIDIA AFX is available under Audio on compatible GPUs. It starts disabled. Try input only, as processing both input and output adds latency.
- Model covers stay visible when switching voices. Page transitions and the update window are smoother. Each app has its own update channel and a copy diagnostics option.

On Beta 1, update Client and Server separately. Stop the service before updating Server. From Alpha, extract to a new folder and run each app’s `update.exe` before first launch to import settings and models.

---

Hybrid 1.16.0 · Windows x64 · Pre-release · Signed update catalog · Unsigned Windows executables
