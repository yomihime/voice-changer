from copy import copy
from dataclasses import replace
from typing import Any, cast
from time import perf_counter

import numpy as np
import resampy
import torch

from Exceptions import (
    DeviceCannotSupportHalfPrecisionException,
    PipelineCreateException,
    PipelineNotInitializedException,
)
from mods.log_control import VoiceChangaerLogger
from voice_changer.RVC.backend.base import RvcBackendConfig, RvcInferenceRequest
from voice_changer.RVC.backend.exceptions import RvcIndexLoadError
from voice_changer.RVC.backend.metrics import (
    RollingInferenceMetrics,
    cuda_memory_snapshot,
)
from voice_changer.RVC.deviceManager.DeviceManager import DeviceManager
from voice_changer.RVC.embedder.EmbedderManager import EmbedderManager
from voice_changer.RVC.embedder.profiles import available, resolve
from voice_changer.RVC.pitchExtractor.PitchExtractorManager import PitchExtractorManager
from voice_changer.RVC.pipeline.Pipeline import Pipeline
from voice_changer.RVC.pipeline.PipelineGenerator import createPipeline

logger = VoiceChangaerLogger.get_instance().getLogger()


class LegacyRvcBackend:
    """Thin wrapper around VCClient's existing RVC implementation."""

    name = "legacy"
    _shared = False

    def fork_stream(self, rng, *, staged):
        """Use the same weights with private histories and optional stage locks."""
        if self._shared or not self._ready or self.pipeline is None:
            raise PipelineNotInitializedException()
        stream = copy(self)
        stream._shared = True
        stream.settings = replace(self.settings)
        stream.config = replace(self.config, settings=stream.settings)
        # exec writes t_pad and changes the retrieval matrix when enabled.
        from voice_changer.RVC.backend.shared import SharedPipeline, StagedPipeline
        pipeline = StagedPipeline if staged else SharedPipeline
        stream.pipeline = pipeline(self.pipeline, rng)
        stream.metrics = RollingInferenceMetrics()
        stream._reset_stream_state()
        return stream

    def __init__(self, config: RvcBackendConfig):
        self.config = config
        self.settings = config.settings
        self.pipeline: Pipeline | None = None
        self.profile = None
        self.active_override = None
        self.input_sample_rate = 48000
        self.output_sample_rate = 48000
        self.audio_buffer = None
        self.pitchf_buffer = None
        self.feature_buffer = None
        self.prev_vol = 0.0
        self._ready = False
        self.metrics = RollingInferenceMetrics()
        self.device_manager = DeviceManager.get_instance()
        EmbedderManager.initialize(config.params)
        PitchExtractorManager.initialize(config.params)

    def load_model(self) -> None:
        logger.info("[Voice Changer][RVC Backend] Loading Legacy backend")
        self._ready = False
        self.active_override = self.profile = None
        try:
            self.pipeline = createPipeline(
                self.config.params,
                self.config.slot,
                self.settings.gpu,
                self.settings.f0Detector,
            )
            self.pipeline.set_index_enabled(self.settings.indexRatio != 0)
            key = getattr(self.config.slot, "override_embedder", None)
            if key:
                try:
                    self.change_embedder(key, lambda: None)
                except Exception:
                    logger.exception("Saved RVC embedder unavailable, retaining the model default")
        except PipelineCreateException:
            logger.exception("[Voice Changer][RVC Backend] Legacy pipeline creation failed")
            raise
        self._reset_stream_state()
        self.metrics.reset()
        logger.info("[Voice Changer][RVC Backend] Legacy backend ready")

    def change_embedder(self, key, persist):
        """Validate with isolated stream buffers before committing the slot and swapping references."""
        slot = self.config.slot
        original = self.pipeline
        if original is None:
            raise PipelineNotInitializedException()
        if key is None:
            profile = None
            candidate = EmbedderManager.loadEmbedder(slot.embedder, original.isHalf, original.device)
        else:
            profile = resolve(self.config.params, key, slot.embChannels)
            if not profile or profile.channels != slot.embChannels or not available(profile):
                raise ValueError("Unsupported embedder or missing weights")
            candidate = EmbedderManager.override(profile, original.isHalf, original.device)
        if original.index is not None and original.index.d != slot.embChannels:
            raise ValueError("Incompatible retrieval index")

        # Share immutable weights, but never the live feature history, SOLA or metrics.
        trial = copy(self)
        trial.pipeline = copy(original)
        trial.pipeline.embedder = candidate
        trial.pipeline.expected_channels = slot.embChannels
        trial.profile = profile
        trial.settings = copy(self.settings)
        trial.settings.silentThreshold = 0
        trial._reset_stream_state()
        trial._ready = True
        trial._validating = True
        audio = (4096 * np.sin(2 * np.pi * 220 * np.arange(9600) / 48000)).astype(np.int16)
        output = trial._infer(RvcInferenceRequest(audio, 480, 480, 48000, 48000))
        if not output.size or not np.isfinite(output).all():
            raise ValueError("Embedder inference failed")
        persist()
        original.embedder = candidate
        EmbedderManager.currentEmbedder = candidate
        self.profile = profile
        self.active_override = key
        self._reset_stream_state()
        self.metrics.reset()

    def unload_model(self) -> None:
        self._ready = False
        self.pipeline = None
        self._reset_stream_state()

    def warmup(self) -> None:
        # The legacy managers eagerly load their model components in createPipeline.
        if self.pipeline is None:
            raise PipelineNotInitializedException()
        self._ready = True

    def _reset_stream_state(self) -> None:
        self.audio_buffer = None
        self.pitchf_buffer = None
        self.feature_buffer = None
        self.prev_vol = 0.0
        self._pcm48_resampler_ready = False

    def reset_stream(self) -> None:
        self._reset_stream_state()

    def set_sampling_rate(self, input_sample_rate: int, output_sample_rate: int) -> None:
        self.input_sample_rate = input_sample_rate
        self.output_sample_rate = output_sample_rate

    def set_device(self, gpu: int) -> None:
        self.device_manager.setForceTensor(False)
        self.load_model()
        self.set_sampling_rate(self.input_sample_rate, self.output_sample_rate)
        self.warmup()

    def update_settings(self, key: str, value: int | float | str) -> None:
        if key == "gpu":
            self.set_device(int(value))
        elif key == "indexRatio" and self.pipeline is not None:
            # RVCr2 serializes updates with inference. Prepare the matrix here,
            # before the next block, and let the host roll back a failed update.
            try:
                self.pipeline.set_index_enabled(float(value) != 0)
            except (MemoryError, OverflowError, RuntimeError, ValueError) as exc:
                raise RvcIndexLoadError("Could not reconstruct the Legacy index") from exc
        elif key == "f0Detector" and self.pipeline is not None:
            pitch_extractor = PitchExtractorManager.getPitchExtractor(
                str(value), self.settings.gpu
            )
            self.pipeline.setPitchExtractor(pitch_extractor)

    def supports_setting(self, key: str) -> bool:
        return key in {
            "gpu",
            "dstId",
            "f0Detector",
            "tran",
            "silentThreshold",
            "extraConvertSize",
            "indexRatio",
            "protect",
            "rvcQuality",
            "silenceFront",
        }

    def _generate_input(
        self,
        new_data: np.ndarray,
        crossfade_size: int,
        sola_search_frame: int,
        extra_frame: int,
    ):
        input_size = new_data.shape[0]
        new_data = new_data.astype(np.float32) / 32768.0
        new_feature_length = input_size // 160
        # A loaded index may be enabled mid-stream, so preserve its history
        # even at zero mix. A pipeline without an index never reads features.
        keep_features = self.pipeline is not None and self.pipeline.index is not None

        if self.audio_buffer is not None:
            self.audio_buffer = np.concatenate([self.audio_buffer, new_data], 0)
            if self.config.slot.f0:
                self.pitchf_buffer = np.concatenate(
                    [self.pitchf_buffer, np.zeros(new_feature_length)], 0
                )
        else:
            self.audio_buffer = new_data
            if self.config.slot.f0:
                self.pitchf_buffer = np.zeros(new_feature_length)

        convert_size = input_size + crossfade_size + sola_search_frame + extra_frame
        if convert_size % 160 != 0:
            convert_size += 160 - (convert_size % 160)
        out_size = int(
            ((convert_size - extra_frame) / 16000)
            * self.config.slot.samplingRate
        )

        pad_history = self.audio_buffer.shape[0] < convert_size
        if pad_history:
            self.audio_buffer = np.concatenate(
                [np.zeros([convert_size]), self.audio_buffer]
            )
            if self.config.slot.f0:
                self.pitchf_buffer = np.concatenate(
                    [np.zeros([convert_size // 160]), self.pitchf_buffer]
                )

        convert_offset = -convert_size
        feature_offset = convert_offset // 160
        self.audio_buffer = self.audio_buffer[convert_offset:]
        if self.config.slot.f0:
            self.pitchf_buffer = self.pitchf_buffer[feature_offset:]
        if keep_features:
            # Pipeline's index search consumes float32. Build only the retained
            # suffix, with the same front padding on a cold or expanded stream.
            prev = self.feature_buffer
            rows = convert_size // 160
            available = 0 if prev is None else len(prev)
            if not pad_history:
                rows = min(rows, available + new_feature_length)
            self.feature_buffer = np.zeros(
                (rows, self.config.slot.embChannels), dtype=np.float32
            )
            end = rows - new_feature_length
            retained = min(available, end)
            if retained > 0:
                self.feature_buffer[end - retained:end] = np.asarray(prev[-retained:])

        crop_offset = -(input_size + crossfade_size)
        crop_end = -crossfade_size
        crop = self.audio_buffer[crop_offset:crop_end]
        vol = np.sqrt(np.square(crop).mean())
        self.prev_vol = max(vol, self.prev_vol * 0.0)
        return (
            self.audio_buffer,
            self.pitchf_buffer,
            self.feature_buffer,
            convert_size,
            self.prev_vol,
            out_size,
        )

    def infer(self, request: RvcInferenceRequest) -> np.ndarray:
        started = perf_counter()
        try:
            result = self._infer(request)
        except Exception:
            self.metrics.record_failure(
                (perf_counter() - started) * 1000.0, len(request.audio)
            )
            raise
        self.metrics.record_success(
            (perf_counter() - started) * 1000.0,
            len(request.audio),
            len(result),
        )
        return result

    def _resample_input(self, audio: np.ndarray, rate: int) -> np.ndarray:
        # Legacy resamples each block independently. The first 48 kHz block
        # still primes resampy's JIT even if the user starts in silence.
        pcm48 = rate == 48000 and audio.ndim == 1 and audio.dtype == np.int16 and len(audio) >= 3
        if pcm48 and self._pcm48_resampler_ready and not np.any(audio):
            return np.zeros(len(audio) // 3, dtype=np.float32)
        samples = cast(
            np.ndarray,
            resampy.resample(audio, rate, 16000, filter="kaiser_fast"),
        )
        if pcm48:
            self._pcm48_resampler_ready = True
        return samples

    def _silent_window(self, request: RvcInferenceRequest, out_size: int) -> np.ndarray:
        # Match the model's output duration without resampling zeros. The
        # internal 16 kHz window includes extra history, which is not output.
        rate = request.output_sample_rate
        model_frames = out_size * rate // self.config.slot.samplingRate
        # Guard against rounding down block, overlap and search independently
        # at 16 kHz. Legacy SOLA also slices by the original frame counts,
        # even if the selected output rate is lower than the input rate.
        window = len(request.audio) + request.crossfade_frame + request.sola_search_frame
        input_rate = request.input_sample_rate
        converted = (window * rate + input_rate - 1) // input_rate
        return np.zeros(max(model_frames, converted, window), dtype=np.float32)

    def _infer(self, request: RvcInferenceRequest) -> np.ndarray:
        if not self._ready or self.pipeline is None:
            raise PipelineNotInitializedException()

        received_data = self._resample_input(request.audio, request.input_sample_rate)
        crossfade_frame = int(
            request.crossfade_frame / request.input_sample_rate * 16000
        )
        sola_search_frame = int(
            request.sola_search_frame / request.input_sample_rate * 16000
        )
        extra_frame = int(
            self.settings.extraConvertSize
            / request.input_sample_rate
            * 16000
        )
        data = self._generate_input(
            received_data, crossfade_frame, sola_search_frame, extra_frame
        )
        audio, pitchf, feature, _, vol, out_size = data
        if vol < self.settings.silentThreshold:
            return self._silent_window(request, out_size)

        audio_tensor = torch.from_numpy(audio).to(
            device=self.pipeline.device, dtype=torch.float32
        )
        repeat = 1 if self.settings.rvcQuality else 0
        try:
            audio_out, self.pitchf_buffer, self.feature_buffer = self.pipeline.exec(
                self.settings.dstId,
                audio_tensor,
                pitchf,
                feature,
                self.settings.tran,
                self.settings.indexRatio,
                1 if self.config.slot.f0 else 0,
                (
                    self.settings.extraConvertSize
                    / request.input_sample_rate
                    if self.settings.silenceFront
                    else 0.0
                ),
                self.profile.layer if self.profile else self.config.slot.embOutputLayer,
                self.profile.project if self.profile else self.config.slot.useFinalProj,
                repeat,
                self.settings.protect,
                out_size,
            )
            result = audio_out[-out_size:].detach().cpu().numpy() * np.sqrt(vol)
            return cast(
                np.ndarray,
                resampy.resample(
                    result,
                    self.config.slot.samplingRate,
                    request.output_sample_rate,
                    filter="kaiser_fast",
                ),
            )
        except DeviceCannotSupportHalfPrecisionException:
            if self._shared or getattr(self, "_validating", False):
                raise
            logger.warning(
                "[Voice Changer][RVC Backend] Legacy half precision failed; retrying fp32"
            )
            self.device_manager.setForceTensor(True)
            self.load_model()
            return self._silent_window(request, out_size)

    def get_model_info(self) -> dict[str, Any]:
        pipeline_info = (
            self.pipeline.getPipelineInfo() if self.pipeline is not None else {}
        )
        device = str(self.pipeline.device) if self.pipeline is not None else None
        return {
            **pipeline_info,
            "activeEmbedderOverride": self.active_override,
            **self.metrics.snapshot(),
            **(
                cuda_memory_snapshot(self.pipeline.device)
                if self.pipeline is not None
                else cuda_memory_snapshot(torch.device("cpu"))
            ),
            "backend": self.name,
            "ready": self._ready,
            "device": device,
        }

    def reset_metrics(self) -> None:
        self.metrics.reset()

    def close(self) -> None:
        self.unload_model()
