#include "actions.hpp"

namespace vc {
void App::trayIcon(bool show) {
    if (test) return;
    if (!show && registered) {
        Shell_NotifyIconW(NIM_DELETE,&icon);
        registered=false;
    } else if (show && !registered) {
        icon.cbSize=sizeof(icon);
        icon.hWnd=win;
        icon.uID=1;
        icon.uFlags=NIF_ICON | NIF_MESSAGE | NIF_TIP;
        icon.uCallbackMessage=trayMessage;
        icon.hIcon=smallIcon ? smallIcon : LoadIconW(nullptr,IDI_APPLICATION);
        wcscpy_s(icon.szTip,title);
        registered=Shell_NotifyIconW(NIM_ADD,&icon)!=FALSE;
    }
}
LRESULT App::receive(UINT msg, WPARAM w, LPARAM l) {
    if (msg == taskbar && taskbar) {
        registered=false;
        if (!IsWindowVisible(win)) { trayIcon(true); if (!registered) action(Restore); }
        return 0;
    }
    switch (msg) {
    case desktop::activate: action(Restore); return 0;
    case WM_GETMINMAXINFO: {
        auto* info = reinterpret_cast<MINMAXINFO*>(l);
        RECT rect{0,0,MulDiv(900,dpi,96),MulDiv(600,dpi,96)};
        AdjustWindowRectExForDpi(&rect,WS_OVERLAPPEDWINDOW,FALSE,0,dpi);
        info->ptMinTrackSize = {rect.right-rect.left,rect.bottom-rect.top};
        return 0;
    }
    case WM_DPICHANGED: {
        dpi=HIWORD(w);
        auto rect=reinterpret_cast<RECT*>(l);
        SetWindowPos(win,nullptr,rect->left,rect->top,rect->right-rect->left,rect->bottom-rect->top,
                     SWP_NOZORDER | SWP_NOACTIVATE);
        refreshTheme();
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
        auto b = it->second;
        b.x=b.y=0;
        auto* d=reinterpret_cast<DRAWITEMSTRUCT*>(l);
        POINT pos;
        GetCursorPos(&pos);
        ScreenToClient(d->hwndItem,&pos);
        Surface{d->hDC,dpi,language,{dark}}.button(b,PtInRect(&d->rcItem,pos)!=FALSE,
             (d->itemState & ODS_SELECTED)!=0,(d->itemState & ODS_FOCUS)!=0);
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
        return 0;
    case WM_TIMER: tick(); return 0;
    case trayMessage:
        if (l == WM_LBUTTONUP) action(Restore);
        if (l == WM_RBUTTONUP) {
            POINT pos;
            GetCursorPos(&pos);
            auto popup=CreatePopupMenu();
            AppendMenuW(popup,MF_STRING,Restore,name(Restore).c_str());
            AppendMenuW(popup,MF_STRING,Quit,name(Quit).c_str());
            SetForegroundWindow(win);
            int selected=TrackPopupMenu(popup,TPM_RETURNCMD | TPM_NONOTIFY,pos.x,pos.y,0,win,nullptr);
            DestroyMenu(popup);
            PostMessageW(win,WM_NULL,0,0);
            if (selected) action(selected);
        }
        return 0;
    case WM_CLOSE:
        if (tray) {
            trayIcon(true);
            if (registered) { ShowWindow(win,SW_HIDE); return 0; }
        }
        action(Quit);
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
int exercise(App& app, const fs::path& output) {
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
    auto screen=GetDC(app.win);
    auto dc=CreateCompatibleDC(screen);
    for (int lang=0;lang<3;++lang) for (bool dark : {false,true}) for (int page=Panel;page<=About;++page) {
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
        if (!output.empty()) {
            auto path=output / (std::to_wstring(page) + L"-" + std::to_wstring(lang) +
                                (dark?L"-dark.png":L"-light.png"));
            if (fs::exists(path)) return 16;
            Gdiplus::Bitmap image(bitmap,nullptr);
            CLSID png{0x557cf406,0x1a04,0x11d3,{0x9a,0x73,0x00,0x00,0xf8,0x1e,0xf3,0x2e}};
            if (image.Save(path.c_str(),&png,nullptr)!=Gdiplus::Ok) return 17;
        }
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
    SelectObject(dc,old);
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
        if(state!=desktop::Start::Run) return desktop::redirect(app.desktopApp,state);
    }
    WNDCLASSW cls{};
    cls.hInstance=instance;
    cls.lpszClassName=L"VCNativeServer";
    cls.lpfnWndProc=procedure;
    cls.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    cls.hIcon=LoadIconW(nullptr,IDI_APPLICATION);
    if (!RegisterClassW(&cls)) return 3;
    app.dpi=GetDpiForSystem();
    RECT rect{0,0,MulDiv(1024,app.dpi,96),MulDiv(650,app.dpi,96)};
    AdjustWindowRectExForDpi(&rect,WS_OVERLAPPEDWINDOW,FALSE,0,app.dpi);
    if (!CreateWindowExW(0,cls.lpszClassName,title,WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN,CW_USEDEFAULT,
                         CW_USEDEFAULT,rect.right-rect.left,rect.bottom-rect.top,nullptr,nullptr,instance,&app)) return 4;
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
