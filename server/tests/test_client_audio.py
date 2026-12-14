import base64
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from restapi.MMVC_Rest_VoiceChanger import MMVC_Rest_VoiceChanger, VoiceModel
from voice_changer.Local.ServerDevice import ServerDevice
from voice_changer.VoiceChangerV2 import VoiceChangerV2
from voice_changer.RVC.RVCr2 import RVCr2
from voice_changer.RVC.backend.legacy import LegacyRvcBackend
from voice_changer.VoiceChangerManager import VoiceChangerManager, VoiceChangerManagerSettings, AudioStreamBusyError


class AudioEpochTest(unittest.TestCase):
    def setUp(self):
        self.manager = SimpleNamespace(serverDevice=SimpleNamespace(
            settings=SimpleNamespace(serverAudioStated=0), _active_streams=()),
            reset_audio_stream=Mock(), changeVoice=Mock(side_effect=lambda samples: (samples, [])))
        self.api = MMVC_Rest_VoiceChanger(self.manager)
        self.pcm = base64.b64encode(np.arange(128, dtype='<i2').tobytes()).decode('ascii')

    def frame(self, epoch=None, sequence=None, buffer=None):
        return VoiceModel(timestamp=7, buffer=self.pcm if buffer is None else buffer,
            stream_epoch=epoch, sequence=sequence)

    def test_reset_and_sequence_reject_old_frames_without_inference(self):
        old_epoch = self.api.stream_epoch
        epoch = self.api.reset_audio()['stream_epoch']
        self.assertNotEqual(epoch, old_epoch)
        self.assertEqual(self.api.test(self.frame(old_epoch, 0)).status_code, 409)
        self.manager.changeVoice.assert_not_called()
        result = self.api.test(self.frame(epoch, 0))
        data = json.loads(result.body)
        self.assertEqual(data['stream_epoch'], epoch)
        self.assertEqual(data['sequence'], 0)
        self.assertEqual(data['changedVoiceBase64'], self.pcm)
        self.assertEqual(self.api.test(self.frame(epoch, 0)).status_code, 409)
        self.assertEqual(self.manager.changeVoice.call_count, 1)

    def test_invalid_audio_and_engine_sentinel_are_errors_without_poisoning_lock(self):
        self.assertEqual(self.api.test(self.frame(buffer='bad!')).status_code, 400)
        self.assertEqual(self.api.test(self.frame()).status_code, 200)
        self.manager.changeVoice.return_value = (np.zeros(1, dtype=np.int16), [])
        self.manager.changeVoice.side_effect = None
        result = self.api.test(self.frame())
        self.assertEqual(json.loads(result.body)['error']['code'], 'model_unavailable')
        self.manager.changeVoice.side_effect = RuntimeError('owned fixture')
        self.assertEqual(self.api.test(self.frame()).status_code, 500)
        self.assertTrue(self.api.tlock.acquire(blocking=False))
        self.api.tlock.release()

    def test_socket_and_legacy_cannot_mix_histories(self):
        samples = np.arange(128, dtype="<i2")
        self.api.socket_audio("one", samples)
        with self.assertRaises(AudioStreamBusyError):
            self.api.socket_audio("two", samples)
        self.assertEqual(self.api.test(self.frame()).status_code, 409)
        self.assertEqual(self.api.reset_audio().status_code, 409)
        self.api.legacy_until = 0
        self.assertEqual(self.api.test(self.frame()).status_code, 200)
        self.assertEqual(self.manager.reset_audio_stream.call_count, 2)
        with self.assertRaises(AudioStreamBusyError):
            self.api.socket_audio("one", samples)

    def test_new_lease_requires_its_own_epoch(self):
        one = SimpleNamespace(headers={"x-vcc-lease": "one"})
        two = SimpleNamespace(headers={"x-vcc-lease": "two"})
        epoch = self.api.reset_audio(one)["stream_epoch"]
        self.assertEqual(self.api.test(self.frame(epoch, 1), two).status_code, 409)
        self.assertEqual(self.api.test(self.frame(epoch, 1), one).status_code, 200)
        self.assertEqual(self.api.test(self.frame(), two).status_code, 409)
        self.assertEqual(self.api.test(self.frame()).status_code, 200)
        self.assertEqual(self.manager.reset_audio_stream.call_count, 2)
        self.assertEqual(self.api.test(self.frame(epoch, 2), one).status_code, 409)

    def test_late_socket_cannot_steal_new_lease_or_clear_history(self):
        owner = SimpleNamespace(headers={"x-vcc-lease": "current", "x-vcc-ipc": "1", "x-vcc-writer": "2"})
        epoch = self.api.reset_audio(owner)["stream_epoch"]
        with self.assertRaises(AudioStreamBusyError):
            self.api.socket_audio("expired", np.zeros(128, dtype="<i2"), 1)
        self.assertEqual(self.api.test(self.frame(epoch, 1), owner).status_code, 200)
        self.manager.reset_audio_stream.assert_called_once()

    def test_legacy_epoch_and_unversioned_writes_do_not_mix(self):
        epoch = self.api.reset_audio()["stream_epoch"]
        self.assertEqual(self.api.test(self.frame(epoch, 1)).status_code, 200)
        self.assertEqual(self.api.test(self.frame()).status_code, 409)
        self.assertEqual(self.api.test(self.frame(epoch, 2)).status_code, 200)
        self.api.legacy_until = 0
        self.assertEqual(self.api.test(self.frame()).status_code, 200)
        self.assertEqual(self.api.test(self.frame(epoch, 3)).status_code, 409)

    def test_server_device_owns_its_stream_and_cannot_be_reset_by_client(self):
        self.manager.serverDevice.settings.serverAudioStated = 1
        self.assertEqual(self.api.reset_audio().status_code, 409)
        self.assertEqual(self.api.test(self.frame(self.api.stream_epoch, 0)).status_code, 409)
        self.assertEqual(self.api.test(self.frame()).status_code, 409)
        self.manager.reset_audio_stream.assert_not_called()
        self.manager.changeVoice.assert_not_called()

    def test_reset_waits_for_inflight_frame_and_clears_after_it(self):
        entered, release = threading.Event(), threading.Event()
        def convert(samples):
            entered.set()
            self.assertTrue(release.wait(2))
            return samples, []
        self.manager.changeVoice.side_effect = convert
        with ThreadPoolExecutor(max_workers=2) as pool:
            frame = pool.submit(self.api.test, self.frame(self.api.stream_epoch, 0))
            self.assertTrue(entered.wait(2))
            reset = pool.submit(self.api.reset_audio)
            self.assertFalse(reset.done())
            release.set()
            self.assertEqual(frame.result(timeout=2).status_code, 200)
            self.assertIn('stream_epoch', reset.result(timeout=2))
        self.manager.reset_audio_stream.assert_called_once()


class ServerQueueTest(unittest.TestCase):
    def setUp(self):
        self.callbacks = SimpleNamespace(reset_audio_stream=Mock())
        self.device = ServerDevice(self.callbacks)

    def test_queues_are_bounded_and_play_the_latest_block(self):
        for value in range(100):
            self.device._queue_latest(self.device.outQueue, np.full(128, value, dtype=np.int16))
        self.assertLessEqual(self.device.outQueue.qsize(), 2)
        self.assertEqual(self.device._queue_drop_count, 98)
        output = np.ones((128, 2), dtype=np.float32)
        self.device.audioOutput_callback(output, 128, None, None)
        np.testing.assert_array_equal(output, np.full((128, 2), 99 / 32768, dtype=np.float32))
        self.device.audioOutput_callback(output, 128, None, None)
        self.assertFalse(np.any(output))

    def test_restart_clears_both_outputs_and_resets_model_history(self):
        self.device._queue_latest(self.device.outQueue, np.ones(128))
        self.device._queue_latest(self.device.monQueue, np.ones(128))
        self.device._prepare_streams()
        self.assertTrue(self.device.outQueue.empty())
        self.assertTrue(self.device.monQueue.empty())
        self.callbacks.reset_audio_stream.assert_called_once()

    def test_reset_discards_host_and_legacy_model_context(self):
        backend = LegacyRvcBackend.__new__(LegacyRvcBackend)
        backend.audio_buffer = backend.pitchf_buffer = backend.feature_buffer = np.ones(128)
        backend.prev_vol = 1
        model = RVCr2.__new__(RVCr2)
        model._lifecycle_lock = threading.RLock()
        model._stream_generation = 0
        model.backend = backend
        host = VoiceChangerV2.__new__(VoiceChangerV2)
        host._processing_lock = threading.RLock()
        host.voiceChanger = model
        host.sola_buffer = host.np_prev_audio1 = np.ones(128)
        host.reset_stream()
        self.assertIsNone(backend.audio_buffer)
        self.assertIsNone(backend.pitchf_buffer)
        self.assertIsNone(backend.feature_buffer)
        self.assertFalse(hasattr(host, 'sola_buffer'))
        self.assertFalse(hasattr(host, 'np_prev_audio1'))
        self.assertEqual(model._stream_generation, 1)

    def test_device_owner_remains_held_until_every_stream_context_exits(self):
        for method, arguments in [
            ('runNoMonitorSeparate', (128, 1, 2, None, None)),
            ('runWithMonitorStandard', (128, 1, 2, 2, None, None, None)),
            ('runWithMonitorAllSeparate', (128, 1, 2, 2, None, None, None)),
        ]:
            with self.subTest(method=method):
                device = ServerDevice(self.callbacks)
                device.settings.serverAudioStated = 1
                manager = SimpleNamespace(serverDevice=device, reset_audio_stream=Mock(), changeVoice=Mock())
                api = MMVC_Rest_VoiceChanger(manager)
                test = self
                class Stream:
                    active = False
                    def __enter__(self):
                        self.active = True
                        return self
                    def __exit__(self, *error):
                        self.active = False
                        test.assertTrue(device._device_owns_audio)
                        test.assertEqual(api.reset_audio().status_code, 409)
                def setting_changed():
                    device.settings.serverAudioStated = 0
                    return True
                device.checkSettingChanged = setting_changed
                with patch('voice_changer.Local.ServerDevice.sd.InputStream', side_effect=lambda **kwargs: Stream()), \
                     patch('voice_changer.Local.ServerDevice.sd.OutputStream', side_effect=lambda **kwargs: Stream()), \
                     patch('voice_changer.Local.ServerDevice.sd.Stream', side_effect=lambda **kwargs: Stream()):
                    getattr(device, method)(*arguments)
                self.assertFalse(device._device_owns_audio)
                self.assertIn('stream_epoch', api.reset_audio())

    def test_inactive_server_stream_exits_without_automatically_reopening_devices(self):
        device = self.device
        device.settings.serverAudioStated = 1
        self.callbacks.get_processing_sampling_rate = Mock(return_value=device.currentModelSamplingRate)
        device.currentInputChunkNum = device.settings.serverReadChunkSize
        device.currentAudioSampleRate = device.settings.serverAudioSampleRate
        input_stream = Mock(active=True)
        output_stream = Mock(active=False)

        with patch('voice_changer.Local.ServerDevice.sd.InputStream', return_value=nullcontext(input_stream)), \
             patch('voice_changer.Local.ServerDevice.sd.OutputStream', return_value=nullcontext(output_stream)):
            with self.assertRaisesRegex(RuntimeError, 'stopped unexpectedly'):
                device.runNoMonitorSeparate(128, 1, 2, None, None)
        self.assertEqual(device.settings.serverAudioStated, 0)
        self.assertFalse(device._device_owns_audio)
        self.assertEqual(device._active_streams, ())

    def test_older_hosts_keep_server_device_preparation_without_claiming_epoch_support(self):
        manager = VoiceChangerManager.__new__(VoiceChangerManager)
        for host in [SimpleNamespace(), SimpleNamespace(voiceChanger=SimpleNamespace(), reset_stream=Mock())]:
            manager.voiceChanger = host
            manager.reset_audio_stream()
            with self.assertRaises(ValueError):
                manager.reset_audio_stream(strict=True)
            device = ServerDevice(manager)
            device._prepare_streams()
            device._deactivate_streams()

    def test_manager_keeps_socketio_and_http_clients_out_of_server_owned_audio(self):
        manager = VoiceChangerManager.__new__(VoiceChangerManager)
        manager.serverDevice = SimpleNamespace(settings=SimpleNamespace(serverAudioStated=1), _active_streams=())
        manager.settings = VoiceChangerManagerSettings(passThrough=True)
        samples = np.zeros(128, dtype=np.int16)
        with self.assertRaises(AudioStreamBusyError):
            manager.changeVoice(samples)
        self.assertIs(manager.on_request(samples)[0], samples)


class ServerDeviceStartTest(unittest.TestCase):
    def setUp(self):
        self.callbacks = Mock()
        self.callbacks.get_processing_sampling_rate.return_value = 48000
        self.device = ServerDevice(self.callbacks)
        self.device.settings.serverInputDeviceId = 11
        self.device.settings.serverOutputDeviceId = 12
        self.device.settings.serverMonitorDeviceId = 13
        self.device.settings.exclusiveMode = True
        self.audio = self.enterContext(patch('voice_changer.Local.ServerDevice.sd'))
        self.probe = self.enterContext(patch('voice_changer.Local.ServerDevice.checkSamplingRate', return_value=True))
        self.enumerate = self.enterContext(patch('voice_changer.Local.ServerDevice.list_audio_device'))
        self.enumerate.return_value = self.endpoints()

    @staticmethod
    def endpoints():
        def endpoint(index, name):
            return SimpleNamespace(index=index, name=name, hostAPI='Windows WASAPI',
                                   maxInputChannels=1, maxOutputChannels=2)
        return [endpoint(11, 'Mic')], [endpoint(12, 'Output'), endpoint(13, 'Monitor')]

    def assert_closed(self):
        self.audio.InputStream.assert_not_called()
        self.audio.OutputStream.assert_not_called()
        self.audio.Stream.assert_not_called()
        self.assertEqual(self.device.settings.serverAudioStated, 0)
        self.assertFalse(self.device.runtime_info()['ownsAudio'])
        self.assertFalse(self.device.runtime_info()['active'])

    def test_missing_or_reassigned_endpoint_after_reinitialization_never_probed(self):
        for group, index in [(0, 0), (1, 0), (1, 1)]:
            for change in ('missing', 'name', 'hostAPI'):
                with self.subTest(group=group, index=index, change=change):
                    self.enumerate.return_value = self.endpoints()
                    self.device.get_info()
                    self.assertEqual(self.device.update_settings('serverAudioStated', '1')['serverAudioStated'], 1)
                    def replace():
                        devices = self.enumerate.return_value[group]
                        if change == 'missing':
                            devices.pop(index)
                        else:
                            setattr(devices[index], change, 'Replacement')
                    self.audio._initialize.side_effect = replace
                    self.device._start_once()
                    self.probe.assert_not_called()
                    self.assert_closed()
                    runtime = self.device.runtime_info()
                    self.assertEqual(runtime['state'], 'error')
                    self.assertIn('selected server audio device', runtime['lastLoopError'])

    def test_stop_while_first_rate_probe_is_blocked_retains_ownership_until_return(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(*args):
            entered.set()
            self.assertTrue(release.wait(3))
            return True
        self.probe.side_effect = blocked
        self.device.update_settings('serverAudioStated', 1)
        with ThreadPoolExecutor(max_workers=1) as pool:
            opening = pool.submit(self.device._start_once)
            try:
                self.assertTrue(entered.wait(2))
                status = self.device.update_settings('serverAudioStated', '0')['serverDeviceRuntimeInfo']
                self.assertEqual(status['state'], 'stopping')
                self.assertTrue(status['ownsAudio'])
                self.assertFalse(status['active'])
                self.assertEqual(self.device.update_settings('serverAudioStated', 1)['serverAudioStated'], 0)
            finally:
                release.set()
            opening.result(timeout=2)
        self.probe.assert_called_once_with(11, 44100, 'input')
        self.callbacks.setInputSamplingRate.assert_not_called()
        self.callbacks.reset_audio_stream.assert_not_called()
        self.assertEqual(self.device.runtime_info()['state'], 'stopped')
        self.assert_closed()

    def test_same_endpoints_start_and_stop_with_and_without_monitor(self):
        for monitor, api in [(-1, 'MME'), (13, 'MME'), (13, 'Windows WASAPI')]:
            with self.subTest(monitor=monitor, api=api):
                self.enumerate.return_value = self.endpoints()
                self.enumerate.return_value[1][1].hostAPI = api
                self.device.update_settings('serverMonitorDeviceId', monitor)
                self.device.update_settings('serverAudioStated', 1)
                active = []
                def stop():
                    active.append(self.device.runtime_info())
                    self.device.update_settings('serverAudioStated', 0)
                    return True
                self.device.checkSettingChanged = stop
                self.device._start_once()
                self.assertEqual(len(active), 1)
                self.assertTrue(active[0]['active'] and active[0]['ownsAudio'])
                self.assertEqual(self.device.runtime_info()['state'], 'stopped')
                self.assertFalse(self.device.runtime_info()['ownsAudio'])
                if monitor == 13 and api == 'Windows WASAPI':
                    self.assertEqual(self.audio.Stream.call_args.kwargs['device'], (11, 13))
                else:
                    self.assertEqual(self.audio.InputStream.call_args.kwargs['device'], 11)
                    outputs = [call.kwargs['device'] for call in self.audio.OutputStream.call_args_list]
                    self.assertEqual(outputs, [12] if monitor == -1 else [12, 13])
                self.audio.reset_mock()

    def test_stop_during_last_stream_open_never_activates_the_streams(self):
        self.device.update_settings('serverAudioStated', 1)
        def stop():
            self.device.update_settings('serverAudioStated', 0)
            return Mock(active=True)
        self.audio.OutputStream.return_value.__enter__.side_effect = stop
        self.device._start_once()
        self.audio.OutputStream.return_value.__exit__.assert_called_once()
        self.audio.Stream.return_value.__exit__.assert_called_once()
        runtime = self.device.runtime_info()
        self.assertEqual(runtime['epoch'], 0)
        self.assertEqual(runtime['state'], 'stopped')
        self.assertFalse(runtime['active'] or runtime['ownsAudio'])

    def test_switch_to_client_after_failed_start_reopens_client_access(self):
        from restapi.device_guard import client_device_access
        self.device.update_settings("enableServerAudio", 1)
        self.device.update_settings("serverAudioStated", 1)
        self.probe.side_effect = RuntimeError("unsupported rate")
        self.device._start_once()
        self.assert_closed()
        from threading import RLock
        manager = Mock(serverDevice=self.device, _model_registration_lock=RLock())
        request = Mock(headers={"x-vcc-client-only": "1"})
        with client_device_access(manager, request) as allowed:
            self.assertFalse(allowed)
        self.device.update_settings("enableServerAudio", 0)
        self.assertEqual(self.device.runtime_info()["state"], "stopped")
        self.assertEqual(self.device.runtime_info()["lastLoopError"], "unsupported rate")
        with client_device_access(manager, request) as allowed:
            self.assertTrue(allowed)

    def test_failed_rate_probe_releases_ownership_and_clears_request(self):
        self.device.update_settings('serverAudioStated', 1)
        self.probe.side_effect = RuntimeError("test failure")
        self.device._start_once()
        self.assert_closed()
        self.assertEqual(self.device.runtime_info()['lastLoopError'], 'test failure')
        self.assertEqual(self.device.runtime_info()['state'], 'error')


if __name__ == '__main__':
    unittest.main()
