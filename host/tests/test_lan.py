"""Synthetic ASGI and TLS loopback tests. No LAN bind or audio devices."""

import asyncio
import base64
from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import shutil
import socket
import ssl
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx
import uvicorn

from host.__main__ import parse_args, serve
from host.gateway import Gateway
from host.lan import FORM, SESSION, LanGateway, allowed_setting, make_server, private_ipv4, tls_context, wan_address
from host.supervisor import Endpoint, Supervisor


IP = "192.168.2.3"
TOKEN = "f" * 64
AUTH = {"Authorization": "Bearer " + TOKEN}
PORT = 18888
DNS = "voice.example.org"
ROOT = Path(__file__).resolve().parents[2]


class LanTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        async def worker(request):
            self.calls.append((request.url.path, request.headers, await request.aread()))
            return httpx.Response(200, stream=httpx.ByteStream(b'{"ok":true}'))

        upstream = httpx.AsyncClient(transport=httpx.MockTransport(worker))
        self.addAsyncCleanup(upstream.aclose)
        self.worker = Supervisor(SimpleNamespace(plugin_dir=ROOT / "server", port=PORT, instance_id="fixture"))
        self.worker.endpoint = Endpoint(13456, "private")
        self.worker.state = "ready"
        self.worker.updated = time.monotonic()
        self.worker.telemetry = {"model_management": {"version": 1}, "server_device": {
            "state": "stopped", "active": False, "ownsAudio": False, "requested": False}}
        self.gateway = Gateway(self.worker, upstream)
        self.local = httpx.AsyncClient(base_url=f"http://127.0.0.1:{PORT}",
                                       transport=httpx.ASGITransport(app=self.gateway))
        self.addAsyncCleanup(self.local.aclose)
        self.remote = self.client()

    def client(self, *, device=False, peer="10.0.0.10", scheme="https"):
        app = LanGateway(self.gateway, IP, PORT, TOKEN, device)
        client = httpx.AsyncClient(base_url=f"{scheme}://{IP}:{PORT}", headers=AUTH,
                                   transport=httpx.ASGITransport(app=app, client=(peer, 4321)))
        self.addAsyncCleanup(client.aclose)
        return client

    async def test_default_http_port_still_checks_authority(self):
        self.worker.config.port = 80
        app = Gateway(self.worker, self.gateway.client)
        async with httpx.AsyncClient(base_url="http://127.0.0.1",
                                     transport=httpx.ASGITransport(app=app)) as client:
            for name in ("127.0.0.1", "localhost", "127.0.0.1:80"):
                self.assertEqual((await client.get("/api/v1/status", headers={"host": name})).status_code, 200)
            for name in ("127.0.0.1:80.example.org", "localhost:8080", IP):
                self.assertEqual((await client.get("/api/v1/status", headers={"host": name})).status_code, 400)

    def test_addresses(self):
        for ip in (IP, "172.16.0.1", "172.31.255.5", "10.0.0.1"):
            self.assertEqual(private_ipv4(ip), ip)
        for ip in ("localhost", "127.0.0.1", "0.0.0.0", "1.2.3.4", "::1", "172.32.0.1", "169.254.1.3"):
            with self.assertRaises(ValueError):
                private_ipv4(ip)

    def test_opt_in_and_console_required(self):
        for args in (["--lan-server-device"], ["--tls-cert", "one.pem"], ["--lan-ip", IP]):
            with patch.object(sys, "argv", ["host", *args]), redirect_stdout(io.StringIO()), \
                    redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_args()
        with patch.object(sys, "argv", ["host", "--lan", "--lan-server-device"]), \
                patch.object(sys.stdout, "isatty", return_value=True), patch("builtins.input", return_value=IP):
            _, args = parse_args()
            self.assertEqual(args.lan_ip, IP)
            self.assertTrue(args.lan_server_device)

    def test_remote_flags(self):
        managed = ["--managed-lan", "--watch-stdin", "--lan-ip"]
        wan = ["--wan-host", DNS.upper()]
        public = "8.8.8.8"
        anonymous = ["--lan-no-pairing"]
        plain = ["--lan-http", *anonymous]
        for options in ([*managed, IP, *wan], [*managed, public, *wan], [*managed, IP, *anonymous],
                        [*managed, IP, *plain], [*managed, IP, "--wan-host", public]):
            with patch.object(sys, "argv", ["host", *options]):
                _, args = parse_args()
                self.assertEqual(args.wan_host, options[-1].lower() if "--wan-host" in options else "")
                self.assertEqual(args.lan_http, "--lan-http" in options)
                self.assertEqual(args.lan_no_pairing, "--lan-no-pairing" in options)
        for options in (wan, anonymous, plain, [*managed, public], [*managed, "0.0.0.0", *wan],
                        [*managed, "127.0.0.1", *wan], [*managed, "224.0.0.1", *wan],
                        [*managed, IP, "--wan-host", ""], [*managed, IP, *wan, *anonymous],
                        [*managed, IP, *wan, "--lan-server-device"], [*managed, IP, *wan, *plain],
                        [*managed, IP, *anonymous, "--lan-server-device"], [*managed, IP, "--lan-http"],
                        [*managed, IP, *plain, "--tls-cert", "a", "--tls-key", "b"]):
            with self.subTest(options=options), patch.object(sys, "argv", ["host", *options]), \
                    redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_args()
        for value in ("", IP, "100.64.0.1", "localhost", "a.localhost", "127.0.0.1", "0.0.0.0",
                      "224.0.0.1", "169.254.0.1", "127.1", "127.0.0.0001", "bad..test", "bad-.test",
                      "a.test:123", "a.test/path", "https://a.test", "a@b.org", "*.example.org",
                      "x" * 64 + ".test", "x.test\n", "::1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                wan_address(value)

    async def test_anonymous_lan(self):
        for https, scheme, port in ((False, "http", 80), (True, "https", 443)):
            app = LanGateway(self.gateway, IP, port, None, False, https=https, pairing=False)
            address = f"{scheme}://{IP}:{port}"
            self.assertEqual(app.manage("pair"), {"pairing_code": address})
            self.assertEqual(app.status(), dict(ip=IP, port=port, https=https, pairing=False, paired=True,
                                                server_device=False, wan_host=""))
            spoof = {"x-forwarded-for": "192.168.1.1", "x-forwarded-proto": "https"}
            async with httpx.AsyncClient(base_url=address, headers=spoof,
                                         transport=httpx.ASGITransport(app=app, client=("8.8.8.8", 123))) as outside:
                self.assertEqual((await outside.get("/info")).status_code, 403)
            async with httpx.AsyncClient(base_url=address, headers=spoof,
                                         transport=httpx.ASGITransport(app=app, client=(IP, 123))) as client:
                self.assertEqual((await client.get("/info")).status_code, 200)
                self.assertNotIn("x-forwarded-for", self.calls[-1][1])
                self.assertEqual((await client.get("/info", headers=AUTH)).status_code, 401)
                self.assertEqual((await client.get("/info", headers={"origin": address})).status_code, 400)
                self.assertEqual((await client.get("/info", headers={"host": IP + ":99"})).status_code, 400)
                self.assertEqual((await client.post("/api/v1/worker/start", json={})).status_code, 404)
                self.worker.updated = time.monotonic()
                lease = await client.post(SESSION + "acquire", json={}, headers={
                    "x-vcc-instance": "fixture", "x-vcc-generation": "0"})
                owner = {"x-vcc-session": lease.raise_for_status().json()["token"]}
                denied = await client.post(SESSION + "update_settings", headers=owner,
                                           data={"key": "serverAudioStated", "val": "1"})
                self.assertEqual(denied.status_code, 403)
                self.assertEqual((await client.post(SESSION + "test", headers=owner, json={})).status_code, 200)
                self.assertEqual(self.calls[-1][1]["x-vcc-client-only"], "1")
                app.manage("disconnect")
                self.assertFalse(app.status()["paired"])
                self.assertEqual((await client.get("/info")).status_code, 401)
                self.assertEqual(app.manage("pair"), {"pairing_code": address})
                self.assertEqual((await client.post(SESSION + "test", headers=owner, json={})).status_code, 409)

                async def partial_body():
                    yield b"{"
                    app.manage("disconnect")
                    app.manage("pair")
                    yield b"}"

                stale = await client.post(SESSION + "acquire", content=partial_body(), headers={
                    "content-length": "2", "content-type": "application/json",
                    "x-vcc-instance": "fixture", "x-vcc-generation": "0"})
                self.assertEqual(stale.status_code, 401)
                self.assertFalse(self.gateway.current_session().busy)

    async def test_wan_requires_advertised_authority_and_pairing(self):
        app = LanGateway(self.gateway, IP, 443, TOKEN, False, wan_host=DNS)
        self.gateway.lan = app
        app.certificate.update(certificate_path="private.cer", certificate_sha256="fixture-digest")
        local = await self.local.get("/api/v1/status")
        self.assertEqual(local.json()["lan"]["wan_host"], DNS)
        self.assertNotIn(TOKEN, local.text)
        self.assertEqual(app.manage("pair"), {"pairing_code": f"https://{DNS}:443 {TOKEN}"})
        async with httpx.AsyncClient(base_url=f"https://{DNS}",
                                     transport=httpx.ASGITransport(app=app, client=("8.8.8.8", 123))) as client:
            self.assertEqual((await client.get("/info")).status_code, 401)
            client.headers.update(AUTH)
            response = await client.get("/api/v1/status", headers={"host": DNS.upper() + ":443"})
            self.assertEqual(response.raise_for_status().json()["lan"], {"server_device_control": False})
            for hidden in ("private.cer", "fixture-digest", TOKEN):
                self.assertNotIn(hidden, response.text)
            self.assertEqual((await client.get("/info")).status_code, 200)
            self.assertEqual((await client.get(f"http://{DNS}/info")).status_code, 400)
            for bad in (IP, DNS + ".invalid", DNS + ":444"):
                self.assertEqual((await client.get("/info", headers={"host": bad, "x-forwarded-host": DNS})).status_code, 400)
            self.assertEqual((await client.post("/api/v1/lan/control", json={})).status_code, 404)
            app.manage("rotate")
            self.assertEqual((await client.get("/info")).status_code, 401)

    @unittest.skipUnless(sys.platform == "win32", "Uses automatic certificate generation")
    async def test_wan_https_and_private_http_listeners_on_loopback(self):
        self.gateway.lan_control = object()
        for wan in (True, False):
            with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, LOCALAPPDATA=temp), \
                    socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                sock.listen()
                port = sock.getsockname()[1]
                flags = ["--wan-host", DNS] if wan else ["--lan-http", "--lan-no-pairing"]
                with patch.object(sys, "argv", ["host", "--managed-lan", "--watch-stdin", "--lan-ip", IP,
                                                "--port", str(port), *flags]):
                    _, args = parse_args()
                server = make_server(self.gateway, args)
                task = asyncio.create_task(server.serve(sockets=[sock]))
                try:
                    async with asyncio.timeout(5):
                        while not server.started:
                            if task.done():
                                await task
                                self.fail("Listener exited before startup")
                            await asyncio.sleep(.01)
                    app = self.gateway.lan
                    scheme = app.scheme
                    authority = f"{app.host}:{port}"
                    url = f"{scheme}://127.0.0.1:{port}/api/v1/status"
                    headers = {"host": authority}
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    if wan:
                        public = Path(app.status()["certificate_path"])
                        context.load_verify_locations(cadata=public.read_bytes())
                        headers["authorization"] = "Bearer " + app.manage("pair")["pairing_code"].split()[1]
                    else:
                        self.assertNotIn("certificate_path", app.status())
                        self.assertFalse(list(Path(temp).iterdir()))
                    async with httpx.AsyncClient(verify=context, trust_env=False, headers=headers) as client:
                        if wan:
                            status = await client.get(url, extensions={"sni_hostname": DNS})
                        else:
                            rejected = await client.get(url, headers={"x-forwarded-for": IP})
                            self.assertEqual(rejected.status_code, 403)
                            with patch("host.lan.private_ipv4", return_value=IP):
                                status = await client.get(url)
                        self.assertEqual(status.raise_for_status().json()["lan"], {"server_device_control": False})
                finally:
                    server.should_exit = True
                    await asyncio.wait_for(task, timeout=5)

    async def test_only_native_https(self):
        for headers, expected in (
            ({"Authorization": "wrong"}, 401), ({"Host": "localhost:18888"}, 400),
            ({"Origin": f"https://{IP}:{PORT}"}, 400), ({"Upgrade": "websocket"}, 400),
            ([("Authorization", "Bearer " + TOKEN)] * 2, 401),
            ([("Host", f"{IP}:{PORT}")] * 2, 400),
        ):
            self.assertEqual((await self.remote.get("/info", headers=headers)).status_code, expected)
        self.assertEqual((await self.client(scheme="http").get("/info")).status_code, 400)
        self.assertEqual((await self.client(peer="8.8.8.8").get("/info")).status_code, 403)
        self.assertEqual((await self.remote.get("/info?token=x")).status_code, 400)
        for path in ("/", "/%69nfo", "/api/v1/events", "/api/v1/hello", "/api/v1/engines",
                     "/_vcc/status", "/socket.io/", "/onnx", SESSION + "test"):
            self.assertEqual((await self.remote.get(path)).status_code, 404)
        for path in ("/api/v1/worker/restart", "/_vcc/models", "/load_model", "/test", "/info",
                     "/reset_audio", "/update_settings", "/upload_file", SESSION + "models"):
            self.assertEqual((await self.remote.post(path, json={})).status_code, 404)
        self.assertFalse(self.calls)
        del self.remote.headers["Authorization"]
        self.assertEqual((await self.remote.get("/api/v1/status")).status_code, 401)

    async def test_shared_session(self):
        async def acquire(client):
            return await client.post(SESSION + "acquire", json={}, headers={
                "x-vcc-instance": "fixture", "x-vcc-generation": "0"})

        for client in (self.remote, self.local):
            status = (await client.get("/api/v1/status")).json()
            remote = client is self.remote
            self.assertEqual("worker_control" in status["capabilities"], not remote)
            self.assertEqual(bool(status["model_management"]), not remote)
            self.assertEqual(status.get("lan"), {"server_device_control": False} if remote else None)
        rejected = await self.remote.post(SESSION + "acquire", json={}, headers={
            "x-vcc-instance": "fixture", "x-vcc-generation": "0", "x-vcc-mode": "shared-v1"})
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(rejected.json()["error"]["code"], "unsupported_session_mode")
        owner = {"x-vcc-session": (await acquire(self.remote)).json()["token"]}
        self.assertEqual((await acquire(self.local)).status_code, 409)
        self.assertEqual((await self.local.post("/test")).status_code, 409)
        self.assertEqual((await self.remote.post(SESSION + "test", json={})).status_code, 409)
        for route in ("reset_audio", "test"):
            response = await self.remote.post(SESSION + route, json={}, headers=owner)
            self.assertTrue(response.json()["ok"])
        self.assertEqual((await self.remote.get("/info", headers={"cookie": "a=b"})).status_code, 200)
        self.assertEqual([call[0] for call in self.calls], ["/reset_audio", "/test", "/info"])
        for route, headers, _ in self.calls:
            self.assertEqual(headers.get("x-vcc-client-only"), None if route == "/info" else "1")
            self.assertNotIn("authorization", headers)
            self.assertNotIn("cookie", headers)
            self.assertNotIn("x-vcc-session", headers)
            self.assertEqual(headers["host"], "127.0.0.1:18888")
            self.assertEqual(headers["x-vcc-token"], "private")
        self.assertEqual((await self.remote.post(SESSION + "release", json={}, headers=owner)).status_code, 200)
        self.assertEqual((await acquire(self.local)).status_code, 200)
        self.assertEqual((await acquire(self.remote)).status_code, 409)

    async def test_remote_catalog_keeps_local_paths_and_device_names_private(self):
        catalog = dict(status="OK", voiceChangerParams={"model_dir": "private"}, python="private",
                       serverAudioInputDevices=["private"], serverAudioOutputDevices=["private"],
                       modelSlots=[{"modelFile": r"C:\private\voice.pth", "name": "voice"}])
        app = LanGateway(self.gateway, IP, PORT, None, False, pairing=False)
        async with httpx.AsyncClient(base_url=f"https://{IP}:{PORT}",
                                     transport=httpx.ASGITransport(app=app, client=(IP, 1234))) as client:
            with patch.object(self.gateway.client, "send", side_effect=lambda *a, **kw: httpx.Response(200, json=catalog)):
                self.gateway.session.acquire()
                owner = {"x-vcc-session": self.gateway.session.token, "content-type": FORM}
                for response in (await client.get("/info"),
                                 await client.post(SESSION+"update_settings", headers=owner, content="key=tran&val=1")):
                    self.assertEqual(response.status_code, 200)
                    self.assertNotIn("private", response.text)
                    self.assertEqual(response.json()["modelSlots"][0]["modelFile"], "voice.pth")
                self.assertIn("serverAudioInputDevices", (await self.client(device=True).get("/info")).json())

    async def test_device_opt_in_and_bounds(self):
        privileged = self.client(device=True)
        self.assertTrue((await privileged.get("/api/v1/status")).json()["lan"]["server_device_control"])
        self.gateway.session.acquire()
        owner = {"x-vcc-session": self.gateway.session.token, "content-type": FORM}
        route = SESSION + "update_settings"
        for text in ("key=serverAudioStated&val=1", "key=serverInputDeviceId&val=0",
                     "key=serverMonitorAudioGain&val=1.25", "key=serverAudioSampleRate&val=48000"):
            self.assertEqual((await self.remote.post(route, headers=owner, content=text)).status_code, 403)
            self.assertEqual((await privileged.post(route, headers=owner, content=text)).status_code, 200)
            self.assertEqual(self.calls[-1][2], text.encode())
            self.assertNotIn("x-vcc-client-only", self.calls[-1][1])
        for text in ("key=modelSlotIndex&val=499", "key=serverReadChunkSize&val=8",
                     "key=beatriceSelection&val=10:beatrice-open", "key=indexRatio&val=0.9"):
            self.assertEqual((await self.remote.post(route, headers=owner, content=text)).status_code, 200)
        for text in (b"key=volumeMode&val=sqrt", b"key=rmvpeThreshold&val=0.03",
                     b"key=indexScope&val=short", b"key=indexScope&val=full",
                     b"key=hybridProfile&val=torch:cuda-all-e", b"key=hybridRuntime&val=auto",
                     b"key=hybridProfile&val=cuda-all@full.core32", b"key=hybridRuntime&val=ov@v384.w256",
                     b"key=modelSlotIndex&val=ov:cpu:1"):
            self.assertTrue(allowed_setting(text, False, hybrid=True))
            self.assertFalse(allowed_setting(text, False))
        for text in (b"key=hybridProfile&val=bad:cpu", b"key=hybridRuntime&val=untrusted",
                     b"key=hybridWindow&val=auto:cpu:75:144000:4080@full.full",
                     b"key=hybridRuntime&val=ov@v384.w256@full.full", b"key=tran&val=0@full.full",
                     b"key=hybridProfile&val=cpu@../rmvpe.pt", b"key=modelSlotIndex&val=ov:cpu:1@full.full",
                     b"key=indexScope&val=bad",
                     b"key=volumeMode&val=invalid", b"key=rmvpeThreshold&val=nan", b"key=rmvpeThreshold&val=1.1"):
            self.assertFalse(allowed_setting(text, False, hybrid=True))
        for text in (b"key=recordIO&val=1", b"key=serverAudioStated&val=2", b"key=tran&val=25",
                     b"key=modelSlotIndex&val=500", b"key=serverReadChunkSize&val=-1",
                     b"key=tran&val=1&key=serverAudioStated", b"key=tran&val=1%26key=x",
                     b"key=protect&val=nan", b"key=serverOutputAudioGain&val=1e30"):
            self.assertFalse(allowed_setting(text, True))
        self.assertEqual((await self.remote.post(route, json={})).status_code, 415)
        self.assertEqual((await self.remote.post(route, headers=owner, content="a" * 513)).status_code, 413)
        self.worker.updated = time.monotonic()
        self.worker.telemetry["server_device"] = {"active": True}
        self.assertEqual((await self.remote.post(route, headers=owner, content="key=tran&val=1")).status_code, 409)
        self.assertEqual((await self.remote.post(SESSION + "release", json={}, headers={
            "x-vcc-session": owner["x-vcc-session"]})).status_code, 200)
        self.assertEqual((await self.remote.post(SESSION + "acquire", json={}, headers={
            "x-vcc-instance": "fixture", "x-vcc-generation": "0"})).status_code, 409)

    async def test_unknown_or_busy_device_blocks_unprivileged_writes(self):
        idle = self.worker.telemetry["server_device"]
        expected = {"x-vcc-instance": "fixture", "x-vcc-generation": "0"}
        for snapshot, age in [(idle, 5), (None, 0), ({"state": "stopped"}, 0),
                              ({**idle, "requested": True}, 0), ({**idle, "ownsAudio": True}, 0),
                              ({**idle, "state": "starting"}, 0), ({**idle, "state": "stopping"}, 0)]:
            self.worker.updated = time.monotonic() - age
            self.worker.telemetry["server_device"] = snapshot
            result = await self.remote.post(SESSION + "acquire", json={}, headers=expected)
            self.assertEqual(result.status_code, 409)
            self.gateway.session.acquire()
            owner = {"x-vcc-session": self.gateway.session.token, "x-vcc-client-only": "0"}
            for route in ("test", "reset_audio"):
                self.assertEqual((await self.remote.post(SESSION + route, json={}, headers=owner)).status_code, 409)
            result = await self.remote.post(SESSION + "update_settings", headers={**owner, "content-type": FORM},
                                            content="key=modelSlotIndex&val=5")
            self.assertEqual(result.status_code, 409)
            self.assertEqual((await self.remote.post(SESSION + "release", headers=owner, json={})).status_code, 200)
        self.assertFalse(self.calls)
        self.worker.telemetry["server_device"] = idle
        self.gateway.session.acquire()
        owner = {"x-vcc-session": self.gateway.session.token, "x-vcc-client-only": "0"}
        self.assertEqual((await self.remote.post(SESSION + "test", headers=owner, json={})).status_code, 200)
        self.assertEqual(self.calls[-1][1].get_list("x-vcc-client-only"), ["1"])


@unittest.skipUnless(sys.platform == "win32", "DPAPI is available on Windows only")
class TlsTest(unittest.IsolatedAsyncioTestCase):
    def test_domain_chain(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from host.lan import _dpapi

        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, LOCALAPPDATA=temp):
            details = {}
            tls_context(DNS.upper(), None, None, details=details)
            folder = Path(details["certificate_path"]).parent
            pem = folder / "server.pem"
            cert = x509.load_pem_x509_certificate(pem.read_bytes())
            names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            self.assertEqual(names.get_values_for_type(x509.DNSName), [DNS])
            password = _dpapi((folder / "password.dpapi").read_bytes(), encrypt=False)
            key = serialization.load_pem_private_key((folder / "server.key").read_bytes(), password)
            private = folder / "fixture.key"
            private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
            manual = {}
            tls_context(DNS, pem, private, details=manual)
            self.assertEqual(manual, {"certificate_sha256": details["certificate_sha256"]})
            with self.assertRaises(ssl.SSLError):
                tls_context(DNS, pem, folder / "server.key", details=manual)
            with self.assertRaisesRegex(ValueError, "DNS SAN"):
                tls_context("another.example.org", pem, private)
            with self.assertRaisesRegex(ValueError, "IP SAN"):
                tls_context(IP, pem, private)
            leaf = (x509.CertificateBuilder().subject_name(cert.subject).issuer_name(cert.issuer)
                    .public_key(key.public_key()).serial_number(x509.random_serial_number())
                    .not_valid_before(cert.not_valid_before_utc).not_valid_after(cert.not_valid_after_utc)
                    .add_extension(x509.SubjectAlternativeName([x509.DNSName("*.example.org")]), critical=False)
                    .sign(key, hashes.SHA256()))
            chain = folder / "chain.pem"
            chain.write_bytes(leaf.public_bytes(serialization.Encoding.PEM) + pem.read_bytes())
            tls_context(DNS, chain, private, details=manual)
            self.assertEqual(manual["certificate_sha256"], leaf.fingerprint(hashes.SHA256()).hex())
            with self.assertRaisesRegex(ValueError, "DNS SAN"):
                tls_context("nested." + DNS, chain, private)

    def test_own_certificate(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        from host.lan import _dpapi

        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, LOCALAPPDATA=temp), \
                redirect_stdout(io.StringIO()):
            tls_context(IP, None, None)
            folder = Path(temp) / "VoiceChanger/LAN" / IP
            public = folder / "server.pem"
            cert = x509.load_pem_x509_certificate(public.read_bytes())
            self.assertFalse(cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
            self.assertEqual(list(cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value),
                             [x509.ExtendedKeyUsageOID.SERVER_AUTH])
            password = _dpapi((folder / "password.dpapi").read_bytes(), encrypt=False)
            key = serialization.load_pem_private_key((folder / "server.key").read_bytes(), password)
            private = folder / "fixture.key"
            private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
            self.assertIsInstance(tls_context(IP, public, private), ssl.SSLContext)
            with self.assertRaisesRegex(ValueError, "IP SAN"):
                tls_context("10.0.0.1", public, private)

    async def test_both_listeners_loopback(self):
        await self.exercise_listeners(False)

    async def test_managed_pair_rotate_disconnect_loopback(self):
        await self.exercise_listeners(True)

    async def test_managed_hybrid_loopback(self):
        with patch.dict(os.environ, VC_HYBRID_SLOT="8", VC_HYBRID_PROFILE="cpu", VC_HYBRID_POLICY="111",
                        VC_HYBRID_METRICS="1", VC_HYBRID_WARM_PROFILES=""):
            await self.exercise_listeners(True, hybrid=True)

    async def check_hybrid(self, client, base, port, instance, admin):
        from host.tests.test_hybrid import ICON
        exclusive = {"x-vcc-instance": instance, "x-vcc-generation": "1"}
        identity = {**exclusive, "x-vcc-mode": "shared-v1", "x-vcc-profile": "cpu"}
        acquire = base + SESSION + "acquire"
        cover = base + "/api/v1/cover/9"
        self.assertEqual((await client.get(cover)).raise_for_status().content, ICON)
        self.assertEqual((await client.get(base + "/api/v1/cover/7")).status_code, 404)
        lease = await client.post(acquire, json={}, headers=exclusive)
        owner = {"x-vcc-session": lease.raise_for_status().json()["token"]}
        for profile in ("cpu-compact", "mix-o-o-c-qe", "cpu"):
            update = await client.post(base + SESSION + "update_settings", headers=owner,
                                       data={"key": "hybridProfile", "val": profile})
            self.assertEqual(update.raise_for_status().json()["pipelineInfo"]["profile"], profile)
            info = (await client.get(base + "/info", headers=owner)).raise_for_status().json()
            self.assertEqual(info["pipelineInfo"]["profile"], profile)
            self.assertEqual(info["pipelineInfo"]["inference"]["qualityTiers"], list("aedfg"))
        (await client.post(base + SESSION + "release", headers=owner, json={})).raise_for_status()
        self.assertEqual((await client.post(acquire, json={}, headers=identity)).status_code, 400)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as local:
            control = {"x-vcc-instance": instance}
            # The mixed route above is exclusive. Allow the independent telemetry
            # poller to report the final CPU route before configuring its pool.
            for _ in range(60):
                info = (await local.get("/api/v1/status")).raise_for_status().json()
                if info["audio_session"].get("shared_capacity"):
                    break
                await asyncio.sleep(.05)
            self.assertGreater(info["audio_session"].get("shared_capacity", 0), 0)
            (await local.post("/api/v1/shared/config/2/1", headers=control)).raise_for_status()
            blocked = await client.post(acquire, json={}, headers={**identity, "x-vcc-profile": "cuda-vec"})
            self.assertEqual(blocked.json()["error"]["code"], "shared_profile")
            lease = await client.post(acquire, json={}, headers={**identity, "x-vcc-slot": "9"})
            owner = {"x-vcc-session": lease.raise_for_status().json()["token"]}
            status = (await client.get(base + "/api/v1/status", headers=owner)).raise_for_status().json()
            self.assertEqual(status["model"]["slot"], 9)
            self.assertNotIn("shared_pool", status["audio_session"])
            self.assertEqual(set(status["audio_session"]["load"]),
                             {"cpu_percent", "gpu_percent", "memory_free_mib", "vram_free_mib"})
            self.assertEqual((await client.get(cover, headers=owner)).raise_for_status().content, ICON)
            local_lease = await local.post(SESSION + "acquire", headers=identity)
            other = {"x-vcc-session": local_lease.raise_for_status().json()["token"]}
            self.assertEqual((await client.get(base + "/info", headers=other)).status_code, 409)
            change = await client.post(base + SESSION + "update_settings", headers=owner,
                                       data={"key": "tran", "val": "3"})
            self.assertEqual(change.raise_for_status().json()["tran"], 3)
            reset = await client.post(base + SESSION + "reset_audio", headers=owner, json={})
            frame = {"timestamp": 1, "sequence": 0, "stream_epoch": reset.raise_for_status().json()["stream_epoch"],
                     "buffer": base64.b64encode(b"\x01\x00" * 9600).decode()}
            reply = await client.post(base + SESSION + "test", headers=owner, json=frame)
            self.assertEqual(base64.b64decode(reply.raise_for_status().json()["changedVoiceBase64"]), b"\xff\xff" * 9600)
            for key in ("processing_ms", "worker_queue_ms", "server_rtf"):
                self.assertGreaterEqual(reply.json()[key], 0)
            self.assertEqual((await client.get(base + "/info", headers=owner)).json()["tran"], 3)
            client.headers["authorization"] = "Bearer " + (await admin("rotate"))["pairing_code"].split()[1]
            self.assertEqual((await client.post(base + SESSION + "test", json=frame, headers=owner)).status_code, 409)
            self.assertEqual((await local.get("/info", headers=other)).json()["tran"], 0)
            (await local.post(SESSION + "release", headers=other)).raise_for_status()
            async with asyncio.timeout(5):
                while (await local.get("/api/v1/status")).json()["audio_session"]["busy"]:
                    await asyncio.sleep(.05)

    async def exercise_listeners(self, managed, *, hybrid=False):
        from host.lan_admin import command, PATH
        # Substitute only loopback IPs and an isolated temporary identity.
        # Never add the certificate to a system or user trust store.
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, LOCALAPPDATA=temp):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            data = Path(temp) / "server"
            plugin = Path(temp)
            if hybrid:
                from host.tests.test_hybrid import prepare_fixture
                data.mkdir()
                plugin = prepare_fixture(data, other_slot=True)
                if not os.environ.get("HYBRID_TEST_PYTHON"):
                    # The synthetic engine implements both CPU paths. Let its
                    # policy discover them even in a Host-only environment.
                    for module in ("openvino", "onnxruntime"):
                        (plugin / f"{module}.py").write_text("# Synthetic provider for test_worker_fixture")
            else:
                shutil.copyfile(ROOT / "server/worker.json", plugin / "worker.json")
                shutil.copyfile(Path(__file__).with_name("fixture_worker.py"), plugin / "vcc_worker.py")
            argv = ["host", "--plugin-dir", str(plugin), "--port", str(port), "--data-dir", str(data)]
            if hybrid and os.environ.get("HYBRID_TEST_PYTHON"):
                argv.extend(["--worker-python", os.environ["HYBRID_TEST_PYTHON"]])
            with patch.object(sys, "argv", argv):
                settings, args = parse_args()
            self.assertIsNone(args.lan_ip)
            args.lan_ip = "127.0.0.2"
            args.managed_lan = managed
            output = io.StringIO()
            output.isatty = lambda: not managed
            servers = []
            original = uvicorn.Server.serve

            async def monitor(server, sockets):
                servers.append(server)
                await original(server, sockets=sockets)

            with redirect_stdout(output), patch.object(uvicorn.Server, "serve", monitor), \
                    patch("host.lan.private_ipv4", return_value="127.0.0.1"):
                host = asyncio.create_task(serve(settings, args))
                try:
                    async with asyncio.timeout(20):
                        while not (len(servers) == 2 and all(s.started for s in servers) if managed else
                                   any(line.startswith(args.lan_ip) for line in output.getvalue().splitlines())):
                            if host.done():
                                await host
                                self.fail("Host exited before startup")
                            await asyncio.sleep(.01)
                    folder = Path(temp) / "VoiceChanger/LAN" / args.lan_ip
                    public = folder / "server.cer"
                    self.assertIn(b"ENCRYPTED PRIVATE KEY", (folder / "server.key").read_bytes())
                    original_cert = public.read_bytes()
                    tls_context(args.lan_ip, None, None)
                    self.assertEqual(public.read_bytes(), original_cert)
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    context.load_verify_locations(cadata=original_cert)
                    url = f"https://{args.lan_ip}:{port}/api/v1/status"
                    async def admin(action):
                        return await asyncio.to_thread(command, Path(temp), action, port, settings.instance_id)

                    if managed:
                        pairing = (await admin("pair"))["pairing_code"]
                        self.assertTrue((await admin("pair"))["pairing_code"] == pairing)
                    else:
                        pairing = next(line for line in output.getvalue().splitlines() if line.startswith(args.lan_ip))
                    address, token = pairing.split()
                    self.assertEqual(address, f"{args.lan_ip}:{port}")
                    self.assertRegex(token, "^[0-9a-f]{64}$")
                    async with httpx.AsyncClient(verify=context, trust_env=False) as client:
                        local = await client.get(f"http://127.0.0.1:{port}/api/v1/status")
                        self.assertEqual((await client.get(url)).status_code, 401)
                        lan = await client.get(url, headers={"authorization": "Bearer " + token})
                        # Both listeners can be reachable before the worker finishes its handshake.
                        async with asyncio.timeout(15):
                            while lan.json()["worker"]["state"] == "starting":
                                await asyncio.sleep(.05)
                                lan = await client.get(url, headers={"authorization": "Bearer " + token})
                        self.assertEqual(lan.json()["instance_id"], local.json()["instance_id"])
                        self.assertNotIn(token, lan.text)
                        self.assertIn("lan", lan.json())
                        self.assertEqual(lan.json()["worker"]["state"], "ready")
                        client.headers["Authorization"] = "Bearer " + token
                        base = f"https://{args.lan_ip}:{port}"
                        if hybrid:
                            return await self.check_hybrid(client, base, port, settings.instance_id, admin)
                        lease = await client.post(base + SESSION + "acquire", json={}, headers={
                            "x-vcc-instance": local.json()["instance_id"], "x-vcc-generation": "1"})
                        owner = {"x-vcc-session": lease.raise_for_status().json()["token"]}
                        block = await client.post(base + SESSION + "test", headers=owner, json={"fixture": True})
                        self.assertEqual(block.raise_for_status().json()["path"], "/test")
                        del client.headers["Authorization"]
                        local = await client.get(f"http://127.0.0.1:{port}/api/v1/status")
                        self.assertTrue(local.json()["audio_session"]["busy"])
                        if managed:
                            self.assertTrue(local.json()["lan"]["paired"])
                            self.assertTrue(local.json()["lan"]["certificate_sha256"])
                            self.assertNotIn("certificate_path", lan.json()["lan"])
                            self.assertNotIn(token, output.getvalue() + local.text)
                            self.assertNotEqual((await client.post(f"http://127.0.0.1:{port}" + PATH, json={})).status_code, 200)
                            new = (await admin("rotate"))["pairing_code"].split()[1]
                            self.assertNotEqual(new, token)
                            self.assertEqual((await client.get(url, headers=AUTH)).status_code, 401)
                            self.assertEqual((await client.get(url, headers={"authorization": "Bearer " + token})).status_code, 401)
                            good = {"authorization": "Bearer " + new}
                            self.assertEqual((await client.get(url, headers=good)).status_code, 200)
                            self.assertEqual((await client.post(base + PATH, headers=good, json={})).status_code, 404)
                            local_url = f"http://127.0.0.1:{port}/api/v1/status"
                            self.assertFalse((await client.get(local_url)).json()["audio_session"]["busy"])
                            await admin("disconnect")
                            self.assertEqual((await client.get(url, headers=good)).status_code, 401)
                            self.assertFalse((await client.get(local_url)).json()["lan"]["paired"])
                finally:
                    for server in servers:
                        if type(server) is uvicorn.Server:
                            server.should_exit = True
                    await asyncio.wait_for(host, timeout=10)
                    self.assertFalse(list((Path(temp) / "state").glob("control-*.bin")))
