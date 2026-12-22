// VCC exposes CUDA ordinals. DirectML numbers all hardware adapters in DXGI order.
#include <windows.h>
#include <dxgi.h>
#include <wrl/client.h>

extern "C" __declspec(dllexport) int rvcn_dxgi_index(int ordinal) {
    using Microsoft::WRL::ComPtr;
    HMODULE driver = GetModuleHandleW(L"nvcuda.dll");
    if (!driver) return -1;
    auto device = reinterpret_cast<int(WINAPI*)(int*, int)>(GetProcAddress(driver, "cuDeviceGet"));
    auto luid = reinterpret_cast<int(WINAPI*)(char*, unsigned*, int)>(GetProcAddress(driver, "cuDeviceGetLuid"));
    LUID id{};
    unsigned mask = 0;
    int gpu = 0;
    if (!device || !luid || device(&gpu, ordinal) ||
        luid(reinterpret_cast<char*>(&id), &mask, gpu) || !mask) return -1;

    ComPtr<IDXGIFactory1> factory;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory)))) return -1;
    int hardware = 0;
    for (UINT i = 0; ; ++i) {
        ComPtr<IDXGIAdapter1> adapter;
        if (FAILED(factory->EnumAdapters1(i, &adapter))) return -1;
        DXGI_ADAPTER_DESC1 desc{};
        if (FAILED(adapter->GetDesc1(&desc))) return -1;
        if (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) continue;
        if (desc.AdapterLuid.HighPart == id.HighPart && desc.AdapterLuid.LowPart == id.LowPart)
            return hardware;
        ++hardware;
    }
}
