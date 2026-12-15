#include "../control.hpp"
#include <iostream>

// Explicit integration check. Never start against existing data.
int wmain(int argc, wchar_t** argv) {
    using namespace vc;
    if (argc != 4) return 2;
    try {
        auto root = fs::absolute(argv[1]);
        auto data = fs::absolute(argv[2]);
        int port = std::stoi(argv[3]);
        if (port < 1024 || port > 65535 || !fs::create_directory(data)) return 3;
        Launcher cli{root,data};
        if (get(cli.call({L"version"}),"launcher_api") != 1) return 4;
        if (get(cli.call({L"doctor",L"--quick"}),"verified") != false) return 5;
        cli.call({L"components",L"scan"});
        cli.call({L"engines",L"list"});
        cli.call({L"settings",L"set",L"--mode",L"direct",L"--proxy",L""});
        if (get(get(cli.call({L"settings",L"get"}),"settings"),"mode") != "direct") return 6;
        bool planFailed = false;
        try {cli.call({L"install",L"plan",L"--package",(data / "missing.zip").native()});}
        catch (const std::exception&) {planFailed = true;}
        if (!planFailed) return 7;
        Host host;
        auto saved = cli.call({L"lan",L"set",L"--port",std::to_wstring(port),L"--ip",L"off"});
        const auto& listener = get(saved,"lan");
        if (field(listener,"port")!=std::to_wstring(port) || !field(listener,"ip").empty() ||
            get(listener,"server_device")!=false) return 13;
        cli.start(host,port,std::to_wstring(port)+L",off,0");
        auto monitor = std::make_shared<Monitor>();
        std::thread([monitor,port] {monitor->run(port);}).detach();
        Json state;
        bool events = false;
        for (int i = 0; host.alive() && i < 150; ++i) {
            state = monitor->latest(events);
            if (events && host.owns(state)) break;
            std::this_thread::sleep_for(100ms);
        }
        monitor->done = true;
        std::cout << "events=" << events << " owned=" << host.owns(state) << std::endl;
        if (!events || !host.owns(state) || get(get(state,"worker"),"state") != "absent") return 8;
        auto stale = state;
        stale["instance_id"] = utf8(uuid());
        if (host.owns(stale) || Host{}.owns(state)) return 9;
        bool refused=false;
        try {Connection(port).control(field(stale,"instance_id"),L"restart");}
        catch (const std::exception&) {refused=true;}
        if (!refused) return 10;
        Connection(port).control(host.instance,L"start");
        host.stop();
        if (WaitForSingleObject(host.process.h,35000)!=WAIT_OBJECT_0 || valid(Connection(port).request(L"status")))
            return 11;
        DWORD code=1;
        GetExitCodeProcess(host.process.h,&code);
        if (code) return 12;
        std::cout << "No-engine Host, stale instance refusal, Worker request and shutdown OK" << std::endl;
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << std::endl;
        return 1;
    }
}
