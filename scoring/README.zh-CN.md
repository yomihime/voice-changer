# Voice Score Kit 使用说明

[日本語](README.md) · 简体中文 · [English](README.en.md)

**想知道变声后还保留了多少说话时的起伏？** 先准备一份原声和它的变声结果就好。评分在本机完成，无需安装变声软件，也不需要 GPU 或模型。

| 想知道什么 | 选择模式 | 需要的 WAV |
|---|---|---|
| 音高和强弱保留了多少 | 双音频 · 保留分 | 原声和它的变声结果 |
| 音色与频谱也接近目标吗 | 三音频 · 声音分 | 前两份，加上用同一份原声制作的[参考变声](#target) |

原声直通也可能拿到满分的保留分。两种分数请分开比较。

[评分公式与复现测试](PROTOCOL.zh-CN.md) · [MIT](LICENSE)

## 打开网页版

复制完整的 `scoring` 文件夹或解压套件 ZIP。首次使用时准备好 64 位 Python 3.12，在 `ScoreGUI.bat` 所在目录打开终端，运行下面两行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Windows 双击 **[ScoreGUI.bat](ScoreGUI.bat)**。首次打开看到的是合成示例，选入自己的录音后就会清空示例。

1. 选「双音频」，把原声和变声结果分别拖入对应区域，也可以点击选文件。每份需为 48 kHz 单声道 WAV，最大 64 MiB。对齐后要有完整的 30 秒，建议录够 33 秒。
2. 选「三音频」时，再放入参考变声。录制的参考默认自动对齐。重新导入套件生成且未经剪辑的 `target.wav` 时，勾选「参考已与原声逐样本对齐」。
3. 点「开始评分」。先用「分轨」找声音中断的位置，再用「叠加」看句尾强弱的变化。放大后拖动滑块可以细看某一段。
4. 点「导出 HTML」，[波形和评分](PROTOCOL.zh-CN.md#waveforms)会保存在同一个文件里。用启用 JavaScript 的浏览器离线打开，仍能缩放查看。报告不含录音和模型，分享前请检查文件哈希和来自实时日志的运行信息。

浏览器没自动打开时，在本机打开终端里完整的网址，保留 `#` 后的内容。不要分享这个网址。网页只连接本机 `127.0.0.1`，每次处理结束会清理临时副本。用完后在启动窗口按 Ctrl+C 停止服务。

<details>
<summary>macOS / Linux</summary>

macOS 和 Linux 可用下面的命令。后文的 `Score.bat` 换成 `.venv/bin/python -IB score_kit.py`。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -IB score_web.py
```

</details>

## 从一段原声开始

| 文件 | 怎么得到 | 什么时候要用 |
|---|---|---|
| `dry.wav` | 录一段自己的原声 | 两种模式都要 |
| `candidate.wav` | 把这份原声送进要测试的变声器，保存它的输出 | 两种模式都要 |
| `target.wav` | 同一份原声、同一目标音色，另做一次固定的高质量变声 | 仅三音频 |

### 1. 录一次原声 dry.wav

用录音软件录一段有停顿、有轻重变化的话。开头留约半秒安静，前 30 秒内就要有足够的说话声，末尾再留几秒，总长建议 33 秒以上。保存为 **48 kHz 单声道 WAV**，推荐 PCM16。已有符合条件的录音也可以直接用。

### 2. 保存待测变声 candidate.wav

先关掉原声直通，使用原调、说话人 0。只播放上一步的文件，不要重新念一次。

- 测文件变声时，把 `dry.wav` 交给待测软件，导出为 `candidate.wav`。
- 测实时变声时，把播放器输出接到虚拟音频线，让变声器从这条线输入。先开始变声并录制主输出，再播放一次 `dry.wav`。等尾音播完，停止录音，导出主输出 WAV，改名为 `candidate.wav`。别录到原声或监听混音。测试时断开使用这些设备的通话。
- 同样保存为 48 kHz 单声道。保留开头等待和尾巴。工具自动对齐后取 30 秒，不要剪掉第一个字。文件变声与实时变声分开比较。

```powershell
.\Score.bat dry.wav candidate.wav --output pair.json
```

结果里的 `mode: pair` 表示双音频。**保留分 `preservation`** 只看音高起伏和强弱节奏。原声直通也可能得 100 分，两个波形对齐后完全一致时会提示。疑似掉音和突变只作诊断。想测这一项，到这里就完成了。

<a id="target"></a>

### 3. 可选，制作参考变声 target.wav

要比较多个引擎或档位，先为同一句话、同一个音色选定一份参考结果，所有候选都与它比较。它不是目标说话人讲的另一句话。不要把候选复制一份当参考。

**已有参考变声。** 用你认可的高质量设置转换同一个 `dry.wav`，保存 48 kHz 单声道结果。运行 `.\Score.bat dry.wav target.wav candidate.wav`，让工具自动对齐。无需安装额外依赖。

**用套件生成。** 需要可信的 40 或 48 kHz、带 F0 的 RVC v2 推理模型 `model.pth`。在套件目录新建 `pretrain`，把下列两份原始权重放进去。已有相同文件可复用。脚本会核对 SHA-256，不会自动下载。权重和音色模型需自行准备并遵守其使用条款。

示例把文件放在套件目录下。可将命令中的模型名换成自己的文件名，路径含空格时请加双引号。

```text
scoring/
├── dry.wav
├── candidate.wav
├── model.pth
├── voice_reference.py
└── pretrain/
    ├── hubert_base.pt
    └── rmvpe.pt
```

[hubert_base.pt](https://huggingface.co/lj1995/VoiceConversionWebUI/blob/e6d0c1a17da07c33557852f9dfa2bd44cc75737d/hubert_base.pt) · [rmvpe.pt](https://huggingface.co/lj1995/VoiceConversionWebUI/blob/e6d0c1a17da07c33557852f9dfa2bd44cc75737d/rmvpe.pt)

**用网页生成时**，首次安装下面的额外依赖。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-target.txt
```

选「三音频」，放入原声，展开「从模型生成参考音频」并选取 PTH。未检测到权重时，在「选择基础权重」里指定两份 PT。点「生成参考」，生成后会自动填入并勾选对齐。重置或关闭页面前点「下载 target.wav」。对比下一档时，只替换待测变声即可。

如果用命令行生成，安装依赖后再执行这两行。

```powershell
.\.venv\Scripts\python.exe -IB voice_reference.py dry.wav model.pth pretrain target.wav --device auto
.\Score.bat dry.wav target.wav candidate.wav --aligned-target --output reference.json
```

生成器用前 30 秒整段 FP32 推理，固定说话人 0、原调、无索引，直接输出 48 kHz 单声道浮点 WAV。比较时待测端也请使用同一模型并关闭索引。`--aligned-target` 只用于这种已对齐的参考，待测结果仍会自动对齐。40 kHz 模型先在原采样率下去掉首尾各一秒的上下文，再按 6∶5 重采样至 48 kHz。

`auto` 优先 CUDA，其他情况用 CPU。可指定 `--device cpu` 或 `--device cuda`。GPU 需匹配的 PyTorch 和 torchaudio 构建。同一块显卡重复生成也可能有细微差异，CPU 和 GPU 之间的差异可能更大。**每组比较只生成一次，保留这份 target.wav 和哈希**。如需换模型或原声，另建一组文件。已有输出不会被覆盖。

结果里的 `mode: reference` 表示三音频。**声音分 `voice`** 加入音色和频谱，不能和双音频保留分横向比较。

## 从命令行导出 HTML

双击 `Score.bat` 可用合成信号自检。三音频命令的顺序是 **原声 → 参考变声 → 待测变声**。如果参考来自录音，请去掉 `--aligned-target`。

```powershell
.\Score.bat dry.wav candidate.wav --output pair.html
.\Score.bat dry.wav target.wav candidate.wav --aligned-target --output reference.html
```

## 可选，加入算量或实时日志

在「计算量与实时日志（可选）」里填写每块 GMAC 和分块时长，或导入 JSONL 实时日志。没有算量数据时留空即可。

下方 50 GMAC 仅为演示，请填写实测算量。只有已有实时日志时才用第二条。

```powershell
.\Score.bat dry.wav target.wav candidate.wav --aligned-target --block-ms 200 --gmac 50 --output test.csv
.\Score.bat dry.wav candidate.wav --telemetry stream.jsonl --mac 50000000000
```

## 怎样看结果

- `voice` 为 0–100 的相对指标。音色变化、频谱形状、音高轮廓、强弱节奏分别占 35%、30%、20%、15%，使用加权几何平均。目标、素材、变调等发生变化时，请分组比较。高分无法保证听感自然。
- `diagnostics` 记录清浊音不一致率、八度误差和高频差异，便于排查开口和辅音。
- 每块的乘加数由同一口径的模型分析提供。示例 50 GMAC、200 ms 对应性能分 200。公式为 100 ÷ 每秒音频的理论 TFLOP。它不等于硬件利用率，不能直接推算延迟。没有运算量就省略该参数。
- `--telemetry` 可选。它读取原生实时测试写出的逐行 JSON。P50、P95、P99 是预热后每块往返耗时，不含设备播放。中断时需用完整分块重放的音频并标注 `--replay`。没有日志时只报告已有指标。

输出文件名必须是新的。若需复现实验，请一起保存三份素材的来源、运行环境、模型、全部推理参数和依赖版本。分享前请确认录音与模型的使用许可。

## 可选的运算量统计

如果手头已有固定输入尺寸的 ONNX 或 OpenVINO IR，可以单独安装 OpenVINO。每块执行一次的图各传入一次，将总 mac 填入 --mac。工具只统计卷积、分组卷积、转置卷积、矩阵乘和 GRU，无法从音频推断计算量。动态形状、缓存命中、音频处理和传输未计入。

```
.\.venv\Scripts\python.exe -m pip install openvino
.\.venv\Scripts\python.exe -IB score_mac.py encoder.onnx pitch.onnx decoder.onnx
```
