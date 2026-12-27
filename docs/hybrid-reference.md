# Hybrid で変声する

Hybrid 1.9 以降は標準の RVC v2（32 / 40 / 48 kHz、768 次元、出力層 12）に対応します。F0 なしのモデルでは音程と無声音保護を調整できません。32 / 40 kHz の出力は 48 kHz に変換してから音声をつなぎます。音声の入出力にはネイティブクライアントを使用します。サーバー側の音声デバイスには対応していません。対応モデルでは、最大 5 件のリアルタイム変声や WAV 変換を同時に利用できます。

## 準備と起動

1. Windows 版のサーバー管理画面を開きます。配布版では `VoiceChangerServer.exe`、ソース版では `StartServer.bat` です。Python / Qt 版も利用できます。初回は [Host 用 Python と uv](windows-setup.md#offline-launcher) を準備します。
2. サービスを停止し、「構成」→「ZIP から導入」で信頼できるエンジン ZIP を選びます。完全版はオフラインで導入できます。軽量版は互換性のある環境を再利用するか、[推論コンポーネント](#推論コンポーネントの選択)を選びます。ダウンロード量と取得先を確認してから取得を開始し、続いてインストールを確定してください。
3. 「重みを管理」から [Hybrid のバージョンに合う 2 ファイル](windows-setup.md#pth) を取得します。手元にある場合はデータフォルダーの `resources/pretrain/` に配置してください。
4. `RVC Hybrid` を選び、使いたいデバイスを許可してサービスを起動します。自動設定では、全段階で CUDA を使用でき、モデルと実行環境が対応している場合に「高品質 E」（`cuda-all-e`）を優先します。CPU も許可しておくと、CUDA が検出されない環境でも CPU を選択できます。保存済みの固定プロファイルやクライアントの明示指定は維持されます。ネイティブクライアントで接続し、モデル管理画面から信頼できる PTH または対応する ONNX を空きスロットに登録して選択します。既定の接続先は `127.0.0.1:18888` です。

### 埋め込みモデルの選択

対応する Server と Hybrid では、[通常版と軽量版を選択](hybrid.md#重みを変えて聴き比べる)できます。サービスを停止し、通常版を用意してから、必要なものだけ作成します。

```powershell
.\vcctl.bat resources plan contentvec_384.pth
.\vcctl.bat resources install contentvec_384.pth --generate
.\vcctl.bat resources install rmvpe_256.pth --generate
.\vcctl.bat resources install rmvpe_core32.pth --generate
```

手元の軽量版を取り込む場合は `--generate` を `--archive D:\weights\rmvpe_256.pth --offline` のように置き換えます。対象のファイル名と中身を合わせてください。声の PTH を入れる場所は「モデル管理」です。

Hybrid 1.10 以降では、変換を停止して「モデル」→「埋め込み設定」でスロットごとの特徴抽出モデルを変更できます。標準は Hybrid 1.19 では ContentVec 500、1.20 では `hubert_base.pt` です。音色や発音が変わるため、学習時と同じ特徴抽出モデルを推奨します。

別のモデルを使うには、信頼できる単一の ONNX ファイルを `resources/pretrain/` に配置し、サービスを再起動します。入力は 16 kHz の `audio`、出力は 768 次元の `unit12` です。HuBERT は `hubert_base.onnx`、日本語版は `rinna_hubert_base-f.onnx`、Applio は `applio_chinese_hubert_base.onnx`、`applio_japanese_hubert_base.onnx`、`applio_korean_hubert_base.onnx` が対象です。ファイル名を変更するだけでは形式を変換できません。自動取得は行いません。

「検証して保存」で実際に 1 ブロック処理してから設定を保存します。検証に失敗した場合は以前の設定を維持します。Legacy の設定とは独立しています。

### モデルの保存先

モデルはデータフォルダーの `server/model_dir/` で共有されます。ソース版の管理画面は通常 `.runtime/offline/` をデータフォルダーにします。対応しないモデルのスロットは上書きできません。名前、説明、カバーの変更、エクスポート、移動、削除は他のエンジンからも見える操作です。使用中のモデルを移動・削除する前に別のモデルを選択してください。削除したモデルは `server/.model_dir-trash/` に移動します。

再起動時は最後に選んだ対応スロットを優先し、未選択なら対応する最小番号のスロットを使います。エンジンや実行環境の変更にはサービスの停止が必要です。同じ依存関係の更新には軽量 ZIP を使えます。以前のバージョンがある場合は管理画面から戻せます。

```bat
vcctl.bat engines list
vcctl.bat engines select rvc-hybrid
vcctl.bat engines profile cpu-compact
vcctl.bat host run
```

## モデルを一度だけ登録する

Hybrid 1.9、VCC 1.2、Official RVC 1.2 以降では、同じサーバーのモデル管理で RVC v2 を一度登録すると、エンジンを切り替えても同じスロットを使えます。名前、説明、カバー、索引も共通です。

- **PTH**　Hybrid 1.20 では、標準の RVC v2 PTH を PyTorch CUDA で直接使用できます。ONNX Runtime や OpenVINO で使うときは、必要に応じて同じスロットに `.hybrid.onnx` を作成します。元の PTH と index は残ります。変換環境がない場合は「構成」から [PTH 変換](windows-setup.md#pth)を追加し、サービスを再起動してください。
- **ONNX**　VC_CLIENT のメタデータ 2.1 / 2.2 を含む、対応する単一ファイルを使います。Official は特徴抽出と音高処理に上流の実装を使い、デコーダーを ONNX Runtime で実行します。PTH への逆変換は行いません。Hybrid は対応する 40 kHz または 48 kHz の F0 付き FP32 モデルから、ノイズと位相を制御できるグラフを同じスロットに作成します。その他の対応グラフは直接読み込みます。

変換や検証に失敗した場合、新しいスロットは作成されません。モデルのダウンロードでは登録した元ファイルを保存します。削除すると生成ファイルも含めてスロット全体がごみ箱に移動するため、読み込み元は保管してください。共有推論や一部の CUDA 精度設定には、音源入力を分離した F0 付きグラフが必要です。PyTorch CUDA と TensorRT-RTX を併用する構成で RTX を選べるのは、標準の 40 / 48 kHz RVC v2 PTH です。

個別のファイルとして変換する場合は、Windows のソース版でルートの `ConvertRVC.bat` を開き、信頼できる RVC v2 の学習済みモデル（F0 あり、40 kHz または 48 kHz、768 次元）と新しい保存先を選びます。変換後はクライアントのモデル管理から `.hybrid.onnx` を空きスロットに登録してください。検索用の `.index` は必要に応じて別途指定します。

この単体変換ツールはローカルの CPU で動作します。ソース版の `.venv` または標準データフォルダーに導入済みの VCC 実行環境が必要です。起動中のエンジンは変更せず、元の PTH や既存ファイルも上書きしません。ONNX Runtime と OpenVINO のみで推論する場合、推論環境に PyTorch は不要です。

```bat
ConvertRVC.bat voice.pth voice.hybrid.onnx
ConvertRVC.bat voice.pth voice.onnx -Standard
```

既定ではノイズ、励振、位相をストリームごとに制御できる Hybrid 向け FP32 モデルを出力します。通常の RVC 用には `-Standard` を指定します。サンプリング周波数やモデルの世代は変わりません。

## 音節のつながりを調整する

Hybrid 1.8 以降の初期値は追加推論 3 秒、クロスフェード 85 ms です。保存済みのモデル別設定がある場合はそちらを優先します。クライアントの「音频处理」(Ctrl+4) で変更して F6 で適用します。

| 項目 | 設定可能な長さ | 初期値 |
| --- | --- | --- |
| ブロック長 | 40～1000 ms、40 ms 刻み | 200 ms |
| 追加推論 | 160、240、320、480、640、800、1000、1200、1500、1800、2000、2500、2740 ms と、3～10 秒の 0.5 秒刻み | 3000 ms |
| クロスフェード | 10、20、30、40、50、60、70、80、85、90、100 ms | 85 ms |

発音の手がかりとなる音声特徴と音高は別々の長さで解析します。初期設定の 200 ms ブロックでは、特徴抽出に 3 秒の追加推論を使い、RMVPE は直近 630 ms の音高を計算します。音高は発音に合わせて履歴から 30 ms さかのぼって読み取るため、その分の入力を待つ必要はありません。デコーダーが参照する履歴の長さは、追加推論の設定と品質プリセットによって変わります。

CUDA を含む対応構成では特徴抽出と音高推定を並行して実行します。ONNX Runtime で同じ GPU の CUDA Graph を使える場合、初期設定では特徴と音高を GPU 上でデコーダーに渡します。インデックス検索を使う場合や、必要な履歴が音高の解析範囲を超える場合などは CPU 側の処理を併用します。[推論経路ごとの音声スコアと応答時間](development/voice-score.md)を比較できます。

RVC は 40 ms や 80 ms のブロックでも、複数のブロックにまたがって 85 ms のクロスフェードを保てます。追加推論は過去の音声を参照する長さです。3 秒分の入力がそろうまで待つ必要はありません。長くすると処理量が増えます。CPU の負荷が高い場合は、ブロック長を保ったまま追加推論を少しずつ短くして、発音も確認してください。変更時に計算グラフを準備するため、一時的に無音になります。共有時は全員が同じ追加推論の長さを使います。クロスフェードは各セッションで調整できます。ファイル変換の `hybrid.convert` では `--extra-ms 320 --fade-ms 30` のように指定します。

## 推論コンポーネントの選択

Windows ネイティブ版では、導入後も「構成」→「依存関係を導入」で対象のエンジンを選び、必要なコンポーネントを追加できます。選択中のエンジンは変わりません。「依存関係の詳細」で関連ライブラリやバージョンを確認できます。

「最小構成」は ORT CPU です。対応する RTX での初期選択は Hybrid 1.20 以降では `rtx-only` です。Hybrid 1.16 以降の「すべて選択」では PyTorch CUDA、ORT GPU、OpenVINO を導入します。1.3 ～ 1.15 では ORT GPU と OpenVINO が対象です。CUDA 用のドライバーや実行ライブラリ、Python、uv、共通の重みは別途必要です。起動時の自動ダウンロードはありません。

進行状況の下には処理中のパッケージが表示されます。「詳細を表示」で取得、検証、uv の出力を確認できます。取得を中断した場合は同じ ZIP と構成を選び直してください。検証済みのファイルは再利用されます。

軽量 ZIP のファイル名の `cpu` は既定の構成を示します。同じ ZIP から CUDA 用の環境も準備できます。ONNX Runtime を以下では ORT と表記します。

| サーバーで選ぶ構成 | CLI の `--variant` | クライアントで選べる構成 |
| --- | --- | --- |
| CPU · OpenVINO + ORT | `cpu` | `cpu`、`cpu-compact`、`ort`、OpenVINO GPU |
| OpenVINO のみ | `ov-only` | `cpu`、OpenVINO GPU |
| ORT CPU のみ | `ort-only` | `ort` |
| CUDA（OpenVINO なし） | `cuda-only` | 全段 ORT CUDA（対応時は 5 段階）、`ort`、1.5.0 以降は両者の組み合わせ |
| CUDA + OpenVINO | `cuda` | CPU、CUDA、OpenVINO GPU、各段階の組み合わせ |
| TensorRT-RTX 単体 | `rtx-only` | Hybrid 1.20 以降。標準 32/40/48 kHz・F0 あり RVC v2 PTH の A / E / D / F / G。PyTorch 不要 |
| PyTorch CUDA | `torch-cuda` | 標準の RVC v2 PTH を直接使用 |
| PyTorch CUDA + ORT GPU | `torch-ort` | ONNX モデルと ORT CPU を追加 |
| PyTorch CUDA + OpenVINO | `torch-ov` | OpenVINO のデバイスを追加 |
| PyTorch CUDA + ORT GPU + OpenVINO | `torch-all` | 上記のすべて |

Hybrid 1.20 と対応する Server では、上記の PyTorch CUDA 4 構成に TensorRT-RTX を追加できます。対応する名前は順に `torch-rtx-cuda`、`torch-rtx-ort`、`torch-rtx-ov`、`torch-rtx-all` です。[対象の PTH と設定](hybrid.md#runtime)では「自動」で TensorRT-RTX を優先します。元の PTH を直接使う場合は PyTorch CUDA を指定します。PyTorch 単体では ONNX 形式の音声モデル、埋め込みモデルの変更、Beatrice は使用できません。標準の PT は直接読み込みます。`onnx` は変換や旧形式の読み込みに使うライブラリで、ONNX Runtime とは別です。

ダウンロード量を最小にするには ORT CPU のみを選びます。対応する RTX で標準 32/40/48 kHz・F0 ありの PTH を使うなら TensorRT-RTX 単体、元の PTH を直接読むなら PyTorch CUDA、ONNX モデルなら ORT GPU を選べます。ORT の GPU 版でも CPU での実行が可能です。特徴抽出とデコードに CUDA、音高抽出に OpenVINO を使用する場合は CUDA + OpenVINO を選んでください。

実際に選べる構成は、導入したコンポーネント、利用可能なデバイス、サーバーの許可設定とモデルの共有条件によって変わります。構成を変えるときは、サービスを停止し、同じ軽量 ZIP から必要な組み合わせを選び直します。検証済みのキャッシュは再利用されます。新しい環境の準備と以前の環境の保持には、追加の空き容量が必要です。

Client の実行環境は自動、PyTorch、ONNX Runtime、OpenVINO から選択できます。CLI の場合は `--runtime auto|torch|ort|ov` を使います。Server では `VC_HYBRID_RUNTIMES=torch,ort,ov` から許可しない項目を除きます。実行中の選択は `inference.runtime`、希望設定は `inference.runtimePreference` で確認できます。

PyTorch と ORT を同じ GPU で同時に使う場合、例えば PyTorch の品質設定で起動するときに `VC_HYBRID_WARM_PROFILES=ort:cuda-all-e` を指定すると、ORT の品質設定も接続前に準備できます。メモリを追加で消費します。別の利用者が変換中の場合、未準備の経路への切り替えは制限されます。

## 音声設定

最初は 200 ms（75）で、普段のゲームや配信も同時に動かしてみてください。音が途切れずバッファーも安定していれば、160 ms（60）、120 ms（45）の順に試せます。平均 RTF が 1 未満でも、急な負荷で音が途切れたらブロックを長くします。変更時にはモデルを再準備するため、一時的に無音になります。主出力に原音を送るには、クライアントで明示的に直通を有効にします。

Hybrid 1.11 以降では、クライアントの「入力処理」と同じ画面で次の項目を調整できます。設定はクライアントがモデルごとに保存します。

- **音量処理**　既定の「RMS 包絡混合」は入力の強弱とモデルの出力を混ぜます。混合率の初期値は 50% で、0% で入力に追従し、100% でモデルの出力レベルを維持します。「ブロック平方根」は入力ブロックの RMS の平方根を変換音に掛けます。「オフ」でも変声とクロスフェードは継続します。
- **有声判定閾値**　F0 対応モデルの RMVPE で使用します。既定値は 0.03 です。小さい値では弱い声の音高を拾いやすく、大きい値では雑音の影響を抑えやすくなります。入力のノイズゲートとは独立しています。

信頼できるインデックスが登録済みで、専用環境に `faiss-cpu` があるときのみ、検索率と無声音保護を利用できます。変更は Worker 内で保持し、モデルファイルや VCC の保存設定は書き換えません。

## 複数のクライアントで変声する

1. サーバーで Hybrid の [実行を許可するデバイス](#inference-policy) を指定し、モデルとブロック長を決めます。共有には外部から励振信号を渡せるモデルが必要です。内部に乱数や状態を持つグラフは使えません。
2. Windows 版サーバーの「共有セッション」で利用状況と上限（1～5）を確認します。処理時間や待ち時間が長い場合、メモリや VRAM に余裕がない場合は空きがあっても新規接続やモデル切り替えを一時的に制限します。実際に変声できる人数は機器や設定により変わります。
3. C++ 版クライアントで変声を停止し、画面下の「専用」から「共有」を選びます。同じ PC で複数使うには「新しい共有ウィンドウ」を選びます。各画面の「モデル設定」でスロットを選び、F6 で確定します。停止中の確認では枠を予約しません。
4. 変声中にモデルを選んだら、案内を確かめて F6 を押します。本機で「平滑切换」が使える組み合わせは、今の声を流したまま次の声を準備します。最初のブロックに失敗しても今の声を保ちます。ほかの変更では一時的に無音になることがあります。F7 で自分のバッファーだけを消去できます。共有中の変更は専用モードの設定に保存されません。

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

クライアントの変声画面で「推論設定」を開き、用途に合わせて選びます。CPU のみなら `cpu`、音高抽出を CPU に任せるなら `cuda-vec`、3 段階とも CUDA を使うなら `cuda-all` が目安です。各段階のデバイスを個別に組み合わせることもできます。利用できない選択肢には理由が表示されます。実行方式やデバイスの変更は、次に変声やファイル変換を始めるときに反映されます。共有モードでは他の利用者の設定は変わりません。

リアルタイム画面にはモデル名、カバー、処理時間、RTF、待ち時間が表示されます。サーバーが負荷の共有を許可した場合は、接続済みの LAN クライアントを含め、サーバー全体の CPU・GPU 使用率と空きメモリも確認できます。使用率には他のアプリの処理も含まれます。

起動時の事前読み込みは、よく使う構成を最大 3 件、追加スロットを最大 4 件まで指定できます（例 `12,18`）。構成とモデルを増やすと起動時間とメモリ使用量も増えます。

本機で接続中の設定は `pipelineInfo.inference` で確認できます。`liveProfiles` は現在の実行方式とデバイスで切り替えられる構成、`liveSlots` は対応する音声モデルです。`liveWindow` が有効ならブロック長、追加履歴、クロスフェードも変更できます。`liveWeights` が有効なら `weightOptions` にある組み合わせから選べます。準備中は一時的にメモリや VRAM の使用量が増えます。

新しい設定で最初の音声ブロックが処理できるまでは、元の設定で変声を続けます。切り替え中に処理時間が伸びても音が途切れにくいよう、再生用のバッファーに一時的な余裕を持たせます。切り替えが終わると、この余裕は少しずつ戻ります。

新しい共有接続や、変声を続けたまま変更できない構成で `shared_cold` が表示されたら、読み込み済みのスロットを選ぶか、全員の停止後に対象の構成やスロットを追加して再起動してください。

**CUDA Graph** は、1.4.0 以降の CUDA 対応パッケージを新規設定するときに標準で有効です。保存済みの許可設定は維持されます。固定長のブロックで同じ演算を繰り返す際の負荷を減らします。初回やブロック長の変更時には準備に時間がかかります。最高品質や従来のデバイス構成では、グラフを準備できない段階は通常の CUDA で処理します。対応する FP32 モデルでインデックス検索を使わない場合は、特徴量を GPU 内でデコーダーに渡します。モデルファイルは変更しません。

### RVC の品質と速度

対応する Client と Server の組み合わせでは、CPU、OpenVINO GPU、NPU、ROCm にも次の 5 段階の履歴上限が適用されます。デバイスを選んでから品質を指定してください。詳細設定で各段の精度を変更できます。演算精度は機器によって異なり、同じ品質設定でも速度と出力が一致するとは限りません。NPU と ROCm は専用モード限定の試験機能で、実機では未確認です。

#### TensorRT-RTX と CUDA の選び方

「推論設定」でランタイムを「自動」にすると、対応する RTX と標準の RVC v2 PTH では TensorRT-RTX を優先します。準備できない場合は PyTorch CUDA を使います。ランタイムを明示した場合は、その環境を準備できるか確認してください。

普段は **高品質 E** から。ゲームの負荷が高ければ D、さらに余裕が欲しければ F を試してみてください。表の中央は従来の CUDA 用プロファイル名です。右は Hybrid 1.19.0 の TensorRT-RTX で標準 ContentVec、200 ms ブロック、追加推論 3 秒を選んだ例です。

| 表示 | CUDA の `--profile` | 復号履歴の上限 | 処理の違い |
| --- | --- | ---: | --- |
| 最高品質 A | `cuda-all` | 9.96 秒 | 630 ms の音高窓。安定した高音を細かく追い、周期に合わせた接続を試す |
| 高品質 E（標準） | `cuda-all-e` | 2.96 秒 | 内容の 165 位置を保ち、音高窓を 310 ms に絞る |
| バランス D | `cuda-all-d` | 1.6 秒 | 内容抽出の最終層で末尾 91 位置のクエリを計算 |
| 高速 F | `cuda-all-f` | 0.8 秒 | 第 7・10・12 層で 128 → 88 → 51 位置まで絞る |
| 最速 G | `cuda-all-g` | 0.4 秒 | 同じ 3 層で 96 → 56 → 31 位置まで絞り、波形合成も短縮 |

復号に使う履歴は追加推論時間から 40 ms を引いた長さと各上限のうち短い方です。初期値の 3 秒では A と E はともに最大 2.96 秒です。追加 10 秒の E では内容抽出の最後の 3 層も段階的に短縮します。ランタイムやモデルによって使える最適化は異なります。

[声に合わせて選ぶ](hybrid.md#presets) · [計算量と音質](development/hybrid-optimizations.md) · [図を動かしてみる](https://yomihime.github.io/rvc-sound-lab/#presets)

### GPU の選択と詳細設定

Hybrid 1.5.0 以降では「CUDA」を選び、サーバー側の GPU を番号と名前で確認してから品質を選びます。「CPU」では OpenVINO、コンパクト、ONNX Runtime のうち、導入済みの構成を選べます。Intel NPU は 1.14 以降の専用モードで試験提供しています。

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

表の CUDA は従来の ORT 構成です。1.16 以降の全段 CUDA は同じプロファイル名で PyTorch も使用できます。CPU の標準構成は PyTorch を必要としません。CPU 版には ONNX Runtime（ORT）が含まれます。CUDA の項目を使用する場合は [CUDA を含む構成](windows-setup.md#hybrid-のオフライン導入) を導入します。ONNX Runtime CUDA を単独で導入するときは、対応する CUDA と cuDNN を別途用意してください。DLL の場所は `HYBRID_CUDA_DLL_DIR` で指定できます。CUDA を選択しても一部の演算は CPU で動作します。

メモリ使用量を抑えたい場合は、クライアントで `cpu-compact` を選んでください。CPU の処理時間が増える場合があるので、最初は 200 ms で RTF を確認してください。

CPU だけで変換する場合、ネイティブクライアントは音声出力の開始時に 100 ms の余裕を取ります。原音直通と原音モニターは 20 ms のままです。モデルを切り替えると、直前の OpenVINO CPU デコーダーを 1 件だけ最大 30 秒保持します。同じブロック長で直前のモデルに戻るときは再コンパイルを省けます。音声履歴は引き継ぎません。

<a id="experimental-devices"></a>
### 試験提供のデバイス

Intel NPU と AMD ROCm は検証機がないため、実機での動作を確認できていません。どちらも初期状態ではオフです。専用モードで試してください。

- **ROCm**（実験的） Windows では Hybrid 専用の環境に [AMD 版 PyTorch](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/install/installryz/windows/install-pytorch.html) を手動で導入します。Server で ROCm を許可して再起動し、Client で選びます。標準の特徴抽出と音高推定、元の RVC v2 PTH による復号が対象です。ONNX のみの音声モデルを ROCm で復号するには MIGraphX が必要です。専用セッション限定で、AMD 実機では未検証です。 埋め込みモデルを変更する場合は特徴抽出を CPU などに切り替えてください。
- **フィードバック** は任意です。[Issues](https://github.com/yomihime/voice-changer/issues) で OS、デバイス名、ドライバー、Hybrid のバージョン、選んだ処理、変換の成否と RTF をお知らせください。音声・モデル・個人情報や認証情報を含むログは添付しないでください。

**Intel NPU** の開発用の `npu-vec`、`npu-f0`、`npu-decoder` は対象の 1 段だけ、`npu` は 3 段を NPU に指定します。既定では指定先が使えないと起動に失敗します。開発用スクリプトで `--fallback-cpu` を明示した場合だけ、初期化失敗時に全段を OpenVINO CPU で再構築します。実行中のエラーで原音に切り替えることはありません。

## ソースからの単独起動

開発時は Python 3.12 x64 と uv を用意し、リポジトリ直下から `scripts\launchers\StartHybrid.bat --setup` で専用環境を準備します。ORT CPU も使用する場合は `--setup-compact` を指定します。`scripts\launchers\StartHybrid.bat --check` で確認し、`scripts\launchers\StartHybrid.bat --slot 1 --profile cpu` で起動できます。こちらの既定パスは `server/model_dir/` と `server/pretrain/` です。管理画面とは保存場所が異なります。

## WAV ファイルの変換

モノラル 48 kHz の整数 PCM（16 / 24 / 32 bit）から、同じサンプル数の 16 bit WAV を作成します。出力先には新しいファイル名を指定します。`--report` は任意です。モデルと音声のハッシュ、処理時間、音声レベルなどを含むため、共有時は内容を確認してください。

```bat
.runtime\hybrid\Scripts\python.exe -m hybrid.convert input.wav output.wav --model voice.onnx --block 200 --report timing.json
```

`onnx` を別途導入すると、対応するエクスポート形式に限り `python -m hybrid.prepare voice.onnx stream.onnx` で励振源を外部入力にしたコピーを作れます。このコピーは Hybrid 専用です。元のモデルを置き換えないでください。
