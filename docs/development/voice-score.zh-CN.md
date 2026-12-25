# 实时变声引擎怎么选

[日本語](voice-score.md) · 简体中文 · [English](voice-score.en.md)

[RVC v2 引擎对照](#rvc-benchmarks) · [Hybrid 五档预设（TensorRT-RTX）](#hybrid-presets) · [预设怎么选](../hybrid.zh-CN.md#presets) · [推理引擎来源与版权](../engine-sources.zh-CN.md)

**支持 CUDA 质量预设时，默认使用质量 E。** 日常使用选 E，负载较高时选均衡 D，需要进一步提速时选性能 F。手动保存的选择会保留。

超级质量 A 和超级性能 G 面向特殊需求，不建议日常使用。A 适合硬件充裕、愿意用更多算力追求音质的用户。G 适合低配设备或多路并发，优先保障处理速度，允许牺牲部分音质。

<a id="rvc-benchmarks"></a>

## RVC v2 引擎对照

性能分等于 100 除以每秒音频所需的估算 TFLOP，越高表示计算量越少，可以超过 100 分。

用同一个带 F0 的 48 kHz RVC v2 PTH 私有模型，输入一男一女各一句日语。逐块送入 PCM，计时到引擎返回变声 PCM。只比较流式处理，未计入应用启动、等待凑块、网络和播放延迟。

| 引擎 | 声音分 | 性能分 | T (TFLOP) | VRAM (MiB) | P50 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Hybrid 质量 E · TensorRT-RTX | 89.20 | 211.65 | 0.47247 | 1104 | 5.48 ms | 7.94 ms |
| Hybrid 均衡 D · TensorRT-RTX | 88.76 | 220.00 | 0.45454 | 1076 | 4.60 ms | 7.27 ms |
| Hybrid 性能 F · TensorRT-RTX | 86.91 | 234.96 | 0.42561 | 1014 | 4.21 ms | 6.98 ms |
| VCClient v3 · DirectML | 84.89 | 229.46 | 0.43581 | 1251 | 11.00 ms | 15.87 ms |
| RVC Official | 84.55 | 222.92 | 0.44860 | 1342 | 13.69 ms | 18.18 ms |

| 引擎 | 音色变化 | 频谱形状 | 音高轮廓 | 强弱节奏 |
| --- | ---: | ---: | ---: | ---: |
| Hybrid 质量 E · TensorRT-RTX | 91.98 | 91.07 | 80.50 | 91.33 |
| Hybrid 均衡 D · TensorRT-RTX | 90.59 | 90.80 | 80.95 | 91.43 |
| Hybrid 性能 F · TensorRT-RTX | 88.02 | 88.73 | 80.41 | 89.77 |
| VCClient v3 · DirectML | 91.20 | 90.51 | 75.86 | 73.40 |
| RVC Official | 91.65 | 90.36 | 74.27 | 72.93 |


- Windows 11 x64 (26300) · i7-12700K · RTX 5090 D v2 (621.47) · Python 3.12.14
- JVNV · `F2_happy_regular_38` + `M1_happy_regular_26` · 48 kHz mono PCM16 · 165 × 9,600 samples (33 s) · 静音 1 s + F2 + 0.5 s + M1 + 3.5 s + 尾部补零
- RVC v2 · L12 · RMVPE 0.03 · speaker 0 · pitch ±0 · index 0 · 200 ms / 额外推理 3 s / 交叉淡化 80 ms
- Hybrid · hubert_base.pt (L12) · rmvpe.pt · RMVPE E / D / F 310 ms
- Hybrid 1.20.0-rc.1 · TensorRT-RTX 1.8.2.18 · CUDA Graph · RMS 0.5 · SOLA 12 ms
  - E / D / F · FP16 HuBERT weights · D, F mixed FP16 decoder convolutions · F mixed RMVPE
- [VCClient v.3.0.0](https://github.com/w-okada/voice-changer/tree/ed1be2409e24347e5aa2a73d48a14d807c99c306/src/engines/rvc) · [rvcn / MSVC](../../third_party/rvcn/UPSTREAM.md) · DirectML FP32 · single graph · rolling F0 · SOLA 10 ms
- [RVC Official](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc) · 1.2.0 · PyTorch CUDA FP16 · CUDA Graph · SOLA 12 ms

独立 TensorRT-RTX 各档预热 10 块，轮换测 5 轮，每轮重置音频历史，共 825 块。VCClient v3 与 RVC Official 使用同机、同模型、同输入、同历史和淡化设置的历史数据，预热 9 块，同样测 5 轮。专用显存取转换期间约每 100 ms 采样的进程中位数，不含启动峰值。两次测量的后台负载可能不同。

对齐前 30 秒。音色变化和频谱形状参照同一模型的整句 FP32 输出，音高和强弱参照原声。按表格顺序取四项的加权几何平均（35%、30%、20%、15%），再对 5 轮取平均。

每次核心乘加按两次运算计，`T = 2 × 每块 MAC ÷ 0.2 ÷ 10¹²`。前端统一用 L12 和 RMVPE 估算，V3 解码器用相同裁剪范围的 Official 近似。Hybrid E 的解码器接收 316 帧，D 为 180 帧，F 为 100 帧。每块生成的波形长度为 Hybrid 600 ms、v3 290 ms、Official 310 ms。表中三个 TensorRT-RTX 档位的流模型只计算末尾 84 帧。性能分不计精度、访存和并行效率。

### 用自己的录音比较档位

在 [Voice Score Kit](../../scoring/README.zh-CN.md) 里选「三音频」。固定原声和[参考变声](../../scoring/README.zh-CN.md#target)，逐档替换变声结果，每档保存一份 HTML。「双音频」只算保留分，无法与表中的声音分直接比较。

仅凭音频能计算声学指标。性能分需要每块的计算量和分块时长，往返耗时需要实时日志。表中的引擎处理时间和显存占用另行测量。

[估算计算量](../../scripts/voice_cost.py) · [声音评分](../../scoring/score_voice.py) · [参考音频](../../scoring/voice_reference.py) · [波形与评分规则](../../scoring/PROTOCOL.zh-CN.md#waveforms)

在源码根目录运行以下命令可以单独打包评分工具。

```sh
python scripts/build_scorekit.py voice-score-kit.zip
```

<a id="hybrid-presets"></a>

## Hybrid 五档预设（TensorRT-RTX）

同一显卡和 Hybrid 版本，48 kHz RVC v2，分块 200 ms，历史 3 秒，交叉淡化 85 ms，RMS 50%，原调、无索引。普通、高音和情绪语音各取 30 秒等权评分。每档预热 10 块，轮换顺序测 5 轮。去掉每段首块，每档共计时 2,400 块。上表的素材与淡化设置不同，请在同一张表内比较。

| 档位 | 声音分 | 性能分 | P50 (ms) | P95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| A | 90.33 | 205.78 | 8.07 | 11.06 |
| E | 89.18 | 211.65 | 5.47 | 7.98 |
| D | 88.47 | 220.00 | 4.51 | 7.06 |
| F | 87.42 | 234.96 | 4.21 | 6.77 |
| G | 86.51 | 245.01 | 4.13 | 6.69 |

[优化方法](hybrid-optimizations.zh-CN.md)

<details>
<summary>CUDA 对照 · Hybrid 1.17.0 与 VCC Legacy</summary>

| 档位 | 综合声音分 | 音色分 | 单块耗时中位数 |
| --- | ---: | ---: | ---: |
| Hybrid · CUDA 质量 E | 89.42 | 92.23 | 10.40 ms |
| Hybrid · CUDA 均衡 D | 88.57 | 90.50 | 10.14 ms |
| Hybrid · CUDA 性能 F | 87.45 | 88.83 | 9.58 ms |
| Hybrid · CUDA 超级质量 A | 89.42 | 92.24 | 12.18 ms |
| Hybrid · CUDA 超级性能 G | 85.87 | 87.03 | 8.32 ms |
| VCC Legacy · CUDA | 85.32 | 91.75 | 88.84 ms |
| RVC Official · CUDA | 84.77 | 91.50 | 14.77 ms |

Hybrid 以 1.17.0 为基准，超级质量 A 仅允许波形合成卷积使用 TF32。 [Hybrid 的速度与音质优化](hybrid-optimizations.zh-CN.md)

同一 RVC v2 模型，每条路径计时 330 块，取每轮对齐后的前 30 秒评分。耗时不含网络和播放缓冲。 RTX 5090 D v2 · 48 kHz · 分块 200 ms · 额外推理 3 秒 · 交叉淡化 85 ms · 索引混合率 0

</details>

<details>
<summary>旧版数据与计算方法 · Hybrid 1.13.0</summary>

## 旧版往返耗时与计算效率 · Hybrid 1.13.0

声音分（满分 100）和性能分（不封顶）越高越好。性能分只看计算量，选设备请看 **P95 往返**，越短越好。本次每块的时间预算是 **200 ms**。带 † 的路径实时输出有中断，声音分来自完整分块复算。

| 推理路径 | 声音分 | 性能分 | P95 往返 | 简评 |
| --- | ---: | ---: | ---: | --- |
| Hybrid · CUDA 均衡 D | 85.7 | 167.9 | 19.7 ms | 音高分析保留 A 档精度，往返低于 20 ms。 |
| Hybrid · CUDA 超级质量 A | 85.7 | 167.9 | 21.5 ms | 全程单精度，适合用作比较其他档位音色的基准。 |
| Hybrid · CUDA 质量 E | 85.7 | 167.9 | 20.4 ms | 只调整内容特征精度，往返比 A 短约 1 ms。 |
| Hybrid · CUDA 性能 F | 85.7 | 167.9 | 18.5 ms | 进一步降低音高分析的开销，相比 D 快约 1 ms。 |
| Hybrid · CUDA 超级性能 G | 85.8 | 167.9 | 16.9 ms | **同组最快。** 比 A 快约 4.6 ms，声音分接近。 |
| RVC Official · CUDA | 83.9 | 222.9 | 20.5 ms | 理论计算量最低，往返与 Hybrid E 档接近。 |
| VCC Legacy · CUDA | 84.0 | 182.4 | 80.2 ms | 适合沿用已有设置。主输出出现一次欠载。 |
| Hybrid · CUDA / CPU / CUDA | 85.7 | 167.9 | 34.2 ms | 仅用 CPU 分析音高，在混合路径中响应快，余量大。 |
| Hybrid · CPU / CUDA / CUDA | 85.0 | 167.9 | 137.2 ms | 用 CPU 提取内容特征，耗时高于只用 CPU 分析音高。 |
| Hybrid · CUDA / CUDA / CPU | 72.3 | 167.9 | 198.4 ms | **欠载 1 次。** 用 CPU 解码。其他程序负载变化时请留意缓冲。 |
| Hybrid · CPU / CPU / CUDA | 85.7 | 167.9 | 157.1 ms | 只用 CUDA 解码，注意 CPU 负载。 |
| Hybrid · CUDA / CPU / CPU | 84.2 | 167.9 | 207.0 ms | **欠载 1 次。** 只加速内容特征，音高分析和解码仍使用 CPU。 |
| Hybrid · CPU / CUDA / CPU | 85.9† | 167.9 | 305.4 ms | **有中断。** 只加速音高分析，内容特征和解码仍使用 CPU。 |
| Hybrid · OpenVINO 独显 FP32＋CPU | 85.7 | 167.9 | 80.6 ms | 不使用 CUDA，只将音高交给 CPU。 |
| Hybrid · OpenVINO 独显 FP32 | 85.7 | 167.9 | 93.4 ms | 三阶段都在独显上执行，与 CUDA 使用相同显卡，速度差异明显。 |
| Hybrid · OpenVINO CPU | 86.0† | 167.9 | 328.3 ms | **有中断。** 只能用 CPU 时可先从这条路径检查处理耗时。 |
| Hybrid · ORT CPU＋OpenVINO CPU | 86.0† | 167.9 | 396.9 ms | **有中断。** 前两步用 ORT，解码用 OpenVINO。 |
| Hybrid · ORT CPU | 85.9† | 167.9 | 495.5 ms | **有中断。** 无需安装 OpenVINO 即可用 CPU 计算。 |
| Hybrid · OpenVINO 核显 FP16＋CPU | 85.9† | 167.9 | 354.1 ms | **有中断。** 用 CPU 计算音高，减轻核显负担。 |
| Hybrid · OpenVINO 核显 FP16 | 85.9† | 167.9 | 390.3 ms | **有中断。** 仅用核显时比 FP32 快。 |
| Hybrid · OpenVINO 核显 FP32＋CPU | 86.0† | 167.9 | 556.1 ms | **有中断。** 将音高交给 CPU 后，计算时间仍然偏长。 |
| Hybrid · OpenVINO 核显 FP32 | 86.0† | 167.9 | 592.1 ms | **有中断。** 全程使用核显单精度计算。 |

混合路径按 **内容特征 / 音高分析 / 解码** 排列。表中未标 ORT 的 CPU 使用 OpenVINO，ORT 表示 ONNX Runtime。标注“显卡＋CPU”的路径只将音高交给 CPU。

## 测试环境与参数

| 项目 | 设置 |
| --- | --- |
| 引擎 | VCC Legacy 1.2.0、RVC Official 1.2.0、Hybrid 1.13.0 |
| 硬件 | Core i7-12700K、Intel UHD 770 核显、NVIDIA RTX 5090 D v2 独显 |
| 运行环境 | Windows x64，Hybrid 使用 ONNX Runtime 1.29.0、OpenVINO 2026.5.1 |
| 模型 | RVC v2，48 kHz，带音高。Legacy 与 Official 使用 PTH，Hybrid 使用同一 PTH 导出的 ONNX |
| 音频 | 48 kHz 单声道，每块 9,600 样本（200 ms），额外推理 3 s，交叉淡化 85 ms |
| 变声 | 移调 0，索引率 0，说话人 0，关闭原声直通。均使用第 12 层内容特征和 RMVPE |
| 连接 | 单客户端独占本机服务，10 ms 软件设备回调。每条路径录出约 32 s，取对齐后的前 30 s 评分 |

## 评分规则

### 声音分 · 满分 100

声音分同时考察**音色是否接近目标**和**原话的语调、节奏是否保留**。先用同一模型整句生成固定目标，再将实时输出分别与目标和原声比较。直接播放原声无法获得音色变化分。

| 因子 | 指数 | 计算方式 |
| --- | ---: | --- |
| 音色变化 C | 0.35 | 每秒至少 20 个活动帧才参与。分别平均“目标减原声”和“输出减原声”的频谱变化，按时间拼为向量 g、a。取 `2⟨g,a⟩ / (‖g‖² + ‖a‖²)`，同时约束变化方向和幅度。 |
| 局部频谱 S | 0.30 | 活动帧上，输出和目标的去均值频谱余弦相似度取平均。平坦帧贡献 0。 |
| 音高轨迹 P | 0.20 | Praat 自相关测 70～600 Hz。活动帧中任一方有声即计入分母，只有双方都有声才累加 `max(0, 1 − 音分绝对差 / 200)`。原声为基准，仅适用于零移调。 |
| 节奏 R | 0.15 | 原声和输出整段 10 ms RMS 包络的 Pearson 相关系数。 |

各因子限制到 [0, 1]。声音分 = `100 × C^0.35 × S^0.30 × P^0.20 × R^0.15`。静音、目标没有频谱变化、缺少共同有声帧或对齐后长度不足时不出分。权重和量程是工程约定，没有用人工听感拟合。

### 性能分 · 不封顶

**性能分 = 100 ÷ 每秒音频所需的等效 TFLOP**。处理一秒音频需要 1 TFLOP 得 100 分，需要 0.5 TFLOP 得 200 分。同一个模型在不同设备上可以同分，实际等待时间仍可能相差很大。

### 实时表现

- P95 往返表示 95% 的已测分块在该时间内收到服务端回复，不含启动、等待凑块、预缓冲和声卡播放。P95 RTF 等于 P95 往返除以 200 ms，超过 1 表示较慢的请求已超时。
- 连续的判据为完成至少 159 块，P95 不高于 200 ms，且没有欠载、丢块或重置。中断时仅统计已完成的请求。
- † 路径会缺失部分语音。为单独评估音色，按顺序送入全部 155 块，等每块返回再送下一块，保留额外推理、SOLA 拼接和交叉淡化。耗时和中断次数仍取实时测试。其他声音分均来自主输出录音。

## 补充说明

- 每条路径取一个固定轮次，两段语音只覆盖一个模型。Legacy 与 Official 的 0.1 分差距不足以排出优劣。各 CUDA 档位之间的微小分差不足以判断听感优劣。
- 没有目标说话人的原始干声，整句合成目标可能偏向相近的实现。声音分不能直接衡量真实身份相似度、自然度或可懂度。另见 [Voice Conversion Challenge 2020](https://arxiv.org/abs/2008.12527)。
- 若要了解与 VCClient 2.1.4-alpha 的接近程度，请看[原版相似度对照](hybrid-score.zh-CN.md)。两种评分的参考不同，不宜直接比较。
- 数据覆盖 14 个命名配置和 6 种 OpenVINO GPU 组合，未穷举自定义组合。OpenVINO 的 GPU.0 为核显、GPU.1 为独显，编号因机器而异。CUDA 各档的精度选择见 [Hybrid 策略](https://github.com/yomihime/voice-changer-hybrid/blob/55e1e300f71112bca524f74ffe871d8e1dca02ed/policy.py)。

### 复算条件

- Legacy 和 Official 使用 PTH、CUDA 和各自原有的 HuBERT Base L12、RMVPE 与音量处理。Legacy 用 RMVPE ONNX、silenceFront 开、rvcQuality 关。Hybrid 使用由该 PTH 导出的 ONNX、L12 特征、RMVPE 阈值 0.03、RMS 包络混合 50%，音高窗口 630 ms，向历史方向取 30 ms 对齐音高，解码窗口 600 ms。保留引擎间原有处理差异。
- 输入依次为 1 s 静音、F2_happy_regular_38、0.5 s 静音、M1_happy_regular_26、0.5 s 静音，再补 3 s 静音。原生客户端测试程序按 10 ms 软件设备回调送入并录制主输出，实际经过本机服务和推理引擎。录制约 32 s，评分取对齐后的前 30 s。未采集麦克风或经实体声卡播放。
- 按块编号去重，略过前两块。Legacy、Official、CUDA A 取相同版本和参数下的首份实时记录。录音与计时均不含真实麦克风、扬声器或局域网。
- 固定目标由 PTH 在 FP32 下整句解码，未使用三个实时后端的输出。取原声前 30 s，重采样到 16 kHz，两端各补 1 s，HuBERT Base L12、RMVPE 阈值 0.03、随机种子 42，禁用 TF32，解码后裁去补白。无实时拼接或额外音量处理。复评使用同一目标 PCM，避免重新生成带来的变化。
- 每路用 1 ms RMS 包络互相关估计单个固定时移，不逐段拉伸。全局 RMS 归一至 0.075。活动帧为输入 10 ms RMS 超过其峰值 1% 的帧。频谱采用 40 ms Hann 窗、10 ms 步长、2048 点 FFT、80 Hz～12 kHz 的 64 个 Mel 频带。功率取下限 10⁻¹⁰ 后转 dB，逐帧减去频带均值，削弱整体音量差异。

### 复算命令

使用本地可信模型和预训练资源。评分依赖 NumPy、SciPy、SoundFile、praat-parselmouth。参考音频使用带 Torch 和 CUDA 的开发环境。图计数需要 OpenVINO，可将 `--pth` 与 `--pretrain ... --onnx ...` 分到两个环境运行。以 Hybrid 为例，先准备目标与工作量，再评分。最后两行仅在需要完整分块复算时使用，须匹配同一路径的实时 JSONL。在已配置对应计算设备的 Hybrid 环境运行复算，CUDA 路径设 `VC_HYBRID_ACCEL=graph`。

```sh
python scoring/voice_reference.py source.wav model.pth pretrain target.wav --device cuda
python scripts/voice_cost.py --pretrain pretrain --onnx model.hybrid.onnx --pth model.pth
python scoring/score_kit.py source.wav target.wav live.wav --aligned-target --telemetry progress.jsonl --mac 59558549632
python scripts/voice_replay.py source.wav model.hybrid.onnx pretrain cpu cpu-replay.wav
python scoring/score_kit.py source.wav target.wav cpu-replay.wav --aligned-target --telemetry cpu-progress.jsonl --mac 59558549632 --replay
```

输入 WAV、PTH、Hybrid ONNX 文件的 SHA-256 前 16 位分别为 `1e212ed26c8b5848`、`758e1b4d7b19765f`、`afd14c4406f46ee9`。冻结目标为 48 kHz 单声道，按小端 float32 PCM 计算 SHA-256，前 16 位为 `5bcfc6d5a6b43360`。更换输入、模型、目标 PCM、窗口或规则需重新建立基准。模型、录音、日志不随文档分发。

## 原始数据

### 实时计时与连续性

| 路径 ID | P50（ms） | P95（ms） | P95 RTF | 完成块 | 主输出欠载 | 自动重置 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `cuda-all-d` | 15.12 | 19.67 | 0.098 | 160 | 0 | 0 |
| `cuda-all` | 17.19 | 21.51 | 0.108 | 160 | 0 | 0 |
| `cuda-all-e` | 16.75 | 20.45 | 0.102 | 160 | 0 | 0 |
| `cuda-all-f` | 13.67 | 18.52 | 0.093 | 160 | 0 | 0 |
| `cuda-all-g` | 13.11 | 16.94 | 0.085 | 159 | 0 | 0 |
| `official` | 16.09 | 20.47 | 0.102 | 160 | 0 | 0 |
| `legacy` | 68.15 | 80.23 | 0.401 | 160 | 1 | 0 |
| `cuda-vec` | 28.52 | 34.22 | 0.171 | 159 | 0 | 0 |
| `cuda-f0-rvc` | 126.77 | 137.23 | 0.686 | 159 | 0 | 0 |
| `cuda-vec-f0` | 179.50 | 198.43 | 0.992 | 159 | 1 | 0 |
| `cuda` | 144.58 | 157.11 | 0.786 | 159 | 0 | 0 |
| `cuda-vec-only` | 187.08 | 207.03 | 1.035 | 159 | 1 | 0 |
| `cuda-f0` | 282.84 | 305.38 | 1.527 | 86 | 58 | 15 |
| `mix-v1a-c-v1a` | 75.26 | 80.60 | 0.403 | 159 | 0 | 0 |
| `mix-v1a-v1a-v1a` | 86.43 | 93.35 | 0.467 | 159 | 0 | 0 |
| `cpu` | 303.61 | 328.28 | 1.641 | 79 | 51 | 15 |
| `cpu-compact` | 375.23 | 396.94 | 1.985 | 48 | 44 | 23 |
| `ort` | 482.65 | 495.45 | 2.477 | 27 | 27 | 27 |
| `mix-v0h-c-v0h` | 334.54 | 354.06 | 1.770 | 56 | 55 | 23 |
| `mix-v0h-v0h-v0h` | 372.46 | 390.30 | 1.951 | 48 | 47 | 24 |
| `mix-v0a-c-v0a` | 548.44 | 556.10 | 2.780 | 25 | 24 | 24 |
| `mix-v0a-v0a-v0a` | 586.82 | 592.07 | 2.960 | 23 | 19 | 23 |

### 声音分项

| 路径 ID | 音色变化 | 局部频谱 | 音高轨迹 | 节奏 | 声音分 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `cuda-all-d` | 86.3 | 87.7 | 78.8 | 90.0 | 85.7 |
| `cuda-all` | 86.4 | 87.7 | 78.7 | 90.0 | 85.7 |
| `cuda-all-e` | 86.4 | 87.7 | 78.8 | 89.9 | 85.7 |
| `cuda-all-f` | 86.3 | 87.7 | 79.0 | 89.9 | 85.7 |
| `cuda-all-g` | 86.5 | 87.7 | 79.1 | 90.0 | 85.8 |
| `official` | 91.3 | 90.0 | 72.1 | 73.4 | 83.9 |
| `legacy` | 90.6 | 88.6 | 67.0 | 85.4 | 84.0 |
| `cuda-vec` | 86.3 | 87.6 | 78.9 | 90.0 | 85.7 |
| `cuda-f0-rvc` | 86.3 | 87.0 | 76.5 | 89.9 | 85.0 |
| `cuda-vec-f0` | 85.6 | 69.1 | 51.7 | 83.1 | 72.3 |
| `cuda` | 86.3 | 87.7 | 79.0 | 89.9 | 85.7 |
| `cuda-vec-only` | 86.0 | 85.3 | 76.0 | 89.7 | 84.2 |
| `cuda-f0`† | 86.8 | 87.8 | 79.0 | 89.9 | 85.9 |
| `mix-v1a-c-v1a` | 86.3 | 87.7 | 79.1 | 89.9 | 85.7 |
| `mix-v1a-v1a-v1a` | 86.3 | 87.7 | 78.9 | 89.9 | 85.7 |
| `cpu`† | 86.9 | 87.8 | 79.3 | 90.0 | 86.0 |
| `cpu-compact`† | 86.9 | 87.8 | 79.3 | 90.0 | 86.0 |
| `ort`† | 86.8 | 87.8 | 78.8 | 90.0 | 85.9 |
| `mix-v0h-c-v0h`† | 87.0 | 87.8 | 78.3 | 90.2 | 85.9 |
| `mix-v0h-v0h-v0h`† | 87.3 | 87.9 | 78.3 | 89.4 | 85.9 |
| `mix-v0a-c-v0a`† | 86.9 | 87.8 | 79.3 | 90.0 | 86.0 |
| `mix-v0a-v0a-v0a`† | 86.9 | 87.8 | 79.3 | 90.0 | 86.0 |

目标本身也可能改变输入的节奏和音高，因此不保证满分。作为反例，同一份原声直通得 0.0，目标经 3.4 kHz 八阶双向低通得 45.7，升高三个半音得 25.9，静音覆盖第 6～9 秒得 78.9。反例仅检查指标对这些改动是否敏感。

### 每个有声块的计算量

1 次乘加记作 2 FLOP。每秒音频所需的等效计算量 `T = 2 × 每块核心 MAC / 0.2 / 10¹²`。

| 引擎 | 内容特征 GMAC | 音高 GMAC | 解码 GMAC | 每块总 MAC | T | 性能分 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Legacy | 23.363 | 1.150 | 30.326 | 54,838,422,656 | 0.5484 | 182.4 |
| Official | 23.484 | 1.150 | 20.226 | 44,859,952,672 | 0.4486 | 222.9 |
| Hybrid | 23.484 | 2.299 | 33.775 | 59,558,549,632 | 0.5956 | 167.9 |

- 内容和音高统一用 L12、RMVPE ONNX 图作等价估算。按 Legacy、Official、Hybrid 顺序，16 kHz 内容窗口为 52,800、52,960、52,960 样本，音高窗口为 4,800、4,960、10,080 样本。
- Legacy 在 328 帧特征上执行 Torch 实时解码，输出裁剪参数 14,400 样本。Official 输入 331 帧，跳过 300 帧，保留 31 帧，流模型另保留 24 帧历史。按各自 Torch 推理路径跟踪。Hybrid 按 60 帧解码图静态计数。
- 只统计卷积、转置卷积、矩阵乘、注意力矩阵积和 GRU 的主要乘加。忽略逐元素处理、数据传输、调度、重采样、SOLA 以及各后端额外图改写等开销。不按精度折算，未统计静音跳过。这是可比的算法工作量估算，无法据此直接选显卡。
- 同一 Hybrid 计算图换设备或精度后，性能分相同，实际耗时会受内存访问、并行度和算子实现影响。有关计算量和实测速度的区别可参考 [ShuffleNet V2](https://arxiv.org/abs/1807.11164)。跨设备请同时看上表 P95、RTF 和连续性。


</details>
