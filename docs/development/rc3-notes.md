# VCClient v1.0.0-rc.3

[Windows x64 · Desktop ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.3/voice-changer-desktop-1.0.0-rc.3-windows-x64.zip) · [Client ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.3/voice-changer-native-1.0.0-rc.3-windows-x64.zip) · [Server ZIP](https://github.com/yomihime/voice-changer/releases/download/v1.0.0-rc.3/voice-changer-server-native-1.0.0-rc.3-windows-x64.zip)

[日本語](#ja) · [简体中文](#zh) · [English](#en)

<a id="ja"></a>

## 日本語

Preview 版です。変声と録音を止めて[バックアップ](../faq.md#backup)を取り、Client と Server を更新してください。エンジンは Server の「構成」で個別に更新します。

- **Hybrid 1.19.0-rc.1** は Client RC 2 以降が必要です。対応する RTX では TensorRT-RTX と PyTorch CUDA を導入し、「自動」＋高品質 E、200 ms から試してみてください。対応する 48 kHz・F0 ありの RVC v2 PTH で A・E・D・F を選べます。初回のコンパイル中は Client に進み具合が表示されます。次回からは[キャッシュ](../hybrid.md#runtime)を再利用します。
- **VCC 3.0.0** は標準の RVC v2 PTH と RMVPE に対応します。非対応のモデルやブロック長には従来の処理を使います。RVC Official は 1.2.0 を引き続き使えます。
- **Client** では元のファイル形式でモデルを絞り込み、索引の検索範囲も選べます。
- [リモート接続](../server-gui.md)は信頼できる相手とだけお使いください。不特定多数には公開しないでください。外部からの接続には HTTPS とペアリングが必要です。LAN でも両方を有効にしておくことをおすすめします。HTTP は音声を暗号化しません。

<a id="zh"></a>

## 简体中文

这是 Preview 预发布版。先停止变声和录音，[备份设置、模型和录音](../faq.zh-CN.md#backup)，再更新 Client 和 Server。引擎在 Server「组件」里单独更新。

- **Hybrid 1.19.0-rc.1** 最低要求 Client RC 2。兼容的 RTX 建议安装 TensorRT-RTX 和 PyTorch CUDA，先试「自动」＋质量 E、200 ms 分块。兼容的 48 kHz、带 F0 的 RVC v2 PTH 支持 A、E、D、F 四档加速。首次编译时 Client 会显示进度，之后可以复用[本机缓存](../hybrid.zh-CN.md#runtime)。
- **VCC 3.0.0** 支持标准 RVC v2 PTH 搭配 RMVPE。不兼容的模型或分块使用原有处理方式。RVC Official 沿用 1.2.0。
- **Client** 可以按原始文件格式筛选音色，也可以选择索引检索范围。
- [远程连接](../server-gui.zh-CN.md)仅供可信用户使用，请勿作为公共服务开放。外网连接必须使用 HTTPS 和配对。局域网也建议保持两项开启，HTTP 明文传输语音。

<a id="en"></a>

## English

This is a Preview release. Stop conversion and recording, [back up your data](../faq.en.md#backup), then update Client and Server. Update engines separately in Server under Components.

- **Hybrid 1.19.0-rc.1** requires Client RC 2 or later. On compatible RTX cards, install TensorRT-RTX and PyTorch CUDA. Start with Auto, Quality E and 200 ms blocks. Presets A, E, D and F support RTX acceleration for compatible 48 kHz RVC v2 PTH voices with F0. Client shows progress during the first compilation. Later runs reuse the [local cache](../hybrid.en.md#runtime).
- **VCC 3.0.0** supports standard RVC v2 PTH voices with RMVPE. Other models or unsupported block sizes use the previous pipeline. RVC Official stays at 1.2.0.
- **Client** lets you filter voices by original file format and choose how much history to search in an index.
- Use [remote access](../server-gui.en.md) only with people you trust. Do not run a public service. Internet connections require HTTPS and pairing. Keep both enabled on your LAN too. HTTP sends audio in clear text.
