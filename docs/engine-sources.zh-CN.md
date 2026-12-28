# 推理引擎来源与版权

[日本語](engine-sources.md) · [简体中文](engine-sources.zh-CN.md) · [English](engine-sources.en.md)

同一个音色可以交给不同引擎处理。引入的代码仍由原作者和相应权利人享有版权，沿用各自的许可证。安装包版本号由本分支管理。

## VCC · [VCClient v.3.0.3 / src/engines/rvc](https://github.com/w-okada/voice-changer/tree/d9bcc8b3fdf9ecd5f836078e65c642a804a066f7/src/engines/rvc)

Copyright (c) 2026 w-okada · [MIT](../third_party/rvcn/LICENSE)

DirectX-Headers · Copyright (c) Microsoft Corporation. · [MIT](../third_party/rvcn/third_party/DirectX-Headers/LICENSE)

Windows 版提取 RVC 的 CPU 和 DirectML 推理路径，将下列 C++ 文件与相关头文件编译到同一动态库。未收录上游 Metal 和 TensorRT 插件。

- `src/rvcn_c.cpp` · `src/rvcn_stream.cpp` · `src/rvcn_directml_backend.cpp`
- `src/rvcn_internal.hpp` · `include/rvcn/` · `include/rvcn/dml/`
- [MSVC](../scripts/rvcn/build.cmd) → `server/voice_changer/RVC/backend/rvcn.dll` → [Python](../server/voice_changer/RVC/backend/native.py)

本分支扩展了音高历史，调整了 DirectML 加载和重置处理。原生路径面向使用标准 HuBERT Base 的兼容 RVC v2 PTH，不匹配的模型沿用旧路径。沿用标准权重，包内不含因果模型。 [rvcn · UPSTREAM](../third_party/rvcn/UPSTREAM.md)

## RVC Official · [RVC-Project / Retrieval-based-Voice-Conversion-WebUI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc)

Copyright (c) 2023 liujing04, 源文雨, Ftps · [MIT](../third_party/rvc/LICENSE)

实时推理从 `infer/rtrvc.py` 进入。保留 `infer/`、`infer/module/` 下的内容、音高与合成模块，以及 `tools/cuda_graph.py`、`tools/file_io.py` 和所需配置、语言文件。不包含训练、WebUI 和 VST。

这份运行时代码同时收录于 RVC Official 和 VCC 包。本分支负责模块路径、权重位置、说话人选择、异常处理和 Worker 接入。[索引检索](../server/voice_changer/RVC/backend/official_index.py) 按需读取标准 IVF-Flat 中命中的向量，只对候选不足的帧扩大搜索范围。独立的 Official 包不包含 rvcn.dll。

[UPSTREAM](../third_party/rvc/UPSTREAM.md) · [File map / SHA-256](../third_party/rvc/vendor-manifest.json) · [Patch](../third_party/rvc/patches/0001-vcclient-runtime-adapter.patch) · [Adapter](../server/voice_changer/RVC/backend/upstream.py)

## VCClient · Hybrid

本分支与 Hybrid 由 [如月怜 (yomihime)](https://github.com/yomihime) 开发和维护。继承的 VCClient 服务端代码保留 Wataru Okada 等原作者的版权声明。Hybrid 单独维护。音色模型、预训练权重及录音素材另有各自的使用条款。

[旧版 VCClient · server/voice_changer/RVC](https://github.com/w-okada/voice-changer/tree/d8ef15799470193f7c8176ef471245753a656626/server/voice_changer/RVC) · [VCClient · MIT](../LICENSE) · [Hybrid](https://github.com/yomihime/voice-changer-hybrid) · [LICENSE-NOTICE](../LICENSE-NOTICE)

[LICENSE-CLA](../LICENSE-CLA) 是上游项目的贡献协议。本分支保留原文，不要求贡献者签署。
