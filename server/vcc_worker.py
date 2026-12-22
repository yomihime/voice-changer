"""Private VCC engine entry. Only the worker imports the inference stack."""

import asyncio
import importlib
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import threading
import time


def join_job(name):
    # Join from the running interpreter. A Windows venv launcher can have a
    # different PID, so attaching the launcher's PID alone isn't sufficient.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenJobObjectW.restype = wintypes.HANDLE
    kernel.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel.OpenJobObjectW(1, False, name)  # JOB_OBJECT_ASSIGN_PROCESS
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(job)


def status(manager, engine_id="vcc"):
    # No slot reload, device enumeration, filenames, paths or exception text.
    voice = manager.voiceChanger
    info = voice.get_info() if voice is not None else {}
    pipeline = info.get("pipelineInfo") or {}
    runtime = manager.serverDevice.runtime_info()
    metrics = (
        "inferenceMetricsEpoch", "inferenceWindowSize", "inferenceCount",
        "inferenceFailureCount", "meanInferenceMs", "p50InferenceMs", "p95InferenceMs",
        "processCudaAllocatedMiB", "processCudaReservedMiB", "processCudaPeakAllocatedMiB",
    )
    return {
        "engine_id": engine_id,
        "ipc_version": 1,
        "capabilities": ["legacy_http", "socket_io", "client_device", "server_device", "pcm_v1"],
        "pid": os.getpid(),
        "model_management": {"version": 1},
        "model": {
            "slot": manager.settings.modelSlotIndex,
            "ready": pipeline.get("ready") if voice is not None else False,
            "backend": pipeline.get("backend"),
            "device": pipeline.get("device"),
            "error": "backend_error" if info.get("backendError") else None,
        },
        "server_device": {"requested": manager.serverDevice.settings.serverAudioStated != 0} | {
            key: runtime[key] for key in (
                "state", "active", "ownsAudio", "epoch", "queueDropCount", "queueUnderflowCount",
                "outputQueueBlocks", "monitorQueueBlocks", "queueCapacityBlocks",
                "callbackErrorCount", "loopErrorCount",
            )
        },
        "metrics": {
            **{key: pipeline.get(key) for key in metrics},
            "workerCpuSeconds": time.process_time(),
        },
    }


def load_vcc(config, engine_id="vcc"):
    # Bound CPU work for short streaming blocks and offline ONNX export.
    # Keep a user-provided OpenMP or MKL policy and the parent process intact.
    if "MKL_NUM_THREADS" not in os.environ:
        os.environ.setdefault("OMP_NUM_THREADS", str(min(os.cpu_count() or 1, 4)))
    base = Path(config["pretrain_dir"])
    weights = {
        "content_vec_500": "checkpoint_best_legacy_500.pt",
        "content_vec_500_onnx": "content_vec_500.onnx",
        "hubert_base": "hubert_base.pt",
        "hubert_base_jp": "rinna_hubert_base_jp.pt",
        "hubert_soft": "hubert/hubert-soft-0d54a1f4.pt",
        "whisper_tiny": "whisper_tiny.pt",
        "nsf_hifigan": "nsf_hifigan/model",
        "crepe_onnx_full": "crepe_onnx_full.onnx",
        "crepe_onnx_tiny": "crepe_onnx_tiny.onnx",
        "rmvpe": "rmvpe.pt",
        "rmvpe_onnx": "rmvpe.onnx",
        "rvc_upstream_hubert": "rvc-upstream-hubert-base",
    }
    # The public port is the origin seen by legacy HTTP and Socket.IO clients.
    sys.argv = [__file__, "--no-native-client", "--no-reload", "--skip-downloads",
                "-p", str(config["public_port"])]
    if engine_id == "rvc-official":
        sys.argv.append("--official-only")
    for flag, filename in weights.items():
        sys.argv.extend(["--" + flag, str(base / filename)])

    if sys.platform == "win32" and engine_id == "vcc":
        # Initialize the CUDA and FAISS native libraries on the main thread
        # before MMVCServerSIO starts the device loop and restores a slot.
        importlib.import_module("torch")
        importlib.import_module("faiss")

    import MMVCServerSIO

    manager = MMVCServerSIO.voiceChangerManager
    # Loading the Legacy stack (including SciPy's native BLAS modules) from
    # a request thread after Beatrice inference can stall the Windows loader.
    # Import on the Worker main thread before serving a mixed library. This
    # neither selects a slot nor loads any additional model weights.
    if engine_id == "rvc-official":
        if os.environ.get("VC_CHECK_RVC_IMPORTS") == "1":
            from voice_changer.RVC.backend.upstream import load_upstream_module
            load_upstream_module("infer.rtrvc")
    elif os.environ.get("VC_CHECK_RVC_IMPORTS") == "1":
        # An empty library otherwise skips native dependencies used on first load.
        importlib.import_module("voice_changer.RVC.backend.legacy")
        if (Path(__file__).parent / "voice_changer/RVC/backend/rvcn.dll").is_file():
            importlib.import_module("voice_changer.RVC.backend.rvcn")._library()
    elif sys.platform == "win32" and any(
        slot.voiceChangerType == "RVC" for slot in manager.modelSlotManager.getAllSlotInfo()
    ):
        try:
            importlib.import_module("voice_changer.RVC.backend.legacy")
        except (ImportError, OSError) as exc:
            print(f"Legacy RVC preload unavailable: {exc}", file=sys.stderr)

    return MMVCServerSIO.app_socketio, manager, MMVCServerSIO.app_fastapi.state.audio


def main(engine_id="vcc"):
    # The startup reply has its own pipe. Redirect stdout before any library
    # imports, including native code which writes directly to file descriptor 1.
    reply = os.fdopen(os.dup(1), "w", encoding="ascii")
    os.dup2(2, 1)
    config = json.loads(sys.stdin.buffer.readline(16384))
    if config["ipc_version"] != 1 or config.get("engine_id", "vcc") != engine_id:
        raise SystemExit("Unsupported Host IPC")
    if sys.platform == "win32":
        join_job(config["job"])

    import uvicorn
    from starlette.datastructures import Headers
    from starlette.responses import JSONResponse, Response

    vcc, manager, audio = load_vcc(config, engine_id)
    from restapi.pcm import serve_audio
    from voice_changer.model_library import ModelLibrary

    library = ModelLibrary(manager)
    from restapi.shared_legacy import SharedLegacy
    shared = SharedLegacy(manager, audio, lambda owner: status(owner, engine_id))
    token = config["token"]
    sampling = asyncio.Lock()

    async def app(scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = Headers(scope=scope)
            if headers.get("x-vcc-ipc") != "1" or not secrets.compare_digest(
                headers.get("x-vcc-token", "").encode(), token.encode()
            ):
                if scope["type"] == "websocket":
                    return await send({"type": "websocket.close", "code": 1008})
                return await Response(status_code=403)(scope, receive, send)
            if "x-vcc-lane" in headers or scope["path"].startswith("/_vcc/session/"):
                return await shared(scope, receive, send)
            if scope["path"] == "/_vcc/audio" and scope["type"] == "websocket":
                if headers.get("x-vcc-control") != "pcm-v1" or not headers.get("x-vcc-lease"):
                    return await send({"type": "websocket.close", "code": 1008})
                return await serve_audio(audio, scope, receive, send)
            if scope["path"] == "/_vcc/models":
                if (scope.get("method") != "POST" or headers.get("x-vcc-control") != "models"
                        or not headers.get("x-vcc-lease")):
                    return await Response(status_code=403)(scope, receive, send)
                return await library.handle(scope, receive, send, headers["x-vcc-lease"])
            if scope["path"] == "/_vcc/status" and scope["type"] == "http":
                if headers.get("x-vcc-control") != "status":
                    return await Response(status_code=403)(scope, receive, send)
                if sampling.locked():
                    return await Response(status_code=503)(scope, receive, send)
                async with sampling:
                    snapshot = await asyncio.to_thread(status, manager, engine_id)
                    if shared.available(snapshot):
                        snapshot["shared_capacity"] = shared.capacity
                        shared.describe(snapshot)
                return await JSONResponse(snapshot)(scope, receive, send)
            scope["headers"] = [(k, v) for k, v in scope["headers"] if k != b"x-vcc-token"]
        await vcc(scope, receive, send)

    server = uvicorn.Server(uvicorn.Config(
        app, proxy_headers=False, access_log=False, log_level="warning",
        timeout_graceful_shutdown=2, ws_max_queue=2, ws_per_message_deflate=False,
    ))

    def watch_host():
        os.read(sys.stdin.fileno(), 1)
        server.should_exit = True

    threading.Thread(target=watch_host, daemon=True).start()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        with reply:
            print(json.dumps({"ipc_version": 1, "engine_id": engine_id, "pid": os.getpid(),
                              "port": listener.getsockname()[1]}), file=reply)
        try:
            server.run(sockets=[listener])
        finally:
            shared.executor.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    main()
