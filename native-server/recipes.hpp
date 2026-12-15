#pragma once
#include "panel.hpp"

namespace vc {
inline Args recipeVariants(const Json& plan) {
    Args found;
    const auto& offered=get(plan,"hybrid_variants");
    if (get(plan,"engine")=="rvc-hybrid" && offered.is_array())
        for (auto id:{"cpu","ov-only","ort-only","cuda-only","cuda"})
            if (std::find(offered.begin(),offered.end(),id)!=offered.end()) found.push_back(wide(id));
    return found;
}

inline Args recipeArgs(bool fetch,const Text& zip,const fs::path& path,const Text& variant) {
    Args args{L"recipes",fetch?L"fetch":L"plan",L"--package",zip,fetch?L"--plan":L"--out",path.native()};
    if (!variant.empty()) args.insert(args.end(),{L"--variant",variant});
    return args;
}

inline Text App::variantName(const Text& variant) const {
    if (variant==L"cpu") return L"CPU · OpenVINO + ORT";
    if (variant==L"ov-only") return tr(L"仅 OpenVINO",L"OpenVINO のみ",L"OpenVINO only");
    if (variant==L"ort-only") return tr(L"仅 ORT CPU",L"ORT CPU のみ",L"ORT CPU only");
    if (variant==L"cuda-only") return tr(L"CUDA（无 OpenVINO）",L"CUDA（OpenVINO なし）",L"CUDA without OpenVINO");
    if (variant==L"cuda") return L"CUDA + OpenVINO";
    return {};
}

inline void App::variantChoices(Popup& popup,const Args& variants) const {
    popup.variantPrompt=true;
    popup.logo=largeIcon;
    popup.heading=tr(L"选择 Hybrid 推理组件",L"Hybrid の推論コンポーネントを選択",L"Choose Hybrid components");
    for (const auto& variant:variants) {
        auto description=variant==L"cpu"?
            tr(L"默认选项。安装 OpenVINO 和 ONNX Runtime CPU。",
               L"既定の構成です。OpenVINO と ONNX Runtime CPU を使用します。",
               L"Default. Includes OpenVINO and ONNX Runtime for CPU."):
            variant==L"ov-only"?
            tr(L"使用 OpenVINO 在 CPU 上运行，不安装 ONNX Runtime。",
               L"CPU 上で OpenVINO を使用します。ONNX Runtime は含みません。",
               L"Run on CPU with OpenVINO. Excludes ONNX Runtime."):
            variant==L"ort-only"?
            tr(L"使用 ONNX Runtime 在 CPU 上运行，不安装 OpenVINO。",
               L"CPU 上で ONNX Runtime を使用します。OpenVINO は含みません。",
               L"Run on CPU with ONNX Runtime. Excludes OpenVINO."):
            variant==L"cuda-only"?
            tr(L"可选择全程 CUDA 或全程 ORT CPU，不能混用。",
               L"全段階で CUDA または ORT CPU のいずれかを使用します。",
               L"Choose CUDA or ORT CPU for the entire route. No mixed stages."):
            tr(L"可在各阶段混用 CPU 和 CUDA。需要兼容的 NVIDIA 驱动。",
               L"CPU と CUDA の併用が可能です。要 NVIDIA ドライバー。",
               L"Mix CPU and CUDA stages. Requires a compatible NVIDIA driver.");
        popup.items.push_back(variantName(variant)+L"\n"+description);
    }
    popup.items.push_back(name(Cancel));
    popup.items.push_back(tr(L"查看下载计划",L"取得内容を確認",L"Review download"));
}

inline Text App::recipePrompt(const Json& plan,const Text& zip,const Text& variant) const {
    auto sources=L"PyPI   "+field(plan,"source_id");
    if (get(plan,"engine")!="rvc-hybrid") sources+=L"   +   PyTorch CUDA";
    if (variant.empty())
        return name(Fetch)+L" ?\n\n"+zip+L"\n"+field(plan,"count")+L" wheels   ·   "+
            field(plan,"download_bytes")+L" bytes\n"+sources+L"\n"+field(plan,"mode");
    auto& bytes=get(plan,"download_bytes");
    wchar_t size[64]{};
    if (bytes.is_number()) _snwprintf_s(size,_TRUNCATE,L"%.2f MiB",bytes.get<double>()/1048576.0);
    return tr(L"确认获取以下依赖包？",L"以下の依存パッケージを取得しますか？",
              L"Fetch these dependencies?")+L"\n\n"+variantName(variant)+L"\n"+
           tr(L"依赖包",L"依存パッケージ",L"Dependencies")+L"  "+field(plan,"count")+L"    ·    "+
           tr(L"已缓存",L"キャッシュ済み",L"Cached")+L"  "+field(plan,"cached",L"—")+L"\n"+
           tr(L"需下载",L"ダウンロード",L"Download")+L"  "+size+L"  ("+field(plan,"download_bytes",L"—")+
           L" bytes)\nPyPI   "+downloadLabel(field(plan,"source_id"))+L"    ·    "+
           downloadLabel(field(plan,"mode"))+L"\n\n"+zip;
}

inline void App::planRecipe(const Text& zip,const Text& variant,const Text& digest) {
    // Each --out is create-only. Bind fetch to the exact plan reviewed by the user.
    auto path=work/(uuid()+L".recipe");
    run(name(Fetch),[c=cli,args=recipeArgs(false,zip,path,variant)]{return c.call(args);},
        [this,path,zip,variant,digest](Json j) {
            auto& plan=get(j,"plan");
            auto choices=recipeVariants(plan);
            auto selected=variant;
            auto changed=tr(L"依赖计划已变化，请重新选择组件包。",
                            L"取得内容が変更されました。パッケージを選び直してください。",
                            L"The dependency plan changed. Select the package again.");
            if (variant.empty() && !choices.empty()) {
                Popup popup(dpi,language,dark);
                variantChoices(popup,choices);
                int index=showMenu(popup);
                if (index<0 || index>=int(choices.size()) || locked()) { note(name(Cancel)); return; }
                selected=choices[index];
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
            command(Fetch,recipeArgs(true,zip,path,selected),true,[this](Json receipt) {
                auto package=field(receipt,"package");
                note(package);
                install(package);
            });
        });
}
} // namespace vc
