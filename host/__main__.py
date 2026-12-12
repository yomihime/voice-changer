"""Run the local Host. Use --watch-stdin for a launcher-owned lifetime."""

import argparse
import asyncio
import os
from pathlib import Path
import socket
import sys
import threading
from uuid import UUID, uuid4

import httpx
import uvicorn

from .gateway import Gateway
from .supervisor import Settings, Supervisor


def parse_args():
    root = Path(__file__).resolve().parents[1]
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", "-p", type=int, default=18888)
    cli.add_argument("--instance-id", type=UUID, default=uuid4())
    cli.add_argument("--plugin-dir", type=Path, default=root / "server")
    cli.add_argument("--worker-python", type=Path, default=Path(sys.executable))
    cli.add_argument("--data-dir", type=Path, default=root / "server")
    cli.add_argument("--pretrain-dir", type=Path)
    cli.add_argument("--frontend-dir", type=Path, default=root / ".runtime/frontend")
    cli.add_argument("--watch-stdin", action="store_true")
    cli.add_argument("--no-worker", action="store_true", help="Discover metadata only")
    args = cli.parse_args()
    if not 1 <= args.port <= 65535:
        cli.error("port must be between 1 and 65535")
    return Settings(
        str(args.instance_id), args.port, args.plugin_dir.resolve(),
        args.worker_python.absolute(), args.data_dir.resolve(),
        (args.pretrain_dir or args.plugin_dir / "pretrain").resolve(), args.frontend_dir.resolve(),
    ), args


async def serve(config, args):
    # Bind before importing anything in the worker or touching its data.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", config.port))
        listener.listen()
        supervisor = Supervisor(config)
        async with httpx.AsyncClient(
            trust_env=False, timeout=httpx.Timeout(120, connect=3), follow_redirects=False,
        ) as client:
            server = uvicorn.Server(uvicorn.Config(
                Gateway(supervisor, client), lifespan="off", proxy_headers=False,
                access_log=False, log_level="warning", timeout_graceful_shutdown=3,
            ))

            def watch_launcher():
                while os.read(sys.stdin.fileno(), 1024):
                    pass
                server.should_exit = True

            if args.watch_stdin:
                threading.Thread(target=watch_launcher, daemon=True).start()
            try:
                if not args.no_worker:
                    await supervisor.control("start")
                await server.serve(sockets=[listener])
            finally:
                await supervisor.control("stop")


if __name__ == "__main__":
    asyncio.run(serve(*parse_args()))
