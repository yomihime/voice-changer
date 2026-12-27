#pragma once
#include <windows.h>
#include <objbase.h>
#include <shellapi.h>
#include <winhttp.h>
#include <nlohmann/json.hpp>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <future>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

namespace vc {
using Json = nlohmann::json;
using Text = std::wstring;
using Args = std::vector<Text>;
namespace fs = std::filesystem;
using namespace std::chrono_literals;

inline Text wide(const std::string& s) {
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), int(s.size()), nullptr, 0);
    Text out(n, 0);
    if (n) MultiByteToWideChar(CP_UTF8, 0, s.data(), int(s.size()), out.data(), n);
    return out;
}
inline std::string utf8(const Text& s) {
    int n = WideCharToMultiByte(CP_UTF8, 0, s.data(), int(s.size()), nullptr, 0, nullptr, nullptr);
    std::string out(n, 0);
    if (n) WideCharToMultiByte(CP_UTF8, 0, s.data(), int(s.size()), out.data(), n, nullptr, nullptr);
    return out;
}
inline const Json& get(const Json& obj, const char* key) {
    static const Json empty;
    auto it = obj.find(key);
    return it == obj.end() ? empty : *it;
}
inline Text field(const Json& obj, const char* key, const Text& fallback = {}) {
    auto& val = get(obj, key);
    if (val.is_string()) return wide(val.get<std::string>());
    return val.is_number() ? wide(val.dump()) : fallback;
}
inline Json read(const fs::path& file) {
    std::error_code ec;
    // Only a missing file means a fresh installation.
    if (!fs::exists(file,ec) && !ec) return Json::object();
    if (ec || fs::file_size(file, ec) > 1024 * 1024 || ec) return Json(Json::value_t::discarded);
    std::ifstream in(file, std::ios::binary);
    return in ? Json::parse(in, nullptr, false) : Json(Json::value_t::discarded);
}
inline Text uuid() {
    GUID id{};
    if (FAILED(CoCreateGuid(&id))) throw std::runtime_error("Could not generate an instance ID");
    wchar_t value[40]{};
    StringFromGUID2(id, value, 40);
    Text text(value + 1, 36);
    CharLowerBuffW(text.data(), 36);
    return text;
}
inline void write(const fs::path& path, const Json& doc) {
    fs::create_directories(path.parent_path());
    auto temp = path.parent_path() / uuid();
    try {
        std::ofstream out;
        out.exceptions(std::ios::failbit | std::ios::badbit);
        out.open(temp, std::ios::binary);
        out << doc.dump(2);
        out.close();
        fs::rename(temp, path);
    } catch (...) {
        std::error_code ec;
        fs::remove(temp, ec);
        throw;
    }
}
struct Handle {
    HANDLE h = nullptr;
    ~Handle() { reset(); }
    Handle() = default;
    Handle(const Handle&) = delete;
    void reset(HANDLE value = nullptr) {
        if (h && h != INVALID_HANDLE_VALUE) CloseHandle(h);
        h = value;
    }
    HANDLE release() { auto p = h; h = nullptr; return p; }
};
inline Text quote(const Text& arg) {
    Text out = L"\"";
    size_t backslashes = 0;
    for (wchar_t c : arg) {
        if (c == L'\\') { ++backslashes; continue; }
        bool escape = c == L'"';
        out.append(escape ? 2 * backslashes + 1 : backslashes, L'\\');
        out += c;
        backslashes = 0;
    }
    return out.append(2 * backslashes, L'\\') + L'"';
}
struct Host {
    Handle process, input;
    Text instance;
    bool alive() const {
        return process.h && WaitForSingleObject(process.h, 0) == WAIT_TIMEOUT;
    }
    bool owns(const Json& state) const {
        return alive() && input.h && !instance.empty() && field(state, "instance_id") == instance;
    }
    void stop() { input.reset(); } // EOF is private to our vcctl host run.
};

struct HybridLaunch {
    enum Runtime { Torch=1, Ort=2, Ov=4, All=Torch|Ort|Ov };
    int runtimes=All;
    bool standaloneRtx=false; // Shares the NVIDIA permission, but has a distinct worker runtime.
    bool runtimePolicy=false; // Enabled for packages that advertise per-runtime permissions.
    static Text runtimeList(int mask) {
        Text value;
        if (mask&Torch) value=L"torch";
        if (mask&Ort) value+=value.empty()?L"ort":L",ort";
        if (mask&Ov) value+=value.empty()?L"ov":L",ov";
        return value;
    }
    static int runtimeMask(const Text& value) {
        int mask=0;
        for (size_t start=0;;) {
            auto end=value.find(L',',start);
            auto name=value.substr(start,end-start);
            int bit=name==L"torch"?Torch:name==L"ort"?Ort:name==L"ov"?Ov:0;
            if (!bit || (mask&bit)) return 0;
            mask|=bit;
            if (end==Text::npos) return mask;
            start=end+1;
        }
    }
    // ContentVec, F0, decoder. Bit 0 allows CPU, bit 1 CUDA.
    bool npu=false,rocm=false;
    Text policy=L"333", slots, ovGpu; // Empty on pre-1.6 settings. Independent OpenVINO GPU permissions.
    bool metrics=false, warmCpu=false, warmCuda=false, warmAll=false, graph=false, pitchBatch=false;
    bool cacheDisk=true, cacheFast=false, cacheRam=false, predict=true;
    Text cacheVram=L"auto";
    int cacheRamMiB=2048, cacheVramSeconds=30;
    int cpuThreads=0;
    Text cpuCores=L"auto";
    bool cpuHistory=false;
    bool ortCpu=false; // Installed runtime, never a persisted preference.
    bool valid() const {
        return policy.size()==3 && policy.find_first_not_of(L"123")==Text::npos &&
               (ovGpu.empty() || (ovGpu.size()==3 && ovGpu.find_first_not_of(L"01")==Text::npos));
    }
    bool allows(int stage,int device) const { return ((policy.at(stage)-L'0') & device)!=0; }
    bool permits(int mask) const {return !runtimePolicy || (runtimes&mask)!=0;}
    bool canWarmCpu() const { return permits(Ort|Ov) && allows(0,1) && allows(1,1) && allows(2,1); }
    bool canWarmCuda() const { return permits(Ort) && permits(Ov) && !ortCpu && allows(0,2) && allows(1,1) && allows(2,2); }
    bool fullCuda() const { return allows(0,2) && allows(1,2) && allows(2,2); }
    bool canWarmAll() const { return fullCuda() && (permits(Ort) || (permits(Torch) && graph)); }
    bool launchable() const {
        if (!valid()) return false;
        if (!runtimePolicy) return true;
        return permits(Ort) || (permits(Ov) && canWarmCpu()) || (permits(Torch) && fullCuda() && graph);
    }
    bool canGraph() const { return valid() && policy!=L"111"; }
    bool canBatch() const {
        return !standaloneRtx && runtimePolicy && permits(Torch) && graph && valid() && fullCuda();
    }
    HybridLaunch forPackage(bool cuda,const Text& variant={},bool stageOptions=false,int installed=-1) const {
        HybridLaunch result=*this;
        result.standaloneRtx=variant==L"rtx-only";
        result.runtimePolicy=installed>=0;
        if (result.runtimePolicy) {
            result.runtimes&=installed;
            cuda=cuda && result.permits(Torch|Ort);
        }
        result.ortCpu=result.runtimePolicy ? result.permits(Ort) && !result.permits(Ov) :
            variant==L"ort-only" || variant==L"cuda-only";
        if (!cuda) for (auto& digit:result.policy) digit=(digit==L'1' || digit==L'3')?L'1':L'0';
        if (variant==L"cuda-only" && !stageOptions) {
            // Before Hybrid 1.5, without OpenVINO only complete ORT CPU and CUDA routes exist.
            // Intersect the saved stage permissions, never widen them.
            int routes=(result.canWarmCpu()?1:0) | (result.canWarmAll()?2:0);
            result.policy=Text(3,wchar_t(L'0'+routes));
        }
        result.warmCpu&=result.canWarmCpu();
        result.warmCuda&=result.canWarmCuda();
        result.warmAll&=result.canWarmAll();
        result.graph&=result.canGraph();
        result.pitchBatch&=result.canBatch();
        return result;
    }
    Json settings() const {
        Json result={{"policy",utf8(policy)},{"metrics",metrics},{"warmCpu",warmCpu},
                {"warmCuda",warmCuda},{"warmAll",warmAll},{"graph",graph},{"warmSlots",utf8(slots)}};
        if (pitchBatch) result["pitchBatch"]=true;
        if (!cacheDisk) result["cacheDisk"]=false;
        if (cacheFast) result["cacheFast"]=true;
        if (cacheRam) result["cacheRam"]=true;
        if (cpuThreads) result["cpuThreads"]=cpuThreads;
        if (cpuCores!=L"auto") result["cpuCores"]=utf8(cpuCores);
        if (cpuHistory) result["cpuHistory"]=true;
        if (cacheRamMiB!=2048) result["cacheRamMiB"]=cacheRamMiB;
        if (cacheVramSeconds!=30) result["cacheVramSeconds"]=cacheVramSeconds;
        if (!predict) result["predict"]=false;
        if (cacheVram!=L"auto") result["cacheVram"]=utf8(cacheVram);
        if (rocm) result["rocm"]=true;
        if (npu) result["npu"]=true;
        if (!ovGpu.empty()) result["ovGpu"]=utf8(ovGpu);
        if (runtimes!=All) result["runtimes"]=utf8(runtimeList(runtimes));
        return result;
    }
    bool setSlots(const Text& list) {
        Args numbers;
        Text normalized;
        if (!list.empty()) for (size_t pos=0;;) {
            auto end=list.find_first_of(L",，",pos);
            Text value=list.substr(pos,end-pos);
            auto start=value.find_first_not_of(L" ");
            if (start==Text::npos || numbers.size()>=4) return false;
            value=value.substr(start,value.find_last_not_of(L" ")-start+1);
            if (value.size()>3 || value.find_first_not_of(L"0123456789")!=Text::npos || std::stoi(value)>499)
                return false;
            value=std::to_wstring(std::stoi(value));
            if (std::find(numbers.begin(),numbers.end(),value)!=numbers.end()) return false;
            numbers.push_back(value);
            if (!normalized.empty()) normalized+=L",";
            normalized+=value;
            if (end==Text::npos) break;
            pos=end+1;
        }
        slots=normalized;
        return true;
    }
    // No ambient route, metrics consent or extra model loads in a GUI launch.
    static void clearEnvironment(Args& vars) {
        vars.erase(std::remove_if(vars.begin(),vars.end(),[](const Text& v){
            for (auto key:{L"VC_HYBRID_PROFILE=",L"VC_HYBRID_PARALLEL=",L"VC_HYBRID_WARM_SLOTS=",
                           L"VC_HYBRID_WARM_PROFILES=",L"VC_HYBRID_METRICS=",L"VC_HYBRID_POLICY=",L"VC_HYBRID_OV_GPU=",L"VC_HYBRID_NPU=",L"VC_HYBRID_ROCM=",
                           L"VC_HYBRID_CPU_THREADS=",L"VC_HYBRID_CPU_CORES=",L"VC_HYBRID_CPU_MASK=",L"VC_HYBRID_OV_HISTORY=",
                           L"VC_HYBRID_RTX_RAM_MIB=",L"VC_HYBRID_RTX_VRAM_SECONDS=",L"VC_HYBRID_RTX_FAST=",
                           L"VC_HYBRID_RTX_DISK=",L"VC_HYBRID_RTX_RAM=",L"VC_HYBRID_RTX_VRAM=",L"VC_HYBRID_PREDICT=",
                           L"VC_HYBRID_ACCEL=",L"VC_HYBRID_RUNTIMES=",L"VC_HYBRID_PITCH_BATCH="})
                if (!_wcsnicmp(v.c_str(),key,wcslen(key))) return true;
            return false;
        }),vars.end());
    }
    void apply(Args& vars) const {
        if (!launchable()) throw std::runtime_error("Invalid Hybrid policy");
        clearEnvironment(vars);
        if (runtimePolicy) vars.push_back(L"VC_HYBRID_RUNTIMES="+(standaloneRtx && permits(Torch)?Text(L"rtx"):runtimeList(runtimes)));
        vars.push_back(L"VC_HYBRID_POLICY="+policy);
        if (rocm) vars.push_back(L"VC_HYBRID_ROCM=1");
        if (npu) vars.push_back(L"VC_HYBRID_NPU=1");
        if (!ovGpu.empty()) vars.push_back(L"VC_HYBRID_OV_GPU="+ovGpu);
        vars.push_back(metrics?L"VC_HYBRID_METRICS=1":L"VC_HYBRID_METRICS=0");
        vars.push_back(graph && canGraph()?L"VC_HYBRID_ACCEL=graph":L"VC_HYBRID_ACCEL=off");
        if (pitchBatch && canBatch()) vars.push_back(L"VC_HYBRID_PITCH_BATCH=1");
        if (cpuThreads) vars.push_back(L"VC_HYBRID_CPU_THREADS="+std::to_wstring(cpuThreads));
        if (cpuCores!=L"auto") vars.push_back(L"VC_HYBRID_CPU_CORES="+cpuCores);
        if (cpuHistory && permits(Ov)) vars.push_back(L"VC_HYBRID_OV_HISTORY=1");
        if (!cacheDisk) vars.push_back(L"VC_HYBRID_RTX_DISK=0");
        else if (standaloneRtx && cacheFast) vars.push_back(L"VC_HYBRID_RTX_FAST=1");
        if (cacheRam) {
            vars.push_back(L"VC_HYBRID_RTX_RAM=1");
            vars.push_back(L"VC_HYBRID_RTX_RAM_MIB="+std::to_wstring(cacheRamMiB));
        }
        if (cacheVram==L"auto" && cacheVramSeconds!=30)
            vars.push_back(L"VC_HYBRID_RTX_VRAM_SECONDS="+std::to_wstring(cacheVramSeconds));
        if (!predict) vars.push_back(L"VC_HYBRID_PREDICT=0");
        if (cacheVram==L"off" || cacheVram==L"keep") vars.push_back(L"VC_HYBRID_RTX_VRAM="+cacheVram);
        Text warm;
        if (warmCpu && canWarmCpu()) warm=ortCpu?L"ort":L"cpu";
        if (warmCuda && canWarmCuda()) warm+=warm.empty()?L"cuda-vec":L",cuda-vec";
        if (warmAll && canWarmAll()) warm+=warm.empty()?L"cuda-all":L",cuda-all";
        if (!warm.empty()) vars.push_back(L"VC_HYBRID_WARM_PROFILES="+warm);
        if (!slots.empty()) vars.push_back(L"VC_HYBRID_WARM_SLOTS="+slots);
    }
};

// Only child pipe ends are inherited. Never route archive paths through a shell.
inline std::string execute(const fs::path& root, const fs::path& exe, const Args& args,
                           Host* host = nullptr, const HybridLaunch* hybrid = nullptr) {
    if (!exe.is_absolute() || !fs::is_regular_file(exe)) throw std::runtime_error("Executable not found");
    Text cmd = quote(exe.native());
    for (auto& arg : args) cmd += L" " + quote(arg);
    SECURITY_ATTRIBUTES attr{sizeof(attr), nullptr, TRUE};
    Handle input, output, proc, reader, writer;
    if (!CreatePipe(&input.h, &writer.h, &attr, 0) ||
        !SetHandleInformation(writer.h, HANDLE_FLAG_INHERIT, 0))
        throw std::runtime_error("Cannot open input pipe");
    if (host) {
        output.h = CreateFileW(L"NUL", GENERIC_WRITE, FILE_SHARE_WRITE | FILE_SHARE_READ,
                               &attr, OPEN_EXISTING, 0, nullptr);
        if (output.h == INVALID_HANDLE_VALUE) throw std::runtime_error("Cannot redirect Host output");
    } else if (!CreatePipe(&reader.h, &output.h, &attr, 0) ||
               !SetHandleInformation(reader.h, HANDLE_FLAG_INHERIT, 0)) {
        throw std::runtime_error("Cannot open output pipe");
    }

    std::vector<Text> vars;
    auto block = GetEnvironmentStringsW();
    if (!block) throw std::runtime_error("Cannot read environment");
    for (auto p = block; *p; p += wcslen(p) + 1)
        if (_wcsnicmp(p, L"VC_PANEL_", 9) && _wcsnicmp(p, L"PYTHON", 6) &&
            _wcsnicmp(p, L"VIRTUAL_ENV=", 12)) vars.emplace_back(p);
    FreeEnvironmentStringsW(block);
    if (host) {
        if (hybrid) hybrid->apply(vars);
        else HybridLaunch::clearEnvironment(vars);
        host->instance = uuid();
        vars.push_back(L"VC_PANEL_INSTANCE=" + host->instance);
        vars.push_back(L"VC_PANEL_PIPE=1");
    }
    std::sort(vars.begin(), vars.end(), [](auto& a, auto& b){return _wcsicmp(a.c_str(), b.c_str()) < 0;});
    Text env;
    for (auto& v : vars) { env += v; env += L'\0'; }
    STARTUPINFOEXW si{};
    si.StartupInfo.cb = sizeof(si);
    si.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    si.StartupInfo.hStdInput = input.h;
    si.StartupInfo.hStdOutput = si.StartupInfo.hStdError = output.h;
    SIZE_T size = 0;
    InitializeProcThreadAttributeList(nullptr, 1, 0, &size);
    std::vector<BYTE> storage(size);
    si.lpAttributeList = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(storage.data());
    if (!InitializeProcThreadAttributeList(si.lpAttributeList, 1, 0, &size))
        throw std::runtime_error("Cannot initialize child attributes");
    HANDLE inherit[]{input.h, output.h};
    PROCESS_INFORMATION pi{};
    bool started = UpdateProcThreadAttribute(si.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
        inherit, sizeof(inherit), nullptr, nullptr) && CreateProcessW(exe.c_str(), cmd.data(), nullptr,
        nullptr, TRUE, CREATE_UNICODE_ENVIRONMENT | CREATE_NO_WINDOW | EXTENDED_STARTUPINFO_PRESENT,
        env.data(), root.c_str(), &si.StartupInfo, &pi);
    DWORD error = GetLastError();
    DeleteProcThreadAttributeList(si.lpAttributeList);
    if (!started) throw std::runtime_error("Process start failed: " + std::to_string(error));
    CloseHandle(pi.hThread);
    proc.h = pi.hProcess;
    input.reset();
    output.reset();
    if (host) {
        host->process.reset(proc.release());
        host->input.reset(writer.release());
        return {};
    }
    writer.reset();
    std::string text;
    char buf[8192];
    DWORD used;
    while (ReadFile(reader.h, buf, sizeof(buf), &used, nullptr) && used) {
        if (text.size() < 4 * 1024 * 1024) text.append(buf, used);
    }
    WaitForSingleObject(proc.h, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(proc.h, &code);
    if (code) {
        auto err = Json::parse(text, nullptr, false);
        if (get(err, "message").is_string()) throw std::runtime_error(err["message"].get<std::string>());
        if (get(err, "code").is_string()) throw std::runtime_error(err["code"].get<std::string>());
        throw std::runtime_error(text.empty() ? "Process exited " + std::to_string(code) : text.substr(0, 1500));
    }
    return text;
}
struct Launcher {
    fs::path root, data;
    fs::path python() const {
        fs::path py = root / "_runtime/python.exe";
        if (!fs::is_regular_file(py) && fs::is_regular_file(root / "_runtime/Scripts/python.exe"))
            py = root / "_runtime/Scripts/python.exe";
        if (!fs::is_regular_file(py) && fs::is_regular_file(root / ".venv/Scripts/python.exe"))
            py = root / ".venv/Scripts/python.exe";
        return py;
    }
    Args arguments(Args args, bool panel = false) const {
        args.insert(args.begin(), {L"-E", L"-s", L"-B", L"-X", L"utf8", (root / "scripts/vcctl.py").native()});
        if (!data.empty()) args.insert(args.end(), {L"--data-dir", data.native()});
        if (!panel) args.insert(args.end(), {L"--json", L"--no-input"});
        if (std::find(args.begin(), args.end(), L"--online") == args.end()) args.push_back(L"--offline");
        return args;
    }
    Json call(const Args& args) const {
        auto result = Json::parse(execute(root, python(), arguments(args)), nullptr, false);
        if (get(result, "schema_version") != 1 || get(result, "ok") != true)
            throw std::runtime_error("Unsupported vcctl response");
        return result;
    }
    void start(Host& host, int port, const Text& expected = {}, const HybridLaunch* hybrid = nullptr) const {
        if (host.alive()) throw std::runtime_error("Host already running");
        Args args{L"host", L"run", L"--port", std::to_wstring(port)};
        if (!expected.empty()) args.insert(args.end(),{L"--expect-listener",expected});
        execute(root, python(), arguments(args, true), &host, hybrid);
    }
    void setup(const Text& action, const Text& archive, const Json& settings,
               const fs::path& cancel, const fs::path& progress) const {
        wchar_t sys[MAX_PATH]{};
        GetSystemDirectoryW(sys, MAX_PATH);
        Args args{L"-NoLogo", L"-NoProfile", L"-NonInteractive", L"-ExecutionPolicy", L"Bypass",
                  L"-File", (root / "scripts/native-setup.ps1").native(), L"-Action", action};
        if (!data.empty()) args.insert(args.end(), {L"-DataDir", data.native()});
        if (!archive.empty()) args.insert(args.end(), {L"-Archive", archive});
        if (action == L"Download") {
            args.insert(args.end(), {L"-CancelFile", cancel.native(), L"-ProgressFile", progress.native()});
            if (get(settings, "mode") == "proxy")
                args.insert(args.end(), {L"-Proxy", field(settings, "proxy")});
            if (get(settings, "mode") == "direct") args.push_back(L"-Direct");
            args.insert(args.end(), {L"-Source", field(settings, "python", L"official")});
        }
        execute(root, fs::path(sys) / "WindowsPowerShell/v1.0/powershell.exe", args);
    }
};

struct Net {
    HINTERNET h = nullptr;
    Net() = default;
    Net(const Net&) = delete;
    ~Net() { if (h) WinHttpCloseHandle(h); }
};
inline bool valid(const Json& state) {
    return get(state, "service_id") == "voice-changer-host" && get(state, "api_version") == 1 &&
           get(state, "worker").is_object() && get(state, "instance_id").is_string() &&
           !field(state, "instance_id").empty();
}
struct Connection {
    Net session, server;
    explicit Connection(int port) {
        session.h = WinHttpOpen(L"VoiceChangerServer/1", WINHTTP_ACCESS_TYPE_NO_PROXY,
                                nullptr, nullptr, 0);
        if (session.h) {
            WinHttpSetTimeouts(session.h, 1000, 750, 1500, 2000);
            server.h = WinHttpConnect(session.h, L"127.0.0.1", INTERNET_PORT(port), 0);
        }
    }
    Json request(const Text& route, const Text& owner = {}, Net* events = nullptr) {
        if (!server.h) return {};
        Net req;
        req.h = WinHttpOpenRequest(server.h, owner.empty() ? L"GET" : L"POST",
                           (L"/api/v1/" + route).c_str(), nullptr, nullptr, nullptr, 0);
        DWORD policy = WINHTTP_OPTION_REDIRECT_POLICY_NEVER;
        DWORD disable = WINHTTP_DISABLE_COOKIES | WINHTTP_DISABLE_AUTHENTICATION;
        Text headers = owner.empty() ? L"" : L"X-VCC-Instance: " + owner + L"\r\n";
        if (!req.h || !WinHttpSetOption(req.h, WINHTTP_OPTION_REDIRECT_POLICY, &policy, sizeof policy) ||
            !WinHttpSetOption(req.h, WINHTTP_OPTION_DISABLE_FEATURE, &disable, sizeof disable) ||
            (events && !WinHttpSetOption(req.h, WINHTTP_OPTION_UPGRADE_TO_WEB_SOCKET, nullptr, 0)) ||
            !WinHttpSendRequest(req.h, headers.c_str(), DWORD(headers.size()), nullptr, 0, 0, 0) ||
            !WinHttpReceiveResponse(req.h, nullptr)) return {};
        DWORD status = 0, size = sizeof status;
        if (!WinHttpQueryHeaders(req.h, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                                 nullptr, &status, &size, nullptr)) return {};
        if (events) {
            if (status == 101) events->h = WinHttpWebSocketCompleteUpgrade(req.h, 0);
            return {};
        }
        if (status != (owner.empty() ? 200u : 202u)) return {};
        std::string raw;
        char buf[8192];
        DWORD n = 0;
        do {
            if (!WinHttpReadData(req.h, buf, sizeof buf, &n) || raw.size() + n > 262144) return {};
            raw.append(buf, n);
        } while (n);
        return Json::parse(raw, nullptr, false);
    }
    void control(const Text& owner, const Text& action) {
        Json state = request(L"status");
        if (!valid(state) || owner.empty() || field(state, "instance_id") != owner ||
            get(get(state, "audio_session"), "busy") == true)
            throw std::runtime_error("Instance changed or session busy");
        auto response = request(L"worker/" + action, owner);
        if (!valid(response) || field(response, "instance_id") != owner)
            throw std::runtime_error("Worker command rejected");
    }
};

// A failed subscription falls back to ordinary status probes. No Window handle
// crosses threads. A replaced monitor cannot publish into a new port's state.
struct Monitor {
    std::atomic_bool done{false};
    std::mutex lock;
    Json snapshot;
    ULONGLONG updated = 0;
    bool subscribed = false;
    void publish(const Json& state, bool streaming) {
        std::lock_guard guard(lock);
        snapshot = state;
        updated = GetTickCount64();
        subscribed = streaming;
    }
    Json latest(bool& events) {
        std::lock_guard guard(lock);
        bool fresh = GetTickCount64() - updated < 4000;
        events = subscribed && fresh;
        return fresh ? snapshot : Json();
    }
    void run(int port) {
        while (!done) {
            Connection conn(port);
            auto hello = conn.request(L"hello");
            auto state = valid(hello) ? conn.request(L"status") : Json();
            if (valid(state) && get(hello, "instance_id") == get(state, "instance_id") &&
                get(conn.request(L"engines"), "engines").is_array()) {
                publish(state, false);
                Net socket;
                conn.request(L"events", {}, &socket);
                std::string raw;
                while (socket.h && !done) {
                    char buffer[8192];
                    DWORD n;
                    WINHTTP_WEB_SOCKET_BUFFER_TYPE type;
                    if (WinHttpWebSocketReceive(socket.h, buffer, sizeof(buffer), &n, &type) ||
                        (type != WINHTTP_WEB_SOCKET_UTF8_MESSAGE_BUFFER_TYPE &&
                         type != WINHTTP_WEB_SOCKET_UTF8_FRAGMENT_BUFFER_TYPE) ||
                         raw.size() + n > 262144) break;
                    raw.append(buffer, n);
                    if (type == WINHTTP_WEB_SOCKET_UTF8_FRAGMENT_BUFFER_TYPE) continue;
                    auto frame = Json::parse(raw, nullptr, false);
                    auto& status = get(frame, "status");
                    if (!valid(status) || get(status, "instance_id") != get(state, "instance_id")) break;
                    publish(status, true);
                    raw.clear();
                }
            } else publish({}, false);
            for (int i = 0; i < 15 && !done; ++i) std::this_thread::sleep_for(100ms);
        }
    }
};
} // namespace vc
