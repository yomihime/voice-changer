#pragma once
#include "sharing.hpp"
#include "policy.hpp"
#include "recipes.hpp"

namespace vc {
inline void App::indicator(Surface s) const {
    if(markerTo>=0)s.box(4,markerAt(GetTickCount64()),4,22,s.p.tone.light,2);
}
inline void App::track(Surface s) const {
    if(IsRectEmpty(&waitingStrip))return;
    const auto& r=waitingStrip; // logical coordinates
    int width=r.right-r.left, h=r.bottom-r.top;
    double phase=animate ? .5-.5*std::cos(double(GetTickCount64()%1400)*(6.283185307/1400.)) : .5;
    s.box(r.left,r.top,width,h,s.p.tint,h/2);
    s.box(r.left+int((width-width/4)*phase),r.top,width/4,h,s.p.accent,h/2);
}
inline void App::scheduleMotion() {
    bool active=animate && IsWindowVisible(win) && !IsIconic(win) &&
        (markerAt(GetTickCount64())!=markerTo || !IsRectEmpty(&waitingStrip));
    if(active==ticking)return;
    if(active)ticking=SetTimer(win,motionTimer,16,nullptr)!=0;
    else { KillTimer(win,motionTimer);ticking=false; }
}
inline void App::motionFrame() {
    if(!ticking)return;
    if(!IsIconic(win) && IsWindowVisible(win)) {
        if(markerTime) {
            RECT r{0,MulDiv(110,dpi,96),MulDiv(10,dpi,96),MulDiv(545,dpi,96)};
            InvalidateRect(win,&r,FALSE);
            if(markerAt(GetTickCount64())==markerTo)markerTime=0;
        }
        if(!IsRectEmpty(&waitingStrip)) {
            const auto& t=waitingStrip;
            RECT r{MulDiv(t.left,dpi,96),MulDiv(t.top,dpi,96),MulDiv(t.right,dpi,96),MulDiv(t.bottom,dpi,96)};
            InvalidateRect(win,&r,FALSE);
        }
    }
    scheduleMotion();
}
inline void App::draw(Surface s, int width, int height) {
    waitingStrip={};
    auto p = s.p;
    buttons.clear();
    int x = 211, w = width - x - 27;
    s.box(0,0,width,height,p.bg);
    s.box(0,0,184,height,p.nav);
    if (!largeIcon || !DrawIconEx(s.dc,s.px(15),s.px(19),largeIcon,s.px(48),s.px(48),0,nullptr,DI_NORMAL)) {
        s.box(19,24,38,38,0x1c515f,11);
        s.glyph(28,33,6,0x7ceaf2);
    }
    s.label(68,19,105,28,L"Voice",0xffffff,19,650);
    s.label(68,40,105,25,L"Changer",0xffffff,19,650);
    s.label(22,79,145,22,L"S E R V E R",p.tone.light,12,600);
    int index=0;
    bool hybrid = isHybrid();
    for (int i : {Panel,Components,Policy,Sharing,Lan,Logs,Settings,About}) {
        if (i==Policy && !hybrid && page!=Policy) continue;
        if (i==Sharing && !hybrid && !poolOf(state).is_object() && page!=Sharing) continue;
        int step=hybrid || page==Policy ? 47 : 53;
        button(i,11,118+index++*step,162,page == i ? Active : Nav,true,{},std::min(46,step-3));
    }
    auto selected=buttons.find(page==Storage?Components:page);
    if(selected!=buttons.end()) {
        const auto& item=selected->second;
        int y=item.y+(item.h-22)/2;
        if(y!=markerTo) {
            auto now=GetTickCount64();
            markerFrom=markerTo<0?y:markerAt(now);
            markerTo=y;
            markerTime=animate && markerFrom!=markerTo?now:0;
        }
        indicator(s);
    }
    bool live = online();
    bool own = host.owns(state);
    Text address = L"127.0.0.1:" + std::to_wstring(port);
    Text status = live ? (own ? tr(L"服务运行中",L"稼働中",L"Running") :
        tr(L"外部实例 · 只读",L"外部 · 読み取り専用",L"External · read only")) :
        host.alive() ? (host.input.h ? tr(L"启动中",L"起動中",L"Starting") :
        tr(L"停止中",L"停止中",L"Stopping")) : tr(L"未连接",L"未接続",L"Disconnected");
    const auto workerState=field(get(state,"worker"),"state");
    const bool pending=live && own && workerState==L"starting";
    const bool unavailable=live && own && !pending && !workerState.empty() && workerState!=L"ready";
    const bool noModel=live && own && workerState==L"ready" && get(get(state,"model"),"ready")==false;
    if (pending) status=tr(L"引擎启动中",L"エンジン起動中",L"Starting engine");
    if (unavailable) status=workerState==L"failed"?tr(L"引擎启动失败",L"起動エラー",L"Engine failed"):
        tr(L"引擎未运行",L"エンジン停止中",L"Engine offline");
    if (noModel) status=tr(L"模型未就绪",L"モデル未準備",L"Model not ready");
    s.box(18,height-96,148,1,0x304a60);
    s.box(22,height-70,10,10,unavailable?0xff8196:pending || noModel?0xfac677:live ? 0x67e6bc : 0x97acbc,5);
    s.label(41,height-80,140,29,status,0xe5f5fc,14,600);
    s.label(22,height-54,155,29,address,0xa6c5d7,14);
    s.label(x,20,w-490,48,name(page),p.ink,27,650);
    s.label(x+w-490,27,124,36,get(state,"lan").is_object()?
        (get(state["lan"],"https")==false?L"HTTP   /   LAN":field(state["lan"],"wan_host").empty()?L"HTTPS   /   LAN":L"HTTPS   /   WAN"):
        !live && !field(lan,"wan_host").empty()?L"HTTPS   /   WAN":
        !live && !field(lan,"ip").empty()?tr(L"下次启动 · LAN",L"次回起動 · LAN",L"Next start · LAN"):
        tr(L"本机服务",L"ローカル",L"Local server"),p.muted,14,500,DT_RIGHT);
    button(QuickLanguage,x+w-352,24,38,HeaderAction,true,language==0?L"中":language==1?L"JA":L"EN");
    button(OpenClient,x+w-306,24,164,HeaderAction);
    for (int i=0;i<3;++i)
        button(MinimizeWindow+i,x+w-121+i*42,24,40,i==1 && IsZoomed(win) ? CaptionRestore : Style(CaptionMin+i),true,{},40);
    int bottom = height - 64;
    auto card = [&](int y, int h) { s.box(x,y,w,h,p.paper,16,p.line); };
    auto heading = [&](int y,const Text& value,int span = 0) {
        s.label(x+22,y,span ? span : w-44,32,value,p.ink,19,600);
    };
    auto desc = [&](int y,const Text& value,int span = 0) {
        s.label(x+22,y,span ? span : w-44,26,value,p.muted);
    };
    auto& comp = get(doctor,"component");
    if (page==Sharing) drawSharing(s,x,w,bottom);
    if (page==Policy) drawPolicy(s,x,w);
    Text engine = field(comp,"version").empty() ? tr(L"尚未安装引擎",L"未インストール",L"No engine installed") :
        engineTitle(comp);
    const Text runtimeName=hybrid?variantName(hybridVariant()):Text{};
    bool available = ready && !locked();
    bool missing = !ready || repairing;
    const bool needsUv = ready && get(doctor,"uv_ready")==false;
    const bool pthReady = get(doctor,"pth_export")==true;
    const int next=setupAction();
    const bool guide = !live && !host.alive() && next!=Toggle && next!=Refresh;
    if (page == Panel) {
        card(84,147);
        s.box(x+23,107,52,52,p.tint,14);
        s.glyph(x+39,123,0,p.accent);
        s.label(x+91,102,w-294,32,checking && busy() && !live?
            tr(L"正在准备",L"準備中",L"Getting ready"):status,p.ink,22,600);
        s.label(x+91,135,w-294,28,address,p.muted,15);
        button(Toggle,x+w-177,111,154,host.alive() ? Danger : Primary,
               !busy() && (host.alive() ? !!host.input.h : hostReady && !live),{},46);
        const auto stage=startupStage();
        if (!stage.empty()) {
            const auto time=progressStart?GetTickCount64()-progressStart:0;
            const auto& step=get(get(state,"worker"),"preparation");
            const int parts=own && get(step,"total")==3?std::clamp(step.value("done",0),0,3):0;
            const int filled=(w-44)*parts*3/10;
            if (filled) s.box(x+22,177,filled,7,p.accent,3);
            waitingStrip={x+22+filled,177,x+w-22,184};
            track(s);
            s.label(x+22,189,w-180,28,stage+L" …",p.accent,15,600);
            s.label(x+w-146,189,124,28,std::to_wstring(time/1000)+L" s",p.muted,14,500,DT_RIGHT);
        } else {
            s.box(x+21,178,w-42,1,p.line);
            desc(190,live && !own ? tr(L"此窗口无法控制外部实例。",L"外部のサーバーは操作できません。",L"This window can only observe an external server.") :
             unavailable?tr(L"请检查日志和引擎组件，然后重新启动服务。",L"ログと構成を確認し、再起動してください。",L"Check logs and components, then restart the service."):
             noModel?tr(L"请在客户端导入或选择可用的模型。",L"クライアントでモデルを追加または選択してください。",L"Import or select a compatible model in Client."):
             !ready ? tr(L"在组件页配置 Python 环境。",L"「構成」で Python を設定してください。",L"Set up Python in Components.") :
             !hostReady ? tr(L"服务检查失败，请在组件页修复引擎。",L"「構成」でエンジンを修復してください。",L"Server check failed. Repair the engine in Components.") :
             field(comp,"version").empty() ? tr(L"首次使用请在「组件」中安装 RVC Hybrid，也可以选择其他引擎。",
                 L"初回は「構成」で RVC Hybrid などのエンジンを導入してください。",
                 L"Install RVC Hybrid or another engine in Components to get started.") :
             !live && !field(lan,"ip").empty() ? tr(L"下次启动时监听",L"次回の接続先",L"Remote address on start")+
                 L"   ·   "+addressOf(lan) +
                 (get(lan,"server_device")==true ? L"   /   Server Device" : L"") :
             hybrid ? hybridNote() :
             tr(L"在客户端选择模型、设备和音频路由。",L"モデルと音声デバイスはクライアントで選択します。",L"Choose models and audio devices in the client."));
        }
        if (guide) {
            int step = next==PythonDownload || next==Uv ? 0 : next==Weight ? 2 : 1;
            card(247,161);
            heading(259,tr(L"初次设置",L"初期設定",L"Getting started"));
            const Text steps[] = {
                tr(L"配置 Python，按需安装 uv",L"Python と必要に応じて uv を用意",L"Set up Python and, if needed, uv"),
                tr(L"选择引擎 ZIP 和推理依赖",L"エンジンの ZIP と実行環境を選択",L"Choose an engine ZIP and inference runtime"),
                tr(L"补齐权重并启动服务",L"重みを取得して起動",L"Get weights and start the service"),
                tr(L"在客户端导入模型，选择设备并开始变声",L"クライアントでモデルと機器を選んで変換",L"Import a model and start conversion in Client")
            };
            for (int i=0;i<4;++i) {
                int y=295+i*26;
                auto color=i==step?p.accent:i<step?p.green:p.muted;
                s.label(x+22,y,30,25,i<step?L"✓":std::to_wstring(i+1),color,15,650);
                s.label(x+54,y,w-76,25,steps[i],i==step?p.ink:p.muted,15,i==step?600:400);
            }
            card(424,bottom-424);
            heading(440,name(next),w-213);
            desc(477,next==PythonDownload?tr(L"确认后下载，也可指定本机 Python。",L"確認後に取得します。既存の Python も選べます。",L"Confirm the download or choose a local Python."):
                 next==Uv?tr(L"安装依赖需要 uv，可下载或导入。",L"依存関係の導入に使う uv を取得またはインポート。",L"Download or import uv to install dependencies."):
                 next==GetEngine?tr(L"推荐 Hybrid。下载后返回组件页安装 ZIP。",L"Hybrid がおすすめです。取得後に「ZIP から導入」へ。",L"Try Hybrid. After downloading, choose Install ZIP."):
                 next==Install?tr(L"已找到 ZIP。选择后确认依赖和下载量。",L"ZIP が見つかりました。依存関係と取得量を確認。",L"ZIP found. Review dependencies and download size."):
                 tr(L"补齐缺少的权重后，返回此处启动服务。",L"不足する重みを追加し、ここに戻って起動します。",L"Add missing weights, then return here to start."),w-213);
            button(GoComponents,x+w-174,451,151,Primary,!busy(),name(Components));
        } else {
        card(247,161);
        auto& worker = get(state,"worker");
        auto& model = get(state,"model");
        Text mode = field(worker,"state");
        bool workerReady = mode == L"ready";
        Text condition = !live ? L"—" : mode == L"absent" ? tr(L"未配置",L"未設定",L"Not configured") :
            mode == L"failed" ? tr(L"故障",L"エラー",L"Failed") : mode == L"stopped" ?
            tr(L"已停止",L"停止中",L"Stopped") : workerReady ? tr(L"已就绪",L"準備完了",L"Ready") : status;
        heading(260,tr(L"推理引擎",L"エンジン",L"Engine"),110);
        s.label(x+135,260,w-470,32,condition,mode == L"failed" ? p.red : workerReady ? p.green : p.muted,15,600);
        bool can = own && !busy() && !audio() && mode != L"absent" && mode != L"starting" && mode != L"stopping";
        button(Retry,x+w-299,258,86,Outline,can && !workerReady);
        button(WorkerStop,x+w-205,258,86,Outline,can && workerReady);
        button(Restart,x+w-111,258,89,Soft,can);
        int col = (w-44)/3;
        Text modelName = !workerReady ? L"—" : get(model,"ready") == false ?
            tr(L"无模型",L"未選択",L"No model") : get(model,"ready") == true ?
            L"Slot  " + field(model,"slot",L"—") : tr(L"等待状态",L"待機中",L"Waiting");
        auto cell = [&](int i, const Text& key, const Text& value) {
            s.label(x+22+i*col,318,col-8,26,key,p.muted,14);
            s.label(x+22+i*col,345,col-8,38,value,p.ink,18,600);
        };
        cell(0,tr(L"当前模型",L"モデル",L"Model"),modelName);
        cell(1,tr(L"推理设备",L"デバイス",L"Device"),field(model,"device",L"—"));
        cell(2,tr(L"音频会话",L"音声セッション",L"Audio session"),
             live ? (audio() ? tr(L"占用中",L"使用中",L"Busy") : tr(L"空闲",L"待機中",L"Idle")) : L"—");
        card(424,bottom-424);
        heading(440,runtimeName.empty()?engine:engine+L"   ·   "+runtimeName,w-210);
        desc(477,!field(worker,"error").empty() ? field(worker,"error") :
            ready ? tr(L"管理引擎、依赖和模型权重",L"エンジンと必要なファイルを管理",L"Manage engines, dependencies and weights") :
            tr(L"未完成本机检查",L"ローカル確認待ち",L"Local checks pending"),w-210);
        button(GoComponents,x+w-174,451,151,Soft,true,name(Components));
        if (bottom >= 555) desc(516,field(doctor,"data_dir",cli.root.native()));
        }
    }
    if (page == Components) {
        card(84,132);
        heading(97,ready ? L"Python   " + runtime : L"Python   /   Windows x64",w-225);
        button(Refresh,x+w-169,97,148,Outline,!busy());
        if (missing) {
            desc(126,L"Astral   ·   3.12.14   ·   21.98 MB",w-205);
            button(PythonFile,x+20,160,151,Outline,!locked());
            button(PythonLocal,x+181,160,147,Outline,!locked());
            button(PythonDownload,x+338,160,151,Primary,!locked());
            button(Network,x+w-139,160,118,Soft,!busy(),name(Settings));
        } else {
            desc(130,!hostReady?tr(L"检查失败。查看日志后重试，或回退引擎。",L"確認に失敗。ログを確認し、再試行または復元してください。",
                                 L"Check failed. See Logs, retry or roll back the engine."):
                needsUv?tr(L"安装依赖或 PTH 转换器前，请先配置 uv。",L"依存関係や PTH 変換の導入には uv が必要です。",
                            L"Set up uv before installing dependencies or PTH conversion."):
                get(doctor,"uv_ready")==true?tr(L"uv 已安装，可管理依赖。",L"uv 導入済み。依存関係を管理できます。",L"uv installed. Dependencies can be managed."):
                tr(L"uv 状态未知",L"uv の状態は不明です",L"uv status unknown"),w-201);
            button(Repair,x+20,164,144,Outline,!locked(),tr(L"修复 Python",L"Python を修復",L"Repair Python"));
            button(Uv,x+173,164,133,next==Uv?Primary:Outline,available);
            button(Converter,x+316,164,163,pthReady?Soft:Outline,available && !pthReady && !needsUv,
                   pthReady?L"PTH → ONNX  ✓":name(Converter));
            button(Folder,x+w-169,164,148,Outline,!busy());
        }
        card(230,180);
        heading(245,engine,w-365);
        button(Install,x+w-327,244,148,next==Install?Primary:Outline,available);
        button(GetEngine,x+w-169,244,148,next==GetEngine?Primary:Outline,!busy());
        desc(279,next==Install?tr(L"已找到本地 ZIP。选择安装包后可查看依赖。",L"ローカル ZIP が見つかりました。選択後に依存関係を確認できます。",
                                   L"Local ZIP found. Select the package to review dependencies."):
             engines.empty()?tr(L"推荐 Hybrid。在线下载后，点击「检查组件」再安装 ZIP。",
                                L"Hybrid がおすすめです。取得後に「構成を確認」→「ZIP から導入」へ。",
                                L"Try Hybrid. After downloading, click Check setup, then Install ZIP."):
             tr(L"已安装",L"導入済み",L"Installed")+L"    "+rows(engines));
        int bw = (w-71)/4;
        button(Fetch,x+20,312,bw,Soft,available);
        button(SelectEngine,x+30+bw,312,bw,Outline,available && engines.size()>1);
        button(Rollback,x+40+bw*2,312,bw,Outline,available &&
            std::any_of(engines.begin(),engines.end(),[](const auto& row){ return get(row,"can_rollback")==true; }));
        button(RemoveEngine,x+50+bw*3,312,bw,Danger,available && !engines.empty());
        auto missingFiles=rows(get(doctor,"missing_resources"));
        desc(366,live || host.alive() ? tr(L"停止服务后可修改组件。",L"構成を変更するには停止してください。",L"Stop the server to make changes.") :
             !missingFiles.empty()?tr(L"缺少的权重",L"不足している重み",L"Missing weights")+L"   "+missingFiles:
             !runtimeName.empty()?runtimeName:
             engines.empty()?tr(L"选择 ZIP 后将自动识别所需依赖。",L"ZIP から依存関係を自動判別します。",L"Dependencies are detected from the ZIP."):
             tr(L"点击「安装依赖」可检查或补装已安装引擎的依赖。",L"「依存関係を導入」で構成の確認や追加ができます。",
                L"Use Dependencies to check or add packages for an installed engine."),hybrid?w-263:0);
        if (hybrid)
            button(GoPolicy,x+w-230,359,209,Soft,true,name(Policy));
        card(424,bottom-424);
        heading(436,tr(L"权重与离线迁移",L"重みとオフライン移行",L"Weights and offline transfer"),w-210);
        button(Storage,x+w-169,432,148,Soft,available);
        if (next==Weight) button(GetWeights,x+20,475,149,Primary,available);
        button(Weight,x+(next==Weight?179:20),475,149,Outline,available && !get(comp,"resources").empty());
        if (next==Toggle && available)
            button(GoPanel,x+179,475,147,Primary,true,tr(L"返回服务面板",L"サーバー画面へ",L"Back to server"));
        button(Import,x+w-326,475,147,Outline,available);
        button(Export,x+w-169,475,148,Outline,available && !engines.empty());
        if (bottom >= 560) desc(524,tr(L"离线包不包含个人模型和设置。",L"個人のモデルと設定は含まれません。",L"Bundles exclude personal models and settings."));
    }
    if (page == Storage) {
        const auto& sizes=get(storage,"bytes");
        const auto& free=get(storage,"reclaimable");
        const auto& counts=get(storage,"counts");
        auto size=[&](const char* key) { return sizes.is_object()?amount(sizes.value(key,0.0)):Text(L"—"); };
        card(84,191);
        heading(98,tr(L"服务数据",L"サーバーデータ",L"Server data")+L"    "+amount(get(storage,"total")),w-355);
        button(GoComponents,x+w-316,99,138,Outline,!busy(),name(Components));
        button(ScanStorage,x+w-169,99,148,Soft,available);
        auto metric=[&](int row,int col,Text label,const char* key) {
            int left=x+22+col*(w-40)/2, span=(w-40)/2-16;
            s.label(left,140+row*31,span-112,30,label,p.muted);
            s.label(left+span-112,140+row*31,112,30,size(key),p.ink,15,600,DT_RIGHT);
        };
        metric(0,0,tr(L"运行环境",L"実行環境",L"Environments"),"envs");
        metric(0,1,tr(L"引擎",L"エンジン",L"Engines"),"plugins");
        metric(1,0,tr(L"公共权重",L"共通の重み",L"Shared weights"),"resources");
        metric(1,1,tr(L"模型库",L"モデル",L"Models"),"models");
        metric(2,0,tr(L"工具",L"ツール",L"Tools"),"tools");
        metric(2,1,tr(L"其他缓存",L"その他のキャッシュ",L"Other cache"),"cache");
        s.label(x+22,235,w-44,30,tr(L"共享依赖 ",L"共有ライブラリ ",L"Shared dependencies ")+amount(get(storage,"shared_bytes"))+
            tr(L"    ·    已节省 ",L"    ·    削減量 ",L"    ·    Saved ")+amount(get(storage,"saved_bytes")),p.muted,14,500);
        card(289,bottom-289);
        heading(301,tr(L"预计可释放",L"解放できる容量",L"Reclaimable")+L"    "+amount(get(free,"safe")),w-204);
        button(CleanSafe,x+w-169,301,148,Primary,available && get(counts,"safe")>0);
        auto option=[&](int y,int id,const char* key){
            s.label(x+22,y,w-348,34,name(id),p.ink,16,550);
            s.label(x+w-314,y,135,34,amount(get(free,key)),p.muted,15,500,DT_RIGHT);
            button(id,x+w-156,y,135,Outline,available && get(counts,key)>0,tr(L"清理",L"削除",L"Clean"));
        };
        option(353,CleanDownloads,"downloads");
        option(396,CleanUnused,"unused");
        option(439,CleanGpu,"gpu");
        desc(481,tr(L"安全清理保留模型、回滚版本和 GPU 缓存。",L"一括削除ではモデル・復元用の版・GPU キャッシュを保持します。",
                    L"Safe cleanup keeps models, rollback versions and GPU cache."));
        if (get(storage,"skipped")>0)
            desc(510,tr(L"已跳过无法确认来源的目录。",L"確認できないフォルダーは保持しました。",L"Unverified folders were skipped."));
    }
    if (page == Lan) {
        auto& running=get(state,"lan");
        const bool active=live && running.is_object();
        const auto choices=addresses();
        const bool edit=available && lan.is_object();
        const bool enabled=live ? active : !lanIp.empty();
        const bool device=live ? get(running,"server_device")==true : remoteDevice;
        const bool changed=lanChanged();
        const auto on=tr(L"已开启",L"オン",L"On"), off=tr(L"已关闭",L"オフ",L"Off");
        const bool pairing=active?get(running,"pairing")!=false:requirePair;
        const bool secure=active?get(running,"https")!=false:useHttps;
        const bool external=active?!field(running,"wan_host").empty():wan;
        if (securityPage && !live) {
            card(84,255);
            heading(97,tr(L"连接与访问",L"通信とアクセス",L"Connection & access"));
            button(LanSecurity,x+w-152,96,130,Soft,true,tr(L"返回",L"戻る",L"Back"),35);
            int span=(w-64)/3;
            auto opt=[&](int id,int col,const Text& caption,bool checked,bool allow) {
                button(id,x+22+col*(span+10),146,span,checked?ToggleOn:ToggleOff,edit && allow,caption);
            };
            opt(WanMode,0,tr(L"外网推理",L"外部公開",L"WAN inference"),wan,wan || !choices.empty() || !get(lan,"public_addresses").empty());
            opt(LanHttps,1,L"HTTPS",useHttps,enabled && !wan);
            opt(LanPairing,2,tr(L"配对码",L"ペアコード",L"Pairing code"),requirePair,enabled && !wan && useHttps);
            desc(193,wan?tr(L"外网必须使用 HTTPS 和配对码。这里只开放推理。",L"外部接続は HTTPS とペアリングが必須です。推論のみ利用できます。",
                L"WAN requires HTTPS and pairing. Inference only."):
                !enabled?tr(L"请先在上一页开启局域网，或选择外网推理。",L"前の画面で LAN を有効にするか、外部公開を選択してください。",L"Enable LAN on the previous page or select WAN inference."):
                !useHttps?tr(L"明文传输 · 仅限可信内网，不使用配对码。",L"平文通信です。信頼できる LAN でのみ使用してください。",L"Unencrypted. Trusted LAN only, without a pairing code."):
                tr(L"关闭配对后，内网设备可直接使用推理。",L"ペアリングをオフにすると LAN から直接利用できます。",L"Without pairing, anyone on this LAN can use inference."));
            desc(228,tr(L"外网域名或公网 IPv4",L"ドメイン名またはグローバル IPv4",L"Public domain or IPv4"));
            s.box(x+22,260,w-44,40,wan?p.paper:p.line,9,GetFocus()==wanBox?p.accent:p.line);
            desc(304,tr(L"不含协议和端口。请自行设置 DNS 和端口映射。",L"ポートは不要です。DNS・ポート転送は別途設定してください。",L"No scheme or port. Configure DNS and port forwarding separately."));
            card(350,bottom-350);
            heading(359,tr(L"HTTPS 证书",L"HTTPS 証明書",L"HTTPS certificate"));
            button(TlsAuto,x+w-238,359,216,Soft,edit && enabled && useHttps && (!tlsCert.empty() || !tlsKey.empty()),
                tr(L"自动自签名",L"自動・自己署名",L"Auto self-signed"),34);
            const int half=(w-56)/2;
            button(TlsCert,x+22,401,half,Outline,edit && enabled && useHttps,
                tlsCert.empty()?tr(L"选择证书链",L"証明書を選択",L"Select certificate chain"):fs::path(tlsCert).filename().native());
            button(TlsKey,x+34+half,401,half,Outline,edit && enabled && useHttps,
                tlsKey.empty()?tr(L"选择私钥",L"秘密鍵を選択",L"Select private key"):fs::path(tlsKey).filename().native());
            desc(444,tr(L"留空自动生成。自备证书请使用 PEM 证书链和无密码私钥。",L"空欄なら自動生成。持ち込みは PEM と暗号化されていない秘密鍵です。",L"Leave blank for automatic TLS or choose a PEM chain and unencrypted key."));
            button(RevertLan,x+w-297,481,116,Outline,changed && edit);
            button(SaveLan,x+w-171,481,149,Primary,edit);
        } else {
        card(84,232);
        heading(99,external?tr(L"允许外网推理",L"外部公開",L"WAN inference"):tr(L"允许局域网连接",L"LAN 接続を許可",L"Allow LAN connections"));
        button(LanMode,x+w-204,97,182,enabled?ToggleOn:ToggleOff,edit && (enabled || !choices.empty()),
               enabled?on:tr(L"仅本机",L"ローカルのみ",L"Local only"));
        desc(141,live && !own ? tr(L"外部实例，仅可查看状态。",L"外部サーバーは読み取り専用です。",L"External server. Read only.") :
            live || host.alive() ? tr(L"请先停止服务再更改网络设置。",L"設定を変更するにはサーバーを停止してください。",L"Stop the server to edit network settings.") :
            !lan.is_object() ? tr(L"请在组件页检查 Python 与服务环境。",L"「構成」で Python とサーバーを確認してください。",L"Check Python and server setup in Components.") :
            get(lan,"invalid")==true ? tr(L"网络配置损坏。请核对并重新保存。",L"ネットワーク設定が破損しています。確認して保存してください。",L"Network settings are invalid. Review and save them again.") :
            choices.empty() ? tr(L"没有可用的私网地址。联网后请刷新。",L"プライベート IP がありません。接続後に更新してください。",L"No private addresses found. Refresh after connecting.") :
            tr(L"选择连接路由器的网卡地址，通常是以太网或 Wi-Fi。",L"ルーターに接続するアダプターの IP を選んでください。",L"Choose the adapter connected to your router, usually Ethernet or Wi-Fi."));
        desc(179,tr(L"端口",L"ポート",L"Port"),111);
        s.box(x+22,206,107,40,p.paper,9,GetFocus()==portBox?p.accent:p.line);
        s.label(x+149,179,207,26,tr(L"监听网卡 IPv4",L"待ち受け先 IPv4",L"Listen on IPv4"),p.muted);
        button(LanIp,x+148,206,208,Outline,edit && enabled && !choices.empty(),
               enabled ? (live?field(running,"ip"):lanIp) + L"    ▾" : L"127.0.0.1");
        s.label(x+376,179,w-398,26,tr(L"远程控制服务器音频",L"音声デバイスの遠隔操作",L"Remote server audio"),p.muted);
        button(DeviceAccess,x+375,206,w-397,device?ToggleOn:ToggleOff,edit && enabled && supportsDevice() && !external && pairing,
               !live && lan.is_object() && !supportsDevice() ? tr(L"引擎不支持",L"エンジン非対応",L"Unsupported engine") :
               L"Server Device   ·   "+(device?on:off));
        button(Refresh,x+21,261,109,Outline,!locked() && !changed,tr(L"刷新地址",L"再読み込み",L"Refresh"));
        button(LanSecurity,x+139,261,w-447,Soft,edit,external?L"WAN · HTTPS  ›":
               !secure?L"LAN · HTTP  ›":tr(L"HTTPS · 配对 · 外网  ›",L"HTTPS・接続・外部公開  ›",L"HTTPS · Pairing · WAN  ›"));
        button(RevertLan,x+w-297,261,116,Outline,changed && edit);
        button(SaveLan,x+w-171,261,149,Primary,edit);
        card(331,bottom-331);
        heading(345,pairing?tr(L"客户端配对",L"ペアリング",L"Client pairing"):tr(L"客户端连接",L"接続先",L"Client access"),w-214);
        s.label(x+w-210,345,188,32,active ? (!pairing?
            (get(running,"paired")==true?tr(L"无需配对",L"ペア不要",L"No code required"):tr(L"已暂停",L"一時停止",L"Paused")):get(running,"paired")==true ?
            tr(L"配对码有效",L"コード有効",L"Code active") : tr(L"未发放配对码",L"コード未発行",L"No active code")) :
            tr(L"未监听",L"待ち受け停止",L"Not listening"),active?p.green:p.muted,15,600,DT_RIGHT);
        s.label(x+22,383,w-209,38,active ? addressOf(running) :
            tr(L"开启局域网并启动服务后显示连接地址。",L"LAN を有効にして起動すると接続先が表示されます。",L"Enable LAN and start the server to see its address."),
            active?p.accent:p.muted,active?18:15,active?600:400);
        button(CopyAddress,x+w-171,382,149,Outline,canPair());
        desc(427,!secure?tr(L"当前使用明文连接，请勿在不可信网络使用。",L"暗号化されていません。信頼できる LAN 限定です。",L"Unencrypted connection. Trusted LAN only."):
             !pairing?tr(L"在客户端粘贴连接地址，使用自签名证书时请先核对指纹。",L"接続先を貼り付けてください。自己署名の場合は指紋を確認してください。",L"Paste the address in Client. Verify any self-signed certificate first."):
             tr(L"请核对证书指纹，并只与可信客户端分享配对码。",L"証明書の指紋を照合し、信頼できる端末にのみコードを渡してください。",
                    L"Verify the certificate fingerprint. Share the code only with trusted clients."));
        int unit=(w-74)/4;
        button(Certificate,x+22,469,unit,Outline,canPair() && !field(running,"certificate_path").empty());
        button(CopyPair,x+32+unit,469,unit,Primary,canPair(),pairing?name(CopyPair):
            tr(L"启用并复制",L"有効化・コピー",L"Enable & copy"));
        button(RotatePair,x+42+2*unit,469,unit,Outline,canPair() && pairing);
        button(DisconnectLan,x+52+3*unit,469,unit,Danger,canPair());
        }
    }
    if (page == Settings) {
        card(84,145);
        heading(91,tr(L"窗口偏好",L"ウィンドウ設定",L"Window preferences"));
        s.label(x+w-300,93,278,28,tr(L"更改自动保存",L"変更は自動保存されます",L"Changes save automatically"),p.muted,13,400,DT_RIGHT);
        s.label(x+23,120,140,22,tr(L"界面语言",L"表示言語",L"Language"),p.muted,13);
        s.label(x+174,120,149,22,tr(L"主题",L"テーマ",L"Theme"),p.muted,13);
        s.label(x+334,120,w-355,22,tr(L"关闭窗口时",L"ウィンドウを閉じたとき",L"When closing the window"),p.muted,13);
        button(Language,x+20,144,140,Selector,true,languageChoices()[languageChoice],36);
        button(Theme,x+171,144,149,Selector,true,themes()[theme],36);
        button(CloseMode,x+331,144,w-352,Selector,true,closeChoices()[int(closeAction)],36);
        s.label(x+23,183,109,36,tr(L"配色",L"アクセント",L"Accent"),p.muted,14);
        const int stride=(w-145)/accentCount;
        auto colors=colorNames();
        for (int i=0;i<accentCount;++i)
            button(AccentChoice+i,x+133+i*stride,184,stride-8,Style(SwatchCherry+i),true,colors[i],36);
        card(244,bottom-244);
        heading(258,tr(L"下载来源与代理",L"ダウンロード元とプロキシ",L"Sources and proxy"));
        int bw = (w-64)/3;
        for (int i=0; i<3; ++i) {
            const char* key = i == 0 ? "python" : i == 1 ? "uv" : "pypi";
            s.label(x+22+i*(bw+11),301,bw,25,i==0 ? L"Python" : i==1 ? L"uv" : L"PyPI",p.muted,14);
            button(PythonSource+i,x+20+i*(bw+11),330,bw,Selector,!busy(),downloadLabel(field(scratch,key)));
        }
        Text mode = field(scratch,"mode");
        button(Mode,x+20,386,163,Selector,!busy(),downloadLabel(mode));
        s.box(405,386,width-455,40,p.paper,9,GetFocus()==proxyBox?p.accent:p.line);
        desc(455,tr(L"仅在手动确认后下载。",L"確認後にのみ取得します。",L"Downloads require confirmation."),w-210);
        button(Save,x+w-170,449,148,Primary,!busy());
        if (bottom >= 545) desc(501,field(doctor,"data_dir",cli.root.native()));
    }
    if (page == Logs || page == About) {
        card(84,bottom-84);
        if (page == Logs) {
            button(ShowActions,x+20,101,142,readHostLog ? Outline : Soft);
            button(ShowHostLog,x+172,101,142,readHostLog ? Soft : Outline);
            button(CopyReport,x+324,101,w-508,Soft);
            button(Folder,x+w-174,101,152);
        } else {
            s.box(x+18,99,w-36,77,p.nav,12);
            if (largeIcon) DrawIconEx(s.dc,s.px(x+33),s.px(110),largeIcon,s.px(54),s.px(54),0,nullptr,DI_NORMAL);
            s.label(x+103,106,w-143,31,title,p.tone.light,21,650);
            auto version=release.version.empty()?tr(L"开发版",L"開発版",L"Development build"):L"v"+wide(release.version);
            if (!release.date.empty()) version+=L"   ·   "+wide(release.date);
            s.label(x+103,137,w-143,26,version+L"   ·   Windows x64   ·   Win32",0xffffff,14);
            const int tab=(w-52)/3;
            int pos=x+18;
            for (auto id:{Overview,ProjectLicense,Notices}) {
                button(id,pos,188,tab,aboutTab==id?Soft:Outline,true,{},36);
                pos+=tab+8;
            }
            if (aboutTab==Overview) {
                const int col=(w-44)/2;
                auto item=[&](int i,Text key,const Text& value){
                    const int xx=x+24+i%2*col,yy=234+(i/2)*52;
                    s.label(xx,yy,col-6,21,key,p.muted,13);
                    s.label(xx,yy+20,col-6,27,value,p.ink,16,600);
                };
                item(0,L"Host API v1",status);
                item(1,L"Python",runtime.empty()?L"—":runtime);
                item(2,live?tr(L"当前引擎",L"実行中のエンジン",L"Active engine"):
                    tr(L"已选引擎",L"選択中のエンジン",L"Selected engine"),productEngine());
                item(3,tr(L"推理设备",L"推論デバイス",L"Device"),deviceName());
                desc(343,L"如月怜 (yomihime)   ·   Based on VCClient by w-okada");
                const int part=(w-68)/5;
                int xx=x+18;
                for (int id=ProjectHome;id<=ReportIssue;++id) {
                    Text link=id==ProjectHome?L"GitHub":id==ClientHome?L"Client":id==HybridHome?L"Hybrid":name(id);
                    button(id,xx,377,part,Outline,true,link,36);
                    xx+=part+8;
                }
                desc(423,tr(L"模型和权重遵循各自的许可条款。",L"モデルと重みには個別の利用条件が適用されます。",
                    L"Models and weights have their own license terms."));
                button(CopyReport,x+18,bottom-60,185,Soft);
            }
            button(ManageApps,x+w-357,bottom-60,156);
            button(CheckUpdates,x+w-192,bottom-60,174,Primary);
        }
    }
    if((opening && !cancelable && !busy()) || (page!=Panel && !startupStage().empty() && (!busy() || checking))) {
        waitingStrip={x,height-61,x+w,height-56};
        track(s);
        if(opening) {
            s.label(x,height-54,w,42,tr(L"正在打开应用…",L"アプリを起動中…",L"Opening application…"),p.accent,14,600);
            return;
        }
        s.label(x,height-54,w,42,startupStage()+L" …",p.accent,14,600);
        return;
    }
    if (page==Components && retrySetup && !locked() && buttons.count(retrySetup) && buttons.at(retrySetup).enabled) {
        s.label(x,height-54,w-345,42,failed?name(retrySetup)+tr(L"失败，检查设置或日志。",L"に失敗。設定・ログを確認。",
                    L" failed. See Settings or Logs."):message,failed?p.red:p.muted,14,500);
        button(CopyReport,x+w-335,height-54,160,HeaderAction);
        button(RetrySetup,x+w-165,height-54,165,HeaderAction,true,tr(L"重新选择并重试",L"再確認して再試行",L"Review and retry"));
        return;
    }
    s.label(x,height-54,w-(cancelable ? 111 : 0),42,(busy() ? L"…  " : L"") + message + progress,
            failed ? p.red : p.muted,14,500);
    if (cancelable) button(Cancel,x+w-100,height-54,100,Danger);
}
inline void App::layout(Surface s,int width,int height,bool capture) {
    auto previous=std::move(buttons);
    draw(s,width,height);
    if (capture) {
        for (auto& item : buttons) s.button(item.second,false,false,false);
        if (buttons.count(LanMode)) s.label(245,206,83,40,content(portBox),s.p.ink);
        if (page == Settings) s.label(415,386,width-475,40,content(proxyBox),s.p.ink);
        if (buttons.count(WanMode)) s.label(245,260,width-306,40,content(wanBox),s.p.ink);
        return;
    }
    scheduleMotion();
    auto place = [&](HWND child,int x,int y,int w,int h,bool show) {
        if (!show) { ShowWindow(child,SW_HIDE); return; }
        auto r = s.bounds(x,y,w,h);
        RECT old{};
        GetWindowRect(child,&old);
        MapWindowPoints(nullptr,win,reinterpret_cast<POINT*>(&old),2);
        if (EqualRect(&r,&old) && (GetWindowLongW(child,GWL_STYLE)&WS_VISIBLE)) return;
        SetWindowPos(child,nullptr,r.left,r.top,r.right-r.left,r.bottom-r.top,
                     SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOCOPYBITS);
    };
    for (auto& [id,hwnd] : controls) {
        auto old=previous.find(id);
        auto current=buttons.find(id);
        if (old!=previous.end() && !old->second.sessionId.empty() &&
            (current==buttons.end() || current->second.sessionId!=old->second.sessionId)) {
            // A press on a retired session must not transfer to a reused lane.
            SendMessageW(hwnd,WM_CANCELMODE,0,0);
            if (GetFocus()==hwnd) SetFocus(controls.at(Sharing));
        }
        if (current==buttons.end()) ShowWindow(hwnd,SW_HIDE);
    }
    for (auto& [id,b] : buttons) {
        auto& child = controls[id];
        if (!child) {
            child = CreateWindowExW(0,L"BUTTON",L"",WS_CHILD | WS_TABSTOP | BS_OWNERDRAW | BS_NOTIFY,
                0,0,0,0,win,HMENU(INT_PTR(id)),GetModuleHandleW(nullptr),nullptr);
            SetWindowSubclass(child,hoverButton,1,0);
        }
        const auto old=previous.find(id);
        if (old==previous.end() || old->second.label!=b.label || old->second.accessiblePrefix!=b.accessiblePrefix ||
            old->second.sessionId!=b.sessionId ||
            old->second.enabled!=b.enabled || old->second.style!=b.style) {
            // Include the stage or session in otherwise identical accessible names.
            change(child,b.accessiblePrefix+b.label+(b.sessionId.empty()?Text{}:L" #"+b.sessionId.substr(0,8)));
            EnableWindow(child,b.enabled);
            InvalidateRect(child,nullptr,FALSE);
        }
        // Physical bounds can change on a DPI transition even with the same logical layout.
        place(child,b.x,b.y,b.w,b.h,true);
    }
    place(portBox,245,216,83,22,buttons.count(LanMode)!=0);
    place(proxyBox,415,396,width-475,22,page==Settings);
    place(wanBox,245,269,width-306,22,buttons.count(WanMode)!=0);
    EnableWindow(wanBox,buttons.count(WanMode) && wan && !locked());
    EnableWindow(portBox,ready && !locked() && lan.is_object());
    EnableWindow(proxyBox,!busy() && get(scratch,"mode")=="proxy");
    int y = page==Logs ? 158 : 240;
    place(memo,233,y,width-282,height-y-(page==Logs?84:138),page==Logs || (page==About && aboutTab!=Overview));
}
} // namespace vc
