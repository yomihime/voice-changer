#pragma once
#include "panel.hpp"

namespace vc {
inline Text App::invalidPolicy() const {
    auto current=packagePolicy();
    if (current.runtimePolicy && !current.runtimes)
        return tr(L"请至少允许一种已安装的运行时。",L"導入済みのランタイムを 1 つ以上許可してください。",
                  L"Allow at least one installed runtime.");
    if (current.runtimePolicy && current.valid() && current.permits(HybridLaunch::Torch))
        return tr(L"PyTorch 需要全程允许 CUDA 并开启 CUDA Graph。也可以允许其他可用路线。",
                  L"PyTorch には全段階の CUDA と CUDA Graph が必要です。他の経路も選択できます。",
                  L"Allow CUDA at every stage and enable CUDA Graph for PyTorch, or allow another route.");
    if (wholeCudaOnly())
        return tr(L"请允许全程使用 CPU 或全程使用 CUDA。",
                  L"すべての段階で CPU または CUDA を許可してください。",
                  L"Allow CPU or CUDA for the entire route.");
    return tr(L"请为每个阶段至少启用一种可用设备。",
              L"各段階で少なくとも 1 台の利用可能なデバイスを許可してください。",
              L"Allow at least one available device for each stage.");
}

inline bool App::preparePolicy(HybridLaunch& launch) {
    auto reject=[&](const Text& reason) {
        page=Policy;
        note(reason,true);
        return false;
    };
    if (damagedPreferences) return reject(repairPreferences());
    if (!hasPolicy()) {
        // An old Worker can still run without a policy. Never silently drop
        // restrictions selected for a newer installation.
        if (savedPolicy.is_null() && inference.settings()==HybridLaunch{}.settings() && content(warmBox).empty())
            return true;
        return reject(hybridNote());
    }
    if (!inference.setSlots(content(warmBox)))
        return reject(tr(L"预热槽位需为 0–499 的整数，最多 4 个，逗号分隔且不重复。",
                         L"スロットは 0～499 の整数を重複なしで最大 4 個、カンマ区切りで指定してください。",
                         L"Enter up to four unique slots from 0 to 499, separated by commas."));
    launch=packagePolicy();
    if (!launch.launchable()) return reject(invalidPolicy());
    change(warmBox,inference.slots);
    auto settings=inference.settings();
    if (settings!=savedPolicy && (!savedPolicy.is_null() || settings!=defaultPolicy().settings())) {
        if (!savePreference("hybridPolicy",settings)) {
            page=Policy;
            return false;
        }
        savedPolicy=settings;
    }
    return true;
}

inline void App::policyAction(int id) {
    if (page!=Policy || !canEditPolicy()) return;
    auto available=packagePolicy();
    if (id>=PermitTorch && id<=PermitOv) {
        int bit=1<<(id-PermitTorch);
        if (!available.runtimePolicy || !(installedRuntimes()&bit)) return;
        if (available.runtimes==bit) {note(tr(L"请至少保留一种运行时。",L"ランタイムは 1 つ以上必要です。",
                                           L"Keep at least one runtime enabled."),true);return;}
        inference.runtimes^=bit;
    } else if (id>=VecCpu && id<=DecoderCuda) {
        int stage=(id-VecCpu)/2,device=1+(id-VecCpu)%2;
        const bool whole=wholeCudaOnly();
        if ((device==2 && (!hasCuda() || !available.permits(HybridLaunch::Torch|HybridLaunch::Ort))) ||
            (whole && stage!=0)) return;
        if (available.policy[stage]==L'0'+device) {
            note(tr(L"请保留至少一种设备。可先开启另一种设备。",
                    L"各段階で 1 台以上が必要です。先に別のデバイスを有効にしてください。",
                    L"Each stage needs a device. Enable the other device first."),true);
            return;
        }
        if (whole)
            inference.policy=Text(3,wchar_t(L'0'+((available.policy[0]-L'0')^device)));
        else {
            auto& digit=inference.policy[stage];
            digit=wchar_t(L'0'+((digit-L'0')^device));
        }
        if (!inference.canWarmCpu()) inference.warmCpu=false;
        if (!inference.canWarmCuda()) inference.warmCuda=false;
        if (!inference.canWarmAll()) inference.warmAll=false;
        if (!inference.canGraph()) inference.graph=false;
    } else if (id==AllowRocm && hasRocm() && available.permits(HybridLaunch::Ort)) {
        inference.rocm=!inference.rocm;
    } else if (id==AllowNpu && hasNpu() && available.permits(HybridLaunch::Ov)) {
        inference.npu=!inference.npu;
    } else if (id>=VecOv && id<=DecoderOv && hasOvGpu() && available.permits(HybridLaunch::Ov)) {
        if (inference.ovGpu.empty()) inference.ovGpu=L"000";
        auto& flag=inference.ovGpu[id-VecOv];
        flag=flag==L'1'?L'0':L'1';
    } else if (id==WarmCpu && available.canWarmCpu()) inference.warmCpu=!inference.warmCpu;
    else if (id==WarmCuda && available.canWarmCuda()) inference.warmCuda=!inference.warmCuda;
    else if (id==WarmAll && available.canWarmAll()) inference.warmAll=!inference.warmAll;
    else if (id==CudaGraph && available.canGraph()) inference.graph=!inference.graph;
    else if (id==PitchBatch && hasPitchBatch() && available.canBatch()) inference.pitchBatch=!inference.pitchBatch;
    else if (id==ShareLoad) inference.metrics=!inference.metrics;
    else return;
    note(tr(L"下次手动启动服务时保存并应用。",L"次の手動起動時に保存して適用します。",
            L"Saved and applied at the next manual start."));
}

inline void App::drawPolicy(Surface s,int x,int w) {
    auto p=s.p;
    if (!hasPolicy()) {
        s.box(x,84,w,140,p.paper,16,p.line);
        s.label(x+22,99,w-222,36,L"Hybrid",p.ink,19,600);
        button(GoComponents,x+w-174,98,151,Soft,true,name(Components));
        s.label(x+22,147,w-44,62,hybridNote(),p.muted,15,400,DT_WORDBREAK);
        return;
    }
    const auto available=packagePolicy();
    const bool edit=canEditPolicy(),cuda=hasCuda() && available.permits(HybridLaunch::Torch|HybridLaunch::Ort);
    const bool showRuntimes=available.runtimePolicy;
    const bool whole=wholeCudaOnly();
    auto toggle=[&](int id,int left,int y,int span,bool on,bool enabled,const Text& label) {
        button(id,left,y,span,on?ToggleOn:ToggleOff,edit && enabled,
               label+L"   "+(on?tr(L"开",L"オン",L"On"):tr(L"关",L"オフ",L"Off")),38);
    };
    s.box(x,84,w,207,p.paper,16,p.line);
    if (hasRocm()) toggle(AllowRocm,x+w-254,87,232,available.rocm,available.permits(HybridLaunch::Ort),
        tr(L"ROCm · 实验性",L"ROCm · 試験提供",L"ROCm · Experimental"));
    if (hasNpu()) toggle(AllowNpu,x+w-(hasRocm()?470:234),87,212,available.npu,available.permits(HybridLaunch::Ov),
        tr(L"NPU · 实验性",L"NPU · 試験提供",L"NPU · Experimental"));
    s.label(x+22,95,w-(hasRocm()?494:268),30,showRuntimes?tr(L"客户端权限",L"端末の権限",L"Client access"):hasRocm()?tr(L"设备权限",L"デバイスの許可",L"Device access"):tr(L"允许客户端使用的设备",L"クライアントに許可するデバイス",
            L"Devices available to clients"),p.ink,19,600);
    auto hint=damagedPreferences?repairPreferences():online() && !host.owns(state)?
        tr(L"此处仅显示本机启动设置。无法查看外部实例的推理策略。",
           L"ローカルの起動設定を表示しています。外部サーバーのポリシーは確認できません。",
           L"Local startup preferences only. The external server’s policy is unavailable."):
        !available.launchable()?invalidPolicy():
        get(get(state,"worker"),"state")=="failed" && cuda?
            tr(L"引擎启动失败。请检查日志、CUDA 驱动和允许的设备。",
               L"起動できませんでした。ログ、CUDA ドライバー、許可したデバイスを確認してください。",
               L"Startup failed. Check the logs, CUDA driver and permitted devices."):
        showRuntimes && available.permits(HybridLaunch::Torch)?
            tr(L"PyTorch 直读 RVC v2 PTH，需全程允许 CUDA 并开启 CUDA Graph。取消勾选会保留安装。",
               L"PyTorch は RVC v2 PTH を直接読み込みます。全段階で CUDA と CUDA Graph を許可してください。",
               L"PyTorch reads RVC v2 PTH directly. Enable CUDA for all stages and CUDA Graph."):
        get(component(),"hybrid_beatrice_gpu")==true && available.permits(HybridLaunch::Ov)?
            tr(L"Beatrice 默认优先 OpenVINO CPU。要使用核显，请在三个阶段都允许 OpenVINO GPU。",
               L"Beatrice は OpenVINO CPU を優先します。内蔵 GPU は全段階で OpenVINO GPU を許可してください。",
               L"Beatrice prefers OpenVINO CPU. For integrated graphics, allow OpenVINO GPU at all three stages."):
        get(component(),"hybrid_beatrice_ov")==true && available.permits(HybridLaunch::Ov)?
            tr(L"Beatrice 使用 OpenVINO CPU 时，需在全部阶段允许 CPU。客户端可选择推理方式。",
               L"Beatrice で OpenVINO CPU を使うには、全段階で CPU を許可し、端末で選択します。",
               L"For Beatrice, allow CPU at every stage and select OpenVINO CPU in the client."):
        get(component(),"hybrid_beatrice")==true?
            tr(L"Beatrice ONNX 需全程允许同一设备，默认 CPU，可选 CUDA。RVC 可分阶段设置。",
               L"Beatrice ONNX は全段階で同じデバイスを許可します。既定は CPU、CUDA も選択可能です。",
               L"Beatrice ONNX needs one device allowed at every stage. CPU is preferred, CUDA is optional."):
        hasPrecision() && available.graph && available.canWarmAll()?
            tr(L"支持 CUDA 的设备可在客户端选择五档精度。停止服务后可修改设置。",
               L"CUDA 対応環境では端末で精度を 5 段階から選べます。設定の変更は停止後に行えます。",
               L"Choose from five precision levels in the client on supported GPUs. Stop the server to edit."):
        hasPrecision()?hybridNote():
        locked()?tr(L"停止服务后可修改。各客户端自行选择推理路线。",
                     L"変更するにはサーバーを停止してください。実行方法は各クライアントで選びます。",
                     L"Stop the server to edit. Each client chooses its own route."):
        !cuda?tr(L"当前引擎包不含 CUDA。设置在下次手动启动时保存并应用。",
                 L"このパッケージは CUDA 非対応です。次の手動起動時に保存して適用します。",
                 L"This package has no CUDA support. Saved and applied at the next manual start."):
        tr(L"各客户端自行选择路线。设置在下次手动启动时保存并应用。",
           L"実行方法は各クライアントで選べます。次の手動起動時に保存して適用します。",
           L"Clients choose their own routes. Settings are saved and applied at the next manual start.");
    if (showRuntimes) {
        const Text names[]{L"PyTorch",L"ONNX Runtime",L"OpenVINO"};
        for (int i=0;i<3;++i) {
            const int span=(w-28)/3, bit=1<<i;
            const bool installed=(installedRuntimes()&bit)!=0, on=(available.runtimes&bit)!=0;
            Text suffix=installed?L"":tr(L" · 未安装",L" · 未導入",L" · Missing");
            button(PermitTorch+i,x+14+i*span,123,span,on?CheckOn:Check,edit && installed,names[i]+suffix,36);
            buttons.at(PermitTorch+i).accessiblePrefix=on?tr(L"允许 ",L"許可 ",L"Allowed "):
                installed?tr(L"禁用 ",L"禁止 ",L"Disabled "):L"";
        }
    } else s.label(x+22,125,w-44,24,hint,available.valid()?p.muted:p.red,14);
    const Text stages[]{
        tr(L"特征提取",L"特徴抽出",L"Features")+L" · ContentVec",
        tr(L"音高提取",L"ピッチ抽出",L"Pitch")+L"   ·   RMVPE",
        tr(L"语音解码",L"音声合成",L"Decoder")+L"   ·   RVC"
    };
    if (whole) {
        auto cpu=tr(L"全程使用 CPU",L"全段階で CPU を使用",L"CPU for all stages");
        auto gpu=tr(L"全程使用 CUDA",L"全段階で CUDA を使用",L"CUDA for all stages");
        s.label(x+22,155,w-220,38,cpu,p.ink,15,500);
        s.box(x+22,195,w-44,1,p.line);
        s.label(x+22,198,w-220,38,gpu,p.ink,15,500);
        toggle(VecCpu,x+w-186,155,164,available.canWarmCpu(),true,L"CPU");
        toggle(VecCuda,x+w-186,198,164,available.canWarmAll(),cuda,L"CUDA");
        buttons.at(VecCpu).accessiblePrefix=cpu+L" ";
        buttons.at(VecCuda).accessiblePrefix=gpu+L" ";
        s.label(x+22,244,w-44,38,
            tr(L"未安装 OpenVINO。客户端只能为整条路线选择一种设备。",
               L"OpenVINO は未インストールです。各端末は全段階で同じデバイスを使います。",
               L"OpenVINO is not installed. Each client uses one device for all stages."),p.muted,14);
    } else for (int i=0;i<3;++i) {
        int y=showRuntimes?162+42*i:155+43*i;
        if (i) s.box(x+22,y-3,w-44,1,p.line);
        const bool ov=hasOvGpu();
        s.label(x+22,y,w-(ov?500:374),38,stages[i],p.ink,15,500);
        toggle(VecCpu+2*i,x+w-(ov?474:348),y,ov?112:151,available.allows(i,1),true,available.ortCpu?L"ORT CPU":L"CPU");
        toggle(VecCuda+2*i,x+w-(ov?354:186),y,ov?128:164,available.allows(i,2),cuda,L"CUDA");
        if (ov) {
            toggle(VecOv+i,x+w-218,y,196,!available.ovGpu.empty() && available.ovGpu[i]==L'1',
                   available.permits(HybridLaunch::Ov),L"OpenVINO GPU");
            buttons.at(VecOv+i).accessiblePrefix=stages[i]+L" ";
        }
        for (int id:{VecCpu+2*i,VecCuda+2*i}) buttons.at(id).accessiblePrefix=stages[i]+L" ";
    }
    s.box(x,303,w,124,p.paper,16,p.line);
    auto warmTitle=tr(L"启动时预热",L"起動時の読込",L"Prewarm routes");
    s.label(x+22,310,w-496,38,warmTitle,p.ink,18,600);
    toggle(WarmCpu,x+w-471,310,124,available.warmCpu,available.canWarmCpu(),available.ortCpu?L"ORT":L"CPU");
    toggle(WarmCuda,x+w-339,310,159,available.warmCuda,available.canWarmCuda(),L"cuda-vec");
    toggle(WarmAll,x+w-172,310,150,available.warmAll,available.canWarmAll(),L"cuda-all");
    for (int id:{WarmCpu,WarmCuda,WarmAll}) buttons.at(id).accessiblePrefix=warmTitle+L" ";
    s.label(x+22,353,w-280,40,tr(L"额外槽位（最多 4 个，逗号分隔）",
            L"追加スロット（最大 4 個、カンマ区切り）",L"Extra slots (up to 4, comma-separated)"),p.ink,15,500);
    s.box(x+w-243,353,221,40,p.paper,9,GetFocus()==warmBox?p.accent:p.line);
    if (showRuntimes) s.label(x+22,395,w-44,26,hint,available.launchable()?p.muted:p.red,14);
    else s.label(x+22,395,w-44,26,
            available.ortCpu?
                tr(L"ORT 预热使用 ONNX Runtime CPU。预热会增加启动时间和内存占用。",
                   L"ORT は ONNX Runtime の CPU 版です。起動時間とメモリ使用量が増えます。",
                   L"ORT uses ONNX Runtime on CPU. Prewarming takes more time and memory."):
            cuda && (!available.canWarmCpu() || !available.canWarmCuda() || !available.canWarmAll())?
                tr(L"所需设备",L"必要なデバイス",L"Required devices")+
                   L"    CPU × 3    /    cuda-vec   CUDA → CPU → CUDA    /    cuda-all   CUDA × 3":
                tr(L"多人可同时使用预热的路线。预热会增加启动时间和内存占用。",
                   L"複数の端末からすぐに使えます。起動時間とメモリ使用量が増えます。",
                   L"Prepare routes for multiple users. Prewarming takes more time and memory."),
            p.muted,14);
    const bool batching=hasPitchBatch();
    const int column=w/(batching?3:2);
    s.box(x,439,w,96,p.paper,16,p.line);
    auto option=[&](int id,int i,bool on,bool enabled,const Text& caption,const Text& detail) {
        int left=x+column*i;
        if (i) s.box(left,451,1,72,p.line);
        toggle(id,left+9,445,column-18,on,enabled,caption);
        s.label(left+14,484,column-28,46,detail,p.muted,14,400,DT_WORDBREAK);
    };
    option(CudaGraph,0,available.graph,available.canGraph(),batching?L"CUDA Graph":name(CudaGraph),
           tr(L"固定分块，预热时间较长。",L"ブロック長は固定で、準備に時間がかかります。",
              L"Fixed blocks. Longer warmup."));
    if (batching) option(PitchBatch,1,available.pitchBatch,available.canBatch(),name(PitchBatch),
           available.canBatch() ?
           tr(L"合并多路音高估计，额外占用显存。",L"複数の音声をまとめて処理し、VRAM を多く使います。",
              L"Groups pitch requests. Uses more VRAM.") :
           tr(L"需全程 PyTorch CUDA 和 CUDA Graph。",L"全段 PyTorch CUDA と CUDA Graph が必要です。",
              L"Requires PyTorch CUDA and CUDA Graph."));
    option(ShareLoad,batching?2:1,available.metrics,true,name(ShareLoad),
           tr(L"所有客户端（含局域网）可查看 CPU、GPU 和内存负载。",
              L"LAN を含む全端末に CPU・GPU・メモリ負荷を表示します。",
              L"All clients (incl. LAN) see CPU, GPU and RAM use."));
}
} // namespace vc
