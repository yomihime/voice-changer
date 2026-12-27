#pragma once
#include "panel.hpp"

namespace vc {
inline Args recipeVariants(const Json& plan) {
    Args found;
    const auto& offered=get(plan,"hybrid_variants");
    if (get(plan,"engine")=="rvc-hybrid" && offered.is_array())
        for (auto id:{"cpu","ov-only","ort-only","cuda-only","cuda","torch-cuda","torch-ort","torch-ov","torch-all",
                     "rtx-only","torch-rtx-cuda","torch-rtx-ort","torch-rtx-ov","torch-rtx-all"})
            if (std::find(offered.begin(),offered.end(),id)!=offered.end()) found.push_back(wide(id));
    return found;
}

inline Args recipeArgs(bool fetch,const Text& zip,const fs::path& path,const Text& variant) {
    Args args{L"recipes",fetch?L"fetch":L"plan",L"--package",zip,fetch?L"--plan":L"--out",path.native()};
    if (fetch) args.insert(args.end(),{L"--jobs",L"3"});
    if (!variant.empty()) args.insert(args.end(),{L"--variant",variant});
    return args;
}

inline Text App::variantName(const Text& variant) const {
    if (variant==L"rtx-only") return L"TensorRT-RTX";
    if (variant.rfind(L"torch-rtx-",0)==0) return L"TensorRT-RTX + "+variantName(L"torch-"+variant.substr(10));
    if (variant==L"cpu") return L"CPU · OpenVINO + ORT";
    if (variant==L"ov-only") return tr(L"仅 OpenVINO",L"OpenVINO のみ",L"OpenVINO only");
    if (variant==L"ort-only") return tr(L"仅 ORT CPU",L"ORT CPU のみ",L"ORT CPU only");
    if (variant==L"cuda-only") return tr(L"CUDA（无 OpenVINO）",L"CUDA（OpenVINO なし）",L"CUDA without OpenVINO");
    if (variant==L"cuda") return L"ORT CUDA + OpenVINO";
    if (variant==L"torch-cuda") return L"PyTorch CUDA";
    if (variant==L"torch-ort") return L"PyTorch CUDA + ORT CUDA";
    if (variant==L"torch-ov") return L"PyTorch CUDA + OpenVINO";
    if (variant==L"torch-all") return L"PyTorch CUDA + ORT CUDA + OpenVINO";
    return {};
}

inline void App::chooseDependencies() {
    if (locked()) return;
    Args options;
    for (auto& e:engines) options.push_back(engineTitle(e)+(get(e,"active")==true?
        tr(L"  ·  当前",L"  ·  選択中",L"  ·  Current"):L""));
    options.push_back(tr(L"从本地 ZIP 继续…",L"ローカル ZIP から再開…",L"Resume from ZIP…"));
    int i=engines.empty()?0:menu(Fetch,options);
    if (i<0 || locked()) return;
    if (i==int(engines.size())) {
        Text zip=pick(win,zipFilter,false,false,suggestedZip());
        if (!zip.empty() && !locked()) install(zip);
    } else dependencies(engines[i]);
}

inline void App::dependencies(const Json& engine,const Text& selection) {
    auto expected=field(engine,"sha256");
    Args args{L"engines",L"dependencies",field(engine,"engine_id"),L"--expected",expected};
    if (!selection.empty()) {
        progressFile=work/(uuid()+L".json");
        args.insert(args.end(),{L"--prepare",selection,L"--progress-file",progressFile.native()});
    }
    Text label=name(Fetch)+L"   ·   "+engineTitle(engine);
    run(label,[c=cli,args]{return c.call(args);},[this,engine,expected,selection,label](Json j) {
        if (locked()) return;
        if (get(j,"bundled")==true) {
            inform(tr(L"此版本使用独立运行环境或自定义依赖。请用匹配的完整引擎 ZIP 更新。",
                      L"専用環境またはカスタム構成です。対応する完全版 ZIP で更新してください。",
                      L"Bundled or custom environment. Use a matching full engine ZIP to update."));
            return;
        }
        if (get(j,"complete")==true) {
            inform(engineTitle(engine)+L"\n\n"+tr(L"当前所选依赖完整，无需重新安装。",
                   L"選択した依存関係はすべて導入済みです。",L"All selected packages verified. No changes needed."));
            return;
        }
        if (selection.empty()) {
            Popup popup(dpi,language,dark);
            popup.logo=largeIcon;
            popup.heading=label;
            popup.setDependencies(get(j,"packages"),field(j,"variant"),true);
            if (showMenu(popup)!=0 || locked()) return;
            return dependencies(engine,popup.selection);
        }
        planRecipe(field(j,"package"),selection==L"fixed"?Text{}:selection,field(j,"sha256"),expected);
    });
    trackTask(Fetch,label,true);
}

inline Text App::recipePrompt(const Json& plan,const Text& zip,const Text& variant) const {
    auto sources=L"PyPI   "+downloadLabel(field(plan,"source_id"));
    if (get(plan,"engine")!="rvc-hybrid" || variant.rfind(L"torch-",0)==0) sources+=L"   +   PyTorch CUDA";
    auto& bytes=get(plan,"download_bytes");
    wchar_t size[64]{};
    if (bytes.is_number()) _snwprintf_s(size,_TRUNCATE,L"%.2f MiB",bytes.get<double>()/1048576.0);
    return tr(L"确认获取以下依赖包？",L"以下の依存パッケージを取得しますか？",
              L"Fetch these dependencies?")+L"\n\n"+engineTitle(plan)+L"\n"+
           (variant.empty()?L"":variantName(variant)+L"\n")+
           tr(L"依赖包",L"依存パッケージ",L"Dependencies")+L"  "+field(plan,"count")+L"    ·    "+
           tr(L"本地可复用",L"再利用できるもの",L"Available locally")+L"  "+field(plan,"cached",L"—")+L"\n"+
           tr(L"需下载",L"ダウンロード",L"Download")+L"  "+size+L"  ("+field(plan,"download_bytes",L"—")+
           L" bytes)\n"+sources+L"    ·    "+
           downloadLabel(field(plan,"mode"))+L"\n\n"+zip;
}

inline void App::planRecipe(const Text& zip,const Text& variant,const Text& digest,const Text& existing) {
    // Each --out is create-only. Bind fetch to the exact plan reviewed by the user.
    auto path=work/(uuid()+L".recipe");
    auto label=tr(L"准备依赖",L"依存関係の準備",L"Preparing dependencies");
    auto args=recipeArgs(false,zip,path,variant);
    bool choose=variant.empty() && existing.empty();
    if (choose) args.push_back(L"--choices");
    run(label,[c=cli,args]{return c.call(args);},
        [this,path,zip,variant,digest,existing,choose](Json j) {
            auto& plan=get(j,"plan");
            auto choices=recipeVariants(plan);
            auto selected=variant;
            auto changed=tr(L"依赖计划已变化，请重新选择组件包。",
                            L"取得内容が変更されました。パッケージを選び直してください。",
                            L"The dependency plan changed. Select the package again.");
            if (!digest.empty() && field(plan,"sha256")!=digest) { note(changed,true); return; }
            if (choose) {
                Popup popup(dpi,language,dark);
                popup.logo=largeIcon;
                popup.heading=name(Fetch)+L"   ·   "+engineTitle(plan);
                popup.setDependencies(get(j,"packages"),field(plan,"variant",L"fixed"),false);
                if (showMenu(popup)!=0 || locked()) { note(name(Cancel)); return; }
                selected=popup.fixed()?Text{}:popup.selection;
                if (selected!=field(plan,"variant"))
                    return planRecipe(zip,selected,field(plan,"sha256"));
            } else if ((!variant.empty() && (field(plan,"variant")!=variant || field(plan,"sha256")!=digest ||
                        std::find(choices.begin(),choices.end(),variant)==choices.end())) ||
                       (choices.empty() && !get(plan,"hybrid_variants").empty())) {
                note(changed,true);
                return;
            }
            if (get(plan,"ready")!=true) {
                note(tr(L"需要本地文件，详见日志。",L"ローカルファイルが必要です。ログを確認してください。",
                        L"Local files required. See Logs.")+L"\n"+summary(get(plan,"unresolved"))+
                        L"\n"+summary(get(plan,"local_required")),true);
                return;
            }
            if (!ask(recipePrompt(plan,zip,selected)) || locked()) {note(name(Cancel));return;}
            command(Fetch,recipeArgs(true,zip,path,selected),true,[this,existing](Json receipt) {
                auto package=field(receipt,"package");
                note(package);
                install(package,true,existing);
            });
        });
    trackTask(existing.empty()?Install:Fetch,label,true);
}
inline Text taskStage(const Popup& p,const Text& key) {
    if (key==L"index") return p.local(L"查询软件源",L"配布元を確認中",L"Looking up packages");
    if (key==L"retry") return p.local(L"重试下载",L"再試行中",L"Retrying");
    if (key==L"download") return p.local(L"正在下载",L"ダウンロード中",L"Downloading");
    if (key==L"generate") return p.local(L"正在本机生成",L"この PC で作成中",L"Generating locally");
    if (key==L"verified") return p.local(L"校验通过",L"検証済み",L"Verified");
    if (key==L"assemble") return p.local(L"组装离线包",L"ZIP を作成中",L"Building offline ZIP");
    if (key==L"uv") return p.local(L"安装依赖",L"依存関係を導入中",L"Installing dependencies");
    if (key==L"probe") return p.local(L"检查引擎",L"エンジンを確認中",L"Checking engine");
    if (key==L"extract") return p.local(L"解压文件",L"展開中",L"Extracting");
    if (key==L"reuse") return p.local(L"检查已有环境",L"既存の環境を確認中",L"Checking local files");
    if (key==L"verify") return p.local(L"校验文件",L"ファイルを検証中",L"Verifying files");
    return p.local(L"准备中",L"準備中",L"Preparing");
}

inline void showSnapshot(Popup& p,const Json& snap) {
    auto size=[](const Json& value){return value.is_number()?value.get<double>():0.;};
    double current=size(get(snap,"current")),total=size(get(snap,"total"));
    p.fraction=total>0?std::clamp(current/total,0.,1.):-1;
    auto age=(GetTickCount64()-p.started)/1000;
    wchar_t amount[96]{};
    if (total==100 && (get(snap,"stage")=="generate" || get(snap,"stage")=="verified"))
        swprintf_s(amount,L"%d%%    ·    %02llu:%02llu",int(current),age/60,age%60);
    else if (total>0)
        swprintf_s(amount,L"%.1f / %.1f MiB    %d%%    ·    %02llu:%02llu",
                   current/1048576.,total/1048576.,int(p.fraction*100),age/60,age%60);
    else swprintf_s(amount,L"%02llu:%02llu",age/60,age%60);
    p.amount=amount;
    p.stage=p.stopping?p.local(L"正在取消",L"中止中",L"Cancelling"):
            taskStage(p,field(snap,"stage",total>0?L"download":L""));
    p.summaryLine=field(snap,"item",p.heading);
    if (p.summaryLine.empty()) p.summaryLine=p.heading;
    if (get(snap,"lines").is_array()) {
        Text log;
        for (auto& line:get(snap,"lines")) if (line.is_string()) log+=wide(line.get<std::string>())+L"\r\n";
        p.setDetails(log);
    }
    RECT area{p.px(18),p.px(60),p.px(p.width-18),p.px(146)};
    if (p.window) InvalidateRect(p.window,&area,FALSE);
}

// DialogBox pumps Win32 messages; only this dialog owns completion while it is open.
inline void App::trackTask(int actionId,const Text& titleText,bool continueNext) {
    if (!busy() || taskOpen) return;
    Popup p(dpi,language,dark);
    p.task=true;
    p.logo=largeIcon;
    p.heading=titleText;
    p.stage=taskStage(p,L"");
    p.summaryLine=titleText;
    if (cancelable) p.cancel=[this] {write(cancelFile,true);};
    Json result;
    Text failure;
    p.poll=[&] {
        bool complete=job.wait_for(0ms)==std::future_status::ready;
        if (complete) KillTimer(p.window,2);
        auto snap=progressFile.empty()?Json::object():read(progressFile);
        if (snap.is_object()) showSnapshot(p,snap);
        if (!complete) return;
        try {result=job.get();}
        catch (const std::exception& e) {failure=wide(e.what());}
        p.done=true;
        p.error=!failure.empty();
        if (!p.error && continueNext) return p.finish(1);
        p.stage=p.error?(failure==L"CANCELLED"?tr(L"操作已取消",L"中止しました",L"Cancelled"):
            tr(L"操作失败",L"処理に失敗しました",L"Failed")):tr(L"已完成",L"完了",L"Completed");
        if (!p.error) p.fraction=1;
        p.summaryLine=p.error?failure.substr(0,failure.find_first_of(L"\r\n")):titleText;
        p.setDetails(p.details+(p.error?failure:p.stage)+L"\r\n");
        if (p.error && !p.expanded) {p.expanded=true;p.refreshTask(true);}
        else p.refreshTask();
        if (GetFocus()!=p.viewer) SetFocus(GetDlgItem(p.window,Popup::base+1));
    };
    taskOpen=true;
    p.show(win);
    taskOpen=false;
    if (!p.done) return; // A dialog creation failure leaves the normal tick handler in charge.
    std::error_code ec;
    if (!progressFile.empty()) fs::remove(progressFile,ec);
    if (!cancelFile.empty()) fs::remove(cancelFile,ec);
    progressFile.clear();
    cancelFile.clear();
    progress.clear();
    cancelable=false;
    auto callback=std::move(completed);
    if (!p.details.empty()) log+=p.details;
    if (p.error) {
        retrySetup=failure==L"CANCELLED"?0:actionId;
        note(failure,retrySetup!=0);
        return;
    }
    retrySetup=0;
    if (!continueNext) note(titleText+L"   ✓");
    if (callback) callback(std::move(result));
}
} // namespace vc
