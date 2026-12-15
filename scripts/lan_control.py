"""Shared network preferences for the native, Qt and command-line launchers."""
import ipaddress
from pathlib import Path
import socket
import sys

if __package__:
    from . import offline
else:
    import offline

NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def addresses():
    import psutil
    stats = psutil.net_if_stats()
    found = set()
    for name, rows in psutil.net_if_addrs().items():
        if name not in stats or not stats[name].isup:
            continue
        for row in rows:
            if row.family == socket.AF_INET:
                ip = ipaddress.IPv4Address(row.address)
                if any(ip in network for network in NETWORKS):
                    found.add(ip)
    return list(map(str, sorted(found)))


def _validated(port, ip, device):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535")
    if not isinstance(ip, str) or (ip and not any(ipaddress.IPv4Address(ip) in net for net in NETWORKS)):
        raise ValueError("Choose a private IPv4 address")
    if type(device) is not bool or (device and not ip):
        raise ValueError("Server Device access requires LAN")
    return dict(port=port, ip=ip, server_device=device)


def read(data):
    offline._plain(data / "state", optional=True)
    raw = offline._read(data / "state/listener.json")
    if raw is None:
        return dict(port=18888, ip="", server_device=False, configured=False)
    item = offline._json(raw)
    return dict(**_validated(item.get("port"), item.get("ip"), item.get("server_device")), configured=True)


def get(data):
    try:
        prefs = read(data)
    except ValueError:
        # Leave the damaged file untouched until the user explicitly saves.
        prefs = dict(port=18888, ip="", server_device=False, configured=False, invalid=True)
    status = offline.status(data)
    supported = bool(status["version"]) and status["engine_id"] in ("vcc", "rvc-official")
    if not supported:
        prefs["server_device"] = False
    return dict(**prefs, addresses=addresses(), device_supported=supported)


def set_config(data, port, ip, server_device):
    prefs = _validated(port, ip, server_device)
    with offline.lock(data):
        state = get(data)
        if ip and ip not in state["addresses"]:
            raise ValueError("Selected private address is not available on this computer")
        if server_device and not state["device_supported"]:
            raise ValueError("This engine does not support Server Device")
        path = data / "state/listener.json"
        offline._plain(path, optional=True)
        offline._save(path, prefs)
        return dict(prefs, configured=True, addresses=state["addresses"], device_supported=state["device_supported"])


def command(data, action, port, instance):
    # A source or portable script can be invoked from any working directory.
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    from host.lan_admin import command as request
    return request(data, action, port, instance)
