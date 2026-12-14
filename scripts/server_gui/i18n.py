"""Server GUI messages. Keep raw logs and data out of the translation catalog."""

LANGUAGES = ("简体中文", "日本語", "English")

# Chinese source -> Japanese, English. The order matches the native client.
MESSAGES = {
    "{0}，{1}": ("{0}、{1}", "{0}, {1}"),
    # Window, notices and navigation
    "关于与许可证": ("情報とライセンス", "About & licenses"),
    "确定": ("OK", "OK"),
    "关闭信息窗口": ("情報を閉じる", "Close about dialog"),
    "便携版": ("ポータブル版", "Portable"),
    "源码版": ("ソース版", "Source build"),
    "选择组件许可证": ("コンポーネントのライセンスを選択", "Select a component license"),
    "许可证正文": ("ライセンス本文", "License text"),
    "模型和权重遵循各自的许可条款。": (
        "モデルと重みにはそれぞれのライセンスが適用されます。",
        "Models and weights are subject to their respective licenses.",
    ),
    "项目许可   ·   MIT": ("プロジェクトのライセンス   ·   MIT", "Project license   ·   MIT"),
    "项目附加声明": ("追加の注意事項", "Additional notices"),
    "未找到随附文件 {0}，请检查安装目录。": (
        "{0} が見つかりません。インストール先を確認してください。",
        "Missing {0}. Check the installation folder.",
    ),
    "安装包中未找到许可文本，请查看对应组件的分发文件。": (
        "パッケージにライセンス本文がありません。コンポーネントの配布物を確認してください。",
        "No license text was found in this package. Check the component distribution.",
    ),
    "无法读取已安装包的许可信息。": (
        "インストール済みパッケージのライセンスを読み込めません。",
        "Could not read the installed package license.",
    ),
    "最小化窗口": ("最小化", "Minimize"),
    "最大化或还原窗口": ("最大化または元に戻す", "Maximize or restore"),
    "关闭窗口": ("閉じる", "Close"),
    "控制台": ("ダッシュボード", "Dashboard"),
    "运行日志": ("ログ", "Logs"),
    "环境检查": ("環境チェック", "Environment"),
    "启动设置": ("起動設定", "Settings"),
    "仅本机": ("この PC のみ", "Local only"),
    "复制本机服务地址": ("ローカルアドレスをコピー", "Copy local server address"),
    "关闭窗口后驻留系统托盘": ("閉じるとタスクトレイに常駐します", "Closing hides this window in the system tray."),
    "刷新状态": ("更新", "Refresh"),
    "●  正在检测": ("●  確認中", "●  Checking"),
    "正在连接": ("接続中", "Connecting"),
    "正在检查本机服务状态。": ("ローカルサーバーの状態を確認しています。", "Checking the local server."),
    "启动服务": ("起動", "Start server"),
    "打开 C++ 客户端": ("C++ 版を開く", "Open C++ client"),
    "网页版": ("ブラウザー版", "Web client"),
    "停止服务": ("停止", "Stop server"),
    "重启推理进程": ("推論を再起動", "Restart worker"),
    "更换端口": ("ポートを変更", "Change port"),
    "检测中": ("確認中", "Checking"),
    "Host 服务": ("Host サービス", "Host"),
    "Worker 推理": ("推論 Worker", "Worker"),
    "当前模型": ("モデル", "Model"),
    "推理设备": ("推論デバイス", "Device"),
    "系统资源": ("システムリソース", "System resources"),
    "整机占用  ·  每 2 秒采样": ("システム全体  ·  2 秒ごとに更新", "System-wide  ·  Every 2 s"),
    "整机占用  ·  {0}  ·  每 2 秒采样": (
        "システム全体  ·  {0}  ·  2 秒ごとに更新",
        "System-wide  ·  {0}  ·  Every 2 s",
    ),
    "未检测到 NVIDIA 读数": ("NVIDIA の測定値なし", "No NVIDIA data"),
    "内存": ("メモリ", "Memory"),
    "显存": ("ビデオメモリ", "VRAM"),
    "等待读数": ("測定待ち", "Waiting for data"),
    "暂无读数": ("データなし", "No data"),
    "处理器利用率": ("CPU 使用率", "CPU usage"),
    "推理统计": ("推論統計", "Inference"),
    "音频详情": ("音声の詳細", "Audio details"),
    "音频统计暂不可用": ("音声統計を取得できません", "Audio statistics unavailable"),
    "音频会话空闲": ("音声セッションは待機中です", "Audio session idle"),
    "会话占用中  ·  {0}  ·  已处理 {1} 块  ·  输入丢块 {2}": (
        "使用中  ·  {0}  ·  処理済み {1} ブロック  ·  入力欠落 {2}",
        "In use  ·  {0}  ·  {1} blocks processed  ·  {2} input drops",
    ),
    "服务端处理": ("サーバー処理", "Server time"),
    "音频往返": ("音声の往復", "Audio round trip"),
    "服务端 RTF": ("サーバー RTF", "Server RTF"),
    "链路 RTF": ("往復 RTF", "Link RTF"),
    "Host 排队": ("Host 待ち", "Host queue"),
    "Worker 排队": ("Worker 待ち", "Worker queue"),
    "主输出缓冲": ("主出力バッファ", "Output buffer"),
    "监听缓冲": ("モニターバッファ", "Monitor buffer"),
    "往返不含设备与播放缓冲延迟  ·  — 表示暂无读数": (
        "往復時間には機器と再生バッファの遅延を含みません  ·  — はデータなし",
        "Round trip excludes device and playback buffer latency  ·  — means unavailable",
    ),
    "Worker 上报  ·  不含设备与缓冲延迟": (
        "Worker の計測値  ·  デバイスとバッファの遅延を除く",
        "Worker data  ·  Excludes device and buffer latency",
    ),
    "平均耗时": ("平均時間", "Mean time"),
    "P95 耗时": ("P95 時間", "P95 time"),
    "失败次数": ("失敗回数", "Failures"),
    "已分配显存": ("割当済み VRAM", "VRAM allocated"),
    "日志摘录": ("最新ログ", "Latest log"),
    "暂无日志": ("ログなし", "No logs yet"),
    "查看日志": ("ログを表示", "View logs"),
    "打开日志目录": ("ログフォルダーを開く", "Open log folder"),
    "全部日志": ("すべて", "All logs"),
    "启动输出": ("起動ログ", "Startup"),
    "错误输出": ("エラー出力", "Errors"),
    "暂停更新": ("一時停止", "Pause"),
    "继续更新": ("再開", "Resume"),
    "最近 240 行": ("直近 240 行", "Last 240 lines"),
    "搜索日志": ("ログを検索", "Search logs"),
    "查找": ("検索", "Find"),
    "服务启动后，运行日志将显示在这里。": ("起動するとここにログが表示されます。", "Logs appear here after startup."),
    "未找到匹配": ("一致なし", "No matches"),
    "已暂停更新": ("一時停止中", "Paused"),
    "暂无启动日志。": ("起動ログはまだありません。", "No startup logs yet."),
    "本次尚无 Host 日志。": ("今回はまだ Host ログがありません。", "No Host logs for this session."),
    "暂无启动输出。": ("起動時の出力はまだありません。", "No startup output yet."),
    "暂无错误输出。": ("エラー出力はありません。", "No errors yet."),
    "离线预览  ·  示例数据": ("オフラインプレビュー  ·  サンプル", "Offline preview  ·  Sample data"),
    "预览": ("プレビュー", "Preview"),
    "离线预览，未启动服务或音频设备。": (
        "オフラインプレビューです。サーバーと音声デバイスは起動していません。",
        "Offline preview. The server and audio devices are inactive.",
    ),
    # Settings and tray
    "更改自动保存": ("変更は自動保存されます", "Changes save automatically"),
    "开启": ("オン", "On"),
    "关闭": ("オフ", "Off"),
    "不自动打开": ("開かない", "None"),
    "C++ 客户端": ("C++ 版", "C++ client"),
    "跟随系统": ("システムに従う", "System"),
    "浅色": ("ライト", "Light"),
    "深色": ("ダーク", "Dark"),
    "连接与访问": ("接続とアクセス", "Connection & access"),
    "服务端口": ("サーバーポート", "Server port"),
    "客户端使用此端口连接服务。": ("クライアントはこのポートに接続します。", "Clients connect to this port."),
    "局域网兼容模式": ("LAN 互換モード", "LAN compatibility"),
    "允许其他设备访问，仅在可信网络使用。此模式不支持 C++ 客户端。": (
        "他の端末から接続できます。信頼できるネットワークでのみ使用してください。C++ 版には対応していません。",
        "Allows other devices to connect. Use only on trusted networks. The C++ client is unavailable in this mode.",
    ),
    "跳过启动下载": ("起動時のダウンロードを省略", "Skip startup downloads"),
    "仅适用于局域网兼容模式。本机 Host 始终跳过下载。": (
        "LAN 互換モード専用です。ローカル Host は常にダウンロードを省略します。",
        "Only applies to LAN mode. The local Host always skips downloads.",
    ),
    "使用偏好": ("環境設定", "Preferences"),
    "服务就绪后": ("起動後に開く", "When ready"),
    "仅在从此处启动服务时自动打开客户端。": (
        "ここからサーバーを起動した場合のみ、クライアントを自動で開きます。",
        "Open a client automatically only when starting the server here.",
    ),
    "界面主题": ("テーマ", "Theme"),
    "立即应用到启动器。": ("ランチャーにすぐ反映します。", "Applies immediately to the launcher."),
    "界面语言": ("表示言語", "Language"),
    "仅更改启动器的显示语言。": ("ランチャーの表示言語だけを変更します。", "Only changes the launcher language."),
    "请先停止此控制台启动的服务，再修改连接和自动打开设置。": (
        "接続や自動起動の設定を変更する前に、ここから起動したサーバーを停止してください。",
        "Stop the server started here before changing connection or auto-open settings.",
    ),
    "地址已复制": ("アドレスをコピーしました", "Address copied"),
    "无法打开日志目录": ("ログフォルダーを開けません", "Could not open log folder"),
    "系统托盘不可用，关闭窗口时退出控制台。": (
        "タスクトレイを利用できないため、閉じると終了します。",
        "No system tray. Closing will quit the launcher.",
    ),
    "显示 Voice Changer Server": ("Voice Changer Server を表示", "Show Voice Changer Server"),
    "重试推理进程": ("推論を再試行", "Retry worker"),
    "打开网页版": ("ブラウザー版を開く", "Open web client"),
    "退出控制台": ("ランチャーを終了", "Quit launcher"),
    "请稍候": ("お待ちください", "Please wait"),
    "当前操作尚未完成，请完成后再退出控制台。": (
        "処理が終わってからランチャーを終了してください。",
        "Wait for the current operation to finish before quitting.",
    ),
    "退出 Voice Changer Server": ("Voice Changer Server を終了", "Quit Voice Changer Server"),
    "退出时将停止由此控制台启动的服务。确定退出？": (
        "ここから起動したサーバーも停止します。終了しますか？",
        "Quitting will stop the server started here. Quit now?",
    ),
    "停止服务并退出": ("停止して終了", "Stop and quit"),
    "取消": ("キャンセル", "Cancel"),
    "无法保存设置": ("設定を保存できません", "Could not save settings"),
    # Server and worker state
    "局域网兼容": ("LAN 互換", "LAN mode"),
    "服务已就绪": ("サーバー準備完了", "Server ready"),
    "●  在线": ("●  オンライン", "●  Online"),
    "打开客户端，选择音频设备即可开始变声。": (
        "クライアントを開き、音声デバイスを選択してください。",
        "Open a client and choose audio devices to start.",
    ),
    "由控制台管理": ("ここで管理中", "Managed here"),
    "操作未完成": ("操作に失敗しました", "Operation failed"),
    "●  需要检查": ("●  要確認", "●  Check required"),
    "本机 Host": ("ローカル Host", "Local Host"),
    "兼容模式": ("互換モード", "Compatibility"),
    "在线": ("オンライン", "Online"),
    "运行中": ("稼働中", "Running"),
    "启动中": ("起動中", "Starting"),
    "停止中": ("停止中", "Stopping"),
    "未安装": ("未インストール", "Not installed"),
    "已停止": ("停止済み", "Stopped"),
    "异常退出": ("異常終了", "Crashed"),
    "启动失败": ("起動失敗", "Start failed"),
    "未知": ("不明", "Unknown"),
    "兼容服务": ("互換サーバー", "Compatible server"),
    "直接连接": ("直接接続", "Direct"),
    "准备中": ("準備中", "Preparing"),
    "等待 Host": ("Host 待ち", "Waiting for Host"),
    "未启动": ("未起動", "Not started"),
    "无法识别": ("識別不能", "Unrecognized"),
    "{0}    退出码 {1}": ("{0}    終了コード {1}", "{0}    Exit code {1}"),
    "外部进程": ("外部プロセス", "External process"),
    "槽位 {0} · 已加载": ("スロット {0} · 読込済み", "Slot {0} · Loaded"),
    "模型已加载": ("読込済み", "Loaded"),
    "正在同步": ("同期中", "Syncing"),
    "等待选择模型": ("モデルを選択", "Select a model"),
    "等待服务": ("起動待ち", "Waiting"),
    "未报告": ("未報告", "Not reported"),
    "服务已连接": ("接続済み", "Server connected"),
    "推理进程正在运行，模型信息暂不可用。": (
        "推論プロセスは稼働中です。モデル情報を取得できません。",
        "Worker running. Model details are temporarily unavailable.",
    ),
    "请打开客户端选择模型。": ("クライアントでモデルを選択してください。", "Open a client to select a model."),
    "局域网兼容服务已就绪。请仅在可信网络使用。": (
        "LAN 互換サーバーの準備ができました。信頼できるネットワークでのみ使用してください。",
        "LAN server ready. Use only on trusted networks.",
    ),
    "已连接外部服务。请在原启动器中停止服务。": (
        "外部サーバーに接続しました。停止は起動元で行ってください。",
        "Connected to an external server. Stop it from its original launcher.",
    ),
    "推理服务不可用": ("推論を利用できません", "Worker unavailable"),
    "●  需处理": ("●  要対応", "●  Action needed"),
    "请检查 server/worker.json 的格式。": (
        "server/worker.json の形式を確認してください。",
        "Check the format of server/worker.json.",
    ),
    "缺少 server/vcc_worker.py，请检查安装文件。": (
        "server/vcc_worker.py がありません。インストール内容を確認してください。",
        "Missing server/vcc_worker.py. Check the installation.",
    ),
    "无法创建进程，请检查 Python 环境与依赖。": (
        "プロセスを起動できません。Python 環境と依存関係を確認してください。",
        "Could not start the process. Check Python and its dependencies.",
    ),
    "初始化失败，请检查依赖、权重和 Host 日志。": (
        "初期化に失敗しました。依存関係、重み、Host ログを確認してください。",
        "Initialization failed. Check dependencies, weights and Host logs.",
    ),
    "通信版本不匹配，请核对服务文件。": (
        "通信バージョンが一致しません。サーバーファイルを確認してください。",
        "Protocol versions differ. Check the server files.",
    ),
    "初始化超时，请检查 Host 日志。": (
        "初期化がタイムアウトしました。Host ログを確認してください。",
        "Initialization timed out. Check the Host logs.",
    ),
    "推理进程意外退出，请查看 Host 日志。": (
        "推論プロセスが異常終了しました。Host ログを確認してください。",
        "Worker exited unexpectedly. Check the Host logs.",
    ),
    "Host 仍在线，请检查推理服务文件和日志。": (
        "Host は稼働中です。推論サービスのファイルとログを確認してください。",
        "Host is online. Check the worker files and logs.",
    ),
    "外部 Host 仍在线，请在原启动器中恢复推理进程。": (
        "外部 Host は稼働中です。起動元で推論プロセスを復旧してください。",
        "External Host online. Recover the worker in its original launcher.",
    ),
    "正在停止推理进程": ("推論を停止中", "Stopping worker"),
    "●  停止中": ("●  停止中", "●  Stopping"),
    "请稍候，Host 仍可用于查看状态。": (
        "お待ちください。Host で状態を確認できます。",
        "Please wait. Host status is still available.",
    ),
    "正在启动服务": ("起動しています", "Starting server"),
    "●  启动中": ("●  起動中", "●  Starting"),
    "正在等待服务就绪，首次启动可能需要准备依赖资源。": (
        "起動を待っています。初回は依存ファイルの準備に時間がかかる場合があります。",
        "Waiting for the server. First startup may need to prepare dependencies.",
    ),
    "启动变声服务": ("変声サーバーを起動", "Start voice server"),
    "服务已退出 · 代码 {0}": ("サーバー終了 · コード {0}", "Server exited · Code {0}"),
    "●  已退出": ("●  終了", "●  Exited"),
    "●  待机": ("●  待機中", "●  Idle"),
    "服务异常退出，请查看运行日志后重新启动。": (
        "サーバーが異常終了しました。ログを確認してから再起動してください。",
        "Server exited unexpectedly. Check the logs before restarting.",
    ),
    "启动本地服务，然后打开客户端开始使用。": (
        "ローカルサーバーを起動してからクライアントを開いてください。",
        "Start the local server, then open a client.",
    ),
    "连接需要检查": ("接続を確認してください", "Check connection"),
    "●  无法连接": ("●  接続不可", "●  Unreachable"),
    "端口 {0} 已占用或无响应，请在启动设置中更换端口。": (
        "ポート {0} は使用中か応答がありません。起動設定で変更してください。",
        "Port {0} is busy or unresponsive. Change it in Settings.",
    ),
    "正在启动…": ("起動中…", "Starting…"),
    "正在停止…": ("停止中…", "Stopping…"),
    "正在准备运行环境，请稍候。": ("実行環境を準備しています。しばらくお待ちください。", "Preparing the runtime. Please wait."),
    "正在停止服务": ("サーバーを停止中", "Stopping server"),
    "正在等待服务退出并释放资源。": (
        "サーバーの終了とリソースの解放を待っています。",
        "Waiting for the server to exit and release resources.",
    ),
    # Runtime errors
    "端口必须介于 1 和 65535 之间。": ("ポートは 1～65535 で指定してください。", "Port must be between 1 and 65535."),
    "缺少启动器依赖 psutil，请重新安装 Windows GUI 依赖。": (
        "psutil がありません。Windows GUI の依存パッケージを再インストールしてください。",
        "Missing psutil. Reinstall the Windows GUI dependencies.",
    ),
    "服务进程未能完全停止，请检查日志并重试。": (
        "一部のプロセスが停止しませんでした。ログを確認して再試行してください。",
        "Some server processes did not stop. Check the logs and retry.",
    ),
    "部分服务进程无法恢复运行：{0}": (
        "一部のプロセスを再開できませんでした。{0}",
        "Could not resume some server processes. {0}",
    ),
    "当前控制台已经启动了服务，请先停止它。": (
        "ここから起動したサーバーを先に停止してください。",
        "Stop the server already started here first.",
    ),
    "端口 {0} 已被占用或没有响应，请更换端口。": (
        "ポート {0} は使用中か応答がありません。別のポートを選んでください。",
        "Port {0} is busy or unresponsive. Choose another port.",
    ),
    "服务启动后立即退出，代码 {0}。": (
        "起動直後にサーバーが終了しました。終了コード {0}。",
        "Server exited immediately after startup with code {0}.",
    ),
    "已请求停止，正在等待安装或服务退出，请稍后查看日志。": (
        "停止を要求しました。インストールまたはサービスの終了を待っています。後でログを確認してください。",
        "Stop requested. Waiting for setup or the server to exit. Check logs later.",
    ),
    "只能恢复本启动器管理的推理进程。": (
        "ここで管理している推論プロセスのみ復旧できます。",
        "Only workers managed here can be recovered.",
    ),
    "服务状态已变化，请刷新后重试。": (
        "サーバーの状態が変わりました。更新して再試行してください。",
        "Server state changed. Refresh and try again.",
    ),
    "Host 未接受启动请求（HTTP {0}），请刷新状态。": (
        "Host が起動要求を拒否しました（HTTP {0}）。状態を更新してください。",
        "Host rejected the start request (HTTP {0}). Refresh the status.",
    ),
    "找不到 C++ 客户端。请先运行 client\\frontend\\native\\Build.bat，或将 VoiceChangerNative.exe 放在启动器旁。": (
        "C++ 版が見つかりません。client\\frontend\\native\\Build.bat を実行するか、VoiceChangerNative.exe をランチャーと同じ場所に置いてください。",
        "C++ client not found. Run client\\frontend\\native\\Build.bat or put VoiceChangerNative.exe next to the launcher.",
    ),
    "已启动 C++ 客户端，请查看任务栏或系统托盘。": (
        "C++ 版は起動済みです。タスクバーまたはタスクトレイを確認してください。",
        "C++ client already running. Check the taskbar or system tray.",
    ),
    "C++ 客户端需要已就绪的本机 Host。": (
        "C++ 版には起動済みのローカル Host が必要です。",
        "The C++ client requires a ready local Host.",
    ),
    "Voice Changer Server 尚未就绪，无法打开客户端。": (
        "Voice Changer Server の準備ができていないため、クライアントを開けません。",
        "Voice Changer Server is not ready. Cannot open the client.",
    ),
    "无法打开浏览器；请手动访问 {0}": (
        "ブラウザーを開けません。{0} を開いてください。",
        "Could not open the browser. Open {0} manually.",
    ),
    # Environment and diagnostics
    "重新扫描": ("再スキャン", "Rescan"),
    "正在读取本机环境…": ("環境を読み込み中…", "Reading local environment…"),
    "推理验证与修复": ("推論環境の検証と修復", "Verify and repair"),
    "验证 CUDA 和 ONNX": ("CUDA と ONNX を検証", "Verify CUDA and ONNX"),
    "修复依赖…": ("依存関係を修復…", "Repair dependencies…"),
    "验证结果将显示在这里。检查使用合成数据，不读取用户模型或音频。": (
        "検証結果をここに表示します。合成データを使用し、ユーザーのモデルや音声は読み込みません。",
        "Results appear here. Checks use synthetic data and do not read your models or audio.",
    ),
    "●  正常": ("●  正常", "●  OK"),
    "●  注意": ("●  注意", "●  Check"),
    "本机扫描完成  ·  {0} 项检查，{1} 项需要留意。可选项不影响其他引擎。": (
        "スキャン完了  ·  {0} 件中 {1} 件に注意が必要です。任意項目は他のエンジンに影響しません。",
        "Scan complete  ·  Checks {0}, warnings {1}. Optional items do not affect other engines.",
    ),
    "正在核对依赖版本与本地文件…": ("依存関係とローカルファイルを確認中…", "Checking dependencies and local files…"),
    "修复当前项目的 Python 依赖？": (
        "このプロジェクトの Python 依存関係を修復しますか？",
        "Repair Python dependencies for this project?",
    ),
    "将联网安装缺失的依赖，并把不匹配的版本调整到锁文件指定的版本，随后执行 CUDA 验证。下载可能达到数 GB。请先关闭其他使用此环境的程序。不会下载模型、权重或驱动。": (
        "ネット接続で不足分をインストールし、異なるバージョンをロックファイルの指定に合わせてから CUDA を検証します。数 GB をダウンロードする場合があります。この環境を使う他のプログラムを先に閉じてください。モデル、重み、ドライバーはダウンロードしません。",
        "This will install missing dependencies online, match versions to the lockfile and verify CUDA. Downloads may total several GB. First close other programs using this environment. No models, weights or drivers will be downloaded.",
    ),
    "开始修复": ("修復を開始", "Start repair"),
    "正在修复依赖，随后将执行验证…": ("依存関係を修復後、検証します…", "Repairing dependencies, then verifying…"),
    "正在验证推理环境，请稍候…": ("推論環境を検証しています…", "Verifying the inference environment…"),
    "依赖修复与验证": ("依存関係の修復と検証", "Repair and verification"),
    "推理验证": ("推論検証", "Inference check"),
    "通过": ("成功", "passed"),
    "失败，请查看输出": ("失敗。出力を確認してください", "failed. Check the output."),
    "{0}{1}": ("{0}  ·  {1}", "{0} {1}"),
    "扫描失败  ·  {0}": ("スキャン失敗  ·  {0}", "Scan failed  ·  {0}"),
    "资源采样暂不可用": ("使用率を取得できません", "Resource readings temporarily unavailable"),
    "正在执行，请等待任务结束。": ("処理が完了するまでお待ちください。", "Wait for the current task to finish."),
    "请先停止服务并确保端口空闲，再执行验证或修复。": (
        "検証や修復の前にサーバーを停止し、ポートが空いていることを確認してください。",
        "Stop the server and free the port before verification or repair.",
    ),
    "验证会短暂使用显卡。修复仅处理 Python 依赖，需联网。": (
        "検証では一時的に GPU を使います。修復にはネット接続が必要で、Python 依存関係のみが対象です。",
        "Verification briefly uses the GPU. Repair requires internet access and only changes Python dependencies.",
    ),
    "验证会短暂使用显卡。修复仅限带 uv 的源码环境，便携版请重新解压完整包。": (
        "検証では一時的に GPU を使います。修復は uv があるソース版専用です。ポータブル版はパッケージ全体を再展開してください。",
        "Verification briefly uses the GPU. Repair requires a source install with uv. For portable builds, extract the full package again.",
    ),
    "{0}  ·  需要 3.12": ("{0}  ·  3.12 が必要です", "{0}  ·  Requires 3.12"),
    "推理依赖": ("推論の依存関係", "Inference packages"),
    "界面依赖": ("GUI の依存関係", "GUI packages"),
    "缺少 {0}，请还原安装文件。": (
        "{0} がありません。ファイルを復元してください。",
        "Missing {0}. Restore the installation files.",
    ),
    "缺少 {0}": ("{0} なし", "Missing {0}"),
    "未找到固定版本": ("固定バージョンなし", "No pinned versions found"),
    "{0} 个固定版本一致": ("固定バージョン {0} 件が一致", "Matching pins · {0}"),
    "{0} 项不符  ·  {1}": ("不一致 {0} 件  ·  {1}", "Mismatches {0}  ·  {1}"),
    "Worker 入口": ("Worker 起動ファイル", "Worker entry"),
    "已找到清单与入口": ("マニフェストと起動ファイルあり", "Manifest and entry point found"),
    "请还原 worker.json 与 vcc_worker.py": (
        "worker.json と vcc_worker.py を復元してください",
        "Restore worker.json and vcc_worker.py",
    ),
    "Legacy 权重": ("Legacy の重み", "Legacy weights"),
    "已找到 hubert_base.pt": ("hubert_base.pt あり", "Found hubert_base.pt"),
    "缺少 hubert_base.pt": ("hubert_base.pt なし", "Missing hubert_base.pt"),
    "已找到 RMVPE": ("RMVPE あり", "Found RMVPE"),
    "缺少 rmvpe.pt": ("rmvpe.pt なし", "Missing rmvpe.pt"),
    "Official 权重": ("Official の重み", "Official weights"),
    "已找到 HuBERT 文件": ("HuBERT ファイルあり", "HuBERT files found"),
    "可选  ·  缺少完整的 rvc-upstream-hubert-base": (
        "任意  ·  rvc-upstream-hubert-base が不足しています",
        "Optional  ·  Missing or incomplete rvc-upstream-hubert-base",
    ),
    "已找到可执行文件": ("実行ファイルあり", "Executable found"),
    "可选  ·  请单独构建，或使用网页版": (
        "任意  ·  別途ビルドするかブラウザー版を使用してください",
        "Optional  ·  Build separately or use the web client",
    ),
    "端口仍在使用。请先停止服务，再执行验证或修复。": (
        "ポートは使用中です。検証や修復の前にサーバーを停止してください。",
        "Port still in use. Stop the server before verification or repair.",
    ),
    "仅支持带 uv 的源码虚拟环境。便携版请重新解压完整服务包。": (
        "uv があるソース版の仮想環境専用です。ポータブル版はサーバーパッケージ全体を再展開してください。",
        "Requires a source virtual environment with uv. For portable builds, extract the full server package again.",
    ),
}


class Message(str):
    """Keep the Chinese runtime string contract, with arguments for later UI rendering."""

    def __new__(cls, source, *args):
        obj = super().__new__(cls, source.format(*args) if args else source)
        obj.source = source
        obj.args = args
        return obj


def translate(text, language):
    if not language:
        return str(text)
    template = text.source if isinstance(text, Message) else text
    translations = MESSAGES.get(template)
    result = translations[language - 1] if translations else template
    if isinstance(text, Message) and text.args:
        # Only explicit submessages are localized. Keep filenames, device names, etc. intact.
        return result.format(*(translate(arg, language) if isinstance(arg, Message) else arg for arg in text.args))
    return result
