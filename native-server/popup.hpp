#pragma once
#include "view.hpp"

namespace vc {
// A modal dialog keeps Win32 focus, keyboard and accessibility behavior. Only
// the surface and the buttons are owner drawn, using the same palette as the panel.
struct Popup {
    int dpi,language;
    bool dark;
    Text heading,body,current;
    Args items;
    bool tray=false,confirm=false,closing=false;
    int firstChoice=0;
    bool closePrompt=false,remember=false,exitSelected=false;
    bool variantPrompt=false;
    int selectedVariant=0;
    enum CloseRow { ToTray, ExitServer, Remember, CancelClose, ApplyClose, Dismiss };
    HICON logo{}; // Borrowed from the parent for the lifetime of this popup.
    int width=274,height=0,offset=0,count=0,initialFocus=0;
    RECT anchor{};
    HWND window{};
    HBRUSH paper{};
    HFONT face{};
    static constexpr int base=100;
    static constexpr int trayWidth=220, trayHeader=36, trayRow=30, trayInset=6;
    struct alignas(DWORD) Template {
        DLGTEMPLATE dialog{WS_POPUP|WS_CLIPCHILDREN,WS_EX_TOOLWINDOW,0,0,0,0,0};
        WORD menu=0,cls=0,title=0;
    };

    Popup(int scale,int lang,bool night):dpi(scale),language(lang),dark(night) {}
    ~Popup() { if (paper) DeleteObject(paper); if (face) DeleteObject(face); }
    int px(int unit) const { return MulDiv(unit,dpi,96); }
    bool menu() const { return !closePrompt && !variantPrompt && body.empty(); }
    Text local(const wchar_t* zh,const wchar_t* ja,const wchar_t* en) const {
        return language==0?zh:language==1?ja:en;
    }
    Text applyLabel() const {
        return exitSelected?local(L"退出服务端",L"終了",L"Quit Server"):
                            local(L"收起到托盘",L"トレイに格納",L"Hide in tray");
    }
    void prepareClose() {
        closePrompt=true;
        heading=local(L"关闭窗口时",L"ウィンドウを閉じるとき",L"When closing the window");
        items={
            local(L"最小化到系统托盘\n隐藏主窗口，服务继续运行。",
                  L"トレイに格納\nウィンドウを隠し、サーバーの動作を継続します。",
                  L"Minimize to tray\nHide this window and keep the server running."),
            local(L"退出服务端\n仅停止由此窗口启动的服务，已连接的客户端会断开。",
                  L"終了\nこの画面から起動したサーバーだけを停止します。",
                  L"Quit Server\nStop only the server started from this window."),
            local(L"下次不再询问（可在设置或托盘菜单中更改）",L"次回から確認しない（設定やトレイから変更できます）",
                  L"Don’t ask again (change in Settings or the tray menu)"),
            local(L"取消",L"キャンセル",L"Cancel"),applyLabel(),local(L"关闭",L"閉じる",L"Close")};
    }
    void measure(int limit) {
        if (tray) {
            count=int(items.size());
            width=trayWidth;
            height=trayHeader+2*trayInset+trayRow*count+40;
        } else if (closePrompt) {
            width=484;
            height=344;
            count=int(items.size());
        } else if (variantPrompt) {
            count=int(items.size());
            width=544;
            height=130+(count-2)*76;
        } else if (menu()) {
            count=std::min(int(items.size()),std::clamp((limit-94)/40,1,10));
            width=274;
            height=16+40*count+(count<int(items.size())?26:0);
            auto match=std::find(items.begin(),items.end(),current);
            if (match!=items.end()) offset=std::max(0,int(match-items.begin())-count+1);
        } else {
            width=552;
            int rows=1;
            for (auto c:body) rows+=c==L'\n';
            height=std::min(limit-24,166+std::clamp(rows+int(body.size()/54),3,14)*24);
            items={local(L"确定",L"OK",L"OK")};
            if (confirm) items.push_back(local(L"取消",L"キャンセル",L"Cancel"));
            count=int(items.size());
        }
    }
    Button row(int i) const {
        const auto& text=items[offset+i];
        if (tray) {
            int y=trayHeader+trayInset+i*trayRow+(i>=firstChoice?30:0)+(i==count-1?10:0);
            return {base+i,text,trayInset,y,width-2*trayInset,trayRow,
                    i==count-1?TrayExit:text==current?TrayCurrent:TrayEntry,true};
        }
        if (closePrompt) {
            switch (i) {
            case ToTray: case ExitServer:
                return {base+i,text,20,69+i*78,width-40,70,exitSelected==(i==ExitServer)?ChoiceOn:Choice,true};
            case Remember: return {base+i,text,20,226,width-40,36,remember?CheckOn:Check,true};
            case CancelClose: return {base+i,text,width-278,286,112,40,Outline,true};
            case ApplyClose: return {base+i,text,width-156,286,136,40,exitSelected?Danger:Primary,true};
            case Dismiss: return {base+i,text,width-50,11,32,32,DialogClose,true};
            }
        }
        if (variantPrompt) {
            if (i==count-1) return {base+i,text,width-172,height-56,152,40,Primary,true};
            if (i==count-2) return {base+i,text,width-292,height-56,110,40,Outline,true};
            return {base+i,text,20,64+i*76,width-40,70,selectedVariant==i?ChoiceOn:Choice,true};
        }
        if (menu()) return {base+i,text,8,8+i*40,width-16,40,
                            text==current?MenuCurrent:MenuEntry,true};
        return {base+i,text,width-144-i*130,height-62,120,40,i?Outline:Primary,true};
    }
    void paint(Surface s,bool capture=false) const {
        auto p=s.p;
        s.box(0,0,width,height,p.paper);
        s.box(0,0,width,height,p.paper,tray?9:12,p.line);
        if (tray) {
            if (!logo || !DrawIconEx(s.dc,px(10),px(6),logo,px(24),px(24),0,nullptr,DI_NORMAL))
                s.glyph(12,8,6,p.accent);
            s.label(42,0,width-50,trayHeader,heading,p.ink,14,600);
            s.box(13,trayHeader,width-26,1,p.line);
            int y=trayHeader+trayInset+firstChoice*trayRow;
            s.box(13,y+3,width-26,1,p.line);
            s.label(16,y+5,width-32,24,local(L"关闭窗口时",L"閉じるとき",L"When closing"),p.muted,12,500);
            s.box(13,row(count-1).y-5,width-26,1,p.line);
        } else if (!menu()) {
            if (!logo || !DrawIconEx(s.dc,px(16),px(12),logo,px(34),px(34),0,nullptr,DI_NORMAL)) {
                s.box(19,15,29,29,p.tint,9);
                s.glyph(24,19,6,p.accent);
            }
            s.label(59,13,width-78,32,heading,p.ink,17,600);
            s.box(18,54,width-36,1,p.line);
            if (closePrompt) s.box(20,270,width-40,1,p.line);
        }
        if (menu() && count<int(items.size()))
            s.label(10,height-32,width-20,24,L"↑   "+std::to_wstring(offset+1)+L" – "+
                std::to_wstring(offset+count)+L"   /   "+std::to_wstring(items.size())+L"   ↓",
                p.muted,13,500,DT_CENTER);
        if (capture) {
            if (!menu() && !closePrompt && !variantPrompt) s.label(24,76,width-48,height-156,body,p.ink,15,400,DT_WORDBREAK);
            for (int i=0;i<count;++i) {
                auto b=row(i);
                s.button(b,false,false,menu() ? (current.empty()?i==0:b.style==MenuCurrent) : !closePrompt && i==count-1);
            }
        }
    }
    void move(int delta) {
        int pos=GetDlgCtrlID(GetFocus())-base;
        int selected=std::clamp(offset+pos+delta,0,int(items.size())-1);
        int first=std::clamp(offset,selected-count+1,selected);
        if (first!=offset) {
            offset=first;
            for (int i=0;i<count;++i) change(GetDlgItem(window,base+i),row(i).label);
            InvalidateRect(window,nullptr,FALSE);
        }
        SetFocus(GetDlgItem(window,base+selected-offset));
    }
    static LRESULT CALLBACK editMenu(HWND edit,UINT msg,WPARAM w,LPARAM l,UINT_PTR,DWORD_PTR data) {
        if (msg!=WM_CONTEXTMENU) return DefSubclassProc(edit,msg,w,l);
        int lang=int(data);
        Popup list(GetDpiForWindow(edit),lang&3,(lang&4)!=0);
        list.heading=L"Voice Changer Server";
        std::vector<UINT> commands;
        auto add=[&](UINT command,const Text& label) {
            list.items.push_back(label);
            commands.push_back(command);
        };
        bool writable=!(GetWindowLongW(edit,GWL_STYLE)&ES_READONLY);
        DWORD start=0,end=0;
        SendMessageW(edit,EM_GETSEL,WPARAM(&start),LPARAM(&end));
        if (writable && SendMessageW(edit,EM_CANUNDO,0,0))
            add(WM_UNDO,list.local(L"撤销",L"元に戻す",L"Undo"));
        if (writable && end>start) add(WM_CUT,list.local(L"剪切",L"切り取り",L"Cut"));
        if (end>start) add(WM_COPY,list.local(L"复制",L"コピー",L"Copy"));
        if (writable && IsClipboardFormatAvailable(CF_UNICODETEXT))
            add(WM_PASTE,list.local(L"粘贴",L"貼り付け",L"Paste"));
        add(EM_SETSEL,list.local(L"全选",L"すべて選択",L"Select all"));
        LONG x=GET_X_LPARAM(l),y=GET_Y_LPARAM(l);
        if (l==-1) GetWindowRect(edit,&list.anchor);
        else list.anchor={x,y,x,y};
        int selected=list.show(GetParent(edit));
        if (selected>=0 && IsWindow(edit)) {
            SetFocus(edit);
            SendMessageW(edit,commands[selected],0,commands[selected]==EM_SETSEL?-1:0);
        }
        return 0;
    }
    static LRESULT CALLBACK keys(HWND child,UINT msg,WPARAM w,LPARAM l,UINT_PTR,DWORD_PTR data) {
        auto& popup=*reinterpret_cast<Popup*>(data);
        if (msg==WM_GETDLGCODE && (w==VK_UP || w==VK_DOWN || w==VK_RETURN || w==VK_ESCAPE))
            return DLGC_WANTMESSAGE;
        if (msg==WM_KEYDOWN) {
            if (w==VK_RETURN) { SendMessageW(child,BM_CLICK,0,0); return 0; }
            if (w==VK_ESCAPE) { popup.finish(0); return 0; }
            if (w==VK_UP || w==VK_DOWN) { popup.move(w==VK_UP?-1:1); return 0; }
        }
        return DefSubclassProc(child,msg,w,l);
    }
    void click(int i) {
        if (variantPrompt) {
            if (i==count-2) return finish(0);
            if (i==count-1) return finish(selectedVariant+1);
            InvalidateRect(GetDlgItem(window,base+selectedVariant),nullptr,FALSE);
            selectedVariant=i;
            InvalidateRect(GetDlgItem(window,base+i),nullptr,FALSE);
            return;
        }
        if (!closePrompt) return finish(offset+i+1);
        if (i==CancelClose || i==Dismiss) return finish(0);
        if (i==ApplyClose) return finish(exitSelected?2:1);
        if (i==Remember) remember=!remember;
        else {
            exitSelected=i==ExitServer;
            items[ApplyClose]=applyLabel();
            change(GetDlgItem(window,base+ApplyClose),items[ApplyClose]);
        }
        for (int index:{ToTray,ExitServer,Remember,ApplyClose})
            InvalidateRect(GetDlgItem(window,base+index),nullptr,FALSE);
    }
    void finish(int result) {
        if (closing) return;
        closing=true;
        EndDialog(window,result);
    }
    void init(HWND hwnd) {
        window=hwnd;
        SetWindowTextW(hwnd,heading.c_str());
        MONITORINFO monitor{sizeof(monitor)};
        GetMonitorInfoW(MonitorFromRect(&anchor,MONITOR_DEFAULTTONEAREST),&monitor);
        auto area=monitor.rcWork;
        if (tray && !preview) {
            // The taskbar can be on a different display from the hidden panel.
            SetWindowPos(hwnd,nullptr,anchor.left,anchor.top,1,1,SWP_NOACTIVATE|SWP_NOZORDER);
            dpi=GetDpiForWindow(hwnd);
        }
        measure(MulDiv(area.bottom-area.top,96,dpi));
        int x=menu()?anchor.left:(anchor.left+anchor.right-px(width))/2;
        int y=menu()?anchor.bottom+px(4):(anchor.top+anchor.bottom-px(height))/2;
        if (menu() && y+px(height)>area.bottom) y=anchor.top-px(height+4);
        x=std::max<int>(area.left,std::min<int>(x,area.right-px(width)));
        y=std::max<int>(area.top,std::min<int>(y,area.bottom-px(height)));
        SetWindowPos(hwnd,tray?HWND_TOPMOST:HWND_TOP,x,y,px(width),px(height),SWP_NOACTIVATE);
        const int corner=px(tray?18:24);
        SetWindowRgn(hwnd,CreateRoundRectRgn(0,0,px(width)+1,px(height)+1,corner,corner),TRUE);
        auto module=GetModuleHandleW(nullptr);
        initialFocus=variantPrompt?selectedVariant:confirm?1:0;
        if (!menu() && !closePrompt && !variantPrompt) {
            face=font(px(15),400,language);
            paper=CreateSolidBrush(rgb(Palette{dark}.paper));
            Text text;
            for (auto c:body) {
                if (c==L'\n' && !text.empty() && text.back()!=L'\r') text+=L'\r';
                text+=c;
            }
            auto edit=CreateWindowExW(0,L"EDIT",text.c_str(),WS_CHILD|WS_VISIBLE|WS_TABSTOP|ES_MULTILINE|
                ES_READONLY|WS_VSCROLL,px(24),px(76),px(width-48),px(height-156),hwnd,nullptr,module,nullptr);
            SendMessageW(edit,WM_SETFONT,WPARAM(face),TRUE);
            SetWindowSubclass(edit,editMenu,1,language+(dark?4:0));
            ShowScrollBar(edit,SB_VERT,SendMessageW(edit,EM_GETLINECOUNT,0,0)*px(21)>px(height-156));
        }
        for (int i=0;i<count;++i) {
            auto b=row(i);
            if (b.style==MenuCurrent) initialFocus=i;
            auto child=CreateWindowExW(0,L"BUTTON",b.label.c_str(),WS_CHILD|WS_VISIBLE|WS_TABSTOP|BS_OWNERDRAW,
                px(b.x),px(b.y),px(b.w),px(b.y+b.h)-px(b.y),hwnd,HMENU(INT_PTR(b.id)),module,nullptr);
            SetWindowSubclass(child,hoverButton,1,0);
            SetWindowSubclass(child,keys,2,DWORD_PTR(this));
        }
    }
    static INT_PTR CALLBACK proc(HWND hwnd,UINT msg,WPARAM w,LPARAM l) {
        if (msg==WM_INITDIALOG) {
            auto self=reinterpret_cast<Popup*>(l);
            SetWindowLongPtrW(hwnd,DWLP_USER,l);
            self->init(hwnd);
            return FALSE;
        }
        auto self=reinterpret_cast<Popup*>(GetWindowLongPtrW(hwnd,DWLP_USER));
        if (!self) return FALSE;
        auto& p=*self;
        switch (msg) {
        case WM_WINDOWPOSCHANGED:
            if (!p.preview && (reinterpret_cast<WINDOWPOS*>(l)->flags&SWP_SHOWWINDOW))
                PostMessageW(hwnd,WM_APP+1,0,0);
            break;
        case WM_APP+1:
            if (!p.closing && IsWindowVisible(hwnd)) {
                SetForegroundWindow(hwnd);
                SetFocus(GetDlgItem(hwnd,base+p.initialFocus));
            }
            return TRUE;
        case WM_ACTIVATE:
            if (p.menu() && LOWORD(w)==WA_INACTIVE) p.finish(0);
            break;
        case WM_MOUSEWHEEL:
            if (p.menu()) p.move(GET_WHEEL_DELTA_WPARAM(w)>0?-1:1);
            return TRUE;
        case WM_CLOSE: p.finish(0); return TRUE;
        case WM_COMMAND:
            if (LOWORD(w)==IDCANCEL) p.finish(0);
            else if (LOWORD(w)>=base && LOWORD(w)<base+p.count && HIWORD(w)==BN_CLICKED)
                p.click(LOWORD(w)-base);
            return TRUE;
        case WM_CTLCOLORSTATIC:
            SetTextColor(HDC(w),rgb(Palette{p.dark}.ink));
            SetBkColor(HDC(w),rgb(Palette{p.dark}.paper));
            return INT_PTR(p.paper);
        case WM_ERASEBKGND: return TRUE;
        case WM_PAINT: {
            PAINTSTRUCT paint{};
            auto dc=BeginPaint(hwnd,&paint);
            p.paint({dc,p.dpi,p.language,{p.dark}});
            EndPaint(hwnd,&paint);
            return TRUE;
        }
        case WM_DRAWITEM: {
            if (int(w)<base || int(w)>=base+p.count) return FALSE;
            drawButton(*reinterpret_cast<DRAWITEMSTRUCT*>(l),p.row(int(w)-base),p.dpi,p.language,p.dark);
            return TRUE;
        }
        }
        return FALSE;
    }
    bool preview=false;
    bool inspectControls() {
        preview=true;
        Template data;
        auto dialog=CreateDialogIndirectParamW(GetModuleHandleW(nullptr),&data.dialog,nullptr,proc,LPARAM(this));
        if (!dialog) return false;
        bool ok=!IsWindowVisible(dialog) && count>0;
        for (int i=0;i<count;++i)
            ok=ok && content(GetDlgItem(dialog,base+i))==row(i).label;
        if (closePrompt) {
            auto press=[&](int i){SendMessageW(GetDlgItem(dialog,base+i),BM_CLICK,0,0);};
            press(ExitServer);
            press(Remember);
            ok=ok && remember && exitSelected && row(ExitServer).style==ChoiceOn &&
               row(Remember).style==CheckOn && content(GetDlgItem(dialog,base+ApplyClose))==applyLabel();
            press(Remember);
            press(ToTray);
            ok=ok && !remember && !exitSelected && row(ToTray).style==ChoiceOn;
        }
        if (variantPrompt) {
            int initial=selectedVariant;
            for (int i=0;i<count-2;++i) {
                SendMessageW(GetDlgItem(dialog,base+i),BM_CLICK,0,0);
                ok=ok && selectedVariant==i && row(i).style==ChoiceOn && !closing;
            }
            selectedVariant=initial;
        }
        DestroyWindow(dialog);
        return ok;
    }
    int show(HWND owner) {
        Template data;
        if (!menu()) {
            if (!owner || !GetWindowRect(owner,&anchor)) SystemParametersInfoW(SPI_GETWORKAREA,0,&anchor,0);
        } else owner=nullptr; // Outside clicks deactivate menus without disabling the host.
        return int(DialogBoxIndirectParamW(GetModuleHandleW(nullptr),&data.dialog,owner,proc,LPARAM(this)))-1;
    }
};
} // namespace vc
