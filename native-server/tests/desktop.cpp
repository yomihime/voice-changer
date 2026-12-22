// Local synthetic packages only. No network, visible windows, Host or device APIs.
#include "../desktop.hpp"
#include "../product.hpp"
#include <cassert>

namespace fs=std::filesystem;
using namespace desktop;

void put(const fs::path& path,const std::string& content="fixture") {
    fs::create_directories(path.parent_path());
    assert(std::ofstream(path,std::ios::binary)<<content);
}

void image(const fs::path& path) {
    fs::create_directories(path.parent_path());
    fs::copy_file(imageDirectory()/"desktop_test.exe",path);
}

void checkPeer(const fs::path& base) {
    auto dir=base/"versions";
    auto metadataPath=dir/"desktop-app.json";
    assert(product::appRelease(dir,"server").version.empty());
    put(metadataPath,R"({"app":"client","version":"1.0.0-alpha.1","unsignedAlpha":true})");
    assert(product::appRelease(dir,"client").version=="1.0.0-alpha.1");
    assert(product::appRelease(dir,"server").version.empty());
    put(metadataPath,R"({"payload":"eyJhcHAiOiJzZXJ2ZXIiLCJ2ZXJzaW9uIjoiMS4yLjMifQ==","signature":"fixture"})");
    assert(product::appRelease(dir,"server").version=="1.2.3");
    assert(product::appRelease(dir,"server").date.empty());
    put(metadataPath,R"({"app":"server","version":"1.2.3","publishedAt":1704067200})");
    auto release=product::appRelease(dir,"server");
    assert(release.version=="1.2.3");
    assert(release.date=="2024-01-01" || release.date=="2023-12-31");
    put(metadataPath,R"({"app":"client","version":"1.2.3","publishedAt":"unknown"})");
    assert(product::appRelease(dir,"client").date.empty());
    assert(product::appRelease(dir,"client").version=="1.2.3");
    put(metadataPath,"not-json");
    assert(product::appRelease(dir,"server").version.empty());
    assert(product::engineName("vcc","3.0.0")=="VCC v3");
    assert(product::engineName("vcc","1.2.0")=="VCC Legacy");
    assert(product::engineName("vcc")=="VCC");
    assert(product::device("cuda:1")=="CUDA 1");
    assert(product::device("CUDA X / private user")=="CUDA");
    App client(true,base/"Client"),server(false,base/"Server");
    assert(server.peer()==Peer::Missing && client.peer()==Peer::Missing);
    assert(!client.launch(L"check",2));
    CenterLaunch pending;
    auto finish=[&] {
        for(int i=0;i<300;++i) {
            if(auto ok=pending.poll()) return *ok;
            Sleep(10);
        }
        throw std::runtime_error("No first-frame acknowledgement");
    };
    assert(pending.begin(true,L"check",2,0,{},client.root));
    assert(!finish() && !pending.active());
    const auto c=client.root/"VoiceChangerNative.exe",s=server.root/"VoiceChangerServer.exe";
    image(c);
    image(s);
    assert(server.peer()==Peer::Incomplete && client.peer()==Peer::Incomplete);
    image(client.center);
    image(server.center);
    assert(pending.begin(false,L"manage",0,0,{},server.root));
    assert(pending.active() && !pending.begin(false,L"manage",0,0,{},server.root));
    assert(finish() && !pending.active() && file(server.root/"shown"));
    assert(server.peer()==Peer::Incomplete && client.peer()==Peer::Incomplete);
    put(client.root/"licenses/VoiceChangerNative/THIRD-PARTY-NOTICES.txt");
    for(auto name:{"scripts/offline.py","scripts/native-setup.ps1","host/__main__.py","scripts/vcctl.py"}) put(server.root/name);
    assert(server.peer()==Peer::Incomplete && client.peer()==Peer::Incomplete);
    put(server.root/"desktop-app.json");
    put(client.root/"desktop-app.json");
    assert(server.peer()==Peer::Ready && client.peer()==Peer::Ready);
    assert(client.command(L"open",0,1234).find(L"--port")==std::wstring::npos);
    assert(server.command(L"check",2,1234).find(L"--port")==std::wstring::npos);
    // The stub Center checks the actual working directory, argument boundaries and port.
    assert(client.command(L"check",1,0,base).find(L"--data-dir")==std::wstring::npos);
    assert(server.launch(L"open",1,21993,server.root/L"データ Folder\\"));
    for(int i=0;i<100 && !file(server.root/"ok");++i) Sleep(20);
    assert(file(server.root/"ok"));
    App single(false,base/"Single");
    fs::create_directories(single.root);
    fs::rename(client.root,single.root/"Client");
    assert(single.peer()==Peer::Ready && server.peer()==Peer::Missing);
    const auto selected=server.root/".desktop/peer.txt";
    for(auto path:{"../VoiceChangerNative.exe","C:\\Wrong.exe","\\\\invalid\\share\\VoiceChangerNative.exe",
                   "C:\\bad\nVoiceChangerNative.exe","\xff"}) {
        put(selected,path);
        assert(server.peer()==Peer::Incomplete);
    }
    put(selected,"\xef\xbb\xbf"+(single.root/"Client/VoiceChangerNative.exe").u8string()+"\r\n");
    assert(server.peer()==Peer::Ready);
    put(single.root/"Client/VoiceChangerNative.exe","broken");
    assert(server.peer()==Peer::Incomplete && single.peer()==Peer::Incomplete);
}

HANDLE exclusive(const fs::path& root) {
    return CreateFileW((root/".desktop/app.lock").c_str(),GENERIC_READ|GENERIC_WRITE,0,nullptr,
                       OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
}

void checkStartup(const fs::path& dir,bool client) {
    App app(client,dir);
    put(app.center);
    {
        Instance first,second;
        assert(first.enter(app)==Start::Run && exclusive(dir)==INVALID_HANDLE_VALUE);
        auto window=CreateWindowW(L"STATIC",L"desktop",WS_OVERLAPPEDWINDOW,0,0,100,100,
                                  nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
        assert(window && !IsWindowVisible(window));
        first.attach(window);
        assert(second.enter(app)==Start::Focused);
        MSG message{};
        assert(PeekMessageW(&message,window,activate,activate,PM_REMOVE));
        DestroyWindow(window);
    }
    HANDLE update=exclusive(dir);
    assert(update!=INVALID_HANDLE_VALUE);
    assert(Instance{}.enter(app)==Start::Updating);
    CloseHandle(update);
    put(dir/".desktop/rollback.json");
    Instance recovering;
    assert(recovering.enter(app)==Start::Recover);
    update=exclusive(dir);
    assert(update!=INVALID_HANDLE_VALUE);
    CloseHandle(update);
}

void checkSource(const fs::path& base) {
    put(base/"native-server/CMakeLists.txt");
    put(base/"scripts/vcctl.py");
    App client(true,base/"client/frontend/build/native-x64"),server(false,base/".runtime/native-server");
    assert(client.source==base && server.source==base && client.center==server.center);
    assert(client.peer()==Peer::Missing);
    image(client.root/"VoiceChangerNative.exe");
    image(server.root/"VoiceChangerServer.exe");
    assert(server.peer()==Peer::Ready && client.peer()==Peer::Ready);
    assert(client.command(L"manage",2).find(L"--source \"")!=std::wstring::npos);
    assert(App(true,base/".runtime/native-release-x64").source.empty());
}

int wmain(int argc,wchar_t** argv) {
    if(argc>1) {
        if(argc==11 && std::wstring(argv[6])==L"manage" && std::wstring(argv[9])==L"--ready-event") {
            HANDLE ready=OpenEventW(EVENT_MODIFY_STATE,FALSE,argv[10]);
            if(!ready)return 3;
            put(fs::current_path()/"shown");
            SetEvent(ready);
            CloseHandle(ready);
            return 0;
        }
        if(argc!=13 || std::wstring(argv[1])!=L"--app" || std::wstring(argv[2])!=L"server" ||
           std::wstring(argv[3])!=L"--root" || fs::path(argv[4])!=fs::current_path() ||
           std::wstring(argv[5])!=L"--action" || std::wstring(argv[6])!=L"open" ||
           std::wstring(argv[7])!=L"--lang" || std::wstring(argv[8])!=L"ja" ||
           std::wstring(argv[9])!=L"--port" || std::wstring(argv[10])!=L"21993" ||
           std::wstring(argv[11])!=L"--data-dir" ||
           fs::path(argv[12])!=fs::current_path()/L"データ Folder\\") return 2;
        put(fs::current_path()/"ok");
        return 0;
    }
    auto root=fs::current_path()/(L"desktop テスト "+std::to_wstring(GetCurrentProcessId()));
    assert(fs::create_directory(root));
    checkPeer(root);
    checkSource(root/"Source");
    checkStartup(root/"TestClient",true);
    checkStartup(root/"TestServer",false);
    fs::remove_all(root);
    return 0;
}
