#include "actions.hpp"

namespace vc {
void App::trayIcon(bool show) {
    if (!show && registered) {
        notify(NIM_DELETE,&icon);
        registered=false;
    } else if (show) {
        if (registered && notify(NIM_MODIFY,&icon)) return;
        icon.cbSize=sizeof(icon);
        icon.hWnd=win;
        icon.uID=1;
        icon.uFlags=NIF_ICON | NIF_MESSAGE | NIF_TIP;
        icon.uCallbackMessage=trayMessage;
        icon.hIcon=smallIcon ? smallIcon : largeIcon;
        wcscpy_s(icon.szTip,title);
        registered=notify(NIM_ADD,&icon)!=FALSE;
        if (!registered) retryTray=GetTickCount64()+5000;
    }
}
void App::setupTray(Popup& popup,bool visible) const {
    popup.logo=largeIcon;
    popup.heading=title;
    popup.tray=true;
    popup.items={name(Restore)};
    if (visible) popup.items.push_back(name(Hide));
    popup.firstChoice=int(popup.items.size());
    auto modes=closeChoices();
    popup.current=modes[int(closeAction)];
    popup.items.insert(popup.items.end(),modes.begin(),modes.end());
    popup.items.push_back(tr(L"退出服务端",L"終了",L"Quit Server"));
}
void App::trayMenu(POINT pos) {
    Popup popup(dpi,language,dark);
    setupTray(popup,IsWindowVisible(win));
    popup.anchor={pos.x,pos.y,pos.x,pos.y};
    int n=showMenu(popup);
    if (n==-2) action(Restore);
    if (n<0) return;
    if (n<popup.firstChoice) action(n?Hide:Restore);
    else if (n==popup.count-1) action(Quit);
    else setCloseAction(CloseAction(n-popup.firstChoice));
}
void App::requestClose() {
    if (closing || menuOpen || !IsWindowVisible(win) || !IsWindowEnabled(win)) return;
    if (closeAction!=CloseAction::Ask) return closeWindow(closeAction,false);
    if (IsIconic(win)) action(Restore);
    Popup popup(dpi,language,dark);
    popup.logo=largeIcon;
    popup.prepareClose();
    int n=popup.show(win);
    if (n==0 || n==1) closeWindow(n==0?CloseAction::Tray:CloseAction::Exit,popup.remember);
}
void App::closeWindow(CloseAction mode,bool remember,bool fromTray) {
    if (closing || mode==CloseAction::Ask) return;
    if (mode==CloseAction::Tray) {
        trayIcon(true);
        if (!registered) {
            note(tr(L"托盘暂不可用，窗口已最小化到任务栏。",L"トレイを利用できないためタスクバーに最小化しました。",
                    L"Tray unavailable. Minimized to the taskbar."),true);
            ShowWindow(win,SW_MINIMIZE);
            return;
        }
        if (!remember || setCloseAction(mode)) ShowWindow(win,SW_HIDE);
        return;
    }
    if (busy()) {
        action(Restore);
        inform(tr(L"请等待当前操作完成，或先取消下载。",L"実行中の操作が終わるまでお待ちください。",L"Wait for the current task or cancel the download first."));
        return;
    }
    if (fromTray && host.alive()) {
        action(Restore);
        if (!ask(name(Quit) + L" ?")) return;
    }
    if (remember && !setCloseAction(mode)) return;
    closing=true;
    host.stop();
    if (!host.alive()) DestroyWindow(win);
    else EnableWindow(win,FALSE);
}
LRESULT App::receive(UINT msg, WPARAM w, LPARAM l) {
    if (msg == taskbar && taskbar) {
        registered=false;
        if (!closing) trayIcon(true);
        if (!registered && !IsWindowVisible(win) && !test && !closing) ShowWindow(win,SW_SHOWMINNOACTIVE);
        return 0;
    }
    switch (msg) {
    case desktop::activate: action(Restore); return 0;
    case WM_NCCALCSIZE: return 0;
    case WM_NCACTIVATE: return DefWindowProcW(win,msg,w,-1);
    case WM_NCHITTEST: {
        POINT pos{GET_X_LPARAM(l),GET_Y_LPARAM(l)};
        ScreenToClient(win,&pos);
        RECT r{};
        GetClientRect(win,&r);
        if (!IsZoomed(win)) {
            int edge=MulDiv(7,dpi,96);
            bool left=pos.x<edge, right=pos.x>=r.right-edge;
            if (pos.y<edge) return left?HTTOPLEFT:right?HTTOPRIGHT:HTTOP;
            if (pos.y>=r.bottom-edge) return left?HTBOTTOMLEFT:right?HTBOTTOMRIGHT:HTBOTTOM;
            if (left || right) return left?HTLEFT:HTRIGHT;
        }
        if (pos.y<MulDiv(80,dpi,96) && ChildWindowFromPointEx(win,pos,CWP_SKIPINVISIBLE)==win)
            return HTCAPTION;
        return HTCLIENT;
    }
    case WM_SYSCOMMAND:
        if ((w&0xfff0)==SC_KEYMENU && l==VK_SPACE) {
            POINT p{8,MulDiv(76,dpi,96)};
            ClientToScreen(win,&p);
            SendMessageW(win,WM_NCRBUTTONUP,HTCAPTION,MAKELPARAM(p.x,p.y));
            return 0;
        }
        break;
    case WM_NCRBUTTONUP:
        if (w==HTCAPTION) {
            int x=GET_X_LPARAM(l),y=GET_Y_LPARAM(l);
            int n=choose({x,y,x,y},{name(MinimizeWindow),name(MaximizeWindow),name(ClosePanel)});
            if (n>=0) action(MinimizeWindow+n);
            return 0;
        }
        break;
    case WM_GETMINMAXINFO: {
        auto* info = reinterpret_cast<MINMAXINFO*>(l);
        MONITORINFO infoMonitor{sizeof(infoMonitor)};
        if (GetMonitorInfoW(MonitorFromWindow(win,MONITOR_DEFAULTTONEAREST),&infoMonitor)) {
            auto area=infoMonitor.rcWork;
            info->ptMaxPosition={area.left-infoMonitor.rcMonitor.left,area.top-infoMonitor.rcMonitor.top};
            info->ptMaxSize={area.right-area.left,area.bottom-area.top};
        }
        info->ptMinTrackSize={MulDiv(900,dpi,96),MulDiv(600,dpi,96)};
        return 0;
    }
    case WM_DPICHANGED: {
        auto rect=reinterpret_cast<RECT*>(l);
        MONITORINFO screen{sizeof(screen)};
        GetMonitorInfoW(MonitorFromRect(rect,MONITOR_DEFAULTTONEAREST),&screen);
        auto area=screen.rcWork;
        dpi=fitDpi(HIWORD(w),area);
        int width=std::min(rect->right-rect->left,area.right-area.left);
        int height=std::min(rect->bottom-rect->top,area.bottom-area.top);
        SetWindowPos(win,nullptr,std::min(rect->left,area.right-width),std::min(rect->top,area.bottom-height),width,height,
                     SWP_NOZORDER | SWP_NOACTIVATE);
        if (face) refreshTheme();
        return 0;
    }
    case WM_SETTINGCHANGE:
        if (face) refreshTheme();
        return 0;
    case WM_SIZE:
        InvalidateRect(win,nullptr,FALSE);
        return 0;
    case WM_ERASEBKGND: return 1;
    case WM_PAINT: {
        PAINTSTRUCT paint{};
        auto dc = BeginPaint(win,&paint);
        RECT rect;
        GetClientRect(win,&rect);
        if (rect.right && rect.bottom && face) {
            Surface screen{dc,dpi,language,{dark}};
            RECT meter=screen.bounds(waitingStrip.left,waitingStrip.top,
                waitingStrip.right-waitingStrip.left,waitingStrip.bottom-waitingStrip.top);
            const auto& r=paint.rcPaint;
            const bool bar=!IsRectEmpty(&meter) && EqualRect(&meter,&r);
            const bool nav=r.left==0 && r.right==screen.px(10) && r.top==screen.px(110) && r.bottom==screen.px(545);
            if(bar || nav) {
                // No layout, child movement, or I/O on animation-only frames.
                int wpx=r.right-r.left,hpx=r.bottom-r.top;
                auto buffer=CreateCompatibleDC(dc);
                auto bits=CreateCompatibleBitmap(dc,wpx,hpx);
                auto prev=SelectObject(buffer,bits);
                SetViewportOrgEx(buffer,-r.left,-r.top,nullptr);
                Surface strip{buffer,dpi,language,{dark}};
                auto background=CreateSolidBrush(rgb(nav?strip.p.nav:page==Panel && !opening?strip.p.paper:strip.p.bg));
                FillRect(buffer,&r,background);
                DeleteObject(background);
                if(nav)indicator(strip);else track(strip);
                BitBlt(dc,r.left,r.top,wpx,hpx,buffer,r.left,r.top,SRCCOPY);
                SelectObject(buffer,prev);
                DeleteObject(bits);
                DeleteDC(buffer);
                EndPaint(win,&paint);
                return 0;
            }
            auto canvas=CreateCompatibleDC(dc);
            auto bitmap=CreateCompatibleBitmap(dc,rect.right,rect.bottom);
            auto old=SelectObject(canvas,bitmap);
            layout({canvas,dpi,language,{dark}}, MulDiv(rect.right,96,dpi),MulDiv(rect.bottom,96,dpi));
            BitBlt(dc,0,0,rect.right,rect.bottom,canvas,0,0,SRCCOPY);
            SelectObject(canvas,old);
            DeleteObject(bitmap);
            DeleteDC(canvas);
        }
        EndPaint(win,&paint);
        return 0;
    }
    case WM_DRAWITEM: {
        auto it = buttons.find(int(w));
        if (it == buttons.end()) return FALSE;
        drawButton(*reinterpret_cast<DRAWITEMSTRUCT*>(l),it->second,dpi,language,dark);
        return TRUE;
    }
    case WM_CTLCOLOREDIT:
    case WM_CTLCOLORSTATIC:
        if (brush) {
            SetTextColor(HDC(w),rgb(Palette{dark}.ink));
            SetBkColor(HDC(w),rgb(Palette{dark}.paper));
            return LRESULT(brush);
        }
        break;
    case WM_COMMAND:
        if (HIWORD(w)==BN_CLICKED && l && IsWindowVisible(HWND(l))) action(LOWORD(w));
        if (l && (HWND(l)==portBox || HWND(l)==proxyBox || HWND(l)==wanBox) &&
            (HIWORD(w)==EN_SETFOCUS || HIWORD(w)==EN_KILLFOCUS || HIWORD(w)==EN_CHANGE))
            InvalidateRect(win,nullptr,FALSE);
        return 0;
    case WM_TIMER:
        if(w==motionTimer)motionFrame();
        else if(w==1)tick();
        return 0;
    case trayMessage:
        if (w!=icon.uID || closing || menuOpen || !IsWindowEnabled(win)) return 0;
        if (l==WM_LBUTTONUP || l==WM_LBUTTONDBLCLK || l==NIN_KEYSELECT) action(Restore);
        if (l==WM_RBUTTONUP || l==WM_CONTEXTMENU) {
            POINT pos{};
            if (!GetCursorPos(&pos)) {
                RECT area{};
                SystemParametersInfoW(SPI_GETWORKAREA,0,&area,0);
                pos={area.right,area.bottom};
            }
            trayMenu(pos);
        }
        return 0;
    case WM_CLOSE:
        requestClose();
        return 0;
    case WM_DESTROY:
        KillTimer(win,motionTimer);
        KillTimer(win,1);
        trayIcon(false);
        host.stop();
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(win,msg,w,l);
}
LRESULT CALLBACK procedure(HWND window,UINT msg,WPARAM w,LPARAM l) {
    if (msg == WM_NCCREATE) {
        auto* app=static_cast<App*>(reinterpret_cast<CREATESTRUCTW*>(l)->lpCreateParams);
        SetWindowLongPtrW(window,GWLP_USERDATA,LONG_PTR(app));
        app->win=window;
    }
    auto* app=reinterpret_cast<App*>(GetWindowLongPtrW(window,GWLP_USERDATA));
    if (!app) return DefWindowProcW(window,msg,w,l);
    try { return app->receive(msg,w,l); }
    catch (const std::exception& e) { app->note(wide(e.what()),true); return 0; }
}
bool snapshot(HBITMAP bitmap,const fs::path& output,const Text& name) {
    if (output.empty()) return true;
    auto path=output/name;
    if (fs::exists(path)) return false;
    Gdiplus::Bitmap image(bitmap,nullptr);
    CLSID png{0x557cf406,0x1a04,0x11d3,{0x9a,0x73,0x00,0x00,0xf8,0x1e,0xf3,0x2e}};
    return image.Save(path.c_str(),&png,nullptr)==Gdiplus::Ok;
}
bool checkPreferences(App& app) {
    if (!app.registered || !app.taskbar || app.closeAction!=CloseAction::Ask) return false;
    auto notify=app.notify;
    app.notify=[](DWORD,NOTIFYICONDATAW*)->BOOL{return FALSE;};
    app.trayIcon(true);
    if (app.registered || !app.retryTray) return false;
    app.notify=notify;
    app.retryTray=0;
    app.tick();
    if (!app.registered) return false;
    app.registered=false;
    SendMessageW(app.win,app.taskbar,0,0);
    if (!app.registered) return false;

    auto original=app.prefs;
    app.prefs=fs::temp_directory_path()/(uuid()+L".json");
    auto verify=[&]() {
        if (read(app.prefs)!=Json::object()) return false;
        Json existing={{"nativeTray",false},{"port",19123},{"openNative",true}};
        write(app.prefs,existing);
        app.loadPreferences(read(app.prefs));
        if (app.closeAction!=CloseAction::Ask) return false;
        app.engines=Json::array({{{"engine_id","rvc-hybrid"},{"active",true},{"hybrid_cuda",true},
                                  {"hybrid_policy_version",1}}});
        HybridLaunch launch;
        if (!app.preparePolicy(launch) || read(app.prefs)!=existing || launch.policy!=L"333") return false;
        Json checks;
        checks["engines"]["engines"]=app.engines;
        checks["engines"]["engines"][0]["hybrid_precision"]=true;
        checks["scan"]["packages"]=Json::array({
            {{"kind","runtime"},{"path","runtime.zip"}},
            {{"kind","engine"},{"engine_id","rvc-hybrid"},{"path","hybrid.zip"},{"runtime_state","missing"},
             {"hybrid_variants",{"cpu","cuda"}}}});
        app.showChecks(checks);
        if (!app.hasPrecision() || !app.preparePolicy(launch) || !launch.graph || !launch.canWarmAll() ||
            read(app.prefs)!=existing || app.suggestedZip()!=L"hybrid.zip") return false;
        app.inference.graph=false;
        app.showChecks(checks);
        if (!app.preparePolicy(launch) || launch.graph || read(app.prefs)["hybridPolicy"]["graph"]!=false)
            return false;
        app.loadPreferences(read(app.prefs));
        app.showChecks(checks);
        if (app.inference.graph) return false;
        write(app.prefs,existing);
        app.loadPreferences(existing);
        app.inference.warmCpu=app.inference.warmCuda=app.inference.metrics=true;
        app.inference.warmAll=app.inference.graph=app.inference.pitchBatch=true;
        app.inference.cacheFast=true;
        app.inference.cacheVramSeconds=120;
        app.inference.slots=L"3,3";
        if (app.preparePolicy(launch) || read(app.prefs)!=existing) return false;
        app.page=Panel;
        app.inference.slots=L"3, 4";
        if (!app.preparePolicy(launch)) return false;
        existing["hybridPolicy"]={{"policy","333"},{"metrics",true},{"warmCpu",true},{"warmAll",true},
                                  {"warmCuda",true},{"graph",true},{"pitchBatch",true},{"warmSlots","3,4"},
                                  {"cacheFast",true},{"cacheVramSeconds",120}};
        app.inference={};
        app.loadPreferences(read(app.prefs));
        if (app.inference.settings()!=existing["hybridPolicy"] || app.inference.slots!=L"3,4") return false;
        app.engines[0]["hybrid_policy_version"]=0;
        if (app.preparePolicy(launch)) return false;
        app.page=Panel;
        change(app.proxyBox,L"invalid");
        if (app.languageChoice!=desktop::systemLanguage || app.language!=desktop::displayLanguage(3) ||
            desktop::displayLanguage(3,0x040c)!=1 || desktop::displayLanguage(3,0x0804)!=0 ||
            desktop::displayLanguage(3,0x0409)!=2 || desktop::displayLanguage(3,0x0411)!=1) return false;
        app.setAppearance(Language,0);
        app.setAppearance(QuickLanguage,3);
        app.loadPreferences(read(app.prefs));
        if (app.languageChoice!=3 || app.language!=desktop::displayLanguage(3) || read(app.prefs)["language"]!=3) return false;
        app.setAppearance(Language,1);
        app.setAppearance(Theme,2);
        app.setAppearance(AccentChoice,4);
        accentIndex=0;
        if (!app.dark || app.language!=1 || !app.setCloseAction(CloseAction::Exit)) return false;
        app.language=app.theme=0;
        app.closeAction=CloseAction::Ask;
        app.loadPreferences(read(app.prefs));
        if (accentIndex!=4 || app.theme!=2 || app.language!=1 || app.closeAction!=CloseAction::Exit) return false;
        app.setAppearance(QuickLanguage,2);
        app.setAppearance(Theme,1);
        if (app.dark || !app.setCloseAction(CloseAction::Tray)) return false;
        existing["language"]=2;
        existing["theme"]=1;
        existing["accent"]=4;
        existing["nativeCloseAction"]="tray";
        if (read(app.prefs)!=existing || !app.setCloseAction(CloseAction::Ask)) return false;
        app.engines[0]["hybrid_policy_version"]=1;
        // Deny replacement of this synthetic preferences file. Startup must
        // fail even though the settings can still be read.
        Handle held;
        held.h=CreateFileW(app.prefs.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,0,nullptr);
        if (held.h==INVALID_HANDLE_VALUE) return false;
        app.inference.graph=false;
        if (app.preparePolicy(launch) || !app.failed || app.page!=Policy ||
            read(app.prefs)["hybridPolicy"]!=existing["hybridPolicy"]) return false;
        held.reset();
        app.engines[0].update({{"hybrid_torch",true},{"hybrid_ort",true},{"hybrid_ov",false}});
        existing["hybridPolicy"]["runtimes"]="ov,torch";
        app.loadPreferences(existing);
        if (!app.preparePolicy(launch) || launch.runtimes!=HybridLaunch::Torch ||
            read(app.prefs)["hybridPolicy"]["runtimes"]!="torch,ov") return false;
        for (auto invalid:{"", "torch,torch", "torch,unknown", "ov"}) {
            existing["hybridPolicy"]["runtimes"]=invalid;
            app.loadPreferences(existing);
            if (app.preparePolicy(launch)) return false;
        }
        for (auto broken:{"{","null","[]","{\"hybridPolicy\":null}","{\"hybridPolicy\":{\"policy\":333}}"}) {
            std::ofstream(app.prefs,std::ios::binary)<<broken;
            app.loadPreferences(read(app.prefs));
            if (app.inference.valid() || app.preparePolicy(launch)) return false;
        }
        app.page=Panel;
        write(app.prefs,Json::array());
        app.setAppearance(Theme,0);
        return app.theme==1 && read(app.prefs).is_array() && app.closeAction==CloseAction::Ask;
    };
    bool ok=verify();
    fs::remove(app.prefs);
    app.prefs=original;
    app.engines={};
    app.packages={};
    app.doctor={};
    app.ready=false;
    app.loadPreferences(Json::object());
    app.language=app.theme=0;
    change(app.proxyBox,L"");
    app.failed=false;
    app.message.clear();
    app.log.clear();
    app.refreshTheme();
    return ok;
}
Json sharedFixture() {
    Json lanes=Json::array();
    for (int i=0;i<5;++i) {
        lanes.push_back({{"lane",i},{"slot",10+i},{"id",std::string(32,"a2c4e"[i])},
                         {"remote",i%2!=0},{"queue_ms",8.12+i},{"rtf",0.173+i*0.03},
                         {"blocks",54910+i},{"failures",i==1?1:0}});
    }
    return {{"busy",true},{"shared_active",5},{"shared_capacity",5},{"shared_switch",true},
            {"shared_reason","shared_capacity"},{"shared_pool",{{"mode","threads"},{"limit",5},
             {"lan_enabled",true},{"cpu_percent",31.27},{"gpu_percent",78.413},
             {"memory_free_mib",23899},{"vram_free_mib",8921},{"lanes",lanes}}}};
}

Json recipeFixture() {
    return {{"engine","rvc-hybrid"},{"hybrid_variants",{"cuda","ort-only","cpu","cuda-only","ov-only"}},
            {"variant","cpu"},{"count",24},{"cached",5},{"download_bytes",2345678901ULL},
            {"source_id","official"},{"mode","system"}};
}

bool checkVariants(App& app,HDC dc) {
    if (recipeVariants(recipeFixture())!=Args{L"cpu",L"ov-only",L"ort-only",L"cuda-only",L"cuda"} ||
        !recipeVariants({{"engine","rvc-hybrid"}}).empty() ||
        recipeArgs(false,L"x",L"y",{})!=Args{L"recipes",L"plan",L"--package",L"x",L"--out",L"y"} ||
        recipeArgs(true,L"x",L"y",L"cuda-only")!=Args{L"recipes",L"fetch",L"--package",L"x",
            L"--plan",L"y",L"--jobs",L"3",L"--variant",L"cuda-only"}) return false;
    const auto saved=app.inference;
    auto& engine=app.engines[1];
    auto check=[&](const char* variant,bool cuda,const Text& profiles) {
        engine["hybrid_variant"]=variant;
        engine["hybrid_cuda"]=cuda;
        app.layout({dc,96,2,{false}},900,600);
        Args vars;
        app.packagePolicy().apply(vars);
        return std::find(vars.begin(),vars.end(),L"VC_HYBRID_WARM_PROFILES="+profiles)!=vars.end() &&
            app.buttons.at(VecCuda).enabled==cuda && app.buttons.at(CudaGraph).enabled==cuda &&
            app.buttons.at(WarmAll).enabled==cuda && app.buttons.at(WarmCpu).enabled &&
            app.buttons.at(WarmCuda).enabled==(app.hybridVariant()==L"cuda");
    };
    if (!check("cpu",false,L"cpu") || !check("ov-only",false,L"cpu") ||
        !check("ort-only",false,L"ort") || !check("cuda",true,L"cpu,cuda-vec,cuda-all") ||
        !check("cuda-only",true,L"ort,cuda-all") || app.buttons.count(PitchCpu) ||
        app.buttons.count(DecoderCuda)) return false;
    app.action(VecCuda);
    if (app.inference.policy!=L"111" || app.packagePolicy().graph) return false;
    app.action(VecCpu);
    if (!app.failed || app.inference.policy!=L"111") return false;
    app.action(VecCuda);
    app.action(VecCpu);
    if (app.inference.policy!=L"222") return false;
    app.inference.policy=L"313";
    if (app.packagePolicy().policy!=L"111") return false;
    app.inference.policy=L"212";
    HybridLaunch launch;
    if (app.packagePolicy().valid() || app.preparePolicy(launch) || !app.failed) return false;
    app.action(VecCpu);
    if (app.inference.policy!=L"111") return false;
    engine["hybrid_stage_options"]=true;
    app.inference.policy=L"212";
    app.layout({dc,96,2,{false}},900,600);
    if (app.packagePolicy().policy!=L"212" || !app.buttons.count(PitchCpu) ||
        !app.buttons.count(DecoderCuda) || app.buttons.at(WarmCuda).enabled) return false;
    app.action(PitchCuda);
    if (app.packagePolicy().policy!=L"232") return false;
    engine.erase("hybrid_stage_options");
    app.inference=saved;
    app.message.clear();
    engine.erase("hybrid_variant");
    engine["hybrid_rocm"]=true;
    engine["hybrid_npu"]=true;
    engine["hybrid_ov_gpu"]=true;
    app.inference=app.defaultPolicy();
    app.layout({dc,96,2,{false}},900,600);
    if (!app.buttons.count(PitchOv) || app.packagePolicy().ovGpu!=L"111") return false;
    app.action(PitchOv);
    if (app.packagePolicy().ovGpu!=L"101" || app.inference.settings()["ovGpu"]!="101") return false;
    Args variables{L"VC_HYBRID_OV_GPU=111"};
    app.packagePolicy().apply(variables);
    if (std::count(variables.begin(),variables.end(),L"VC_HYBRID_OV_GPU=101")!=1 ||
        std::count(variables.begin(),variables.end(),L"VC_HYBRID_OV_GPU=111")) return false;
    app.action(AllowNpu);
    if (!app.packagePolicy().npu || app.inference.settings()["npu"]!=true) return false;
    app.action(AllowNpu);
    app.action(AllowRocm);
    if (!app.packagePolicy().rocm || app.inference.settings()["rocm"]!=true) return false;
    app.packagePolicy().apply(variables);
    if (std::count(variables.begin(),variables.end(),L"VC_HYBRID_ROCM=1")!=1) return false;
    engine.erase("hybrid_rocm");
    if (app.packagePolicy().rocm) return false;
    app.packagePolicy().apply(variables);
    if (std::count(variables.begin(),variables.end(),L"VC_HYBRID_ROCM=1")) return false;
    engine.erase("hybrid_npu");
    engine.erase("hybrid_ov_gpu");
    engine.update({{"hybrid_variant","torch-all"},{"hybrid_torch",true},{"hybrid_ort",true},{"hybrid_ov",true}});
    app.inference=app.defaultPolicy();
    app.layout({dc,96,2,{false}},900,600);
    if (!app.buttons.at(PermitTorch).enabled || !app.packagePolicy().launchable() ||
        app.buttons.count(PitchBatch)) return false;
    engine["hybrid_cpu_sets"]={{"auto",20},{"p",16},{"e",4}};
    app.layout({dc,96,2,{false}},900,600);
    if (!app.buttons.count(CpuPage) || app.cpuLimit(L"p")!=16 || app.cpuLimit(L"lpe")) return false;
    app.action(CpuPage);
    app.layout({dc,96,2,{false}},900,600);
    if (!app.cpuPage || !app.buttons.at(CpuHistory).enabled || !app.buttons.at(CpuFamily).enabled) return false;
    engine["hybrid_cpu_sets"]={{"auto",32},{"llc0",16},{"llc1",16}};
    app.layout({dc,96,2,{false}},900,600);
    if (!app.buttons.at(CpuFamily).enabled || app.cpuChoices()!=Args{L"auto",L"llc0",L"llc1"}) return false;
    app.inference.cpuCores=L"llc1";
    app.packagePolicy().apply(variables);
    if (app.inference.settings()["cpuCores"]!="llc1" || app.cpuLimit(L"llc1")!=16 ||
        std::count(variables.begin(),variables.end(),L"VC_HYBRID_CPU_CORES=llc1")!=1) return false;
    engine["hybrid_cpu_sets"]={{"auto",20},{"p",16},{"e",4}};
    app.action(CpuHistory);
    app.inference.cpuThreads=4;
    app.inference.cpuCores=L"p";
    app.packagePolicy().apply(variables);
    for (auto key:{L"VC_HYBRID_CPU_THREADS=4",L"VC_HYBRID_CPU_CORES=p",L"VC_HYBRID_OV_HISTORY=1"})
        if (std::count(variables.begin(),variables.end(),key)!=1) return false;
    if (app.inference.settings()["cpuThreads"]!=4 || app.inference.settings()["cpuCores"]!="p") return false;
    app.action(CpuReset);
    app.packagePolicy().apply(variables);
    if (app.inference.settings().contains("cpuThreads") || app.inference.cpuHistory ||
        std::count(variables.begin(),variables.end(),L"VC_HYBRID_CPU_CORES=p")) return false;
    app.action(CpuPage);
    engine.erase("hybrid_cpu_sets");
    engine["hybrid_preset_cache"]=true;
    app.layout({dc,96,2,{false}},900,600);
    app.action(CachePage);
    app.layout({dc,96,2,{false}},900,600);
    if (!app.cachePage || app.buttons.count(WarmCpu) || !app.buttons.at(CachePredict).enabled) return false;
    if (!app.buttons.at(CacheTime).enabled || app.buttons.at(CacheSize).enabled || app.buttons.count(CacheFast)) return false;
    app.action(CacheDisk); app.action(CacheRam); app.action(CachePredict);
    app.inference.cacheRamMiB=8192;
    app.inference.cacheVramSeconds=120;
    app.packagePolicy().apply(variables);
    if (std::count(variables.begin(),variables.end(),L"VC_HYBRID_RTX_RAM_MIB=8192")!=1 ||
        std::count(variables.begin(),variables.end(),L"VC_HYBRID_RTX_VRAM_SECONDS=120")!=1) return false;
    app.action(CacheKeep);
    app.packagePolicy().apply(variables);
    for (auto key:{L"VC_HYBRID_RTX_DISK=0",L"VC_HYBRID_RTX_RAM=1",L"VC_HYBRID_RTX_VRAM=keep",L"VC_HYBRID_PREDICT=0"})
        if (std::count(variables.begin(),variables.end(),key)!=1) return false;
    if (app.inference.settings()["cacheVram"]!="keep" ||
        std::count(variables.begin(),variables.end(),L"VC_HYBRID_RTX_VRAM_SECONDS=120")) return false;
    app.action(CacheOff);
    app.layout({dc,96,2,{false}},900,600);
    if (app.buttons.at(CachePredict).enabled || app.buttons.at(CacheTime).enabled || !app.buttons.at(CacheSize).enabled) return false;
    app.action(CachePage);
    engine.erase("hybrid_preset_cache");
    app.inference=app.defaultPolicy();
    engine["hybrid_pitch_batch"]=true;
    app.layout({dc,96,2,{false}},900,600);
    if (!app.buttons.at(PitchBatch).enabled || app.packagePolicy().pitchBatch) return false;
    app.action(PitchBatch);
    if (!app.packagePolicy().pitchBatch || app.inference.settings()["pitchBatch"]!=true) return false;
    app.packagePolicy().apply(variables);
    if (std::count(variables.begin(),variables.end(),L"VC_HYBRID_PITCH_BATCH=1")!=1) return false;
    app.action(CudaGraph);
    app.layout({dc,96,2,{false}},900,600);
    if (app.buttons.at(PitchBatch).enabled || app.packagePolicy().pitchBatch) return false;
    app.action(CudaGraph);
    app.action(PermitTorch);
    if (app.packagePolicy().pitchBatch) return false;
    app.action(PermitTorch);
    app.action(PitchCuda);
    if (app.packagePolicy().pitchBatch) return false;
    app.action(PitchCuda);
    app.layout({dc,96,2,{false}},900,600);
    app.action(PitchBatch);
    if (app.inference.pitchBatch) return false;
    engine.erase("hybrid_pitch_batch");
    app.action(PermitOrt);
    app.action(PermitOv);
    app.action(PermitTorch); // Cannot disable the only remaining runtime.
    if (!app.failed || app.inference.settings()["runtimes"]!="torch" ||
        app.packagePolicy().canWarmCpu() || !app.packagePolicy().canWarmAll()) return false;
    variables={L"vc_hybrid_runtimes=ov",L"VC_HYBRID_RUNTIMES=ort"};
    app.packagePolicy().apply(variables);
    if (variables!=Args{L"VC_HYBRID_RUNTIMES=torch",L"VC_HYBRID_POLICY=333",
                        L"VC_HYBRID_METRICS=0",L"VC_HYBRID_ACCEL=graph"}) return false;
    auto priorEngine=engine;
    engine.update({{"hybrid_variant","rtx-only"},{"hybrid_rtx_only",true},{"hybrid_torch",false},
                   {"hybrid_ort",false},{"hybrid_ov",false}});
    if (!app.packagePolicy().launchable() || app.packagePolicy().canBatch()) return false;
    variables.clear();
    app.packagePolicy().apply(variables);
    if (variables.empty() || variables.front()!=L"VC_HYBRID_RUNTIMES=rtx") return false;
    engine["hybrid_preset_cache"]=true;
    app.layout({dc,96,2,{false}},900,600);
    app.action(CachePage);
    app.layout({dc,96,2,{false}},900,600);
    if (app.buttons.count(CacheFast)) return false;
    engine["hybrid_rtx_fast"]=true;
    app.layout({dc,96,2,{false}},900,600);
    if (!app.buttons.at(CacheFast).enabled || app.inference.settings().contains("cacheFast")) return false;
    app.action(CacheFast);
    app.packagePolicy().apply(variables);
    if (app.inference.settings()["cacheFast"]!=true ||
        std::count(variables.begin(),variables.end(),L"VC_HYBRID_RTX_FAST=1")!=1) return false;
    app.action(CacheDisk);
    app.layout({dc,96,2,{false}},900,600);
    app.action(CacheFast);
    app.packagePolicy().apply(variables);
    if (app.buttons.at(CacheFast).enabled || !app.inference.cacheFast ||
        std::count(variables.begin(),variables.end(),L"VC_HYBRID_RTX_FAST=1")) return false;
    app.action(CacheDisk);
    app.action(CachePage);
    engine=priorEngine;
    app.layout({dc,96,2,{false}},900,600);
    if (app.packagePolicy().cacheFast) return false;
    app.action(CudaGraph);
    if (app.packagePolicy().launchable()) return false;
    app.action(CudaGraph);
    app.action(PitchCuda);
    if (app.packagePolicy().launchable()) return false;
    app.action(PermitOv);
    if (!app.packagePolicy().launchable() || app.packagePolicy().policy!=L"313") return false;
    app.action(PermitTorch);
    if (app.packagePolicy().policy!=L"111" || app.packagePolicy().graph) return false;
    engine["hybrid_ov"]=false;
    engine["hybrid_variant"]="torch-ort";
    app.layout({dc,96,2,{false}},900,600);
    if (app.buttons.at(PermitOv).enabled || app.packagePolicy().launchable()) return false;
    app.action(PermitOrt);
    if (!app.packagePolicy().launchable() || app.packagePolicy().runtimes!=HybridLaunch::Ort) return false;
    for (auto key:{"hybrid_variant","hybrid_torch","hybrid_ort","hybrid_ov"}) engine.erase(key);
    app.message.clear();
    app.inference=saved;
    return true;
}

bool checkSharing(App& app,HDC dc) {
    Args vars{L"vc_hybrid_parallel=streams",L"VC_HYBRID_PROFILE=cuda-vec",L"VC_HYBRID_WARM_SLOTS=99",
              L"VC_HYBRID_POLICY=111",L"VC_HYBRID_METRICS=1",L"VC_HYBRID_WARM_PROFILES=cuda-all",
              L"VC_HYBRID_ACCEL=graph",L"VC_HYBRID_RUNTIMES=ov",L"vc_hybrid_pitch_batch=1",L"vc_hybrid_rtx_fast=1",L"X=1"};
    HybridLaunch launch;
    launch.apply(vars);
    if (vars!=Args{L"X=1",L"VC_HYBRID_POLICY=333",L"VC_HYBRID_METRICS=0",L"VC_HYBRID_ACCEL=off"}) return false;
    if (!launch.setSlots(L"0， 010,2,499 ") || launch.slots!=L"0,10,2,499") return false;
    for (auto bad:{L"500",L"1,-1",L"1,",L",2",L"1,,2",L"2,02",L"1,2,3,4,5",L"1 2",L"9x"})
        if (launch.setSlots(bad)) return false;
    launch.warmCpu=launch.warmCuda=launch.warmAll=launch.metrics=launch.graph=true;
    launch.apply(vars);
    if (vars!=Args{L"X=1",L"VC_HYBRID_POLICY=333",L"VC_HYBRID_METRICS=1",
                   L"VC_HYBRID_ACCEL=graph",L"VC_HYBRID_WARM_PROFILES=cpu,cuda-vec,cuda-all",
                   L"VC_HYBRID_WARM_SLOTS=0,10,2,499"}) return false;
    if (!launch.setSlots(L"") || !launch.slots.empty()) return false;
    launch.forPackage(false).apply(vars);
    if (vars!=Args{L"X=1",L"VC_HYBRID_POLICY=111",L"VC_HYBRID_METRICS=1",
                   L"VC_HYBRID_ACCEL=off",L"VC_HYBRID_WARM_PROFILES=cpu"}) return false;
    launch.policy=L"232";
    if (launch.forPackage(false).valid()) return false;
    launch.apply(vars);
    if (vars.back()!=L"VC_HYBRID_WARM_PROFILES=cuda-vec,cuda-all") return false;
    app.page=Sharing;
    app.state["audio_session"]=sharedFixture();
    auto draw=[&](){app.layout({dc,96,2,{false}},900,600);};
    draw();
    if (!app.buttons.at(SharedLimit).enabled || !app.buttons.at(SharedLan).enabled) return false;
    for (int i=SharedStop;i<=SharedLast;++i) {
        auto& stop=app.buttons.at(i);
        if (!stop.enabled || stop.y<312 || stop.y+stop.h>536 || !sessionIdValid(stop.sessionId) ||
            content(app.controls.at(i))!=stop.label+L" #"+stop.sessionId.substr(0,8)) return false;
    }
    auto& audio=app.state["audio_session"];
    auto& pool=audio["shared_pool"];
    SharedCommand stop{app.host.instance,app.buttons.at(SharedStop).sessionId,5,true};
    SharedCommand config{app.host.instance,{},5,true};
    if (stop.route(app.state,SharedStop)!=L"shared/stop/"+stop.session ||
        config.route(app.state,SharedLan)!=L"shared/lan/0" ||
        !config.route(app.state,SharedLimit,4).empty() || !config.route(app.state,SharedLimit,6).empty()) return false;
    app.state["instance_id"]="external";
    draw();
    if (!stop.route(app.state,SharedStop).empty() || !config.route(app.state,SharedLan).empty() ||
        !config.route(app.state,SharedLimit,5).empty() ||
        app.buttons.at(SharedStop).enabled || app.buttons.at(SharedLan).enabled ||
        app.buttons.at(SharedLimit).enabled) return false;
    app.state["instance_id"]="fixture";
    pool["lanes"][0]["id"]=std::string(32,'9');
    draw();
    if (!stop.route(app.state,SharedStop).empty() || app.buttons.at(SharedStop).sessionId==stop.session) return false;
    pool["lanes"][0]["id"]="../bad";
    draw();
    if (app.buttons.at(SharedStop).enabled) return false;
    pool["lanes"]=Json::array();
    audio["shared_active"]=0;
    // A limit change must not re-enable LAN, regardless of which write wins.
    auto route=config.route(app.state,SharedLimit,4);
    pool["lan_enabled"]=false;
    if (route!=L"shared/limit/4" || config.route(app.state,SharedLimit,4)!=route ||
        !config.route(app.state,SharedLan).empty()) return false;
    config.lan=false;
    pool["limit"]=4;
    if (config.route(app.state,SharedLan)!=L"shared/lan/1" ||
        !config.route(app.state,SharedLimit,3).empty()) return false;
    auto saved=app.state["lan"];
    app.state.erase("lan");
    draw();
    if (!config.route(app.state,SharedLan).empty() || app.buttons.at(SharedLan).enabled ||
        app.buttons.count(SharedStop)) return false;
    app.state["lan"]=saved;
    app.state.erase("audio_session");
    app.page=Lan;
    return true;
}
// Render against the launcher's real package versions and sizes when available.
// A standalone EXE must also be able to run its offline self-check.
Json dependencyFixture(const fs::path& root,bool hybrid) {
    Json input=read(root/"scripts"/(hybrid?"windows-hybrid-wheels.json":"windows-cuda-wheels.json"));
    if (!input.is_array()) {
        input=Json::array();
        for (auto key:{"onnxruntime_gpu","numpy"}) input.push_back({{"filename",std::string(key)+"-1.0-test.whl"}});
        if (hybrid) for (auto key:{"onnxruntime","openvino","openvino_telemetry","flatbuffers"})
            input.push_back({{"filename",std::string(key)+"-1.0-test.whl"}});
    }
    Json pins=Json::array();
    for (const auto& pkg:input) {
        auto file=field(pkg,"filename");
        auto first=file.find(L'-'),last=file.find(L'-',first+1);
        if (first==Text::npos || last==Text::npos) continue;
        auto name=file.substr(0,first);
        std::replace(name.begin(),name.end(),L'_',L'-');
        Json profiles={"fixed"};
        if (hybrid) {
            profiles=recipeFixture()["hybrid_variants"];
            if (name==L"onnxruntime") profiles={"cpu","ort-only"};
            if (name==L"onnxruntime-gpu") profiles={"cuda","cuda-only"};
            if (name==L"openvino" || name==L"openvino-telemetry") profiles={"cpu","cuda","ov-only"};
            if (name==L"flatbuffers") profiles={"cpu","cuda","ort-only","cuda-only"};
        }
        pins.push_back({{"name",utf8(name)},{"version",utf8(file.substr(first+1,last-first-1))},
                        {"size",pkg.value("size",0.)},{"variants",profiles}});
    }
    return pins;
}
int exercise(App& app, const fs::path& output) {
    {
        std::string bytes = utf8(L"開始\n");
        Text warning = L"\x1b[0;93mONNX 音声\x1b[m\n";
        bytes.append(reinterpret_cast<const char*>(warning.data()), warning.size() * sizeof(wchar_t));
        bytes += '\0';
        bytes += "Hybrid ready | slot 10\r\n";
        change(app.memo, logText(bytes));
        if (content(app.memo) != L"開始\r\nONNX 音声\r\nHybrid ready | slot 10\r\n") return 210;
        change(app.memo, {});
    }
    const auto pins=dependencyFixture(app.cli.root,true);
    const auto fixedPins=dependencyFixture(app.cli.root,false);
    Json extended=pins;
    for (auto& pin:extended) {
        auto name=field(pin,"name");
        if (name==L"onnxruntime-gpu" || name==L"flatbuffers") {
            pin["variants"].push_back("torch-ort");
            pin["variants"].push_back("torch-all");
        }
        if (name==L"openvino" || name==L"openvino-telemetry") {
            pin["variants"].push_back("torch-ov");
            pin["variants"].push_back("torch-all");
        }
    }
    Json torch{{"name","torch"},{"version","test"}};
    for (const auto& pin:fixedPins) if (field(pin,"name")==L"torch") torch=pin;
    torch["variants"]={"torch-cuda","torch-ort","torch-ov","torch-all"};
    extended.push_back(torch);
    for (auto& pin:extended) {
        auto& variants=pin["variants"];
        Json original=variants;
        for (const auto& v:original) {
            auto id=v.get<std::string>();
            if (id.rfind("torch-",0)==0) variants.push_back("torch-rtx-"+id.substr(6));
        }
    }
    extended.push_back({{"name","tensorrt-rtx-cu13-libs"},{"version","test"},
        {"variants",{"rtx-only","torch-rtx-all","torch-rtx-cuda","torch-rtx-ort","torch-rtx-ov"}}});
    if (!checkPreferences(app)) return 48;
    if(!product::version("10.0.0.1").empty() || !product::version("C:/user").empty() ||
       product::version("1.0.0-alpha.1")!="1.0.0-alpha.1") return 104;
    auto instance=GetModuleHandleW(nullptr);
    if (!FindResourceW(instance, MAKEINTRESOURCEW(1), RT_VERSION) ||
        !FindResourceW(instance, MAKEINTRESOURCEW(IDI_VC_SERVER), RT_GROUP_ICON) ||
        GetClassLongPtrW(app.win,GCLP_HICON)!=ULONG_PTR(LoadIconW(instance,MAKEINTRESOURCEW(IDI_VC_SERVER))) ||
        !GetClassLongPtrW(app.win,GCLP_HICONSM) ||
        !app.smallIcon || !app.largeIcon || app.icon.hIcon!=app.smallIcon ||
        !SendMessageW(app.win,WM_GETICON,ICON_SMALL2,0) ||
        SendMessageW(app.win,WM_GETICON,ICON_SMALL,0)!=LRESULT(app.smallIcon) ||
        SendMessageW(app.win,WM_GETICON,ICON_BIG,0)!=LRESULT(app.largeIcon))
        return 10;
    app.cli.root = L"C:\\VoiceChanger";
    if (app.monitor || app.busy() || app.host.alive() ||
        portOf(L"0") || portOf(L"65536") || portOf(L"65535") != 65535 ||
        !proxyValid(L"http://127.0.0.1:7890") || proxyValid(L"http://user@host:80") ||
        proxyValid(L"https://example.test") || valid({{"api_version",1}})) return 11;
    Args values={L"Voice Changer",L"",L"E:\\資料 ファイル\\",L"A\"B",L"some \\\"title\\\""};
    Text command;
    for (auto& value : values) command += quote(value) + L" ";
    int argc;
    auto argv=CommandLineToArgvW(command.c_str(),&argc);
    if (!argv || Args(argv,argv+argc)!=values) return 12;
    LocalFree(argv);
    auto hit=[&](int x,int y) {
        POINT p{x,y};
        ClientToScreen(app.win,&p);
        return SendMessageW(app.win,WM_NCHITTEST,0,MAKELPARAM(p.x,p.y));
    };
    RECT rect{},client{};
    GetWindowRect(app.win,&rect);
    GetClientRect(app.win,&client);
    if (fitDpi(144,RECT{0,0,1366,720})!=115 || fitDpi(144,RECT{0,0,1920,1080})!=144 ||
        rect.right-rect.left!=client.right || rect.bottom-rect.top!=client.bottom ||
        hit(1,1)!=HTTOPLEFT || hit(client.right-1,client.bottom-1)!=HTBOTTOMRIGHT ||
        hit(260,32)!=HTCAPTION || hit(250,250)!=HTCLIENT) return 28;
    app.animate=true;
    app.markerFrom=20;app.markerTo=220;app.markerTime=100;
    if(app.markerAt(100)!=20 || app.markerAt(215)!=195 || app.markerAt(330)!=220)return 89;
    app.animate=false;
    if(app.markerAt(100)!=220)return 90;
    app.markerFrom=app.markerTo=-1;app.markerTime=0;
    auto screen=GetDC(app.win);
    auto dc=CreateCompatibleDC(screen);
    for (int lang=0;lang<3;++lang) for (bool dark : {false,true}) for (int page=Panel;page<=Lan;++page) {
        int scale = dark ? 144 : 96;
        int width = dark ? 900 : 1024;
        int height = dark ? 600 : 650;
        auto bitmap=CreateCompatibleBitmap(screen,MulDiv(width,scale,96),MulDiv(height,scale,96));
        auto old=SelectObject(dc,bitmap);
        app.page=page;
        app.language=lang;
        app.dark=dark;
        app.layout({dc,scale,lang,{dark}},width,height);
        for (auto& [id,b] : app.buttons) {
            HWND hwnd=app.controls.at(id);
            if (!hwnd || content(hwnd)!=b.label || !!IsWindowEnabled(hwnd)!=b.enabled) return 18;
        }
        app.layout({dc,scale,lang,{dark}},width,height,true);
        for (auto& [id,b] : app.buttons) {
            if (b.x<0 || b.y<0 || b.x+b.w>width || b.y+b.h>height || b.label.empty()) return 13;
            for (auto& [other,c] : app.buttons) {
                if (other!=id && b.x<c.x+c.w && c.x<b.x+b.w && b.y<c.y+c.h && c.y<b.y+b.h) return 14;
            }
        }
        if (page==Panel && app.buttons.at(Toggle).enabled) return 15;
        if (!app.buttons.at(OpenClient).enabled ||
            (page==Components && (!app.buttons.at(GetEngine).enabled || app.buttons.at(Install).enabled)) ||
            (page==About && (!app.buttons.at(ManageApps).enabled || !app.buttons.at(CheckUpdates).enabled))) return 23;
        SelectObject(dc,old);
        if (!snapshot(bitmap,output,std::to_wstring(page)+L"-"+std::to_wstring(lang)+
                      (dark?L"-dark.png":L"-light.png"))) return 17;
        DeleteObject(bitmap);
    }
    app.page=Panel;
    app.ready=app.hostReady=true;
    app.state={{"service_id","voice-changer-host"},{"api_version",1},{"instance_id","external"},
               {"worker",{{"state","failed"}}}};
    auto bitmap=CreateCompatibleBitmap(screen,900,600);
    auto old=SelectObject(dc,bitmap);
    app.layout({dc,96,0,{false}},900,600);
    for (auto id : {Toggle,Retry,WorkerStop,Restart})
        if (IsWindowEnabled(app.controls.at(id))) return 19;
    app.state={};
    app.layout({dc,96,0,{false}},900,600);
    if (!IsWindowEnabled(app.controls.at(Toggle))) return 20;
    // Exercise the actual owner-draw path. Static page captures bypass the button HWND.
    {
        const auto savedDpi=app.dpi;
        app.dpi=96;
        const auto child=app.controls.at(Toggle);
        DRAWITEMSTRUCT item{};
        item.CtlType=ODT_BUTTON;
        item.CtlID=Toggle;
        item.itemAction=ODA_DRAWENTIRE;
        item.hwndItem=child;
        item.hDC=dc;
        GetClientRect(child,&item.rcItem);
        auto sample=[&](UINT state) {
            item.itemState=state;
            SendMessageW(app.win,WM_DRAWITEM,Toggle,LPARAM(&item));
            return GetPixel(dc,8,20);
        };
        const auto idle=sample(0);
        SendMessageW(child,WM_MOUSEMOVE,0,MAKELPARAM(8,12));
        const auto hot=sample(0);
        if (idle==CLR_INVALID || hot==CLR_INVALID || idle==hot) return 44;
        for (int i=0;i<32;++i) SendMessageW(child,WM_MOUSEMOVE,0,MAKELPARAM(10+i,12));
        app.layout({dc,96,0,{false}},900,600);
        if (sample(0)!=hot || sample(ODS_FOCUS|ODS_SELECTED)!=hot) return 45;
        SendMessageW(child,WM_MOUSELEAVE,0,0);
        if (sample(0)!=idle) return 46;
        app.dpi=savedDpi;
    }
    // Drive setup from local observations only. No downloads, commands, clipboard or Host.
    {
        App setup;
        setup.win=app.win;
        setup.test=true;
        setup.notify=app.notify;
        setup.page=Components;
        if (setup.setupAction()!=PythonDownload) return 114;
        setup.ready=setup.hostReady=true;
        setup.doctor={{"component",Json::object()},{"uv_ready",false}};
        if (setup.setupAction()!=Uv) return 115;
        setup.packages=Json::array({{{"kind","runtime"},{"path","C:/test/runtime.zip"}},
                                   {{"error","invalid"},{"path","C:/test/broken.zip"}}});
        setup.doctor["uv_ready"]=true;
        if (setup.setupAction()!=GetEngine) return 116;
        setup.packages.push_back({{"path","C:/test/hybrid.zip"},{"runtime_state","available"}});
        setup.doctor["uv_ready"]=false;
        if (setup.setupAction()!=Install) return 117;
        setup.packages.back()["runtime_state"]="recipe";
        if (setup.setupAction()!=Uv) return 118;
        setup.doctor["uv_ready"]=true;
        setup.doctor["component"]={{"engine_id","rvc-hybrid"},{"version","1.16.0+private"},
            {"hybrid_variant","torch-all"},{"runtime_mode","wheels"},{"resources",{"private.bin"}}};
        setup.doctor["missing_resources"]={"private.bin"};
        if (setup.setupAction()!=Weight) return 119;
        setup.doctor["component"]["resources"]={"content_vec_500.onnx","rmvpe.onnx"};
        setup.doctor["missing_resources"]=setup.doctor["component"]["resources"];
        if (setup.missingWeightArgs()!=Args{L"content_vec_500.onnx",L"--also",L"rmvpe.onnx"}) return 126;
        setup.draw({dc,96,0,{false}},900,600);
        if (!setup.buttons.at(GetWeights).enabled ||
            setup.buttons.at(GetWeights).x+setup.buttons.at(GetWeights).w>setup.buttons.at(Weight).x ||
            setup.buttons.at(Weight).x+setup.buttons.at(Weight).w>setup.buttons.at(Import).x) return 127;
        setup.doctor["missing_resources"]=Json::array();
        if (setup.setupAction()!=Toggle) return 120;
        setup.draw({dc,96,0,{false}},900,600);
        if (setup.buttons.count(GetWeights) || !setup.missingWeightArgs().empty()) return 128;
        setup.action(GoPanel);
        if (setup.page!=Panel || setup.busy() || setup.host.alive()) return 125;
        setup.page=Components;
        setup.net={{"proxy","http://private:8090"}};
        setup.runtime=L"3.12.14-private";
        setup.release.version="0.3.0-beta.1+private";
        setup.retrySetup=Fetch;
        setup.note(L"C:/private/config.txt",true);
        auto report=setup.diagnostics();
        if (report.find(L"private")!=Text::npos || report.find(L"0.3.0-beta.1")==Text::npos ||
            report.find(L"Setup failure: dependencies")==Text::npos ||
            report.find(L"Local runtime: torch-all")==Text::npos || report.find(L"Missing weights: 0")==Text::npos)
            return 121;
        for (int lang=0;lang<3;++lang) {
            setup.language=lang;
            setup.draw({dc,96,lang,{false}},900,600);
            if (!setup.buttons.at(RetrySetup).enabled || !setup.buttons.at(CopyReport).enabled ||
                setup.buttons.at(CopyReport).x+setup.buttons.at(CopyReport).w>setup.buttons.at(RetrySetup).x)
                return 122;
        }
        setup.hostReady=false;
        if (setup.setupAction()!=Refresh) return 123;
        setup.retrySetup=Weight;
        setup.doctor["component"]["resources"]=Json::array();
        setup.draw({dc,96,0,{false}},900,600);
        if (setup.buttons.count(RetrySetup)) return 124;
    }
    Json broken;
    broken["version"]["runtime"]="3.12.14";
    broken["error"]="doctor: missing worker";
    broken["engines"]["engines"] = Json::array({
        {{"engine_id","vcc"},{"active",true},{"can_rollback",true}},
        {{"engine_id","rvc-official"},{"active",false}}});
    app.showChecks(broken);
    app.layout({dc,96,0,{false}},900,600);
    if (IsWindowEnabled(app.controls.at(Toggle)) || app.retrySetup!=Refresh) return 21;
    app.page=Components;
    app.layout({dc,96,0,{false}},900,600);
    for (auto id : {Install,SelectEngine,Rollback})
        if (!IsWindowEnabled(app.controls.at(id))) return 22;
    if (app.buttons.count(GoPolicy) || app.buttons.count(Sharing) || app.buttons.count(Policy)) return 24;
    Json hybrid{{"engine_id","rvc-hybrid"},{"active",true},{"version","1.0"},
                {"hybrid_policy_version",0},{"hybrid_cuda",false}};
    Json checks;
    checks["doctor"]["component"] = hybrid;
    checks["engines"]["engines"] = Json::array({{{"engine_id","vcc"},{"active",false}},hybrid});
    app.showChecks(checks);
    if (app.hasPolicy() || app.retrySetup) return 25;
    for (int lang=0;lang<3;++lang) {
        app.language=lang;
        app.layout({dc,96,lang,{false}},900,600);
        const auto& button=app.buttons.at(GoPolicy);
        if (!button.enabled || button.label!=app.name(Policy) ||
            button.y < app.buttons.at(Fetch).y + app.buttons.at(Fetch).h || button.y + button.h > 410) return 26;
    }
    app.action(GoPolicy);
    auto drawPolicy=[&](){app.layout({dc,96,2,{false}},900,600);};
    drawPolicy();
    if (app.page!=Policy || app.buttons.count(VecCpu) || app.buttons.count(CudaGraph) || app.buttons.count(WarmPicker)) return 49;
    app.engines[1]["hybrid_policy_version"]=1;
    drawPolicy();
    if (!app.buttons.at(WarmPicker).enabled || app.buttons.at(VecCuda).enabled ||
        app.buttons.at(WarmCuda).enabled || app.buttons.at(CudaGraph).enabled ||
        app.buttons.at(WarmAll).enabled || !app.buttons.at(WarmCpu).enabled) return 55;
    app.action(VecCpu);
    if (!app.failed || app.inference.forPackage(false).policy!=L"111") return 56;
    app.engines[1]["hybrid_cuda"]=true;
    drawPolicy();
    if (content(app.controls.at(VecCpu))==content(app.controls.at(PitchCpu)) ||
        content(app.controls.at(VecCpu))==content(app.controls.at(WarmCpu))) return 65;
    if (!app.buttons.at(CudaGraph).enabled || app.inference.graph) return 67;
    app.engines[1]["hybrid_precision"]=true;
    if (!app.defaultPolicy().graph) return 75;
    app.action(CudaGraph);
    app.action(WarmAll);
    if (!app.inference.graph || !app.inference.warmAll) return 68;
    app.action(VecCuda);
    app.action(PitchCuda);
    app.action(DecoderCuda);
    drawPolicy();
    if (app.inference.graph || app.inference.warmAll || app.buttons.at(CudaGraph).enabled) return 69;
    app.action(VecCuda);
    app.action(PitchCuda);
    app.action(DecoderCuda);
    drawPolicy();
    app.action(VecCpu);
    app.action(PitchCuda);
    app.action(DecoderCpu);
    drawPolicy();
    if (app.inference.policy!=L"212" || app.buttons.at(WarmCpu).enabled ||
        !app.buttons.at(WarmCuda).enabled) return 57;
    app.action(DecoderCuda);
    if (!app.failed || app.inference.policy!=L"212") return 58;
    app.action(VecCpu);
    app.action(DecoderCpu);
    drawPolicy();
    app.action(WarmCpu);
    app.action(WarmCuda);
    app.action(ShareLoad);
    if (app.inference.policy!=L"313" || !app.inference.metrics ||
        !app.inference.warmCpu || !app.inference.warmCuda) return 59;
    app.action(PitchCuda);
    drawPolicy();
    app.action(WarmAll);
    app.action(CudaGraph);
    app.slotRows=Json::array();
    for (int i=0;i<7;i++) app.slotRows.push_back({{"slot",i},{"name","Voice "+std::to_string(i+1)},{"format",i%2?"ONNX":"PTH"}});
    app.slotPage=true;
    drawPolicy();
    for(int i=0;i<4;i++) app.action(WarmFirst+i);
    drawPolicy();
    if (app.buttons.at(WarmFirst+4).enabled || app.inference.slots!=L"0,1,2,3") return 117;
    app.action(WarmFirst+1);
    app.action(WarmNext);
    drawPolicy();
    app.action(WarmFirst);
    if (app.inference.slots!=L"0,2,3,6") return 118;
    app.action(WarmClear);
    app.action(WarmPicker);
    drawPolicy();
    if (app.slotPage || !app.inference.slots.empty()) return 119;
    app.inference.setSlots(L"10,23");
    if (!checkVariants(app,dc)) return 70;
    app.state={{"service_id","voice-changer-host"},{"api_version",1},{"instance_id","external"},
               {"worker",{{"state","ready"}}}};
    app.layout({dc,96,2,{false}},900,600);
    if (IsWindowEnabled(app.controls.at(VecCpu)) || IsWindowEnabled(app.controls.at(ShareLoad)) ||
        IsWindowEnabled(app.controls.at(CudaGraph)) || app.buttons.at(WarmPicker).enabled) return 27;
    app.page=Lan;
    app.state["lan"]={{"ip","192.168.1.23"},{"port",19000},{"paired",true},{"server_device",true},
                      {"certificate_path","server.cer"}};
    app.layout({dc,96,2,{false}},900,600);
    for (auto id:{LanMode,DeviceAccess,CopyPair,CopyAddress,RotatePair,DisconnectLan,Certificate,SaveLan})
        if (IsWindowEnabled(app.controls.at(id))) return 29;
    auto external=app.state;
    app.state={};
    app.port=19123;
    app.overrideActive=false;
    Json settings{{"addresses",{"192.168.1.23"}},{"ip",""},{"server_device",false},
                  {"device_supported",false},{"port",19000},{"configured",false}};
    app.loadLan(settings);
    if (app.port!=19123 || app.lanChanged()) return 30;
    app.overrideActive=true;
    settings["configured"]=true;
    app.loadLan(settings);
    if (app.port!=19123) return 31;
    app.overrideActive=false;
    app.loadLan(settings);
    app.lanAction(LanMode);
    app.lanAction(DeviceAccess);
    if (app.port!=19000 || app.lanIp!=L"192.168.1.23" || app.remoteDevice || !app.lanChanged()) return 32;
    app.lanAction(LanSecurity);
    app.lanAction(WanMode);
    app.layout({dc,96,2,{false}},900,600);
    if (!app.wan || !app.useHttps || !app.requirePair || app.buttons.at(LanHttps).enabled ||
        app.buttons.at(LanPairing).enabled || !IsWindowEnabled(app.wanBox)) return 120;
    if (app.addressOf({{"wan_host","voice.example.org"},{"port",443}})!=L"https://voice.example.org:443" ||
        app.addressOf({{"ip","192.168.2.2"},{"port",19},{"https",false}})!=L"http://192.168.2.2:19") return 121;
    app.lanAction(WanMode);
    app.lanAction(LanSecurity);
    app.lan["device_supported"]=true;
    app.lanAction(DeviceAccess);
    if (!app.remoteDevice) return 33;
    app.lanAction(RevertLan);
    if (!app.lanIp.empty() || app.remoteDevice || app.lanChanged()) return 34;
    app.lanAction(LanMode);
    app.lanAction(DeviceAccess);
    app.message.clear();
    app.host.instance=L"fixture";
    // Unsignalled events stand in for handles. No process or network activity.
    app.host.process.h=CreateEventW(nullptr,TRUE,FALSE,nullptr);
    app.host.input.h=CreateEventW(nullptr,TRUE,FALSE,nullptr);
    app.state=external;
    if (app.canPair()) return 35;
    app.state["instance_id"]="fixture";
    if (!app.canPair() || app.addressOf(app.state["lan"])!=L"https://192.168.1.23:19000") return 36;
    app.layout({dc,96,2,{false}},900,600);
    for (auto id:{CopyAddress,CopyPair,RotatePair,DisconnectLan,Certificate})
        if (!IsWindowEnabled(app.controls.at(id))) return 37;
    if (IsWindowEnabled(app.portBox) || IsWindowEnabled(app.controls.at(SaveLan))) return 38;
    if (!checkSharing(app,dc)) return 50;
    SelectObject(dc,old);
    DeleteObject(bitmap);
    for (int lang=0;lang<3;++lang) for (bool night:{false,true}) {
        app.language=lang;
        app.dark=night;
        int scale=night?144:96;
        Text suffix=L"-"+std::to_wstring(lang)+(night?L"-dark.png":L"-light.png");
        auto render=[&](const Text& name,int w,int h,auto draw) {
            auto item=CreateCompatibleBitmap(screen,MulDiv(w,scale,96),MulDiv(h,scale,96));
            auto previous=SelectObject(dc,item);
            draw(Surface{dc,scale,lang,{night}});
            SelectObject(dc,previous);
            bool ok=snapshot(item,output,name+suffix);
            DeleteObject(item);
            return ok;
        };
        // Use only synthetic, non-identifying data for the localized product previews.
        {
            auto before=app.state, doctor=app.doctor;
            auto engines=app.engines;
            auto runtime=app.runtime;
            int page=app.page;
            Json example{{"engine_id","rvc-hybrid"},{"version","1.15.0"},{"active",true},
                         {"installed",true},{"hybrid_policy_version",1},{"resources",{"content_vec_500.onnx","rmvpe.onnx"}}};
            app.engines=Json::array({example});
            app.doctor={{"component",example},{"runtime","Python 3.12.14   /   uv"}};
            app.runtime=L"3.12.14";
            app.state={{"service_id","voice-changer-host"},{"api_version",1},{"instance_id","fixture"},
                       {"worker",{{"state","ready"}}},{"engines",app.engines},
                       {"model",{{"device","cuda:0"},{"name","private-name"}}}};
            if(app.diagnostics().find(L"private-name")!=Text::npos || app.diagnostics().find(L"Hybrid  1.15.0")==Text::npos)
                return 101;
            app.page=About;
            auto draw=[&](Surface s){app.layout(s,996,624,true);};
            if(!render(L"product",996,624,draw) || !app.buttons.count(CopyReport)) return 102;
            app.page=Components;
            app.state={};
            SetEvent(app.host.process.h);
            if(!render(L"setup",996,624,draw)) return 103;
            ResetEvent(app.host.process.h);
            app.page=page;
            app.state=before;
            app.doctor=doctor;
            app.engines=engines;
            app.runtime=runtime;
        }
        if (!render(L"listening",900,600,[&](Surface s){app.layout(s,900,600,true);})) return 39;
        accentIndex=4;
        app.page=Settings;
        if (!render(L"honey",900,600,[&](Surface s){app.layout(s,900,600,true);})) return 88;
        accentIndex=0;
        app.page=Panel;
        auto saved=app.state;
        app.state={};
        app.progressStart=GetTickCount64()-5300;
        if (!render(L"startup",900,600,[&](Surface s){app.layout(s,900,600,true);})) return 87;
        app.page=Policy;
        app.state={};
        SetEvent(app.host.process.h); // Simulate a stopped Host for the startup policy.
        auto policyRender=[&](Surface s){app.layout(s,900,600,true);};
        app.page=Lan;
        app.securityPage=app.wan=true;
        change(app.wanBox,L"voice.example.org");
        if (!render(L"wan",900,600,policyRender)) return 122;
        app.securityPage=app.wan=false;
        change(app.wanBox,L"");
        app.page=Policy;
        app.engines[1]["hybrid_cpu_sets"]={{"auto",20},{"p",16},{"e",4}};
        app.cpuPage=true;
        if (!render(L"cpu-settings",900,600,policyRender)) return 125;
        app.engines[1]["hybrid_cpu_sets"]={{"auto",32},{"llc0",16},{"llc1",16}};
        app.inference.cpuCores=L"llc1";
        app.inference.cpuThreads=6;
        if (!render(L"cpu-cache",900,600,policyRender)) return 127;
        app.inference.cpuCores=L"auto";
        app.inference.cpuThreads=0;
        app.cpuPage=false;
        if (!render(L"cpu-entry",900,600,policyRender)) return 126;
        app.engines[1].erase("hybrid_cpu_sets");
        app.engines[1]["hybrid_preset_cache"]=true;
        app.cachePage=true;
        app.inference.cacheRam=true;
        if (!render(L"cache",900,600,policyRender)) return 123;
        auto savedEngine=app.engines[1];
        app.engines[1].update({{"hybrid_variant","rtx-only"},{"hybrid_rtx_only",true},{"hybrid_torch",false},
                               {"hybrid_ort",false},{"hybrid_ov",false},{"hybrid_pitch_batch",false}});
        app.engines[1]["hybrid_rtx_fast"]=true;
        if (!render(L"cache-standalone",900,600,policyRender) || !app.buttons.count(CacheTime) || !app.buttons.count(CacheFast) ||
            !app.buttons.count(CachePredict) || !app.buttons.count(CacheDisk) || !app.buttons.count(CacheSize)) return 124;
        app.inference.cacheDisk=false;
        if (!render(L"cache-disabled",900,600,policyRender) || app.buttons.at(CacheFast).enabled) return 124;
        app.inference.cacheDisk=true;
        app.engines[1]=savedEngine;
        app.cachePage=app.inference.cacheRam=false;
        app.engines[1].erase("hybrid_preset_cache");
        app.slotOffset=0;
        app.slotPage=true;
        auto currentSlots=app.inference.slots;
        app.inference.setSlots(L"1,4");
        if (!render(L"picker",900,600,policyRender)) return 124;
        app.slotPage=false;
        app.inference.setSlots(currentSlots);
        app.engines[1]["hybrid_rocm"]=true;
        app.engines[1]["hybrid_npu"]=true;
        app.engines[1]["hybrid_ov_gpu"]=true;
        if (!render(L"policy",900,600,policyRender) || !app.buttons.count(AllowNpu) || !app.buttons.count(AllowRocm)) return 51;
        app.engines[1].update({{"hybrid_torch",true},{"hybrid_ort",false},{"hybrid_ov",true},{"hybrid_pitch_batch",true}});
        if (!render(L"runtime-access",900,600,policyRender)) return 112;
        for (auto key:{"hybrid_torch","hybrid_ort","hybrid_ov","hybrid_pitch_batch"}) app.engines[1].erase(key);
        app.engines[1].erase("hybrid_rocm");
        app.engines[1].erase("hybrid_npu");
        app.engines[1].erase("hybrid_ov_gpu");
        app.inference.graph=false;
        if (!render(L"graph-off",900,600,policyRender)) return 76;
        app.inference.graph=true;
        for (auto& [id,b]:app.buttons) {
            if (b.x<0 || b.y<0 || b.x+b.w>900 || b.y+b.h>600 || b.label.empty()) return 60;
            for (auto& [other,c]:app.buttons)
                if (other!=id && b.x<c.x+c.w && c.x<b.x+b.w && b.y<c.y+c.h && c.y<b.y+b.h) return 61;
        }
        Popup task(scale,lang,night);
        task.logo=app.largeIcon;
        task.task=true;
        task.heading=app.name(Fetch);
        task.started-=18000;
        showSnapshot(task,{{"current",134217728},{"total",274428118},{"stage","download"},
                           {"item","onnxruntime-gpu  ·  148,173,233 B"}});
        if (task.fraction<.48 || task.fraction>.49 || task.amount.find(L"48%")==Text::npos) return 83;
        task.cancel=[] {};
        task.details=L"12:10:01  [prepare]  19 packages · 7 cached · official\r\n"
                     L"12:10:01  [verified]  1/19  anyio  (cache, SHA-256 …)\r\n"
                     L"12:10:01  [index]  openvino\r\n12:10:02  [download]  onnxruntime-gpu";
        if (!task.inspectControls() || !render(L"install",task.width,task.height,
            [&](Surface s){task.paint(s,true);})) return 81;
        task.expanded=true;
        task.measure(600);
        if (!render(L"install-details",task.width,task.height,[&](Surface s){task.paint(s,true);})) return 82;
        app.page=Components;
        if (!render(L"engine-options",900,600,[&](Surface s){app.layout(s,900,600,true);})) return 84;
        if (!app.buttons.count(Storage)) return 110;
        app.page=Storage;
        app.storage={{"total",9000000000LL},{"bytes",{{"envs",7000000000LL},{"models",240000000}}},
            {"counts",{{"safe",4},{"unused",2},{"downloads",2},{"gpu",0}}},
            {"reclaimable",{{"safe",100000000},{"unused",40000000},{"downloads",60000000},{"gpu",0}}}};
        if (!render(L"storage",900,600,[&](Surface s){app.layout(s,900,600,true);}) ||
            !app.buttons.count(CleanSafe) || app.buttons.at(CleanGpu).enabled) return 111;
        app.storage=nullptr;
        app.page=Policy;
        auto plan=recipeFixture();
        Popup choice(scale,lang,night);
        choice.heading=app.name(Fetch)+L"   ·   RVC Hybrid  1.6.0";
        choice.setDependencies(pins,L"ort-only",true);
        if (!choice.inspectControls() || choice.selection!=L"ort-only" ||
            !render(L"components",choice.width,choice.height,[&](Surface s){choice.paint(s,true);})) return 71;
        choice.selection=L"cuda";
        if (!render(L"dependencies-all",choice.width,choice.height,[&](Surface s){choice.paint(s,true);})) return 86;
        Popup components(scale,lang,night);
        components.heading=app.name(Fetch)+L"   ·   RVC Hybrid";
        components.setDependencies(extended,L"rtx-only",false);
        if (!components.inspectControls() ||
            !render(L"runtime-install",components.width,components.height,[&](Surface s){components.paint(s,true);})) return 113;
        for (auto id:{L"VCC",L"RVC Official"}) {
            Popup required(scale,lang,night);
            required.heading=app.name(Fetch)+L"   ·   "+id+L"  1.0.0";
            required.logo=app.largeIcon;
            required.setDependencies(fixedPins,L"fixed",true);
            if (!required.inspectControls() || required.row(Popup::depStart).enabled ||
                !render(id,required.width,required.height,[&](Surface s){required.paint(s,true);})) return 85;
        }
        Popup confirm(scale,lang,night);
        confirm.heading=title;
        confirm.logo=app.largeIcon;
        confirm.confirm=true;
        confirm.body=app.recipePrompt(plan,L"C:\\Downloads\\Hybrid.zip",L"cuda-only");
        if (!confirm.inspectControls() ||
            !render(L"download",confirm.width,confirm.height,[&](Surface s){confirm.paint(s,true);})) return 72;
        app.engines[1]["hybrid_variant"]="cuda-only";
        if (!render(L"cuda-only",900,600,policyRender)) return 73;
        app.engines[1]["hybrid_stage_options"]=true;
        if (!render(L"cuda-stage",900,600,policyRender)) return 74;
        app.engines[1].erase("hybrid_stage_options");
        app.engines[1]["hybrid_cuda"]=false;
        app.engines[1]["hybrid_variant"]="ort-only";
        if (!render(L"ort-only",900,600,policyRender)) return 74;
        app.engines[1].erase("hybrid_variant");
        if (!render(L"cpu-policy",900,600,policyRender)) return 62;
        app.engines[1]["hybrid_cuda"]=true;
        app.engines[1]["hybrid_policy_version"]=0;
        if (!render(L"unsupported",900,600,policyRender)) return 63;
        app.engines[1]["hybrid_policy_version"]=1;
        ResetEvent(app.host.process.h);
        app.state=saved;
        if (!render(L"running-policy",900,600,policyRender)) return 64;
        app.state["instance_id"]="outside";
        if (!render(L"external-policy",900,600,policyRender)) return 66;
        app.state=saved;
        app.page=Sharing;
        app.state["audio_session"]=sharedFixture();
        if (!render(L"sharing",900,600,[&](Surface s){app.layout(s,900,600,true);})) return 52;
        auto& audio=app.state["audio_session"];
        audio["shared_reason"]="shared_overload";
        audio["shared_active"]=2;
        auto& pool=audio["shared_pool"];
        auto& lanes=pool["lanes"];
        lanes.erase(lanes.begin()+2,lanes.end());
        pool["mode"]="cpu";
        pool["gpu_percent"]=pool["vram_free_mib"]=nullptr;
        if (!render(L"overload",900,600,[&](Surface s){app.layout(s,900,600,true);})) return 53;
        app.state.erase("lan");
        audio["busy"]=false;
        audio["shared_reason"]="";
        audio["shared_active"]=0;
        pool["lan_enabled"]=false;
        lanes.clear();
        if (!render(L"empty",900,600,[&](Surface s){app.layout(s,900,600,true);})) return 54;
        app.state=saved;
        app.page=Lan;
        const Args names={L"tray",L"language",L"confirm",L"tray-hidden",L"close",L"close-exit"};
        for (int i=0;i<int(names.size());++i) {
            Popup popup(scale,lang,night);
            popup.logo=app.largeIcon;
            popup.heading=title;
            if (i==0 || i==3) app.setupTray(popup,i==0);
            else if (i==1) {popup.items=languages; popup.current=popup.items[lang];}
            else if (i>=4) popup.prepareClose();
            else {popup.confirm=true; popup.body=app.name(Quit)+L" ?";}
            if (!popup.inspectControls()) return 42;
            if (popup.tray && (popup.width!=220 || popup.height!=(i==0?268:238) ||
                popup.row(popup.firstChoice).style!=TrayCurrent ||
                popup.row(popup.count-1).y+popup.trayRow>popup.height)) return 47;
            if (i==5) {
                popup.remember=popup.exitSelected=true;
                popup.items[Popup::ApplyClose]=popup.applyLabel();
            }
            if (!render(names[i],popup.width,popup.height,
                        [&](Surface s){popup.paint(s,true);})) return 40;
        }
    }
    app.host.stop();
    app.host.process.reset();
    app.state={};
    bitmap=CreateCompatibleBitmap(screen,1125,750);
    old=SelectObject(dc,bitmap);
    app.language=0;
    app.layout({dc,120,0,{false}},900,600);
    if (!IsWindowEnabled(app.portBox) || !IsWindowEnabled(app.controls.at(SaveLan))) return 41;
    app.layout({dc,120,0,{false}},900,600,true);
    SelectObject(dc,old);
    if (!snapshot(bitmap,output,L"editing-0-125.png")) return 43;
    DeleteObject(bitmap);
    DeleteDC(dc);
    ReleaseDC(app.win,screen);
    return 0;
}
int mainWindow(HINSTANCE instance, int show) {
    desktop::Instance guard;
    App app;
    app.bin=app.cli.root=app.desktopApp.root;
    app.release=product::appRelease(app.bin,"server");
    int count=0, port=0;
    auto args=CommandLineToArgvW(GetCommandLineW(),&count);
    fs::path render;
    for (int i=1;i<count;++i) {
        Text key=args[i];
        if (key==L"--self-test") app.test=true;
        else if (++i >= count) return 2;
        else if (key==L"--root") app.cli.root=fs::absolute(args[i]);
        else if (key==L"--data-dir") app.cli.data=fs::absolute(args[i]);
        else if (key==L"--render-dir") render=fs::absolute(args[i]);
        else if (key==L"--port" && portOf(args[i])) port=portOf(args[i]);
        else return 2;
    }
    LocalFree(args);
    if (!app.test) {
        auto state=guard.enter(app.desktopApp);
        if(state!=desktop::Start::Run) return desktop::redirect(app.desktopApp,state,[&](const wchar_t* msg) {
            app.language=desktop::displayLanguage(desktop::systemLanguage);
            app.dpi=GetDpiForSystem();
            app.dark=systemDark();
            app.inform(msg);
        });
    }
    WNDCLASSEXW cls{};
    cls.cbSize=sizeof(cls);
    cls.hInstance=instance;
    cls.lpszClassName=L"VCNativeServer";
    cls.lpfnWndProc=procedure;
    cls.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    cls.hIcon=LoadIconW(instance,MAKEINTRESOURCEW(IDI_VC_SERVER));
    cls.hIconSm=static_cast<HICON>(LoadImageW(instance,MAKEINTRESOURCEW(IDI_VC_SERVER),
        IMAGE_ICON,GetSystemMetrics(SM_CXSMICON),GetSystemMetrics(SM_CYSMICON),LR_SHARED));
    if (!RegisterClassExW(&cls)) return 3;
    RECT area{};
    SystemParametersInfoW(SPI_GETWORKAREA,0,&area,0);
    app.dpi=fitDpi(GetDpiForSystem(),area);
    int width=std::min<int>(area.right-area.left,MulDiv(1024,app.dpi,96));
    int height=std::min<int>(area.bottom-area.top,MulDiv(650,app.dpi,96));
    constexpr DWORD frame=WS_OVERLAPPED | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX;
    if (!CreateWindowExW(0,cls.lpszClassName,title,frame | WS_CLIPCHILDREN,
                         (area.left+area.right-width)/2,(area.top+area.bottom-height)/2,
                         width,height,nullptr,nullptr,instance,&app)) return 4;
    if (app.test) app.notify=[](DWORD,NOTIFYICONDATAW* icon)->BOOL {
        return icon->hWnd && icon->hIcon && icon->uID && icon->uCallbackMessage==trayMessage;
    };
    app.init(port);
    if (app.test) {
        int code=exercise(app,render);
        DestroyWindow(app.win);
        return code;
    }
    guard.attach(app.win);
    ShowWindow(app.win,show);
    MSG message{};
    while (GetMessageW(&message,nullptr,0,0)>0) {
        if (message.message == WM_KEYDOWN) {
            if (message.wParam == VK_TAB) {
                HWND next=GetNextDlgTabItem(app.win,GetFocus(),GetKeyState(VK_SHIFT)<0);
                if (next) SetFocus(next);
                continue;
            }
            if (message.wParam == VK_RETURN && GetDlgCtrlID(GetFocus()) > 0) {
                SendMessageW(GetFocus(),BM_CLICK,0,0);
                continue;
            }
        }
        TranslateMessage(&message);
        DispatchMessageW(&message);
    }
    return 0;
}
} // namespace vc

int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,PWSTR,int show) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    Gdiplus::GdiplusStartupInput config;
    ULONG_PTR token{};
    if (Gdiplus::GdiplusStartup(&token,&config,nullptr)!=Gdiplus::Ok) return 1;
    int result=1;
    try { result=vc::mainWindow(instance,show); } catch (...) {}
    Gdiplus::GdiplusShutdown(token);
    return result;
}
