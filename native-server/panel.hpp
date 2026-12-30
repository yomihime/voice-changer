#pragma once
#include "view.hpp"
#include "popup.hpp"
#include "desktop.hpp"
#include "product.hpp"
#include "resource.h"
#include <commctrl.h>

namespace vc {
enum Action {
    Panel=1, Components, Logs, Settings, About, Lan, Sharing, Policy, Storage,
    Toggle=10, Retry, WorkerStop, Restart, Refresh, Folder, GoComponents,
    PythonFile, PythonDownload, PythonLocal, Install, Rollback, SelectEngine,
    RemoveEngine, Import, Export, Fetch, Uv, Weight, Network, Save, Language,
    Theme, CloseMode, Mode, PythonSource, UvSource, IndexSource, ShowHostLog,
    ShowActions, ProjectLicense, Notices, Cancel, Repair, Hide, Quit, Restore,
    OpenClient, ManageApps, CheckUpdates, GetEngine, GoPolicy,
    MinimizeWindow, MaximizeWindow, ClosePanel, LanMode, LanIp, DeviceAccess,
    LanSecurity, LanHttps, LanPairing, WanMode, TlsCert, TlsKey, TlsAuto,
    SaveLan, RevertLan, CopyAddress, CopyPair, RotatePair, DisconnectLan, GoLan, Certificate,
    QuickLanguage, SharedLimit, SharedLan, SharedStop, SharedLast=SharedStop+4,
    VecCpu, VecCuda, PitchCpu, PitchCuda, DecoderCpu, DecoderCuda, VecOv, PitchOv, DecoderOv, AllowNpu, AllowRocm,
    PermitTorch, PermitOrt, PermitOv, WarmCpu, WarmCuda, WarmAll, CudaGraph, PitchBatch,
    CpuPage, CpuFamily, CpuThreads, CpuHistory, CpuReset,
    CachePage, CacheDisk, CacheFast, CacheRam, CachePredict, CacheOff, CacheAuto, CacheKeep, CacheSize, CacheTime,
    WarmPicker, WarmPrev, WarmNext, WarmClear, WarmFirst, WarmLast=WarmFirst+5, ShareLoad,
    AccentChoice, AccentLast=AccentChoice+accentCount-1,
    Overview, CopyReport, ProjectHome, ClientHome, HybridHome, UserGuide, ReportIssue, Converter,
    ScanStorage, CleanSafe, CleanDownloads, CleanUnused, CleanGpu, RetrySetup, GoPanel, GetWeights
};
enum class CloseAction { Ask, Tray, Exit };
inline const Args languages{L"简体中文",L"日本語",L"English"};
const wchar_t zipFilter[] = L"ZIP\0*.zip\0\0";
const wchar_t title[] = L"Voice Changer Server";
constexpr UINT trayMessage = WM_APP + 3;
inline Text summary(const Json& record) {
    if (record.is_null() || record.is_discarded()) return L"";
    return wide(record.dump(2, ' ', false, Json::error_handler_t::replace));
}
inline Text engineLabel(const Text& id) {
    if (id==L"rvc-hybrid") return L"Hybrid";
    if (id==L"rvc-official") return L"RVC Official";
    if (id==L"vcc") return L"VCC";
    return id;
}
inline Text engineTitle(const Json& engine) {
    const auto id=field(engine,"engine_id",field(engine,"engine",L"vcc"));
    const auto version=field(engine,"version");
    const auto name=product::engineName(utf8(id),utf8(version));
    return (name.empty()?id:wide(name))+L"  "+version;
}
inline Text rows(const Json& values) {
    Text result;
    if (values.is_array()) for (auto& v : values) {
        if (!result.empty()) result += L"   ·   ";
        if (v.is_string()) result += wide(v.get<std::string>());
        else result += engineTitle(v);
    }
    return result;
}
// The Windows ONNX Runtime can write UTF-16LE warnings into the UTF-8 host
// stream. A single embedded NUL would hide every subsequent line in the edit.
inline Text logText(const std::string& bytes) {
    Text decoded;
    size_t start = 0;
    for (size_t i = 0; i + 5 < bytes.size();) {
        if (!bytes[i] || bytes[i+1] || bytes[i+3] || bytes[i+5]) {
            ++i;
            continue;
        }
        decoded += wide(bytes.substr(start, i - start));
        while (i + 1 < bytes.size()) {
            auto c = wchar_t((unsigned char)bytes[i] | ((unsigned char)bytes[i+1] << 8));
            i += 2;
            decoded += c;
            if (c == L'\n') break;
        }
        start = i;
    }
    decoded += wide(bytes.substr(start));
    Text text;
    text.reserve(decoded.size());
    for (size_t i = 0; i < decoded.size(); ++i) {
        auto c = decoded[i];
        if (!c) continue;
        if (c == L'\x1b' && decoded[i+1] == L'[') {
            auto end = decoded.find_first_not_of(L"0123456789;", i + 2);
            if (end != Text::npos && decoded[end] == L'm') {
                i = end;
                continue;
            }
        }
        if (c == L'\n' && (text.empty() || text.back() != L'\r')) text += L'\r';
        text += c;
    }
    return text;
}
inline Text tail(const fs::path& path, bool hostLog = false) {
    std::ifstream file(path, std::ios::binary);
    if (!file) return {};
    file.seekg(0, std::ios::end);
    if (file.tellg() > 128 * 1024) file.seekg(-128 * 1024, std::ios::end);
    else file.seekg(0);
    std::string bytes((std::istreambuf_iterator<char>(file)), {});
    if (hostLog) return logText(bytes);
    Text text;
    for (auto c : wide(bytes)) {
        if (c == L'\n' && !text.empty() && text.back() != L'\r') text += L'\r';
        text += c;
    }
    return text;
}
struct App {
    Launcher cli;
    desktop::App desktopApp{false};
    desktop::CenterLaunch centerLaunch;
    int opening=0;
    desktop::Peer client=desktop::Peer::Missing;
    ULONGLONG nextProbe=0;
    fs::path bin, prefs, work;
    HWND win{}, portBox{}, proxyBox{}, wanBox{}, memo{};
    HBRUSH brush{};
    HFONT face{};
    HICON smallIcon{}, largeIcon{};
    int languageChoice = desktop::systemLanguage, language = desktop::displayLanguage(languageChoice);
    int dpi = 96, page = Panel, theme = 0, port = 18888;
    CloseAction closeAction=CloseAction::Ask;
    bool registered = false, test = false, dark = false, readHostLog = false, menuOpen=false;
    ULONGLONG retryTray=0;
    std::function<BOOL(DWORD,NOTIFYICONDATAW*)> notify=Shell_NotifyIconW;
    bool events = false, ready = false, failed = false, closing = false;
    bool hostReady = false;
    bool cancelable = false, repairing = false;
    int aboutTab=Overview;
    product::Release release;
    Text productEngine(bool report=false) const {
        auto& list=get(state,"engines");
        const auto& row=online() && list.is_array() && !list.empty()?list.front():component();
        if (get(row,"installed")==false) return L"—";
        auto rawVersion=utf8(field(row,"version"));
        auto name=product::engineName(utf8(field(row,"engine_id",field(row,"engine"))),rawVersion);
        auto v=report?product::reportVersion(rawVersion):product::version(rawVersion);
        return name.empty()?L"—":wide(name+(v.empty()?"":"  "+v));
    }
    Text deviceName() const {
        return online()?wide(product::device(utf8(field(get(state,"model"),"device")))):L"—";
    }
    // Only remember which setup UI to reopen. Never replay an old plan or confirmation.
    int retrySetup=0;
    const wchar_t* setupFailure() const {
        switch (retrySetup) {
        case PythonDownload: case PythonLocal: case PythonFile: return L"python";
        case Refresh: return L"check";
        case Uv: return L"uv";
        case Install: return L"engine-zip";
        case Fetch: return L"dependencies";
        case Converter: return L"converter";
        case Weight: case GetWeights: return L"weights";
        default: return L"none";
        }
    }
    Text diagnostics() const {
        const auto python=ready?product::reportVersion(utf8(runtime)):std::string{};
        const auto app=product::reportVersion(release.version);
        const auto& missing=get(doctor,"missing_resources");
        auto flag=[&](const char* key) {
            auto& value=get(doctor,key);
            return !ready || !value.is_boolean()?L"unknown":value==true?L"ready":L"missing";
        };
        const auto& worker=get(get(state,"worker"),"state");
        auto mode=ready?field(component(),"runtime_mode"):Text{};
        if (mode!=L"bundled" && mode!=L"wheels" && mode!=L"prebuilt") mode=L"unknown";
        return L"Voice Changer Server "+(app.empty()?L"dev":wide(app))+
            L"\r\nWindows x64 / Win32\r\nPython: "+(python.empty()?L"—":wide(python))+
            L"\r\nuv: "+flag("uv_ready")+L" / PTH export: "+flag("pth_export")+
            L"\r\nLocal setup: "+(!ready?L"unchecked":!hostReady?L"failed":
                field(component(),"version").empty()?L"no engine":L"quick check OK")+
            L"\r\nMissing weights: "+(ready && missing.is_array()?std::to_wstring(missing.size()):L"unknown")+
            L"\r\nSetup failure: "+setupFailure()+
            L"\r\nHost API v1 / "+(!online()?L"offline":get(state,"lan").is_object()?L"LAN":L"local")+
            L"\r\nWorker: "+(!online()?L"offline":worker=="ready"?L"ready":worker=="failed"?L"failed":
                worker=="stopped"?L"stopped":worker=="starting"?L"starting":worker=="absent"?L"absent":L"unknown")+
            L"\r\nEngine: "+(ready || online()?productEngine(true):L"—")+
            L"\r\nLocal dependencies: "+mode+
            L"\r\nLocal runtime: "+(ready && isHybrid() && !variantName(hybridVariant()).empty()?hybridVariant():L"—")+
            L"\r\nDevice: "+deviceName();
    }
    Text runtime, message, log, progress, stateKey, lastView;
    bool checking=false;
    ULONGLONG progressStart=0;
    // Only animate the two small decorative strips. Host polling stays on timer 1.
    static constexpr UINT_PTR motionTimer=32;
    bool animate=false, ticking=false;
    int markerFrom=-1, markerTo=-1;
    ULONGLONG markerTime=0;
    RECT waitingStrip{};
    int markerAt(ULONGLONG now) const {
        if(!animate || now-markerTime>=230)return markerTo;
        double t=1.-double(now-markerTime)/230.;
        return int(std::lround(markerTo+(markerFrom-markerTo)*t*t*t));
    }
    void indicator(Surface s) const;
    void track(Surface s) const;
    void scheduleMotion();
    void motionFrame();
    Text startupStage() const {
        if (checking && busy()) return tr(L"检查运行环境",L"環境を確認中",L"Checking components");
        const auto& step=get(get(state,"worker"),"preparation");
        if (host.owns(state) && step.is_object()) {
            auto phase=field(step,"phase"), stage=field(step,"stage");
            Text label=phase==L"compile"?tr(L"编译计算图",L"グラフをコンパイル中",L"Compiling graph"):
                phase==L"transfer"?tr(L"载入设备",L"デバイスに転送中",L"Transferring weights"):
                phase==L"convert"?tr(L"转换模型",L"モデルを変換中",L"Converting model"):
                phase==L"cache"?tr(L"读取编译缓存",L"キャッシュを読込中",L"Reading cache"):
                phase==L"predict" || phase==L"warm"?tr(L"预热模型",L"モデルの準備中",L"Warming up"):
                phase==L"runtime"?tr(L"准备运行环境",L"実行環境を準備中",L"Preparing runtime"):
                tr(L"加载模型",L"モデルを読込中",L"Loading model");
            if (!stage.empty()) label+=stage==L"vec"?L"  ·  HuBERT":stage==L"f0"?L"  ·  RMVPE":L"  ·  RVC";
            if (get(step,"total")>0) label+=L"   "+field(step,"done")+L"/"+field(step,"total");
            if (phase==L"compile") label+=L"  ·  ~10–30 s";
            return label;
        }
        if (host.alive() && host.input.h && !online())
            return tr(L"正在启动服务",L"サービスを起動中",L"Starting server");
        if (host.owns(state) && field(get(state,"worker"),"state")==L"starting")
            return tr(L"正在加载推理引擎",L"エンジンを読込中",L"Loading engine");
        return {};
    }
    Json state, doctor, engines, packages, net, scratch, storage;
    static Text amount(const Json& size) {
        if (!size.is_number()) return L"—";
        double mib=size.get<double>()/1048576.0;
        wchar_t value[48]{};
        if (mib>0 && mib<0.1) return L"< 0.1 MiB";
        if (mib>=1024) swprintf_s(value,L"%.2f GiB",mib/1024);
        else swprintf_s(value,L"%.1f MiB",mib);
        return value;
    }
    Json lan;
    Text lanIp;
    HybridLaunch inference;
    bool cachePage=false, slotPage=false, cpuPage=false;
    int slotOffset=0;
    Json slotRows;
    bool securityPage=false, useHttps=true, requirePair=true, wan=false;
    Text tlsCert,tlsKey;
    Json savedPolicy;
    bool damagedPreferences=false;
    bool remoteDevice = false, overrideActive = false;
    Host host;
    std::shared_ptr<Monitor> monitor;
    std::map<int, Button> buttons;
    std::map<int, HWND> controls;
    bool taskOpen=false;
    std::future<Json> job;
    void trackTask(int actionId, const Text& title, bool continueNext=false);
    std::function<void(Json)> completed;
    fs::path cancelFile, progressFile;
    UINT taskbar = RegisterWindowMessageW(L"TaskbarCreated");
    NOTIFYICONDATAW icon{};

    ~App() {
        if (monitor) monitor->done = true;
        if (brush) DeleteObject(brush);
        if (face) DeleteObject(face);
        if (smallIcon) DestroyIcon(smallIcon);
        if (largeIcon) DestroyIcon(largeIcon);
    }
    Text tr(const wchar_t* zh, const wchar_t* ja, const wchar_t* en) const {
        return language == 2 ? en : language == 1 ? ja : zh;
    }
    Text name(int id) const {
        switch (id) {
        case Panel: return tr(L"服务面板",L"サーバー",L"Server");
        case Components: return tr(L"组件",L"構成",L"Components");
        case Storage: return tr(L"存储管理",L"ストレージ",L"Storage");
        case ScanStorage: return tr(L"重新扫描",L"再スキャン",L"Scan again");
        case CleanSafe: return tr(L"安全清理",L"まとめて削除",L"Safe cleanup");
        case CleanDownloads: return tr(L"下载缓存",L"ダウンロード",L"Downloads");
        case CleanUnused: return tr(L"过期组件",L"未使用の構成",L"Unused versions");
        case CleanGpu: return tr(L"GPU 缓存",L"GPU キャッシュ",L"GPU cache");
        case Logs: return tr(L"日志",L"ログ",L"Logs");
        case Settings: return tr(L"设置",L"設定",L"Settings");
        case About: return tr(L"关于",L"製品情報",L"About");
        case Overview: return tr(L"产品信息",L"製品情報",L"Overview");
        case ProjectLicense: return tr(L"许可协议",L"ライセンス",L"License");
        case Notices: return tr(L"第三方组件",L"外部コンポーネント",L"Third party");
        case CopyReport: return tr(L"复制诊断信息",L"診断情報をコピー",L"Copy diagnostics");
        case UserGuide: return tr(L"使用指南",L"使い方",L"User guide");
        case ReportIssue: return tr(L"反馈问题",L"問題を報告",L"Report issue");
        case Lan: return tr(L"远程连接",L"ネットワーク",L"Network");
        case Sharing: return tr(L"共享会话",L"共有セッション",L"Sessions");
        case Policy: return tr(L"推理策略",L"推論ポリシー",L"Inference");
        case PitchBatch: return tr(L"音高微批处理",L"ピッチ一括処理",L"Pitch batching");
        case ShareLoad: return tr(L"共享负载",L"負荷を共有",L"Share load");
        case CudaGraph: return tr(L"CUDA Graph 加速",L"CUDA Graph 高速化",L"CUDA Graph acceleration");
        case SharedLimit: return tr(L"上限",L"上限",L"Limit");
        case SharedLan: return tr(L"局域网共享",L"LAN 共有",L"LAN sharing");
        case SharedStop: return tr(L"停止会话",L"セッションを停止",L"Stop session");
        case MinimizeWindow: return tr(L"最小化",L"最小化",L"Minimize");
        case MaximizeWindow: return IsZoomed(win) ? tr(L"还原",L"元に戻す",L"Restore") :
            tr(L"最大化",L"最大化",L"Maximize");
        case ClosePanel: return tr(L"关闭",L"閉じる",L"Close");
        case SaveLan: return tr(L"保存设置",L"設定を保存",L"Save settings");
        case RevertLan: return tr(L"撤销更改",L"変更を破棄",L"Discard");
        case CopyAddress: return tr(L"复制地址",L"アドレスをコピー",L"Copy address");
        case Certificate: return tr(L"导出证书",L"証明書を保存",L"Export certificate");
        case CopyPair: return tr(L"复制配对码",L"ペアコードをコピー",L"Copy pairing code");
        case RotatePair: return tr(L"重新生成",L"再発行",L"Regenerate");
        case DisconnectLan: return tr(L"断开连接",L"接続を解除",L"Disconnect");
        case OpenClient:
            if(client==desktop::Peer::Ready) return tr(L"打开客户端",L"クライアントを開く",L"Open client");
            if(client==desktop::Peer::Incomplete) return tr(L"修复客户端",L"クライアントを修復",L"Repair client");
            return tr(L"下载客户端",L"クライアントを取得",L"Get client");
        case ManageApps: return tr(L"应用与更新通道",L"アプリと更新チャネル",L"Apps & channels");
        case CheckUpdates: return tr(L"检查更新",L"更新を確認",L"Check for updates");
        case GetEngine: return tr(L"在线获取引擎",L"エンジンを取得",L"Get engine");
        case Save: return tr(L"保存下载设置",L"取得設定を保存",L"Save downloads");
        case Install: return tr(L"安装引擎 ZIP",L"ZIP から導入",L"Install ZIP");
        case Refresh: return tr(L"检查组件",L"構成を確認",L"Check setup");
        case Toggle: return host.alive() ? tr(L"停止服务",L"停止",L"Stop server") :
            tr(L"启动服务",L"起動",L"Start server");
        case Import: return tr(L"导入离线包",L"オフライン復元",L"Import bundle");
        case Export: return tr(L"导出离线包",L"オフライン出力",L"Export bundle");
        case Rollback: return tr(L"回退",L"元に戻す",L"Roll back");
        case SelectEngine: return tr(L"切换",L"切り替え",L"Switch");
        case RemoveEngine: return tr(L"卸载",L"削除",L"Uninstall");
        case Cancel: return tr(L"取消",L"キャンセル",L"Cancel");
        case Quit: return tr(L"退出并停止自有服务",L"自分のサーバーを停止して終了",L"Quit and stop owned server");
        case Restore: return tr(L"显示主窗口",L"メイン画面を表示",L"Show main window");
        case Hide: return tr(L"收起到托盘",L"トレイに格納",L"Hide in tray");
        case Fetch: return tr(L"安装依赖",L"依存関係を導入",L"Dependencies");
        case Folder: return tr(L"数据目录",L"データフォルダー",L"Data folder");
        case PythonFile: return tr(L"导入归档",L"アーカイブを指定",L"Import archive");
        case PythonLocal: return tr(L"选择解释器",L"Python を選択",L"Use existing");
        case PythonDownload: return tr(L"下载 Python",L"Python を取得",L"Get Python");
        case WorkerStop: return tr(L"停止",L"停止",L"Stop");
        case Retry: return tr(L"启动",L"起動",L"Start");
        case Restart: return tr(L"重启",L"再起動",L"Restart");
        case ShowActions: return tr(L"操作记录",L"操作履歴",L"Activity");
        case ShowHostLog: return tr(L"服务日志",L"サーバーログ",L"Host log");
        case Converter: return tr(L"PTH 转换器",L"PTH 変換",L"PTH converter");
        case Uv: return tr(L"管理 uv",L"uv を管理",L"Manage uv");
        case Weight: return tr(L"管理权重",L"重みを管理",L"Manage weights");
        case GetWeights: return tr(L"补齐权重",L"重みを取得",L"Get missing files");
        default: return title;
        }
    }
    bool busy() const { return job.valid(); }
    bool online() const { return valid(state); }
    bool locked() const { return host.alive() || online() || busy(); }
    bool audio() const { return get(get(state, "audio_session"), "busy") == true; }
    bool supportsDevice() const { return get(lan,"device_supported") == true; }
    bool lanChanged() const {
        return content(portBox) != std::to_wstring(port) || lanIp != field(lan,"ip") ||
               remoteDevice != (get(lan,"server_device") == true) ||
               useHttps != (get(lan,"https")!=false) || requirePair != (get(lan,"pairing")!=false) ||
               wan != !field(lan,"wan_host").empty() || (wan && content(wanBox)!=field(lan,"wan_host")) ||
               tlsCert!=field(lan,"tls_cert") || tlsKey!=field(lan,"tls_key");
    }
    void resetLan() {
        lanIp = field(lan,"ip");
        useHttps=get(lan,"https")!=false;
        requirePair=get(lan,"pairing")!=false;
        wan=!field(lan,"wan_host").empty();
        change(wanBox,field(lan,"wan_host"));
        tlsCert=field(lan,"tls_cert");
        tlsKey=field(lan,"tls_key");
        remoteDevice = !lanIp.empty() && supportsDevice() && get(lan,"server_device") == true;
        change(portBox,std::to_wstring(port));
    }
    Args addresses() const {
        Args values;
        if (wan) for (const auto& item : get(lan,"public_addresses"))
            if (item.is_string()) values.push_back(wide(item.get<std::string>()));
        for (const auto& item : get(lan,"addresses"))
            if (item.is_string()) values.push_back(wide(item.get<std::string>()));
        return values;
    }
    void loadLan(const Json& settings) {
        lan = settings;
        const auto saved = portOf(field(lan,"port"));
        if (saved && saved != port && !overrideActive && get(lan,"configured") == true &&
            !host.alive()) {
            port = saved;
            watch();
        }
        resetLan();
    }
    bool canPair() const { return !busy() && online() && host.owns(state) && get(state,"lan").is_object(); }
    Text addressOf(const Json& config) const {
        auto endpoint=field(config,"wan_host");
        return (get(config,"https")==false?L"http://":L"https://") +
               (endpoint.empty()?field(config,"ip"):endpoint) + L":" + field(config,"port");
    }
    void lanAction(int id);
    bool isHybrid() const {return get(component(),"engine_id")=="rvc-hybrid";}
    bool hasPolicy() const {return isHybrid() && get(component(),"hybrid_policy_version")==1;}
    bool hasCuda() const {return get(component(),"hybrid_cuda")==true;}
    bool hasPitchBatch() const {return hasPolicy() && get(component(),"hybrid_pitch_batch")==true;}
    bool hasCpuOptions() const {return hasPolicy() && get(component(),"hybrid_cpu_sets").is_object();}
    int cpuLimit(const Text& key) const {
        auto& value=get(get(component(),"hybrid_cpu_sets"),utf8(key).c_str());
        if (value.is_number_integer() && value>0 && value<=64) return value.get<int>();
        return key==L"auto"?64:0;
    }
    bool hasCache() const {return hasPolicy() && get(component(),"hybrid_preset_cache")==true;}
    bool hasFastCache() const {return hasCache() && hybridVariant()==L"rtx-only" && get(component(),"hybrid_rtx_fast")==true;}
    bool hasPrecision() const {return hasPolicy() && hasCuda() && get(component(),"hybrid_precision")==true;}
    bool hasRocm() const {return hasPolicy() && get(component(),"hybrid_rocm")==true;}
    bool hasNpu() const {return hasPolicy() && get(component(),"hybrid_npu")==true;}
    bool hasOvGpu() const {return hasPolicy() && get(component(),"hybrid_ov_gpu")==true;}
    HybridLaunch defaultPolicy() const {
        HybridLaunch value;
        value.graph=hasPrecision();
        if (hasOvGpu()) value.ovGpu=L"111";
        return value;
    }
    Text hybridVariant() const {return field(component(),"hybrid_variant");}
    bool hasStageOptions() const {return hasPolicy() && get(component(),"hybrid_stage_options")==true;}
    bool wholeCudaOnly() const {return hybridVariant()==L"cuda-only" && !hasStageOptions();}
    int installedRuntimes() const {
        const auto& c=component();
        if (!get(c,"hybrid_torch").is_boolean()) return -1;
        return ((get(c,"hybrid_torch")==true || get(c,"hybrid_rtx_only")==true)?HybridLaunch::Torch:0) |
               (get(c,"hybrid_ort")==true?HybridLaunch::Ort:0) |
               (get(c,"hybrid_ov")==true?HybridLaunch::Ov:0);
    }
    HybridLaunch packagePolicy() const {
        auto result=inference.forPackage(hasCuda(),hybridVariant(),hasStageOptions(),installedRuntimes());
        if (!hasPitchBatch()) result.pitchBatch=false;
        if (!hasFastCache()) result.cacheFast=false;
        if (!hasCpuOptions() || !result.permits(HybridLaunch::Ov|HybridLaunch::Ort)) {
            result.cpuCores=L"auto";
            result.cpuThreads=0;
            result.cpuHistory=false;
        }
        if (!hasRocm() || !result.permits(HybridLaunch::Ort)) result.rocm=false;
        if (!hasNpu() || !result.permits(HybridLaunch::Ov)) result.npu=false;
        if (!hasOvGpu() || !result.permits(HybridLaunch::Ov)) result.ovGpu.clear();
        return result;
    }
    Text threadName(int n) const {return n?std::to_wstring(n):tr(L"自动",L"自動",L"Auto");}
    static bool cacheGroup(const Text& key) {
        return key.size()>=4 && key.size()<=6 && key.compare(0,3,L"llc")==0 &&
               key.find_first_not_of(L"0123456789",3)==Text::npos;
    }
    Args cpuChoices() const {
        Args keys{L"auto"};
        for (auto key:{L"p",L"e",L"lpe"}) if (cpuLimit(key)) keys.push_back(key);
        const auto& pools=get(component(),"hybrid_cpu_sets");
        for (auto it=pools.begin();it!=pools.end();++it) {
            auto key=wide(it.key());
            if (cacheGroup(key) && cpuLimit(key)) keys.push_back(key);
        }
        return keys;
    }
    Text coreName(const Text& key) const {
        if (key==L"auto") return tr(L"自动",L"自動",L"Auto");
        Text label=cacheGroup(key)?tr(L"缓存组 #",L"キャッシュグループ #",L"Cache group #")+key.substr(3):
            Text(key==L"p"?L"P-core":key==L"e"?L"E-core":L"LP E-core");
        return label+L"   ·   "+std::to_wstring(cpuLimit(key))+tr(L" 线程",L" スレッド",L" threads");
    }
    Text invalidPolicy() const;
    Text variantName(const Text& variant) const;
    bool canEditPolicy() const {return ready && hasPolicy() && !locked() && !damagedPreferences;}
    Text repairPreferences() const {
        return tr(L"无法读取偏好设置。请修复 settings.json 后重新打开服务端。",
                  L"設定を読み込めません。settings.json を修復してサーバー画面を開き直してください。",
                  L"Cannot read preferences. Repair settings.json and reopen the server panel.");
    }
    void policyAction(int id);
    void drawPolicy(Surface s,int x,int w);
    bool preparePolicy(HybridLaunch& launch);
    void sharingAction(int id);
    void drawSharing(Surface s, int x, int w, int bottom);
    void button(int id, int x, int y, int w, Style style = Outline, bool enable = true,
                Text text = {}, int h = 40) {
        if(opening && (id==OpenClient || id==ManageApps || id==CheckUpdates || id==GetEngine)) {
            enable=false;
            if(id==opening)text=tr(L"正在打开…",L"起動中…",L"Opening…");
        }
        buttons[id] = {id, text.empty() ? name(id) : text, x,y,w,h,style,enable};
    }
    const Json& component() const {
        for (auto& row : engines)
            if (get(row,"active") == true) return row;
        return get(doctor,"component");
    }
    Text hybridNote() const {
        if (!hasPolicy())
            return tr(L"请更新 Hybrid 引擎和启动器以支持推理策略。",
                      L"推論ポリシーを使うには Hybrid とランチャーを更新してください。",
                      L"Update Hybrid and the launcher to use inference policies.");
        if (hasPrecision())
            return tr(L"在「推理策略」中允许全程 CUDA 并开启 CUDA Graph，即可在客户端选择五档精度。",
                      L"全段階の CUDA と CUDA Graph を許可すると、端末で精度を 5 段階から選べます。",
                      L"Allow CUDA for all stages and enable CUDA Graph for five precision options in the client.");
        return tr(L"在「推理策略」中允许设备。各客户端自行选择推理路线。",
                  L"「推論ポリシー」でデバイスを許可し、実行方法は各クライアントで選択します。",
                  L"Allow devices in Inference. Each client chooses its own route.");
    }
    bool ask(const Text& prompt) {
        Popup popup(dpi,language,dark);
        popup.logo=largeIcon;
        popup.heading=title;
        popup.body=prompt;
        popup.confirm=true;
        return popup.show(win)==0;
    }
    void inform(const Text& prompt) {
        Popup popup(dpi,language,dark);
        popup.logo=largeIcon;
        popup.heading=title;
        popup.body=prompt;
        popup.show(win);
    }
    int choose(RECT anchor,const Args& options,const Text& selected={}) {
        if (options.empty()) return -1;
        Popup popup(dpi,language,dark);
        popup.logo=largeIcon;
        popup.anchor=anchor;
        popup.heading=title;
        popup.items=options;
        popup.current=selected;
        return showMenu(popup);
    }
    int showMenu(Popup& popup) {
        if (menuOpen || closing || !IsWindowEnabled(win)) return -1;
        menuOpen=true;
        int result=popup.show(win);
        menuOpen=false;
        return result;
    }
    Args colorNames() const {
        return {tr(L"樱花",L"さくら",L"Cherry"),tr(L"葡萄",L"ぶどう",L"Grape"),
                tr(L"薄荷",L"ミント",L"Mint"),tr(L"晴空",L"青空",L"Sky"),tr(L"蜂蜜",L"はちみつ",L"Honey")};
    }
    Args themes() const {
        return {tr(L"跟随系统",L"システム",L"System theme"),tr(L"浅色",L"ライト",L"Light"),tr(L"深色",L"ダーク",L"Dark")};
    }
    Text downloadLabel(const Text& value) const {
        if (value==L"system") return tr(L"系统代理",L"システム設定",L"System proxy");
        if (value==L"direct") return tr(L"直连",L"直接接続",L"Direct");
        if (value==L"proxy") return tr(L"仅代理",L"プロキシのみ",L"Proxy only");
        if (value==L"official") return tr(L"官方源",L"公式",L"Official");
        if (value==L"tuna") return tr(L"清华大学",L"清華大学",L"Tsinghua (TUNA)");
        if (value==L"ustc") return tr(L"中国科学技术大学",L"中国科学技術大学",L"USTC");
        if (value==L"nju") return tr(L"南京大学",L"南京大学",L"Nanjing University");
        if (value==L"sjtu") return tr(L"上海交通大学",L"上海交通大学",L"SJTU");
        if (value==L"aliyun") return tr(L"阿里云",L"Alibaba Cloud",L"Alibaba Cloud");
        if (value==L"kakao") return L"Kakao";
        if (value==L"github") return L"GitHub";
        if (value==L"astral") return L"Astral";
        return value;
    }
    Args closeChoices() const {
        return {tr(L"每次询问",L"毎回確認",L"Ask every time"),
                tr(L"最小化到系统托盘",L"トレイに格納",L"Minimize to tray"),
                tr(L"总是退出服务端",L"常に終了",L"Always quit Server")};
    }
    void loadPreferences(const Json& saved) {
        damagedPreferences=!saved.is_object();
        savedPolicy=get(saved,"hybridPolicy");
        inference={};
        if (damagedPreferences || saved.contains("hybridPolicy")) {
            inference.policy=field(savedPolicy,"policy");
            inference.rocm=get(savedPolicy,"rocm")==true;
            inference.npu=get(savedPolicy,"npu")==true;
            if (savedPolicy.is_object() && savedPolicy.contains("ovGpu")) {
                inference.ovGpu=field(savedPolicy,"ovGpu");
                if (inference.ovGpu.empty()) inference.ovGpu=L"000";
            }
            inference.metrics=get(savedPolicy,"metrics")==true;
            inference.warmCpu=get(savedPolicy,"warmCpu")==true;
            inference.warmCuda=get(savedPolicy,"warmCuda")==true;
            inference.warmAll=get(savedPolicy,"warmAll")==true;
            inference.graph=get(savedPolicy,"graph")==true;
            inference.pitchBatch=get(savedPolicy,"pitchBatch")==true;
            inference.cacheDisk=get(savedPolicy,"cacheDisk")!=false;
            inference.cacheFast=get(savedPolicy,"cacheFast")==true;
            inference.cacheRam=get(savedPolicy,"cacheRam")==true;
            auto setting=[&](const char* key,int low,int high,int fallback){
                auto& v=get(savedPolicy,key);
                return v.is_number_integer() && v>=low && v<=high?v.get<int>():fallback;
            };
            inference.cpuThreads=setting("cpuThreads",0,64,0);
            inference.cpuHistory=get(savedPolicy,"cpuHistory")==true;
            auto family=field(savedPolicy,"cpuCores");
            if (family==L"p" || family==L"e" || family==L"lpe" || cacheGroup(family)) inference.cpuCores=family;
            inference.cacheRamMiB=setting("cacheRamMiB",256,65536,2048);
            inference.cacheVramSeconds=setting("cacheVramSeconds",5,3600,30);
            inference.predict=get(savedPolicy,"predict")!=false;
            auto retention=field(savedPolicy,"cacheVram");
            inference.cacheVram=retention==L"keep" || retention==L"off"?retention:L"auto";
            if (!get(savedPolicy,"policy").is_string() || !inference.valid() ||
                !inference.setSlots(field(savedPolicy,"warmSlots"))) {
                // Invalid persisted permissions must never expand to the defaults.
                inference={};
                inference.policy=L"000";
                savedPolicy=Json::object(); // A repaired policy must be written even if all devices are selected.
            }
            const auto& policy=get(saved,"hybridPolicy");
            if (policy.contains("runtimes"))
                inference.runtimes=HybridLaunch::runtimeMask(field(policy,"runtimes"));
        }
        const auto& choice=get(saved,"language");
        languageChoice=choice.is_number_unsigned() && choice<=desktop::systemLanguage ?
                       choice.get<int>() : desktop::systemLanguage;
        language=desktop::displayLanguage(languageChoice);
        accentIndex=get(saved,"accent").is_number_unsigned() && get(saved,"accent")<accentCount?saved["accent"].get<int>():0;
        if (get(saved,"theme").is_number_unsigned() && get(saved,"theme") <= 2) theme=saved["theme"];
        // The old nativeTray flag was written even without an explicit choice.
        auto value=field(saved,"nativeCloseAction");
        closeAction=value==L"tray"?CloseAction::Tray:value==L"exit"?CloseAction::Exit:CloseAction::Ask;
    }
    bool savePreference(const char* key,const Json& value) {
        try {
            auto saved=read(prefs);
            if (!saved.is_object()) throw std::runtime_error("Invalid preferences");
            saved[key]=value;
            write(prefs,saved);
            return true;
        } catch (const std::exception&) {
            if (!test && !IsWindowVisible(win)) action(Restore);
            note(tr(L"未能保存偏好，请检查设置文件内容和写入权限。",L"設定を保存できません。ファイルの内容と書き込み権限を確認してください。",
                    L"Could not save preferences. Check the settings file and write access."),true);
            return false;
        }
    }
    bool setCloseAction(CloseAction mode) {
        if (!savePreference("nativeCloseAction",mode==CloseAction::Tray?"tray":mode==CloseAction::Exit?"exit":"ask")) return false;
        closeAction=mode;
        InvalidateRect(win,nullptr,FALSE);
        return true;
    }
    Args languageChoices() const {
        auto options=languages;
        options.push_back(tr(L"跟随系统",L"システムに従う",L"System"));
        return options;
    }
    void setAppearance(int id,int index) {
        if (index<0 || index>=(id==AccentChoice?accentCount:id==Theme?3:4)) return;
        if (!savePreference(id==AccentChoice?"accent":id==Theme?"theme":"language",index)) return;
        if (id==AccentChoice) accentIndex=index;
        else if (id==Theme) theme=index;
        else {
            languageChoice=index;
            language=desktop::displayLanguage(index);
        }
        refreshTheme();
    }
    void note(const Text& text, bool error = false) {
        SYSTEMTIME t;
        GetLocalTime(&t);
        wchar_t clock[20];
        swprintf_s(clock, L"%02d:%02d:%02d   ", t.wHour, t.wMinute, t.wSecond);
        log += clock + text + L"\r\n";
        if (log.size() > 64000) log.erase(0, log.size() - 60000);
        message = text.substr(0, text.find_first_of(L"\r\n"));
        failed = error;
        InvalidateRect(win, nullptr, FALSE);
    }
    int menu(int button, const Args& options, const Text& selected = {}) {
        RECT r;
        if (!GetWindowRect(controls.at(button), &r)) GetWindowRect(win,&r);
        return choose(r,options,selected);
    }
    void watch() {
        if (test) return;
        if (monitor) monitor->done = true;
        state = {};
        monitor = std::make_shared<Monitor>();
        std::thread([m=monitor, p=port] {m->run(p);}).detach();
    }
    void refreshTheme() {
        BOOL animations=FALSE;
        HIGHCONTRASTW contrast{sizeof(contrast)};
        animate=!test && SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION,0,&animations,0) && animations &&
            !(SystemParametersInfoW(SPI_GETHIGHCONTRAST,sizeof(contrast),&contrast,0) &&
              (contrast.dwFlags & HCF_HIGHCONTRASTON));
        dark = theme == 2 || (!theme && systemDark());
        BOOL on = dark;
        DwmSetWindowAttribute(win, 20, &on, sizeof(on));
        DWORD none=0xfffffffe; // DWMWA_COLOR_NONE on Windows 11.
        DwmSetWindowAttribute(win,34,&none,sizeof(none));
        if (brush) DeleteObject(brush);
        brush = CreateSolidBrush(rgb(Palette{dark}.paper));
        HFONT old = face;
        face = font(MulDiv(15, dpi, 96), 400, language);
        for (auto box : {memo, portBox, proxyBox, wanBox}) {
            SendMessageW(box, WM_SETFONT, WPARAM(face), TRUE);
            SetWindowSubclass(box,Popup::editMenu,1,language+(dark?4:0));
        }
        if (old) DeleteObject(old);
        for (auto& item : controls) InvalidateRect(item.second, nullptr, FALSE);
        InvalidateRect(win, nullptr, FALSE);
    }
    void init(int overridePort) {
        MONITORINFO screen{sizeof(screen)};
        GetMonitorInfoW(MonitorFromWindow(win,MONITOR_DEFAULTTONEAREST),&screen);
        dpi = fitDpi(GetDpiForWindow(win),screen.rcWork);
        auto setIcon = [this](int type, int side) {
            auto handle = static_cast<HICON>(LoadImageW(GetModuleHandleW(nullptr),
                MAKEINTRESOURCEW(IDI_VC_SERVER), IMAGE_ICON, side, side, LR_DEFAULTCOLOR));
            if (handle) SendMessageW(win, WM_SETICON, type, LPARAM(handle));
            return handle;
        };
        smallIcon = setIcon(ICON_SMALL, GetSystemMetricsForDpi(SM_CXSMICON, dpi));
        largeIcon = setIcon(ICON_BIG, MulDiv(48, dpi, 96));
        auto edit = [this](DWORD style, const wchar_t* label) {
            return CreateWindowExW(0, L"EDIT", label, WS_CHILD | WS_TABSTOP | style,
                                   0,0,0,0,win,nullptr,GetModuleHandleW(nullptr),nullptr);
        };
        portBox = edit(ES_NUMBER, L"");
        proxyBox = edit(ES_AUTOHSCROLL, L"");
        wanBox = edit(ES_AUTOHSCROLL, L"");
        SendMessageW(wanBox, EM_SETLIMITTEXT, 253, 0);
        SendMessageW(wanBox, EM_SETCUEBANNER, TRUE, LPARAM(L"voice.example.com"));
        memo = edit(ES_READONLY | ES_MULTILINE | WS_VSCROLL | ES_AUTOVSCROLL, L"");
        SendMessageW(portBox, EM_SETLIMITTEXT, 5, 0);
        SendMessageW(proxyBox, EM_SETLIMITTEXT, 512, 0);
        SendMessageW(proxyBox, EM_SETCUEBANNER, TRUE, LPARAM(L"http://127.0.0.1:7890"));
        SendMessageW(memo, EM_SETLIMITTEXT, 262144, 0);
        if (cli.data.empty()) {
            bool source = fs::exists(cli.root / ".venv/Scripts/python.exe") &&
                          !fs::exists(cli.root / "_runtime/Scripts/python.exe") &&
                          !fs::exists(cli.root / "_runtime/python.exe");
            if (source) cli.data = cli.root / ".runtime/offline";
        }
        auto data = cli.data.empty() ? cli.root : cli.data;
        auto uiRoot = data == cli.root / ".runtime/offline" ? cli.root : data;
        prefs = uiRoot / ".runtime/server-gui/settings.json";
        work = data / "state/native";
        auto saved = test ? Json::object() : read(prefs);
        loadPreferences(saved);
        if (int p = portOf(field(saved, "port"))) port = p;
        if (overridePort) { port = overridePort; overrideActive = true; }
        change(portBox, std::to_wstring(port));
        net = {{"mode","system"},{"proxy",""},{"python","official"},{"pypi","official"},{"uv","official"}};
        if (!test && fs::exists(data / "state/downloads.json")) {
            auto conf = read(data / "state/downloads.json");
            if (conf.is_object() && conf.size() == 5 &&
                (get(conf,"mode") == "proxy" || get(conf,"mode") == "direct" || get(conf,"mode") == "system") &&
                get(conf,"proxy").is_string() && get(conf,"python").is_string() &&
                get(conf,"pypi").is_string() && get(conf,"uv").is_string()) net = conf;
            else net["mode"] = "proxy";
        }
        scratch = net;
        change(proxyBox, field(net, "proxy"));
        refreshTheme();
        trayIcon(true);
        watch();
        if (!test) {
            client=desktopApp.peer();
            SetTimer(win, 1, 350, nullptr);
            check();
        }
    }
    void run(const Text& label, std::function<Json()> action,
             std::function<void(Json)> callback = {}) {
        if (busy()) return;
        note(label + L" …");
        completed = std::move(callback);
        job = std::async(std::launch::async, std::move(action));
    }
    void showChecks(Json j) {
        // A damaged Worker must never hide the tools used to replace it.
        const bool useDefaults=savedPolicy.is_null() && inference.settings()==defaultPolicy().settings();
        runtime = field(j["version"],"runtime");
        ready = true;
        repairing = false;
        doctor = j["doctor"];
        hostReady = get(doctor,"component").is_object();
        auto path = field(doctor,"data_dir");
        if (!path.empty()) {
            cli.data = path;
            work = cli.data / "state/native";
        }
        engines = get(j["engines"],"engines");
        if (useDefaults) inference=defaultPolicy();
        packages = get(j["scan"],"packages");
        loadLan(get(j["lan"],"lan"));
        if (!hostReady) {
            for (auto& row : engines)
                if (get(row,"active")==true) doctor["component"] = row;
        }
        auto& saved = get(j["network"],"settings");
        if (saved.is_object()) {
            if (scratch == net && content(proxyBox) == field(net,"proxy")) {
                scratch = saved;
                change(proxyBox,field(scratch,"proxy"));
            }
            net = saved;
        }
        auto error = field(j,"error");
        retrySetup=error.empty()?0:Refresh;
        if (!error.empty()) note(error,true);
        else note(tr(L"本机检查完成",L"ローカル確認が完了しました",L"Local checks complete"));
    }
    void check() {
        if (busy()) return;
        ready = hostReady = false;
        if (!fs::is_regular_file(cli.python())) {
            note(tr(L"尚未配置 Python。请在组件页选择安装方式。",L"「構成」で Python を用意してください。",L"Choose a Python setup method in Components."));
            return;
        }
        checking=true;
        progressStart=GetTickCount64();
        run(name(Refresh), [c=cli] {
            auto v = c.call({L"version"});
            if (get(v,"launcher_api") != 1 || get(v,"worker_ipc") != 1)
                throw std::runtime_error("Unsupported launcher API or Worker IPC");
            Json result{{"version",v}};
            auto probe = [&](const char* key, Args args) {
                try { result[key] = c.call(args); }
                catch (const std::exception& e) {
                    std::string errors = result.value("error",std::string{});
                    if (!errors.empty()) errors += "\r\n";
                    result["error"] = errors + key + "   " + e.what();
                }
            };
            probe("doctor",{L"doctor",L"--quick"});
            probe("engines",{L"engines",L"list"});
            probe("scan",{L"components",L"scan"});
            probe("network",{L"settings",L"get"});
            probe("lan",{L"lan",L"get"});
            return result;
        },[this](Json j){showChecks(std::move(j));});
    }
    void command(int id, Args args, bool download = false, std::function<void(Json)> next = {}) {
        if (busy()) return;
        const bool generating=id==Weight && std::find(args.begin(),args.end(),L"--generate")!=args.end();
        if (download || generating) {
            cancelable = true;
            cancelFile = work / (uuid() + L".cancel");
            progressFile = work / (uuid() + L".json");
            fs::create_directories(work);
            if (download) args.push_back(L"--online");
            args.insert(args.end(), {L"--cancel-file",cancelFile.native(),
                                    L"--progress-file",progressFile.native()});
        }
        Text label=generating?tr(L"生成精简权重",L"軽量版を作成",L"Creating compact weights"):id==Fetch?tr(L"安装依赖",L"依存関係の導入",L"Installing dependencies"):name(id);
        run(label, [c=cli,args] {return c.call(args);}, [this,label,next](Json result) {
            note(label + L"   ✓");
            if (next) next(result);
            else check();
        });
        if (download || id==Uv || id==Weight || id==GetWeights) trackTask(id,label,bool(next));
    }
    const Json* suggestedPackage() const {
        // vcctl orders the local catalog by active engine, or Hybrid on a fresh install.
        for (auto& item:packages) {
            const auto path=field(item,"path");
            if (!field(item,"error").empty() || get(item,"kind")=="runtime" ||
                _wcsicmp(fs::path(path).extension().c_str(),L".zip")) continue;
            return &item;
        }
        return nullptr;
    }
    Text suggestedZip() const {
        auto package=suggestedPackage();
        return package?field(*package,"path"):Text{};
    }
    int setupAction() const {
        if (!ready) return PythonDownload;
        if (!hostReady) return Refresh;
        if (!field(component(),"version").empty())
            return get(doctor,"missing_resources").empty()?Toggle:Weight;
        auto package=suggestedPackage();
        auto mode=package?field(*package,"runtime_state"):Text{};
        if (get(doctor,"uv_ready")==false && mode!=L"bundled" && mode!=L"available" && mode!=L"reused")
            return Uv;
        return package?Install:GetEngine;
    }
    void install(const Text& package,bool prepared=false,const Text& existing={}) {
        auto path = work / (uuid() + L".plan");
        run(name(Install), [c=cli,path,package] {
            return c.call({L"install",L"plan",L"--detect",L"auto",
                           L"--package",package,L"--out",path.native()});
        }, [this,path,package,prepared,existing](Json j) {
            auto& p = j["plan"];
            if (locked()) return;
            if (!get(j,"missing_tools").empty()) {
                inform(tr(L"请先在「组件」准备下列工具，再安装引擎。",
                          L"「構成」で次のツールを用意してから導入してください。",
                          L"Set up these tools in Components before installing the engine.")+
                       L"\n\n"+rows(get(j,"missing_tools")));
                return;
            }
            if (get(p,"runtime_state")=="recipe") {
                if (prepared) throw std::runtime_error("Incomplete dependency package");
                return planRecipe(package,{},field(p,"sha256"));
            }
            if (get(j,"selectable")==true) {
                int choice=menu(Install,{tr(L"使用匹配的本地环境",L"既存の環境を使用",L"Use local runtime"),
                                         tr(L"选择其他推理组件",L"構成を変更",L"Choose components")});
                if (choice<0 || locked()) return;
                if (choice==1) return planRecipe(package,{},field(p,"sha256"));
            }
            auto engine = field(p,"engine_id",L"vcc");
            const auto variant = field(p,"hybrid_variant");
            auto components = variant==L"cuda"?Text(L"CUDA + OpenVINO + ORT"):variantName(variant);
            if (components.empty()) components = variant;
            if (!components.empty()) components += L"\n";
            bool update = std::any_of(engines.begin(),engines.end(),[&](const Json& row) {
                return field(row,"engine_id") == engine;
            });
            const auto mode=field(p,"runtime_state");
            auto kind=mode==L"reused"?tr(L"复用本机环境",L"既存の環境を再利用",L"Reuse local environment"):
                      mode==L"available"?tr(L"使用配套离线环境",L"同梱の環境を使用",L"Use companion runtime"):
                      tr(L"完整包 · 离线安装",L"完全版 · オフライン導入",L"Full package · Offline install");
            auto missing=rows(j["missing_resources"]);
            if (!missing.empty())
                missing=tr(L"另需权重（可在「管理权重」补齐）",L"別途必要な重み（「重みを管理」から追加）",
                           L"Additional files needed in Manage weights")+L"\n"+missing;
            Text desc = (!existing.empty()?name(Fetch):update ? tr(L"更新引擎",L"エンジンを更新",L"Update engine") : name(Install)) +
                L" ?\n\n" + engineTitle(p) + L"\n" + kind + L"\n" + components + field(p,"path") +
                L"   ·   " + field(p,"size") + L" bytes\nSHA-256  " + field(p,"sha256") +
                L"\n\n" + missing;
            if (mode==L"available")
                desc+=L"\n\nRuntime   "+field(get(p,"runtime"),"path")+L"\n"+field(get(p,"runtime"),"sha256");
            if (!ask(desc) || locked()) { note(name(Cancel)); return; }
            progressFile=work/(uuid()+L".json");
            run(name(Install),[c=cli,path,file=progressFile,existing] {
                Args args{L"install",L"apply",L"--plan",path.native(),L"--background",L"--progress-file",file.native()};
                if (!existing.empty()) args.insert(args.end(),{L"--dependency-of",existing});
                auto result=c.call(args);
                return c.call({L"operations",L"wait",L"--id",field(result,"operation_id"),L"--timeout",L"7200"});
            },[this](Json){check();});
            int target=existing.empty()?Install:Fetch;
            trackTask(target,name(target)+L"   ·   "+engineLabel(engine));
        });
        trackTask(existing.empty()?Install:Fetch,tr(L"识别安装包",L"パッケージを確認",L"Inspecting package"),true);
    }
    Text recipePrompt(const Json& plan,const Text& zip,const Text& variant) const;
    void planRecipe(const Text& zip,const Text& variant={},const Text& digest={},const Text& existing={});
    void dependencies(const Json& engine,const Text& selection={});
    void chooseDependencies();
    Args missingWeightArgs() const {
        Args args;
        for (const auto& item:get(doctor,"missing_resources")) {
            if (!item.is_string()) continue;
            if (!args.empty()) args.push_back(L"--also");
            args.push_back(wide(item.get<std::string>()));
        }
        return args;
    }
    void getMissingWeights() {
        auto selection=missingWeightArgs();
        if (selection.empty() || locked()) return;
        Args query{L"resources",L"plan"};
        query.insert(query.end(),selection.begin(),selection.end());
        run(name(GetWeights), [c=cli,query] {return c.call(query);}, [this,selection](Json reply) {
            auto plans=reply.contains("plans")?reply.at("plans"):Json::array({reply.at("plan")});
            Text list;
            uint64_t bytes=0;
            for (const auto& item:plans) {
                if (get(item,"installed")==true) continue;
                bytes+=item.at("download_bytes").get<uint64_t>();
                list+=L"\n"+field(item,"name")+L"   ·   "+
                    (get(item,"cached")==true?tr(L"已缓存",L"キャッシュ済み",L"Cached"):amount(get(item,"size")));
            }
            if (list.empty()) { check(); return; }
            Text info=name(GetWeights)+L"   ·   "+amount(bytes)+list;
            if (bytes) info+=L"\n\nHugging Face   ·   "+field(net,"mode")+
                tr(L"\n确认后下载并校验。失败时保留已完成的文件。",
                   L"\n確認後に取得・検証します。取得済みのファイルは保持されます。",
                   L"\nDownload and verify? Completed files are kept if interrupted.");
            if (!ask(info) || locked()) return;
            Args args{L"resources",L"install"};
            args.insert(args.end(),selection.begin(),selection.end());
            command(GetWeights,args,bytes>0);
        });
        trackTask(GetWeights,name(GetWeights),true);
    }
    void optionalWeight(const Json& item) {
        const auto key=field(item,"name"), base=field(item,"base");
        if (get(item,"invalid")==true) {
            note(key+tr(L"  文件异常，请先移走再重试。",L"  ファイルを移動してからやり直してください。",L"  Invalid file. Move it aside and retry."));
            return;
        }
        if (get(item,"needs_base")==true) {
            note(tr(L"长窗口需要完整版，请先安装 ",L"長い区間には通常版が必要です。先に導入してください  ",L"Long windows need the original. Install first  ")+base);
            return;
        }
        if (get(item,"installed")==true) {
            note(key+tr(L"  ✓  请在 Client 的推理设置里选择。",L"  ✓  Client の推論設定で選べます。",L"  ✓  Select in Client inference settings."));
            return;
        }
        const bool generate=get(item,"can_generate")==true;
        Args labels{(generate?tr(L"从完整版生成",L"通常版から作成",L"Generate from original"):
            tr(L"生成前先安装",L"作成にはこちらが必要です",L"Required for generation"))+L"  ·  "+base,
            tr(L"导入精简权重  ·  .pth", L"軽量版を読み込む  ·  .pth",L"Import compact weights  ·  .pth")};
        if (get(item,"downloadable")==true)
            labels.push_back(tr(L"下载并校验",L"ダウンロードして検証",L"Download and verify"));
        int n=menu(Weight,labels);
        if (n<0) return;
        Args args{L"resources",L"install",key};
        Text info=key+L"   ·   "+amount(get(item,"size"))+L"\n\n";
        if (!n) {
            if (!generate) {
                note(tr(L"请先在「管理权重」中安装 ",L"「重みを管理」から先に導入してください  ",L"Install in Manage weights first  ")+base);
                return;
            }
            args.push_back(L"--generate");
            info+=base+tr(L"\n在本机用 CPU 生成，可能需要几分钟。保留完整版。",L"\nこの PC の CPU で作成します。数分かかることがあります。通常版は残ります。",
                         L"\nUses this PC's CPU and may take a few minutes. Keeps the original.");
        } else if (n==1) {
            auto path=pick(win,L"Hybrid\0*.pth\0\0");
            if (path.empty()) return;
            args.insert(args.end(),{L"--archive",path});
            info+=path+tr(L"\n仅导入可信来源的 Hybrid 精简权重。",L"\n信頼できる Hybrid 軽量版を選んでください。",L"\nUse a trusted Hybrid compact file only.");
        } else info+=field(item,"url")+L"\nSHA-256  "+field(item,"sha256");
        info+=tr(L"\n\n安装后在 Client 推理设置中选择，不会自动启用。",L"\n\n導入後に Client の推論設定で選べます。自動では切り替わりません。",
                 L"\n\nSelect in Client inference settings after installation. No automatic switch.");
        if (ask(info) && !locked()) command(Weight,args,n==2);
    }
    void resource(int id) {
        bool uv = id == Uv;
        Args names;
        if (uv) names.push_back(L"uv");
        else {
            auto& list = get(get(doctor,"component"),"resources");
            for (auto& e : list) if (e.is_string()) names.push_back(wide(e.get<std::string>()));
        }
        const auto& missing=get(doctor,"missing_resources");
        Args labels=names;
        if (!uv && missing.is_array()) {
            for (size_t i=0;i<names.size();++i)
                if (std::find(missing.begin(),missing.end(),utf8(names[i]))!=missing.end())
                    labels[i]+=tr(L"  ·  缺少",L"  ·  未取得",L"  ·  Missing");
        }
        const auto& choices=get(doctor,"weight_choices");
        if (!uv && isHybrid() && choices.is_array()) {
            for (const auto& item:choices) {
                const auto key=field(item,"name");
                const bool core=field(item,"tag")==L"core32";
                labels.push_back(key+(core?tr(L"  ·  32 帧",L"  ·  32 フレーム",L"  ·  32 frames"):
                    tr(L"  ·  精简",L"  ·  軽量",L"  ·  Compact"))+
                    (get(item,"installed")==true?Text(L"   ✓"):L"   "+amount(get(item,"size"))));
            }
        }
        int n = labels.size() == 1 ? 0 : menu(id,labels);
        if (n < 0) return;
        if (size_t(n)>=names.size()) return optionalWeight(choices.at(size_t(n)-names.size()));
        Text family = uv ? L"tools" : L"resources";
        auto key = names[n];
        run(name(id), [c=cli,family,key] {return c.call({family,L"plan",key});},
            [this,id,key,family,uv](Json j) {
                auto& p = j["plan"];
                Text info = key + L"   ·   " + field(p,"size") + L" bytes\n" + field(p,"url") +
                    L"\nSHA-256  " + field(p,"sha256") + L"\n\n" + field(net,"mode");
                if (get(p,"installed") == true) { note(key + L"   ✓"); return; }
                fs::path local=cli.root / "server/pretrain" / key;
                bool found=!uv && isHybrid() && fs::is_regular_file(local);
                int mode = menu(id,{found?tr(L"导入本机已有权重",L"既存の重みを導入",L"Import local weights"):
                                     tr(L"本地导入",L"ローカルから導入",L"Import file"),
                    get(p,"cached") == true ? tr(L"使用缓存",L"キャッシュを使う",L"Use cache") :
                    tr(L"下载并安装",L"ダウンロードして導入",L"Download and install")});
                if (mode < 0) { note(name(Cancel)); return; }
                Args args{family,L"install",key};
                if (!mode) {
                    Text file = pick(win,uv ? zipFilter : L"Weights\0*.pt;*.onnx;*.json;*.bin\0\0",false,false,
                                     found?local.native():Text{});
                    if (file.empty()) { note(name(Cancel)); return; }
                    args.insert(args.end(),{L"--archive",file});
                    info=key+L"\n"+file+L"\n\nSHA-256  "+field(p,"sha256");
                }
                if (!ask(info)) { note(name(Cancel)); return; }
                command(id,args,mode && get(p,"cached") != true);
            });
        trackTask(id,name(id),true);
    }
    void tick();
    void action(int id);
    void draw(Surface s, int width, int height);
    void layout(Surface s, int width, int height, bool capture = false);
    void trayIcon(bool show);
    void setupTray(Popup& popup,bool visible) const;
    void trayMenu(POINT pos);
    void requestClose();
    void closeWindow(CloseAction mode,bool remember,bool fromTray=false);
    LRESULT receive(UINT msg, WPARAM w, LPARAM l);
};
} // namespace vc
