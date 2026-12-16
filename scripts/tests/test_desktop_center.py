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
from unittest.mock import patch

from cryptography import x509
from cryptography.exceptions import InvalidSignature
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
                        "--archive", archive or package / desktop.release_zip(desktop.APP[app], str(version)),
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

    def test_legacy_updater_migrates_and_rolls_back(self):
        self.apply(1)
        receipt = self.target / "desktop-app.json"
        data = json.loads(base64.b64decode(json.loads(receipt.read_bytes())["payload"]))
        data["files"][desktop.OLD_CENTER] = data["files"].pop(desktop.CENTER)
        receipt.write_bytes(desktop.signed(data, self.key))
        updater = self.target / "update.exe"
        old = self.target / desktop.OLD_CENTER
        updater.rename(old)
        (self.target / "fail-probe").touch()
        self.apply(2, ok=False)
        self.assertTrue(old.is_file())
        self.assertFalse(updater.exists())
        (self.target / "fail-probe").unlink()
        self.apply(2)
        self.assertTrue(updater.is_file())
        self.assertFalse(old.exists())

    def test_frozen_legacy_release(self):
        feed = "https://desktop.invalid/desktop.json"
        assets = "https://desktop.invalid/v1/"
        name = "vcc-engine-1.2.0-windows-x64-cuda.zip"
        first = self.root / "first"
        first.mkdir()
        with zipfile.ZipFile(first / name, "x") as z:
            z.writestr("manifest.json", json.dumps(dict(engine="vcc", version="1.2.0", wheels=False, profile="cuda")))
        with patch.dict(os.environ, VC_DESKTOP_NOTES="First", VC_VCC_RELEASE="first"):
            desktop.assemble(first, config=(self.key, feed, assets, "1.0.0", 2))
        original = first / desktop.INDEX
        with patch.dict(os.environ, VC_DESKTOP_NOTES="Next", VC_VCC_RELEASE=str(original)):
            desktop.assemble(self.root, config=(self.key, feed, "https://desktop.invalid/v2/", "2.0.0", 3))
        entry = json.loads(base64.b64decode(json.loads((self.root / desktop.INDEX).read_bytes())["payload"]))
        self.assertEqual(entry["components"]["vcc"]["url"], assets + name)
        self.assertEqual(entry["components"]["vcc"]["sha256"], desktop.sha((first / name).read_bytes()))
        self.assertFalse((self.root / name).exists())
        envelope = json.loads(original.read_bytes())
        envelope["payload"] = desktop.b64(b"{}")
        original.write_text(json.dumps(envelope))
        with self.assertRaises(InvalidSignature):
            desktop.frozen_vcc(original, self.key)

    def test_legacy_expiry_is_ignored_without_weakening_integrity_checks(self):
        raw = json.loads((self.base / "2/desktop.json").read_bytes())
        catalog = json.loads(base64.b64decode(raw["payload"]))
        catalog.pop("publishedAt", None)
        for item in catalog["components"].values():
            item.pop("publishedAt", None)
        index = self.root / "legacy.json"
        index.write_bytes(desktop.signed(catalog | {"expires": 1}, self.key))
        self.apply(2, index=index)
        self.apply(1, ok=False)
        self.apply(2, index=index, archive=self.base / "1" / desktop.release_zip(desktop.APP["client"], "1"), ok=False)

    def test_catalog_refresh_keeps_app_sequences(self):
        raw = json.loads((self.base / "2/desktop.json").read_bytes())
        catalog = json.loads(base64.b64decode(raw["payload"]))
        index = self.root / "new.json"
        index.write_bytes(desktop.signed(catalog | {"sequence": 9}, self.key))
        self.apply(2, index=index)
        catalog["components"]["client"]["sequence"] = 1
        index.write_bytes(desktop.signed(catalog, self.key))
        self.apply(2, index=index, ok=False)
        index.write_bytes(desktop.signed(catalog | {"schema": 1}, self.key))
        self.apply(2, index=index)

    def test_alpha_independent_engine_release(self):
        feed = "https://desktop.invalid/alpha/desktop.json"
        assets = "https://desktop.invalid/first/"
        first, update = self.root / "first", self.root / "update"
        first.mkdir()
        update.mkdir()
        version = "0.1.0-alpha.1"
        for app, name in desktop.APP.items():
            shutil.copyfile(self.base / "1" / desktop.release_zip(name, "1"), first / name)

        def engine(folder, key, ver):
            profile = desktop.ENGINE_PROFILES[key]
            path = folder / f"{key}-engine-{ver}-windows-x64-{profile}.zip"
            with zipfile.ZipFile(path, "x") as z:
                z.writestr("manifest.json", json.dumps(dict(engine=key, version=ver, wheels=False, profile=profile)))

        for key in desktop.ENGINE_PROFILES:
            engine(first, key, "1.0.0")
        with patch.dict(os.environ, VC_DESKTOP_NOTES="First", VC_VCC_RELEASE="first", VC_DESKTOP_PUBLISHED_AT="1704067200"):
            desktop.assemble(first, combined=True, config=(None, feed, assets, version, 2))
        original = first / desktop.INDEX
        before = json.loads(original.read_bytes())
        self.assertTrue(before["unsignedAlpha"])
        engine(update, "rvc-hybrid", "1.15.0")
        with patch.dict(os.environ, VC_DESKTOP_NOTES="Hybrid", VC_DESKTOP_PREVIOUS=str(original),
                        VC_DESKTOP_PUBLISHED_AT="1735689600"):
            with patch.object(desktop, "compile_center", side_effect=AssertionError("unneeded build")):
                desktop.assemble(update, catalog_only=True, config=(None, feed, assets+"next/", version, 3))
                with self.assertRaisesRegex(ValueError, "sequence"):
                    desktop.assemble(update, catalog_only=True, config=(None, feed, assets, version, 2))
        index = update / desktop.INDEX
        after = json.loads(index.read_bytes())
        for key in ("client", "server", "rvc-official", "vcc"):
            self.assertEqual(before["components"][key], after["components"][key])
        self.assertEqual(after["components"]["rvc-hybrid"]["sequence"], 3)
        self.assertNotIn("expires", after)
        self.assertEqual(after["publishedAt"], 1735689600)
        self.assertEqual(after["components"]["rvc-hybrid"]["publishedAt"], 1735689600)
        for app in ("client", "server"):
            item = after["components"][app]
            self.assertEqual(item["publishedAt"], 1704067200)
            with zipfile.ZipFile(first / item["name"]) as archive:
                self.assertEqual(json.loads(archive.read("desktop-app.json"))["publishedAt"], 1704067200)
        self.assertEqual(len(list(update.glob("*.zip"))), 1)
        client = first / desktop.release_zip(desktop.APP["client"], version)
        self.apply(1, archive=client, index=index, ok=False)  # Signed updater never accepts Alpha.
        self.center = self.root / "alpha.exe"
        with zipfile.ZipFile(client) as z:
            self.center.write_bytes(z.read(desktop.CENTER))
        self.apply(1, archive=client, index=index)
        self.assertEqual(self.marker.read_text(), "1")
        self.apply(2, ok=False)
        after["components"]["client"]["sha256"] = "0" * 64
        index.write_text(json.dumps(after))
        self.apply(1, archive=client, index=index, ok=False)

    def test_alpha_requires_explicit_opt_in(self):
        with patch.dict(os.environ, VC_DESKTOP_VERSION="0.1.0-alpha.1", VC_DESKTOP_SEQUENCE="2",
                        VC_DESKTOP_FEED="https://example.invalid/desktop.json",
                        VC_DESKTOP_ASSETS="https://example.invalid/first", VC_DESKTOP_SIGNING_KEY="",
                        VC_DESKTOP_UNSIGNED_ALPHA=""):
            with self.assertRaises(ValueError):
                desktop.settings()
            os.environ["VC_DESKTOP_UNSIGNED_ALPHA"] = "1"
            self.assertIsNone(desktop.settings()[0])
            os.environ["VC_DESKTOP_VERSION"] = "1.0.0"
            with self.assertRaises(ValueError):
                desktop.settings()

    def test_versioned_names(self):
        archive = desktop.release_zip(desktop.BUNDLE, "1.2.3-rc.1")
        self.assertEqual(archive, "voice-changer-desktop-1.2.3-rc.1-windows-x64.zip")
        with zipfile.ZipFile(self.base / "1" / desktop.release_zip(desktop.BUNDLE, "1")) as z:
            for app in ("Client", "Server"):
                self.assertIn(app + "/update.exe", z.namelist())
                self.assertNotIn(app + "/" + desktop.OLD_CENTER, z.namelist())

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
        for field, value in (("platform", "other"), ("sequence", 0)):
            index.write_bytes(desktop.signed(payload | {field: value}, self.key))
            self.apply(2, ok=False, index=index)
        self.apply(2, ok=False, archive=self.base / "1" / desktop.release_zip(desktop.APP["client"], "1"))
        archive = self.root / "extra.zip"
        shutil.copyfile(self.base / "2" / desktop.release_zip(desktop.APP["client"], "2"), archive)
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
        with zipfile.ZipFile(self.base / "2" / desktop.release_zip(desktop.APP["client"], "2")) as z:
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
        with zipfile.ZipFile(self.base / "1" / desktop.release_zip(desktop.BUNDLE, "1")) as z:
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
        archive = self.base / "2" / desktop.release_zip(desktop.APP["client"], "2")
        with zipfile.ZipFile(archive) as z:
            package = self.root / desktop.APP["client"]
            with zipfile.ZipFile(package, "w") as out:
                for item in z.namelist():
                    out.writestr(item, z.read(item))
                out.writestr("licenses/VoiceChangerNative/sample", os.urandom(160000))
        desktop.assemble(self.root, config=(self.key, "", "https://desktop.invalid/", "2", 2))
        package = self.root / desktop.release_zip(desktop.APP["client"], "2")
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
