# Hybrid で変声する

Hybrid は RVC v2 系の F0 付き ONNX を変換するエンジンです。対応モデルは 48 kHz、768 次元、出力層 12 です。音声の入出力にはネイティブクライアントを使用します。サーバー側の音声デバイスには対応していません。対応モデルでは、最大 5 件のリアルタイム変声や WAV 変換を同時に利用できます。

## 準備と起動

1. Windows 版のサーバー管理画面を開きます。配布版では `VoiceChangerServer.exe`、ソース版では `StartServer.bat` です。Python / Qt 版も利用できます。初回は [Host 用 Python と uv](windows-setup.md#offline-launcher) を準備します。
2. サービスを停止し、コンポーネント画面で信頼できる `rvc-hybrid-engine-…-cpu.zip` を選びます。1.3.0 以降の軽量 ZIP では、[利用する推論コンポーネント](#推論コンポーネントの選択)を選択できます。取得先とダウンロード量を確認して取得を開始し、作成された wheel 入り ZIP を別途インストールします。オフラインでは最初から wheel 入り ZIP を指定できます。起動時に自動ダウンロードは行いません。
3. 「重みを管理」から `content_vec_500.onnx` と `rmvpe.onnx` を個別に取得するか、データフォルダーの `resources/pretrain/` に配置します。既に導入済みの重みは再利用できます。
4. `RVC Hybrid` を選び、最初は各段階の CPU を許可してサービスを起動します。ネイティブクライアントで接続し、モデル管理画面から信頼できる ONNX を空きスロットに登録して選択します。既定の接続先は `127.0.0.1:18888` です。

モデルはデータフォルダーの `server/model_dir/` で共有されます。ソース版の管理画面は通常 `.runtime/offline/` をデータフォルダーにします。対応しないモデルのスロットは上書きできません。名前、説明、カバーの変更、エクスポート、移動、削除は他のエンジンからも見える操作です。使用中のモデルを移動・削除する前に別のモデルを選択してください。削除したモデルは `server/.model_dir-trash/` に移動します。

再起動時は最後に選んだ対応スロットを優先し、未選択なら対応する最小番号のスロットを使います。エンジンや実行環境の変更にはサービスの停止が必要です。同じ依存関係の更新には軽量 ZIP を使えます。以前のバージョンがある場合は管理画面から戻せます。

```bat
vcctl.bat engines list
vcctl.bat engines select rvc-hybrid
vcctl.bat engines profile cpu-compact
vcctl.bat host run
```

## 推論コンポーネントの選択

軽量 ZIP のファイル名の `cpu` は既定の構成を示します。同じ ZIP から CUDA 用の環境も準備できます。ONNX Runtime を以下では ORT と表記します。

| サーバーで選ぶ構成 | CLI の `--variant` | クライアントで選べる構成 |
| --- | --- | --- |
| CPU · OpenVINO + ORT | `cpu` | `cpu`、`cpu-compact`、`ort`、OpenVINO GPU |
| OpenVINO のみ | `ov-only` | `cpu`、OpenVINO GPU |
| ORT CPU のみ | `ort-only` | `ort` |
| CUDA（OpenVINO なし） | `cuda-only` | 全段 CUDA（対応時は 5 段階）、`ort`、1.5.0 以降は両者の組み合わせ |
| CUDA + OpenVINO | `cuda` | CPU、CUDA、OpenVINO GPU、各段階の組み合わせ |

ダウンロード量を最小にするには ORT CPU のみ、すべての段階を NVIDIA GPU で実行するには CUDA（OpenVINO なし）が適しています。ORT の GPU 版でも CPU での実行が可能です。特徴抽出とデコードに CUDA、音高抽出に OpenVINO を使用する場合は CUDA + OpenVINO を選んでください。

実際に選べる構成は、導入したコンポーネント、利用可能なデバイス、サーバーの許可設定とモデルの共有条件によって変わります。構成を変えるときは、サービスを停止し、同じ軽量 ZIP から必要な組み合わせを選び直します。検証済みのキャッシュは再利用されます。新しい環境の準備と以前の環境の保持には、追加の空き容量が必要です。

## 音声設定

最初は 200 ms（75）で使い、余裕があれば 120 ms（45）に変更してください。RTF が 1 を超え続ける場合は 200 ms に戻してください。変更時にはモデルを再準備するため、一時的に無音になります。主出力に原音を送るには、クライアントで明示的に直通を有効にします。

音高、話者、RMS 混合を調整できます。RMS 混合は 0 で入力の強弱に追従し、1 でモデルの出力レベルを維持します。初期値は 0.5 です。信頼できるインデックスが登録済みで、専用環境に `faiss-cpu` があるときのみ、検索率と無声音保護を利用できます。変更は Worker 内で保持し、モデルファイルや VCC の保存設定は書き換えません。

## 複数のクライアントで変声する

1. サーバーで Hybrid の [実行を許可するデバイス](#inference-policy) を指定し、モデルとブロック長を決めます。共有には外部から励振信号を渡せるモデルが必要です。内部に乱数や状態を持つグラフは使えません。
2. Windows 版サーバーの「共有セッション」で利用状況と上限（1～5）を確認します。処理時間や待ち時間が長い場合、メモリや VRAM に余裕がない場合は空きがあっても新規接続やモデル切り替えを一時的に制限します。実際に変声できる人数は機器や設定により変わります。
3. C++ 版クライアントで変声を停止し、画面下の「専用」から「共有」を選びます。同じ PC で複数使うには「新しい共有ウィンドウ」を選びます。各画面の「モデル設定」でスロットを選び、F6 で確定します。停止中の確認では枠を予約しません。
4. 変声中もウィンドウごとにモデルや音程を変更できます。切り替え中は一時的に無音になります。新しいモデルの初回処理に失敗すると元のモデルに戻ります。F7 で自分のバッファーだけを消去できます。共有中の調整値は専用モードの設定に保存されません。

サーバーでは各セッションのスロット、RTF、待ち時間を確認し、指定したセッションだけを停止できます。既定のモデルやブロック長を変更したり、モデルを移動・削除したりする前に、すべての変換を停止してください。

LAN では [HTTPS でペアリング](windows-setup.md#native-lan) し、サーバーで別途 LAN 共有を許可します。許可を取り消すと、接続中のリモート共有セッションも終了します。接続上限と LAN 共有の許可は Host の再起動時に初期値（5 件、許可なし）に戻ります。

### 複数の WAV を変換する

ソース版では `client\frontend\native\Build.bat` で CLI をビルドします。`client\frontend\build\native-x64` で `vc-native.exe probe --port 18888` を実行すると、`audio_session.shared_capacity` に上限、`shared_active` に使用中の件数が表示されます。共有できない場合や空きがない場合、`--shared` は変換を開始せずに終了します。

空きが 2 件以上ある場合、以下のコマンドを別々の端末で実行できます。ここでは 1 件目に現在のモデル、2 件目にスロット 12 のモデルを使います。登録済みのスロット番号（0～499）とファイル名に置き換えてください。

```bat
vc-native.exe convert --port 18888 --shared --in a.wav --out a-low.wav --pitch -3
vc-native.exe convert --port 18888 --shared --slot 12 --in b.wav --out b-high.wav --pitch 4
```

<a id="cuda-の共有設定"></a>
<a id="inference-policy"></a>
### サーバーで許可するデバイスとクライアントの推論設定

Windows 版サーバーでサービスを停止し、「推論ポリシー」を開きます。特徴抽出、音高抽出、デコードの各段階で CPU と CUDA のどちらを許可するかを決めます。両方を許可することもできます。OpenVINO で GPU を使う場合は、該当する段階の「OpenVINO GPU」も有効にしてください。

利用できる項目は導入済みの実行環境によって異なります。OpenVINO がない構成では全段階で同じデバイスを使います。設定は次の手動起動時に保存・適用されます。

クライアントの変声画面で「推論設定」を開き、用途に合わせて選びます。CPU のみなら `cpu`、音高抽出を CPU に任せるなら `cuda-vec`、3 段階とも CUDA を使うなら `cuda-all` が目安です。各段階のデバイスを個別に組み合わせることもできます。利用できない選択肢には理由が表示されます。選択は次回の変声・変換開始時に適用されます。共有モードでは他の利用者の設定は変わりません。

リアルタイム画面にはモデル名、カバー、処理時間、RTF、待ち時間が表示されます。サーバーが負荷の共有を許可した場合は、接続済みの LAN クライアントを含め、サーバー全体の CPU・GPU 使用率と空きメモリも確認できます。使用率には他のアプリの処理も含まれます。

起動時の事前読み込みは、よく使う構成を最大 3 件、追加スロットを最大 4 件まで指定できます（例 `12,18`）。構成とモデルを増やすと起動時間とメモリ使用量も増えます。

他の利用者がいるときは読み込み済みの構成とモデルに切り替えられます。`shared_cold` が表示されたら、読み込み済みのスロットを選ぶか、全員の停止後に対象の構成やスロットを追加して再起動してください。

**CUDA Graph** は、1.4.0 以降の CUDA 対応パッケージを新規設定するときに標準で有効です。保存済みの許可設定は維持されます。固定長のブロックで同じ演算を繰り返す際の負荷を減らします。初回やブロック長の変更時には準備に時間がかかります。最高品質や従来のデバイス構成では、グラフを準備できない段階は通常の CUDA で処理します。対応する FP32 モデルでインデックス検索を使わない場合は、特徴量を GPU 内でデコーダーに渡します。モデルファイルは変更しません。

### 全段 CUDA の品質と速度

クライアントの「推論設定」で選びます。「サーバーに従う」のままなら、現在の構成が使われます。最初は「バランス」で RTF を確認し、声質を優先するときは「高品質」や「最高品質」を試してください。速度はモデルと GPU によって異なります。

| 表示 | CLI の `--profile` | 処理内容 |
| --- | --- | --- |
| 最高品質 | `cuda-all` | 従来の全段 CUDA。元の精度を維持 |
| 高品質 | `cuda-all-e` | 特徴抽出を FP16 化 |
| バランス | `cuda-all-d` | 高品質に加えてデコーダーを FP16 化。位相の積算と正弦波の生成は FP32 |
| 高速 | `cuda-all-f` | バランスに加えて音高抽出の U-Net の中間部を FP16 化 |
| 最速 | `cuda-all-g` | 音高抽出の内側の層まで FP16 の範囲を拡大。外側の層、GRU、音高の算出は FP32 |

「高品質」から「最速」までの 4 項目には Hybrid 1.4.0 以降、全段の CUDA 許可、CUDA Graph、位相・励振・ノイズを外部入力に持つ対応 FP32 モデルが必要です。準備に失敗した場合は別の精度へ自動変更しません。利用できない場合は「最高品質」や CPU 構成を選んでください。旧クライアントも併用する場合、専用モードで新しい項目を使った後は、旧クライアントを接続する前に従来の構成で一度変換するか、サーバーを再起動してください。

### GPU の選択と詳細設定

Hybrid 1.5.0 以降では「CUDA」を選び、サーバー側の GPU を番号と名前で確認してから品質を選びます。「CPU」では OpenVINO、コンパクト、ONNX Runtime のうち、導入済みの構成を選べます。NPU は実機での動作が未確認のため選択できません。

Hybrid 1.6.0 以降の「OpenVINO」では、サーバーの OpenVINO が検出した GPU を選びます。メーカーによる制限はありません。同じ GPU でも CUDA と OpenVINO で番号や利用できる精度が異なるため、デバイス名も確認してください。既存の許可設定がある場合は、サーバーの「推論ポリシー」で各段階の「OpenVINO GPU」を有効にし、サービスを起動し直します。

Windows 版の共有サービスでは、OpenVINO GPU の再読み込みを速くするため、各段階で直近のコンパイル結果を 1 件ずつ一時ファイルに保持します。1 件の上限は 512 MiB です。モデル、デバイス、精度、ブロック長が一致するときだけ再利用し、Worker の終了時に削除します。一時ファイルを作成できない場合も推論は可能ですが、再読み込み時にもう一度コンパイルします。

「FP32」「FP16」は全段を選択した GPU で実行します。「+ CPU」は音高検出のみ OpenVINO CPU に任せます。精度は OpenVINO への指定です。モデルやドライバーによっては初回の準備に時間がかかったり、コンパイルできなかったりします。その場合は別の構成を選択してください。自動的に CUDA へ切り替わることはありません。

「詳細設定」を開くと、特徴抽出、音高検出、デコーダーの実行デバイスと精度を個別に指定できます。CPU は元の精度を使います。複数の GPU を組み合わせると、特徴量を CPU 経由で転送するため、同じ GPU で実行する場合より時間がかかることがあります。選択した GPU を使えない場合は F5 で再確認してください。GPU 使用率と空き VRAM の表示は CUDA の対象 GPU に限られます。複数台の場合は最大の使用率と最小の空き VRAM を表示します。

### コマンドラインでの設定

Windows のネイティブ管理画面ではサーバーの許可設定を使います。CLI と Python / Qt 版で以前の固定プロファイルを解除するには、停止中に `vcctl.bat engines profile auto` を実行します。コマンドプロンプトからも許可範囲を指定できます。`VC_HYBRID_POLICY` は特徴抽出、音高抽出、デコードの順で、各桁は CPU のみが `1`、CUDA のみが `2`、両方が `3` です。負荷の共有は `VC_HYBRID_METRICS=1` で有効になります。以下は CUDA 版で音高抽出を CPU に限定する例です。

```bat
set "VC_HYBRID_POLICY=313"
set "VC_HYBRID_WARM_PROFILES=cpu,cuda-vec"
set "VC_HYBRID_ACCEL=graph"
vcctl.bat host run
```

OpenVINO GPU の許可は `VC_HYBRID_OV_GPU` で別に指定します。各桁の `1` が許可、`0` が無効です。新規の自動設定では `111`、従来の保存済みポリシーや `VC_HYBRID_POLICY` だけを指定した起動では `000` です。`vc-native.exe probe` の `inference.openvinoDevices` と `stageOptions` を確認し、例えば `--profile mix-v0h-c-v0h` で特徴抽出とデコードを OpenVINO GPU.0 の FP16、音高検出を CPU に指定します。`v1a` は OpenVINO GPU.1 の FP32 です。

段階別指定は `vc-native.exe probe` の `inference.stageOptions` にある値を特徴抽出、音高検出、デコーダーの順に並べます。`c` は OpenVINO CPU、`o` は ORT CPU、`g1e` は CUDA の GPU 1 で特徴抽出を FP16 化する指定です。例えば GPU 1 と GPU 0 を併用する `mix-g1e-g0f-g1d` を起動時に準備するには、CUDA Graph と全段の CUDA を許可し、起動前に `set "VC_HYBRID_WARM_PROFILES=mix-g1e-g0f-g1d"` を実行して `vcctl.bat host run` を使います。事前読み込みは最大 3 構成です。

クライアント側の `vc-native.exe live` と `convert` は `--profile cuda-vec` のように指定できます。プロファイルを省略するとサーバーの現在の構成に従います。

### 従来の固定構成を使う場合

`VC_HYBRID_POLICY` を設定しない場合、以下のようにサーバー側で `cuda-vec` の並列方式を選択できます。

```bat
vcctl.bat engines profile cuda-vec
set "VC_HYBRID_PARALLEL=threads"
set "VC_HYBRID_WARM_SLOTS=12,18"
vcctl.bat host run
```

| `VC_HYBRID_PARALLEL` | 動作 |
| --- | --- |
| 未設定 | CUDA の共有を無効にします。 |
| `threads` | 変換ごとに別のスレッドを使い、特徴抽出と音高抽出を共有します。同じスロットではデコーダーも共有します。 |
| `serial` | 同じ重みを共有し、1 スレッドで順番に処理します。 |
| `streams` | 変換ごとに CUDA ストリームと推論セッションを用意します。現在のスロット専用です。音声を送る前に全員が接続を確立する必要があり、VRAM 使用量も増えます。 |

`streams` では、対応する CUDA ランタイム DLL（12 または 13 のいずれか一方）を含むフォルダーを `HYBRID_CUDA_DLL_DIR` に指定します。設定を解除するにはサービスを停止し、同じ端末で `set "VC_HYBRID_WARM_SLOTS="` と `set "VC_HYBRID_PARALLEL="` を実行してから再起動してください。

## 実行環境

| `--profile` | 特徴抽出 | 音高抽出 | デコード |
| --- | --- | --- | --- |
| `cpu`（既定） | OpenVINO CPU | OpenVINO CPU | OpenVINO CPU |
| `cpu-compact` | ORT CPU | ORT CPU | OpenVINO CPU |
| `ort` | ORT CPU | ORT CPU | ORT CPU |
| `cuda` | OpenVINO CPU | OpenVINO CPU | ORT CUDA |
| `cuda-vec` | ORT CUDA | OpenVINO CPU | ORT CUDA |
| `cuda-all`、`cuda-all-e`、`cuda-all-d`、`cuda-all-f`、`cuda-all-g` | ORT CUDA | ORT CUDA | ORT CUDA |
| `cuda-vec-only` | ORT CUDA | OpenVINO CPU | OpenVINO CPU |
| `cuda-f0` | OpenVINO CPU | ORT CUDA | OpenVINO CPU |
| `cuda-vec-f0` | ORT CUDA | ORT CUDA | OpenVINO CPU |
| `cuda-f0-rvc` | OpenVINO CPU | ORT CUDA | ORT CUDA |

CPU の標準構成は PyTorch を必要としません。CPU 版には ONNX Runtime（ORT）が含まれます。CUDA の項目を使用する場合は [CUDA を含む構成](windows-setup.md#hybrid-のオフライン導入) を導入します。CUDA では対応する CUDA と cuDNN が必要です。DLL の場所は `HYBRID_CUDA_DLL_DIR` で指定できます。CUDA を選択しても一部の演算は CPU で動作します。

メモリ使用量を抑えたい場合は、クライアントで `cpu-compact` を選んでください。CPU の処理時間が増える場合があるので、最初は 200 ms で RTF を確認してください。

CPU だけで変換する場合、ネイティブクライアントは音声出力の開始時に 100 ms の余裕を取ります。原音直通と原音モニターは 20 ms のままです。モデルを切り替えると、直前の OpenVINO CPU デコーダーを 1 件だけ最大 30 秒保持します。同じブロック長で直前のモデルに戻るときは再コンパイルを省けます。音声履歴は引き継ぎません。

Intel NPU は実機での動作を確認できていません。開発用の `npu-vec`、`npu-f0`、`npu-decoder` は対象の 1 段だけ、`npu` は 3 段を NPU に指定します。既定では指定先が使えないと起動に失敗します。開発用スクリプトで `--fallback-cpu` を明示した場合だけ、初期化失敗時に全段を OpenVINO CPU で再構築します。実行中のエラーで原音に切り替えることはありません。

## ソースからの単独起動

開発時は Python 3.12 x64 と uv を用意し、リポジトリ直下から `scripts\launchers\StartHybrid.bat --setup` で専用環境を準備します。ORT CPU も使用する場合は `--setup-compact` を指定します。`scripts\launchers\StartHybrid.bat --check` で確認し、`scripts\launchers\StartHybrid.bat --slot 1 --profile cpu` で起動できます。こちらの既定パスは `server/model_dir/` と `server/pretrain/` です。管理画面とは保存場所が異なります。

## WAV ファイルの変換

モノラル 48 kHz の整数 PCM（16 / 24 / 32 bit）から、同じサンプル数の 16 bit WAV を作成します。出力先には新しいファイル名を指定します。`--report` は任意です。モデルと音声のハッシュ、処理時間、音声レベルなどを含むため、共有時は内容を確認してください。

```bat
.runtime\hybrid\Scripts\python.exe -m hybrid.convert input.wav output.wav --model voice.onnx --block 200 --report timing.json
```

`onnx` を別途導入すると、対応するエクスポート形式に限り `python -m hybrid.prepare voice.onnx stream.onnx` で励振源を外部入力にしたコピーを作れます。このコピーは Hybrid 専用です。元のモデルを置き換えないでください。
