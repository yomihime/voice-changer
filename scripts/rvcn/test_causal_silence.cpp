// Build with the same MSVC /arch:AVX2 and /FI as rvcn.dll.
// Pass a local causal ContentVec checkpoint for the optional inference test.
#include <rvcn/causal_hubert.hpp>
#include <cstdio>
#include <stdexcept>

namespace {
using namespace rvcn;

void check(bool ok, const char* reason) {
  if (!ok) throw std::runtime_error(reason);
}

void tile_cache() {
  float key[2]{}, value[2]{}, x[]{3, -1, 3, -1, 3, -1};
  float y[]{7, 2, 7, 2}, result[4]{};
  ConstantTile<2> tile{key, value};
  check(!tile.reuse(x, 3, result, 2), "empty tile");
  tile.remember(x, 3, y, 2);
  check(tile.reuse(x, 3, result, 2) && !std::memcmp(y, result, sizeof(y)), "exact tile copy");
  check(!tile.reuse(x, 3, result, 1), "different kernel length");
  check(!tile.reuse(x, 3, result, 0) && !tile.reuse(x, 3, result, 193), "invalid length");
  x[5] = 0;
  check(!tile.reuse(x, 3, result, 2), "different final row");
  x[5] = -1;
  tile.clear();
  check(!tile.reuse(x, 3, result, 2), "tile survived reset");
  y[3] += 1.f / 32768;
  tile.remember(x, 3, y, 2);
  check(!tile.reuse(x, 3, result, 2), "non-constant output tile");
}

void registry() {
  const std::vector<uint8_t> data{2, 5, 8};
  auto get = [&] { return CausalSilence::acquire(data, 1920, 960, 80, 1, true); };
  auto seed = get();
  check(seed && get() == seed, "identical model and layout must reuse the snapshot");
  check(seed != CausalSilence::acquire({2, 5, 9}, 1920, 960, 80, 1, true), "different weights");
  check(seed != CausalSilence::acquire(data, 2880, 960, 80, 1, true), "different history");
  check(seed != CausalSilence::acquire(data, 1920, 480, 80, 1, true), "different tiles");
  check(seed != CausalSilence::acquire(data, 1920, 960, 88, 1, true), "different output ring");
  check(seed != CausalSilence::acquire(data, 1920, 960, 80, 2, true), "different thread counts");
  check(seed != CausalSilence::acquire(data, 1920, 960, 80, 1, false), "different precision");
  std::weak_ptr<CausalSilence> owner = seed;
  seed.reset();
  check(owner.expired(), "last stream must release the snapshot");
}

void equivalent(const char* path, int seconds) {
  const int block = 3200, pad = seconds * 16000 + 1760;
  const int window = pad + block;
  pth::Checkpoint weights(path);
  ThreadPool pool(1);
  CausalHubertOptions opt;
  opt.block_samples = block;
  opt.keep_frames = window / 320 + 3;
  opt.reuse_silence = false;
  CausalHubert plain(weights, opt, pool);
  opt.reuse_silence = true;
  opt.zero_prefix_samples = pad;
  CausalHubert cached(weights, opt, pool);
  check(plain.samples() == 0 && cached.samples() == 0, "priming advanced the timeline");
  // Otherwise a build that silently disabled priming would pass every
  // comparison simply because both encoders ran the full history.
  const int step = 1920, prefix = pad / step * step;
  const int capacity = opt.keep_frames + step / 320 + 2;
  const auto snapshot = CausalSilence::acquire(weights.file, prefix, step, capacity, pool.threads(), opt.half);
  check(snapshot && snapshot->samples == prefix && !snapshot->data.empty(), "missing shared snapshot");
  auto compare = [&](const float* samples, int n) {
    plain.feed(samples, n);
    cached.feed(samples, n);
    check(plain.samples() == cached.samples() && plain.frames() == cached.frames(), "sample clock");
    const auto first = std::max<int64_t>(0, plain.frames() - opt.keep_frames);
    for (auto i = first; i < plain.frames(); ++i) {
      check(!std::memcmp(plain.frame(i), cached.frame(i), CausalHubert::kD * sizeof(float)), "feature mismatch");
    }
  };
  std::vector<float> audio(window);
  for (int i = pad; i < window; ++i) audio[i] = float((i * 61) % 127 - 63) / 32768;
  // Include a single nonzero sample on either side of the tile boundary.
  for (int trial = 0; trial < 6; ++trial) {
    cached.reset();
    plain.reset();
    audio[pad / 2] = trial == 1 ? 1.f / 32768 : 0.f;
    audio[prefix - 1] = trial == 3 ? -1.f / 32768 : 0.f;
    audio[prefix] = trial == 4 ? 1.f / 32768 : 0.f;
    if (trial == 2) {
      compare(audio.data(), 477);
      compare(audio.data() + 477, window - 477);
    } else {
      compare(audio.data(), window);
    }
    compare(audio.data() + pad, block);
  }
  // Keep all GroupNorm and attention history over a live pause. Tile sizes,
  // the position in the KV ring and the first changed sample can all differ.
  const std::vector<float> zeros(block);
  const int packets = seconds == 3 ? 218 : 64;
  for (int i = 0; i < packets; ++i) compare(zeros.data(), block);
  if (cached.left <= 150) check(cached.reused_tiles() > 0, "expected a repeated attention tile");
  for (int i = 0; i < 19; ++i) compare(zeros.data(), block - 1 - i * 127);
  compare(zeros.data(), 1);
  const float bit = 1.f / 32768;
  compare(&bit, 1);
  compare(zeros.data(), block);
  for (int i = 0; i < 5; ++i) compare(audio.data() + pad, block);
  check(!plain.reused_tiles(), "reuse disabled");
  cached.reset();
  plain.reset();
  check(!cached.reused_tiles(), "reuse survived reset");
  compare(audio.data(), window);
}
}  // namespace

int main(int argc, char** argv) {
  try {
    tile_cache();
    registry();
    if (argc > 1) {
      equivalent(argv[1], 3);
      equivalent(argv[1], 10);
    }
    std::puts(argc > 1 ? "OK: tiles, registry and 3/10 s inference" : "OK: tiles and registry only");
    return 0;
  } catch (const std::exception& ex) {
    std::fprintf(stderr, "%s\n", ex.what());
    return 1;
  }
}
