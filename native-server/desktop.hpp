#pragma once
// Desktop Center protocol shared by the two independently built Windows apps.
// Only Center validates and starts a peer. The UI probe is a local layout hint.
#include <windows.h>
#include <filesystem>
#include <fstream>
#include <future>
#include <optional>
#include <stdexcept>
#include <string>

namespace desktop {
// Keep persisted values 0..2 stable. Store the mode, not the detected language.
inline constexpr int systemLanguage = 3;
inline int displayLanguage(int choice, LANGID ui=GetUserDefaultUILanguage()) {
    if (choice>=0 && choice<systemLanguage) return choice;
    const auto primary=PRIMARYLANGID(ui);
    return primary==LANG_CHINESE?0:primary==LANG_ENGLISH?2:1;
}
namespace fs = std::filesystem;
enum class Peer { Missing, Incomplete, Ready };
inline constexpr UINT activate = WM_APP + 449;

inline bool file(const fs::path& p) {
    std::error_code ec;
    return fs::is_regular_file(p,ec) && fs::file_size(p,ec)>0 && !ec;
}

inline fs::path imageDirectory() {
    wchar_t name[32768];
    const DWORD n=GetModuleFileNameW(nullptr,name,32768);
    if(!n || n>=32768) throw std::runtime_error("Cannot locate application");
    return fs::path(name).parent_path();
}

inline fs::path sourceTree(const fs::path& root,bool client) {
    auto base=root.parent_path().parent_path();
    if(client) base=base.parent_path().parent_path();
    auto expected=base/(client?L"client/frontend/build/native-x64":L".runtime/native-server");
    return !_wcsicmp(root.c_str(),expected.make_preferred().c_str()) && file(base/"native-server/CMakeLists.txt")
        && file(base/"scripts/vcctl.py") ? base : fs::path{};
}

inline bool localPath(const fs::path& p) {
    auto drive=p.root_name().native();
    if(!p.is_absolute() || drive.size()!=2 || drive[1]!=L':' ||
       p.native().find_first_of(L"\"\r\n",2)!=std::wstring::npos ||
       p.native().find(L':',2)!=std::wstring::npos) return false;
    auto type=GetDriveTypeW(p.root_path().c_str());
    if(type!=DRIVE_FIXED && type!=DRIVE_REMOVABLE && type!=DRIVE_RAMDISK) return false;
    // A junction in a saved path can otherwise cause an implicit network lookup.
    auto current=p.root_path();
    for(const auto& part:p.relative_path()) {
        if(part==L".." || part==L".") return false;
        current/=part;
        auto attr=GetFileAttributesW(current.c_str());
        if(attr!=INVALID_FILE_ATTRIBUTES && (attr&FILE_ATTRIBUTE_REPARSE_POINT)) return false;
    }
    return true;
}

inline bool nativeImage(const fs::path& exe) {
    // Cheap architecture and truncation check only. Center owns integrity verification.
    IMAGE_DOS_HEADER dos{};
    IMAGE_NT_HEADERS64 nt{};
    std::ifstream in(exe,std::ios::binary);
    if(!in.read(reinterpret_cast<char*>(&dos),sizeof(dos)) || dos.e_magic!=IMAGE_DOS_SIGNATURE ||
       dos.e_lfanew<0 || !in.seekg(dos.e_lfanew) ||
       !in.read(reinterpret_cast<char*>(&nt),sizeof(nt))) return false;
    return nt.Signature==IMAGE_NT_SIGNATURE && nt.FileHeader.Machine==IMAGE_FILE_MACHINE_AMD64 &&
           !(nt.FileHeader.Characteristics&IMAGE_FILE_DLL) && nt.OptionalHeader.Magic==IMAGE_NT_OPTIONAL_HDR64_MAGIC;
}

struct App {
    const bool client;
    const fs::path root,source,center;
    explicit App(bool isClient, const fs::path& dir=imageDirectory())
        : client(isClient), root(fs::path(dir).make_preferred()), source(sourceTree(root,client)),
          center(((source.empty()?root:source/".runtime/desktop")/"update.exe").make_preferred()) {}

    Peer peer() const {
        const auto name=client?L"VoiceChangerServer.exe":L"VoiceChangerNative.exe";
        const auto folder=client?L"Server":L"Client";
        fs::path exe;
        std::error_code ec;
        auto selected=root/".desktop/peer.txt";
        if(!localPath(selected)) return Peer::Incomplete;
        if(fs::exists(selected,ec)) {
            auto size=fs::file_size(selected,ec);
            if(ec || !size || size>131072) return Peer::Incomplete;
            std::string bytes(size,'\0');
            if(!std::ifstream(selected,std::ios::binary).read(bytes.data(),size)) return Peer::Incomplete;
            if(bytes.compare(0,3,"\xef\xbb\xbf")==0) bytes.erase(0,3);
            while(!bytes.empty() && (bytes.back()=='\r'||bytes.back()=='\n')) bytes.pop_back();
            if(bytes.find('\0')!=std::string::npos ||
               !MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,bytes.data(),int(bytes.size()),nullptr,0))
                return Peer::Incomplete;
            exe=fs::u8path(bytes);
            if(!localPath(exe) || _wcsicmp(exe.filename().c_str(),name)) return Peer::Incomplete;
        } else if(!source.empty()) {
            exe=source/(client?L".runtime/native-server":L"client/frontend/build/native-x64")/name;
            if(!fs::exists(exe,ec)) return Peer::Missing;
            return nativeImage(exe)?Peer::Ready:Peer::Incomplete;
        } else {
            auto adjacent=root.parent_path()/folder/name;
            exe=(!_wcsicmp(root.filename().c_str(),client?L"Client":L"Server") &&
                 localPath(adjacent) && fs::exists(adjacent,ec)) ? adjacent : root/folder/name;
        }
        if(!localPath(exe)) return Peer::Incomplete;
        auto dir=exe.parent_path();
        if(!fs::exists(exe,ec)) return Peer::Missing;
        if(!nativeImage(exe) || (!file(dir/"update.exe") && !file(dir/"VoiceChangerCenter.exe")) ||
           !file(dir/"desktop-app.json")) return Peer::Incomplete;
        bool complete=client ? file(dir/"scripts/vcctl.py") && file(dir/"scripts/offline.py") &&
                              file(dir/"scripts/native-setup.ps1") &&
                              file(dir/"host/__main__.py")
                            : file(dir/"licenses/VoiceChangerNative/THIRD-PARTY-NOTICES.txt");
        return complete?Peer::Ready:Peer::Incomplete;
    }

    std::wstring command(const std::wstring& action,int language,int port=0,const fs::path& data={}) const {
        auto quoted=[](const fs::path& path) {
            auto text=path.native();
            auto last=text.find_last_not_of(L'\\');
            if(last!=std::wstring::npos) text.append(text.size()-last-1,L'\\');
            return L"\""+text+L"\"";
        };
        auto line=quoted(center)+L" --app "+(client?L"client":L"server")+L" --root "+quoted(root)+
            L" --action "+action+L" --lang "+(language==1?L"ja":language==2?L"en":L"zh");
        if(!source.empty()) line+=L" --source "+quoted(source);
        if(!client && action==L"open" && port>0 && port<=65535) line+=L" --port "+std::to_wstring(port);
        if(!client && data.is_absolute() && data.native().find_first_of(L"\"\r\n")==std::wstring::npos)
            line+=L" --data-dir "+quoted(data);
        return line;
    }

    bool launch(const std::wstring& action,int language,int port=0,const fs::path& data={},
                const std::wstring& signal={}) const {
        if(!localPath(center) || !file(center)) return false;
        auto line=command(action,language,port,data);
        if(!signal.empty())line+=L" --ready-event "+signal;
        STARTUPINFOW si{};
        si.cb=sizeof(si);
        PROCESS_INFORMATION pi{};
        if(!CreateProcessW(center.c_str(),line.data(),nullptr,nullptr,FALSE,CREATE_NO_WINDOW,
                           nullptr,center.parent_path().c_str(),&si,&pi)) return false;
        AllowSetForegroundWindow(pi.dwProcessId);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        return true;
    }
};

// Start the helper off the UI thread. A packaged updater may relaunch itself,
// so process creation and WaitForInputIdle are not first-frame notifications.
class CenterLaunch {
    std::future<bool> result;
    HANDLE shown=nullptr;
    ULONGLONG deadline=0;
    bool started=false;
    void clear() {
        if(shown) CloseHandle(shown);
        shown=nullptr;
        started=false;
    }
public:
    ~CenterLaunch() {clear();}
    bool active() const {return started || result.valid();}
    bool begin(bool client,std::wstring action,int language,int port=0,fs::path data={},fs::path root={}) {
        if(active())return false;
        try {
            std::wstring signal;
            if(action!=L"open") {
                signal=L"Local\\VoiceChanger.CenterReady."+std::to_wstring(GetCurrentProcessId())+L"."+std::to_wstring(GetTickCount64());
                shown=CreateEventW(nullptr,TRUE,FALSE,signal.c_str());
                if(!shown || GetLastError()==ERROR_ALREADY_EXISTS) {clear();signal.clear();}
            }
            result=std::async(std::launch::async,[=] {
                App app(client,root.empty()?imageDirectory():root);
                return app.launch(action,language,port,data,signal);
            });
            return true;
        } catch(...) {clear();return false;}
    }
    // Empty until completion. Older helpers lack the signal, so bound the wait.
    std::optional<bool> poll() {
        if(result.valid()) {
            if(result.wait_for(std::chrono::milliseconds(0))!=std::future_status::ready)return {};
            try {started=result.get();} catch(...) {started=false;}
            if(!started) {clear();return false;}
            deadline=GetTickCount64()+4000;
        }
        if(!started || (shown && GetTickCount64()<deadline && WaitForSingleObject(shown,0)==WAIT_TIMEOUT))return {};
        clear();
        return true;
    }
};

enum class Start { Run, Focused, Updating, Recover, Failed };
class Instance {
    HANDLE lock_=INVALID_HANDLE_VALUE, mutex_=nullptr;
    std::wstring key_;
public:
    Instance()=default;
    Instance(const Instance&)=delete;
    Instance& operator=(const Instance&)=delete;
    ~Instance() {
        if(mutex_) CloseHandle(mutex_);
        if(lock_!=INVALID_HANDLE_VALUE) CloseHandle(lock_);
    }
    Start enter(const App& app) {
        const auto state=app.root/".desktop";
        std::error_code ec;
        if(app.source.empty() && (file(app.center) || fs::exists(state,ec))) {
            fs::create_directory(state,ec);
            const auto path=state/"app.lock";
            lock_=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
            if(lock_==INVALID_HANDLE_VALUE && GetLastError()==ERROR_ACCESS_DENIED)
                lock_=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
            if(lock_==INVALID_HANDLE_VALUE) {
                auto error=GetLastError();
                if(error==ERROR_SHARING_VIOLATION) return Start::Updating;
                if(error!=ERROR_ACCESS_DENIED && error!=ERROR_FILE_NOT_FOUND &&
                   error!=ERROR_PATH_NOT_FOUND && error!=ERROR_WRITE_PROTECT) return Start::Failed;
            }
            if(fs::exists(state/"rollback.json",ec)) {
                if(lock_!=INVALID_HANDLE_VALUE) CloseHandle(lock_);
                lock_=INVALID_HANDLE_VALUE;
                return Start::Recover;
            }
        }
        // Scope duplicate requests to one application, installation and logon session.
        auto resolved=fs::weakly_canonical(app.root,ec);
        auto path=(ec?app.root:resolved).native();
        CharLowerBuffW(path.data(),DWORD(path.size()));
        unsigned long long hash=14695981039346656037ULL;
        for(wchar_t c:path) hash=(hash^c)*1099511628211ULL;
        key_=(app.client?L"VoiceChanger.Client.":L"VoiceChanger.Server.")+std::to_wstring(hash);
        mutex_=CreateMutexW(nullptr,FALSE,(L"Local\\"+key_).c_str());
        if(!mutex_) return Start::Failed;
        if(GetLastError()!=ERROR_ALREADY_EXISTS) return Start::Run;
        // A simultaneous double click can arrive before the first window is ready.
        for(int i=0;i<60;++i) {
            if(!EnumWindows([](HWND hwnd,LPARAM data)->BOOL {
                if(!GetPropW(hwnd,reinterpret_cast<LPCWSTR>(data))) return TRUE;
                DWORD pid=0;
                GetWindowThreadProcessId(hwnd,&pid);
                AllowSetForegroundWindow(pid);
                return !PostMessageW(hwnd,activate,0,0);
            },reinterpret_cast<LPARAM>(key_.c_str()))) return Start::Focused;
            Sleep(50);
        }
        return Start::Failed;
    }
    void attach(HWND hwnd) const {
        SetPropW(hwnd,key_.c_str(),reinterpret_cast<HANDLE>(1));
    }
};

template<class ShowWarning>
inline int redirect(const App& app,Start state,ShowWarning showWarning) {
    if(state==Start::Focused || (state==Start::Recover && app.launch(L"recover",displayLanguage(systemLanguage)))) return 0;
    const auto lang=displayLanguage(systemLanguage);
    const bool busy=state==Start::Updating;
    const wchar_t* msg=lang==0?
        (busy?L"正在切换版本，请稍后重试。":L"无法打开窗口。请重试，或重新解压完整程序包。"):
        lang==1?
        (busy?L"バージョンを切り替え中です。後でもう一度お試しください。":L"起動できません。再試行するか、パッケージ全体を再展開してください。"):
        (busy?L"An update is being applied. Try again shortly.":L"Cannot open the window. Try again or extract the complete package.");
    showWarning(msg);
    return 1;
}
} // namespace desktop
