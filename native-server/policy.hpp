#pragma once
#include "panel.hpp"

namespace vc {
inline Text App::invalidPolicy() const {
    auto current=packagePolicy();
    if (current.runtimePolicy && !current.runtimes)
        return tr(L"请至少允许一种已安装的运行时。",L"導入済みのランタイムを 1 つ以上許可してください。",
                  L"Allow at least one installed runtime.");
    if (current.standaloneRtx)
        return tr(L"请允许 TensorRT-RTX、所有阶段的 CUDA 和 CUDA Graph。",
                  L"TensorRT-RTX、全段階の CUDA と CUDA Graph を許可してください。",
                  L"Allow TensorRT-RTX, CUDA at all stages and CUDA Graph.");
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
        if (savedPolicy.is_null() && inference.settings()==HybridLaunch{}.settings())
            return true;
        return reject(hybridNote());
    }
    if (!inference.setSlots(inference.slots))
        return reject(tr(L"请重新选择预热模型。",L"モデルを選び直してください。",L"Select the models again."));
    launch=packagePolicy();
    if (!launch.launchable()) return reject(invalidPolicy());
    if (!cpuLimit(launch.cpuCores)) {
        cpuPage=true;
        return reject(tr(L"当前不可用，请重新选择 CPU 核心。",L"CPU コアを選び直してください。",
                         L"Selected CPU cores unavailable. Choose another group."));
    }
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

inline Args splitWarmSlots(const Text& slots) {
    Args result;
    for (size_t pos=0;pos<slots.size();) {
        auto end=slots.find(L',',pos);
        result.push_back(slots.substr(pos,end-pos));
        if (end==Text::npos) break;
        pos=end+1;
    }
    return result;
}
inline Text cacheLimit(int mib) {
    return mib%1024 ? std::to_wstring(mib)+L" MiB" : std::to_wstring(mib/1024)+L" GiB";
}
inline Text cacheDuration(int sec) {
    return sec%60 ? std::to_wstring(sec)+L" s" : std::to_wstring(sec/60)+L" min";
}
inline void App::policyAction(int id) {
    if (id==WarmPicker && slotPage) {
        slotPage=false;
        InvalidateRect(win,nullptr,FALSE);
        return;
    }
    if (id==CpuPage && page==Policy && hasCpuOptions()) {
        cpuPage=!cpuPage;
        cachePage=slotPage=false;
        InvalidateRect(win,nullptr,FALSE);
        return;
    }
    if (id==CachePage && page==Policy && hasCache()) {
        cachePage=!cachePage;
        InvalidateRect(win,nullptr,FALSE);
        return;
    }
    if (page!=Policy || !canEditPolicy()) return;
    auto available=packagePolicy();
    if (cpuPage && hasCpuOptions()) {
        if (id==CpuReset) {
            inference.cpuThreads=0;
            inference.cpuCores=L"auto";
            inference.cpuHistory=false;
        } else if (id==CpuFamily) {
            Args labels;
            const auto keys=cpuChoices();
            for (const auto& key:keys) labels.push_back(coreName(key));
            int picked=menu(id,labels,coreName(inference.cpuCores));
            if (picked<0 || !canEditPolicy()) return;
            inference.cpuCores=keys.at(picked);
            inference.cpuThreads=std::min(inference.cpuThreads,cpuLimit(inference.cpuCores));
        } else if (id==CpuThreads) {
            Args labels;
            for (int i=0;i<=cpuLimit(inference.cpuCores);++i) labels.push_back(threadName(i));
            int picked=menu(id,labels,threadName(inference.cpuThreads));
            if (picked<0 || !canEditPolicy()) return;
            inference.cpuThreads=picked;
        } else if (id==CpuHistory && available.permits(HybridLaunch::Ov)) {
            inference.cpuHistory=!inference.cpuHistory;
        } else return;
    } else if (id==WarmPicker) {
        run(tr(L"读取模型列表",L"モデルを読み込み中",L"Reading models"),
            [c=cli]{return c.call({L"engines",L"slots"});},[this](Json j){
                if (page!=Policy || cachePage || cpuPage || !get(j,"slots").is_array()) return;
                slotRows=j["slots"];
                for (auto& key:splitWarmSlots(inference.slots)) {
                    if (std::none_of(slotRows.begin(),slotRows.end(),[&](const Json& row){return field(row,"slot")==key;}))
                        slotRows.push_back({{"slot",utf8(key)},{"name",utf8(tr(L"已移除",L"削除済み",L"Removed"))}});
                }
                slotOffset=0;
                slotPage=true;
                note(tr(L"选择后点完成。启动服务时保存。",L"選んで完了を押してください。起動時に保存します。",L"Select models and choose Done. Saved on service start."));
            });
        return;
    } else if (slotPage && id==WarmPrev && slotOffset>=6) slotOffset-=6;
    else if (slotPage && id==WarmNext && slotOffset+6<int(slotRows.size())) slotOffset+=6;
    else if (slotPage && id==WarmClear) inference.slots.clear();
    else if (slotPage && id>=WarmFirst && id<=WarmLast) {
        int n=slotOffset+id-WarmFirst;
        if (n>=int(slotRows.size())) return;
        auto selected=splitWarmSlots(inference.slots);
        auto key=field(slotRows[n],"slot");
        auto it=std::find(selected.begin(),selected.end(),key);
        if (it!=selected.end()) selected.erase(it);
        else if (selected.size()<4 && !field(slotRows[n],"format").empty()) selected.push_back(key);
        else return;
        Text joined;
        for (auto& value:selected) joined+=(joined.empty()?L"":L",")+value;
        inference.setSlots(joined);
    } else if (cachePage && hasCache() && (id==CacheSize || id==CacheTime)) {
        bool size=id==CacheSize;
        if (size?!available.cacheRam:available.cacheVram!=L"auto") return;
        int& current=size?inference.cacheRamMiB:inference.cacheVramSeconds;
        std::vector<int> values=size?std::vector<int>{256,512,1024,2048,4096,8192,16384,32768,65536}:
                                     std::vector<int>{5,10,15,30,60,120,300,600,1800,3600};
        Args labels;
        auto format=size?cacheLimit:cacheDuration;
        for (int v:values) labels.push_back(format(v));
        int picked=menu(id,labels,format(current));
        if (picked<0 || !canEditPolicy()) return;
        current=values[picked];
    } else if (id>=PermitTorch && id<=PermitOv) {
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
    else if (cachePage && hasCache() && id==CacheDisk) inference.cacheDisk=!inference.cacheDisk;
    else if (cachePage && hasFastCache() && id==CacheFast && available.cacheDisk) inference.cacheFast=!inference.cacheFast;
    else if (cachePage && hasCache() && id==CacheRam) inference.cacheRam=!inference.cacheRam;
    else if (cachePage && hasCache() && id==CachePredict && inference.cacheVram!=L"off") inference.predict=!inference.predict;
    else if (cachePage && hasCache() && id>=CacheOff && id<=CacheKeep)
        inference.cacheVram=id==CacheKeep?L"keep":id==CacheOff?L"off":L"auto";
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
    const Text cacheTitle=tr(L"推理档位缓存",L"プリセットキャッシュ",L"Preset cache");
    if (cpuPage && hasCpuOptions()) {
        const int limit=cpuLimit(inference.cpuCores);
        const auto choices=cpuChoices();
        const bool caches=cacheGroup(choices.back());
        s.box(x,84,w,449,p.paper,16,p.line);
        s.label(x+22,97,w-280,36,tr(L"CPU 推理",L"CPU 推論",L"CPU inference"),p.ink,19,600);
        button(CpuReset,x+w-265,96,120,Outline,edit,tr(L"恢复默认",L"初期設定",L"Reset"),36);
        button(CpuPage,x+w-135,96,113,Soft,true,tr(L"返回",L"戻る",L"Back"),36);
        s.label(x+22,142,w-44,48,tr(L"限制仅作用于 Hybrid 工作进程，包括 GPU 推理的 CPU 部分。下次启动服务时生效。",
            L"Hybrid の処理全体に適用します。GPU 推論の CPU 処理も含みます。次回の起動時に有効になります。",
            L"Applies to the Hybrid worker, including CPU work for GPU routes. Takes effect on the next start."),p.muted,14,400,DT_WORDBREAK);
        s.label(x+22,200,205,40,caches?tr(L"核心 / 缓存组",L"コア / キャッシュ",L"Cores / cache"):tr(L"核心类型",L"コアの種類",L"Core type"),p.ink,16,600);
        button(CpuFamily,x+233,200,w-255,Selector,edit && (choices.size()>1 || !limit),
               limit?coreName(inference.cpuCores):tr(L"不可用",L"使用不可",L"Unavailable"));
        s.label(x+22,255,205,40,tr(L"推理线程上限",L"推論スレッドの上限",L"Inference thread limit"),p.ink,16,600);
        button(CpuThreads,x+233,255,w-255,Selector,edit && limit,threadName(std::min(inference.cpuThreads,limit)));
        s.label(x+22,307,w-44,46,caches?
            tr(L"同一缓存组的核心共享末级缓存。手动限制线程数时，会优先使用同组的不同物理核心。",
               L"同じグループのコアは最終レベルのキャッシュを共有します。スレッド数を指定すると同じグループの物理コアを優先します。",
               L"A group shares the last-level cache. Manual thread limits favor separate physical cores in one group."):
            tr(L"自动由引擎分配。手动设置时优先使用不同的物理核心。",
            L"自動ではエンジンに任せます。手動では別々の物理コアを優先します。",
            L"Auto lets the engine decide. Manual limits use separate physical cores first."),p.muted,14,400,DT_WORDBREAK);
        s.box(x+22,353,w-44,1,p.line);
        s.label(x+22,365,w-215,40,tr(L"增量推理 · 实验性",L"差分推論 · 試験提供",L"Incremental inference · Experimental"),p.ink,16,600);
        toggle(CpuHistory,x+w-185,365,163,inference.cpuHistory && available.permits(HybridLaunch::Ov),available.permits(HybridLaunch::Ov),L"OpenVINO");
        s.label(x+22,419,w-44,97,tr(L"全程 OpenVINO CPU。E / D / F / G 支持 200 ms 分块和 3 或 10 秒历史。G 档搭配 3 秒历史也可选 400 ms。能减轻负载，音色可能略变，重新开口时可能有延迟。",
            L"全段 OpenVINO CPU で E / D / F / G は 200 ms、履歴 3 秒か 10 秒に対応。G は履歴 3 秒なら 400 ms も使えます。負荷が軽くなりますが、声色の変化や話し始めの遅れが出ることがあります。",
            L"OpenVINO CPU only. E / D / F / G support 200 ms blocks with 3 or 10 s of history. G also supports 400 ms with 3 s. Reduces load but may affect timbre or delay speech after a pause."),p.muted,14,400,DT_WORDBREAK);
        return;
    }
    if (slotPage) {
        auto selected=splitWarmSlots(inference.slots);
        s.box(x,84,w,449,p.paper,16,p.line);
        s.label(x+22,97,w-184,36,tr(L"启动预热模型",L"起動時に読み込むモデル",L"Prewarm models")+L"    "+
            std::to_wstring(selected.size())+L" / 4",p.ink,19,600);
        button(WarmPicker,x+w-142,96,120,Primary,true,tr(L"完成",L"完了",L"Done"),36);
        s.label(x+22,137,w-44,30,tr(L"当前模型自动加载。额外模型会增加启动时间和内存占用。",
            L"現在のモデルは自動です。追加すると起動時間とメモリ使用量が増えます。",
            L"The active model loads automatically. Extra models take time and memory."),p.muted,14);
        if (slotRows.empty()) s.label(x+22,198,w-44,38,tr(L"没有可选的 RVC 模型",L"RVC モデルがありません",L"No RVC models found"),p.muted);
        for (int i=0;i<6 && slotOffset+i<int(slotRows.size());++i) {
            auto& row=slotRows[slotOffset+i];
            auto key=field(row,"slot"),format=field(row,"format");
            bool on=std::find(selected.begin(),selected.end(),key)!=selected.end();
            button(WarmFirst+i,x+22,174+i*48,w-44,on?CheckOn:Check,
                edit && (on || (!format.empty() && selected.size()<4)),L"#"+key+L"     "+field(row,"name")+L"\t\t"+format,40);
        }
        button(WarmClear,x+22,474,143,Soft,edit && !selected.empty(),tr(L"清空选择",L"選択を解除",L"Clear all"));
        button(WarmPrev,x+w-273,474,120,Outline,edit && slotOffset>0,tr(L"上一页",L"前へ",L"Previous"));
        button(WarmNext,x+w-142,474,120,Outline,edit && slotOffset+6<int(slotRows.size()),tr(L"下一页",L"次へ",L"Next"));
        return;
    }
    if (hasCache() && cachePage) {
        const bool retain=available.cacheVram!=L"off";
        s.box(x,84,w,449,p.paper,16,p.line);
        s.label(x+22,97,w-196,36,cacheTitle+L"   ·   TensorRT-RTX",p.ink,19,600);
        button(CachePage,x+w-142,96,120,Soft,true,tr(L"返回",L"戻る",L"Back"),36);
        s.label(x+22,151,112,38,tr(L"显存",L"ビデオメモリ",L"VRAM"),p.ink,16,600);
        const int col=(w-153)/3;
        for (int i=0;i<3;++i) {
            const bool selected=available.cacheVram==(i==0?L"off":i==1?L"auto":L"keep");
            button(CacheOff+i,x+131+i*col,151,col-4,selected?ToggleOn:ToggleOff,edit,
                   i==0?tr(L"关闭",L"オフ",L"Off"):i==1?tr(L"自动释放",L"自動解放",L"Auto release"):
                   tr(L"保留上一档",L"前回を保持",L"Keep previous"),38);
        }
        button(CacheTime,x+w-168,194,142,Selector,edit && available.cacheVram==L"auto",cacheDuration(available.cacheVramSeconds),35);
        buttons.at(CacheTime).accessiblePrefix=tr(L"显存释放倒计时 ",L"自動解放までの時間 ",L"VRAM release delay ");
        s.label(x+22,191,w-203,40,available.cacheVram==L"auto"?
            tr(L"备用计算图到期释放，显存紧张时提前释放。",L"待機中のグラフは指定時間後、または空き容量が減ると解放します。",
               L"Release the spare graph after this delay or sooner if VRAM runs low."):
            retain?tr(L"显存紧张时仍会释放备用计算图。",L"空き容量が減ると待機中のグラフを解放します。",
                      L"Release the spare graph only when VRAM runs low."):
                   tr(L"不保留备用计算图。",L"待機用のグラフは保持しません。",L"No spare graph is kept."),p.muted,14,400,DT_WORDBREAK);
        const bool fast=hasFastCache();
        const int step=fast?60:72;
        auto row=[&](int id,int top,bool on,bool enabled,const Text& caption,const Text& hint) {
            s.box(x+22,top,w-44,1,p.line);
            toggle(id,x+22,top+(step-38)/2,207,on,enabled,caption);
            s.label(x+248,top+(step-54)/2,w-(id==CacheRam?428:270),54,hint,p.muted,14,400,DT_WORDBREAK);
        };
        row(CachePredict,235,available.predict && retain,retain,tr(L"预测预热",L"先読み",L"Prewarm"),
            retain?tr(L"本机客户端连接或选档时，空闲引擎提前准备。",L"接続時や設定の選択時に、空いているエンジンで準備します。",
                       L"Prepare on local connect or preset selection while idle."):
                   tr(L"请先开启显存缓存。",L"ビデオメモリの保持が必要です。",L"Enable VRAM caching first."));
        row(CacheRam,235+step,available.cacheRam,true,tr(L"系统内存",L"メインメモリ",L"System RAM"),
            tr(L"缓存上限，服务停止时释放。",L"上限です。停止時に解放します。",L"Limit. Freed on stop."));
        button(CacheSize,x+w-168,235+step+(step-38)/2,142,Selector,edit && available.cacheRam,cacheLimit(available.cacheRamMiB),38);
        row(CacheDisk,235+step*2,available.cacheDisk,true,tr(L"磁盘",L"ディスク",L"Disk"),
            tr(L"重启后复用编译结果。关闭不会删除已有文件。",L"再起動後も再利用します。オフにしてもファイルは残ります。",
               L"Reuse builds after restart. Turning off keeps existing files."));
        if (fast) row(CacheFast,235+step*3,available.cacheDisk && available.cacheFast,available.cacheDisk,
            tr(L"快速磁盘缓存",L"高速キャッシュ",L"Fast disk cache"),
            available.cacheDisk?tr(L"加快读取，每个档位占用更多磁盘空间。",L"読み込みを速めます。設定ごとに使うディスク容量が増えます。",
                                   L"Faster loading uses more disk space per preset."):
                                tr(L"请先开启磁盘缓存。",L"ディスクキャッシュをオンにしてください。",L"Enable disk caching first."));
        const bool warning=!available.cacheDisk && !available.cacheRam;
        s.label(x+22,fast?475:458,w-44,fast?48:60,warning?tr(L"磁盘和内存均已关闭，切换档位可能重新编译。",L"切り替え時に再コンパイルが発生することがあります。",
            L"Without disk or RAM caching, switching may require recompilation."):
            !available.standaloneRtx && (!available.permits(HybridLaunch::Torch) || available.pitchBatch)?
            tr(L"使用兼容的 RTX 路线时生效。请允许 PyTorch 并关闭音高微批处理。",
               L"対応する RTX 経路用です。PyTorch を許可し、ピッチ一括処理をオフにしてください。",
               L"Requires a compatible RTX route. Allow PyTorch and disable pitch batching."):
            edit?tr(L"下次启动服务时保存并应用。",L"次回の起動時に保存して適用します。",L"Saved and applied on the next start."):
            tr(L"停止服务后可修改。",L"停止後に変更できます。",L"Stop the service to edit."),
            warning?p.red:p.muted,14,400,DT_WORDBREAK);
        return;
    }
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
        available.standaloneRtx?
            tr(L"RVC v2 32/40/48 kHz F0 · 需全程 CUDA 和 CUDA Graph",
               L"RVC v2 32/40/48 kHz F0 · 全段階の CUDA と CUDA Graph が必要です",
               L"RVC v2 32/40/48 kHz F0 · Requires CUDA and CUDA Graph throughout."):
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
        const Text names[]{available.standaloneRtx?L"TensorRT-RTX":L"PyTorch",L"ONNX Runtime",L"OpenVINO"};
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
    if (hasCpuOptions()) button(CpuPage,x+w-154,353,132,Soft,true,tr(L"CPU 设置",L"CPU 設定",L"CPU settings"),38);
    s.label(x+22,353,w-(hasCpuOptions()?417:280),40,tr(L"额外预热模型（最多 4 个）",L"追加モデル（最大 4 件）",L"Extra models (up to 4)"),p.ink,15,500);
    button(WarmPicker,x+w-(hasCpuOptions()?387:243),353,221,Selector,edit,available.slots.empty()?
        tr(L"选择模型",L"モデルを選択",L"Select models"):L"#"+available.slots,38);
    if (hasCache()) button(CachePage,x+w-210,395,188,Soft,true,cacheTitle+L"  ›",29);
    if (showRuntimes) s.label(x+22,395,w-(hasCache()?244:44),26,hint,available.launchable()?p.muted:p.red,14);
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
