# rvcn · VCClient v3

[VCClient v.3.0.3](https://github.com/w-okada/voice-changer/tree/d9bcc8b3fdf9ecd5f836078e65c642a804a066f7/src/engines/rvc)
の Windows CPU / DirectML 用ソースです。C ABI は 7。配布条件は [MIT](LICENSE)、
DirectML ヘッダーは [Microsoft の MIT](third_party/DirectX-Headers/LICENSE) を参照してください。

原著作権は各権利者に帰属します。Copyright (c) 2026 w-okada（[上流の MIT](https://github.com/w-okada/voice-changer/blob/d9bcc8b3fdf9ecd5f836078e65c642a804a066f7/LICENSE)）。DirectX-Headers は Copyright (c) Microsoft Corporation.（MIT）。

上流の `src/engines/rvc/` を起点に、次のファイルを同じ相対パスで収録しています。配布 ZIP にはコンパイルした `server/voice_changer/RVC/backend/rvcn.dll` と両方のライセンスが入ります。

- `include/rvcn/` 直下のヘッダーと `include/rvcn/dml/`、`src/rvcn_internal.hpp`、`third_party/DirectX-Headers/` の必要なヘッダー。
- `src/rvcn_c.cpp`、`src/rvcn_stream.cpp`、`src/rvcn_directml_backend.cpp`。上流の Metal と TensorRT プラグインは含みません。
- [ビルド手順](https://github.com/yomihime/voice-changer/blob/master/scripts/rvcn/build.cmd) と Python 側の接続はこのフォークで管理します。

標準のストリームでは従来のクロスフェードと双方向の ContentVec を使います。因果モデルの重みは同梱せず、自動ではダウンロードしません。

## このフォークの変更

- `include/rvcn/` 以下の `pipeline.hpp`、`causal_hubert.hpp`、`conv.hpp` と `dml/dml_backend.hpp` に変更を加え、`causal_silence.hpp` を追加しました。
- 10 秒の履歴にブロックと重なりを足しても収まるよう、音高の履歴を 1,280 フレームに拡張しました。
- Windows の因果エンコーダーでは、合成した無音だけを先に処理します。同じ重みと処理条件を使うストリームは、この読み取り専用の初期状態を共有できます。話し始めてからの履歴はストリームごとに保持します。
- 因果エンコーダーでデジタル無音が続いたときは、入力と参照履歴、計算単位が一致した部分だけ、そのストリーム内の計算結果を再利用します。無音の間も時刻と正規化の状態を更新し、小さな音も通常どおり処理します。
- `dml_backend.hpp` では DirectML をシステムディレクトリから読み込みます。ストリームを繰り返しリセットしても、再生用の記録済みコマンドリストを上書きしないようにしました。
- MSVC では GCC 用のループ展開指定を省きます。DirectML へ渡す FP16 の変換では、F16C が受け付ける最近接丸めの値だけを指定しています。
- MSVC 用の組み込み関数と CUDA デバイス番号から DXGI への変換は `scripts/rvcn` にあります。ビルドには Visual Studio C++ x64 と Windows SDK が必要です。

リポジトリのルートで `.venv\Scripts\python.exe scripts\build_offline.py plugin dist\vcc` を実行します。出力先には新しいフォルダーを指定してください。ZIP 名の `cuda` は互換ランタイムの識別子です。V3 の GPU 演算は DirectML で行います。

無音の初期状態を検証するには、空の作業フォルダーで `<repo>\scripts\rvcn\build.cmd test` を実行します。手元の因果モデルのパスを `test` の後に渡すと、3 秒と 10 秒の履歴でキャッシュの有無による特徴量の差も確認できます。
