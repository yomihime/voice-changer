"""Supervise only our own loopback Host. The desktop client has an independent lifetime."""

import argparse
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid
import webbrowser

import manage
from server_gui.runtime import probe_endpoint


class PortConflict(RuntimeError):
    pass


def host_status(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/api/v1/status")
        response = connection.getresponse()
        if response.status != 200:
            return None
        status = json.loads(response.read(64 * 1024))
        if (isinstance(status, dict) and status.get("service_id") == "voice-changer-host"
                and type(status.get("api_version")) is int and status["api_version"] == 1
                and isinstance(status.get("instance_id"), str)
                and status["instance_id"] and isinstance(status.get("worker"), dict)
                and status["worker"].get("state") in ("absent", "stopped", "starting", "ready", "failed", "stopping")):
            return status
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    return None


def wait_for_host(port, instance_id, process=None, timeout=135, stop=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop is not None and stop.is_set():
            return
        if process is not None and process.poll() is not None:
            raise RuntimeError(f"Host exited during startup (code {process.returncode}).")
        status = host_status(port)
        if status:
            if status["instance_id"] != instance_id:
                raise PortConflict(f"Another Host took port {port}.")
            state = status["worker"]["state"]
            if state not in ("starting", "stopping"):
                print(f"Host ready. Worker: {state}.", flush=True)
                if state != "ready":
                    print(f"WARNING: Inference is unavailable. See http://127.0.0.1:{port}/api/v1/status "
                          "and the Host log. The Host remains available for diagnosis.", flush=True)
                return
        time.sleep(0.4)
    raise RuntimeError("Host/Worker startup timed out.")


def open_client(options):
    if options.browser:
        webbrowser.open(f"http://127.0.0.1:{options.port}/")
    elif options.client:
        subprocess.Popen(options.client, cwd=manage.ROOT, stdin=subprocess.DEVNULL)


def show_weight_guidance(data_dir):
    weights = data_dir / "pretrain"
    missing = []
    if not (weights / "hubert_base.pt").is_file():
        missing.append("Legacy: hubert_base.pt (content_vec_500.onnx alone is not supported)")
    if not (weights / "rmvpe.pt").is_file():
        missing.append("RMVPE: rmvpe.pt")
    if not all((weights / "rvc-upstream-hubert-base" / name).is_file()
               for name in ("config.json", "preprocessor_config.json", "pytorch_model.bin")):
        missing.append("Official: rvc-upstream-hubert-base/")
    if missing:
        print(f"Missing resources in {weights} (requirements depend on your model and detector):")
        for item in missing:
            print(f"  {item}")
        print("Host will not download weights. See docs/windows-setup.md.")
        print(r"For online setup, stop this Host first and run scripts\windows\start-windows.bat")
        print("This starts the compatibility Server and may download samples into server/.")
        if data_dir != manage.ROOT / "server":
            print("A custom -DataDir requires its own pretrain/ directory.")


def launch(options, stop=None):
    port = options.port
    status = host_status(port)
    if status:
        if options.data_dir:
            raise PortConflict(f"Port {port} is occupied. Choose a free port for -DataDir.")
        wait_for_host(port, status["instance_id"], stop=stop)
        print("Reusing existing Host. Stop it from its original launcher.")
        open_client(options)
        return
    endpoint = probe_endpoint(port)
    if endpoint.kind != "Closed":
        if endpoint.ready and not options.data_dir:
            print("Reusing existing direct Server. Stop it from its original launcher.")
            open_client(options)
            return
        raise PortConflict(f"Port {port} is occupied ({endpoint.kind}). Choose another -Port.")

    if stop is not None and stop.is_set():
        return
    manage.ensure_installed()
    if stop is not None and stop.is_set():
        return
    data_dir = (options.data_dir or manage.ROOT / "server").resolve()
    show_weight_guidance(data_dir)
    # The panel creates an ID for this launch only. A reused Host keeps its own ID.
    requested = os.environ.pop("VC_PANEL_INSTANCE", "") if stop is not None else ""
    instance_id = str(uuid.UUID(requested)) if requested else str(uuid.uuid4())
    command = [sys.executable, "-m", "host", "--port", str(port), "--instance-id", instance_id,
               "--watch-stdin", "--worker-python", sys.executable,
               "--data-dir", str(data_dir),
               "--frontend-dir", str(manage.RUNTIME / "frontend")]
    if options.data_dir:
        command.extend(["--pretrain-dir", str(data_dir / "pretrain")])
    log = manage.RUNTIME / "launcher" / f"host-{port}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    print(f"Starting Host. Log: {log}", flush=True)
    with log.open("ab") as stream:
        owner = subprocess.Popen(command, cwd=manage.ROOT, env=manage.launch_env(),
                                 stdin=subprocess.PIPE, stdout=stream, stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        wait_for_host(port, instance_id, owner, stop=stop)
        if stop is None:
            open_client(options)
            print("Closing the client leaves the server running.", flush=True)
            input("Press Enter here to stop this Host and its Worker.\n")
        else:
            while not stop.wait(0.5) and owner.poll() is None:
                pass
    finally:
        # Only the child we launched holds the read end. Never stop a process by port or PID.
        owner.stdin.close()
        try:
            code = owner.wait(timeout=30)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"Host shutdown timed out. See {log}") from error
    if code:
        raise RuntimeError(f"Host exited with code {code}. See {log}")


def watch_panel(stop):
    try:
        os.read(sys.stdin.fileno(), 1)
    finally:
        stop.set()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18888)
    parser.add_argument("--data-dir", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--browser", action="store_true")
    mode.add_argument("--client", nargs=argparse.REMAINDER)
    try:
        stop = None
        if os.environ.pop("VC_PANEL_PIPE", "") == "1":
            stop = threading.Event()
            threading.Thread(target=watch_panel, args=(stop,), daemon=True).start()
        launch(parser.parse_args(), stop)
    except (EOFError, KeyboardInterrupt):
        sys.exit(130)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(2 if isinstance(error, PortConflict) else 1)
