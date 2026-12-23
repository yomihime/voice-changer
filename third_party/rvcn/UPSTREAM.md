# rvcn · VCClient v3

[VCClient v.3.0.0](https://github.com/w-okada/voice-changer/tree/ed1be2409e24347e5aa2a73d48a14d807c99c306/src/engines/rvc)
の Windows CPU / DirectML 用ソースです。C ABI は 5。配布条件は [MIT](LICENSE)、
DirectML ヘッダーは [Microsoft の MIT](third_party/DirectX-Headers/LICENSE) を参照してください。

原著作権は各権利者に帰属します。Copyright (c) 2026 w-okada（[上流の MIT](https://github.com/w-okada/voice-changer/blob/ed1be2409e24347e5aa2a73d48a14d807c99c306/LICENSE)）。DirectX-Headers は Copyright (c) Microsoft Corporation.（MIT）。

上流の `src/engines/rvc/` を起点に、次のファイルを同じ相対パスで収録しています。配布 ZIP にはコンパイルした `server/voice_changer/RVC/backend/rvcn.dll` と両方のライセンスが入ります。

- `include/rvcn/` 直下のヘッダーと `include/rvcn/dml/`、`src/rvcn_internal.hpp`、`third_party/DirectX-Headers/` の必要なヘッダー。
- `src/rvcn_c.cpp`、`src/rvcn_stream.cpp`、`src/rvcn_directml_backend.cpp`。上流の Metal と TensorRT プラグインは含みません。
- [ビルド手順](https://github.com/yomihime/voice-changer/blob/master/scripts/rvcn/build.cmd) と Python 側の接続はこのフォークで管理します。

## このフォークの変更

- `include/rvcn/pipeline.hpp` と `include/rvcn/dml/dml_backend.hpp` の 2 ファイルを調整しています。
- 10 秒の履歴にブロックと重なりを足しても収まるよう、音高の履歴を 1,280 フレームに拡張しました。
- `dml_backend.hpp` では DirectML をシステムディレクトリから読み込みます。ストリームを繰り返しリセットしても、再生用の記録済みコマンドリストを上書きしないようにしました。
- MSVC 用の組み込み関数と CUDA デバイス番号から DXGI への変換は `scripts/rvcn` にあります。ビルドには Visual Studio C++ x64 と Windows SDK が必要です。

リポジトリのルートで `.venv\Scripts\python.exe scripts\build_offline.py plugin dist\vcc` を実行します。出力先には新しいフォルダーを指定してください。ZIP 名の `cuda` は互換ランタイムの識別子です。V3 の GPU 演算は DirectML で行います。
