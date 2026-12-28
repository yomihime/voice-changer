# Engine sources and copyright

[日本語](engine-sources.md) · [简体中文](engine-sources.zh-CN.md) · [English](engine-sources.en.md)

The same voice can run through different engines. The original authors and rights holders retain copyright in their contributions under the licenses below. Package versions identify builds distributed by this fork.

## VCC · [VCClient v.3.0.3 / src/engines/rvc](https://github.com/w-okada/voice-changer/tree/d9bcc8b3fdf9ecd5f836078e65c642a804a066f7/src/engines/rvc)

Copyright (c) 2026 w-okada · [MIT](../third_party/rvcn/LICENSE)

DirectX-Headers · Copyright (c) Microsoft Corporation. · [MIT](../third_party/rvcn/third_party/DirectX-Headers/LICENSE)

The Windows package builds the CPU and DirectML paths from the following C++ files and their headers. It omits upstream Metal and TensorRT plugins.

- `src/rvcn_c.cpp` · `src/rvcn_stream.cpp` · `src/rvcn_directml_backend.cpp`
- `src/rvcn_internal.hpp` · `include/rvcn/` · `include/rvcn/dml/`
- [MSVC](../scripts/rvcn/build.cmd) → `server/voice_changer/RVC/backend/rvcn.dll` → [Python](../server/voice_changer/RVC/backend/native.py)

This fork extends pitch history and adapts DirectML loading and reset behavior. The native path targets compatible RVC v2 PTH models using standard HuBERT Base. Other models use the older path. The package uses standard weights and does not bundle the causal model. [rvcn · UPSTREAM](../third_party/rvcn/UPSTREAM.md)

## RVC Official · [RVC-Project / Retrieval-based-Voice-Conversion-WebUI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc)

Copyright (c) 2023 liujing04, 源文雨, Ftps · [MIT](../third_party/rvc/LICENSE)

Realtime inference enters through `infer/rtrvc.py`. The subset includes content, pitch and synthesis modules in `infer/` and `infer/module/`, plus `tools/cuda_graph.py`, `tools/file_io.py`, configuration and localization files. Training, WebUI and VST are excluded.

Both RVC Official and VCC carry this subset. The fork adapts imports, weight locations, speaker selection, error handling and the Worker interface. The [retrieval adapter](../server/voice_changer/RVC/backend/official_index.py) reads only matching vectors from standard IVF-Flat indexes and widens the search only for frames with too few matches. The standalone Official package excludes rvcn.dll.

[UPSTREAM](../third_party/rvc/UPSTREAM.md) · [File map / SHA-256](../third_party/rvc/vendor-manifest.json) · [Patch](../third_party/rvc/patches/0001-vcclient-runtime-adapter.patch) · [Adapter](../server/voice_changer/RVC/backend/upstream.py)

## VCClient · Hybrid

This fork and Hybrid are developed and maintained by [如月怜 (yomihime)](https://github.com/yomihime). The inherited VCClient server retains the notices of Wataru Okada and other contributors. Hybrid is maintained separately. Voice models, pretrained weights and recordings have their own terms.

[Earlier VCClient · server/voice_changer/RVC](https://github.com/w-okada/voice-changer/tree/d8ef15799470193f7c8176ef471245753a656626/server/voice_changer/RVC) · [VCClient · MIT](../LICENSE) · [Hybrid](https://github.com/yomihime/voice-changer-hybrid) · [LICENSE-NOTICE](../LICENSE-NOTICE)

[LICENSE-CLA](../LICENSE-CLA) is the upstream contributor agreement. This fork retains it for reference and does not require a signature.
