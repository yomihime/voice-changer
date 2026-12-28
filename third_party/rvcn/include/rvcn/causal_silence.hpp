// Local extension for the CPU causal encoder. No session audio enters the pool.
#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <map>
#include <memory>
#include <mutex>
#include <tuple>
#include <vector>
#if defined(_WIN32)
#include <windows.h>
#include <bcrypt.h>
#pragma comment(lib, "bcrypt.lib")
#endif

namespace rvcn {

// A stream-local memo for constant tiles. A different tile length can select a
// different SIMD kernel, so learn each length on the real path before reuse.
// The largest feature tile is 192 rows (1920 samples, strides 5 and 2).
template<int Width>
struct ConstantTile {
  float *input = nullptr, *output = nullptr;
  unsigned char lengths[193]{};

  static bool uniform(const float* data, int rows) {
    return rows > 0 && !std::memcmp(data, data + Width, (rows - 1) * Width * sizeof(float));
  }
  void clear() { std::memset(lengths, 0, sizeof(lengths)); }

  bool reuse(const float* x, int rows, float* y, int n) const {
    if (n <= 0 || n > 192 || !lengths[n] || !uniform(x, rows) || std::memcmp(x, input, Width * sizeof(float)))
      return false;
    for (int t = 0; t < n; ++t) std::memcpy(y + t * Width, output, Width * sizeof(float));
    return true;
  }

  void remember(const float* x, int rows, const float* y, int n) {
    if (n <= 0 || n > 192 || !uniform(x, rows) || !uniform(y, n)) return;
    if (!lengths[0] || std::memcmp(x, input, Width * sizeof(float)) ||
        std::memcmp(y, output, Width * sizeof(float))) {
      clear();
      std::memcpy(input, x, Width * sizeof(float));
      std::memcpy(output, y, Width * sizeof(float));
      lengths[0] = 1;
    }
    lengths[n] = 1;
  }
};

struct CausalSilence {
  std::once_flag built;
  int64_t samples = 0, frames = 0, rows = 0;
  int pending = 0;
  std::array<int, 8> have{};
  std::vector<float> data;

  // Keep only weak references between lookups. The last stream releases
  // its snapshot. Construction and copying never hold the registry lock.
  static std::shared_ptr<CausalSilence> acquire(const std::vector<uint8_t>& file, int length,
                                               int step, int capacity, int threads, bool half) {
#if defined(_WIN32)
    using Digest = std::array<unsigned char, 32>;
    using Key = std::tuple<Digest, int, int, int, int, bool>;
    if (file.empty() || file.size() > UINT32_MAX) return {};
    Digest digest{};
    // Fingerprint the bytes that were actually parsed, once at model load.
    // A filename or an mtime would allow a replaced checkpoint to reuse KV.
    BCRYPT_ALG_HANDLE provider = nullptr;
    if (BCryptOpenAlgorithmProvider(&provider, BCRYPT_SHA256_ALGORITHM, nullptr, 0) < 0) return {};
    const auto code = BCryptHash(provider, nullptr, 0, const_cast<PUCHAR>(file.data()),
                                 ULONG(file.size()), digest.data(), ULONG(digest.size()));
    BCryptCloseAlgorithmProvider(provider, 0);
    if (code < 0) return {};

    static std::mutex mutex;
    static std::map<Key, std::weak_ptr<CausalSilence>> entries;
    std::lock_guard guard(mutex);
    for (auto i = entries.begin(); i != entries.end();) {
      if (i->second.expired()) i = entries.erase(i);
      else ++i;
    }
    auto& slot = entries[{digest, length, step, capacity, threads, half}];
    if (auto existing = slot.lock()) return existing;
    auto fresh = std::make_shared<CausalSilence>();
    slot = fresh;
    return fresh;
#else
    return {};
#endif
  }
};

}  // namespace rvcn
