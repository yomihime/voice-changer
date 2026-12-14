#pragma once
#include "layout.hpp"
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
    if (id == Restore) {
        ShowWindow(win,SW_RESTORE);
        SetForegroundWindow(win);
        return;
    }
    if (id == Quit) {
        if (busy()) {
            action(Restore);
            MessageBoxW(win,tr(L"请等待当前操作完成，或先取消下载。",L"実行中の操作が終わるまでお待ちください。",L"Wait for the current task or cancel the download first.").c_str(),
                        title,MB_OK | MB_ICONINFORMATION);
            return;
        }
        if (host.alive() && !ask(name(Quit) + L" ?")) return;
        host.stop();
        closing = true;
        if (!host.alive()) DestroyWindow(win);
        else EnableWindow(win,FALSE);
        return;
    }
    if (closing || !buttons.count(id) || !buttons[id].enabled) return;
    if (id == GoComponents) id = Components;
    if (id == Network) id = Settings;
    if (id >= Panel && id <= About) {
        page = id;
        tick();
        InvalidateRect(win,nullptr,FALSE);
        return;
    }
    switch (id) {
    case OpenClient:
    case ManageApps:
    case CheckUpdates:
    case GetEngine: {
        const auto task=id==GetEngine?L"engines":id==CheckUpdates?L"check":id==ManageApps?L"manage":
            client==desktop::Peer::Ready?L"open":L"download";
        if(!desktopApp.launch(task,language,port,cli.data))
            note(tr(L"无法打开 VoiceChangerCenter.exe，请重新解压完整的服务端包。",
                    L"VoiceChangerCenter.exe を開けません。サーバー一式を再展開してください。",
                    L"Cannot open VoiceChangerCenter.exe. Extract the complete server ZIP again."),true);
        nextProbe=0;
        break;
    }
    case Refresh: check(); break;
    case Toggle:
        if (host.alive()) {
            if (audio() && !ask(name(Toggle) + L" ?")) return;
            host.stop();
        } else if (hostReady && !online() && !busy()) cli.start(host,port);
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
        Text file = pick(win,zipFilter);
        if (!file.empty() && !locked()) install(file);
        break;
    }
    case Rollback:
        if (ask(name(id) + L" ?") && !locked()) command(id,{L"rollback"});
        break;
    case Fetch: recipe(); break;
    case Uv:
    case Weight: resource(id); break;
    case SelectEngine:
    case RemoveEngine: {
        Args options;
        for (auto& engine : engines)
            if (id == RemoveEngine || get(engine,"active") != true) options.push_back(field(engine,"engine_id"));
        int n = menu(id,options);
        if (n >= 0 && ask(name(id) + L"  " + options[n] + L" ?") && !locked())
            command(id,{L"engines",id == SelectEngine ? L"select" : L"uninstall",options[n]});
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
        break;
    }
    case Cancel:
        if (cancelable) { write(cancelFile,true); note(name(Cancel) + L" …"); }
        break;
    case Language: {
        int n = menu(id,{L"简体中文",L"日本語",L"English"});
        if (n >= 0) { language = n; refreshTheme(); }
        break;
    }
    case Theme: {
        int n = menu(id,{tr(L"跟随系统",L"システム",L"System"),tr(L"浅色",L"ライト",L"Light"),tr(L"深色",L"ダーク",L"Dark")});
        if (n >= 0) { theme = n; refreshTheme(); }
        break;
    }
    case CloseMode: tray = !tray; break;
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
        int n = menu(id,opts,field(scratch,key));
        if (n >= 0) scratch[key]=utf8(opts[n]);
        break;
    }
    case Save: {
        int requested = portOf(content(portBox));
        if (!requested || (requested!=port && host.alive())) throw std::runtime_error("Invalid port");
        Text proxy = content(proxyBox);
        if ((!proxy.empty() || get(scratch,"mode")=="proxy") && !proxyValid(proxy))
            throw std::runtime_error("Expected http://host:port or https://host:port without credentials");
        scratch["proxy"] = utf8(proxy);
        auto saved = read(prefs);
        if (fs::exists(prefs) && !saved.is_object()) throw std::runtime_error("Cannot read existing settings");
        saved["theme"] = theme;
        saved["language"] = language;
        saved["port"] = requested;
        saved["nativeTray"] = tray;
        saved["skipDownloads"] = true;
        write(prefs,saved);
        if (port != requested) { port=requested; watch(); }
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
    case ProjectLicense:
    case Notices: showThird = id == Notices; break;
    case ShowActions:
    case ShowHostLog: readHostLog = id == ShowHostLog; break;
    }
    InvalidateRect(win,nullptr,FALSE);
}
inline void App::tick() {
    if (closing && !host.alive()) { DestroyWindow(win); return; }
    if (!test && IsWindowVisible(win) && GetTickCount64()>=nextProbe) {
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
        auto callback = std::move(completed);
        auto future = std::move(job);
        try {
            auto result = future.get();
            if (callback) callback(std::move(result));
        } catch (const std::exception& e) { note(wide(e.what()),true); }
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
    Text view = stateKey + field(worker,"error") + field(model,"slot") +
        field(model,"device") + summary(get(model,"ready")) + progress +
        std::to_wstring(events + 2*host.alive() + 4*!!host.input.h + 8*audio() + 16*busy());
    if (view != lastView) {
        lastView = view;
        InvalidateRect(win,nullptr,FALSE);
    }
    POINT pt{};
    GetCursorPos(&pt);
    auto child = WindowFromPoint(pt);
    if (GetParent(child) != win || !GetDlgCtrlID(child)) child=nullptr;
    if (child != hovered) {
        if (hovered) InvalidateRect(hovered,nullptr,FALSE);
        if (child) InvalidateRect(child,nullptr,FALSE);
        hovered=child;
    }
    if (page == Logs || page == About) {
        Text text;
        if (page == Logs) {
            auto file = (cli.data.empty()?cli.root:cli.data) / ".runtime/launcher" /
                (L"host-" + std::to_wstring(port) + L".log");
            text = readHostLog ? tail(file) : log;
        } else text = tail(showThird ? bin / "Native-Notices.txt" : cli.root / "LICENSE");
        if (text.empty()) text = tr(L"暂无内容",L"表示する内容がありません",L"No content available");
        if (text != content(memo)) {
            change(memo,text);
            if (page == Logs) SendMessageW(memo,WM_VSCROLL,SB_BOTTOM,0);
        }
    }
}
} // namespace vc
