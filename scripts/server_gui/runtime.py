"""Qt-free control of the server launched by Voice Changer Server.

An endpoint is observable, not owned. Only processes created by this controller
may be stopped. No model or audio library is imported here.
"""

from __future__ import annotations

from dataclasses import dataclass
import http.client
from importlib import import_module
from ipaddress import IPv4Address
import json
import re
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser

from .i18n import SYSTEM_LANGUAGE, Message


def launcher_module(name):
    """Support both scripts/server_gui.py and imports through scripts.server_gui."""
    if __package__ == "server_gui":
        return import_module(name)
    return import_module(".." + name, __package__)


def launcher_python(root: Path) -> Path | None:
    return next((root / path for path in ("_runtime/python.exe", "_runtime/Scripts/python.exe")
                 if (root / path).is_file()), None)


def is_launcher(root: Path) -> bool:
    return launcher_python(root) is not None or (
        (root / "scripts/vcctl.py").is_file() and (root / ".runtime/offline/state/active.json").is_file()
    )


@dataclass(frozen=True)
class Settings:
    port: int = 18888
    bind_lan: bool = False
    skip_downloads: bool = True
    open_client: bool = False
    theme: int = 0
    open_native: bool = False
    language: int = SYSTEM_LANGUAGE

    def __post_init__(self):
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("端口必须介于 1 和 65535 之间。")


def read_settings(root: Path) -> Settings:
    """Read both the old PowerShell UTF-8 BOM file and new Python preferences."""
    try:
        saved = json.loads((Path(root) / ".runtime/server-gui/settings.json").read_text(encoding="utf-8-sig"))
        if not isinstance(saved, dict):
            return Settings()
        defaults = Settings()
        port = saved.get("port", defaults.port)
        if type(port) is not int or not 1 <= port <= 65535:
            port = defaults.port
        values = {}
        for field, key in (("bind_lan", "bindLan"), ("open_client", "openClient")):
            value = saved.get(key, getattr(defaults, field))
            values[field] = value if type(value) is bool else getattr(defaults, field)
        values["open_native"] = saved.get("openNative") is True and not values["bind_lan"]
        if values["open_native"]:
            values["open_client"] = False
        language = saved.get("language", SYSTEM_LANGUAGE)
        values["language"] = language if type(language) is int and 0 <= language <= SYSTEM_LANGUAGE else SYSTEM_LANGUAGE
        theme = saved.get("theme", 0)
        return Settings(port=port, theme=theme if type(theme) is int and 0 <= theme <= 2 else 0, **values)
    except (OSError, ValueError):
        return Settings()


RUNTIMES = ("torch", "ort", "ov")


def _runtime_policy(root):
    path = Path(root) / ".runtime/server-gui/settings.json"
    saved = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    if not isinstance(saved, dict):
        raise ValueError("Invalid settings.json")
    policy = saved.get("hybridPolicy", {"policy": "333", "graph": True, "ovGpu": "111"})
    if not isinstance(policy, dict) or not isinstance(policy.get("policy"), str):
        raise ValueError("Invalid hybridPolicy")
    raw = policy.get("runtimes", ",".join(RUNTIMES))
    allowed = raw.split(",") if isinstance(raw, str) else []
    if not allowed or not set(allowed) <= set(RUNTIMES) or len(allowed) != len(set(allowed)):
        raise ValueError("Invalid hybridPolicy.runtimes")
    return path, saved, policy, set(allowed)


def pitch_batch_preference(root, enabled=None):
    """Return availability and the effective saved choice for a supported package."""
    path, saved, policy, allowed = _runtime_policy(root)
    mask = policy["policy"]
    available = ("torch" in allowed and policy.get("graph", True) is True
                 and len(mask) == 3 and set(mask) <= {"2", "3"})
    if enabled is not None:
        if not available or type(enabled) is not bool:
            raise ValueError("Invalid Hybrid pitch batch setting")
        if enabled:
            policy["pitchBatch"] = True
        else:
            policy.pop("pitchBatch", None)
        saved["hybridPolicy"] = policy
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_settings(path, saved)
    return available, available and policy.get("pitchBatch") is True


def runtime_permissions(root: Path, installed, selected=None):
    """Share the native panel's per-runtime preferences, preserving unrelated fields."""
    path, saved, policy, allowed = _runtime_policy(root)
    if selected is not None:
        if not selected or not selected <= installed <= set(RUNTIMES):
            raise ValueError("Invalid Hybrid runtime selection")
        allowed = (allowed - installed) | selected
        policy["runtimes"] = ",".join(name for name in RUNTIMES if name in allowed)
        saved["hybridPolicy"] = policy
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_settings(path, saved)
    return allowed & installed


def save_settings(root: Path, settings: Settings) -> None:
    path = Path(root) / ".runtime/server-gui/settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        previous = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        previous = {}
    native = {}
    if isinstance(previous, dict) and type(previous.get("nativeTray")) is bool:
        native["nativeTray"] = previous["nativeTray"]
    if isinstance(previous, dict) and previous.get("nativeCloseAction") in ("ask", "tray", "exit"):
        native["nativeCloseAction"] = previous["nativeCloseAction"]
    if isinstance(previous, dict) and "hybridPolicy" in previous:
        native["hybridPolicy"] = previous["hybridPolicy"]
    _write_settings(path, {**native, "port": settings.port, "bindLan": settings.bind_lan,
                           "skipDownloads": True, "openClient": settings.open_client,
                           "openNative": settings.open_native, "theme": settings.theme, "language": settings.language})


def _write_settings(path, values):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(values, stream, indent=2)
            stream.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _metric(metrics, key, *, count=False):
    value = metrics.get(key) if isinstance(metrics, dict) else None
    if type(value) not in (int, float) or not 0 <= value <= 1e12:
        return None
    if count:
        return int(value) if int(value) == value else None
    return value


@dataclass(frozen=True)
class AudioSnapshot:
    busy: bool | None = None
    transport: str = ""
    blocks: int | None = None
    input_dropped: int | None = None
    server_processing_ms: float | None = None
    audio_roundtrip_ms: float | None = None
    server_rtf: float | None = None
    link_rtf: float | None = None
    host_queue_ms: float | None = None
    worker_queue_ms: float | None = None
    playback_queue_ms: float | None = None
    monitor_queue_ms: float | None = None

    @classmethod
    def parse(cls, session):
        if not isinstance(session, dict) or type(session.get("busy")) is not bool:
            return cls()
        if not session["busy"]:
            return cls(busy=False)
        transport = session.get("transport")
        metrics = session.get("metrics")
        return cls(
            busy=True, transport=transport if transport in ("http", "pcm-v1") else "",
            blocks=_metric(metrics, "blocks", count=True),
            input_dropped=_metric(metrics, "input_dropped", count=True),
            server_processing_ms=_metric(metrics, "server_processing_ms"),
            audio_roundtrip_ms=_metric(metrics, "audio_roundtrip_ms"),
            server_rtf=_metric(metrics, "server_rtf"), link_rtf=_metric(metrics, "link_rtf"),
            host_queue_ms=_metric(metrics, "host_queue_ms"), worker_queue_ms=_metric(metrics, "worker_queue_ms"),
            playback_queue_ms=_metric(metrics, "playback_queue_ms"), monitor_queue_ms=_metric(metrics, "monitor_queue_ms"),
        )


@dataclass(frozen=True)
class LanStatus:
    ip: str
    port: int
    server_device: bool
    paired: bool
    certificate_path: str = ""
    certificate_sha256: str = ""
    https: bool = True
    pairing: bool = True
    wan_host: str = ""

    @property
    def url(self):
        return f"{'https' if self.https else 'http'}://{self.wan_host or self.ip}:{self.port}"

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict):
            return None
        ip, port = value.get("ip"), value.get("port")
        if not isinstance(ip, str) or type(port) is not int or not 1 <= port <= 65535:
            return None
        try:
            address = IPv4Address(ip)
        except ValueError:
            return None
        wan = value.get("wan_host", "")
        https, pairing = value.get("https", True), value.get("pairing", True)
        if not isinstance(wan, str) or type(https) is not bool or type(pairing) is not bool:
            return None
        if wan:
            try:
                launcher_module("lan_control")._validated(port, ip, value.get("server_device") is True,
                                                          https=https, pairing=pairing, wan_host=wan)
            except (ValueError, ImportError):
                return None
        elif not address.is_private or address.is_loopback or address.is_unspecified or address.is_link_local:
            return None
        path, digest = value.get("certificate_path"), value.get("certificate_sha256")
        return cls(ip, port, value.get("server_device") is True, value.get("paired") is True,
                   path if isinstance(path, str) and path.lower().endswith(".cer") else "",
                   digest if isinstance(digest, str) else "", https, pairing, wan)


@dataclass(frozen=True)
class EndpointState:
    kind: str
    port: int
    model_ready: bool | None = False
    error: str = ""
    worker: str = ""
    slot: int | None = None
    device: str = ""
    instance: str = ""
    host_pid: int | None = None
    worker_pid: int | None = None
    worker_exit: int | None = None
    mean_ms: float | None = None
    p95_ms: float | None = None
    failures: int | None = None
    allocated_mib: float | None = None
    audio: AudioSnapshot = AudioSnapshot()
    lan: LanStatus | None = None
    engine: str = ""
    engine_version: str = ""
    server_version: str = ""

    @property
    def ready(self) -> bool:
        # Preserve the existing launcher's internal state names during migration.
        return self.kind in ("VCClientNoModel", "VCClientReady")

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"


def _is_server_info(info: object) -> bool:
    if not isinstance(info, dict) or info.get("status") != "OK":
        return False
    if not isinstance(info.get("python"), str) or not info["python"].strip():
        return False
    if not all(isinstance(info.get(key), list) for key in ("modelSlots", "sampleModels", "gpus")):
        return False
    params = info.get("voiceChangerParams")
    if not isinstance(params, dict) or not all(key in params for key in ("model_dir", "sample_mode", "allow_downloads")):
        return False
    try:
        int(info["serverAudioStated"])
    except (KeyError, ValueError, TypeError, OverflowError):
        return False
    return True


def _tcp_open(port: int, timeout: float) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _probe_host(port: int, timeout: float) -> EndpointState | None:
    """Prefer the small cached Host snapshot. Legacy endpoints still use /info."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/api/v1/status", headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            return None
        data = response.read(65537)
        if len(data) > 65536:
            return None
        snapshot = json.loads(data)
        if not (isinstance(snapshot, dict) and snapshot.get("service_id") == "voice-changer-host"
                and type(snapshot.get("api_version")) is int and snapshot["api_version"] == 1
                and isinstance(snapshot.get("instance_id"), str) and snapshot["instance_id"]
                and isinstance(snapshot.get("worker"), dict)):
            return None
        details = snapshot["worker"]
        worker = details.get("state")

        def pid(value):
            return value if type(value) is int and 0 < value <= 0xffffffff else None

        code = details.get("exit_code")
        error = details.get("error")
        engines = snapshot.get("engines")
        item = engines[0] if isinstance(engines, list) and engines and isinstance(engines[0], dict) else {}

        def version(value):
            return value if isinstance(value, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.+-]{1,64})?", value) else ""

        identity = dict(instance=snapshot["instance_id"], host_pid=pid(snapshot.get("pid")),
                        engine=item.get("engine_id") if item.get("engine_id") in ("vcc", "rvc-hybrid", "rvc-official") and item.get("installed") else "",
                        engine_version=version(item.get("version")),
                        server_version=version(snapshot.get("server_version")),
                        lan=LanStatus.parse(snapshot.get("lan")),
                        worker_pid=pid(details.get("pid")), worker_exit=code if type(code) is int else None,
                        error=error[:64] if isinstance(error, str) else "")
        if worker in ("absent", "stopped", "failed", "starting", "stopping"):
            return EndpointState("HostUnavailable", port, worker=worker, **identity)
        model = snapshot.get("model")
        if worker != "ready" or not isinstance(model, dict):
            return None
        ready = model.get("ready") if type(model.get("ready")) is bool else None
        slot = model.get("slot")
        device = model.get("device")
        stale = error == "telemetry_unavailable" or details.get("telemetry_fresh") is False
        metrics = None if stale else snapshot.get("metrics")

        return EndpointState("VCClientReady" if ready else "VCClientNoModel", port, ready,
                             mean_ms=_metric(metrics, "meanInferenceMs"), p95_ms=_metric(metrics, "p95InferenceMs"),
                             failures=_metric(metrics, "inferenceFailureCount", count=True),
                             allocated_mib=_metric(metrics, "processCudaAllocatedMiB"),
                             audio=AudioSnapshot.parse(None if stale else snapshot.get("audio_session")),
                             worker=worker, slot=slot if type(slot) is int and slot >= 0 else None,
                             device=device[:32] if isinstance(device, str) else "", **identity)
    except (ValueError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def probe_endpoint(port: int, timeout: float = 1.0, *, host_first: bool = False) -> EndpointState:
    Settings(port=port)
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    # http.client neither follows redirects nor consults proxy environment vars.
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        if host_first:
            state = _probe_host(port, timeout)
            if state is not None:
                return state
        connection.request("GET", "/info", headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            return EndpointState("ForeignHttp", port, error=f"/info returned HTTP {response.status}")
        body = response.read(2 * 1024 * 1024 + 1)
        if len(body) > 2 * 1024 * 1024:
            return EndpointState("InvalidHttp", port, error="/info response exceeds 2 MiB")
        try:
            info = json.loads(body)
        except (ValueError, UnicodeError):
            return EndpointState("InvalidHttp", port, error="/info is not valid JSON")
        if not _is_server_info(info):
            return EndpointState("ForeignHttp", port, error="/info is not a Voice Changer Server response")
        pipeline = info.get("pipelineInfo")
        ready = isinstance(pipeline, dict) and pipeline.get("ready") is True
        return EndpointState("VCClientReady" if ready else "VCClientNoModel", port, ready)
    except (OSError, http.client.HTTPException) as error:
        if isinstance(error, ConnectionRefusedError):
            return EndpointState("Closed", port, error=str(error))
        occupied = _tcp_open(port, min(timeout, 0.25))
        kind = ("HttpTimeout" if isinstance(error, TimeoutError) else "TcpOnly") if occupied else "Closed"
        return EndpointState(kind, port, error=str(error))
    finally:
        connection.close()


def _process_library():
    try:
        import psutil
    except ImportError as error:
        raise RuntimeError("缺少启动器依赖 psutil，请重新安装 Windows GUI 依赖。") from error
    return psutil


def _stop_tree(owner, psutil) -> None:
    """Freeze each verified parent before enumerating its children.

    psutil guards suspend/kill against PID reuse with creation-time identities.
    Freezing before traversal prevents a live parent spawning after the snapshot.
    Any process that survives a failed stop is resumed before returning an error.
    """
    frozen = []
    seen = set()

    def freeze(process):
        try:
            identity = (process.pid, process.create_time())
            if identity in seen:
                return
            seen.add(identity)
            process.suspend()
            frozen.append(process)
            for child in process.children():
                freeze(child)
        except psutil.NoSuchProcess:
            return

    try:
        freeze(owner)
        for process in reversed(frozen):
            try:
                process.kill()
            except psutil.NoSuchProcess:
                pass
        _, alive = psutil.wait_procs(frozen, timeout=10)
        if alive:
            raise RuntimeError("服务进程未能完全停止，请检查日志并重试。")
    finally:
        original_error = sys.exception()
        resume_errors = []
        for process in frozen:
            try:
                process.resume()
            except psutil.NoSuchProcess:
                pass
            except Exception as error:
                # A failure for one survivor must not strand the remaining tree.
                resume_errors.append(f"PID {process.pid}: {error}")
        if resume_errors:
            detail = Message("部分服务进程无法恢复运行：{0}", "; ".join(resume_errors))
            if original_error is not None:
                original_error.add_note(detail)
            else:
                raise RuntimeError(detail)


class ServerController:
    def __init__(self, root: Path, *, launcher=None):
        self.root = Path(root).resolve()
        self.data_root = self.root
        self.launcher = is_launcher(self.root) if launcher is None else launcher
        if self.launcher:
            self.data_root = launcher_module("vcctl").data_root(self.root)
        self.runtime_directory = self.data_root / ".runtime/server-gui"
        self._mutation_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._process = None
        self._owner = None
        self._host_log = None
        self._host_instance = None
        self._native_process = None
        self._log_cache = {}

    @property
    def running(self) -> bool:
        with self._state_lock:
            process = self._process
        return process is not None and process.poll() is None

    @property
    def exit_code(self) -> int | None:
        with self._state_lock:
            process = self._process
        return process.poll() if process is not None else None

    def start(self, settings: Settings, *, listener=None) -> EndpointState:
        with self._mutation_lock:
            if self.running:
                raise RuntimeError("当前控制台已经启动了服务，请先停止它。")
            state = probe_endpoint(settings.port, host_first=True)
            if state.ready:
                return state
            if state.kind != "Closed":
                raise RuntimeError(Message("端口 {0} 已被占用或没有响应，请更换端口。", settings.port))
            psutil = _process_library()
            launcher = self.launcher
            if launcher and settings.bind_lan:
                raise RuntimeError("托管服务不支持兼容模式，请在启动设置中启用局域网 HTTPS。")
            script = self.root / ("scripts/vcctl.py" if launcher else
                                  "scripts/windows.ps1" if settings.bind_lan else "scripts/launch.py")
            if not script.is_file():
                raise FileNotFoundError(script)
            save_settings(self.data_root, settings)
            environment = os.environ.copy()
            environment.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1")
            instance = None
            if settings.bind_lan:
                powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
                command = [str(powershell), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                           "-Action", "start", "--", "-p", str(settings.port), "--host", "0.0.0.0"]
                command.append("--skip-downloads")
            else:
                if launcher:
                    # The panel and vcctl share settings.json. Inherited shell options
                    # must not override the runtime or device permissions shown here.
                    for key in list(environment):
                        if key.upper().startswith("VC_HYBRID_"):
                            del environment[key]
                    command = [str(launcher_python(self.root) or sys.executable), "-E", "-s", "-B",
                               str(script), "host", "run", "--port", str(settings.port)]
                    if listener:
                        expected = f'{listener["port"]},{listener["ip"] or "off"},{int(listener["server_device"])}'
                        if listener.get("revision"):
                            expected += "," + listener["revision"]
                        command.extend(["--expect-listener", expected])
                else:
                    command = [sys.executable, str(script), "--port", str(settings.port)]
                instance = str(uuid.uuid4())
                environment.update(VC_PANEL_INSTANCE=instance, VC_PANEL_PIPE="1",
                                   UV_CACHE_DIR=str(self.root / ".runtime/cache"))
            with (self.runtime_directory / "server.stdout.log").open("wb") as stdout, \
                    (self.runtime_directory / "server.stderr.log").open("wb") as stderr:
                process = subprocess.Popen(command, cwd=self.root, env=environment,
                                           stdin=subprocess.DEVNULL if settings.bind_lan else subprocess.PIPE,
                                           stdout=stdout, stderr=stderr,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                owner = psutil.Process(process.pid)
                owner.create_time()  # Cache identity while the process is known to be ours.
            except psutil.NoSuchProcess:
                process.wait(timeout=1)
                raise RuntimeError(Message("服务启动后立即退出，代码 {0}。", process.returncode)) from None
            with self._state_lock:
                self._process, self._owner = process, owner
                self._host_instance = instance
                self._host_log = None if settings.bind_lan else self.data_root / f".runtime/launcher/host-{settings.port}.log"
            return EndpointState("Starting", settings.port)

    def stop(self) -> bool:
        with self._mutation_lock:
            with self._state_lock:
                process, owner = self._process, self._owner
            if process is None or owner is None:
                return False
            if self._host_log is not None and process.poll() is None:
                # The launcher's dedicated pipe controls only its own Host. A reused
                # service has no such pipe and the launcher exits on its own.
                try:
                    if process.stdin and not process.stdin.closed:
                        process.stdin.write(b"\n")
                        process.stdin.close()
                except OSError:
                    pass
                try:
                    process.wait(timeout=35)
                except subprocess.TimeoutExpired as exc:
                    raise RuntimeError("已请求停止，正在等待安装或服务退出，请稍后查看日志。") from exc
            if process.poll() is None:
                _stop_tree(owner, _process_library())
                process.wait(timeout=10)
            with self._state_lock:
                self._process = self._owner = self._host_instance = None
            return True

    def owns_host(self, state: EndpointState) -> bool:
        with self._state_lock:
            return bool(self._host_instance and state.instance == self._host_instance
                        and self._process is not None and self._process.poll() is None)

    def lan_command(self, observed: EndpointState, action: str):
        """Do not propagate a response or exception containing a code to diagnostics."""
        with self._mutation_lock:
            if not self.launcher or not observed.lan or not self.owns_host(observed):
                raise RuntimeError("服务状态已变化，请刷新后重试。")
            try:
                reply = launcher_module("lan_control").command(
                    self.data_root, action, observed.port, observed.instance)
                if action == "pair":
                    code = reply["pairing_code"]
                    if not isinstance(code, str) or not code:
                        raise ValueError()
                    return code
            except Exception:
                raise RuntimeError("配对操作失败，请刷新服务状态后重试。") from None

    def retry_worker(self, observed: EndpointState) -> EndpointState:
        """Only start an unavailable Worker. Never interrupt a live session."""
        with self._mutation_lock:
            if not self.owns_host(observed):
                raise RuntimeError("只能恢复本启动器管理的推理进程。")
            current = probe_endpoint(observed.port, host_first=True)
            if not self.owns_host(current) or current.worker not in ("stopped", "failed", "absent"):
                raise RuntimeError("服务状态已变化，请刷新后重试。")
            conn = http.client.HTTPConnection("127.0.0.1", current.port, timeout=5)
            try:
                conn.request("POST", "/api/v1/worker/start", headers={"X-VCC-Instance": current.instance})
                response = conn.getresponse()
                if response.status != 202:
                    raise RuntimeError(Message("Host 未接受启动请求（HTTP {0}），请刷新状态。", response.status))
            finally:
                conn.close()
            return probe_endpoint(current.port, host_first=True)

    @property
    def native_path(self) -> Path | None:
        # Only known local package paths. Never accept a command from the server.
        for folder in (self.root / "client/frontend/build/native-x64", self.root):
            exe = folder / "VoiceChangerNative.exe"
            if exe.is_file():
                return exe
        return None

    def open_native(self, port: int):
        with self._mutation_lock:
            exe = self.native_path
            if not exe:
                raise RuntimeError(r"找不到 C++ 客户端。请先运行 client\frontend\native\Build.bat，"
                                   "或将 VoiceChangerNative.exe 放在启动器旁。")
            if self._native_process is not None and self._native_process.poll() is None:
                raise RuntimeError("已启动 C++ 客户端，请查看任务栏或系统托盘。")
            state = probe_endpoint(port, host_first=True)
            if not state.ready or state.worker != "ready":
                raise RuntimeError("C++ 客户端需要已就绪的本机 Host。")
            self._native_process = subprocess.Popen(
                [str(exe), "--port", str(port)], cwd=exe.parent, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

    def open_client(self, port: int):
        state = probe_endpoint(port)
        if not state.ready:
            raise RuntimeError("Voice Changer Server 尚未就绪，无法打开客户端。")
        if not webbrowser.open(state.url):
            raise RuntimeError(Message("无法打开浏览器；请手动访问 {0}", state.url))

    def read_logs(self, max_lines: int = 240, *, source: int = 0) -> str:
        if max_lines < 1:
            return ""
        sections = []
        paths = [self.runtime_directory / name for name in ("server.stdout.log", "server.stderr.log")]
        host_log = self._host_log
        if source == 1:
            paths = [host_log] if host_log else []
        elif source in (2, 3):
            paths = [paths[source - 2]]
        elif host_log:
            paths.append(host_log)
        current = {}
        for path in paths:
            try:
                stat = path.stat()
                key = (path, stat.st_ino, stat.st_size, stat.st_mtime_ns, max_lines)
                lines = self._log_cache.get(key)
                if lines is None:
                    with path.open("rb") as stream:
                        stream.seek(max(0, stat.st_size - 64 * 1024))
                        tail = stream.read(64 * 1024)
                    lines = tail.decode("utf-8-sig", errors="replace").splitlines()[-max_lines:]
                current[key] = lines
                if lines:
                    sections.append((path.name, lines))
            except OSError:
                continue
        self._log_cache = current
        # Allocate spare lines to busier logs, while keeping stderr visible.
        remaining = max_lines
        limits = {}
        for i, (name, lines) in enumerate(sorted(sections, key=lambda item: len(item[1]))):
            count = min(len(lines), remaining // (len(sections) - i))
            limits[name] = count
            remaining -= count
        return "\n\n".join(f"[{name}]\n" + "\n".join(lines[-limits[name]:])
                           for name, lines in sections if limits[name])
