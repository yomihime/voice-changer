import json
import os
import sys
import shutil
import threading
import numpy as np
from downloader.SampleDownloader import downloadSample, getSampleInfos
from mods.log_control import VoiceChangaerLogger
from voice_changer.Local.ServerDevice import ServerDevice, ServerDeviceCallbacks
from voice_changer.ModelSlotManager import ModelSlotManager
from voice_changer import beatrice_library
from voice_changer.RVC.library_files import official_onnx
from voice_changer.RVC.RVCModelMerger import RVCModelMerger
from voice_changer.RVC.backend.config_mapping import SUPPORTED_UPSTREAM_F0_METHODS
from voice_changer.VoiceChanger import VoiceChanger
from const import STORED_SETTING_FILE, UPLOAD_DIR, StaticSlot
from voice_changer.VoiceChangerV2 import VoiceChangerV2
from voice_changer.utils.LoadModelParams import LoadModelParamFile, LoadModelParams
from voice_changer.utils.ModelMerger import MergeElement, ModelMergerRequest
from voice_changer.utils.VoiceChangerModel import AudioInOut
from voice_changer.utils.VoiceChangerParams import VoiceChangerParams
from dataclasses import dataclass, asdict, field
import torch

# import threading
from typing import Callable
from typing import Any
import re

logger = VoiceChangaerLogger.get_instance().getLogger()


class AudioStreamBusyError(RuntimeError):
    pass


@dataclass()
class GPUInfo:
    id: int
    name: str
    memory: int


@dataclass()
class VoiceChangerManagerSettings:
    modelSlotIndex: int | StaticSlot = -1
    passThrough: bool = False  # 0: off, 1: on
    # ↓mutableな物だけ列挙
    boolData: list[str] = field(default_factory=lambda: ["passThrough"])
    intData: list[str] = field(
        default_factory=lambda: [
            "modelSlotIndex",
        ]
    )


class VoiceChangerManager(ServerDeviceCallbacks):
    _instance = None
    official_only = False

    ############################
    # ServerDeviceCallbacks
    ############################
    def on_request(self, unpackedData: AudioInOut):
        return self.changeVoice(unpackedData, source='server')

    def emitTo(self, performance: list[float]):
        self.emitToFunc(performance)

    def get_processing_sampling_rate(self):
        return self.voiceChanger.get_processing_sampling_rate()

    def setInputSamplingRate(self, sr: int):
        self.voiceChanger.setInputSampleRate(sr)

    def setOutputSamplingRate(self, sr: int):
        self.voiceChanger.setOutputSampleRate(sr)

    ############################
    # VoiceChangerManager
    ############################
    def __init__(self, params: VoiceChangerParams):
        self._model_registration_lock = threading.RLock()
        logger.info("[Voice Changer] VoiceChangerManager initializing...")
        self.params = params
        self.official_only = getattr(params, "official_only", False) is True
        self.voiceChanger: VoiceChanger = None
        self.settings: VoiceChangerManagerSettings = VoiceChangerManagerSettings()

        self.modelSlotManager = ModelSlotManager.get_instance(self.params.model_dir)
        # スタティックな情報を収集
        self.gpus: list[GPUInfo] = self._get_gpuInfos()

        self.serverDevice = ServerDevice(self)

        # 常駐デバイスループで、起動失敗後もサーバプロセスを残さない。
        thread = threading.Thread(target=self.serverDevice.start, args=(), daemon=True)
        thread.start()

        # 設定保存用情報
        self.stored_setting: dict[str, str | int | float] = {}
        initial = self._settings_file()
        if self.official_only and not os.path.exists(initial):
            initial = STORED_SETTING_FILE
        if os.path.exists(initial):
            with open(initial, encoding="utf-8") as stream:
                self.stored_setting = json.load(stream)
        if self.official_only:
            self.stored_setting["rvcBackend"] = "official"
            if self.stored_setting.get("f0Detector") not in SUPPORTED_UPSTREAM_F0_METHODS:
                self.stored_setting["f0Detector"] = "rmvpe"
        if "modelSlotIndex" in self.stored_setting:
            # A portable installation can have saved settings but no models
            # yet. Leave the runtime unselected and keep the saved slot intact.
            selected = self._slot_key(self.stored_setting["modelSlotIndex"])
            if any(slot.slotIndex == selected and slot.voiceChangerType and self._supports_slot(slot)
                   for slot in self.modelSlotManager.getAllSlotInfo()):
                try:
                    self.update_settings("modelSlotIndex", selected)
                except (OSError, RuntimeError, ValueError):
                    if self.modelSlotManager.get_slot_info(selected).voiceChangerType != "BeatriceV2":
                        raise
                    logger.warning("Beatrice slot unavailable. Check the optional runtime and model.")
        if "gpu" not in self.stored_setting and "gpu" not in self._model_preferences():
            self.update_settings("gpu", 0)
        # for key, val in self.stored_setting.items():
        #     self.update_settings(key, val)
        logger.info("[Voice Changer] VoiceChangerManager initializing... done.")

    def _settings_file(self):
        if self.official_only:
            return os.path.join(os.path.dirname(STORED_SETTING_FILE), "stored_setting.rvc-official.json")
        return STORED_SETTING_FILE

    def _supports_slot(self, slot):
        return not self.official_only or (
            slot is not None and slot.voiceChangerType == "RVC" and (
                (not slot.isONNX and slot.modelFile.lower().endswith(".pth")) or official_onnx(vars(slot)))
        )

    def _model_preferences(self):
        model = getattr(self.voiceChanger, "voiceChanger", None)
        if getattr(model, "voiceChangerType", None) == "BeatriceV2":
            return {"serverReadChunkSize": self._beatrice_block(getattr(model, "backend", None))}
        slot = getattr(model, "slotInfo", None)
        if getattr(slot, "isONNX", False) and getattr(slot, "precision", "") == "int8":
            return {"gpu": ("rvcInt8Gpu", -1)}
        return {}

    @staticmethod
    def _beatrice_block(backend):
        if backend == beatrice_library.OPEN:
            return "beatriceOpenReadChunkSize", 60
        return "beatriceReadChunkSize", 30

    @staticmethod
    def _open_block(value):
        # One unit is 128 frames at 48 kHz. Keep GUI, CLI and saved settings in sync.
        if not re.fullmatch(r"[0-9]{1,3}", str(value)) or not 30 <= int(value) <= 375:
            raise ValueError("Experimental Beatrice requires 30 to 375 units per block")
        return int(value)

    def _saved_block(self, key, default):
        try:
            value = self.stored_setting.get(key, default)
            if key == "beatriceOpenReadChunkSize":
                return self._open_block(value)
            return int(value) if 8 <= int(value) <= 375 else default
        except (TypeError, ValueError, OverflowError):
            return default

    def _restore_settings(self):
        # Never replay a short Beatrice block on RVC or the INT8 device on PTH.
        saved = self.stored_setting
        block_keys = {"beatriceReadChunkSize", "beatriceOpenReadChunkSize"}
        excluded = block_keys | {"modelSlotIndex", "beatriceBackend", "rvcInt8Gpu"}
        if self.official_only:
            # Initialize the selected device before replaying runtime controls.
            # Never restore a running audio stream or Legacy-specific controls.
            excluded.update({"gpu", "rvcBackend", "silentThreshold", "serverAudioStated", "recordIO"})
            self.update_settings("gpu", saved.get("gpu", 0))
        values = {key: value for key, value in saved.items() if key not in excluded}
        prefs = self._model_preferences()
        if block_keys.intersection(saved) and "serverReadChunkSize" not in prefs:
            values.setdefault("serverReadChunkSize", 75)
        if "rvcInt8Gpu" in saved and "gpu" not in prefs:
            values.setdefault("gpu", 0)
        for key, (storage_key, default) in prefs.items():
            values[key] = (self._saved_block(storage_key, default) if key == "serverReadChunkSize"
                           else saved.get(storage_key, default))
        for key, value in values.items():
            self.update_settings(key, value)

    def store_setting(self, key: str, val: str | int | float):
        saveItemForServerDevice = ["enableServerAudio", "serverAudioSampleRate", "serverInputDeviceId", "serverOutputDeviceId", "serverMonitorDeviceId", "serverReadChunkSize", "serverInputAudioGain", "serverOutputAudioGain"]
        saveItemForVoiceChanger = ["crossFadeOffsetRate", "crossFadeEndRate", "crossFadeOverlapSize"]
        saveItemForVoiceChangerManager = ["modelSlotIndex"]
        saveItemForRVC = ["extraConvertSize", "gpu", "silentThreshold", "rvcBackend"]
        saveItemForAllVoiceChanger = ["f0Detector"]  # 設定されたf0DetectorがVCに存在しない値の場合はデフォルトに落ちるように実装すること

        saveItem = []
        saveItem.extend(saveItemForServerDevice)
        saveItem.extend(saveItemForVoiceChanger)
        saveItem.extend(saveItemForVoiceChangerManager)
        saveItem.extend(saveItemForRVC)
        saveItem.extend(saveItemForAllVoiceChanger)
        if key in saveItem:
            storage_key = self._model_preferences().get(key, (key, None))[0]
            self._save_preferences({storage_key: val})

    def _save_preferences(self, changes):
        if any(self.stored_setting.get(k) != v for k, v in changes.items()):
            updated = {**self.stored_setting, **changes}
            with open(self._settings_file(), "w", encoding="utf-8") as stream:
                json.dump(updated, stream)
            self.stored_setting.update(changes)

    def _get_gpuInfos(self):
        devCount = torch.cuda.device_count()
        gpus = []
        for id in range(devCount):
            name = torch.cuda.get_device_name(id)
            memory = torch.cuda.get_device_properties(id).total_memory
            gpu = {"id": id, "name": name, "memory": memory}
            gpus.append(gpu)
        return gpus

    @classmethod
    def get_instance(cls, params: VoiceChangerParams):
        if cls._instance is None:
            cls._instance = cls(params)
        return cls._instance

    def loadModel(self, params: LoadModelParams, *, require_empty: bool = False):
        with self._model_registration_lock:
            if require_empty:
                if (type(params.slot) is not int or not 0 <= params.slot < 500
                        or params.isSampleMode or params.voiceChangerType != "RVC"):
                    raise ValueError("Safe registration requires an empty numeric RVC slot")
                kinds = [file.kind for file in params.files]
                if kinds.count("rvcModel") != 1 or kinds.count("rvcIndex") > 1 or len(kinds) not in (1, 2):
                    raise ValueError("Safe registration requires one RVC model and optional index")
                for file in params.files:
                    extensions = (".pth", ".onnx") if file.kind == "rvcModel" else (".index",)
                    if (file.kind not in {"rvcModel", "rvcIndex"} or file.dir != ""
                            or not file.name or len(file.name) > 240
                            or any(character in file.name for character in '/\\:')
                            or any(ord(character) < 32 for character in file.name)
                            or not file.name.lower().endswith(extensions)
                            or not os.path.isfile(os.path.join(UPLOAD_DIR, file.name))
                            or os.path.islink(os.path.join(UPLOAD_DIR, file.name))):
                        raise ValueError("Invalid uploaded RVC resource")
                slot_dir = os.path.join(self.params.model_dir, str(params.slot))
                # mkdir reserves the slot across concurrent requests/processes. A failed
                # import leaves its directory available for inspection, never deletion.
                os.makedirs(self.params.model_dir, exist_ok=True)
                os.mkdir(slot_dir)
            return self._load_model(params, replace_existing=not require_empty)

    def _load_model(self, params: LoadModelParams, *, replace_existing: bool = True):
        if params.isSampleMode:
            # サンプルダウンロード
            logger.info(f"[Voice Changer] sample download...., {params}")
            downloadSample(self.params.sample_mode, params.sampleId, self.params.model_dir, params.slot, params.params)
            self.modelSlotManager.getAllSlotInfo(reload=True)
            info = {"status": "OK"}
            return info
        else:
            # アップローダ
            # ファイルをslotにコピー
            slotDir = os.path.join(
                self.params.model_dir,
                str(params.slot),
            )
            if replace_existing and os.path.isdir(slotDir):
                shutil.rmtree(slotDir)

            for file in params.files:
                logger.info(f"FILE: {file}")
                srcPath = os.path.join(UPLOAD_DIR, file.dir, file.name)
                dstDir = os.path.join(
                    self.params.model_dir,
                    str(params.slot),
                    file.dir,
                )
                dstPath = os.path.join(dstDir, file.name)
                os.makedirs(dstDir, exist_ok=True)
                logger.info(f"move to {srcPath} -> {dstPath}")
                shutil.move(srcPath, dstPath)
                file.name = os.path.basename(dstPath)

            # メタデータ作成(各VCで定義)
            if params.voiceChangerType == "RVC":
                from voice_changer.RVC.RVCModelSlotGenerator import RVCModelSlotGenerator  # 起動時にインポートするとパラメータが取れない。

                slotInfo = RVCModelSlotGenerator.loadModel(params)
                self.modelSlotManager.save_model_slot(params.slot, slotInfo)
            elif params.voiceChangerType == "MMVCv13":
                from voice_changer.MMVCv13.MMVCv13ModelSlotGenerator import MMVCv13ModelSlotGenerator

                slotInfo = MMVCv13ModelSlotGenerator.loadModel(params)
                self.modelSlotManager.save_model_slot(params.slot, slotInfo)
            elif params.voiceChangerType == "MMVCv15":
                from voice_changer.MMVCv15.MMVCv15ModelSlotGenerator import MMVCv15ModelSlotGenerator

                slotInfo = MMVCv15ModelSlotGenerator.loadModel(params)
                self.modelSlotManager.save_model_slot(params.slot, slotInfo)
            elif params.voiceChangerType == "so-vits-svc-40":
                from voice_changer.SoVitsSvc40.SoVitsSvc40ModelSlotGenerator import SoVitsSvc40ModelSlotGenerator

                slotInfo = SoVitsSvc40ModelSlotGenerator.loadModel(params)
                self.modelSlotManager.save_model_slot(params.slot, slotInfo)
            elif params.voiceChangerType == "DDSP-SVC":
                from voice_changer.DDSP_SVC.DDSP_SVCModelSlotGenerator import DDSP_SVCModelSlotGenerator

                slotInfo = DDSP_SVCModelSlotGenerator.loadModel(params)
                self.modelSlotManager.save_model_slot(params.slot, slotInfo)
            elif params.voiceChangerType == "Diffusion-SVC":
                from voice_changer.DiffusionSVC.DiffusionSVCModelSlotGenerator import DiffusionSVCModelSlotGenerator

                slotInfo = DiffusionSVCModelSlotGenerator.loadModel(params)
                self.modelSlotManager.save_model_slot(params.slot, slotInfo)
            elif params.voiceChangerType == "Beatrice":
                from voice_changer.Beatrice.BeatriceModelSlotGenerator import BeatriceModelSlotGenerator

                slotInfo = BeatriceModelSlotGenerator.loadModel(params)
                self.modelSlotManager.save_model_slot(params.slot, slotInfo)

            elif params.voiceChangerType == "LLVC":
                from voice_changer.LLVC.LLVCModelSlotGenerator import LLVCModelSlotGenerator

                slotInfo = LLVCModelSlotGenerator.loadModel(params)
                self.modelSlotManager.save_model_slot(params.slot, slotInfo)

            elif params.voiceChangerType == "EasyVC":
                from voice_changer.EasyVC.EasyVCModelSlotGenerator import EasyVCModelSlotGenerator

                slotInfo = EasyVCModelSlotGenerator.loadModel(params)
                self.modelSlotManager.save_model_slot(params.slot, slotInfo)

            logger.info(f"params, {params}")

    def get_info(self):
        data = asdict(self.settings)
        if self.official_only:
            data["rvcBackend"] = "official"
        data["beatriceBackend"] = beatrice_library.preferred(self.stored_setting.get("beatriceBackend"))
        data["gpus"] = self.gpus
        data["modelSlots"] = self.modelSlotManager.getAllSlotInfo(reload=True)
        data["sampleModels"] = getSampleInfos(self.params.sample_mode)
        data["python"] = sys.version
        data["voiceChangerParams"] = self.params

        data["status"] = "OK"

        info = self.serverDevice.get_info()
        data.update(info)

        if self.voiceChanger is not None:
            info = self.voiceChanger.get_info()
            data.update(info)
            if info.get("voiceChangerType") == "BeatriceV2":
                data["rvcBackend"] = self.stored_setting.get("rvcBackend", "legacy")
                data["beatriceBackend"] = info["pipelineInfo"]["backend"]

        return data

    def get_performance(self):
        if hasattr(self, "voiceChanger"):
            info = self.voiceChanger.get_performance()
            return info
        else:
            return {"status": "ERROR", "msg": "no model loaded"}

    def generateVoiceChanger(self, val: int | StaticSlot):
        slotInfo = self.modelSlotManager.get_slot_info(val)
        if slotInfo is None:
            logger.info(f"[Voice Changer] model slot is not found {val}")
            return
        elif slotInfo.voiceChangerType == "RVC":
            logger.info("................RVC")
            # from voice_changer.RVC.RVC import RVC

            # self.voiceChangerModel = RVC(self.params, slotInfo)
            # self.voiceChanger = VoiceChanger(self.params)
            # self.voiceChanger.setModel(self.voiceChangerModel)

            from voice_changer.RVC.RVCr2 import RVCr2

            self.voiceChangerModel = RVCr2(self.params, slotInfo)
            if self.official_only:
                # The detector is needed during warmup, before settings are replayed.
                self.voiceChangerModel.settings.f0Detector = self.stored_setting["f0Detector"]
            self.voiceChanger = VoiceChangerV2(self.params)
            self.voiceChanger.setModel(self.voiceChangerModel)

        elif slotInfo.voiceChangerType == "MMVCv13":
            logger.info("................MMVCv13")
            from voice_changer.MMVCv13.MMVCv13 import MMVCv13

            self.voiceChangerModel = MMVCv13(slotInfo)
            self.voiceChanger = VoiceChanger(self.params)
            self.voiceChanger.setModel(self.voiceChangerModel)
        elif slotInfo.voiceChangerType == "MMVCv15":
            logger.info("................MMVCv15")
            from voice_changer.MMVCv15.MMVCv15 import MMVCv15

            self.voiceChangerModel = MMVCv15(slotInfo)
            self.voiceChanger = VoiceChanger(self.params)
            self.voiceChanger.setModel(self.voiceChangerModel)
        elif slotInfo.voiceChangerType == "so-vits-svc-40":
            logger.info("................so-vits-svc-40")
            from voice_changer.SoVitsSvc40.SoVitsSvc40 import SoVitsSvc40

            self.voiceChangerModel = SoVitsSvc40(self.params, slotInfo)
            self.voiceChanger = VoiceChanger(self.params)
            self.voiceChanger.setModel(self.voiceChangerModel)
        elif slotInfo.voiceChangerType == "DDSP-SVC":
            logger.info("................DDSP-SVC")
            from voice_changer.DDSP_SVC.DDSP_SVC import DDSP_SVC

            self.voiceChangerModel = DDSP_SVC(self.params, slotInfo)
            self.voiceChanger = VoiceChanger(self.params)
            self.voiceChanger.setModel(self.voiceChangerModel)
        elif slotInfo.voiceChangerType == "Diffusion-SVC":
            logger.info("................Diffusion-SVC")
            from voice_changer.DiffusionSVC.DiffusionSVC import DiffusionSVC

            self.voiceChangerModel = DiffusionSVC(self.params, slotInfo)
            self.voiceChanger = VoiceChangerV2(self.params)
            self.voiceChanger.setModel(self.voiceChangerModel)
        elif slotInfo.voiceChangerType == "BeatriceV2":
            from voice_changer.beatrice_model import BeatriceV2

            # Keep the old slot alive until the complete replacement is ready.
            # Never silently replace an explicitly chosen engine at startup.
            backend = self.stored_setting.get("beatriceBackend")
            model = BeatriceV2(self.params, slotInfo, backend)
            wrapper = VoiceChangerV2(self.params)
            wrapper.setModel(model)
            self.voiceChangerModel, self.voiceChanger = model, wrapper
        elif slotInfo.voiceChangerType == "Beatrice":
            logger.info("................Beatrice")
            from voice_changer.Beatrice.Beatrice import Beatrice

            if val == "Beatrice-JVS":
                self.voiceChangerModel = Beatrice(self.params, slotInfo, static=True)
            else:
                self.voiceChangerModel = Beatrice(self.params, slotInfo)
            self.voiceChanger = VoiceChangerV2(self.params)
            self.voiceChanger.setModel(self.voiceChangerModel)
        elif slotInfo.voiceChangerType == "LLVC":
            logger.info("................LLVC")
            from voice_changer.LLVC.LLVC import LLVC

            self.voiceChangerModel = LLVC(self.params, slotInfo)
            self.voiceChanger = VoiceChangerV2(self.params)
            self.voiceChanger.setModel(self.voiceChangerModel)
            pass

        elif slotInfo.voiceChangerType == "EasyVC":
            logger.info("................EasyVC")
            from voice_changer.EasyVC.EasyVC import EasyVC

            self.voiceChangerModel = EasyVC(self.params, slotInfo)
            self.voiceChanger = VoiceChangerV2(self.params)
            self.voiceChanger.setModel(self.voiceChangerModel)
            pass

        else:
            logger.info(f"[Voice Changer] unknown voice changer model: {slotInfo.voiceChangerType}")
            if hasattr(self, "voiceChangerModel"):
                del self.voiceChangerModel
            return

    @staticmethod
    def _slot_key(value):
        try:
            return int(value) % 1000
        except (ValueError, TypeError, OverflowError):
            return re.sub(r"^\d+", "", str(value))

    def _select_beatrice(self, selection):
        """Build a complete stream before changing the active slot or its backend."""
        from voice_changer.beatrice_model import BeatriceV2

        match = re.fullmatch(r"([0-9]{1,3}):(beatrice(?:-open)?)", str(selection))
        if not match or int(match[1]) >= 500:
            raise ValueError("Invalid Beatrice selection")
        number, backend = int(match[1]), match[2]
        device = self.serverDevice
        if device.settings.serverAudioStated or device._active_streams or device._device_owns_audio:
            raise AudioStreamBusyError("Server Device owns the audio stream")
        slot = self.modelSlotManager.get_slot_info(number)
        if not slot or slot.voiceChangerType != "BeatriceV2" or slot.slotIndex != number:
            raise ValueError("Expected a Beatrice V2 slot")
        model = BeatriceV2(self.params, slot, backend)
        try:
            old = getattr(self.voiceChanger, "voiceChanger", None)
            if self.settings.modelSlotIndex == number and isinstance(old, BeatriceV2):
                previous = old.get_info()
                model.stream.configure(previous["dstId"], previous["tran"])
            wrapper = VoiceChangerV2(self.params)
            wrapper.setModel(model)
            key, default = self._beatrice_block(backend)
            chunk = self._saved_block(key, default)
            self._save_preferences({"modelSlotIndex": number, "beatriceBackend": backend, key: chunk})
        except Exception:
            model.stream.close()
            raise
        self.voiceChangerModel, self.voiceChanger = model, wrapper
        self.settings.modelSlotIndex = number
        device.update_settings("serverReadChunkSize", chunk)
        return self.get_info()

    def update_settings(self, key: str, val: str | int | float | bool):
        if self.official_only:
            if key == "beatriceSelection" or (key == "rvcBackend" and val != "official"):
                raise ValueError("Official RVC is the only available backend")
            if key == "f0Detector" and val not in SUPPORTED_UPSTREAM_F0_METHODS:
                raise ValueError("Unsupported Official RVC pitch detector")
            if key == "modelSlotIndex" and not self._supports_slot(
                self.modelSlotManager.get_slot_info(self._slot_key(val))
            ):
                raise ValueError("Official RVC requires a PTH or supported RVC v2 ONNX model")
        if key == "beatriceSelection":
            with self._model_registration_lock:
                return self._select_beatrice(val)
        if key == "serverReadChunkSize":
            model = getattr(self.voiceChanger, "voiceChanger", None)
            if getattr(model, "backend", None) == beatrice_library.OPEN:
                val = self._open_block(val)
        if key in self.settings.boolData:
            previous = getattr(self.settings, key)
            if isinstance(val, bool):
                newVal = val
            elif val in ("true", "false"):
                newVal = val == "true"
            else:
                raise ValueError(f"Expected a boolean for {key}")
            setattr(self.settings, key, newVal)
            model = getattr(self.voiceChanger, 'voiceChanger', None)
            if key == 'passThrough' and previous != newVal and callable(getattr(model, 'reset_stream', None)):
                self.reset_audio_stream()
        elif key in self.settings.intData:
            if key == "modelSlotIndex":
                newVal = self._slot_key(val)
                logger.info(f"[Voice Changer] model slot is changed {self.settings.modelSlotIndex} -> {newVal}")
                self.generateVoiceChanger(newVal)
                # キャッシュ設定の反映
                self._restore_settings()
            else:
                newVal = int(val)

            setattr(self.settings, key, newVal)

        self.serverDevice.update_settings(key, val)
        voice_info = None
        if self.voiceChanger is not None:
            voice_info = self.voiceChanger.update_settings(key, val)

        persisted_value = val
        if hasattr(self.settings, key):
            persisted_value = getattr(self.settings, key)
        if isinstance(voice_info, dict) and key in voice_info:
            persisted_value = voice_info[key]
        self.store_setting(key, persisted_value)

        return self.get_info()

    def reset_audio_stream(self, *, strict=False):
        if self.voiceChanger is not None:
            reset = getattr(self.voiceChanger, 'reset_stream', None)
            model = getattr(self.voiceChanger, 'voiceChanger', None)
            if not callable(reset) or (model is not None and not callable(getattr(model, 'reset_stream', None))):
                if strict:
                    raise ValueError('The selected model does not support stream reset')
                return
            reset()

    def changeVoice(self, receivedData: AudioInOut, *, source='client'):
        device = getattr(self, 'serverDevice', None)
        if source != 'server' and device is not None and (
                device.settings.serverAudioStated == 1 or bool(device._active_streams)
                or bool(getattr(device, '_device_owns_audio', False))):
            raise AudioStreamBusyError('Server Device owns the audio stream')
        if self.settings.passThrough is True:  # パススルー
            return receivedData, []

        if hasattr(self, "voiceChanger") is True:
            return self.voiceChanger.on_request(receivedData)
        else:
            logger.info("Voice Change is not loaded. Did you load a correct model?")
            return np.zeros(1).astype(np.int16), []

    def export2onnx(self):
        return self.voiceChanger.export2onnx()

    def merge_models(self, request: str):
        # self.voiceChanger.merge_models(request)
        req = json.loads(request)
        req = ModelMergerRequest(**req)
        req.files = [MergeElement(**f) for f in req.files]
        slot = len(self.modelSlotManager.getAllSlotInfo()) - 2  #  Beatrice-JVS が追加されたので -1 -> -2
        if req.voiceChangerType == "RVC":
            merged = RVCModelMerger.merge_models(self.params, req, slot)
            loadParam = LoadModelParams(voiceChangerType="RVC", slot=slot, isSampleMode=False, sampleId="", files=[LoadModelParamFile(name=os.path.basename(merged), kind="rvcModel", dir="")], params={})
            self.loadModel(loadParam)
        return self.get_info()

    def setEmitTo(self, emitTo: Callable[[Any], None]):
        self.emitToFunc = emitTo

    def update_model_default(self):
        # self.voiceChanger.update_model_default()
        current_settings = self.voiceChangerModel.get_model_current()
        for current_setting in current_settings:
            current_setting["slot"] = self.settings.modelSlotIndex
            self.modelSlotManager.update_model_info(json.dumps(current_setting))
        return self.get_info()

    def update_model_info(self, newData: str):
        # self.voiceChanger.update_model_info(newData)
        self.modelSlotManager.update_model_info(newData)
        return self.get_info()

    def upload_model_assets(self, params: str):
        # self.voiceChanger.upload_model_assets(params)
        self.modelSlotManager.store_model_assets(params)
        return self.get_info()
