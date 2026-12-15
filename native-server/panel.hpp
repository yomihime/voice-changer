#pragma once
#include "view.hpp"
#include "popup.hpp"
#include "desktop.hpp"
#include <commctrl.h>

namespace vc {
enum Action {
    Panel=1, Components, Logs, Settings, About, Lan, Sharing, Policy,
    Toggle=10, Retry, WorkerStop, Restart, Refresh, Folder, GoComponents,
    PythonFile, PythonDownload, PythonLocal, Install, Rollback, SelectEngine,
    RemoveEngine, Import, Export, Fetch, Uv, Weight, Network, Save, Language,
    Theme, CloseMode, Mode, PythonSource, UvSource, IndexSource, ShowHostLog,
    ShowActions, ProjectLicense, Notices, Cancel, Repair, Hide, Quit, Restore,
    OpenClient, ManageApps, CheckUpdates, GetEngine, GoPolicy,
    MinimizeWindow, MaximizeWindow, ClosePanel, LanMode, LanIp, DeviceAccess,
    SaveLan, RevertLan, CopyAddress, CopyPair, RotatePair, DisconnectLan, GoLan, Certificate,
    QuickLanguage, SharedLimit, SharedLan, SharedStop, SharedLast=SharedStop+4,
    VecCpu, VecCuda, PitchCpu, PitchCuda, DecoderCpu, DecoderCuda, VecOv, PitchOv, DecoderOv, WarmCpu, WarmCuda, WarmAll, CudaGraph, ShareLoad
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
inline Text rows(const Json& values) {
    Text result;
    if (values.is_array()) for (auto& v : values) {
        if (!result.empty()) result += L"   ·   ";
        if (v.is_string()) result += wide(v.get<std::string>());
        else result += field(v, "engine_id") + L" " + field(v, "version");
    }
    return result;
}
inline Text tail(const fs::path& path) {
    std::ifstream file(path, std::ios::binary);
    if (!file) return {};
    file.seekg(0, std::ios::end);
    if (file.tellg() > 128 * 1024) file.seekg(-128 * 1024, std::ios::end);
    else file.seekg(0);
    std::string bytes((std::istreambuf_iterator<char>(file)), {});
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
    desktop::Peer client=desktop::Peer::Missing;
    ULONGLONG nextProbe=0;
    fs::path bin, prefs, work;
    HWND win{}, portBox{}, proxyBox{}, warmBox{}, memo{};
    HBRUSH brush{};
    HFONT face{};
    HICON smallIcon{}, largeIcon{};
    int dpi = 96, page = Panel, language = 0, theme = 0, port = 18888;
    CloseAction closeAction=CloseAction::Ask;
    bool registered = false, test = false, dark = false, readHostLog = false, menuOpen=false;
    ULONGLONG retryTray=0;
    std::function<BOOL(DWORD,NOTIFYICONDATAW*)> notify=Shell_NotifyIconW;
    bool events = false, ready = false, failed = false, closing = false;
    bool hostReady = false;
    bool cancelable = false, showThird = false, repairing = false;
    Text runtime, message, log, progress, stateKey, lastView;
    Json state, doctor, engines, packages, net, scratch;
    Json lan;
    Text lanIp;
    HybridLaunch inference;
    Json savedPolicy;
    bool damagedPreferences=false;
    bool remoteDevice = false, overrideActive = false;
    Host host;
    std::shared_ptr<Monitor> monitor;
    std::map<int, Button> buttons;
    std::map<int, HWND> controls;
    std::future<Json> job;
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
        case Logs: return tr(L"日志",L"ログ",L"Logs");
        case Settings: return tr(L"设置",L"設定",L"Settings");
        case About: return tr(L"关于",L"情報",L"About");
        case Lan: return tr(L"局域网",L"ネットワーク",L"Network");
        case Sharing: return tr(L"共享会话",L"共有セッション",L"Sessions");
        case Policy: return tr(L"推理策略",L"推論ポリシー",L"Inference");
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
        case ManageApps: return tr(L"应用管理",L"アプリ管理",L"Manage apps");
        case CheckUpdates: return tr(L"检查更新",L"更新を確認",L"Check for updates");
        case GetEngine: return tr(L"在线获取引擎",L"エンジンを取得",L"Get engine");
        case Save: return tr(L"保存下载设置",L"取得設定を保存",L"Save downloads");
        case Install: return tr(L"安装本地包",L"ローカルから導入",L"Install local ZIP");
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
        case Fetch: return tr(L"获取依赖",L"依存関係を取得",L"Get dependencies");
        case Folder: return tr(L"数据目录",L"データフォルダー",L"Data folder");
        case PythonFile: return tr(L"导入归档",L"アーカイブを指定",L"Import archive");
        case PythonLocal: return tr(L"选择解释器",L"Python を選択",L"Use existing");
        case PythonDownload: return tr(L"下载 Python",L"Python を取得",L"Get Python");
        case WorkerStop: return tr(L"停止",L"停止",L"Stop");
        case Retry: return tr(L"启动",L"起動",L"Start");
        case Restart: return tr(L"重启",L"再起動",L"Restart");
        case ShowActions: return tr(L"操作记录",L"操作履歴",L"Activity");
        case ShowHostLog: return tr(L"服务日志",L"サーバーログ",L"Host log");
        case Uv: return tr(L"管理 uv",L"uv を管理",L"Manage uv");
        case Weight: return tr(L"管理权重",L"重みを管理",L"Manage weights");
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
               remoteDevice != (get(lan,"server_device") == true);
    }
    void resetLan() {
        lanIp = field(lan,"ip");
        remoteDevice = !lanIp.empty() && supportsDevice() && get(lan,"server_device") == true;
        change(portBox,std::to_wstring(port));
    }
    Args addresses() const {
        Args values;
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
        return L"https://" + field(config,"ip") + L":" + field(config,"port");
    }
    void lanAction(int id);
    bool isHybrid() const {return get(component(),"engine_id")=="rvc-hybrid";}
    bool hasPolicy() const {return isHybrid() && get(component(),"hybrid_policy_version")==1;}
    bool hasCuda() const {return get(component(),"hybrid_cuda")==true;}
    bool hasPrecision() const {return hasPolicy() && hasCuda() && get(component(),"hybrid_precision")==true;}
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
    HybridLaunch packagePolicy() const {
        auto result=inference.forPackage(hasCuda(),hybridVariant(),hasStageOptions());
        if (!hasOvGpu()) result.ovGpu.clear();
        return result;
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
            if (savedPolicy.is_object() && savedPolicy.contains("ovGpu")) {
                inference.ovGpu=field(savedPolicy,"ovGpu");
                if (inference.ovGpu.empty()) inference.ovGpu=L"000";
            }
            inference.metrics=get(savedPolicy,"metrics")==true;
            inference.warmCpu=get(savedPolicy,"warmCpu")==true;
            inference.warmCuda=get(savedPolicy,"warmCuda")==true;
            inference.warmAll=get(savedPolicy,"warmAll")==true;
            inference.graph=get(savedPolicy,"graph")==true;
            if (!get(savedPolicy,"policy").is_string() || !inference.valid() ||
                !inference.setSlots(field(savedPolicy,"warmSlots"))) {
                // Invalid persisted permissions must never expand to the defaults.
                inference={};
                inference.policy=L"000";
                savedPolicy=Json::object(); // A repaired policy must be written even if all devices are selected.
            }
        }
        change(warmBox,inference.slots);
        if (get(saved,"language").is_number_unsigned() && get(saved,"language") <= 2) language=saved["language"];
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
    void setAppearance(int id,int index) {
        if (index<0 || index>2) return;
        if (!savePreference(id==Theme?"theme":"language",index)) return;
        (id==Theme?theme:language)=index;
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
        dark = theme == 2 || (!theme && systemDark());
        BOOL on = dark;
        DwmSetWindowAttribute(win, 20, &on, sizeof(on));
        DWORD none=0xfffffffe; // DWMWA_COLOR_NONE on Windows 11.
        DwmSetWindowAttribute(win,34,&none,sizeof(none));
        if (brush) DeleteObject(brush);
        brush = CreateSolidBrush(rgb(Palette{dark}.paper));
        HFONT old = face;
        face = font(MulDiv(15, dpi, 96), 400, language);
        for (auto box : {memo, portBox, proxyBox, warmBox}) {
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
        Gdiplus::Bitmap logo((cli.root / "scripts/server_gui/voice-changer.png").c_str());
        if (logo.GetLastStatus() == Gdiplus::Ok) {
            auto setIcon = [&](int metric, int type, HICON& iconHandle) {
                int side = type==ICON_BIG ? MulDiv(48,dpi,96) : GetSystemMetricsForDpi(metric,dpi);
                Gdiplus::Bitmap scaled(side,side,PixelFormat32bppARGB);
                Gdiplus::Graphics canvas(&scaled);
                canvas.SetInterpolationMode(Gdiplus::InterpolationModeHighQualityBicubic);
                canvas.DrawImage(&logo,0,0,side,side);
                if (scaled.GetHICON(&iconHandle) == Gdiplus::Ok)
                    SendMessageW(win,WM_SETICON,type,LPARAM(iconHandle));
            };
            setIcon(SM_CXSMICON,ICON_SMALL,smallIcon);
            setIcon(SM_CXICON,ICON_BIG,largeIcon);
        }
        auto edit = [this](DWORD style, const wchar_t* label) {
            return CreateWindowExW(0, L"EDIT", label, WS_CHILD | WS_TABSTOP | style,
                                   0,0,0,0,win,nullptr,GetModuleHandleW(nullptr),nullptr);
        };
        portBox = edit(ES_NUMBER, L"");
        proxyBox = edit(ES_AUTOHSCROLL, L"");
        warmBox = edit(ES_AUTOHSCROLL, L"");
        SendMessageW(warmBox, EM_SETLIMITTEXT, 64, 0);
        SendMessageW(warmBox, EM_SETCUEBANNER, TRUE, LPARAM(L"10, 12, 15"));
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
        if (download) {
            cancelable = true;
            cancelFile = work / (uuid() + L".cancel");
            progressFile = work / (uuid() + L".json");
            fs::create_directories(work);
            args.insert(args.end(), {L"--online", L"--cancel-file",cancelFile.native(),
                                    L"--progress-file",progressFile.native()});
        }
        run(name(id), [c=cli,args] {return c.call(args);}, [this,id,next](Json result) {
            note(name(id) + L"   ✓");
            if (next) next(result);
            else check();
        });
    }
    Text suggestedZip(bool dependencies) const {
        // vcctl orders the local catalog by active engine, or Hybrid on a fresh install.
        for (auto& item:packages) {
            const auto path=field(item,"path");
            if (!field(item,"error").empty() || get(item,"kind")=="runtime" ||
                _wcsicmp(fs::path(path).extension().c_str(),L".zip")) continue;
            if (dependencies && get(item,"runtime_state")!="missing" && get(item,"hybrid_variants").empty())
                continue;
            return path;
        }
        return {};
    }
    void install(const Text& package) {
        auto path = work / (uuid() + L".plan");
        run(name(Install), [c=cli,path,package] {
            return c.call({L"install",L"plan",L"--package",package,L"--out",path.native()});
        }, [this,path](Json j) {
            auto& p = j["plan"];
            auto engine = field(p,"engine_id",L"vcc");
            const auto variant = field(p,"hybrid_variant");
            auto components = variantName(variant);
            if (components.empty()) components = variant;
            if (!components.empty()) components += L"\n";
            bool update = std::any_of(engines.begin(),engines.end(),[&](const Json& row) {
                return field(row,"engine_id") == engine;
            });
            Text desc = (update ? tr(L"更新引擎",L"エンジンを更新",L"Update engine") : name(Install)) +
                L" ?\n\n" + components + field(p,"path") + L"\n" + engine + L"   " + field(p,"version") +
                L"   ·   " + field(p,"size") + L" bytes\nSHA-256  " + field(p,"sha256") +
                L"\n\nRuntime   " + field(p,"runtime_state") + L"\n" + field(get(p,"runtime"),"path") +
                L"\n" + field(get(p,"runtime"),"sha256") + L"\n\n" + rows(j["missing_resources"]);
            if (!ask(desc)) { note(name(Cancel)); return; }
            command(Install,{L"install",L"apply",L"--plan",path.native(),L"--background"},false,
                [this](Json result) {
                    command(Install,{L"operations",L"wait",L"--id",field(result,"operation_id"),L"--timeout",L"7200"});
                });
        });
    }
    void variantChoices(Popup& popup,const Args& variants) const;
    Text recipePrompt(const Json& plan,const Text& zip,const Text& variant) const;
    void planRecipe(const Text& zip,const Text& variant={},const Text& digest={});
    void recipe() {
        Text zip=pick(win,zipFilter,false,false,suggestedZip(true));
        if (!zip.empty() && !locked()) planRecipe(zip);
    }
    void resource(int id) {
        bool uv = id == Uv;
        Args names;
        if (uv) names.push_back(L"uv");
        else {
            auto& list = get(get(doctor,"component"),"resources");
            for (auto& e : list) if (e.is_string()) names.push_back(wide(e.get<std::string>()));
        }
        int n = names.size() == 1 ? 0 : menu(id,names);
        if (n < 0) return;
        Text family = uv ? L"tools" : L"resources";
        auto key = names[n];
        run(name(id), [c=cli,family,key] {return c.call({family,L"plan",key});},
            [this,id,key,family,uv](Json j) {
                auto& p = j["plan"];
                Text info = key + L"   ·   " + field(p,"size") + L" bytes\n" + field(p,"url") +
                    L"\nSHA-256  " + field(p,"sha256") + L"\n\n" + field(net,"mode");
                if (get(p,"installed") == true) { note(key + L"   ✓"); return; }
                int mode = menu(id,{tr(L"本地导入",L"ローカルから導入",L"Import file"),
                    get(p,"cached") == true ? tr(L"使用缓存",L"キャッシュを使う",L"Use cache") :
                    tr(L"下载并安装",L"ダウンロードして導入",L"Download and install")});
                if (mode < 0) { note(name(Cancel)); return; }
                Args args{family,L"install",key};
                if (!mode) {
                    Text file = pick(win,uv ? zipFilter : L"Weights\0*.pt;*.onnx;*.json;*.bin\0\0");
                    if (file.empty()) { note(name(Cancel)); return; }
                    args.insert(args.end(),{L"--archive",file});
                }
                if (!ask(info)) { note(name(Cancel)); return; }
                command(id,args,mode && get(p,"cached") != true);
            });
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
