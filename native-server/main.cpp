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
        icon.hIcon=smallIcon ? smallIcon : LoadIconW(nullptr,IDI_APPLICATION);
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
        if (l && (HWND(l)==portBox || HWND(l)==proxyBox) &&
            (HIWORD(w)==EN_SETFOCUS || HIWORD(w)==EN_KILLFOCUS || HIWORD(w)==EN_CHANGE))
            InvalidateRect(win,nullptr,FALSE);
        return 0;
    case WM_TIMER: tick(); return 0;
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
        Json existing={{"nativeTray",false},{"port",19123},{"openNative",true}};
        write(app.prefs,existing);
        app.loadPreferences(read(app.prefs));
        if (app.closeAction!=CloseAction::Ask) return false;
        change(app.proxyBox,L"invalid");
        app.setAppearance(Language,1);
        app.setAppearance(Theme,2);
        if (!app.dark || app.language!=1 || !app.setCloseAction(CloseAction::Exit)) return false;
        app.language=app.theme=0;
        app.closeAction=CloseAction::Ask;
        app.loadPreferences(read(app.prefs));
        if (app.theme!=2 || app.language!=1 || app.closeAction!=CloseAction::Exit) return false;
        app.setAppearance(QuickLanguage,2);
        app.setAppearance(Theme,1);
        if (app.dark || !app.setCloseAction(CloseAction::Tray)) return false;
        existing["language"]=2;
        existing["theme"]=1;
        existing["nativeCloseAction"]="tray";
        if (read(app.prefs)!=existing || !app.setCloseAction(CloseAction::Ask)) return false;
        write(app.prefs,Json::array());
        app.setAppearance(Theme,0);
        return app.theme==1 && read(app.prefs).is_array() && app.closeAction==CloseAction::Ask;
    };
    bool ok=verify();
    fs::remove(app.prefs);
    app.prefs=original;
    app.language=app.theme=0;
    change(app.proxyBox,L"");
    app.failed=false;
    app.message.clear();
    app.log.clear();
    app.refreshTheme();
    return ok;
}
int exercise(App& app, const fs::path& output) {
    if (!checkPreferences(app)) return 48;
    if (fs::exists(app.cli.root / "scripts/server_gui/voice-changer.png") && (!app.smallIcon || !app.largeIcon))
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
    Json broken;
    broken["version"]["runtime"]="3.12.14";
    broken["error"]="doctor: missing worker";
    broken["engines"]["engines"] = Json::array({
        {{"engine_id","vcc"},{"active",true},{"can_rollback",true}},
        {{"engine_id","rvc-official"},{"active",false}}});
    app.showChecks(broken);
    app.layout({dc,96,0,{false}},900,600);
    if (IsWindowEnabled(app.controls.at(Toggle))) return 21;
    app.page=Components;
    app.layout({dc,96,0,{false}},900,600);
    for (auto id : {Install,SelectEngine,Rollback})
        if (!IsWindowEnabled(app.controls.at(id))) return 22;
    if (app.buttons.count(HybridProfile)) return 24;
    Json hybrid{{"engine_id","rvc-hybrid"},{"active",true},{"version","1.0"},
                {"hybrid_profile","cpu-compact"},{"hybrid_profiles",{"cpu","cpu-compact","ort","npu-vec"}}};
    Json checks;
    checks["doctor"]["component"] = hybrid;
    checks["engines"]["engines"] = Json::array({{{"engine_id","vcc"},{"active",false}},hybrid});
    app.showChecks(checks);
    if (app.profiles() != Args{L"cpu",L"cpu-compact",L"ort",L"npu-vec"}) return 25;
    for (int lang=0;lang<3;++lang) {
        app.language=lang;
        app.layout({dc,96,lang,{false}},900,600);
        const auto& button=app.buttons.at(HybridProfile);
        if (!button.enabled || button.label != app.name(HybridProfile) + L"   ·   cpu-compact" ||
            button.y < app.buttons.at(Fetch).y + app.buttons.at(Fetch).h || button.y + button.h > 410) return 26;
    }
    app.state={{"service_id","voice-changer-host"},{"api_version",1},{"instance_id","external"},
               {"worker",{{"state","ready"}}}};
    app.layout({dc,96,2,{false}},900,600);
    if (IsWindowEnabled(app.controls.at(HybridProfile))) return 27;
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
        if (!render(L"listening",900,600,[&](Surface s){app.layout(s,900,600,true);})) return 39;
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
            auto lang=PRIMARYLANGID(GetUserDefaultUILanguage());
            app.language=lang==LANG_CHINESE?0:lang==LANG_JAPANESE?1:2;
            app.dpi=GetDpiForSystem();
            app.dark=systemDark();
            app.inform(msg);
        });
    }
    WNDCLASSW cls{};
    cls.hInstance=instance;
    cls.lpszClassName=L"VCNativeServer";
    cls.lpfnWndProc=procedure;
    cls.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    cls.hIcon=LoadIconW(nullptr,IDI_APPLICATION);
    if (!RegisterClassW(&cls)) return 3;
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
