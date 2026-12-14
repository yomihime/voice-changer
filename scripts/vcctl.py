"""Offline portable launcher. All package imports are explicit local operations."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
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
    from . import offline
else:
    import offline

ROOT = Path(__file__).resolve().parents[1]
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SERVICE = "voice-changer-host"


def data_root(root: Path) -> Path:
    """Use a portable layout unless the application directory is read-only."""
    root = root.resolve()
    if root == ROOT and not (root / "_runtime/python.exe").is_file():
        return root / ".runtime/offline"
    try:
        with tempfile.TemporaryFile(dir=root):
            return root
    except PermissionError:
        if (root / "state/active.json").exists():
            raise RuntimeError("The existing data directory is read-only. Choose a writable copy.")
        name = hashlib.sha256(str(root).casefold().encode()).hexdigest()[:12]
        return Path(os.environ["LOCALAPPDATA"]) / "VoiceChanger" / name


def _resources(data, names):
    return [name for name in names
            if not (data / "resources/pretrain" / name).is_file()]


def components(root: Path, package=None) -> dict:
    data = data_root(root)
    state = offline.status(data)
    return dict(state, packages=offline.scan(root, data, package), data_dir=str(data),
                missing_resources=_resources(data, state["resources"]))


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


def _env(data):
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "VC_PANEL_")) and k.upper() != "VIRTUAL_ENV"}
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
    return cmd + ["--plugin-dir", str(plugin / "server"),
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
                raise RuntimeError(f"VCC failed to start ({worker.get('error') or worker['state']})")
            return info
        time.sleep(.25)
    raise TimeoutError("Host startup timed out")


@contextmanager
def _host(root, data, plugin, port, instance, log, *, checking=False):
    cmd = _command(data, plugin, port, instance)
    env = _env(data)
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
                    or not any(e.get("engine_id") == "vcc" and e.get("ready") for e in state["engines"])):
                raise RuntimeError(f"Incompatible VCC Worker. See {log}")


def _activate(root, data, plan=None, **tools):
    def check(plugin):
        _probe(root, data, plugin)

    if plan is None:
        return offline.rollback(data, check)
    return offline.apply(data, plan, check, **tools)


def install(root: Path, package: Path, *, runtime=None):
    data = data_root(root)
    return _activate(root, data, offline.plan(data, package, root=root, runtime=runtime))


def rollback(root: Path):
    return _activate(root, data_root(root))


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
        if args.lan_ip:
            if panel or args.background_id or args.no_input or args.json:
                raise ValueError("LAN pairing requires a foreground terminal")
            cmd = _command(data, plugin, args.port, instance)
            cmd += ["--lan-ip", args.lan_ip]
            if args.lan_server_device:
                cmd.append("--lan-server-device")
            subprocess.run(cmd, cwd=ROOT, env=_env(data), check=True)
            return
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
            with _host(ROOT, data, plugin, args.port, instance, log) as proc:
                if args.background_id:
                    _write(owner, {"instance": instance})
                while proc.poll() is None:
                    if stop.wait(.25) or (args.background_id and signal.exists()):
                        return
                raise RuntimeError(f"Host exited ({proc.returncode}). See {log}")
        finally:
            if args.background_id:
                owner.unlink(missing_ok=True)
                signal.unlink(missing_ok=True)


def _start(data, port):
    instance = str(uuid4())
    log = data / ".runtime/launcher/background.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-s", "-B", str(Path(__file__).resolve()), "host", "run",
           "--background-id", instance, "--port", str(port), "--data-dir", str(data)]
    with log.open("ab") as stream:
        proc = subprocess.Popen(cmd, cwd=ROOT, env=_env(data), stdin=subprocess.DEVNULL,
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
    _signal(data, instance).touch()
    deadline = time.monotonic() + 35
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
    command("doctor")
    scan, = command("components", "scan")
    scan.add_argument("--path", type=Path, default=ROOT)
    plan, apply = command("install", "plan apply")
    plan.add_argument("--package", type=Path, required=True)
    plan.add_argument("--out", type=Path)
    plan.add_argument("--sha256", help="Trusted ZIP digest")
    plan.add_argument("--runtime", type=Path, help="Choose a matching offline runtime explicitly")
    plan.add_argument("--runtime-sha256", help="Trusted runtime ZIP digest")
    apply.add_argument("--plan", type=Path, required=True)
    apply.add_argument("--python", type=Path, help="Local fallback interpreter for offline wheels")
    apply.add_argument("--uv", type=Path, help="Local fallback uv executable for offline wheels")
    mode = apply.add_mutually_exclusive_group()
    mode.add_argument("--background", action="store_true")
    mode.add_argument("--operation-id", help=argparse.SUPPRESS)
    command("rollback")
    wait, = command("operations", "wait")
    wait.add_argument("--id", required=True)
    wait.add_argument("--timeout", type=int, default=900)
    run, start, stop, status = command("host", "run start stop status")
    run.add_argument("--background-id", help=argparse.SUPPRESS)
    run.add_argument("--lan-ip")
    run.add_argument("--lan-server-device", action="store_true")
    verify = command("verify")
    verify.add_argument("--level", choices=("protocol",), default="protocol")
    for item in (run, start, stop, status, verify):
        item.add_argument("--port", type=int, default=18888)
    return parser


def _execute(args):
    if args.group == "version":
        return _result(True, "OK", launcher_api=1, worker_ipc=1, runtime=sys.version.split()[0])
    data = args.data_dir.resolve() if args.data_dir else data_root(ROOT)
    if args.group == "components":
        return _result(True, "OK", packages=offline.scan(args.path.resolve(), data, tools_root=ROOT))
    if args.group == "doctor":
        component = offline.status(data)
        if component["version"]:
            offline.active(data, verify=True)
        return _result(True, "OK", data_dir=str(data), component=component,
                       runtime=sys.executable, missing_resources=_resources(data, component["resources"]),
                       free_bytes=shutil.disk_usage(next(p for p in (data, *data.parents) if p.exists())).free)
    if args.group == "operations":
        return _wait_operation(data, args.id, args.timeout)
    if args.group == "rollback":
        return _operation(data, lambda: _activate(ROOT, data))
    if args.group == "install":
        if args.action == "plan":
            plan = offline.plan(data, args.package.absolute(), root=ROOT, runtime=args.runtime)
            if args.sha256 and plan["sha256"] != args.sha256.lower():
                raise ValueError("Package SHA-256 mismatch")
            if args.runtime_sha256 and (plan.get("runtime_state") != "available"
                    or plan["runtime"]["sha256"] != args.runtime_sha256.lower()):
                raise ValueError("Runtime SHA-256 mismatch or no runtime package selected")
            if args.out:
                _write(args.out, {"data_dir": str(data), "plan": plan}, replace=False)
            return _result(True, "OK", plan=plan,
                           missing_resources=_resources(data, plan.get("resources", offline.V1_RESOURCES)))
        saved = _read(args.plan)
        if (not isinstance(saved.get("data_dir"), str) or Path(saved["data_dir"]).resolve() != data
                or not isinstance(saved.get("plan"), dict)):
            raise ValueError("The installation plan belongs to another directory or is invalid")
        tools = {key: getattr(args, key) for key in ("python", "uv") if getattr(args, key)}
        if any(not path.is_absolute() for path in tools.values()):
            raise ValueError("--python and --uv require absolute paths")
        if args.background:
            return _background_apply(data, saved, tools)
        return _operation(data, lambda: _activate(ROOT, data, saved["plan"], **tools), args.operation_id)
    if not 1 <= args.port <= 65535:
        raise ValueError("Port must be between 1 and 65535")
    if args.group == "verify":
        state = _status(args.port)
        if state["worker"].get("state") != "ready" or state["worker"].get("ipc_version") != 1:
            return _result(False, "WORKER_UNAVAILABLE", worker=state["worker"])
        return _result(True, "OK", instance=state["instance_id"], worker=state["worker"],
                       model_ready=state.get("model", {}).get("ready"))
    if args.action == "run":
        if args.json or args.no_input:
            raise ValueError("Use host start for non-interactive or JSON output")
        if args.lan_server_device and not args.lan_ip:
            raise ValueError("--lan-server-device requires --lan-ip")
        _run(data, args)
    elif args.action == "stop":
        _stop(data, args.port)
    else:
        info = _start(data, args.port) if args.action == "start" else _status(args.port)
        return _result(True, "OK", status=info)
    return _result(True, "OK")


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        result = _execute(args)
    except Exception as exc:
        result = _result(False, "COMMAND_FAILED", message=str(exc))
    print(json.dumps(result, ensure_ascii=args.json, indent=None if args.json else 2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
