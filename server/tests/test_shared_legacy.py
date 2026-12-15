"""Legacy and Official sharing, stage overlap and lease fencing without CUDA."""

import os
from types import SimpleNamespace
import threading
import unittest
import weakref
from unittest.mock import Mock, patch

import numpy as np
import torch
from starlette.datastructures import Headers
from starlette.requests import Request

from data.ModelSlot import RVCModelSlot
from restapi.MMVC_Rest_VoiceChanger import MMVC_Rest_VoiceChanger
from restapi.shared_legacy import SharedLegacy, identity
from voice_changer.RVC.backend.base import RvcBackendConfig
from voice_changer.RVC.backend.legacy import LegacyRvcBackend
from voice_changer.RVC.backend.metrics import RollingInferenceMetrics
from voice_changer.RVC.backend.input_stream import OfficialInputStream
from voice_changer.RVC.backend.upstream import UpstreamRvcBackend
from voice_changer.RVC.pipeline.Pipeline import Pipeline
from voice_changer.RVC.RVCr2 import RVCr2
from voice_changer.RVC.RVCSettings import RVCSettings
from voice_changer.VoiceChangerManager import VoiceChangerManagerSettings
from voice_changer.VoiceChangerV2 import VoiceChangerV2Settings


def request(key):
    lane, writer, lease = key
    return Request({"type": "http", "headers": Headers({
        "x-vcc-ipc": "1", "x-vcc-lane": str(lane), "x-vcc-writer": str(writer), "x-vcc-lease": lease
    }).raw})


class SharedLegacyTest(unittest.TestCase):
    def setUp(self):
        slot = RVCModelSlot(slotIndex=7, voiceChangerType="RVC", isONNX=False)
        backend = LegacyRvcBackend.__new__(LegacyRvcBackend)
        backend.settings = RVCSettings(gpu=0, f0Detector="rmvpe", tran=0)
        backend.config = RvcBackendConfig(None, slot, backend.settings)
        backend.pipeline = SimpleNamespace(
            index=None, big_npy=None, embedder=object(), inferencer=object(), pitchExtractor=object(), device="cuda:0")
        backend._ready = True
        backend.metrics = RollingInferenceMetrics()
        backend.audio_buffer, backend.feature_buffer, backend.pitchf_buffer = object(), object(), object()
        backend.prev_vol = 1
        model = RVCr2.__new__(RVCr2)
        model._lifecycle_lock = threading.RLock()
        model.settings = backend.settings
        model.params, model.slotInfo, model.voiceChangerType = None, slot, "RVC"
        model.backend, model.lastBackendError = backend, None
        model.inputSampleRate = model.outputSampleRate = 48000
        self.model = model
        device = SimpleNamespace(settings=SimpleNamespace(serverAudioStated=0), _active_streams=())
        self.parent = SimpleNamespace(
            voiceChanger=SimpleNamespace(voiceChanger=model, settings=VoiceChangerV2Settings()),
            voiceChangerModel=model, settings=VoiceChangerManagerSettings(7), serverDevice=device,
            params=None, _model_registration_lock=threading.RLock(), reset_audio_stream=Mock(),
            changeVoice=Mock(side_effect=lambda pcm: (pcm, None)))
        self.audio = MMVC_Rest_VoiceChanger(self.parent)
        self.snapshot = {"model": {"slot": 7, "device": "cuda:0", "ready": True, "backend": "legacy", "error": None}}
        self.enterContext(patch.dict(os.environ, VCC_SHARED_EXECUTION="threads"))
        self.pool = SharedLegacy(self.parent, self.audio, lambda manager: dict(self.snapshot))
        self.addCleanup(self.pool.executor.shutdown)
        self.enterContext(patch("torch.cuda.get_rng_state", return_value=b"test"))
        self.enterContext(patch("torch.cuda.set_rng_state"))
        self.enterContext(patch("torch.cuda.device_count", return_value=0))
        self.enterContext(patch("restapi.shared_legacy.MMVC_Rest_Fileuploader.get_info"))
        self.a, self.b = (0, 1, "a"*32), (1, 2, "b"*32)

    def open_pair(self):
        for key in (self.a, self.b):
            self.assertEqual(self.pool.control(key, True, []).status_code, 200)
        return self.pool.lanes[0], self.pool.lanes[1]

    def test_reconnect_releases_lane_and_shared_stages(self):
        for writer in range(1, 11):
            key = (0, writer, f"{writer:032x}")
            self.assertEqual(self.pool.control(key, True, []).status_code, 200)
            lane = weakref.ref(self.pool.lanes[0])
            stages = weakref.ref(self.pool.stages)
            self.assertEqual(self.pool.control(key, False, []).status_code, 200)
            # No pending work. A route or catalog back-reference must not keep
            # the stream and its locks alive until a later collection.
            self.assertIsNone(lane())
            self.assertIsNone(stages())

    def test_serial_fallback(self):
        source = self.model.backend.pipeline
        source.index, source.big_npy = Mock(), object()
        self.model.settings.indexRatio = .5
        with patch.dict(os.environ, VCC_SHARED_EXECUTION="serial"):
            pool = SharedLegacy(self.parent, self.audio, self.pool.status)
        self.addCleanup(pool.executor.shutdown)
        self.assertEqual(pool.control(self.a, True, []).status_code, 200)
        lane = pool.lanes[0]
        self.assertTrue(lane.serial_legacy)
        self.assertEqual(pool.snapshot(lane)["shared_execution"], "serial")
        self.assertEqual(pool.snapshot(lane)["shared_inference"], "serial")
        lane.update(request(self.a), b"key=indexRatio&val=0")
        lane.update(request(self.a), b"key=indexRatio&val=0.4")
        self.assertIs(lane.voiceChangerManager.voiceChangerModel.backend.pipeline.big_npy, source.big_npy)
        self.assertEqual(lane.voiceChangerManager.voiceChangerModel.settings.indexRatio, .4)
        source.index.reconstruct_n.assert_not_called()
        result = lane.reset_audio(request(self.a))
        self.assertEqual(lane.convert(bytes(48), result["stream_epoch"], 1, request(self.a))[0], bytes(48))
        pool.control(self.a, False, [])
        with patch("torch.random.fork_rng") as swap:
            self.assertEqual(lane.convert(bytes(48), result["stream_epoch"], 2, request(self.a)).status_code, 409)
            swap.assert_not_called()

    def test_overlapping_stages_preserve_torch_state_on_reset_and_failure(self):
        parent_state = torch.get_rng_state()
        a, b = self.open_pair()
        self.assertEqual(self.pool.snapshot(a)["shared_inference"], "staged")
        pa, pb = (lane.voiceChangerManager.voiceChangerModel.backend.pipeline for lane in (a, b))
        stages = self.pool.stages
        together = threading.Barrier(2, timeout=5)

        def pitch(_):
            self.assertTrue(stages.pitch.locked())
            together.wait()

        def features(_):
            self.assertTrue(stages.features.locked())
            together.wait()

        with patch.object(Pipeline, "extractPitch", pitch), patch.object(Pipeline, "extractFeatures", features):
            futures = [self.pool.executor.submit(call) for call in (pa.extractPitch, pb.extractFeatures)]
            for future in futures:
                future.result(timeout=8)

        def noise(_):
            return torch.rand(8)

        def failed(_):
            torch.rand(15)
            raise RuntimeError("synthetic failure")

        with patch.object(Pipeline, "infer", noise):
            draws = [self.pool.executor.submit(p.infer) for p in (pa, pb)]
            first, same = (f.result(timeout=8) for f in draws)
            self.assertTrue(torch.equal(first, same))
            with patch.object(Pipeline, "infer", failed), self.assertRaises(RuntimeError):
                pa.infer()
            second = pa.infer()
            self.assertFalse(torch.equal(first, second))
            a.reset_audio(request(self.a))
            self.assertTrue(torch.equal(first, pa.infer()))
            self.assertTrue(torch.equal(second, pb.infer()))
        self.assertTrue(torch.equal(parent_state, torch.get_rng_state()))

    def test_legacy_concurrent_index_enable_reconstructs_once_for_the_pool(self):
        source = self.model.backend.pipeline
        source.index = Mock(ntotal=7)
        source.index.reconstruct_n.return_value = np.zeros((7, 3), dtype=np.float32)
        lanes = self.open_pair()
        together = threading.Barrier(2, timeout=5)

        def enable(lane):
            together.wait()
            lane.update(request(lane.key), b"key=indexRatio&val=0.5")

        jobs = [self.pool.executor.submit(enable, lane) for lane in lanes]
        for job in jobs:
            job.result(timeout=8)
        stages = self.pool.stages
        for lane in lanes:
            backend = lane.voiceChangerManager.voiceChangerModel.backend
            self.assertEqual(backend.settings.indexRatio, .5)
            lane.update(request(lane.key), b"key=indexRatio&val=0")
            self.assertEqual(backend.settings.indexRatio, 0)
            lane.update(request(lane.key), b"key=indexRatio&val=0.4")
            self.assertIs(backend.pipeline.big_npy, source.index.reconstruct_n.return_value)
            self.assertIs(backend.pipeline.big_npy, stages.index_matrix)
            self.pool.control(lane.key, False, [])
        self.assertIsNone(source.big_npy)
        self.assertIsNone(stages.index_matrix)
        source.index.reconstruct_n.assert_called_once_with(0, 7)

    def test_official_index_toggle_never_calls_upstream_file_loader(self):
        self.model.settings.rvcBackend = self.snapshot["model"]["backend"] = "official"
        self.model.settings.indexRatio = .5
        parent = self.model.backend = UpstreamRvcBackend(self.model.backend.config)
        parent.device, parent._ready = torch.device("cuda:0"), True
        parent.engine = SimpleNamespace(
            device="cuda:0", if_f0=False, cache_pitch=torch.zeros(1), cache_pitchf=torch.zeros(1),
            index=Mock(), big_npy=object(), index_rate=.5, change_index_rate=Mock())
        self.addCleanup(setattr, parent, "engine", None)
        a, b = self.open_pair()
        for lane, ratio in ((a, .3), (b, .4)):
            engine = lane.voiceChangerManager.voiceChangerModel.backend.engine
            lane.update(request(lane.key), b"key=indexRatio&val=0")
            self.assertEqual(engine.index_rate, 0)
            lane.update(request(lane.key), f"key=indexRatio&val={ratio}".encode())
            self.assertEqual(engine.index_rate, ratio)
            self.assertIs(engine.index, parent.engine.index)
            self.assertIs(engine.big_npy, parent.engine.big_npy)
        parent.engine.change_index_rate.assert_not_called()
        parent.engine.index.reconstruct_n.assert_not_called()
        self.assertEqual(parent.engine.index_rate, .5)
        self.assertEqual(a.voiceChangerManager.voiceChangerModel.backend.engine.index_rate, .3)

    def test_official_private_clocks_and_history_shared_graph_owners(self):
        class Engine:
            device = "cuda:0"
            if_f0 = True
            tgt_sr = 48000
            infer_count = 90
            model, model_rmvpe, net_g = object(), object(), object()
            cache_pitch = torch.ones(1024, dtype=torch.long)
            cache_pitchf = torch.ones(1024)
            resample_kernel = {"old": object()}
            f0_up_key = 0

            def change_key(self, key):
                self.f0_up_key = key

            def infer(self, audio, block, skip, frames, method):
                self.cache_pitch.add_(1)
                self.cache_pitchf.fill_(self.f0_up_key)
                self.infer_count += 1
                return torch.full((frames * 480,), self.f0_up_key / 10)

        self.model.settings.rvcBackend = self.snapshot["model"]["backend"] = "official"
        parent = self.model.backend = UpstreamRvcBackend(self.model.backend.config)
        parent.device, parent.engine, parent._ready = torch.device("cuda:0"), Engine(), True
        self.addCleanup(setattr, parent, "engine", None)
        self.assertTrue(self.pool.available(self.snapshot))
        with patch.object(parent.engine, "model_rmvpe", None):
            self.assertFalse(self.pool.available(self.snapshot))
            with patch.object(parent.engine, "if_f0", False):
                self.assertTrue(self.pool.available(self.snapshot))
        a, b = self.open_pair()
        self.assertEqual(self.pool.snapshot(a)["shared_inference"], "serial")
        self.assertEqual(a.update(request(self.a), b"key=protect&val=0.3").status_code, 400)
        self.assertEqual(a.update(request(self.a), b"key=indexRatio&val=0.2").status_code, 400)
        for lane, shift in ((a, 2), (b, -3)):
            lane.update(request(lane.key), f"key=tran&val={shift}".encode())
            manager = lane.voiceChangerManager
            child = manager.voiceChangerModel.backend
            for name in ("model", "model_rmvpe", "net_g"):
                self.assertIs(getattr(child.engine, name), getattr(parent.engine, name))
            self.assertFalse(child.engine.resample_kernel)
            self.assertEqual(child.engine.infer_count, 0)
            child.device = torch.device("cpu")
            manager.changeVoice = manager.voiceChanger.on_request
            manager.reset_audio_stream = lambda *, strict, voice=manager.voiceChanger: voice.reset_stream()
            lane.reset_audio(request(lane.key))

        # The input clocks can progress concurrently before the GPU gate.
        together = threading.Barrier(2, timeout=5)
        push = OfficialInputStream.push

        def overlap(stream, *args):
            together.wait()
            return push(stream, *args)

        with patch.object(OfficialInputStream, "push", overlap):
            calls = [self.pool.executor.submit(lane.convert, bytes(n * 2), lane.stream_epoch, 1,
                                               request(lane.key)) for lane, n in ((a, 9600), (b, 8000))]
            outputs = [np.frombuffer(f.result(timeout=30)[0], dtype="<i2") for f in calls]
        self.assertEqual([len(x) for x in outputs], [9600, 8000])
        self.assertGreater(outputs[0][-1], 0)
        self.assertLess(outputs[1][-1], 0)
        left, right = (lane.voiceChangerManager.voiceChangerModel.backend for lane in (a, b))
        a.reset_audio(request(self.a))
        self.assertEqual([s._input_stream.source_samples_total for s in (left, right, parent)], [0, 8000, 0])
        self.assertEqual([s.engine.cache_pitchf[0].item() for s in (left, right, parent)], [0, -3, 1])
        self.assertEqual([s.engine.infer_count for s in (left, right, parent)], [1, 1, 90])
        self.assertEqual([s.metrics.success_count for s in (left, right, parent)], [1, 1, 0])
        with patch("voice_changer.RVC.backend.upstream.load_upstream_module") as upstream:
            self.pool.control(self.a, False, [])
            upstream.assert_not_called()
        self.assertIsNone(left.engine)
        self.assertIs(right.engine.model, parent.engine.model)

    def test_five_streams_share_modules_only(self):
        for i in range(5):
            key = (i, i + 1, f"{i + 1:032x}")
            self.assertEqual(identity(request(key).headers), key)
            self.assertEqual(self.pool.control(key, True, ["7"]).status_code, 200)
        sources = [lane.voiceChangerManager for lane in self.pool.lanes.values()]
        self.assertEqual(len({id(m.voiceChanger.settings.performance) for m in sources}), 5)
        self.assertEqual(len({m.voiceChangerModel.backend.metrics.epoch for m in sources}), 5)
        for child in sources:
            self.assertIs(child.voiceChangerModel, child.voiceChanger.voiceChanger)
            stream = child.voiceChangerModel.backend
            self.assertIsNot(stream.pipeline, self.model.backend.pipeline)
            for name in ("embedder", "pitchExtractor", "inferencer"):
                self.assertIs(getattr(stream.pipeline, name), getattr(self.model.backend.pipeline, name))
            for name in ("audio_buffer", "pitchf_buffer", "feature_buffer"):
                self.assertIsNone(getattr(stream, name))
            self.assertIs(stream.settings, stream.config.settings)
            self.assertIsNot(stream.settings, self.model.settings)
        self.assertIsNone(identity(request((5, 6, "a"*32)).headers))
        self.assertIsNone(identity(request((1, 0, "a"*32)).headers))
        self.assertIsNone(identity(request((0, 9, "a")).headers))
        for key in [s.key for s in self.pool.lanes.values()]:
            self.pool.control(key, False, [])
        self.assertIsNotNone(self.model.backend.pipeline)
        self.assertFalse(self.audio.shared_active)

    def test_only_compatible_loaded_slot_and_device(self):
        self.assertTrue(self.pool.available(self.snapshot))
        self.assertEqual(self.pool.control(self.a, True, ["8"]).status_code, 409)
        for obj, key, value in (
            (self.parent, "voiceChangerModel", None), (self.model.slotInfo, "slotIndex", 9),
            (self.model.slotInfo, "isONNX", True), (self.model.settings, "gpu", 1),
            (self.model.backend, "_ready", False), (self.model.backend.pipeline, "device", "cuda:1"),
            (self.model.settings, "indexRatio", .3), (self.model.settings, "f0Detector", "dio"),
            (self.parent.settings, "passThrough", True), (self.parent.voiceChanger.settings, "recordIO", 1),
            (self.parent.serverDevice.settings, "serverAudioStated", 1),
        ):
            with patch.object(obj, key, value):
                self.assertFalse(self.pool.available(self.snapshot), key)
        for update in ({"ready": False}, {"backend": "official"}, {"device": "cpu"}):
            with patch.dict(self.snapshot["model"], update):
                self.assertFalse(self.pool.available(self.snapshot))

    def test_reordering_settings_and_return_to_legacy(self):
        self.pool.control(self.b, True, [])
        self.pool.control(self.a, True, [])
        a, b = self.pool.lanes[0], self.pool.lanes[1]
        self.assertFalse(self.audio.admit_writer(None))
        self.assertEqual(a.reset_audio(request(self.b)).status_code, 409)
        for value in [b"gpu&val=0", b"tran&val=-100", b"indexRatio&val=0.2", b"protect&val=0.3",
                      b"serverAudioStated&val=1", b"passThrough&val=1", b"indexRatio&val=nan"]:
            self.assertEqual(a.update(request(self.a), b"key=" + value).status_code, 400)
        a.update(request(self.a), b"key=tran&val=3")
        self.assertEqual(a.voiceChangerManager.voiceChangerModel.settings.tran, 3)
        self.assertEqual(b.voiceChangerManager.voiceChangerModel.settings.tran, 0)
        self.assertEqual(self.model.settings.tran, 0)
        self.pool.control(self.a, False, [])
        self.assertFalse(a.admit_writer(request(self.a)))
        self.assertEqual(self.pool.control(self.a, True, []).status_code, 409)
        self.assertTrue(self.audio.shared_active)
        replacement = (0, 3, "c"*32)
        self.pool.control(replacement, True, [])
        self.pool.control(self.a, False, [])
        self.assertEqual(self.pool.lanes[0].key, replacement)
        self.pool.control(replacement, False, [])
        self.pool.control(self.b, False, [])
        self.assertFalse(self.audio.admit_writer(request(self.a)))
        self.assertTrue(self.audio.admit_writer(None))
        self.audio.convert(bytes(256), None, None, None)
        self.parent.reset_audio_stream.assert_called_once_with(strict=True)
        self.parent.changeVoice.assert_called_once()

    def test_close_can_overtake_open(self):
        self.pool.control(self.a, False, [])
        self.assertEqual(self.pool.control(self.a, True, []).status_code, 409)
        self.assertFalse(self.pool.lanes)
