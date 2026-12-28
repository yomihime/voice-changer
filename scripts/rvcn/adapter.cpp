// VCC exposes CUDA ordinals. DirectML numbers all hardware adapters in DXGI order.
#include <windows.h>
#include <dxgi.h>
#include <wrl/client.h>
#include <cstddef>
#include <rvcn/rvcn.h>

// Keep these in sync with the Windows x64 ctypes binding. In particular,
// get_info writes the whole structure without accepting a caller buffer size.
static_assert(RVCN_ABI_VERSION == 7);
static_assert(sizeof(rvcn_stream_config) == 160);
static_assert(offsetof(rvcn_stream_config, lite_mode) == 144);
static_assert(offsetof(rvcn_stream_config, causal_hubert_path) == 152);
static_assert(sizeof(rvcn_stream_info) == 360);
static_assert(offsetof(rvcn_stream_info, join_crossfade_sec) == 344);
static_assert(offsetof(rvcn_stream_info, causal_hubert) == 352);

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
