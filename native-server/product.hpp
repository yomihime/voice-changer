#pragma once
#include <windows.h>
#include <wincrypt.h>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <nlohmann/json.hpp>

// Display-only metadata. The updater validates packages independently.
namespace product {
inline std::string version(const std::string& value) {
    if (value.empty() || value.size()>100 || value.front()<'0' || value.front()>'9' ||
        value.find_first_not_of("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.+-")!=std::string::npos)
        return {};
    // Only the three numeric components and optional release tags are public.
    size_t pos=0;
    for (int n=0;n<3;++n) {
        auto start=pos;
        while (pos<value.size() && value[pos]>='0' && value[pos]<='9') ++pos;
        if (start==pos || (n<2 && (pos==value.size() || value[pos++]!='.'))) return {};
    }
    if (pos<value.size() && (pos+1==value.size() || (value[pos]!='-' && value[pos]!='+'))) return {};
    return value;
}
struct Release {
    std::string version, date;
};
// Local builds may carry a user or machine name in the prerelease/build tags.
inline std::string reportVersion(const std::string& value) {
    auto parsed=version(value);
    auto tag=parsed.find_first_of("+-");
    auto core=parsed.substr(0,tag);
    if (tag==std::string::npos) return core;
    auto suffix=parsed.substr(tag,parsed.find('+',tag)-tag);
    for (std::string known:{"-alpha","-beta","-rc","-local"}) {
        if (suffix==known) return core+known;
        if (suffix.rfind(known+".",0)==0 && suffix.size()>known.size()+1 &&
            suffix.size()<=known.size()+4 && suffix.find_first_not_of("0123456789",known.size()+1)==std::string::npos)
            return core+suffix;
    }
    return core;
}

inline std::string localDate(const nlohmann::json& publishedAt) {
    if (!publishedAt.is_number_integer()) return {};
    const auto seconds=publishedAt.get<__time64_t>();
    std::tm local{};
    char date[11]{};
    if (seconds<=0 || _localtime64_s(&local,&seconds)!=0 ||
        !std::strftime(date,sizeof date,"%Y-%m-%d",&local)) return {};
    return date;
}

inline Release appRelease(const std::filesystem::path& bin,const char* app) {
    std::ifstream input(bin/"desktop-app.json",std::ios::binary|std::ios::ate);
    auto size=input.tellg();
    if (size<=0 || size>1024*1024) return {};
    std::string bytes(static_cast<size_t>(size),'\0');
    if (!input.seekg(0).read(bytes.data(),size)) return {};
    auto doc=nlohmann::json::parse(bytes,nullptr,false);
    if (doc.contains("payload") && doc["payload"].is_string()) {
        const auto data=doc["payload"].get<std::string>();
        DWORD n=static_cast<DWORD>(bytes.size());
        if (!CryptStringToBinaryA(data.data(),static_cast<DWORD>(data.size()),CRYPT_STRING_BASE64,
                reinterpret_cast<BYTE*>(bytes.data()),&n,nullptr,nullptr)) return {};
        bytes.resize(n);
        doc=nlohmann::json::parse(bytes,nullptr,false);
    }
    if (!doc.is_object() || doc["app"]!=app || !doc["version"].is_string()) return {};
    auto label=version(doc["version"].get<std::string>());
    if (label.empty()) return {};
    return {label,localDate(doc["publishedAt"])};
}
inline std::string engineName(const std::string& id,const std::string& installed={}) {
    if (id=="vcc") return installed.rfind("3.",0)==0?"VCC v3":
        installed.rfind("1.",0)==0?"VCC Legacy":"VCC";
    if (id=="rvc-official") return "RVC Official";
    if (id=="rvc-hybrid") return "Hybrid";
    return {};
}
// Keep diagnostics independent of free-form model, device and network labels.
inline std::string device(const std::string& id) {
    if (id=="cpu" || id=="CPU") return "CPU";
    if (id=="CUDA+CPU") return id;
    if (id.find("CUDA")!=std::string::npos || id.find("cuda")!=std::string::npos) {
        if (id.rfind("cuda:",0)==0 && id.size()>5 && id.size()<=7 &&
            id.find_first_not_of("0123456789",5)==std::string::npos) return "CUDA "+id.substr(5);
        return "CUDA";
    }
    if (id.find("NPU")!=std::string::npos) return "OpenVINO NPU";
    if (id.find("GPU")!=std::string::npos) return "GPU";
    if (id.find("OpenVINO")!=std::string::npos) return "OpenVINO";
    if (id.find("ROCm")!=std::string::npos) return "ROCm";
    return "—";
}
inline const wchar_t* url(int target,int language) {
    switch(target) {
    case 0: return L"https://github.com/yomihime/voice-changer";
    case 1: return L"https://github.com/yomihime/voice-changer-client";
    case 2: return L"https://github.com/yomihime/voice-changer-hybrid";
    case 3: return language==0?L"https://github.com/yomihime/voice-changer/blob/master/docs/README.zh-CN.md":
        language==2?L"https://github.com/yomihime/voice-changer/blob/master/docs/README.en.md":
                    L"https://github.com/yomihime/voice-changer/blob/master/docs/README.md";
    default: return L"https://github.com/yomihime/voice-changer/issues";
    }
}
}
