# 推論エンジンの出典と権利表示

[日本語](engine-sources.md) · [简体中文](engine-sources.zh-CN.md) · [English](engine-sources.en.md)

同じ音色でも、選んだエンジンによって使うコードが変わります。取り込んだ部分の著作権は各原著作者・権利者に帰属し、それぞれのライセンスが適用されます。パッケージの番号はこのフォークの配布版を表します。

## VCC · [VCClient v.3.0.3 / src/engines/rvc](https://github.com/w-okada/voice-changer/tree/d9bcc8b3fdf9ecd5f836078e65c642a804a066f7/src/engines/rvc)

Copyright (c) 2026 w-okada · [MIT](../third_party/rvcn/LICENSE)

DirectX-Headers · Copyright (c) Microsoft Corporation. · [MIT](../third_party/rvcn/third_party/DirectX-Headers/LICENSE)

Windows 版は RVC の CPU と DirectML の処理を取り出し、下記の C++ ソースをヘッダーと一緒にビルドします。Metal と上流の TensorRT プラグインは含みません。

- `src/rvcn_c.cpp` · `src/rvcn_stream.cpp` · `src/rvcn_directml_backend.cpp`
- `src/rvcn_internal.hpp` · `include/rvcn/` · `include/rvcn/dml/`
- [MSVC](../scripts/rvcn/build.cmd) → `server/voice_changer/RVC/backend/rvcn.dll` → [Python](../server/voice_changer/RVC/backend/native.py)

このフォークでは音高履歴を広げ、DirectML の読み込みとリセット処理を調整しています。標準の HuBERT Base を使う互換 RVC v2 PTH で利用でき、対象外のモデルでは従来の経路を使います。 重みは標準のままで、因果モデルは同梱していません。 [rvcn · UPSTREAM](../third_party/rvcn/UPSTREAM.md)

## RVC Official · [RVC-Project / Retrieval-based-Voice-Conversion-WebUI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc)

Copyright (c) 2023 liujing04, 源文雨, Ftps · [MIT](../third_party/rvc/LICENSE)

リアルタイム変換の入口は `infer/rtrvc.py`。内容特徴・音高・合成に必要な `infer/`、`infer/module/`、`tools/cuda_graph.py`、`tools/file_io.py` と設定・言語ファイルを収録します。学習、WebUI、VST は含みません。

この部分は単体の RVC Official と VCC の両方に入っています。このフォークは読み込み先・話者の選択・エラー処理を調整し、Worker との接続を担当します。[インデックス検索](../server/voice_changer/RVC/backend/official_index.py) では、標準の IVF-Flat から必要なベクトルだけを読み、候補が不足したフレームだけ検索範囲を広げます。単体の Official には rvcn.dll は入りません。

[UPSTREAM](../third_party/rvc/UPSTREAM.md) · [File map / SHA-256](../third_party/rvc/vendor-manifest.json) · [Patch](../third_party/rvc/patches/0001-vcclient-runtime-adapter.patch) · [Adapter](../server/voice_changer/RVC/backend/upstream.py)

## VCClient · Hybrid

このフォークと Hybrid の開発・保守は [如月怜 (yomihime)](https://github.com/yomihime) が担当しています。旧 VCClient のサーバー部分には Wataru Okada ほかの著作権表示が適用されます。Hybrid は別に管理しています。音色モデル、事前学習済みの重み、音声素材には個別の条件があります。

[旧 VCClient · server/voice_changer/RVC](https://github.com/w-okada/voice-changer/tree/d8ef15799470193f7c8176ef471245753a656626/server/voice_changer/RVC) · [VCClient · MIT](../LICENSE) · [Hybrid](https://github.com/yomihime/voice-changer-hybrid) · [LICENSE-NOTICE](../LICENSE-NOTICE)

[LICENSE-CLA](../LICENSE-CLA) は上流の貢献者向け文書です。このフォークでは署名を求めません。
