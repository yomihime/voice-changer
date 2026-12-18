"""Launcher tests use synthetic HTTP endpoints and fake processes only."""

from __future__ import annotations

import http.server
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from scripts.server_gui import runtime


def server_info(ready=False):
    return {"status": "OK", "python": "3.12 fixture", "modelSlots": [], "sampleModels": [], "gpus": [],
            "voiceChangerParams": {"model_dir": "models", "sample_mode": "production", "allow_downloads": False},
            "serverAudioStated": 0, "pipelineInfo": {"ready": ready}}


class Endpoint:
    def __init__(self, payload, status=200):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class SettingsTests(unittest.TestCase):
    def test_runtime_preferences_preserve_stage_and_device_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / ".runtime/server-gui/settings.json"
            installed = {"torch", "ort"}
            self.assertEqual(runtime.runtime_permissions(root, installed), installed)
            self.assertFalse(path.exists())
            path.parent.mkdir(parents=True)
            original = {"accent": 3, "hybridPolicy": {"policy": "111", "graph": False, "runtimes": "torch,ov"}}
            path.write_text(json.dumps(original))
            self.assertEqual(runtime.runtime_permissions(root, installed), {"torch"})
            runtime.runtime_permissions(root, installed, {"ort"})
            original["hybridPolicy"]["runtimes"] = "ort,ov"
            self.assertEqual(json.loads(path.read_bytes()), original)
            for invalid in (set(), {"ov"}):
                with self.assertRaises(ValueError):
                    runtime.runtime_permissions(root, installed, invalid)
            self.assertEqual(json.loads(path.read_bytes()), original)

    def test_pitch_batch_is_opt_in_and_respects_device_limits(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / ".runtime/server-gui/settings.json"
            self.assertEqual(runtime.pitch_batch_preference(root), (True, False))
            self.assertFalse(path.exists())
            self.assertEqual(runtime.pitch_batch_preference(root, True), (True, True))
            saved = json.loads(path.read_bytes())
            self.assertTrue(saved["hybridPolicy"]["pitchBatch"])
            saved["accent"] = 3
            for override in (dict(graph=False), dict(runtimes="ov"), dict(policy="313")):
                copy = dict(saved, hybridPolicy={**saved["hybridPolicy"], **override})
                path.write_text(json.dumps(copy))
                self.assertEqual(runtime.pitch_batch_preference(root), (False, False))
                with self.assertRaises(ValueError):
                    runtime.pitch_batch_preference(root, True)
                self.assertEqual(json.loads(path.read_bytes()), copy)
            path.write_text(json.dumps(saved))
            self.assertEqual(runtime.pitch_batch_preference(root, False), (True, False))
            del saved["hybridPolicy"]["pitchBatch"]
            self.assertEqual(json.loads(path.read_bytes()), saved)

    def test_lan_snapshot_has_only_public_fields(self):
        data = dict(ip="10.11.12.13", port=19888, server_device=True, paired=False,
                    pairing_code="do-not-retain", certificate_path="server.cer", certificate_sha256="ab" * 32)
        snapshot = dict(service_id="voice-changer-host", api_version=1, instance_id="our-instance",
                        worker={"state": "ready"}, model={"ready": False}, lan=data)
        with patch.object(runtime.http.client, "HTTPConnection") as connection:
            reply = connection.return_value.getresponse.return_value
            reply.status = 200
            reply.read.return_value = json.dumps(snapshot).encode()
            state = runtime._probe_host(19888, 1.0)
        self.assertEqual(state.lan.url, "https://10.11.12.13:19888")
        self.assertEqual(state.lan.certificate_path, "server.cer")
        self.assertEqual(state.lan.certificate_sha256, "ab" * 32)
        self.assertTrue(state.lan.server_device)
        self.assertFalse(state.lan.paired)
        self.assertNotIn("do-not-retain", repr(state))
        self.assertEqual(runtime.LanStatus.parse(dict(data, certificate_path="server.key")).certificate_path, "")
        for bad in (None, [], {}, dict(data, port=True), dict(data, ip="8.8.8.8"), dict(data, ip="localhost")):
            self.assertIsNone(runtime.LanStatus.parse(bad))

    def test_launcher_translations_cover_sources_and_keep_placeholders(self):
        import ast
        import re
        from string import Formatter
        from scripts.server_gui.i18n import LANGUAGES, MESSAGES

        def fields(text):
            return sorted(name for _, name, _, _ in Formatter().parse(text) if name is not None)

        for key, translations in MESSAGES.items():
            self.assertEqual(len(translations), len(LANGUAGES) - 1)
            for text in translations:
                self.assertTrue(text.strip(), key)
                self.assertEqual(fields(key), fields(text), key)

        for module in ("app", "view", "diagnostics", "runtime"):
            path = Path(runtime.__file__).with_name(module + ".py")
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search("[一-龥]", node.value):
                    self.assertIn(node.value, MESSAGES, f"{path.name} line {node.lineno}")

    def test_system_language_preserves_manual_override(self):
        from scripts.server_gui.i18n import SYSTEM_LANGUAGE, display_language
        self.assertEqual(runtime.Settings().language, SYSTEM_LANGUAGE)
        for tag, expected in (("zh-Hant-TW", 0), ("zh_CN", 0), ("ja-JP", 1),
                              ("en-GB", 2), ("fr-FR", 1), ("", 1)):
            self.assertEqual(display_language(SYSTEM_LANGUAGE, tag), expected)
            for choice in range(3):
                self.assertEqual(display_language(choice, tag), choice)

    def test_language_roundtrip_and_invalid_legacy_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for index in (0, 1, 2, 3):
                settings = runtime.Settings(port=19001, open_native=True, theme=2, language=index)
                runtime.save_settings(root, settings)
                self.assertEqual(runtime.read_settings(root), settings)
            path = root / ".runtime/server-gui/settings.json"
            for invalid in (None, True, "en", -1, 4, 1.5):
                data = {"port": 19001, "theme": 2}
                if invalid is not None:
                    data["language"] = invalid
                path.write_text(json.dumps(data), encoding="utf-8-sig")
                self.assertEqual(runtime.read_settings(root), runtime.Settings(port=19001, theme=2))

    def test_qt_preserves_native_server_close_preference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / ".runtime/server-gui/settings.json"
            path.parent.mkdir(parents=True)
            path.write_text('{"nativeTray":false,"nativeCloseAction":"ask","skipDownloads":false,'
                            '"hybridPolicy":{"policy":"111","graph":false}}', encoding="utf-8-sig")
            runtime.save_settings(root, runtime.Settings(language=2))
            saved = json.loads(path.read_bytes())
            self.assertIs(saved["nativeTray"], False)
            self.assertEqual(saved["nativeCloseAction"], "ask")
            self.assertEqual(saved["hybridPolicy"], {"policy": "111", "graph": False})
            self.assertIs(saved["skipDownloads"], True)
            self.assertEqual(saved["language"], 2)

    def test_settings_roundtrip_and_old_bom(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = runtime.Settings(19000, True, True, False, theme=2)
            runtime.save_settings(root, settings)
            self.assertEqual(runtime.read_settings(root), settings)
            path = root / ".runtime/server-gui/settings.json"
            contents = path.read_text()
            path.write_text(contents.replace('"skipDownloads": true', '"skipDownloads": false'))
            self.assertTrue(runtime.read_settings(root).skip_downloads)
            self.assertIn('"bindLan": true', contents)
            path.write_text(contents, encoding="utf-8-sig")
            self.assertEqual(runtime.read_settings(root), settings)

    def test_native_launch_preference_migrates_without_enabling_two_clients(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            native = runtime.Settings(open_native=True)
            runtime.save_settings(root, native)
            self.assertEqual(runtime.read_settings(root), native)
            file = root / ".runtime/server-gui/settings.json"
            file.write_text('{"openClient":true}')
            self.assertEqual(runtime.read_settings(root), runtime.Settings(open_client=True))
            file.write_text('{"openNative":true,"openClient":true}')
            self.assertEqual(runtime.read_settings(root), native)
            file.write_text('{"openNative":true,"bindLan":true}')
            self.assertFalse(runtime.read_settings(root).open_native)

    def test_partial_invalid_preferences_keep_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(runtime.read_settings(root), runtime.Settings())
            runtime.save_settings(root, runtime.Settings())
            path = root / ".runtime/server-gui/settings.json"
            for body in ("not JSON", "[]", '{"port": 0, "bindLan": "false"}', '{"port": true}'):
                path.write_text(body)
                self.assertEqual(runtime.read_settings(root), runtime.Settings())

    def test_invalid_port_rejected(self):
        for port in (0, 65536, True, "18888"):
            with self.assertRaises(ValueError):
                runtime.Settings(port=port)


class EndpointTests(unittest.TestCase):
    def test_audio_snapshots_ignore_invalid_and_stale_samples(self):
        session = {"busy": True, "transport": "pcm-v1", "metrics": {
            "server_processing_ms": 45.2, "audio_roundtrip_ms": 50.1, "server_rtf": .23, "link_rtf": .25,
            "worker_queue_ms": 0, "host_queue_ms": -1, "playback_queue_ms": 60, "monitor_queue_ms": None,
            "blocks": 32, "input_dropped": 0}}
        payload = {"service_id": "voice-changer-host", "api_version": 1, "instance_id": "fixture",
                   "worker": {"state": "ready"}, "model": {"ready": True}, "audio_session": session}

        def probe():
            with Endpoint(payload) as endpoint:
                return runtime.probe_endpoint(endpoint.port, host_first=True).audio

        self.assertEqual(probe(), runtime.AudioSnapshot(
            busy=True, transport="pcm-v1", blocks=32, input_dropped=0, server_processing_ms=45.2,
            audio_roundtrip_ms=50.1, server_rtf=.23, link_rtf=.25, worker_queue_ms=0, playback_queue_ms=60))
        payload["worker"]["telemetry_fresh"] = False
        self.assertEqual(probe(), runtime.AudioSnapshot())
        payload["worker"] = {"state": "ready", "error": "telemetry_unavailable"}
        self.assertEqual(probe(), runtime.AudioSnapshot())
        payload["worker"] = {"state": "ready"}
        session["busy"] = False
        self.assertEqual(probe(), runtime.AudioSnapshot(busy=False))
        session.update(busy=True, transport="unexpected", metrics={
            "blocks": 1.25, "input_dropped": True, "link_rtf": "error", "server_rtf": float("nan"),
            "audio_roundtrip_ms": float("inf")})
        self.assertEqual(probe(), runtime.AudioSnapshot(busy=True))
        payload["worker"] = {"state": "failed"}
        self.assertEqual(probe(), runtime.AudioSnapshot())

    def test_host_snapshot_and_direct_server_fallback(self):
        payload = {"service_id": "voice-changer-host", "api_version": 1, "instance_id": "fixture",
                   "worker": {"state": "ready"}, "model": {"ready": True, "slot": 10, "device": "cuda:0"}}
        with Endpoint(payload) as endpoint:
            state = runtime.probe_endpoint(endpoint.port, host_first=True)
        self.assertTrue(state.model_ready)
        self.assertEqual((state.slot, state.device), (10, "cuda:0"))
        self.assertEqual(state.engine_version, "")
        payload.update(server_version="0.9.0-alpha.1",
                       engines=[dict(engine_id="rvc-hybrid", installed=True, version="1.15.0")])
        with Endpoint(payload) as endpoint:
            state = runtime.probe_endpoint(endpoint.port, host_first=True)
        self.assertEqual((state.server_version, state.engine, state.engine_version),
                         ("0.9.0-alpha.1", "rvc-hybrid", "1.15.0"))
        payload["metrics"] = {"meanInferenceMs": 10.5, "p95InferenceMs": -1, "inferenceFailureCount": True,
                              "processCudaAllocatedMiB": "bad"}
        with Endpoint(payload) as endpoint:
            state = runtime.probe_endpoint(endpoint.port, host_first=True)
            self.assertEqual((state.mean_ms, state.p95_ms, state.failures, state.allocated_mib),
                             (10.5, None, None, None))
        payload["model"] = {"ready": None}
        with Endpoint(payload) as endpoint:
            self.assertIsNone(runtime.probe_endpoint(endpoint.port, host_first=True).model_ready)
        payload["worker"]["state"] = "failed"
        with Endpoint(payload) as endpoint:
            state = runtime.probe_endpoint(endpoint.port, host_first=True)
        self.assertFalse(state.ready)
        self.assertEqual(state.worker, "failed")
        with Endpoint(server_info(True)) as endpoint:
            self.assertTrue(runtime.probe_endpoint(endpoint.port, host_first=True).ready)

    def test_identity_and_model_state_are_independent(self):
        for ready in (False, True, "true"):
            with Endpoint(server_info(ready)) as endpoint:
                state = runtime.probe_endpoint(endpoint.port)
            self.assertTrue(state.ready)
            self.assertEqual(state.model_ready, ready is True)
            self.assertEqual(state.url, f"http://127.0.0.1:{endpoint.port}/")

    def test_foreign_invalid_http_and_redirects_are_not_server(self):
        cases = [({"status": "OK"}, 200, "ForeignHttp"), (b"<html>hi</html>", 200, "InvalidHttp"),
                 (server_info(), 302, "ForeignHttp"), (server_info(), 503, "ForeignHttp")]
        for payload, status, expected in cases:
            with Endpoint(payload, status) as endpoint:
                result = runtime.probe_endpoint(endpoint.port)
            self.assertEqual(result.kind, expected)
            self.assertFalse(result.ready)

    def test_rejects_schema_lookalikes(self):
        for key, value in (("modelSlots", {}), ("python", ""), ("voiceChangerParams", {}), ("serverAudioStated", None)):
            info = server_info()
            info[key] = value
            self.assertFalse(runtime._is_server_info(info))

    def test_closed_and_occupied_timeouts_differ(self):
        with patch.object(runtime.http.client, "HTTPConnection") as connection, patch.object(runtime, "_tcp_open") as tcp:
            connection.return_value.request.side_effect = TimeoutError("fixture")
            tcp.return_value = False
            self.assertEqual(runtime.probe_endpoint(18888).kind, "Closed")
            tcp.return_value = True
            self.assertEqual(runtime.probe_endpoint(18888).kind, "HttpTimeout")


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "scripts").mkdir()
        (self.root / "scripts/windows.ps1").touch()
        (self.root / "scripts/launch.py").touch()
        self.controller = runtime.ServerController(self.root)

    def test_external_server_never_becomes_owned(self):
        with patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("VCClientReady", 18888)), \
                patch.object(runtime.subprocess, "Popen") as launch:
            self.assertTrue(self.controller.start(runtime.Settings()).ready)
            self.assertFalse(self.controller.running)
            self.assertFalse(self.controller.stop())
            launch.assert_not_called()

    def test_running_does_not_wait_for_start_stop_operation_lock(self):
        process = Mock(pid=4321)
        process.poll.return_value = None
        self.controller._process = process
        observed = threading.Event()

        def read_running():
            if self.controller.running:
                observed.set()

        with self.controller._mutation_lock:
            reader = threading.Thread(target=read_running, daemon=True)
            reader.start()
            responsive = observed.wait(0.5)
        reader.join(timeout=1)
        self.assertTrue(responsive, "GUI status reads must not wait for process/network operations")

    def test_conflicting_ports_never_launch(self):
        for kind in ("ForeignHttp", "InvalidHttp", "TcpOnly", "HttpTimeout"):
            with patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState(kind, 18888)), \
                    patch.object(runtime.subprocess, "Popen") as launch:
                with self.assertRaises(RuntimeError):
                    self.controller.start(runtime.Settings())
                launch.assert_not_called()

    def test_start_uses_hidden_owned_process_and_explicit_arguments(self):
        process = Mock(pid=4321)
        process.poll.return_value = None
        library = Mock()
        with patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("Closed", 18888)), \
                patch.object(runtime, "_process_library", return_value=library), \
                patch.object(runtime.subprocess, "Popen", return_value=process) as launch:
            state = self.controller.start(runtime.Settings(18888, True, False, False))
        self.assertEqual(state.kind, "Starting")
        self.assertTrue(self.controller.running)
        arguments, options = launch.call_args
        self.assertEqual(arguments[0][-5:], ["-p", "18888", "--host", "0.0.0.0", "--skip-downloads"])
        self.assertEqual(options["creationflags"], getattr(runtime.subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(options["env"]["PYTHONUNBUFFERED"], "1")
        with patch.object(runtime, "_process_library", return_value=library), patch.object(runtime, "_stop_tree") as stop:
            self.assertTrue(self.controller.stop())
            stop.assert_called_once_with(library.Process.return_value, library)
        self.assertFalse(self.controller.running)

    def test_loopback_host_uses_owned_input_pipe_and_hidden_process(self):
        process = Mock(pid=4321)
        process.stdin.closed = False
        process.poll.return_value = None
        process.wait.side_effect = lambda timeout: setattr(process.poll, "return_value", 0)
        with patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("Closed", 19001)), \
                patch.object(runtime, "_process_library"), patch.object(runtime, "_stop_tree") as stop, \
                patch.object(runtime.subprocess, "Popen", return_value=process) as launch:
            self.controller.start(runtime.Settings(port=19001))
            args, opts = launch.call_args
            self.assertEqual(args[0], [runtime.sys.executable, str(self.root.resolve() / "scripts/launch.py"), "--port", "19001"])
            self.assertEqual(opts["stdin"], runtime.subprocess.PIPE)
            self.assertEqual(opts["env"]["VC_PANEL_PIPE"], "1")
            self.assertEqual(opts["creationflags"], getattr(runtime.subprocess, "CREATE_NO_WINDOW", 0))
            self.assertTrue(self.controller.stop())
            process.stdin.write.assert_called_once_with(b"\n")
            process.stdin.close.assert_called_once()
            stop.assert_not_called()

    def test_source_launcher_explicit_or_automatically_selected(self):
        root = self.root.resolve()
        (root / "scripts/vcctl.py").touch()
        self.assertFalse(runtime.is_launcher(root))
        data = root / ".runtime/offline"
        service = Mock()
        service.data_root.return_value = data
        with patch.dict(runtime.sys.modules, {"scripts.vcctl": service}), \
                patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("Closed", 19001)), \
                patch.object(runtime, "_process_library"), patch.object(runtime.subprocess, "Popen") as launch:
            process = launch.return_value
            process.stdin.closed = False
            process.poll.return_value = None
            process.wait.side_effect = lambda timeout: setattr(process.poll, "return_value", 0)
            controller = runtime.ServerController(root, launcher=True)
            listener = dict(port=19001, ip="192.168.1.2", server_device=True)
            with patch.dict(runtime.os.environ, VC_HYBRID_POLICY="333", VC_HYBRID_RUNTIMES="torch,ort,ov"):
                controller.start(runtime.Settings(port=19001), listener=listener)
            self.assertNotIn("VC_HYBRID_RUNTIMES", launch.call_args.kwargs["env"])
            self.assertNotIn("VC_HYBRID_POLICY", launch.call_args.kwargs["env"])
            self.assertEqual(launch.call_args.args[0], [runtime.sys.executable, "-E", "-s", "-B",
                             str(root / "scripts/vcctl.py"), "host", "run", "--port", "19001",
                             "--expect-listener", "19001,192.168.1.2,1"])
            self.assertTrue(controller.stop())
            (data / "state").mkdir(parents=True)
            (data / "state/active.json").touch()
            self.assertTrue(runtime.is_launcher(root))
            self.assertEqual(runtime.ServerController(root).data_root, data)
            (root / "_runtime/Scripts").mkdir(parents=True)
            python = root / "_runtime/Scripts/python.exe"
            python.touch()
            self.assertEqual(runtime.launcher_python(root), python)

    def test_lightweight_host_uses_private_python_and_separate_writable_data(self):
        root = self.root.resolve()
        (root / "_runtime").mkdir()
        (root / "_runtime/python.exe").touch()
        (root / "scripts/vcctl.py").touch()
        data = root / "writable"
        service = Mock()
        service.data_root.return_value = data
        process = Mock(pid=4321)
        process.stdin.closed = False
        process.poll.return_value = None
        process.wait.side_effect = lambda timeout: setattr(process.poll, "return_value", 0)
        with patch.dict(runtime.sys.modules, {"scripts.vcctl": service}), \
                patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("Closed", 19001)), \
                patch.object(runtime, "_process_library"), \
                patch.object(runtime.subprocess, "Popen", return_value=process) as launch:
            controller = runtime.ServerController(root)
            service.data_root.assert_called_once_with(root)
            with self.assertRaisesRegex(RuntimeError, "HTTPS"):
                controller.start(runtime.Settings(bind_lan=True))
            launch.assert_not_called()
            controller.start(runtime.Settings(port=19001))
            args, options = launch.call_args
            self.assertEqual(args[0], [str(root / "_runtime/python.exe"), "-E", "-s", "-B",
                                       str(root / "scripts/vcctl.py"), "host", "run", "--port", "19001"])
            self.assertEqual(options["cwd"], root)
            self.assertEqual(options["creationflags"], getattr(runtime.subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(options["stdin"], runtime.subprocess.PIPE)
            self.assertEqual(options["env"]["VC_PANEL_PIPE"], "1")
            self.assertTrue(controller.owns_host(runtime.EndpointState(
                "HostUnavailable", 19001, instance=options["env"]["VC_PANEL_INSTANCE"], worker="absent")))
            self.assertEqual(controller._host_log, data / ".runtime/launcher/host-19001.log")
            self.assertFalse((root / ".runtime").exists())
            self.assertEqual(runtime.read_settings(data).port, 19001)
            self.assertTrue(controller.stop())
            process.stdin.write.assert_called_once_with(b"\n")
            process.stdin.close.assert_called_once()

    def test_stop_does_not_kill_a_slow_dependency_install(self):
        process = Mock(pid=1234)
        process.stdin.closed = False
        process.poll.return_value = None
        process.wait.side_effect = runtime.subprocess.TimeoutExpired("launch.py", 35)
        with patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("Closed", 19001)), \
                patch.object(runtime, "_process_library"), patch.object(runtime, "_stop_tree") as stop, \
                patch.object(runtime.subprocess, "Popen", return_value=process):
            self.controller.start(runtime.Settings(port=19001))
            with self.assertRaisesRegex(RuntimeError, "已请求停止"):
                self.controller.stop()
            self.assertTrue(self.controller.running)
            process.stdin.write.assert_called_once_with(b"\n")
            stop.assert_not_called()

    def test_unchanged_logs_are_not_reopened(self):
        self.controller.runtime_directory.mkdir(parents=True)
        path = self.controller.runtime_directory / "server.stderr.log"
        path.write_text("first")
        self.assertIn("first", self.controller.read_logs())
        with patch.object(Path, "open", side_effect=AssertionError("unchanged log reopened")):
            self.assertIn("first", self.controller.read_logs())
        path.write_text("second line")
        self.assertIn("second line", self.controller.read_logs())
        path.unlink()
        self.assertEqual(self.controller.read_logs(), "")

    @unittest.skipUnless(importlib.util.find_spec("psutil"), "Requires the process controller dependency")
    def test_hidden_launcher_fixture_receives_stop_and_writes_log(self):
        # The fixture has no network, GUI, model or device access.
        (self.root / "scripts/launch.py").write_text(
            "import sys\n"
            "print('fixture', *sys.argv[1:])\n"
            "if sys.stdin.readline() == '\\n': print('stopped cleanly')\n", encoding="utf-8")
        with patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("Closed", 19001)):
            self.controller.start(runtime.Settings(port=19001))
        self.assertTrue(self.controller.stop())
        self.assertIn("fixture --port 19001\nstopped cleanly", self.controller.read_logs())

    def test_open_client_requires_identity_and_uses_browser(self):
        with patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("ForeignHttp", 18888)), \
                patch.object(runtime.webbrowser, "open") as launch:
            with self.assertRaises(RuntimeError):
                self.controller.open_client(18888)
            launch.assert_not_called()
        with patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("VCClientNoModel", 18888)), \
                patch.object(runtime.webbrowser, "open", return_value=True) as launch:
            self.controller.open_client(18888)
            launch.assert_called_once_with("http://127.0.0.1:18888/")
        with patch.object(runtime, "probe_endpoint", return_value=runtime.EndpointState("VCClientNoModel", 18888)), \
                patch.object(runtime.webbrowser, "open", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "手动访问"):
                self.controller.open_client(18888)

    def test_retry_rechecks_instance_and_never_restarts_a_ready_worker(self):
        observed = runtime.EndpointState("HostUnavailable", 19001, worker="failed", instance="owned")
        self.controller._process = Mock()
        self.controller._process.poll.return_value = None
        self.controller._host_instance = "owned"
        with patch.object(runtime.http.client, "HTTPConnection") as connection:
            for state in (runtime.EndpointState("HostUnavailable", 19001, worker="failed", instance="other"),
                          runtime.EndpointState("VCClientReady", 19001, worker="ready", instance="owned")):
                with patch.object(runtime, "probe_endpoint", return_value=state), self.assertRaises(RuntimeError):
                    self.controller.retry_worker(observed)
            connection.assert_not_called()
            connection.return_value.getresponse.return_value.status = 202
            with patch.object(runtime, "probe_endpoint", side_effect=[observed, state]):
                self.assertEqual(self.controller.retry_worker(observed), state)
            connection.return_value.request.assert_called_once_with(
                "POST", "/api/v1/worker/start", headers={"X-VCC-Instance": "owned"})
            connection.return_value.close.assert_called_once()
            self.controller._process.poll.return_value = 1
            self.assertFalse(self.controller.owns_host(observed))

    def test_native_requires_built_client_and_ready_local_host_and_passes_port(self):
        with self.assertRaisesRegex(RuntimeError, "Build.bat"):
            self.controller.open_native(19001)
        packaged = self.root / "VoiceChangerNative.exe"
        packaged.touch()
        self.assertEqual(self.controller.native_path, packaged.resolve())
        exe = self.root / "client/frontend/build/native-x64/VoiceChangerNative.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        with patch.object(runtime, "probe_endpoint") as probe, patch.object(runtime.subprocess, "Popen") as launch:
            probe.return_value = runtime.EndpointState("VCClientReady", 19001, True)
            with self.assertRaises(RuntimeError):
                self.controller.open_native(19001)
            launch.assert_not_called()
            probe.return_value = runtime.EndpointState("VCClientNoModel", 19001, worker="ready")
            launch.return_value.poll.return_value = None
            self.controller.open_native(19001)
            self.assertEqual(launch.call_args.args[0], [str(exe.resolve()), "--port", "19001"])
            self.assertEqual(launch.call_args.kwargs["cwd"], exe.parent.resolve())
            with self.assertRaisesRegex(RuntimeError, "托盘"):
                self.controller.open_native(19001)
            launch.assert_called_once()

    def test_log_source_filters_are_independent(self):
        self.controller.runtime_directory.mkdir(parents=True)
        self.controller._host_log = self.root / "host.log"
        self.controller._host_log.write_text("host events")
        (self.controller.runtime_directory / "server.stdout.log").write_text("launcher events")
        (self.controller.runtime_directory / "server.stderr.log").write_text("error events")
        for i, name in enumerate(("host", "launcher", "error"), 1):
            output = self.controller.read_logs(source=i)
            self.assertIn(name + " events", output)
            self.assertEqual(output.count(" events"), 1)
        self.assertEqual(self.controller.read_logs().count(" events"), 3)

    def test_log_tail_is_bounded_and_tolerates_missing_files(self):
        self.assertEqual(self.controller.read_logs(), "")
        self.controller.runtime_directory.mkdir(parents=True)
        path = self.controller.runtime_directory / "server.stdout.log"
        path.write_bytes(b"old line\n" * 50000 + "末尾一行\nlast line\n".encode())
        self.assertEqual(self.controller.read_logs(2), "[server.stdout.log]\n末尾一行\nlast line")


class ProcessTreeTests(unittest.TestCase):
    def test_freezes_parent_before_collecting_and_kills_children_first(self):
        events = []

        class Gone(Exception):
            pass

        def process(pid, children):
            item = Mock(pid=pid)
            item.create_time.return_value = pid * 10
            item.suspend.side_effect = lambda: events.append(("suspend", pid))
            item.children.side_effect = lambda: events.append(("children", pid)) or children
            item.kill.side_effect = lambda: events.append(("kill", pid))
            return item

        child = process(2, [])
        owner = process(1, [child])
        library = Mock(NoSuchProcess=Gone)
        library.wait_procs.return_value = ([], [])
        runtime._stop_tree(owner, library)
        self.assertEqual(events, [("suspend", 1), ("children", 1), ("suspend", 2), ("children", 2), ("kill", 2), ("kill", 1)])

    def test_failed_stop_resumes_frozen_processes(self):
        class Gone(Exception):
            pass

        owner = Mock(pid=1)
        owner.create_time.return_value = 10
        owner.children.return_value = []
        owner.kill.side_effect = PermissionError("fixture")
        library = Mock(NoSuchProcess=Gone)
        with self.assertRaises(PermissionError):
            runtime._stop_tree(owner, library)
        owner.resume.assert_called_once()

    def test_resume_failure_does_not_skip_survivors_or_replace_stop_error(self):
        class Gone(Exception):
            pass

        owner, child = Mock(pid=1), Mock(pid=2)
        owner.create_time.return_value = 10
        child.create_time.return_value = 20
        owner.children.return_value = [child]
        child.children.return_value = []
        stop_error = PermissionError("original stop failure")
        child.kill.side_effect = stop_error
        owner.resume.side_effect = PermissionError("parent resume denied")
        child.resume.side_effect = PermissionError("child resume denied")
        library = Mock(NoSuchProcess=Gone)
        with self.assertRaises(PermissionError) as raised:
            runtime._stop_tree(owner, library)
        self.assertIs(raised.exception, stop_error)
        owner.resume.assert_called_once()
        child.resume.assert_called_once()
        notes = "\n".join(raised.exception.__notes__)
        self.assertIn("PID 1: parent resume denied", notes)
        self.assertIn("PID 2: child resume denied", notes)

    def test_resume_failures_are_reported_when_stop_has_no_prior_error(self):
        class Gone(Exception):
            pass

        owner = Mock(pid=1)
        owner.create_time.return_value = 10
        owner.children.return_value = []
        owner.resume.side_effect = PermissionError("resume denied")
        library = Mock(NoSuchProcess=Gone)
        library.wait_procs.return_value = ([], [])
        with self.assertRaisesRegex(RuntimeError, "PID 1: resume denied"):
            runtime._stop_tree(owner, library)


if __name__ == "__main__":
    unittest.main()
