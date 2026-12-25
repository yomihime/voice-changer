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
    struct Dep {
        Text name, version;
        Json profiles;
        double bytes;
        bool has(const Text& key) const {
            auto id=utf8(key);
            return std::find(profiles.begin(),profiles.end(),id)!=profiles.end();
        }
    };
    std::vector<Dep> deps;
    Text selection, installed;
    bool dependencyPrompt() const {return !deps.empty();}
    struct MainDep { Text name,title,version; };
    std::vector<MainDep> mainDeps;
    static constexpr int detailsDeps=0, cancelDeps=1, applyDeps=2, depStart=3;
    int minDeps() const {return depStart+int(mainDeps.size());}
    int allDeps() const {return minDeps()+1;}
    bool fixed() const {return selection==L"fixed";}
    bool standaloneOption() const {return !fixed() && includes(L"tensorrt-rtx-cu13-libs",L"rtx-only");}
    bool torchOption() const {return !fixed() && includes(L"torch",L"torch-cuda");}
    Text fullVariant() const {
        if (includes(L"tensorrt-rtx-cu13-libs",L"torch-rtx-all")) return L"torch-rtx-all";
        return torchOption()?L"torch-all":L"cuda";
    }
    void setDependencies(const Json& packages,const Text& preset,bool existing) {
        selection=preset;
        if (existing) installed=preset;
        for (const auto& pkg:packages) {
            const auto& profiles=get(pkg,"variants");
            if (!profiles.is_array() || profiles.empty()) throw std::runtime_error("Missing dependency profile");
            deps.push_back({field(pkg,"name"),field(pkg,"version"),profiles,pkg.value("size",0.)});
        }
        if (deps.empty()) throw std::runtime_error("No dependency list");
        auto add=[&](const Text& key,const Text& title) {
            for (const auto& d:deps) if (d.name==key) mainDeps.push_back({key,title,d.version});
        };
        if (fixed() || torchOption()) add(L"torch",L"PyTorch  ·  CUDA");
        add(L"onnxruntime",L"ONNX Runtime  ·  CPU");
        add(L"onnxruntime-gpu",L"ONNX Runtime  ·  CUDA");
        add(L"openvino",L"OpenVINO");
        if (!fixed()) add(L"tensorrt-rtx-cu13-libs",standaloneOption()?L"TensorRT-RTX  ·  RVC v2 32/40/48 kHz F0":L"TensorRT-RTX  ·  PyTorch CUDA");
        if (fixed()) {
            add(L"torchcrepe",L"CREPE");
            add(L"torchfcpe",L"FCPE");
        }
        mainDeps.push_back({L"",local(L"基础运行库",L"基本ライブラリ",L"Core libraries"),L""});
    }
    bool includes(const Text& name,const Text& profile) const {
        if (profile.empty()) return false;
        if (name.empty()) return true;
        for (const auto& d:deps) if (d.name==name) return d.has(profile);
        return false;
    }
    Text dependencyDetails() const {
        Text result;
        for (bool included:{true,false}) {
            Text section;
            for (const auto& d:deps) if (d.has(selection)==included) {
                wchar_t size[48]{};
                swprintf_s(size,L"   ·   %.2f MiB",d.bytes/1048576.);
                section+=d.name+L"   "+d.version+size;
                if (d.name==L"flatbuffers") section+=L"   ·   ONNX Runtime";
                if (d.name==L"openvino-telemetry") section+=L"   ·   OpenVINO";
                section+=L"\n";
            }
            if (section.empty()) continue;
            result+=(included?local(L"已选依赖（含前置库）",L"選択中のパッケージと依存関係",L"Selected packages including prerequisites"):
                       local(L"\n未选择",L"\n選択外",L"\nNot selected"))+L"\n"+section;
        }
        return result;
    }
    Button depRow(int i) const {
        if (i==minDeps() || i==allDeps()) {
            bool minimum=i==minDeps();
            Text title=minimum?local(L"最小组合",L"最小構成",L"Minimum"):local(L"全部选择",L"すべて選択",L"Select all");
            return {base+i,title,width-(minimum?252:133),68,111,34,
                    selection==(minimum?L"ort-only":fullVariant())?Soft:Outline,true};
        }
        if (i==detailsDeps) return {base+i,local(L"依赖详情",L"依存関係の詳細",L"Dependency details"),
                                   22,height-57,166,38,Soft,true};
        if (i==cancelDeps) return {base+i,local(L"取消",L"キャンセル",L"Cancel"),width-286,height-57,100,38,Outline,true};
        if (i==applyDeps) return {base+i,installed==selection?
            local(L"检查并修复",L"確認と修復",L"Check & repair"):
            local(L"查看安装计划",L"導入内容を確認",L"Review plan"),width-174,height-57,152,38,Primary,true};
        const auto& d=mainDeps[i-depStart];
        bool on=includes(d.name,selection);
        bool required=fixed() || d.name.empty();
        bool present=includes(d.name,installed);
        Text status=required?local(L"必需",L"必須",L"Required"):local(L"可选",L"任意",L"Optional");
        if (d.name==L"torch" && !fixed()) status=local(L"推荐 · RVC v2 PTH",L"推奨 · RVC v2 PTH",L"Recommended · RVC v2 PTH");
        if (present && on) status=local(L"已安装",L"導入済み",L"Installed")+(required?L" · "+status:L"");
        if (present && !on) status=local(L"将停用",L"無効に変更",L"Will disable");
        if (d.name==L"onnxruntime" && includes(L"onnxruntime-gpu",selection))
            status=local(L"由 CUDA 版提供",L"CUDA 版に含まれます",L"Included with CUDA");
        if (!present && on && !installed.empty()) status=local(L"将添加",L"追加予定",L"Will add");
        return {base+i,d.title+L"\t"+d.version+L"\t"+status,22,142+(i-depStart)*42,width-44,36,
                on?CheckOn:Check,!required};
    }
    void pickDep(int i) {
        if (!depRow(i).enabled) return;
        if (i==cancelDeps) return finish(0);
        if (i==applyDeps) return finish(1);
        if (i==detailsDeps) {
            Popup detail(dpi,language,dark);
            detail.heading=depRow(i).label;
            detail.body=dependencyDetails();
            detail.logo=logo;
            detail.show(window);
            return;
        }
        if (i==minDeps()) selection=L"ort-only";
        else if (i==allDeps()) selection=fullVariant();
        else {
            auto& name=mainDeps[i-depStart].name;
            bool torch=includes(L"torch",selection);
            bool rtx=includes(L"tensorrt-rtx-cu13-libs",selection);
            bool ov=includes(L"openvino",selection);
            bool gpu=includes(L"onnxruntime-gpu",selection);
            bool cpu=includes(L"onnxruntime",selection);
            if (name==L"openvino") ov=!ov;
            if (name==L"onnxruntime-gpu") {gpu=!gpu;cpu=false;}
            // The two ORT wheels conflict. Torch combinations ship ORT CUDA, including CPU.
            if (name==L"torch") {
                torch=!torch;
                if (torch && cpu) {gpu=true;cpu=false;}
            }
            if (name==L"onnxruntime") {cpu=!cpu;gpu=false;torch=false;}
            if (name==L"tensorrt-rtx-cu13-libs") {
                rtx=!rtx;
                if (rtx && !torch && standaloneOption()) gpu=cpu=ov=false;
                else if (rtx) {torch=true;gpu=gpu||cpu;cpu=false;}
            }
            if (!torch && !ov && !gpu && !cpu) {
                if (!rtx || !standaloneOption()) return;
                selection=L"rtx-only";
            } else if (torch) selection=gpu?(ov?L"torch-all":L"torch-ort"):(ov?L"torch-ov":L"torch-cuda");
            else selection=gpu?(ov?L"cuda":L"cuda-only"):cpu?(ov?L"cpu":L"ort-only"):L"ov-only";
            if (torch && rtx) selection.insert(6,L"rtx-");
        }
        for (int k=0;k<count;++k) {
            auto b=depRow(k);
            HWND btn=GetDlgItem(window,b.id);
            change(btn,b.label);
            InvalidateRect(btn,nullptr,FALSE);
        }
        InvalidateRect(window,nullptr,FALSE);
    }
    bool task=false, expanded=false, done=false, error=false, stopping=false;
    int taskLimit=0;
    double fraction=-1;
    Text summaryLine, stage, amount, details;
    HWND viewer{};
    std::function<void()> poll, cancel;
    ULONGLONG started=GetTickCount64();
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
    bool menu() const { return !task && !closePrompt && !dependencyPrompt() && body.empty(); }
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
    void taskLabels() {
        items={expanded ? local(L"收起详情",L"詳細を隠す",L"Hide details") :
                          local(L"查看详情",L"詳細を表示",L"Show details"),
               done ? local(L"关闭",L"閉じる",L"Close") :
               stopping ? local(L"正在取消",L"中止中",L"Cancelling") :
               cancel ? local(L"取消下载",L"取得を中止",L"Cancel download") :
                        local(L"处理中",L"処理中",L"Working")};
    }
    void measure(int limit) {
        if (task) {
            taskLimit=limit;
            taskLabels();
            count=2;
            width=580;
            height=expanded?std::clamp(limit-32,302,474):214;
        } else if (tray) {
            count=int(items.size());
            width=trayWidth;
            height=trayHeader+2*trayInset+trayRow*count+40;
        } else if (closePrompt) {
            width=484;
            height=344;
            count=int(items.size());
        } else if (dependencyPrompt()) {
            width=654;
            height=222+int(mainDeps.size())*42;
            count=minDeps()+(fixed()?0:2);
        } else if (menu()) {
            count=std::min(int(items.size()),std::clamp((limit-94)/40,1,10));
            width=std::any_of(items.begin(),items.end(),[](const Text& text){return text.size()>27;})?438:274;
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
        if (dependencyPrompt()) return depRow(i);
        const auto& text=items[offset+i];
        if (task) return {base+i,text,i?width-180:22,height-58,158,38,i?(done?Primary:Outline):Soft,
                          !i || done || (cancel && !stopping)};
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
            if (dependencyPrompt()) {
                double bytes=0;
                for (const auto& d:deps) if (d.has(selection)) bytes+=d.bytes;
                wchar_t amountText[64]{};
                swprintf_s(amountText,L"   ·   %.1f MiB",bytes/1048576.);
                s.label(23,65,width-282,38,local(L"已选组件",L"選択内容",L"Selected components")+amountText,p.accent,15,600);
                s.label(23,105,width-46,25,fixed()?
                    local(L"此引擎使用固定组合。前置库随组件一起安装。",
                          L"このエンジンは固定構成です。関連ライブラリも一緒に導入します。",
                          L"This engine requires a fixed set of components. Prerequisites are included."):
                    standaloneOption()?local(L"单选 TensorRT-RTX 可免装 PyTorch。要保留 CUDA 备选，请同时勾选 PyTorch。",
                          L"TensorRT-RTX 単体でも動作します。CUDA にも切り替えるなら PyTorch を追加してください。",
                          L"TensorRT-RTX can run alone. Add PyTorch to keep CUDA as an alternative."):
                    torchOption()?local(L"PyTorch 需 NVIDIA 显卡。单选 ORT CPU 版会取消 CUDA 组件。ORT CUDA 版已含 CPU。",
                          L"PyTorch は NVIDIA 専用。ORT CPU 版を選ぶと CUDA が外れます。ORT CUDA 版は CPU にも対応。",
                          L"PyTorch needs NVIDIA. ORT CPU replaces CUDA components. ORT CUDA includes CPU."):
                    local(L"至少选择一种运行时。CUDA 版已包含 CPU 支持，前置库会自动配套。",
                          L"ランタイムを 1 つ以上選択。CUDA 版は CPU にも対応し、依存関係は自動選択されます。",
                          L"Select at least one runtime. CUDA includes CPU support. Prerequisites are included."),p.muted,13);
                s.box(22,134,width-44,1,p.line);
                s.box(22,height-75,width-44,1,p.line);
            }
            if (task) {
                const int span=width-48;
                auto accent=error?p.red:done?p.green:p.accent;
                s.label(24,65,220,26,stage,error?p.red:p.ink,16,600);
                s.label(246,65,width-270,26,amount,p.muted,14,500,DT_RIGHT);
                s.box(24,99,span,9,p.disabled,4);
                if (fraction<0 && !done) {
                    int phase=int((GetTickCount64()-started)%2400);
                    int x=int((span-104)*std::abs(phase-1200)/1200.);
                    s.box(24+x,99,104,9,accent,4);
                } else if (fraction>0) s.box(24,99,std::max(8,int(span*fraction)),9,accent,4);
                s.label(24,115,span,29,summaryLine,p.muted,14);
                if (expanded) {
                    s.box(22,151,width-44,height-226,p.paper,9,p.line);
                    if (capture) s.label(34,160,width-68,height-245,details,p.ink,14,400,DT_WORDBREAK);
                }
            }
        }
        if (menu() && count<int(items.size()))
            s.label(10,height-32,width-20,24,L"↑   "+std::to_wstring(offset+1)+L" – "+
                std::to_wstring(offset+count)+L"   /   "+std::to_wstring(items.size())+L"   ↓",
                p.muted,13,500,DT_CENTER);
        if (capture) {
            if (!task && !menu() && !closePrompt && !dependencyPrompt()) s.label(24,76,width-48,height-156,body,p.ink,15,400,DT_WORDBREAK);
            for (int i=0;i<count;++i) {
                auto b=row(i);
                s.button(b,false,false,menu() ? (current.empty()?i==0:b.style==MenuCurrent) : !closePrompt && !dependencyPrompt() && i==count-1);
            }
        }
    }
    void move(int delta) {
        int pos=GetDlgCtrlID(GetFocus())-base;
        if (dependencyPrompt()) {
            for (int step=1;step<=count;++step) {
                int dest=(pos+step*delta+count)%count;
                if (depRow(dest).enabled) {SetFocus(GetDlgItem(window,base+dest));break;}
            }
            return;
        }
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
    void refreshTask(bool resize=false) {
        if (resize) {
            measure(taskLimit);
            MONITORINFO mon{sizeof(mon)};
            GetMonitorInfoW(MonitorFromWindow(window,MONITOR_DEFAULTTONEAREST),&mon);
            int y=std::max<int>(mon.rcWork.top,std::min<int>((anchor.top+anchor.bottom-px(height))/2,
                                                            mon.rcWork.bottom-px(height)));
            RECT rect{};
            GetWindowRect(window,&rect);
            SetWindowPos(window,nullptr,rect.left,y,px(width),px(height),SWP_NOACTIVATE|SWP_NOZORDER);
            SetWindowRgn(window,CreateRoundRectRgn(0,0,px(width)+1,px(height)+1,px(24),px(24)),TRUE);
            if (expanded) MoveWindow(viewer,px(33),px(160),px(width-66),px(height-245),TRUE);
            ShowWindow(viewer,expanded?SW_SHOWNA:SW_HIDE);
        }
        taskLabels();
        for (int i=0;i<2;++i) {
            auto b=row(i);
            HWND child=GetDlgItem(window,base+i);
            change(child,b.label);
            if (resize) MoveWindow(child,px(b.x),px(b.y),px(b.w),px(b.h),TRUE);
            EnableWindow(child,b.enabled);
            InvalidateRect(child,nullptr,FALSE);
        }
        InvalidateRect(window,nullptr,FALSE);
    }
    void setDetails(const Text& value) {
        if (details==value) return;
        bool follow=!expanded || details.empty();
        SCROLLINFO scroll{sizeof(scroll),SIF_ALL};
        if (GetScrollInfo(viewer,SB_VERT,&scroll))
            follow=follow || scroll.nPos+int(scroll.nPage)>=scroll.nMax-1;
        DWORD a=0,b=0;
        SendMessageW(viewer,EM_GETSEL,WPARAM(&a),LPARAM(&b));
        auto top=SendMessageW(viewer,EM_GETFIRSTVISIBLELINE,0,0);
        details=value;
        SendMessageW(viewer,WM_SETREDRAW,FALSE,0);
        SetWindowTextW(viewer,details.c_str());
        SendMessageW(viewer,EM_SETSEL,a,b);
        SendMessageW(viewer,EM_LINESCROLL,0,follow && a==b?100000:top);
        SendMessageW(viewer,WM_SETREDRAW,TRUE,0);
        if (!expanded) ShowWindow(viewer,SW_HIDE);
        InvalidateRect(viewer,nullptr,TRUE);
    }
    void click(int i) {
        if (task) {
            if (!i) { expanded=!expanded; refreshTask(true); }
            else if (done) finish(1);
            else if (cancel && !stopping) {
                try {cancel(); stopping=true;}
                catch (const std::exception& e) {
                    setDetails(details+wide(e.what())+L"\r\n");
                    expanded=true;
                    refreshTask(true);
                    return;
                }
                refreshTask();
            }
            return;
        }
        if (dependencyPrompt()) return pickDep(i);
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
        if (closing || (task && !done)) return;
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
        initialFocus=dependencyPrompt()?(fixed()?applyDeps:depStart):confirm?1:0;
        if (task) {
            face=font(px(14),400,language);
            paper=CreateSolidBrush(rgb(Palette{dark}.paper));
            viewer=CreateWindowExW(0,L"EDIT",details.c_str(),WS_CHILD|WS_TABSTOP|ES_MULTILINE|ES_READONLY|
                WS_VSCROLL,0,0,0,0,hwnd,nullptr,module,nullptr);
            SendMessageW(viewer,WM_SETFONT,WPARAM(face),TRUE);
            SetWindowSubclass(viewer,editMenu,1,language+(dark?4:0));
            if (poll) SetTimer(hwnd,2,120,nullptr);
        }
        if (!task && !menu() && !closePrompt && !dependencyPrompt()) {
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
            if (!b.enabled) EnableWindow(child,FALSE);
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
        case WM_TIMER:
            if (w==2 && p.task && !p.done && p.poll) p.poll();
            return TRUE;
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
            if (p.task) {
                auto mem=CreateCompatibleDC(dc);
                auto bmp=CreateCompatibleBitmap(dc,p.px(p.width),p.px(p.height));
                auto old=SelectObject(mem,bmp);
                p.paint({mem,p.dpi,p.language,{p.dark}});
                BitBlt(dc,0,0,p.px(p.width),p.px(p.height),mem,0,0,SRCCOPY);
                SelectObject(mem,old);
                DeleteObject(bmp);
                DeleteDC(mem);
            } else p.paint({dc,p.dpi,p.language,{p.dark}});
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
        if (task) {
            auto press=[&](int i){SendMessageW(GetDlgItem(dialog,base+i),BM_CLICK,0,0);};
            press(0);
            ok=ok && expanded && content(viewer)==details;
            auto original=details;
            setDetails(original+L"uv pip check\r\n");
            ok=ok && content(viewer)==details;
            setDetails(original);
            press(0);
            finish(0);
            ok=ok && !expanded && !closing;
            press(1);
            ok=ok && stopping && !IsWindowEnabled(GetDlgItem(dialog,base+1));
            stopping=false;
            done=true;
            refreshTask();
            ok=ok && IsWindowEnabled(GetDlgItem(dialog,base+1));
            done=false;
            taskLabels();
        }
        if (dependencyPrompt()) {
            auto initial=selection;
            auto press=[&](int i){SendMessageW(GetDlgItem(dialog,base+i),BM_CLICK,0,0);};
            ok=ok && dependencyDetails().find(deps.front().name)!=Text::npos;
            if (!fixed()) {
                press(minDeps());
                ok=ok && selection==L"ort-only" && !includes(L"openvino-telemetry",selection);
                press(allDeps());
                ok=ok && selection==fullVariant() && includes(L"flatbuffers",selection) &&
                    includes(L"openvino-telemetry",selection) && !includes(L"onnxruntime",selection);
                int cpu=depStart;
                if (standaloneOption()) {
                    const int rtx=depStart+4;
                    press(minDeps());
                    press(rtx);
                    ok=ok && selection==L"rtx-only";
                    press(depStart);
                    ok=ok && selection==L"torch-rtx-cuda";
                    press(depStart);
                    ok=ok && selection==L"rtx-only";
                    press(allDeps());
                    press(rtx);
                    ok=ok && selection==L"torch-all";
                }
                if (torchOption()) {
                    ++cpu;
                    press(cpu+1);
                    ok=ok && selection==L"torch-ov";
                    press(cpu+2);
                    ok=ok && selection==L"torch-cuda";
                    press(cpu+1);
                    ok=ok && selection==L"torch-ort";
                    press(cpu+2);
                    ok=ok && selection==L"torch-all";
                }
                press(cpu);
                ok=ok && selection==L"cpu";
                press(cpu);
                ok=ok && selection==L"ov-only" && !includes(L"flatbuffers",selection);
                press(cpu+1);
                press(cpu+2);
                ok=ok && selection==L"cuda-only" && !closing;
            }
            selection=initial;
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
