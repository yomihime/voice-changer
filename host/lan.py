"""Opt-in native client transport. Never expose the loopback proxy to the LAN."""

import asyncio
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import secrets
import ssl
import sys
import tempfile

from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect, Request
import uvicorn

from .gateway import COVER_ROUTE
from .sessions import PROFILE, WEIGHT_PAIR, error


NETWORKS = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
SESSION = "/api/v1/session/"
GET = {"/api/v1/status", "/info"}
POST = {SESSION + name for name in ("acquire", "release", "reset_audio", "test", "update_settings")}
FORM = "application/x-www-form-urlencoded"
INTS = {
    "modelSlotIndex": (0, 499), "gpu": (-1, 255), "tran": (-24, 24), "dstId": (0, 255),
    "serverReadChunkSize": (8, 375), "extraConvertSize": (0, 480000), "crossFadeOverlapSize": (0, 48000),
}
DEVICE_INTS = {
    "serverInputDeviceId": (0, 65535), "serverOutputDeviceId": (0, 65535),
    "serverMonitorDeviceId": (-1, 65535), "serverAudioStated": (0, 1), "enableServerAudio": (0, 1),
    "inputSampleRate": (48000, 48000), "outputSampleRate": (48000, 48000),
}


def private_ipv4(value):
    ip = ipaddress.IPv4Address(value)
    if not any(ip in network for network in NETWORKS):
        raise ValueError("Expected a private IPv4 address (10/8, 172.16/12 or 192.168/16)")
    return str(ip)


def _public(ip):
    return ip.is_global and not ip.is_multicast


def wan_address(value: str) -> str:
    """Validate an advertised authority without a scheme, port or path."""
    if not isinstance(value, str) or not value.isascii() or not 1 <= len(value) <= 253:
        raise ValueError("Expected a DNS name or public IPv4 address")
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        labels = value.lower().split(".")
        if (len(labels) >= 2 and labels[-1] != "localhost" and labels[-1][:1].isalpha()
                and all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s) for s in labels)):
            return value.lower()
    else:
        if _public(ip):
            return str(ip)
    raise ValueError("Expected a DNS name or public IPv4 address")


def listener_address(value, wan_host, https, pairing, device):
    if wan_host and (not https or not pairing or device):
        raise ValueError("WAN inference requires HTTPS and pairing, with Server Device disabled")
    if not pairing and device:
        raise ValueError("Server Device requires LAN pairing")
    if not https and pairing:
        raise ValueError("--lan-http requires --lan-no-pairing")
    if wan_host and _public(ipaddress.IPv4Address(value)):
        return str(value)
    return private_ipv4(value)


def allowed_setting(body, device, *, hybrid=False):
    # The native client emits exactly two ASCII fields. Reject duplicate
    # keys, escaping and alternate encodings before the Worker's form parser.
    if b"@" in body:
        if not hybrid or not body.startswith((b"key=hybridProfile&", b"key=hybridRuntime&")):
            return False
        body, _, weights = body.partition(b"@")
        if not weights.isascii() or not WEIGHT_PAIR.fullmatch(weights.decode("ascii")):
            return False
    match = re.fullmatch(rb"key=([a-zA-Z0-9]+)&val=([a-zA-Z0-9_.:-]{1,40})", body)
    if not match:
        return False
    key, value = (field.decode("ascii") for field in match.groups())
    if key == "volumeMode":
        return hybrid and value in ("rms", "sqrt", "off")
    if key == "indexScope":
        return hybrid and value in ("auto", "full", "recent", "short")
    if key == "hybridProfile":
        if ":" in value:
            runtime, value = value.split(":", 1)
            if runtime not in ("auto", "rtx", "torch", "ort", "ov"):
                return False
        return hybrid and PROFILE.fullmatch(value) is not None
    if key == "hybridRuntime":
        return hybrid and value in ("auto", "rtx", "torch", "ort", "ov")
    if key == "modelSlotIndex" and hybrid and ":" in value:
        runtime, value = value.split(":", 1)
        if ":" in value:
            profile, value = value.split(":", 1)
            if not PROFILE.fullmatch(profile):
                return False
        if runtime not in ("auto", "rtx", "torch", "ort", "ov"):
            return False
    limits = INTS.get(key) or (device and DEVICE_INTS.get(key))
    if limits:
        return bool(re.fullmatch("-?[0-9]+", value) and limits[0] <= int(value) <= limits[1])
    if key == "f0Detector":
        return value in {"rmvpe_onnx", "rmvpe", "fcpe", "harvest", "dio", "crepe", "crepe_tiny", "crepe_full", "pm"}
    if key == "beatriceSelection":
        return bool(re.fullmatch("[0-4]?[0-9]{1,2}:beatrice(-open)?", value))
    if device and key == "serverAudioSampleRate":
        return value in {"16000", "32000", "44100", "48000", "96000", "192000"}
    maximum = {"protect": 0.5, "indexRatio": 1, "rmsMixRate": 1}.get(key)
    if hybrid and key == "rmvpeThreshold":
        maximum = 1
    if device and key in {"serverInputAudioGain", "serverOutputAudioGain", "serverMonitorAudioGain"}:
        maximum = 10
    if maximum is None:
        return False
    try:
        return 0 <= float(value) <= maximum
    except ValueError:
        return False


class LanGateway:
    def __init__(self, gateway, ip, port, token, device, *, https=True, pairing=True, wan_host=""):
        self.wan_host = wan_address(wan_host) if wan_host else ""
        listener_address(ip, self.wan_host, https, pairing, device)
        self.gateway, self.device = gateway, device
        self.ip, self.port = ip, port
        self.https, self.pairing = https, pairing
        self.scheme = "https" if https else "http"
        self.host = self.wan_host or ip
        # None suspends access. A fresh object marks each anonymous epoch so
        # a disconnect/re-enable cycle also invalidates in-flight requests.
        self.auth = b"Bearer " + token.encode("ascii") if token else None
        if not pairing:
            self.auth = object()
        self.certificate = {}
        self.authorities = {f"{self.host}:{port}"}
        if port == (443 if https else 80):
            self.authorities.add(self.host)

    def status(self):
        return dict(ip=self.ip, port=self.port, server_device=self.device, paired=self.auth is not None,
                    https=self.https, pairing=self.pairing, wan_host=self.wan_host,
                    **self.certificate)

    def manage(self, action):
        if action in ("disconnect", "rotate"):
            self.auth = None
            session = self.gateway.current_session()
            if session.token and session.remote:
                session.release()
            self.gateway.shared.revoke_remote()
        if action == "disconnect":
            return {}
        if self.auth is None:
            self.auth = b"Bearer " + secrets.token_hex(32).encode("ascii") if self.pairing else object()
        address = f"{self.host}:{self.port}"
        if self.wan_host or not self.pairing:
            address = f"{self.scheme}://{address}"
        if self.pairing:
            address += " " + self.auth[7:].decode("ascii")
        return {"pairing_code": address}

    def authorized(self, values):
        if self.auth is None:
            return False
        if not self.pairing:
            return not values
        return len(values) == 1 and secrets.compare_digest(self.auth, values[0].encode("latin1"))

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        headers = Headers(scope=scope)
        if not self.wan_host:
            try:
                private_ipv4(scope["client"][0])
            except (TypeError, ValueError):
                return await error("invalid_peer", 403)(scope, receive, send)
        if (scope["scheme"] != self.scheme or len(headers.getlist("host")) != 1
                or headers["host"].lower() not in self.authorities or "origin" in headers
                or "upgrade" in headers or scope["query_string"]):
            return await error("invalid_request", 400)(scope, receive, send)
        if not self.authorized(headers.getlist("authorization")):
            return await error("unauthorized", 401)(scope, receive, send)
        credential = self.auth
        path = scope["path"]
        cover = scope["method"] == "GET" and self.gateway.hybrid and COVER_ROUTE.fullmatch(path)
        if ((not cover and path not in {"GET": GET, "POST": POST}.get(scope["method"], ()))
                or scope["raw_path"] != path.encode("ascii")):
            return await error("not_found", 404)(scope, receive, send)

        # WinHTTP sets a definite length. Bound the body before acquiring
        # the shared session, including peers that stop sending midway.
        size = headers.get("content-length", "0")
        limit = 655360 if path == SESSION + "test" else (512 if path in POST else 0)
        if ("transfer-encoding" in headers or "content-encoding" in headers
                or not re.fullmatch("[0-9]{1,8}", size) or int(size) > limit):
            return await error("invalid_size", 413)(scope, receive, send)
        form = path == SESSION + "update_settings"
        if path in POST and headers.getlist("content-type") != [FORM if form else "application/json"]:
            return await error("invalid_type", 415)(scope, receive, send)
        try:
            async with asyncio.timeout(5):
                body = await Request(scope, receive).body()
        except ClientDisconnect:
            return
        except TimeoutError:
            return await error("request_timeout", 408)(scope, receive, send)
        if self.auth is not credential:
            return await error("unauthorized", 401)(scope, receive, send)
        if len(body) != int(size):
            return await error("invalid_size", 400)(scope, receive, send)
        device = self.device and not self.gateway.hybrid
        if self.gateway.hybrid and "x-vcc-transport" in headers:
            return await error("unsupported_transport", 400)(scope, receive, send)
        if form and not allowed_setting(body, device, hybrid=self.gateway.hybrid):
            return await error("setting_denied", 403)(scope, receive, send)
        if form and body.startswith((b"key=hybridProfile&", b"key=hybridRuntime&")) and self.gateway.shared.owner(headers):
            return await error("shared_profile", 409)(scope, receive, send)
        if not device and path in POST and path != SESSION + "release":
            # Tuning and slot selection also affect a local Server Device.
            # Don't reserve the channel or change its settings while in use.
            runtime = self.gateway.worker.snapshot()["server_device"]
            if (not isinstance(runtime, dict) or runtime.get("state") != "stopped"
                    or runtime.get("requested") is not False or runtime.get("active") is not False
                    or runtime.get("ownsAudio") is not False):
                return await error("session_busy", 409)(scope, receive, send)

        async def replay():
            return {"type": "http.request", "body": body}

        # Keep LAN credentials, cookies and client-supplied proxy headers
        # outside the loopback API, the Worker and their diagnostics.
        # Preserve explicit mode negotiation so Gateway rejects unsupported
        # remote modes instead of granting an exclusive session by accident.
        allowed = {b"x-vcc-instance", b"x-vcc-generation", b"x-vcc-session", b"x-vcc-mode",
                   b"x-vcc-slot", b"x-vcc-profile", b"x-vcc-runtime", b"x-vcc-weights", b"content-type", b"content-length"}
        local = [(k, v) for k, v in scope["headers"] if k in allowed]
        local.append((b"host", f"127.0.0.1:{self.gateway.worker.config.port}".encode()))
        await self.gateway({**scope, "headers": local, "lan": {"server_device_control": device},
                            "paired": lambda: self.auth is credential}, replay, send)


def _dpapi(data, *, encrypt):
    """Wrap the PEM password for the current Windows user, without UI."""
    import ctypes as ct
    from ctypes import wintypes

    class Blob(ct.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ct.c_void_p)]

    crypto = ct.WinDLL("crypt32", use_last_error=True)
    transform = crypto.CryptProtectData if encrypt else crypto.CryptUnprotectData
    transform.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p,
                          wintypes.DWORD, ct.POINTER(Blob)]
    transform.restype = wintypes.BOOL
    free = ct.WinDLL("kernel32").LocalFree
    free.argtypes = [ct.c_void_p]
    free.restype = ct.c_void_p
    buffer = ct.create_string_buffer(data)
    source, result = Blob(len(data), ct.addressof(buffer)), Blob()
    if not transform(ct.byref(source), None, None, None, None, 1, ct.byref(result)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(result.data, result.size)
    finally:
        free(result.data)


def _generate(folder, address):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    dns = isinstance(address, str)
    san = x509.DNSName(address) if dns else x509.IPAddress(address)
    cn = str(address) if len(str(address)) <= 64 else "VoiceChanger"
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([san]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), critical=True)
            .sign(key, hashes.SHA256()))
    password = secrets.token_hex(32).encode("ascii")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        stage = Path(tmp) / "identity"
        stage.mkdir()
        (stage / "server.cer").write_bytes(cert.public_bytes(serialization.Encoding.DER))
        (stage / "server.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (stage / "server.key").write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(password)))
        (stage / "password.dpapi").write_bytes(_dpapi(password, encrypt=True))
        stage.rename(folder)


def tls_context(host, cert_file, key_file, *, details=None):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization

    try:
        address = ipaddress.IPv4Address(host)
        identity = str(address)
    except ValueError:
        address = wan_address(host)
        # DNS labels may contain reserved Windows device names or exceed
        # the available file path length. Preserve old IP identities.
        identity = "dns-" + hashlib.sha256(address.encode("ascii")).hexdigest()
    password = None
    if cert_file is None:
        if sys.platform != "win32":
            raise ValueError("Automatic certificates require Windows. Supply --tls-cert and --tls-key.")
        folder = Path(os.environ["LOCALAPPDATA"]) / "VoiceChanger" / "LAN" / identity
        if not folder.exists():
            _generate(folder, address)
        cert_file, key_file = folder / "server.pem", folder / "server.key"
        password = _dpapi((folder / "password.dpapi").read_bytes(), encrypt=False)
    cert = x509.load_pem_x509_certificate(cert_file.read_bytes())
    now = datetime.now(timezone.utc)
    if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
        raise ValueError(f"Certificate not valid now. Replace the certificate: {cert_file}")
    try:
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        raise ValueError("Certificate requires a subject alternative name") from None
    if isinstance(address, str):
        patterns = {address}
        if address.count(".") >= 2:
            patterns.add("*." + address.split(".", 1)[1])
        if not any(n.lower() in patterns for n in names.get_values_for_type(x509.DNSName)):
            raise ValueError("Certificate must match the advertised DNS name in its DNS SAN")
    elif address not in names.get_values_for_type(x509.IPAddress):
        raise ValueError("Certificate must contain the advertised IPv4 address as an IP SAN")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # Never prompt for an encrypted user key on launcher-owned stdin.
    if password is None and details is not None:
        context.load_cert_chain(cert_file, key_file, lambda: b"")
    else:
        context.load_cert_chain(cert_file, key_file, password)
    if password is not None:
        public = folder / "server.cer"
        if public.read_bytes() != cert.public_bytes(serialization.Encoding.DER):
            raise ValueError(f"Certificate export mismatch: {public}")
        if details is None:
            print(f"Public certificate for client trust: {public}")
        else:
            details["certificate_path"] = str(public.resolve())
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    if details is None:
        print("Certificate SHA-256:", fingerprint)
    else:
        details["certificate_sha256"] = fingerprint
    return context


class LanServer(uvicorn.Server):
    # The loopback server owns Ctrl+C and shuts down both listeners.
    capture_signals = nullcontext


def make_server(gateway, args):
    managed = gateway.lan_control is not None
    if not managed and not args.lan_no_pairing and not sys.stdout.isatty():
        raise ValueError("LAN mode requires an interactive console. Do not redirect the pairing token.")
    app = LanGateway(gateway, args.lan_ip, args.port, None, args.lan_server_device,
                     https=not args.lan_http, pairing=not args.lan_no_pairing, wan_host=args.wan_host)
    tls = None
    if app.https:
        tls = tls_context(app.host, args.tls_cert, args.tls_key, details=app.certificate if managed else None)
    if managed:
        gateway.lan = app

    async def announce():
        # Print once, after the Worker's startup output. This also lets the
        # operator distinguish an available listener from a ready engine.
        if gateway.worker.state == "starting":
            return
        config.callback_notify = None
        print("Worker:", gateway.worker.state)
        print("Remote Server Device control:", "ENABLED" if args.lan_server_device else "disabled")
        if app.pairing:
            print("Copy to trusted clients only. Ctrl+C stops both listeners and expires the token.")
        else:
            print("Pairing disabled. Any private LAN peer can use inference.")
            if not app.https:
                print("WARNING: Audio and session data travel in plaintext.")
        if not app.pairing or sys.stdout.isatty():
            print(app.manage("pair")["pairing_code"], flush=True)

    config = uvicorn.Config(app, ssl_context_factory=(lambda *_: tls) if tls else None, proxy_headers=False,
                            ws="none", http="h11", access_log=False, log_level="warning",
                            callback_notify=None if managed else announce, timeout_notify=1,
                            lifespan="off", timeout_graceful_shutdown=3, limit_concurrency=32)
    return LanServer(config)
