#pragma once
#include "layout.hpp"
#include "lan.hpp"
namespace vc {
inline bool proxyValid(const Text& value) {
    URL_COMPONENTS info{};
    info.dwStructSize = sizeof(info);
    info.dwHostNameLength = info.dwUserNameLength = info.dwPasswordLength =
        info.dwUrlPathLength = info.dwExtraInfoLength = DWORD(-1);
    if (!WinHttpCrackUrl(value.c_str(), 0, 0, &info) || !info.dwHostNameLength ||
        info.dwUserNameLength || info.dwPasswordLength || info.dwExtraInfoLength ||
        info.dwUrlPathLength > 1 || value.find_first_of(L"\\@ \r\n\t") != Text::npos) return false;
    Text tail = value.substr(value.rfind(L':') + 1);
    if (!tail.empty() && tail.back() == L'/') tail.pop_back();
    return portOf(tail) == info.nPort && info.nPort != 0;
}

inline void App::action(int id) {
    if (closing) return;
    if (id == Restore) {
        if (!IsWindowEnabled(win)) { SetForegroundWindow(GetLastActivePopup(win)); return; }
        ShowWindow(win,IsIconic(win) ? SW_RESTORE : SW_SHOW);
        SetForegroundWindow(win);
        return;
    }
    if (id == Quit) return closeWindow(CloseAction::Exit,false,true);
    if (id == Hide) return closeWindow(CloseAction::Tray,false);
    if (!buttons.count(id) || !buttons[id].enabled) return;
    if (id==RetrySetup) {
        if (page!=Components || locked() || !buttons.count(retrySetup) || !buttons.at(retrySetup).enabled) return;
        id=retrySetup;
    }
    if (id == GoPanel) id = Panel;
    if (id == GoComponents) id = Components;
    if (id == Network) id = Settings;
    if (id == GoLan) id = Lan;
    if (id == GoPolicy) id = Policy;
    if (id==Storage || id==ScanStorage) {
        if (locked()) return;
        page=Storage;
        storage=nullptr;
        command(ScanStorage,{L"storage",L"scan"},false,[this](Json report){
            storage=report.at("storage");
        });
        InvalidateRect(win,nullptr,FALSE);
        return;
    }
    if (id>=CleanSafe && id<=CleanGpu) {
        auto token=field(storage,"token");
        if (locked() || token.empty()) return;
        const char* scope=id==CleanSafe?"safe":id==CleanUnused?"unused":id==CleanDownloads?"downloads":"gpu";
        auto estimate=amount(get(get(storage,"reclaimable"),scope));
        Text prompt=name(id)+L"   ·   "+estimate+L"\n\n";
        if (id==CleanGpu)
            prompt+=tr(L"清理后首次推理可能变慢。",L"次回の初回推論に時間がかかる場合があります。",L"The next inference may take longer.");
        else {
            if (id==CleanSafe)
                prompt+=name(CleanDownloads)+L"  +  "+name(CleanUnused)+L"\n";
            if (id!=CleanUnused)
                prompt+=tr(L"离线重装可能需要重新获取依赖。\n",L"再インストール時に再取得が必要な場合があります。\n",L"Reinstalling may require downloading files again.\n");
            prompt+=tr(L"保留模型、设置、已安装及回滚版本。",L"モデル、設定、現行版と復元用の版は保持します。",L"Models, settings, installed and rollback versions are kept.");
        }
        if (!ask(prompt+tr(L"\n确认永久删除？",L"\n完全に削除しますか？",L"\nPermanently delete these files?")) || locked()) return;
        storage=nullptr;
        command(id,{L"storage",L"clean",L"--scope",wide(scope),L"--token",token},false,[this](Json){
            if (page==Storage) command(ScanStorage,{L"storage",L"scan"},false,[this](Json report){
                storage=report.at("storage");
            });
        });
        return;
    }
    if (id >= Panel && id <= Policy) {
        cachePage=false; cpuPage=false; slotPage=false; securityPage=false;
        if(id==About) aboutTab=Overview;
        page = id;
        tick();
        InvalidateRect(win,nullptr,FALSE);
        return;
    }
    if (id>=SharedLimit && id<=SharedLast) return sharingAction(id);
    if (id>=AccentChoice && id<=AccentLast) return setAppearance(AccentChoice,id-AccentChoice);
    if (id>=VecCpu && id<=ShareLoad) return policyAction(id);
    switch (id) {
    case MinimizeWindow: ShowWindow(win,SW_MINIMIZE); break;
    case MaximizeWindow: ShowWindow(win,IsZoomed(win) ? SW_RESTORE : SW_MAXIMIZE); break;
    case ClosePanel: PostMessageW(win,WM_CLOSE,0,0); return;
    case LanSecurity: case LanHttps: case LanPairing: case WanMode: case TlsCert: case TlsKey: case TlsAuto:
    case LanMode: case LanIp: case DeviceAccess: case RevertLan: case SaveLan:
    case CopyAddress: case CopyPair: case RotatePair: case DisconnectLan: case Certificate:
        lanAction(id);
        break;
    case OpenClient:
    case ManageApps:
    case CheckUpdates:
    case GetEngine: {
        if(centerLaunch.active())break;
        const auto task=id==GetEngine?L"engines":id==CheckUpdates?L"check":id==ManageApps?L"manage":
            client==desktop::Peer::Ready?L"open":L"download";
        if(centerLaunch.begin(false,task,language,port,cli.data,desktopApp.root))opening=id;
        else
            note(tr(L"无法打开 update.exe，请重新解压完整的服务端包。",
                    L"update.exe を開けません。サーバー一式を再展開してください。",
                    L"Cannot open update.exe. Extract the complete server ZIP again."),true);
        break;
    }
    case Converter:
        if (!locked() && ask(tr(
            L"安装独立的 PTH → ONNX 转换器？\n\n仅导入 RVC PTH 时需要。将从选定的 PyPI 源下载最多约 149 MiB 的 CPU 依赖。原始模型会保留。",
            L"PTH → ONNX 変換環境を導入しますか？\n\nRVC PTH の読み込み時のみ必要です。選択した PyPI から CPU 用パッケージを最大約 149 MiB 取得します。元のモデルは保持されます。",
            L"Install PTH → ONNX conversion?\n\nOnly needed for RVC PTH imports. Downloads up to 149 MiB of CPU packages from the selected PyPI source. Original models are kept.")) && !locked())
            command(id,{L"converter",L"install"},true);
        break;
    case Refresh: check(); break;
    case Toggle:
        if (host.alive()) {
            if (audio() && !ask(name(Toggle) + L" ?")) return;
            host.stop();
        } else if (hostReady && !online() && !busy()) {
            if (lanChanged()) {
                page = Lan;
                note(tr(L"请先保存或撤销网络更改。",L"ネットワークの変更を保存または破棄してください。",
                        L"Save or discard your network changes first."),true);
            } else {
                const auto saved = field(lan,"port");
                if (saved.empty() || get(lan,"invalid")==true) {
                    page=Lan;
                    note(tr(L"请刷新并保存网络设置。",L"ネットワーク設定を更新して保存してください。",
                            L"Refresh and save the network settings."),true);
                    break;
                }
                HybridLaunch launch;
                if (isHybrid() && !preparePolicy(launch)) break;
                progressStart=GetTickCount64();
                const Text revision=field(lan,"revision");
                cli.start(host,port,saved+L","+(lanIp.empty()?L"off":lanIp)+(remoteDevice?L",1":L",0")+
                          (revision.empty()?Text{}:L","+revision),
                          hasPolicy() ? &launch : nullptr);
            }
        }
        break;
    case WorkerStop:
    case Retry:
    case Restart:
        if (host.owns(state) && !busy() && !audio()) {
            Text op = id == Retry ? L"start" : id == WorkerStop ? L"stop" : L"restart";
            run(L"Worker   " + name(id),[p=port,owner=host.instance,op] {
                Connection(p).control(owner,op);
                return Json();
            },[this,id](Json){ note(L"Worker   " + name(id) + L"   ✓"); });
        }
        break;
    case Folder: {
        auto dir = cli.data.empty() ? cli.root : cli.data;
        if (!fs::is_directory(dir)) dir = cli.root;
        ShellExecuteW(win,L"explore",dir.c_str(),nullptr,nullptr,SW_SHOWNORMAL);
        break;
    }
    case Install: {
        Text file = pick(win,zipFilter,false,false,suggestedZip());
        if (!file.empty() && !locked()) install(file);
        break;
    }
    case Rollback: {
        Args options, ids;
        for (auto& engine : engines) {
            if (get(engine,"can_rollback") != true) continue;
            options.push_back(engineTitle(engine) + L"  →  " + field(engine,"previous_version"));
            ids.push_back(field(engine,"engine_id"));
        }
        int n = options.size() == 1 ? 0 : menu(id,options);
        if (n >= 0 && ask(name(id) + L"  " + options[n] + L" ?") && !locked())
            command(id,{L"rollback",L"--engine",ids[n]});
        break;
    }
    case Fetch: chooseDependencies(); break;
    case GetWeights: getMissingWeights(); break;
    case Uv:
    case Weight: resource(id); break;
    case SelectEngine:
    case RemoveEngine: {
        Args options, ids;
        for (auto& engine : engines)
            if (id == RemoveEngine || get(engine,"active") != true) {
                options.push_back(engineTitle(engine));
                ids.push_back(field(engine,"engine_id"));
            }
        int n = menu(id,options);
        if (n >= 0 && ask(name(id) + L"  " + options[n] + L" ?") && !locked())
            command(id,{L"engines",id == SelectEngine ? L"select" : L"uninstall",ids[n]});
        break;
    }
    case Export:
    case Import: {
        Text file = pick(win,zipFilter,id==Export);
        if (!file.empty() && ask(name(id) + L" ?\n\n" + file) && !locked())
            command(id,{L"bundle",id == Export ? L"export" : L"import",
                        id == Export ? L"--out" : L"--package",file});
        break;
    }
    case Repair: repairing = !repairing; break;
    case PythonDownload:
    case PythonFile:
    case PythonLocal: {
        if (locked()) return;
        Text file, method = L"Download";
        if (id != PythonDownload) {
            method = id == PythonFile ? L"Import" : L"Existing";
            file = pick(win,id == PythonFile ? L"CPython\0*.tar.gz\0\0" : L"Python\0python.exe\0\0");
            if (file.empty()) return;
        } else {
            if (get(net,"mode") == "proxy" && !proxyValid(field(net,"proxy")))
                throw std::runtime_error("Configure a valid proxy first");
            file.clear();
        }
        if (!ask(name(id) + L" ?\n\n" + (file.empty() ?
            L"CPython 3.12.14  /  21.98 MB\nAstral   ·   " + field(net,"python") + L"   ·   " + field(net,"mode") :
            file))) return;
        if (id == PythonDownload) {
            fs::create_directories(work);
            cancelFile = work / (uuid() + L".cancel");
            progressFile = work / (uuid() + L".json");
            cancelable = true;
        }
        run(name(id),[c=cli,file,method,settings=net,cancel=cancelFile,path=progressFile] {
            c.setup(method,file,settings,cancel,path);
            return Json();
        },[this](Json){check();});
        trackTask(id,name(id));
        break;
    }
    case Cancel:
        if (cancelable) { write(cancelFile,true); note(name(Cancel) + L" …"); }
        break;
    case QuickLanguage:
    case Language: {
        const auto options=languageChoices();
        setAppearance(id,menu(id,options,options[languageChoice]));
        break;
    }
    case Theme: {
        auto options=themes();
        setAppearance(id,menu(id,options,options[theme]));
        break;
    }
    case CloseMode: {
        auto options=closeChoices();
        int n=menu(id,options,options[int(closeAction)]);
        if (n>=0) setCloseAction(CloseAction(n));
        break;
    }
    case Mode:
    case PythonSource:
    case UvSource:
    case IndexSource: {
        Args opts;
        const char* key;
        if (id == Mode) { key="mode"; opts={L"system",L"direct",L"proxy"}; }
        else if (id == PythonSource) { key="python"; opts={L"official",L"github",L"ustc",L"nju"}; }
        else if (id == UvSource) { key="uv"; opts={L"official",L"astral"}; }
        else { key="pypi"; opts={L"official",L"tuna",L"ustc",L"aliyun",L"sjtu",L"kakao"}; }
        Args labels;
        for (const auto& value:opts) labels.push_back(downloadLabel(value));
        int n = menu(id,labels,downloadLabel(field(scratch,key)));
        if (n >= 0) scratch[key]=utf8(opts[n]);
        break;
    }
    case Save: {
        Text proxy = content(proxyBox);
        if ((!proxy.empty() || get(scratch,"mode")=="proxy") && !proxyValid(proxy)) {
            note(tr(L"请在「仅代理」下修正代理地址，例如 http://127.0.0.1:7890，不含账号密码。",
                    L"「プロキシのみ」で認証情報を含まないアドレスを入力してください。例 http://127.0.0.1:7890",
                    L"Correct the address under Proxy only. Use e.g. http://127.0.0.1:7890 without credentials."),true);
            if (IsWindowEnabled(proxyBox)) SetFocus(proxyBox);
            break;
        }
        scratch["proxy"] = utf8(proxy);
        if (!ready) {
            write(work.parent_path() / "downloads.json",scratch);
            net = scratch;
            note(name(Save) + L"   ✓");
        } else {
            Args args{L"settings",L"set"};
            for (auto key : {"mode","proxy","python","uv","pypi"})
                args.insert(args.end(),{L"--"+wide(key),field(scratch,key)});
            command(Save,args,false,[this](Json j){net=j["settings"];});
        }
        break;
    }
    case Overview:
    case ProjectLicense:
    case Notices: aboutTab=id; tick(); break;
    case CopyReport:
        if(copyText(win,diagnostics())) note(tr(L"已复制诊断信息",L"診断情報をコピーしました",L"Diagnostics copied"));
        else note(tr(L"无法复制，请重试",L"コピーできません。もう一度お試しください",L"Could not copy. Try again."),true);
        break;
    case ProjectHome: case ClientHome: case HybridHome: case UserGuide: case ReportIssue:
        if(reinterpret_cast<INT_PTR>(ShellExecuteW(win,L"open",product::url(id-ProjectHome,language),nullptr,nullptr,SW_SHOWNORMAL))<=32)
            note(tr(L"无法打开浏览器",L"ブラウザーを開けません",L"Could not open browser"),true);
        break;
    case ShowActions:
    case ShowHostLog: readHostLog = id == ShowHostLog; tick(); break;
    }
    InvalidateRect(win,nullptr,FALSE);
}
inline void App::tick() {
    if (taskOpen) return;
    if (closing && !host.alive()) { DestroyWindow(win); return; }
    if (!registered && !closing && GetTickCount64()>=retryTray) trayIcon(true);
    if(auto ok=centerLaunch.poll()) {
        if(!*ok)
            note(tr(L"无法打开 update.exe，请重新解压完整的服务端包。",
                    L"update.exe を開けません。サーバー一式を再展開してください。",
                    L"Cannot open update.exe. Extract the complete server ZIP again."),true);
        else if(opening==GetEngine)
            note(tr(L"下载完成后，点击「检查组件」，再用「安装引擎 ZIP」选择依赖。",
                    L"取得後に「構成を確認」を押し、「ZIP から導入」で依存関係を選んでください。",
                    L"After downloading, click Check setup, then Install ZIP to select dependencies."));
        opening=0;
        InvalidateRect(win,nullptr,FALSE);
    }
    if (!test && !opening && IsWindowVisible(win) && GetTickCount64()>=nextProbe) {
        nextProbe=GetTickCount64()+1500;
        const auto stateNow=desktopApp.peer();
        if(client!=stateNow) {client=stateNow;InvalidateRect(win,nullptr,FALSE);}
    }
    if (host.process.h && !host.alive()) {
        DWORD code = 0;
        GetExitCodeProcess(host.process.h,&code);
        host.process.reset();
        host.stop();
        host.instance.clear();
        note(code ? tr(L"服务启动失败或意外退出，请检查端口与日志。",L"サーバーが異常終了しました。ポートとログを確認してください。",L"Server failed. Check the port and log.") :
                    tr(L"服务已停止",L"停止しました",L"Server stopped"),code != 0);
    }
    if (busy() && job.wait_for(0ms) == std::future_status::ready) {
        if (cancelable) {
            std::error_code ec;
            fs::remove(progressFile,ec);
            fs::remove(cancelFile,ec);
            progress.clear();
            cancelable = false;
        }
        const bool wasChecking=checking;
        checking=false;
        auto callback = std::move(completed);
        auto future = std::move(job);
        try {
            auto result = future.get();
            if (callback) callback(std::move(result));
        } catch (const std::exception& e) {
            if (wasChecking) retrySetup=Refresh;
            note(wide(e.what()),true);
        }
    }
    if (cancelable) {
        auto current = read(progressFile);
        progress = L"    " + field(current,"current",L"0") + L" / " + field(current,"total",L"0") + L" B";
    }
    if (monitor) {
        state = monitor->latest(events);
        Text key = field(state,"instance_id") + field(get(state,"worker"),"state");
        if (key != stateKey) {
            stateKey=key;
            if (online()) {
                auto& worker = get(state,"worker");
                log += L"Host   PID " + field(state,"pid") + L"   /   Worker   " +
                       field(worker,"state") + L"   " + field(worker,"error") + L"\r\n";
            }
        }
    }
    // Event frames include changing telemetry counters. Only repaint values
    // that appear on the current panel, and leave idle edit controls alone.
    auto& worker = get(state,"worker");
    auto& model = get(state,"model");
    Text view = stateKey + field(worker,"error") + startupStage() + field(model,"slot") +
        field(model,"device") + summary(get(model,"ready")) + summary(get(state,"lan")) + progress +
        std::to_wstring(events + 2*host.alive() + 4*!!host.input.h + 8*audio() + 16*busy());
    if (page==Sharing) view+=summary(get(state,"audio_session"));
    else view+=poolOf(state).is_object()?L"pool":L"";
    if (!startupStage().empty() && IsWindowVisible(win) && !IsIconic(win)) {
        if (!progressStart) progressStart=GetTickCount64();
        // Redraw only the progress area between actual state changes.
        RECT r{MulDiv(211,dpi,96),MulDiv(173,dpi,96),0,MulDiv(225,dpi,96)};
        RECT clientArea{};
        GetClientRect(win,&clientArea);
        r.right=clientArea.right;
        if (page!=Panel) {
            r.top=clientArea.bottom-MulDiv(64,dpi,96);
            r.bottom=clientArea.bottom;
        }
        InvalidateRect(win,&r,FALSE);
    } else if (startupStage().empty()) progressStart=0;
    if (view != lastView) {
        lastView = view;
        InvalidateRect(win,nullptr,FALSE);
    }
    if (page == Logs || (page == About && aboutTab!=Overview)) {
        Text text;
        if (page == Logs) {
            auto file = (cli.data.empty()?cli.root:cli.data) / ".runtime/launcher" /
                (L"host-" + std::to_wstring(port) + L".log");
            text = readHostLog ? tail(file, true) : log;
        } else if (aboutTab==ProjectLicense) {
            text = tail(cli.root / "LICENSE");
            auto extra = tail(cli.root / "LICENSE-NOTICE");
            if (!extra.empty()) text += L"\r\n\r\nLICENSE-NOTICE\r\n"+extra;
        } else {
            text = tail(bin / "Native-Notices.txt");
            auto rvc = tail(cli.root / "third_party/rvc/LICENSE");
            if (!rvc.empty()) text += L"\r\n\r\nRVC\r\n"+rvc;
        }
        if (text.empty()) text = tr(L"暂无内容",L"表示する内容がありません",L"No content available");
        if (text != content(memo)) {
            change(memo,text);
            if (page == Logs) SendMessageW(memo,WM_VSCROLL,SB_BOTTOM,0);
        }
    }
}
} // namespace vc
