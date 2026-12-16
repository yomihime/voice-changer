import json
import os
import logging
from contextlib import nullcontext
from functools import wraps
from typing import Union
from fastapi import APIRouter, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi import UploadFile, File, Form

from restapi.device_guard import client_device_access
from restapi.mods.FileUploader import upload_file, concat_file_chunks
from voice_changer.VoiceChangerManager import AudioStreamBusyError, VoiceChangerManager
from voice_changer.model_families import model_formats
from voice_changer.model_library import add_revisions

from const import MODEL_DIR, UPLOAD_DIR
from voice_changer.utils.LoadModelParams import LoadModelParamFile, LoadModelParams


os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(MODEL_DIR, exist_ok=True)


def model_write(handler):
    @wraps(handler)
    def guarded(self, *args, **kwargs):
        if not self.audio:
            return handler(self, *args, **kwargs)
        with self.audio.tlock, self.voiceChangerManager._model_registration_lock:
            if self.audio.server_device_running() or not self.audio.admit_writer(kwargs.get("http")):
                return JSONResponse(status_code=409, content={"error": {"code": "session_busy"}})
            return handler(self, *args, **kwargs)
    return guarded


class MMVC_Rest_Fileuploader:
    def __init__(self, voiceChangerManager: VoiceChangerManager, audio=None, *, register_routes=True):
        self.audio = audio
        self.voiceChangerManager = voiceChangerManager
        if not register_routes:
            self.router = None
            return
        self.router = APIRouter()
        self.router.add_api_route("/info", self.get_info, methods=["GET"])
        self.router.add_api_route("/performance", self.get_performance, methods=["GET"])
        self.router.add_api_route("/upload_file", self.post_upload_file, methods=["POST"])
        self.router.add_api_route("/concat_uploaded_file", self.post_concat_uploaded_file, methods=["POST"])
        self.router.add_api_route("/update_settings", self.post_update_settings, methods=["POST"])
        self.router.add_api_route("/load_model", self.post_load_model, methods=["POST"])
        self.router.add_api_route("/load_model_if_empty", self.post_load_model_if_empty, methods=["POST"])
        self.router.add_api_route("/onnx", self.get_onnx, methods=["GET"])
        self.router.add_api_route("/merge_model", self.post_merge_models, methods=["POST"])
        self.router.add_api_route("/update_model_default", self.post_update_model_default, methods=["POST"])
        self.router.add_api_route("/update_model_info", self.post_update_model_info, methods=["POST"])
        self.router.add_api_route("/upload_model_assets", self.post_upload_model_assets, methods=["POST"])

    def post_upload_file(self, file: UploadFile = File(...), filename: str = Form(...)):
        try:
            res = upload_file(UPLOAD_DIR, file, filename)
            json_compatible_item_data = jsonable_encoder(res)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] post_upload_file ex:", e)

    def post_concat_uploaded_file(self, filename: str = Form(...), filenameChunkNum: int = Form(...)):
        try:
            res = concat_file_chunks(UPLOAD_DIR, filename, filenameChunkNum, UPLOAD_DIR)
            json_compatible_item_data = jsonable_encoder(res)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] post_concat_uploaded_file ex:", e)

    def get_info(self):
        with self.voiceChangerManager._model_registration_lock:
            return self._catalog_info()

    def _catalog_info(self):
        try:
            info = self.voiceChangerManager.get_info()
            info["clientCapabilities"] = {
                "safeModelRegistration": True, "audioEpoch": True,
                "modelFormats": {"RVC": ["pth", "onnx"]} if getattr(self.voiceChangerManager, "official_only", False) is True
                else model_formats(),
            }
            model_dir = self.voiceChangerManager.params.model_dir
            info["occupiedModelSlots"] = sorted(int(entry.name) for entry in os.scandir(model_dir)
                if entry.name.isdecimal() and 0 <= int(entry.name) < 500) if os.path.isdir(model_dir) else []
            json_compatible_item_data = jsonable_encoder(info)
            add_revisions(model_dir, json_compatible_item_data["modelSlots"], info.get("rvcBackend", "legacy"),
                          self.voiceChangerManager.params)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] get_info ex:", e)

    def get_performance(self):
        try:
            info = self.voiceChangerManager.get_performance()
            json_compatible_item_data = jsonable_encoder(info)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] get_performance ex:", e)

    def post_update_settings(self, key: str = Form(...), val: Union[int, str, float] = Form(...),
                             request: Request = None):
        try:
            with (self.audio.tlock if self.audio else nullcontext(),
                  client_device_access(self.voiceChangerManager, request, switching=key == "serverAudioStated") as allowed):
                stopping = key == "serverAudioStated" and str(val) == "0"
                if not allowed or (self.audio and self.audio.server_device_running() and not stopping):
                    return JSONResponse(status_code=409, content={"error": {"code": "session_busy"}})
                if self.audio:
                    if not self.audio.admit_writer(request):
                        return self.audio.error(409, 'stale_session', 'Writer changed')
                    # A cancelled request can still be waiting in a Worker
                    # thread. Invalidate its binding before changing the model.
                    self.audio.stream_epoch = None
                print("[Voice Changer] update configuration:", key, val)
                info = self.voiceChangerManager.update_settings(key, val)
            json_compatible_item_data = jsonable_encoder(info)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            if (getattr(self.voiceChangerManager, "official_only", False) is True and isinstance(e, ValueError)
                    and key in {"beatriceSelection", "rvcBackend", "modelSlotIndex", "f0Detector"}):
                return JSONResponse(status_code=400,
                                    content={"status": "ERROR", "error": {"code": "unsupported_engine_selection"}})
            if key == "serverReadChunkSize" and isinstance(e, ValueError):
                return JSONResponse(status_code=400,
                                    content={"status": "ERROR", "error": {"code": "invalid_block_size"}})
            if key == "beatriceSelection":
                code = "busy" if isinstance(e, AudioStreamBusyError) else "beatrice_selection_failed"
                logging.getLogger(__name__).warning("Beatrice selection failed: %s", e)
                return JSONResponse(status_code=409 if code == "busy" else 400,
                                    content={"status": "ERROR", "error": {"code": code}})
            print("[Voice Changer] post_update_settings ex:", e)
            import traceback
            traceback.print_exc()

    @model_write
    def post_load_model(
        self,
        slot: int = Form(...),
        isHalf: bool = Form(...),
        params: str = Form(...),
        http: Request = None,
    ):
        try:
            paramDict = json.loads(params)
            print("paramDict", paramDict)
            loadModelparams = LoadModelParams(**paramDict)
            loadModelparams.files = [LoadModelParamFile(**x) for x in paramDict["files"]]
            # print("paramDict", loadModelparams)

            info = self.voiceChangerManager.loadModel(loadModelparams)
            json_compatible_item_data = jsonable_encoder(info)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] post_load_model ex:", e)
            import traceback
            traceback.print_exc()
            
    @model_write
    def post_load_model_if_empty(self, slot: int = Form(...), isHalf: bool = Form(...), params: str = Form(...),
                                 http: Request = None):
        try:
            values = json.loads(params)
            load_params = LoadModelParams(**values)
            load_params.files = [LoadModelParamFile(**value) for value in values["files"]]
            if load_params.slot != slot:
                raise ValueError("Slot fields do not match")
            self.voiceChangerManager.loadModel(load_params, require_empty=True)
            return {"status": "OK"}
        except FileExistsError:
            return JSONResponse(status_code=409, content={"error": {
                "code": "slot_occupied", "reason": "The slot already contains files. They have been preserved."}})
        except (ValueError, TypeError, KeyError) as error:
            return JSONResponse(status_code=422, content={"error": {
                "code": "invalid_resource", "reason": str(error)}})
        except Exception:
            logging.getLogger(__name__).exception("Safe model registration failed")
            return JSONResponse(status_code=422, content={"error": {
                "code": "model_load_failed", "reason": "The uploaded model could not be registered. Partial files have been preserved."}})

    @model_write
    def get_onnx(self, http: Request = None):
        try:
            info = self.voiceChangerManager.export2onnx()
            json_compatible_item_data = jsonable_encoder(info)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] get_onnx ex:", e)
            import traceback
            traceback.print_exc()

    @model_write
    def post_merge_models(self, request: str = Form(...), http: Request = None):
        try:
            print(request)
            info = self.voiceChangerManager.merge_models(request)
            json_compatible_item_data = jsonable_encoder(info)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] post_merge_models ex:", e)
            import traceback
            traceback.print_exc()

    @model_write
    def post_update_model_default(self, http: Request = None):
        try:
            info = self.voiceChangerManager.update_model_default()
            json_compatible_item_data = jsonable_encoder(info)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] post_update_model_default ex:", e)
            import traceback
            traceback.print_exc()

    @model_write
    def post_update_model_info(self, newData: str = Form(...), http: Request = None):
        try:
            info = self.voiceChangerManager.update_model_info(newData)
            json_compatible_item_data = jsonable_encoder(info)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] post_update_model_info ex:", e)

    @model_write
    def post_upload_model_assets(self, params: str = Form(...), http: Request = None):
        try:
            info = self.voiceChangerManager.upload_model_assets(params)
            json_compatible_item_data = jsonable_encoder(info)
            return JSONResponse(content=json_compatible_item_data)
        except Exception as e:
            print("[Voice Changer] post_update_model_info ex:", e)
