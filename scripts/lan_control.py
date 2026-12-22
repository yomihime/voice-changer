"""Shared network preferences for the native, Qt and command-line launchers."""
import hashlib
import ipaddress
import json
from pathlib import Path
import socket
import sys

if __package__:
    from . import offline
else:
    import offline

NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def interfaces():
    import psutil
    stats = psutil.net_if_stats()
    found = {}
    for name, rows in psutil.net_if_addrs().items():
        if name not in stats or not stats[name].isup:
            continue
        for row in rows:
            if row.family == socket.AF_INET:
                ip = ipaddress.IPv4Address(row.address)
                if any(ip in net for net in NETWORKS) or (ip.is_global and not ip.is_multicast):
                    found[str(ip)] = name
    return found


def addresses():
    return sorted((ip for ip in interfaces() if any(ipaddress.IPv4Address(ip) in net for net in NETWORKS)),
                  key=ipaddress.IPv4Address)


def _validated(port, ip, device, *, https=True, pairing=True, wan_host="", tls_cert="", tls_key=""):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535")
    if not all(isinstance(v, str) for v in (ip, wan_host, tls_cert, tls_key)):
        raise ValueError("Invalid listener address")
    if not all(type(v) is bool for v in (device, https, pairing)):
        raise ValueError("Invalid listener options")
    prefs = dict(port=port, ip=ip, server_device=device)
    if not ip:
        if device or wan_host or tls_cert or tls_key or not https or not pairing:
            raise ValueError("Remote options require a listener")
        return prefs
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    from host.lan import listener_address, wan_address
    if wan_host:
        prefs["wan_host"] = wan_address(wan_host)
    listener_address(ip, wan_host, https, pairing, device)
    if not https:
        prefs["https"] = False
    if not pairing:
        prefs["pairing"] = False
    if tls_cert or tls_key:
        if not https or not tls_cert or not tls_key:
            raise ValueError("Provide both certificate and private key for HTTPS")
        for path in (tls_cert, tls_key):
            if not Path(path).is_absolute() or path.startswith(("//", "\\\\")):
                raise ValueError("Use absolute local certificate paths")
        prefs.update(tls_cert=tls_cert, tls_key=tls_key)
    return prefs


OPTIONS = ("https", "pairing", "wan_host", "tls_cert", "tls_key")


def revision(prefs):
    extra = {k: prefs[k] for k in OPTIONS if k in prefs}
    return hashlib.sha256(json.dumps(extra, sort_keys=True).encode()).hexdigest() if extra else ""


def describe(prefs):
    names = interfaces()
    public = [ip for ip in names if ipaddress.IPv4Address(ip).is_global]
    return dict(prefs, interfaces=names, public_addresses=public, revision=revision(prefs))


def read(data):
    offline._plain(data / "state", optional=True)
    raw = offline._read(data / "state/listener.json")
    if raw is None:
        return dict(port=18888, ip="", server_device=False, configured=False)
    item = offline._json(raw)
    return dict(**_validated(item.get("port"), item.get("ip"), item.get("server_device"),
                             **{k: item[k] for k in OPTIONS if k in item}), configured=True)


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
    return describe(dict(**prefs, addresses=addresses(), device_supported=supported))


def set_config(data, port, ip, server_device, **options):
    prefs = _validated(port, ip, server_device, **options)
    with offline.lock(data):
        state = get(data)
        if ip and ip not in state["addresses"] and not (prefs.get("wan_host") and ip in state["public_addresses"]):
            raise ValueError("Selected private address is not available on this computer")
        if server_device and not state["device_supported"]:
            raise ValueError("This engine does not support Server Device")
        path = data / "state/listener.json"
        offline._plain(path, optional=True)
        offline._save(path, prefs)
        return describe(dict(prefs, configured=True, addresses=state["addresses"], device_supported=state["device_supported"]))


def command(data, action, port, instance):
    # A source or portable script can be invoked from any working directory.
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    from host.lan_admin import command as request
    return request(data, action, port, instance)
