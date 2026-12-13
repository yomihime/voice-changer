"""Stateful Beatrice adapter for VoiceChangerV2's synchronous no-SOLA path."""

from pathlib import Path
import tempfile
from time import perf_counter
import zipfile
import zlib

from voice_changer import beatrice_library
from voice_changer.RVC.backend.metrics import RollingInferenceMetrics


class BeatriceV2:
    voiceChangerType = "BeatriceV2"

    def __init__(self, params, slot, backend=None):
        self.slotInfo = slot
        self.metrics = RollingInferenceMetrics()
        self.backend = beatrice_library.preferred() if backend is None else backend
        if self.backend not in beatrice_library.backends():
            raise RuntimeError("Missing Beatrice runtime")
        if type(slot.slotIndex) is not int or slot.slotIndex < 0:
            raise ValueError("Invalid Beatrice model slot")
        folder = (Path(params.model_dir) / str(slot.slotIndex)).resolve()
        path = folder / slot.modelFile
        if (path.resolve().parent != folder or path.name != slot.modelFile
                or path.suffix.lower() != ".zip" or path.is_symlink()):
            raise ValueError("Invalid Beatrice model path")
        with tempfile.TemporaryDirectory() as temp:
            try:
                speakers = beatrice_library.unpack(path, Path(temp))
            except (zipfile.BadZipFile, zlib.error, RecursionError, EOFError, NotImplementedError) as exc:
                raise ValueError("Invalid Beatrice archive") from exc
            if slot.version != beatrice_library.VERSION or slot.speakers != speakers:
                raise ValueError("Beatrice metadata mismatch")
            self.stream = beatrice_library.create_stream(self.backend, Path(temp), slot.dstId, slot.defaultTune)
            if self.stream.speaker_count != len(speakers):
                self.stream.close()
                raise ValueError("Beatrice speaker count mismatch")

    def get_info(self):
        return {
            "voiceChangerType": self.voiceChangerType,
            "tran": int(self.stream.pitch), "dstId": self.stream.speaker,
            "pipelineInfo": {
                "backend": self.backend, "device": "cpu", "ready": True,
                "experimental": self.backend == beatrice_library.OPEN,
                **self.metrics.snapshot(),
            },
        }

    def update_settings(self, key, val):
        if key == "tran":
            self.stream.configure(self.stream.speaker, int(val))
        elif key == "dstId":
            self.stream.configure(int(val), self.stream.pitch)
        else:
            return False
        return True

    def reset_stream(self):
        self.stream.reset()

    def get_processing_sampling_rate(self):
        return 48000

    def setSamplingRate(self, input_rate, output_rate):
        if (input_rate, output_rate) != (48000, 48000):
            raise ValueError("Beatrice requires 48 kHz mono PCM")

    def get_model_current(self):
        return [{"key": "defaultTune", "val": int(self.stream.pitch)},
                {"key": "dstId", "val": self.stream.speaker}]

    def export2onnx(self):
        return {"status": "ng", "path": "", "msg": "Beatrice does not support ONNX export"}

    def inference(self, receivedData, crossfade_frame, sola_search_frame):
        start = perf_counter()
        try:
            audio = self.stream.process(receivedData)
            if audio.shape != receivedData.shape:
                raise ValueError("Beatrice frame count mismatch")
        except Exception:
            self.metrics.record_failure((perf_counter() - start) * 1000, len(receivedData))
            raise
        self.metrics.record_success((perf_counter() - start) * 1000, len(receivedData), len(audio))
        return audio
