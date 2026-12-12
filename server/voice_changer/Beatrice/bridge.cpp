// Private build adapter for the Beatrice 2.0.0-rc.0 C API.
// Compile with scripts/prepare_beatrice.py. No SDK files are vendored.
#include <array>
#include <cstdio>
#include <filesystem>
#include <memory>
#include <share.h>
#include <string>
#include <vector>
#include "beatrice.h"
#include "resample.h"

namespace {
template <auto Create, auto Destroy>
auto make_handle() {
    auto ptr = Create();
    if (!ptr) throw std::bad_alloc{};
    return std::unique_ptr<std::remove_pointer_t<decltype(ptr)>, decltype(Destroy)>(ptr, Destroy);
}

#define HANDLE(name, type) \
    decltype(make_handle<Beatrice20rc0_Create##type, Beatrice20rc0_Destroy##type>()) \
        name = make_handle<Beatrice20rc0_Create##type, Beatrice20rc0_Destroy##type>()

struct Model;
struct State;
struct Convert {
    void operator()(const float* in, float* out, Model& model, State& state, double shift) const;
};

struct State {
    HANDLE(phone, PhoneContext1);
    HANDLE(pitch, PitchContext1);
    HANDLE(wave, WaveformContext1);
    HANDLE(emb, EmbeddingContext);
    beatrice::resampler::AnyFreqInOut<Convert> resample{48000};
};

constexpr int code_dim = BEATRICE_20RC0_CODEBOOK_SIZE * BEATRICE_20RC0_PHONE_CHANNELS;
constexpr int kv_dim = BEATRICE_20RC0_KV_LENGTH * BEATRICE_20RC0_KV_SPEAKER_EMBEDDING_CHANNELS;
constexpr int hidden = BEATRICE_WAVEFORM_GENERATOR_HIDDEN_CHANNELS;
constexpr int max_speakers = 256;

// The inference library uses SIMD. Every embedding row starts on a cache line.
template<int N> struct alignas(64) Row { float data[N]; };
struct Model {
    HANDLE(phone, PhoneExtractor);
    HANDLE(pitch, PitchEstimator);
    HANDLE(wave, WaveformGenerator);
    HANDLE(emb, EmbeddingSetter);
    int count = 0;
    std::vector<Row<code_dim>> codes;
    std::vector<Row<hidden>> additive;
    std::array<Row<hidden>, 9> formant;
    std::vector<Row<kv_dim>> kv;
    std::unique_ptr<State> state;

    int load(const std::filesystem::path& dir) {
        auto path = [&](const char* file) {
            auto value = (dir / file).u8string();
            return std::string(value.begin(), value.end());
        };
        if (auto e = Beatrice20rc0_ReadPhoneExtractorParameters(phone.get(), path("phone_extractor.bin").c_str())) return e;
        if (auto e = Beatrice20rc0_ReadPitchEstimatorParameters(pitch.get(), path("pitch_estimator.bin").c_str())) return e;
        if (auto e = Beatrice20rc0_ReadWaveformGeneratorParameters(wave.get(), path("waveform_generator.bin").c_str())) return e;
        if (auto e = Beatrice20rc0_ReadEmbeddingSetterParameters(emb.get(), path("embedding_setter.bin").c_str())) return e;
        // The SDK opens this file twice and takes no buffer capacity. Keep
        // writes/deletions blocked until the second read finishes.
        std::unique_ptr<std::FILE, decltype(&std::fclose)> guard(
            _wfsopen((dir / "speaker_embeddings.bin").c_str(), L"rb", _SH_DENYWR), std::fclose);
        if (!guard) return Beatrice_kFileOpenError;
        auto file = path("speaker_embeddings.bin");
        if (auto e = Beatrice20rc0_ReadNSpeakers(file.c_str(), &count)) return e;
        if (count < 1 || count > max_speakers) return Beatrice_kInvalidFileSize;
        codes.resize(count);
        additive.resize(count);
        kv.resize(count);
        return Beatrice20rc0_ReadSpeakerEmbeddings(file.c_str(), codes.front().data,
            additive.front().data, formant.front().data, kv.front().data);
    }

    void reset(int id) {
        auto next = std::make_unique<State>();
        auto& s = *next;
        Beatrice20rc0_SetCodebook(s.phone.get(), codes[id].data);
        Beatrice20rc0_SetAdditiveSpeakerEmbedding(emb.get(), additive[id].data, s.emb.get(), s.wave.get());
        Beatrice20rc0_RegisterKeyValueSpeakerEmbedding(emb.get(), kv[id].data, s.emb.get());
        for (int i = 0; i < BEATRICE_20RC0_N_BLOCKS; ++i) {
            Beatrice20rc0_SetKeyValueSpeakerEmbedding(emb.get(), i, s.emb.get(), s.wave.get());
        }
        Beatrice20rc0_SetFormantShiftEmbedding(emb.get(), formant[4].data, s.emb.get(), s.wave.get());
        Beatrice20rc0_SetMinQuantizedPitch(s.pitch.get(), 1);
        Beatrice20rc0_SetMaxQuantizedPitch(s.pitch.get(), 383);  // VST default MIDI 80.875
        Beatrice20rc0_SetVQNumNeighbors(s.phone.get(), 0);
        state = std::move(next);
    }
};
#undef HANDLE

void Convert::operator()(const float* in, float* out, Model& model, State& state, double shift) const {
    alignas(64) float phone[BEATRICE_20RC0_PHONE_CHANNELS], features[4];
    int pitch;
    Beatrice20rc0_ExtractPhone1(model.phone.get(), in, phone, state.phone.get());
    Beatrice20rc0_EstimatePitch1(model.pitch.get(), in, &pitch, features, state.pitch.get());
    pitch = std::clamp(static_cast<int>(std::round(pitch + shift * BEATRICE_PITCH_BINS_PER_OCTAVE / 12.0)),
                       1, BEATRICE_20RC0_PITCH_BINS - 1);
    Beatrice20rc0_GenerateWaveform1(model.wave.get(), phone, &pitch, features, out, state.wave.get());
}
}  // namespace

#define API extern "C" __declspec(dllexport)

API int vc_beatrice_open(const wchar_t* dir, Model** result, int* count) noexcept try {
    auto model = std::make_unique<Model>();
    if (int error = model->load(dir)) return error;
    *count = model->count;
    *result = model.release();
    return 0;
} catch (...) { return -1; }

API int vc_beatrice_reset(Model* model, int id) noexcept try {
    if (id < 0 || id >= model->count) return -2;
    model->reset(id);
    return 0;
} catch (...) { return -1; }

API int vc_beatrice_process(Model* model, float* pcm, int size, double pitch) noexcept try {
    if (!model->state || size <= 0 || !std::isfinite(pitch) || std::abs(pitch) > 24) return -2;
    model->state->resample(pcm, pcm, size, *model, *model->state, pitch);
    return 0;
} catch (...) { return -1; }

API void vc_beatrice_close(Model* model) noexcept { delete model; }
