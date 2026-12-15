"""Windows desktop updater tests with synthetic packages and a loopback HTTPS fixture."""
import base64
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
import uuid
import zipfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from scripts import build_desktop as desktop


@unittest.skipUnless(os.name == "nt", "Windows desktop packages")
class DesktopCenter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Windows sandbox TEMP can itself be >120 characters.
        work = tempfile.TemporaryDirectory(dir=Path.cwd() if len(tempfile.gettempdir())>90 else None)
        cls.addClassCleanup(work.cleanup)
        base = cls.base = Path(work.name).resolve() / "G 日本語"
        base.mkdir()
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        cls.center = desktop.compile_center(base, cls.key, "")
        csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        cls.transfer = base / "Transfer.exe"
        subprocess.run([str(csc), "/nologo", "/out:" + str(cls.transfer), "/r:System.Windows.Forms.dll", "/r:" + str(cls.center),
                        Path(__file__).with_name("CenterTransfer.cs")], check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        stub = base / "Stub.cs"
        stub.write_text("""
using System;
using System.IO;
class Stub {
    static int Main(string[] args) {
        if (args.Length==1 && args[0]=="--self-test")
            return File.Exists("fail-probe") && File.ReadAllText("licenses/VoiceChangerNative/LICENSE")=="2"?1:0;
        File.WriteAllText("opened",String.Join(" ",args));
        return 0;
    }
}""", encoding="utf8")
        subprocess.run([str(csc), "/nologo", "/target:winexe", "/out:" + str(base / "Stub.exe"), stub],
                       check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        for sequence in (1, 2):
            folder = base / str(sequence)
            folder.mkdir()
            version = str(sequence)
            exe = (base / "Stub.exe").read_bytes()
            for name in ("client", "server"):
                file = folder / desktop.APP[name]
                with zipfile.ZipFile(file, "x") as z:
                    if name == "client":
                        z.writestr("VoiceChangerNative.exe", exe)
                        z.writestr("licenses/VoiceChangerNative/LICENSE", version)
                        z.writestr("licenses/VoiceChangerNative/THIRD-PARTY-NOTICES.txt", "notices")
                    else:
                        z.writestr("VoiceChangerServer.exe", exe)
                        for path in ("scripts/offline.py", "scripts/native-setup.ps1", "scripts/vcctl.py",
                                     "host/__main__.py", "scripts/hybrid_profiles.py",
                                     "server/requirements/windows-hybrid.lock"):
                            z.writestr(path, version)
            desktop.assemble(folder, combined=True, config=(cls.key, "", "", version, sequence))

    def setUp(self):
        self.root = self.base / uuid.uuid4().hex
        self.root.mkdir()
        self.target = self.root / "Client"
        self.marker = self.target / "licenses/VoiceChangerNative/LICENSE"

    def run_center(self, *args, ok=True):
        result = subprocess.run([self.center, *args], cwd=self.root, timeout=30, capture_output=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)

    def apply(self, version, app="client", ok=True, index=None, archive=None):
        package = self.base / str(version)
        self.run_center("--action", "apply", "--app", app, "--root", self.root / app.title(),
                        "--archive", archive or package / desktop.APP[app],
                        "--index", index or package / "desktop.json", ok=ok)

    def test_hidden_engine_selector_preserves_active_or_recommends_hybrid(self):
        state = self.root / "state/active.json"
        state.parent.mkdir()
        for lang, current, expected in (("zh", None, "rvc-hybrid"), ("ja", {"version": "1"}, "vcc"),
                                        ("en", {"engine_id": "rvc-official"}, "rvc-official")):
            if current:
                state.write_text(json.dumps(dict(current=current)))
            files = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
            output = subprocess.check_output([self.transfer, "--engines", lang], cwd=self.root, timeout=15,
                                             text=True, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(output.splitlines(), [expected, "rvc-hybrid", "vcc", "rvc-official"])
            self.assertEqual(files, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_upgrade_preserves_data_and_refuses_downgrade(self):
        self.apply(1)
        for name in ["config/audio.json", "recordings/a.wav", "other.txt"]:
            file = self.target / name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(b"keep")
        self.apply(2)
        self.assertEqual(self.marker.read_text(), "2")
        self.apply(1, ok=False)
        self.assertEqual(self.marker.read_text(), "2")
        for name in ["config/audio.json", "recordings/a.wav", "other.txt"]:
            self.assertEqual((self.target / name).read_bytes(), b"keep")

    def test_rollback_after_installed_probe_and_busy(self):
        self.apply(1)
        with (self.target / ".desktop/app.lock").open("rb"):
            self.apply(2, ok=False)
        self.assertEqual(self.marker.read_text(), "1")
        (self.target / "fail-probe").touch()
        self.apply(2, ok=False)
        self.assertEqual(self.marker.read_text(), "1")
        self.assertFalse((self.target / ".desktop/rollback.json").exists())
        (self.target / "fail-probe").unlink()
        self.apply(2)

    def test_reject_catalog_and_package_changes(self):
        self.apply(1)
        index = self.root / "invalid.json"
        raw = json.loads((self.base / "2/desktop.json").read_bytes())
        payload = json.loads(base64.b64decode(raw["payload"]))
        raw["payload"] = desktop.b64(b"{}")
        index.write_text(json.dumps(raw))
        self.apply(2, ok=False, index=index)
        for field, value in (("platform", "other"), ("expires", 0)):
            index.write_bytes(desktop.signed(payload | {field: value}, self.key))
            self.apply(2, ok=False, index=index)
        self.apply(2, ok=False, archive=self.base / "1" / desktop.APP["client"])
        archive = self.root / "extra.zip"
        shutil.copyfile(self.base / "2" / desktop.APP["client"], archive)
        with zipfile.ZipFile(archive, "a") as z:
            z.writestr("../escaped", "invalid")
        payload["components"]["client"].update(size=archive.stat().st_size, sha256=desktop.sha(archive.read_bytes()))
        index.write_bytes(desktop.signed(payload, self.key))
        self.apply(2, ok=False, index=index)
        self.assertEqual(self.marker.read_text(), "1")
        self.assertFalse(list(self.root.rglob("escaped")))

    def test_interrupted_update_can_recover_at_startup(self):
        self.apply(1)
        work = self.target / ".desktop"
        operation = work / uuid.uuid4().hex
        with zipfile.ZipFile(self.base / "2" / desktop.APP["client"]) as z:
            z.extractall(operation / "new")
        old = self.target / "desktop-app.json"
        shutil.copyfile(old, operation / "previous.json")
        files = json.loads(base64.b64decode(json.loads(old.read_bytes())["payload"]))["files"]
        (operation / "existing.json").write_text(json.dumps([*files, old.name]))
        marker = operation / "old" / self.marker.relative_to(self.target)
        marker.parent.mkdir(parents=True)
        shutil.copyfile(self.marker, marker)
        (work / "rollback.json").write_text(json.dumps(operation.name))
        self.marker.write_text("2")
        self.run_center("--action", "recover", "--root", self.target, "--app", "client")
        self.assertEqual(self.marker.read_text(), "1")
        self.assertFalse((work / "rollback.json").exists())
        self.apply(2)

    def test_bundle_and_engine_lock(self):
        with zipfile.ZipFile(self.base / "1" / desktop.BUNDLE) as z:
            self.assertEqual({p.split("/")[0] for p in z.namelist()}, {"Client", "Server", "Start.bat"})
            z.extractall(self.root)
        server = self.root / "Server"
        (server / "state").mkdir()
        with (server / "state/component.lock").open("a+b"):
            self.apply(2, app="server", ok=False)
        self.assertEqual((server / "scripts/vcctl.py").read_text(), "1")
        self.apply(2, app="server")
        self.assertEqual((server / "scripts/vcctl.py").read_text(), "2")
        self.assertEqual((server / "server/requirements/windows-hybrid.lock").read_text(), "2")

    def test_proxy_https_cancel_resume_upgrade(self):
        self.apply(1)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "desktop.invalid")])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(1).not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=1))
                .sign(key, hashes.SHA256()))
        pem = self.root / "loopback.pem"
        pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) +
                        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(pem)
        requests = []
        # Add a large noncompressible part to ensure cancellation before EOF.
        archive = self.base / "2" / desktop.APP["client"]
        with zipfile.ZipFile(archive) as z:
            package = self.root / desktop.APP["client"]
            with zipfile.ZipFile(package, "w") as out:
                for item in z.namelist():
                    out.writestr(item, z.read(item))
                out.writestr("licenses/VoiceChangerNative/sample", os.urandom(160000))
        desktop.assemble(self.root, config=(self.key, "", "https://desktop.invalid/", "2", 2))
        payload = package.read_bytes()
        index = (self.root / "desktop.json").read_bytes()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_CONNECT(self):
                if self.path != "desktop.invalid:443":
                    self.send_error(403)
                    return
                self.send_response(200)
                self.end_headers()
                with tls.wrap_socket(self.connection, server_side=True) as sock:
                    Handler(sock, self.client_address, self.server)

            def do_GET(self):
                start = int(self.headers.get("Range", "bytes=0-")[6:-1])
                requests.append((self.path, start, self.headers.get("If-Range")))
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "https://untrusted.invalid/target")
                    self.end_headers()
                    return
                data = payload if self.path == "/" + package.name else index
                self.send_response(206 if start else 200)
                if start:
                    self.send_header("Content-Range", f"bytes {start}-{len(data)-1}/{len(data)}")
                self.send_header("ETag", '"v2"')
                self.send_header("Content-Length", str(len(data)-start))
                self.end_headers()
                try:
                    self.wfile.write(data[start:])
                except (ConnectionError, ssl.SSLError):
                    pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                result = subprocess.run([self.transfer, desktop.b64(cert.public_bytes(serialization.Encoding.DER)),
                                         f"http://127.0.0.1:{server.server_port}"],
                                        creationflags=subprocess.CREATE_NO_WINDOW, cwd=self.root,
                                        timeout=35, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr.decode("mbcs", "replace"))
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual([p for p, _, _ in requests], ["/desktop.json", "/" + package.name,
                                                       "/" + package.name, "/redirect"])
        self.assertGreater(requests[2][1], 0)
        self.assertEqual(requests[2][2], '"v2"')
        self.apply(2, index=self.root / "desktop.json", archive=self.root / "client.zip")
        self.assertEqual(self.marker.read_text(), "2")

    def test_start_peer_without_checking_a_feed(self):
        self.apply(1)
        self.apply(1, "server")
        self.run_center("--action", "open", "--root", self.root / "Server", "--app", "server",
                        "--lang", "ja", "--port", "19081")
        self.run_center("--action", "open", "--root", self.target, "--app", "client")
        import time
        for folder, expected in [(self.target, "--port 19081"), (self.root / "Server", "")]:
            for _ in range(100):
                if (folder / "opened").is_file():
                    break
                time.sleep(.02)
            self.assertEqual((folder / "opened").read_text(), expected)
