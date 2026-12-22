# rvcn · VCClient v3

[VCClient v.3.0.0](https://github.com/w-okada/voice-changer/tree/ed1be2409e24347e5aa2a73d48a14d807c99c306/src/engines/rvc)
の Windows CPU / DirectML 用ソースです。C ABI は 5。配布条件は [MIT](LICENSE)、
DirectML ヘッダーは [Microsoft の MIT](third_party/DirectX-Headers/LICENSE) を参照してください。

- 収録範囲は `include/rvcn` 直下と `dml`、C API、ストリーム処理、DirectML バックエンドです。
- 10 秒の履歴にブロックと重なりを足しても収まるよう、音高の履歴を 1,280 フレームに拡張しました。
- `dml_backend.hpp` では DirectML をシステムディレクトリから読み込みます。ストリームを繰り返しリセットしても、再生用の記録済みコマンドリストを上書きしないようにしました。
- MSVC 用の組み込み関数と CUDA デバイス番号から DXGI への変換は `scripts/rvcn` にあります。ビルドには Visual Studio C++ x64 と Windows SDK が必要です。

リポジトリのルートで `.venv\Scripts\python.exe scripts\build_offline.py plugin dist\vcc` を実行します。出力先には新しいフォルダーを指定してください。ZIP 名の `cuda` は互換ランタイムの識別子です。V3 の GPU 演算は DirectML で行います。
