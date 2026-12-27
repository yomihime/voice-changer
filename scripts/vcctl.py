"""Offline portable launcher. All package imports are explicit local operations."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from contextlib import contextmanager, ExitStack
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from uuid import UUID, uuid4

if __package__:
    from . import offline, engines, hybrid_profiles, hybrid_weights, lan_control
else:
    import offline
    import engines
    import hybrid_profiles
    import hybrid_weights
    import lan_control

ROOT = Path(__file__).resolve().parents[1]
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SERVICE = "voice-changer-host"


def data_root(root: Path) -> Path:
    """Use a portable layout unless the application directory is read-only."""
    root = root.resolve()
    if root == ROOT and not any((root / path).is_file() for path in ("_runtime/python.exe", "_runtime/Scripts/python.exe")):
        return root / ".runtime/offline"
    try:
        with tempfile.TemporaryFile(dir=root):
            return root
    except PermissionError:
        if (root / "state/active.json").exists():
            raise RuntimeError("The existing data directory is read-only. Choose a writable copy.")
        name = hashlib.sha256(str(root).casefold().encode()).hexdigest()[:12]
        return Path(os.environ["LOCALAPPDATA"]) / "VoiceChanger" / name


def _resource_options(data, names):
    missing = [name for name in names if not (data / "resources/pretrain" / name).is_file()]
    optional = []
    if {"rmvpe.pt", "rmvpe.onnx"}.issubset(names):
        # VCC's default is ONNX. An alternative detector must not require both models.
        try:
            saved = json.loads(offline._read(offline._settings(data)) or b"{}")
        except (ValueError, OSError):
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        detector = saved.get("f0Detector", "rmvpe_onnx")
        if saved.get("rvcBackend") == "official" and detector == "rmvpe_onnx":
            detector = "rmvpe"
        selected = "rmvpe.onnx" if detector == "rmvpe_onnx" else "rmvpe.pt" if detector == "rmvpe" else None
        optional = [n for n in missing if n in ("rmvpe.pt", "rmvpe.onnx") and n != selected]
    return {"missing_resources": [n for n in missing if n not in optional], "optional_resources": optional}


def _installed_resources(data, state):
    result = _resource_options(data, state["resources"])
    if state["engine_id"] == "rvc-hybrid":
        choices = hybrid_weights.inventory(data)
        if choices:
            result["weight_choices"] = choices
            # Compact, self-contained files can satisfy a clean install.
            # The 32-frame core alone cannot cover long pitch windows.
            for item in choices:
                base = item["base"]
                if item["installed"] and not item.get("requires_base") and base in result["missing_resources"]:
                    result["missing_resources"].remove(base)
                    result["optional_resources"].append(base)
    return result


def components(root: Path, package=None) -> dict:
    data = data_root(root)
    state = offline.status(data)
    packages = offline.scan(root, data, package)
    return dict(state, packages=engines.ordered_packages(packages, state["engine_id"]), data_dir=str(data),
                engines=engines.list_engines(data),
                **_installed_resources(data, state))


def _write(path, obj, *, replace=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8"))
    try:
        if replace:
            temp.replace(path)
        else:
            # Do not overwrite an existing user file, even if it appeared mid-plan.
            if path.exists():
                raise FileExistsError(path)
            temp.rename(path)
    finally:
        temp.unlink(missing_ok=True)


def _read(path):
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536 or not isinstance(obj := json.loads(raw), dict):
        raise ValueError(f"Invalid JSON document: {path.name}")
    return obj


def _hybrid_policy(data, plugin, prefs, variant, runtime_policy, *, checking=False):
    """Old fixed-profile launches stay fixed. New packages let clients choose their own route."""
    installed = offline.HYBRID_RUNTIMES[variant]
    if checking and runtime_policy:
        # Verify all selected extensions independently of the current server policy.
        return "333", "graph", "000", "0", "0", installed, False, {}
    policy = os.environ.get("VC_HYBRID_POLICY")
    rocm = npu = False
    ov_mask = "000"
    graph = ("torch" in installed or "rtx" in installed) and prefs["hybrid_profile"] == "cuda-all"
    native = {}
    auto = hybrid_profiles.supports_precision(plugin) and not prefs["hybrid_profile_saved"]
    if (runtime_policy and "VC_HYBRID_RUNTIMES" not in os.environ) or (policy is None and (auto or runtime_policy)):
        ui_root = ROOT if data == ROOT / ".runtime/offline" else data
        path = ui_root / ".runtime/server-gui/settings.json"
        saved = _read(path) if path.exists() else {}
        if "hybridPolicy" in saved:
            native = saved["hybridPolicy"]
            if not isinstance(native, dict) or not isinstance(native.get("policy"), str):
                raise ValueError("Invalid saved Hybrid device policy")
    allowed = installed
    if runtime_policy:
        raw = os.environ.get("VC_HYBRID_RUNTIMES", native.get("runtimes", "torch,ort,ov,rtx"))
        names = raw.split(",") if isinstance(raw, str) else []
        if variant == "rtx-only" and "torch" in names and "rtx" not in names and "VC_HYBRID_RUNTIMES" not in os.environ:
            names.append("rtx")  # Existing NVIDIA permission in saved desktop settings.
        allowed = tuple(name for name in installed if name in names)
        if not allowed or not set(names) <= {"torch", "ort", "ov", "rtx"} or len(names) != len(set(names)):
            raise ValueError("Invalid or unavailable Hybrid runtime permissions")
        if policy is None and native and prefs["hybrid_profile_saved"]:
            hybrid_profiles.check_fixed_policy(prefs["hybrid_profile"], native)
            graph = graph and native.get("graph", True) is True
    if auto:
        graph = True
        if policy is None:
            if native:
                # Respect device limits across launchers without enabling telemetry or extra loads.
                policy = native["policy"]
                rocm = native.get("rocm") is True
                npu = native.get("npu") is True
                ov_mask = native.get("ovGpu", "000")
                graph = native.get("graph", "torch" in installed or "rtx" in installed) is True
            else:
                policy = "333"
                ov_mask = "111"
    accel = os.environ.get("VC_HYBRID_ACCEL", "graph" if graph and policy != "111" else "off")
    if accel not in ("off", "static", "bound", "graph"):
        raise ValueError("Invalid VC_HYBRID_ACCEL")
    pitch_batch = os.environ.get("VC_HYBRID_PITCH_BATCH", "1" if native.get("pitchBatch") is True else "0")
    return (policy, accel, os.environ.get("VC_HYBRID_OV_GPU", ov_mask),
            os.environ.get("VC_HYBRID_NPU", "1" if npu else "0"),
            os.environ.get("VC_HYBRID_ROCM", "1" if rocm else "0"), allowed, pitch_batch == "1", native)


def _hybrid_exporter(data):
    if __package__:
        from . import converter_env
    else:
        import converter_env
    dedicated = converter_env.interpreter(data)
    if dedicated:
        return str(dedicated), str((ROOT / "server").resolve())
    # Only use the checkout or a registered local RVC installation. Never
    # accept an executable path from a model, a client or the working directory.
    python = ROOT / ".venv/Scripts/python.exe"
    server = ROOT / "server"
    if not (python.is_file() and (ROOT / ".venv/Lib/site-packages/torch").is_dir()
            and (server / "model_converter/rvc/export.py").is_file()):
        try:
            records = offline._records(offline._state(data))
            for engine in ("vcc", "rvc-official"):
                if engine not in records:
                    continue
                plugin = offline._plugin(data, records[engine]["current"])
                if offline.engine_id(plugin) == engine:
                    python, server = offline.worker_python(plugin), offline.worker_dir(plugin)
                    if (server / "voice_changer/RVC/onnxExporter/export2onnx.py").is_file():
                        return str(python.resolve()), str(server.resolve())
            return None
        except (OSError, ValueError, KeyError, TypeError):
            return None
    return str(python.resolve()), str(server.resolve())


def _env(data, plugin=None, *, checking=False):
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "VC_PANEL_", "VC_HYBRID_")) and k.upper() != "VIRTUAL_ENV"}
    if plugin and offline.engine_id(plugin) == "rvc-hybrid":
        variant, runtime_policy = offline.hybrid_distribution(plugin)
        env["VC_HYBRID_VARIANT"] = variant
        prefs = hybrid_profiles.details(data, variant=variant)
        policy, accel, ov_mask, npu, rocm, allowed, pitch_batch, native = _hybrid_policy(
            data, plugin, prefs, variant, runtime_policy, checking=checking)
        if runtime_policy:
            env["VC_HYBRID_RUNTIMES"] = ",".join(allowed)
        if (variant in offline.HYBRID_RTX_VARIANTS and "torch" in allowed) or variant == "rtx-only":
            if variant == "rtx-only":
                refresh = os.environ.get("VC_HYBRID_RTX_REFRESH")
                if refresh in ("0", "32", "64", "layer", "conv"):
                    env["VC_HYBRID_RTX_REFRESH"] = refresh
                for name in ("VC_HYBRID_RTX_PARALLEL", "VC_HYBRID_RTX_COMPACT_F0"):
                    if os.environ.get(name) in ("0", "1"):
                        env[name] = os.environ[name]
            env["VC_HYBRID_RTX_CACHE"] = str(data.resolve() / "cache" / "tensorrt-rtx")
            if not checking:
                saved = {"RTX_DISK": "0" if native.get("cacheDisk") is False else None,
                         "RTX_RAM": "1" if native.get("cacheRam") is True else None,
                         "RTX_VRAM": native.get("cacheVram"),
                         "PREDICT": "0" if native.get("predict") is False else None}
                for flag, choices in (("RTX_DISK", ("0", "1")), ("RTX_RAM", ("0", "1")),
                                      ("RTX_VRAM", ("auto", "off", "keep")), ("PREDICT", ("0", "1"))):
                    key = "VC_HYBRID_" + flag
                    value = os.environ.get(key, saved[flag])
                    if value in choices:
                        env[key] = value
                fast = os.environ.get("VC_HYBRID_RTX_FAST", "1" if native.get("cacheFast") is True else "0")
                if (variant == "rtx-only" and fast == "1" and env.get("VC_HYBRID_RTX_DISK") != "0"
                        and hybrid_profiles.supports_rtx_fast(plugin)):
                    env["VC_HYBRID_RTX_FAST"] = "1"
                for flag, pref, low, high in (("RAM_MIB", "cacheRamMiB", 256, 65536),
                                               ("VRAM_SECONDS", "cacheVramSeconds", 5, 3600)):
                    key = "VC_HYBRID_RTX_" + flag
                    value = str(os.environ.get(key, native.get(pref, "")))
                    if value.isascii() and value.isdecimal() and len(value) <= 5 and low <= int(value) <= high:
                        env[key] = str(int(value))
        if not checking:
            for flag in ("VC_HYBRID_PARALLEL_FRONT", "VC_HYBRID_IDLE_SKIP",
                         "VC_HYBRID_OCTAVE_GUARD", "VC_HYBRID_ADAPTIVE_INDEX",
                         "VC_HYBRID_ADAPTIVE_FADE", "VC_HYBRID_TRIM_RESIDUALS",
                         "VC_HYBRID_OV_GPU_POLYPHASE", "VC_HYBRID_EXPERIMENTAL_DECODER",
                         "VC_HYBRID_OV_Q72", "VC_HYBRID_OV_IGPU"):
                if os.environ.get(flag) in ("0", "1"):
                    env[flag] = os.environ[flag]
            controls = bool({"ov", "ort"}.intersection(allowed)) and hybrid_profiles.supports_cpu_policy(plugin)
            if controls:
                env.update(hybrid_profiles.cpu_options(native))
            if "ov" in allowed:
                plan = os.environ.get("VC_HYBRID_OV_CPU_PLAN")
                if controls and plan in ("off", "tiles", "polyphase", "both", "floatdecoder", "floatcontent"):
                    env["VC_HYBRID_OV_CPU_PLAN"] = plan
                history = "1" if controls and native.get("cpuHistory") is True else "0"
                if os.environ.get("VC_HYBRID_OV_HISTORY", history) == "1":
                    env["VC_HYBRID_OV_HISTORY"] = "1"
                elif env.get("VC_HYBRID_OV_IGPU") == "1" and os.environ.get("VC_HYBRID_OV_HISTORY") == "0":
                    env["VC_HYBRID_OV_HISTORY"] = "0"
                cache = os.environ.get("VC_HYBRID_OV_CACHE_DIR", "")
                if Path(cache).is_absolute() and not cache.startswith(("//", "\\\\")):
                    env["VC_HYBRID_OV_CACHE_DIR"] = cache
                    limit = os.environ.get("VC_HYBRID_OV_CACHE_MB", "")
                    if limit.isascii() and limit.isdigit() and len(limit) <= 6:
                        env["VC_HYBRID_OV_CACHE_MB"] = limit
        cuda = variant in offline.HYBRID_CUDA_VARIANTS and ("torch" in allowed or "ort" in allowed or "rtx" in allowed)
        torch_worker = variant in offline.HYBRID_TORCH_VARIANTS
        if torch_worker and "ort" in allowed and not env.get("HYBRID_CUDA_DLL_DIR"):
            # ORT can preload the CUDA libraries from this exact managed venv.
            dlls = offline.worker_python(plugin).parents[1] / "Lib/site-packages/torch/lib"
            if (dlls / "cudnn64_9.dll").is_file():
                env["HYBRID_CUDA_DLL_DIR"] = str(dlls)
        # Source builds may already have the CUDA libraries used by VCC.
        # Only reuse them in this checkout. Never import torch into the Host.
        if (variant != "rtx-only" and not torch_worker and cuda and data == ROOT / ".runtime/offline"
                and not env.get("HYBRID_CUDA_DLL_DIR") and not shutil.which("cudnn64_9.dll")):
            dlls = ROOT / ".venv/Lib/site-packages/torch/lib"
            if (dlls / "cudnn64_9.dll").is_file() and any(
                    (dlls / f"cudart64_{version}.dll").is_file() for version in (12, 13)):
                env["HYBRID_CUDA_DLL_DIR"] = str(dlls)
        if variant == "rtx-only":
            if "1" in (policy or "") or accel != "graph":
                raise ValueError("TensorRT-RTX requires CUDA and graph execution at all three stages")
        elif (offline.worker_dir(plugin) / "prepare.py").is_file():
            exporter = ((str(offline.worker_python(plugin)), str(plugin / "server"))
                        if torch_worker else _hybrid_exporter(data))
            if exporter:
                env["VC_HYBRID_EXPORT_PYTHON"], env["VC_HYBRID_EXPORT_SERVER"] = exporter
        if accel != "off" and cuda:
            env["VC_HYBRID_ACCEL"] = accel
            if (not checking and torch_worker and "torch" in allowed and accel == "graph"
                    and (policy is None or set(policy) <= {"2", "3"})):
                if pitch_batch and hybrid_profiles.supports_pitch_batch(plugin):
                    env["VC_HYBRID_PITCH_BATCH"] = "1"
                for flag in ("VC_HYBRID_GROUPED", "VC_HYBRID_A_UNFOLD"):
                    if os.environ.get(flag) in ("0", "1"):
                        env[flag] = os.environ[flag]
        if policy is not None:
            if not (offline.worker_dir(plugin) / "policy.py").is_file():
                raise ValueError("Hybrid execution policy requires a newer engine package")
            if len(policy) != 3 or not set(policy) <= set("123"):
                raise ValueError("Invalid Hybrid device policy")
            if not isinstance(ov_mask, str) or len(ov_mask) != 3 or not set(ov_mask) <= set("01"):
                raise ValueError("Invalid OpenVINO GPU policy")
            if rocm == "1" and "ort" in allowed and (offline.worker_dir(plugin) / "rocm.py").is_file():
                env["VC_HYBRID_ROCM"] = "1"
                if os.environ.get("VC_HYBRID_HIP_GRAPH") == "1":
                    env["VC_HYBRID_HIP_GRAPH"] = "1"
            if "ov" in allowed and (offline.worker_dir(plugin) / "ov_gpu.py").is_file():
                env["VC_HYBRID_OV_GPU"] = ov_mask
                if npu == "1":
                    env["VC_HYBRID_NPU"] = "1"
            if not cuda:
                if "2" in policy:
                    raise ValueError("CUDA is required by the execution policy")
                policy = "111"
            warm_profiles = "" if checking else os.environ.get("VC_HYBRID_WARM_PROFILES", "")
            if warm_profiles:
                names = warm_profiles.split(",")
                if len(names) > 3 or len(set(names)) != len(names) or not all(names):
                    raise ValueError("Invalid VC_HYBRID_WARM_PROFILES")
            env.update(VC_HYBRID_POLICY=policy, VC_HYBRID_METRICS=os.environ.get("VC_HYBRID_METRICS", "0"),
                       VC_HYBRID_WARM_PROFILES=warm_profiles)
            # Worker resolves permissions against actual hardware before loading a model.
            if cuda and "1" not in policy:
                prefs["hybrid_profile"] = "cuda-all"
            elif runtime_policy:
                prefs["hybrid_profile"] = "cpu" if "ov" in allowed else "ort" if "ort" in allowed else "cuda-all"
            else:
                prefs["hybrid_profile"] = prefs["hybrid_profiles"][0]
            if not checking and controls and not prefs["hybrid_profile_saved"]:
                env["VC_HYBRID_CPU_DEFAULT"] = "g"
            # Legacy workers ignore this hint. The worker checks the actual slot before choosing E.
            if prefs["hybrid_profile"] == "cuda-all" and accel == "graph" and not prefs["hybrid_profile_saved"]:
                env["VC_HYBRID_PREFER_QUALITY"] = "1"
        elif prefs["hybrid_profile_invalid"]:
            raise ValueError("Invalid Hybrid profile. Select a supported profile.")
        env["VC_HYBRID_PROFILE"] = prefs["hybrid_profile"]
        parallel = "threads" if policy else os.environ.get("VC_HYBRID_PARALLEL")
        if (policy or prefs["hybrid_profile"] == "cuda-vec") and parallel:
            if parallel not in ("serial", "threads", "streams"):
                raise ValueError("Invalid VC_HYBRID_PARALLEL mode")
            env["VC_HYBRID_PARALLEL"] = parallel
            warm = "" if checking else os.environ.get("VC_HYBRID_WARM_SLOTS", "").strip()
            if warm and parallel in ("threads", "serial"):
                slots = [part.strip() for part in warm.split(",")]
                if (len(slots) > 4 or not all(part.isascii() and part.isdecimal()
                        and len(part) <= 3 and int(part) < 500 for part in slots)
                        or len(set(map(int, slots))) != len(slots)):
                    raise ValueError("Invalid VC_HYBRID_WARM_SLOTS")
                env["VC_HYBRID_WARM_SLOTS"] = ",".join(slots)
    for key, name in (("NUMBA_CACHE_DIR", "numba"), ("MPLCONFIGDIR", "matplotlib"),
                      ("TORCH_HOME", "torch"), ("HF_HOME", "hf"), ("TEMP", "tmp"),
                      ("TMP", "tmp"), ("CUDA_CACHE_PATH", "cuda")):
        folder = data / "cache" / name
        folder.mkdir(parents=True, exist_ok=True)
        env[key] = str(folder)
    env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
               PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    return env


def _command(data, plugin, port, instance):
    frontend = data / "state/empty-web"
    frontend.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-s", "-B", "-u", "-m", "host", "--port", str(port),
           "--instance-id", instance, "--data-dir", str(data / "server"),
           "--pretrain-dir", str(data / "resources/pretrain"), "--frontend-dir", str(frontend)]
    if plugin is None:
        # No implicitly discovered server/worker.json in user data.
        return cmd + ["--unconfigured"]
    return cmd + ["--plugin-dir", str(offline.worker_dir(plugin)),
                  "--worker-python", str(offline.worker_python(plugin))]


def _status(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        conn.request("GET", "/api/v1/status")
        response = conn.getresponse()
        data = json.loads(response.read(262144))
        if (response.status == 200 and isinstance(data, dict) and data.get("service_id") == SERVICE
                and data.get("api_version") == 1 and isinstance(data.get("worker"), dict)):
            return data
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    raise RuntimeError(f"Host unavailable on 127.0.0.1:{port}")


def _wait(port, instance, proc, *, require_worker=False, timeout=140):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Host exited ({proc.returncode}). Check the launcher log.")
        try:
            info = _status(port)
        except RuntimeError:
            time.sleep(.2)
            continue
        if info.get("instance_id") != instance:
            raise RuntimeError(f"Port {port} belongs to another Host")
        worker = info["worker"]
        if worker["state"] not in ("starting", "stopping"):
            if require_worker and worker["state"] != "ready":
                raise RuntimeError(f"Worker failed to start ({worker.get('error') or worker['state']})")
            return info
        time.sleep(.25)
    raise TimeoutError("Host startup timed out")


@contextmanager
def _host(root, data, plugin, port, instance, log, *, checking=False, lan=None):
    cmd = _command(data, plugin, port, instance)
    if lan and lan["ip"]:
        cmd += ["--managed-lan", "--lan-ip", lan["ip"]]
        if lan["server_device"]:
            cmd.append("--lan-server-device")
        if not lan.get("https", True):
            cmd.append("--lan-http")
        if not lan.get("pairing", True):
            cmd.append("--lan-no-pairing")
        if lan.get("wan_host"):
            cmd.extend(["--wan-host", lan["wan_host"]])
        if lan.get("tls_cert"):
            cmd.extend(["--tls-cert", lan["tls_cert"], "--tls-key", lan["tls_key"]])
    env = _env(data, plugin, checking=checking)
    env["VC_CHECK_RVC_IMPORTS"] = "1" if checking else "0"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("ab") as stream:
        proc = subprocess.Popen([*cmd, "--watch-stdin"], cwd=root, env=env,
                                stdin=subprocess.PIPE, stdout=stream, stderr=subprocess.STDOUT,
                                creationflags=HIDDEN)
    try:
        yield proc
    finally:
        proc.stdin.close()
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            # Only this process handle belongs to the launcher. The Worker is in its Job.
            proc.kill()
            proc.wait()
            raise RuntimeError(f"Host shutdown timed out. See {log}")


def _probe(root, data, plugin):
    """Start with empty state. Neither the user's model nor audio devices are opened."""
    log = data / ".runtime/launcher/plugin-check.log"
    with tempfile.TemporaryDirectory(dir=data, prefix="probe-") as scratch:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        instance = str(uuid4())
        with _host(root, Path(scratch), plugin, port, instance, log, checking=True) as proc:
            state = _wait(port, instance, proc, require_worker=True)
            if (state["worker"].get("ipc_version") != 1 or "client_device" not in state["capabilities"]
                    or not any(e.get("engine_id") == offline.engine_id(plugin) and e.get("ready") for e in state["engines"])):
                raise RuntimeError(f"Incompatible Worker. See {log}")


def _activate(root, data, plan=None, *, rollback_engine=None, **tools):
    def check(plugin):
        _probe(root, data, plugin)

    if plan is None:
        return offline.rollback(data, check, rollback_engine)
    return offline.apply(data, plan, check, **tools)


def install(root: Path, package: Path, *, runtime=None):
    data = data_root(root)
    return _activate(root, data, offline.plan(data, package, root=root, runtime=runtime))


def rollback(root: Path, engine=None):
    return _activate(root, data_root(root), rollback_engine=engine)


def _result(ok, code, **fields):
    return {"schema_version": 1, "ok": ok, "code": code, "phase": "completed" if ok else "failed",
            "retryable": False, **fields}


def _operation(data, action, key=None):
    operation_id = str(UUID(key)) if key else str(uuid4())
    path = data / "state/operations" / (operation_id + ".json")
    _write(path, {"operation_id": operation_id, "phase": "running", "pid": os.getpid()}, replace=False)
    try:
        active = action()
        result = _result(True, "OK", operation_id=operation_id, component=active,
                         checks={"artifact_verified": "passed", "runtime_import_ok": "passed",
                                 "protocol_ready": "passed", "model_test_passed": "not_run"})
    except KeyboardInterrupt:
        result = _result(False, "INTERRUPTED", operation_id=operation_id)
    except Exception as exc:
        result = _result(False, "ACTIVATION_FAILED", operation_id=operation_id, message=str(exc))
    _write(path, result)
    return result


def _background_apply(data, plan, tools):
    # Preserve the reviewed plan even if its original file is later replaced.
    key = str(uuid4())
    path = data / "state/operations" / (key + ".json")
    snapshot = path.with_suffix(".plan")
    _write(snapshot, plan, replace=False)
    cmd = [sys.executable, "-s", "-B", str(Path(__file__).resolve()), "install", "apply",
           "--operation-id", key, "--plan", str(snapshot), "--data-dir", str(data), "--offline"]
    for option, value in tools.items():
        cmd.extend(("--" + option, str(value)))
    proc = subprocess.Popen(cmd, cwd=ROOT, env=_env(data), creationflags=HIDDEN,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    threading.Thread(target=proc.wait, daemon=True).start()
    while not path.exists():
        if proc.poll() is not None and not path.exists():
            raise RuntimeError("Cannot launch the installer")
        time.sleep(.05)
    return _result(True, "ACCEPTED", operation_id=key, phase="running")


def _wait_operation(data, key, timeout):
    path = data / "state/operations" / (str(UUID(key)) + ".json")
    deadline = time.monotonic() + timeout
    while True:
        receipt = _read(path)
        if receipt.get("operation_id") != key:
            raise ValueError("Operation ID mismatch")
        if receipt.get("phase") in ("completed", "failed"):
            return receipt
        import psutil
        if not psutil.pid_exists(receipt["pid"]):
            return _result(False, "INTERRUPTED", operation_id=key)
        if time.monotonic() >= deadline:
            raise TimeoutError("Operation has not finished")
        time.sleep(.25)


def _owner(data, port):
    return data / "state" / f"host-{port}.json"


def _signal(data, instance):
    return data / "state" / f"stop-{UUID(instance)}"


def _run(data, args):
    panel = os.getenv("VC_PANEL_PIPE") == "1"
    requested = os.getenv("VC_PANEL_INSTANCE") if panel else args.background_id
    instance = str(UUID(requested)) if requested else str(uuid4())
    with offline.lock(data):
        plugin = offline.active(data, verify=True)
        if args.lan_ip and not panel and not args.background_id:
            cmd = _command(data, plugin, args.port, instance)
            cmd += ["--lan-ip", args.lan_ip]
            if args.lan_server_device:
                cmd.append("--lan-server-device")
            subprocess.run(cmd, cwd=ROOT, env=_env(data, plugin), check=True)
            return
        lan = None
        if not args.local_only:
            lan = lan_control.read(data)
            if lan["ip"]:
                if lan["ip"] not in (lan_control.interfaces() if lan.get("wan_host") else lan_control.addresses()):
                    raise RuntimeError("Saved LAN address unavailable. Choose another address or local only.")
                if not plugin or offline.engine_id(plugin) not in ("vcc", "rvc-official"):
                    lan["server_device"] = False
            if args.expect_listener:
                saved = f'{lan["port"]},{lan["ip"] or "off"},{int(lan["server_device"])}'
                if extra := lan_control.revision(lan):
                    saved += "," + extra
                if saved != args.expect_listener:
                    raise RuntimeError("Network settings changed. Refresh the panel and review before starting.")
        log = data / ".runtime/launcher" / f"host-{args.port}.log"
        stop = threading.Event()

        def watch_input():
            try:
                os.read(sys.stdin.fileno(), 1)
            finally:
                stop.set()

        if not args.background_id:
            if not panel:
                print(f"Host 127.0.0.1:{args.port}   Enter to stop   {log}", flush=True)
            threading.Thread(target=watch_input, daemon=True).start()
        signal = _signal(data, instance)
        owner = _owner(data, args.port)
        try:
            with _host(ROOT, data, plugin, args.port, instance, log, lan=lan) as proc:
                if args.background_id:
                    _write(owner, {"instance": instance, "launcher_pid": os.getpid()})
                while proc.poll() is None:
                    if stop.wait(.25) or (args.background_id and signal.exists()):
                        return
                raise RuntimeError(f"Host exited ({proc.returncode}). See {log}")
        finally:
            if args.background_id:
                owner.unlink(missing_ok=True)
                signal.unlink(missing_ok=True)


def _start(data, port, *, local_only=False):
    instance = str(uuid4())
    log = data / ".runtime/launcher/background.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-s", "-B", str(Path(__file__).resolve()), "host", "run",
           "--background-id", instance, "--port", str(port), "--data-dir", str(data)]
    if local_only:
        cmd.append("--local-only")
    # This first hop is another vcctl. Validate only after it has locked and identified the plugin.
    env = _env(data)
    for name in ("POLICY", "RUNTIMES", "OV_GPU", "NPU", "ROCM", "HIP_GRAPH", "ACCEL", "PARALLEL",
                 "PITCH_BATCH", "PARALLEL_FRONT", "WARM_PROFILES", "WARM_SLOTS", "METRICS",
                 "RTX_DISK", "RTX_FAST", "RTX_RAM", "RTX_VRAM", "RTX_RAM_MIB", "RTX_VRAM_SECONDS", "PREDICT"):
        key = "VC_HYBRID_" + name
        if key in os.environ:
            env[key] = os.environ[key]
    with log.open("ab") as stream:
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=stream, stderr=subprocess.STDOUT, creationflags=HIDDEN)
    try:
        status = _wait(port, instance, proc)
        if status["worker"]["state"] not in ("absent", "ready"):
            raise RuntimeError(f"Worker failed to start. See {log.parent / f'host-{port}.log'}")
        # Embedded callers (e.g. a control panel) may outlive the detached Host.
        threading.Thread(target=proc.wait, daemon=True).start()
        return status
    except BaseException:
        if proc.poll() is None:
            _signal(data, instance).touch()
            proc.wait(timeout=35)
        raise


def _stop(data, port):
    path = _owner(data, port)
    owner = _read(path)
    instance = owner["instance"]
    if _status(port).get("instance_id") != instance:
        raise RuntimeError("The running Host is not owned by this launcher")
    # The background launcher still holds the log and data lock when it removes
    # the owner file. Older launchers only provided the instance identifier.
    launcher = None
    if os.name == "nt" and "launcher_pid" in owner:
        import psutil
        launcher = psutil.Process(owner["launcher_pid"])
    _signal(data, instance).touch()
    deadline = time.monotonic() + 35
    if launcher is not None:
        try:
            launcher.wait(timeout=35)
        except psutil.TimeoutExpired as exc:
            raise TimeoutError("Launcher shutdown pending") from exc
    while path.exists():
        if time.monotonic() > deadline:
            raise TimeoutError("Host shutdown pending")
        time.sleep(.2)


def _parser():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    common = argparse.ArgumentParser(add_help=False)
    for flag in ("--json", "--offline", "--no-input"):
        common.add_argument(flag, action="store_true")
    common.add_argument("--data-dir", type=Path)
    groups = parser.add_subparsers(dest="group", required=True)

    def command(name, action=None):
        if not action:
            return groups.add_parser(name, parents=[common])
        commands = groups.add_parser(name).add_subparsers(dest="action", required=True)
        return [commands.add_parser(key, parents=[common]) for key in action.split()]

    command("version")
    _, clean = command("storage", "scan clean")
    clean.add_argument("--token", required=True, help="Use the token from the latest storage scan")
    clean.add_argument("--scope", choices=("safe", "downloads", "unused", "gpu"), default="safe")
    _, settings = command("settings", "get set")
    _, network, *actions = command("lan", "get set pair rotate disconnect")
    for sub in (network, settings):
        sub.add_argument("--port", type=int)
        sub.add_argument("--ip", "--lan-ip", dest="ip")
        sub.add_argument("--lan", choices=("enabled", "disabled"))
        sub.add_argument("--server-device", choices=("on", "off"))
        sub.add_argument("--https", choices=("on", "off"))
        sub.add_argument("--pairing", choices=("on", "off"))
        for opt in ("--wan-host", "--tls-cert", "--tls-key"):
            sub.add_argument(opt, help="Use off to clear")
    for sub in actions:
        sub.add_argument("--port", type=int)
        sub.add_argument("--instance", type=UUID)
    for option in ("mode", "proxy", "python", "uv", "pypi"):
        settings.add_argument("--" + option)
    _, select, uninstall, profile, dependencies, _ = command("engines", "list select uninstall profile dependencies slots")
    dependencies.add_argument("engine", choices=offline.ENGINES)
    dependencies.add_argument("--expected", required=True)
    dependencies.add_argument("--progress-file", type=Path)
    dependencies.add_argument("--prepare", choices=("fixed", *offline.HYBRID_VARIANTS))
    profile.add_argument("profile", choices=("auto",) + hybrid_profiles.BASE + hybrid_profiles.CUDA,
                         help="Use auto to restore client selection on supported Hybrid packages.")
    for sub in (select, uninstall):
        sub.add_argument("engine", choices=offline.ENGINES)
    export, restore = command("bundle", "export import")
    export.add_argument("--out", type=Path, required=True)
    restore.add_argument("--package", type=Path, required=True)
    restore.add_argument("--sha256")
    converter = command("converter", "install")[0]
    converter.add_argument("--online", action="store_true")
    recipe_plan, recipe_fetch = command("recipes", "plan fetch")
    recipe_plan.add_argument("--choices", action="store_true")
    recipe_fetch.add_argument("--jobs", type=int, choices=(1, 2, 3), default=1)
    for sub in (recipe_plan, recipe_fetch):
        sub.add_argument("--package", type=Path, required=True)
        sub.add_argument("--variant", choices=hybrid_profiles.VARIANTS,
                         help="Select the optional runtime components for a Hybrid 1.3+ recipe")
        sub.add_argument("--wheel-dir", type=Path)
        sub.add_argument("--wheel-lock", type=Path)
        sub.add_argument("--online", action="store_true")
        sub.add_argument("--out", type=Path)
    recipe_fetch.add_argument("--plan", type=Path, required=True)
    tool_plan, tool_install, tool_fetch = command("tools", "plan install fetch")
    tool_plan.add_argument("tool", choices=("uv", "python"))
    tool_install.add_argument("tool", choices=("uv",))
    tool_fetch.add_argument("tool", choices=("python",))
    resource_plan, resource_install = command("resources", "plan install")
    for sub in (resource_plan, resource_install):
        sub.add_argument("name")
        sub.add_argument("--also", action="append", default=[], help="Additional required weight")
    resource_source = resource_install.add_mutually_exclusive_group()
    resource_source.add_argument("--online", action="store_true")
    resource_source.add_argument("--archive", type=Path)
    resource_source.add_argument("--generate", action="store_true", help="Prepare one Hybrid weight from its installed original")
    wheel, = command("packages", "fetch")
    wheel.add_argument("--lock", type=Path, required=True)
    wheel.add_argument("--filename", required=True)
    wheel.add_argument("--size", type=int, required=True)
    wheel.add_argument("--sha256", required=True)
    wheel.add_argument("--online", action="store_true")
    tool_fetch.add_argument("--online", action="store_true")
    for sub in (wheel, tool_plan, tool_install, tool_fetch):
        sub.add_argument("--source", help="Override the saved source for this resource")
    for sub in (wheel, tool_plan, tool_install, tool_fetch, resource_install, recipe_plan, recipe_fetch, converter):
        sub.add_argument("--progress-file", type=Path)
        sub.add_argument("--cancel-file", type=Path)
        sub.add_argument("--proxy", help="HTTP or HTTPS proxy URL (forces proxy-only mode)")
        sub.add_argument("--proxy-only", action="store_true", help="Require the configured proxy")
    source = tool_install.add_mutually_exclusive_group()
    source.add_argument("--online", action="store_true", help="Allow fetching missing tools")
    source.add_argument("--archive", type=Path, help="Use an existing pinned tool ZIP")
    command("doctor").add_argument("--quick", action="store_true", help="Read local state without rehashing the runtime")
    scan, = command("components", "scan")
    scan.add_argument("--path", type=Path, default=ROOT)
    plan, apply = command("install", "plan apply")
    plan.add_argument("--package", type=Path, required=True)
    plan.add_argument("--out", type=Path)
    plan.add_argument("--sha256", help="Trusted ZIP digest")
    plan.add_argument("--runtime", type=Path, help="Choose a matching offline runtime explicitly")
    plan.add_argument("--detect", choices=("auto", "hybrid-all"))
    plan.add_argument("--runtime-sha256", help="Trusted runtime ZIP digest")
    apply.add_argument("--dependency-of")
    apply.add_argument("--progress-file", type=Path)
    apply.add_argument("--plan", type=Path, required=True)
    apply.add_argument("--python", type=Path, help="Local fallback interpreter for offline wheels")
    apply.add_argument("--uv", type=Path, help="Local fallback uv executable for offline wheels")
    mode = apply.add_mutually_exclusive_group()
    mode.add_argument("--background", action="store_true")
    mode.add_argument("--operation-id", help=argparse.SUPPRESS)
    command("rollback").add_argument("--engine", choices=offline.ENGINES, help="Defaults to the active engine")
    wait, = command("operations", "wait")
    wait.add_argument("--id", required=True)
    wait.add_argument("--timeout", type=int, default=900)
    run, start, stop, status = command("host", "run start stop status")
    run.add_argument("--background-id", help=argparse.SUPPRESS)
    run.add_argument("--expect-listener", help=argparse.SUPPRESS)
    run.add_argument("--lan-ip")
    run.add_argument("--lan-server-device", action="store_true")
    for item in (run, start):
        item.add_argument("--local-only", action="store_true")
    verify = command("verify")
    verify.add_argument("--level", choices=("protocol",), default="protocol")
    for item in (run, start, stop, status, verify):
        item.add_argument("--port", type=int)
    return parser


class _ProgressLog:
    """Bounded, atomic UI snapshots. No URLs, command lines or proxy settings."""
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.state = dict(current=0, total=0, stage="prepare", item="", lines=[])
        self.updated = 0
        _write(path, {"current": 0, "total": 0}, replace=False)

    def update(self, stage="", item="", amount=(0, 0), active=""):
        with self.lock:
            if stage:
                self.state.update(stage=stage, item=item)
                lines = self.state["lines"]
                lines.append(f"{time.strftime('%H:%M:%S')}  [{stage}]  {item}")
                del lines[:-600]
            elif time.monotonic() - self.updated < .15:
                return
            if active:
                self.state.update(stage="download", item=active)
            self.state.update(current=amount[0], total=amount[1])
            try:
                _write(self.path, self.state)
            except PermissionError:
                return  # A Windows reader may still own the prior snapshot.
            self.updated = time.monotonic()


def _transfer_options(downloads, args):
    progress = getattr(args, "progress_file", None)
    cancel = getattr(args, "cancel_file", None)
    if not (progress or cancel):
        return {}
    journal = _ProgressLog(progress) if progress else None

    class FileTransfer(downloads.Transfer):
        def event(self, stage, item):
            if journal:
                journal.update(stage, item, self.progress)

        def check(self):
            if cancel and cancel.exists():
                self.cancelled.set()
            super().check()
            if journal:
                journal.update(amount=self.progress, active=getattr(self, "active", ""))

    return {"transfer": FileTransfer()}


def _configure_lan(data, args):
    old = lan_control.get(data)
    ip = old["ip"] if args.ip is None else ("" if args.ip == "off" else args.ip)
    if args.lan == "disabled":
        ip = ""
    elif args.lan == "enabled" and not ip:
        if len(old["addresses"]) != 1:
            raise ValueError("Choose one private IPv4 address with --ip")
        ip = old["addresses"][0]
    device = old["server_device"] if ip and ip == old["ip"] else False
    if args.server_device is not None:
        device = args.server_device == "on"
    port = args.port if args.port is not None else old["port"]
    options = {k: old[k] for k in lan_control.OPTIONS if k in old and ip and ip == old["ip"]}
    for key in lan_control.OPTIONS:
        value = getattr(args, key)
        if value is not None:
            options[key] = value == "on" if key in ("https", "pairing") else "" if value == "off" else value
    return lan_control.set_config(data, port, ip, device, **options)


def _warm_slots(data):
    """Read bounded local metadata without starting a Worker or loading weights."""
    root = data / "server/model_dir"
    if not offline._plain(data / "server", optional=True) or not offline._plain(root, optional=True):
        return []
    rows = []
    for folder in root.iterdir():
        key = folder.name
        if not key.isascii() or not key.isdecimal() or len(key) > 3 or str(int(key)) != key or int(key) >= 500:
            continue
        try:
            offline._plain(folder)
            path = folder / "params.json"
            if offline._plain(path).st_size > 1024 * 1024:
                continue
            info = json.loads(path.read_bytes())
            if not isinstance(info, dict) or info.get("voiceChangerType") != "RVC":
                continue
            model = info.get("modelFile")
            if not isinstance(model, str) or Path(model).name != model or ":" in model:
                continue
            kind = Path(model).suffix.lower()
            if kind not in (".pth", ".onnx") or not offline._plain(folder / model).st_size or not (folder / model).is_file():
                continue
            name = " ".join(str(info.get("name") or Path(model).stem).split())[:80]
            rows.append(dict(slot=int(key), name=name, format=kind[1:].upper()))
        except (OSError, ValueError, RecursionError):
            continue
    return sorted(rows, key=lambda row: row["slot"])


def _execute(args):
    if args.group == "version":
        return _result(True, "OK", launcher_api=1, worker_ipc=1, runtime=sys.version.split()[0])
    data = args.data_dir.resolve() if args.data_dir else data_root(ROOT)
    if args.group == "storage":
        if __package__:
            from . import storage
        else:
            import storage
        report = storage.manage(data, getattr(args, "token", None), getattr(args, "scope", "safe"))
        return _result(True, "OK", storage=report)
    if args.group == "engines":
        if args.action == "dependencies":
            if __package__:
                from . import recipes
            else:
                import recipes
            return _result(True, "OK", **recipes.installed_dependencies(
                data, args.engine, args.expected, prepare=args.prepare,
                report=_ProgressLog(args.progress_file).update if args.progress_file else None))
        if args.action == "profile":
            return _result(True, "OK", **hybrid_profiles.set_profile(data, args.profile))
        if args.action == "slots":
            return _result(True, "OK", slots=_warm_slots(data))
        if args.action == "list":
            return _result(True, "OK", engines=engines.list_engines(data))
        if args.action == "uninstall":
            return _result(True, "OK", component=engines.uninstall_engine(data, args.engine))
        return _operation(data, lambda: engines.select_engine(data, args.engine))
    if args.group == "bundle":
        if __package__:
            from . import bundle
        else:
            import bundle
        if args.action == "export":
            return _result(True, "OK", bundle=bundle.export(data, args.out))
        return _operation(data, lambda: bundle.restore(data, args.package, lambda path: _probe(ROOT, data, path),
                                                       root=ROOT, digest=args.sha256))
    if args.group == "lan":
        if args.action == "get":
            return _result(True, "OK", lan=lan_control.get(data))
        if args.action == "set":
            return _result(True, "OK", lan=_configure_lan(data, args))
        port = args.port if args.port is not None else lan_control.read(data)["port"]
        if not 1 <= port <= 65535:
            raise ValueError("Invalid port")
        instance = str(args.instance or UUID(_status(port)["instance_id"]))
        return _result(True, "OK", **lan_control.command(data, args.action, port, instance))
    if args.group == "settings":
        if __package__:
            from . import download_sources as sources
        else:
            import download_sources as sources
        if args.action == "get":
            net = sources.load(data)
        else:
            changes = {key: getattr(args, key) for key in ("mode", "proxy", "uv", "python", "pypi")
                       if getattr(args, key) is not None}
            if any(getattr(args, key) is not None for key in ("ip", "port", "lan", "server_device", *lan_control.OPTIONS)):
                if changes:
                    raise ValueError("Update download and listener settings separately")
                return _result(True, "OK", lan=_configure_lan(data, args))
            try:
                base = asdict(sources.load(data))
            except ValueError:
                if "mode" not in changes:
                    raise
                base = {}
            net = sources.Network(**{**base, **changes})
            net.client_options()
            sources.save(data, net)
        return _result(True, "OK", settings=asdict(net))
    if args.group in ("tools", "packages", "resources", "recipes", "converter"):
        if __package__:
            from . import downloads, download_sources
        else:
            import downloads
            import download_sources
        if args.group == "resources" and args.name.endswith(".pth"):
            if args.also:
                raise ValueError("Prepare one optional weight at a time")
            if args.action == "plan":
                return _result(True, "OK", plan=hybrid_weights.plan(data, args.name))
        if args.group == "resources" and args.action == "plan":
            if args.also:
                plans = downloads.resource_plans(data, [args.name, *args.also])
                return _result(True, "OK", plans=plans)
            return _result(True, "OK", plan=downloads.resource_plan(data, args.name))
        family = args.tool if args.group == "tools" else "pypi"
        network = download_sources.load(data).override(family, getattr(args, "source", None), args.proxy, args.proxy_only)
        if args.offline and getattr(args, "online", False):
            raise ValueError("--offline and --online cannot be combined")
        try:
            extra = _transfer_options(downloads, args)
            if extra:
                extra["transfer"].check()
            if args.group == "converter":
                if __package__:
                    from . import converter_env
                else:
                    import converter_env
                return _result(True, "OK", **converter_env.install(data, network, online=args.online, **extra))
            if args.group == "recipes":
                if __package__:
                    from . import recipes
                else:
                    import recipes
                options = dict(wheel_dir=args.wheel_dir, wheel_lock=args.wheel_lock,
                               network=network, online=args.online, **extra)
                if args.variant is not None:
                    options["variant"] = args.variant
                package = args.package.absolute()
                if args.action == "plan":
                    plan = recipes.plan(data, package, **options)
                    if args.out:
                        _write(args.out, dict(data_dir=str(data), plan=plan), replace=False)
                    if args.choices:
                        return _result(True, "OK", plan=plan, packages=recipes.choices(plan["engine"], plan["version"]))
                    return _result(True, "OK", plan=plan)
                raw = args.plan.read_bytes()
                if len(raw) > 4 * 1024**2:
                    raise ValueError("Recipe plan is too large")
                saved = offline._json(raw)
                if saved.get("data_dir") != str(data) or not isinstance(saved.get("plan"), dict):
                    raise ValueError("Invalid recipe plan")
                if args.jobs > 1:
                    options["jobs"] = args.jobs
                result = recipes.fetch(data, package, plan=saved["plan"], output=args.out, **options)
                return _result(True, "OK", recipe=result, package=str(result["output"]))
            if args.group == "resources":
                if args.name.endswith(".pth"):
                    item = hybrid_weights.install(data, args.name, generate=args.generate,
                                                  online=args.online, network=network, archive=args.archive, **extra)
                    return _result(True, "OK", resource=item)
                if args.generate:
                    raise ValueError("Only optional Hybrid weights can be generated")
                if args.also:
                    items = downloads.install_resources(data, [args.name, *args.also], online=args.online,
                                                       network=network, archive=args.archive, **extra)
                    return _result(True, "OK", resources=items)
                item = downloads.install_resource(data, args.name, online=args.online,
                                                  network=network, archive=args.archive, **extra)
                return _result(True, "OK", resource=item)
            if family == "uv":
                if args.action == "plan":
                    return _result(True, "OK", plan=downloads.uv_plan(ROOT, data, network))
                tool = downloads.install_uv(ROOT, data, online=args.online, archive=args.archive,
                                            network=network, **extra)
                return _result(True, "OK", tool=tool)
            if family == "python":
                asset = downloads.python_archive(network)
            else:
                asset = downloads.locked_wheel(network, args.lock, args.filename, args.size, args.sha256)
            if args.action == "plan":
                return _result(True, "OK", plan=dict(url=asset.sources[0], sha256=asset.digest,
                                                     size=asset.size, mode=network.mode))
            with offline.lock(data):
                path, source = downloads.acquire(data, asset, network=network, online=args.online, **extra)
            return _result(True, "OK", path=str(path), sha256=asset.digest, source=source,
                           url=asset.sources[0], mode=network.mode)
        except (KeyboardInterrupt, downloads.Cancelled):
            return _result(False, "CANCELLED", phase="cancelled", retryable=True)
    if args.group == "components":
        packages = offline.scan(args.path.resolve(), data, tools_root=ROOT)
        try:
            active = offline.status(data)["engine_id"]
        except (ValueError, OSError):
            active = ""  # A broken registry must not block local package discovery.
        return _result(True, "OK", packages=engines.ordered_packages(packages, active))
    if args.group == "doctor":
        if __package__:
            from . import offline_tools
        else:
            import offline_tools
        uv_ready = any(path.is_file() for path in offline_tools.managed_paths(ROOT, data)["uv"])
        component = offline.status(data)
        if component["version"]:
            offline.active(data, verify=not args.quick)
        return _result(True, "OK", verified=bool(component["version"] and not args.quick), data_dir=str(data), component=component,
                       uv_ready=uv_ready, pth_export=(component.get("hybrid_variant") in (*offline.HYBRID_TORCH_VARIANTS, "rtx-only")
                                                      or bool(_hybrid_exporter(data))),
                       runtime=sys.executable, **_installed_resources(data, component),
                       free_bytes=shutil.disk_usage(next(p for p in (data, *data.parents) if p.exists())).free)
    if args.group == "operations":
        return _wait_operation(data, args.id, args.timeout)
    if args.group == "rollback":
        return _operation(data, lambda: _activate(ROOT, data, rollback_engine=args.engine))
    if args.group == "install":
        if args.action == "plan":
            package = args.package.absolute()
            plan = offline.plan(data, package, root=ROOT, runtime=args.runtime, detect=args.detect)
            selectable = plan.pop("selectable", False)
            extra = {}
            if args.detect:
                extra["selectable"] = selectable
                if plan.get("runtime_state") in ("recipe", "wheels"):
                    paths = offline._tools().managed_paths(ROOT, data)
                    extra["missing_tools"] = [key for key, candidates in paths.items()
                                              if not any(p.is_file() for p in candidates)]
            if args.sha256 and plan["sha256"] != args.sha256.lower():
                raise ValueError("Package SHA-256 mismatch")
            if args.runtime_sha256 and (plan.get("runtime_state") != "available"
                    or plan["runtime"]["sha256"] != args.runtime_sha256.lower()):
                raise ValueError("Runtime SHA-256 mismatch or no runtime package selected")
            if plan.get("runtime_state") == "recipe":
                return _result(True, "OK", plan=plan, **extra)
            if args.out:
                _write(args.out, {"data_dir": str(data), "plan": plan}, replace=False)
            return _result(True, "OK", plan=plan, **extra,
                           **_resource_options(data, plan.get("resources", offline.V1_RESOURCES)))
        saved = _read(args.plan)
        if (not isinstance(saved.get("data_dir"), str) or Path(saved["data_dir"]).resolve() != data
                or not isinstance(saved.get("plan"), dict)):
            raise ValueError("The installation plan belongs to another directory or is invalid")
        tools = {key: getattr(args, key) for key in ("python", "uv") if getattr(args, key)}
        if any(not path.is_absolute() for path in tools.values()):
            raise ValueError("--python and --uv require absolute paths")
        if args.dependency_of:
            tools["dependency-of"] = args.dependency_of
        if args.progress_file:
            tools["progress-file"] = args.progress_file.absolute()
        if args.background:
            return _background_apply(data, saved, tools)
        if args.dependency_of:
            tools["dependency_of"] = tools.pop("dependency-of")
        if args.progress_file:
            tools["report"] = _ProgressLog(tools.pop("progress-file")).update
        return _operation(data, lambda: _activate(ROOT, data, saved["plan"], **tools), args.operation_id)
    if args.port is None:
        args.port = lan_control.read(data)["port"]
    if not 1 <= args.port <= 65535:
        raise ValueError("Port must be between 1 and 65535")
    if args.group == "verify":
        state = _status(args.port)
        if state["worker"].get("state") != "ready" or state["worker"].get("ipc_version") != 1:
            return _result(False, "WORKER_UNAVAILABLE", worker=state["worker"])
        return _result(True, "OK", instance=state["instance_id"], worker=state["worker"],
                       model_ready=state.get("model", {}).get("ready"))
    if args.action == "run":
        if args.local_only and args.lan_ip:
            raise ValueError("Choose either --local-only or --lan-ip")
        if args.json or args.no_input:
            raise ValueError("Use host start for non-interactive or JSON output")
        if args.lan_server_device and not args.lan_ip:
            raise ValueError("--lan-server-device requires --lan-ip")
        _run(data, args)
    elif args.action == "stop":
        _stop(data, args.port)
    else:
        info = _start(data, args.port, local_only=args.local_only) if args.action == "start" else _status(args.port)
        return _result(True, "OK", status=info)
    return _result(True, "OK")


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        # Take the application lease even with --data-dir outside the install.
        # Windows denies the updater's exclusive handle while any CLI task runs.
        lease = ROOT / ".desktop/app.lock"
        with ExitStack() as stack:
            if os.name == "nt" and lease.exists():
                stack.enter_context(lease.open("rb"))
                if (lease.parent / "rollback.json").exists():
                    raise RuntimeError("Incomplete update. Open the Server launcher to recover.")
            result = _execute(args)
    except Exception as exc:
        result = _result(False, "COMMAND_FAILED", message=str(exc))
    print(json.dumps(result, ensure_ascii=args.json, indent=None if args.json else 2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
