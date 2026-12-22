"""Run the local Host. Use --watch-stdin for a launcher-owned lifetime."""

import argparse
import asyncio
from contextlib import ExitStack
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
    cli.add_argument("--unconfigured", action="store_true", help="Run without plugin discovery")
    cli.add_argument("--lan", action="store_true", help="Prompt for a private IPv4 address for native HTTPS")
    cli.add_argument("--lan-ip", help="Bind the native listener to this local IPv4 address (private by default)")
    cli.add_argument("--wan-host", help="Allow Internet inference via this DNS name or public IPv4 (HTTPS + pairing)")
    cli.add_argument("--lan-no-pairing", action="store_true", help="Allow any client on the trusted private LAN")
    cli.add_argument("--lan-http", action="store_true", help="Use plaintext on a trusted LAN with --lan-no-pairing")
    cli.add_argument("--managed-lan", action="store_true", help=argparse.SUPPRESS)
    cli.add_argument("--tls-cert", type=Path, help="PEM chain with the advertised host in its SAN")
    cli.add_argument("--tls-key", type=Path, help="Private key for --tls-cert")
    cli.add_argument("--lan-server-device", action="store_true", help="Allow LAN control of server audio devices")
    args = cli.parse_args()
    if not 1 <= args.port <= 65535:
        cli.error("port must be between 1 and 65535")
    if bool(args.tls_cert) != bool(args.tls_key):
        cli.error("--tls-cert and --tls-key must be supplied together")
    if args.managed_lan and (not args.watch_stdin or not args.lan_ip or args.lan):
        cli.error("Managed LAN requires a launcher and explicit address")
    if args.lan or args.lan_ip is not None:
        from .lan import listener_address, wan_address
        if not args.managed_lan and not args.lan_no_pairing and not sys.stdout.isatty():
            cli.error("LAN mode requires an interactive console. Do not redirect the pairing token.")
        if args.lan_http and args.tls_cert:
            cli.error("HTTP cannot use TLS certificate options")
        try:
            args.wan_host = wan_address(args.wan_host) if args.wan_host is not None else ""
            args.lan_ip = listener_address(
                args.lan_ip if args.lan_ip is not None else input("Server IPv4 address: ").strip(),
                args.wan_host, not args.lan_http, not args.lan_no_pairing, args.lan_server_device)
        except (EOFError, ValueError) as exc:
            cli.error(str(exc) or "Missing LAN address")
    elif args.lan_server_device or args.tls_cert or args.wan_host is not None or args.lan_http or args.lan_no_pairing:
        cli.error("Remote options require --lan or --lan-ip")
    return Settings(
        str(args.instance_id), args.port, None if args.unconfigured else args.plugin_dir.resolve(),
        args.worker_python.absolute(), args.data_dir.resolve(),
        (args.pretrain_dir or args.plugin_dir / "pretrain").resolve(), args.frontend_dir.resolve(),
    ), args


async def serve(config, args):
    # Bind before importing anything in the worker or touching its data.
    with ExitStack() as stack:
        listener = stack.enter_context(socket.socket())
        listener.bind(("127.0.0.1", config.port))
        listener.listen()
        supervisor = Supervisor(config)
        async with httpx.AsyncClient(
            trust_env=False, timeout=httpx.Timeout(120, connect=3), follow_redirects=False,
        ) as client:
            gateway = Gateway(supervisor, client)
            server = uvicorn.Server(uvicorn.Config(
                gateway, lifespan="off", proxy_headers=False,
                access_log=False, log_level="warning", timeout_graceful_shutdown=3,
                ws_max_queue=2, ws_per_message_deflate=False,
            ))
            if args.lan_ip:
                from .lan import make_server
                remote = stack.enter_context(socket.socket())
                remote.bind((args.lan_ip, config.port))
                remote.listen()
                if getattr(args, "managed_lan", False):
                    from .lan_admin import owner
                    gateway.lan_control = stack.enter_context(owner(config.data_dir.parent, config.instance_id))
                lan = make_server(gateway, args)

            def watch_launcher():
                while os.read(sys.stdin.fileno(), 1024):
                    pass
                server.should_exit = True

            if args.watch_stdin:
                threading.Thread(target=watch_launcher, daemon=True).start()
            reaper = asyncio.create_task(gateway.reap_idle())
            try:
                if not args.no_worker:
                    await supervisor.control("start")
                if args.lan_ip:
                    async with asyncio.TaskGroup() as tasks:
                        tasks.create_task(lan.serve(sockets=[remote]))
                        try:
                            await server.serve(sockets=[listener])
                        finally:
                            lan.should_exit = True
                else:
                    await server.serve(sockets=[listener])
            finally:
                reaper.cancel()
                await asyncio.gather(reaper, return_exceptions=True)
                await supervisor.control("stop")


if __name__ == "__main__":
    asyncio.run(serve(*parse_args()))
