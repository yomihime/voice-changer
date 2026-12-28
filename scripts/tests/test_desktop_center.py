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
from scripts import build_desktop as desktop, stable_release as stable

PREVIEW = "https://raw.githubusercontent.com/yomihime/voice-changer/updates/preview/windows-x64/desktop.json"
STABLE = PREVIEW.replace("/preview/", "/stable/")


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
        subprocess.run([str(csc), "/nologo", "/out:" + str(cls.transfer), "/r:System.Windows.Forms.dll",
                        "/r:System.Drawing.dll", "/r:System.Web.Extensions.dll", "/r:" + str(cls.center),
                        Path(__file__).with_name("CenterTransfer.cs")], check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        stub = base / "Stub.cs"
        migrate = base / "Migrate.cs"
        migrate.write_text("""
using System;
class Migrate {
    static int Main(string[] args) {
        var type=typeof(VoiceChanger.Network).Assembly.GetType("VoiceChanger.Migration");
        try {
            var counts=(int[])type.GetMethod("Import").Invoke(null,new object[]{
                args[0],args[1],args[2],System.Threading.CancellationToken.None});
            Console.WriteLine(String.Join(",",counts));
            return 0;
        } catch(Exception e) {Console.Error.WriteLine(e);return 1;}
    }
}""", encoding="utf8")
        cls.migrate = base / "Migrate.exe"
        subprocess.run([str(csc), "/nologo", "/out:" + str(cls.migrate), "/r:" + str(cls.center), migrate],
                       check=True, creationflags=subprocess.CREATE_NO_WINDOW)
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

    def test_center_repeated_dpi_changes_and_proxy(self):
        for lang, app in (("zh", "client"), ("ja", "server"), ("en", "client")):
            with self.subTest(lang=lang, app=app):
                subprocess.run([self.transfer, "--layout", lang, app], cwd=self.root, check=True,
                               timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)

    def setUp(self):
        self.root = self.base / uuid.uuid4().hex
        self.root.mkdir()
        self.target = self.root / "Client"
        self.marker = self.target / "licenses/VoiceChangerNative/LICENSE"

    def run_center(self, *args, ok=True):
        result = subprocess.run([self.center, *args], cwd=self.root, timeout=30, capture_output=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        return result

    def test_signed_updater_explains_alpha_migration_without_modifying_install(self):
        self.apply(1)
        index = self.root / "alpha.json"
        index.write_bytes(b'{"unsignedAlpha":true}')
        result = self.run_center("--action", "apply", "--app", "client", "--root", self.target,
                                 "--archive", self.base / "2" / desktop.release_zip(desktop.APP["client"], "2"),
                                 "--index", index, ok=False)
        self.assertIn(b"Unsigned Alpha", result.stderr)
        self.assertEqual(self.marker.read_text(), "1")

    def migrate_data(self, old, app, expected):
        result = subprocess.run([self.migrate, old, self.root / app.title(), app], capture_output=True,
                                cwd=self.root, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, int(expected is None), result.stderr)
        if expected:
            self.assertEqual(result.stdout.strip().decode(), expected)

    def test_migrate_client_preferences_without_credentials_or_overwrite(self):
        self.apply(1)
        old = self.root / "alpha"
        config = old / "config"
        config.mkdir(parents=True)
        (old / "VoiceChangerNative.exe").write_bytes(b"never execute")
        client = dict(format="vc-client-1", host="127.0.0.1", port=18888, page=1, theme="dark", language=2,
                      window=[-20, 10, 980, 720], hybridRuntime="ort", hybridProfile="mix-g0a-c-v1h-qa")
        dsp = dict(denoise=False, gate=.01, highPassHz=100, lowPassHz=15000)
        audio = dict(format="vc-routes-1", input="a", output="b", monitor="", dry=False, gains=[1, .8, 0],
                     processing=dsp, bufferLimitMs=800)
        key = '[18888,"legacy",1,"model","model.pth","",48000,true,false]'
        preset = dict(tran=2, indexRatio=.7, protect=.3, rmsMixRate=.5, volumeMode="rms")
        models = dict(format="vc-models-1", presets={key: preset})
        ctrl_n = (ord("N") << 16) | 2
        keys = dict(format="vc-hotkeys-1", bindings=dict(next=ctrl_n))
        dest = self.target / "config"

        def write(*sections):
            for name, data in zip(("client", "audio", "models", "hotkeys"), sections):
                (config / f"{name}.json").write_text(json.dumps(data | dict(token="secret")))

        for invalid in [
            (dict(format="vc-client-1", host="127.0.0.1"), audio | dict(gains=[11, 0, 0]),
             models | dict(presets={key: preset | dict(tran=25)}), keys | dict(bindings=dict(next=123))),
            (client | dict(port=0), audio | dict(processing=dsp | dict(lowPassHz=1000, highPassHz=1100)),
             models | dict(presets={key: {}}), keys | dict(bindings=dict(next=ctrl_n, reset=ctrl_n))),
            (client | dict(hybridProfile="bad"), audio | dict(dry="no"),
             models | dict(presets={key: preset | dict(protect=.6)}),
             keys | dict(bindings=dict(next=(ord("O") << 16) | 2))),
        ]:
            write(*invalid)
            self.migrate_data(old, "client", "0,4")
            self.assertFalse(dest.exists())
        write(client, audio, models, keys)
        (config / "network.json").write_text("secret")
        before = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
        with (self.target / ".desktop/app.lock").open("rb"):
            self.migrate_data(old, "client", None)
        self.migrate_data(old, "client", "4,0")
        for name, data in zip(("client", "audio", "models", "hotkeys"), (client, audio, models, keys)):
            self.assertEqual(json.loads((dest / f"{name}.json").read_bytes()), data)
        self.assertFalse((dest / "network.json").exists())
        (dest / "client.json").write_bytes(b"keep")
        self.migrate_data(old, "client", "0,4")
        self.assertEqual((dest / "client.json").read_bytes(), b"keep")
        self.assertEqual(before, {p: p.read_bytes() for p in old.rglob("*") if p.is_file()})

    def test_migrate_beatrice_and_reject_invalid_metadata(self):
        self.apply(1, "server")
        old = self.root / "alpha"
        old.mkdir()
        (old / "VoiceChangerServer.exe").touch()
        slots = Path("server/model_dir")
        data = dict(voiceChangerType="BeatriceV2", slotIndex=-1, version="2.0.0-rc.0",
                    modelFile="voice.onnx", speakers={"0": "Voice"}, beatriceBlockMs=160)
        for n, changes in enumerate([{}, dict(beatriceBlockMs=120), dict(slotIndex=1), dict(indexFile="x.index"),
                                     dict(speakers={}), dict(version="bad"), dict(beatriceBlockMs=None)]):
            slot = old / slots / str(n)
            slot.mkdir(parents=True)
            (slot / "params.json").write_text(json.dumps(data | changes))
            (slot / "voice.onnx").write_bytes(b"graph")
            (slot / "x.index").write_bytes(b"index")
        prefs = Path(".runtime/server-gui/settings.json")
        (old / prefs.parent).mkdir(parents=True)
        (old / prefs).write_text('{"theme":2}')
        # A directory collision forces File.Move to fail after writing the temporary file.
        dest = self.root / "Server"
        (dest / prefs).mkdir(parents=True)
        self.migrate_data(old, "server", "1,7")
        self.assertFalse(list((dest / prefs.parent).glob("*.tmp")))
        self.assertEqual({p.name for p in (dest / slots).iterdir()}, {"0"})
        self.assertEqual(json.loads((dest / slots / "0/params.json").read_bytes()), data)

    def test_migrate_server_slots_atomically_and_keep_lan_off(self):
        self.apply(1, "server")
        old, dest = self.root / "alpha", self.root / "Server"
        prefs = Path(".runtime/server-gui/settings.json")
        (old / prefs.parent).mkdir(parents=True)
        (old / prefs).write_text('{"theme":2,"lan":true,"token":"secret"}')
        (old / "VoiceChangerServer.exe").touch()
        slots = Path("server/model_dir")
        for number in range(5):
            slot = old / slots / str(number)
            slot.mkdir(parents=True)
            model = "../bad.pth" if number == 2 else "voice.pth"
            (slot / "params.json").write_text(json.dumps(dict(voiceChangerType="RVC", modelFile=model,
                                                               indexFile="voice.index", iconFile="cover.png")))
            (slot / "voice.pth").write_bytes(b"model")
            (slot / "cover.png").write_bytes(b"icon")
            (slot / "script.py").write_bytes(b"skip")
            if number != 1:
                (slot / "voice.index").write_bytes(b"index")
        os.link(slot / "voice.pth", old / "hardlink")
        (dest / slots / "3").mkdir(parents=True)
        with (dest / "state/component.lock").open("rb"):
            self.migrate_data(old, "server", None)
        self.migrate_data(old, "server", "2,4")
        self.assertEqual(json.loads((dest / prefs).read_bytes()), {"theme": 2})
        self.assertEqual({p.name for p in (dest / slots).iterdir()}, {"0", "3"})
        self.assertEqual({p.name for p in (dest / slots / "0").iterdir()},
                         {"params.json", "voice.pth", "voice.index", "cover.png"})
        self.assertEqual(list((dest / slots / "3").iterdir()), [])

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

    def channel(self, feed, *actions, app="client", lang="en", unsigned=False, ok=True, cwd=None):
        tool = self.transfer
        if feed:
            folder = self.root / ("build-" + desktop.sha((feed + str(unsigned)).encode())[:8])
            tool = folder / self.transfer.name
            if not tool.exists():
                folder.mkdir()
                desktop.compile_center(folder, None if unsigned else self.key, feed)
                shutil.copyfile(self.transfer, tool)
        result = subprocess.run([tool, "--channel", lang, app, *actions], cwd=cwd or self.root, timeout=20,
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        if ok:
            return json.loads(result.stdout.decode("utf-8-sig"))
        return result.stderr

    def stable_files(self, *, hybrid_versions=None):
        folder = self.root / "stable"
        folder.mkdir()
        self.stable_center = desktop.compile_center(folder, self.key, stable.FEED)
        manifests = {}
        for publisher, ids in stable.OWNERS.items():
            output = folder / publisher
            output.mkdir()
            rows = {k: [] for k in ids}
            for sequence, desktop_version in enumerate(("1.0.0", "1.1.0"), 1):
                version = (hybrid_versions[sequence - 1] if hybrid_versions and publisher == stable.HYBRID
                           else desktop_version)
                for component in ids:
                    if component in ("vcc", "rvc-official") and sequence > 1:
                        continue
                    asset = output / stable.filename(component, version)
                    minimums = dict(minClient="1.0.0", minServer="1.0.0" if publisher == stable.MAIN else desktop_version)
                    if hybrid_versions and publisher == stable.HYBRID:
                        minimums["minClient"] = desktop_version
                    if component in desktop.APP:
                        base = self.base / str(sequence) / desktop.release_zip(desktop.APP[component], str(sequence))
                        shutil.copyfile(base, asset)
                        desktop.wrap(asset, component, self.stable_center.read_bytes(), version, sequence, self.key,
                                     sequence, minimums=minimums)
                    else:
                        with zipfile.ZipFile(asset, "x") as z:
                            z.writestr("manifest.json", json.dumps(dict(engine=component, version=version)))
                    rows[component].append(dict(version=version, sequence=sequence, publishedAt=sequence, protocol=1,
                                                name=asset.name, url=stable.url(publisher, version, asset.name),
                                                sha256=desktop.sha(asset.read_bytes()), size=asset.stat().st_size,
                                                workerABI=1, runtimeFormat=2, **minimums))
                catalog = dict(schema=3, channel="stable", publisher=publisher, sequence=sequence, publishedAt=sequence,
                               notes=publisher, platform="windows-x64", releases=rows,
                               components={key: values[-1] for key, values in rows.items()})
                path = output / ("manifest.json" if sequence == 2 else "old.json")
                path.write_bytes(desktop.signed(catalog, self.key))
                stable.read_signed(path, publisher, self.key.public_key())
                manifests[publisher, sequence] = path
        return manifests

    def install_stable(self, app, manifest, version, ok=True):
        archive = manifest.parent / stable.filename(app, version)
        result = subprocess.run([self.stable_center, "--action", "apply", "--app", app,
                                 "--root", self.root / app.title(), "--index", manifest, "--archive", archive],
                                cwd=self.root, timeout=20, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)

    def test_stable_independent_offline_updates_and_prerequisites(self):
        manifests = self.stable_files()
        server = self.root / "Server"
        self.install_stable("server", manifests[stable.MAIN, 1], "1.0.0")
        client = manifests[stable.CLIENT, 2]
        hybrid = manifests[stable.HYBRID, 2]
        # Both the GUI and --action apply must resolve the same earlier compatible ZIP.
        self.install_stable("client", client, "1.1.0", ok=False)
        self.install_stable("client", client, "1.0.0")
        self.assertEqual(self.marker.read_text(), "1")
        def inspect(*args):
            return self.channel(stable.FEED, "--target", "2", *args, app="server", cwd=server)
        state = inspect("--catalog", hybrid)
        self.assertIn("Available  1.0.0", state["info"])
        self.assertIn("Server ≥ 1.1.0", state["status"])
        self.assertFalse(state["enabled"])
        archive = hybrid.parent / stable.filename("rvc-hybrid", "1.1.0")
        self.assertFalse(inspect("--import", archive)["save"])
        self.assertFalse((server / "packages" / archive.name).exists())
        self.install_stable("server", manifests[stable.MAIN, 2], "1.1.0")
        self.install_stable("client", client, "1.1.0")
        self.assertEqual(self.marker.read_text(), "2")
        state = inspect("--import", archive)
        self.assertTrue(state["save"], state)
        self.assertFalse(state["apply"])
        self.assertEqual((server / "packages" / archive.name).read_bytes(), archive.read_bytes())
        for i, component in enumerate(("vcc", "rvc-official"), 3):
            archive = manifests[stable.MAIN, 2].parent / stable.filename(component, "1.0.0")
            result = inspect("--target", str(i), "--import", archive)
            self.assertTrue(result["save"], result)
            self.assertEqual((server / "packages" / archive.name).read_bytes(), archive.read_bytes())
        self.install_stable("server", manifests[stable.MAIN, 1], "1.0.0", ok=False)
        self.assertEqual((server / "scripts/vcctl.py").read_text(), "2")

    def test_independent_hybrid_versions_require_both_peers(self):
        manifests = self.stable_files(hybrid_versions=("1.19.0", "1.20.0"))
        server = self.root / "Server"
        hybrid = manifests[stable.HYBRID, 2]

        def available(version):
            state = self.channel(stable.FEED, "--target", "2", "--catalog", hybrid, app="server", cwd=server)
            self.assertIn("Available  " + version, state["info"])

        self.install_stable("server", manifests[stable.MAIN, 1], "1.0.0")
        self.install_stable("client", manifests[stable.CLIENT, 1], "1.0.0")
        available("1.19.0")
        self.install_stable("server", manifests[stable.MAIN, 2], "1.1.0")
        available("1.19.0")
        self.install_stable("client", manifests[stable.CLIENT, 2], "1.1.0")
        available("1.20.0")

    def test_stable_manifest_isolation_and_history(self):
        manifests = self.stable_files()
        old, new = [manifests[stable.CLIENT, i] for i in [1, 2]]
        def inspect(path, ok=False):
            return self.channel(stable.FEED, "--catalog", path, ok=ok)
        legacy = self.root / ".desktop/last-index.json"
        legacy.parent.mkdir()
        legacy.write_bytes(b"ignored")
        (legacy.parent / "channel.txt").write_text("preview")
        self.assertEqual(inspect(old, True)["feed"], stable.FEED)
        cache = legacy.parent / "stable/windows-x64/voice-changer-client.json"
        invalid = self.root / "bad.json"
        for path in (manifests[stable.HYBRID, 2], self.base / "2/desktop.json"):
            inspect(path)
        envelope = json.loads(new.read_bytes())
        invalid.write_text(json.dumps(envelope | dict(payload=desktop.b64(b"{}"))))
        self.assertIn(b"Invalid release signature", inspect(invalid))
        payload = json.loads(base64.b64decode(envelope["payload"]))
        head = payload["components"]["client"]
        for field, value in (("channel", "preview"), ("platform", "linux"), ("schema", 2), ("schema", "3")):
            invalid.write_bytes(desktop.signed(payload | {field: value}, self.key))
            inspect(invalid)
        for field, value in (("version", "1.1.0-rc.1"), ("minServer", None), ("minClient", "0.9.0"),
                             ("runtimeFormat", 1), ("workerABI", 2), ("protocol", 2),
                             ("url", head["url"].replace(stable.CLIENT, stable.MAIN))):
            wrong = head | {field: value}
            invalid.write_bytes(desktop.signed(payload | dict(components=dict(client=wrong),
                                releases=dict(client=[payload["releases"]["client"][0], wrong])), self.key))
            inspect(invalid)
        payload["releases"]["client"][0]["sha256"] = "f"*64
        invalid.write_bytes(desktop.signed(payload, self.key))
        self.assertIn(b"Conflicting Stable history", inspect(invalid))
        self.assertEqual(cache.read_bytes(), old.read_bytes())
        inspect(new, True)
        inspect(old)
        invalid.write_bytes(desktop.signed(payload | dict(notes="changed"), self.key))
        inspect(invalid)
        self.assertEqual(cache.read_bytes(), new.read_bytes())
        self.assertEqual(legacy.read_bytes(), b"ignored")

    def test_stable_standalone_server_and_unknown_peer(self):
        manifests = self.stable_files()
        self.install_stable("server", manifests[stable.MAIN, 2], "1.1.0")
        server = self.root / "Server"
        hybrid = manifests[stable.HYBRID, 2]
        def inspect():
            return self.channel(stable.FEED, "--target", "2", "--catalog", hybrid, app="server", cwd=server)
        self.assertIn("Available  1.1.0", inspect()["info"])
        record = dict(engine_id="rvc-hybrid", version="1.1.0", sha256="0"*64)
        (server / "state/active.json").write_text(json.dumps(dict(current=record)))
        self.assertIn("different package", inspect()["status"])
        self.target.mkdir()
        (self.target / "VoiceChangerNative.exe").touch()
        state = inspect()
        self.assertFalse(state["download"])
        self.assertIn("Cannot verify Client", state["status"])
        self.assertTrue(state["launch"])

    def test_channel_persistence_and_corrupt_preference(self):
        pref = self.root / ".desktop/channel.txt"
        self.assertEqual(self.channel(PREVIEW)["feed"], PREVIEW)
        self.assertEqual(self.channel(STABLE, app="server", lang="ja")["feed"], STABLE)
        self.assertFalse(pref.exists())
        self.assertEqual(self.channel(PREVIEW, "0", lang="zh")["feed"], STABLE)
        self.assertEqual(pref.read_bytes(), b"stable")
        self.assertEqual(self.channel(PREVIEW)["feed"], STABLE)
        pref.write_bytes(b"https://untrusted.invalid/")
        invalid = self.channel(PREVIEW)
        self.assertEqual((invalid["channel"], invalid["feed"]), (-1, ""))
        self.assertFalse(invalid["check"] or invalid["download"])
        self.assertTrue(invalid["enabled"] and invalid["launch"])
        self.assertIn("Select it again", invalid["hint"])
        self.assertEqual(self.channel(STABLE, "1", app="server")["feed"], PREVIEW)
        self.assertEqual(pref.read_bytes(), b"preview")
        self.assertEqual(self.channel(STABLE, app="server")["feed"], PREVIEW)

    def test_channel_fixed_for_local_custom_and_unsigned(self):
        pref = self.root / ".desktop/channel.txt"
        pref.parent.mkdir()
        pref.write_bytes(b"stable")
        for feed, unsigned in [("", False), (PREVIEW + "?custom", False), (PREVIEW, True)]:
            state = self.channel(feed, unsigned=unsigned)
            self.assertEqual(state["feed"], feed)
            self.assertFalse(state["enabled"])
            self.assertEqual(state["check"], bool(feed))
            self.assertEqual(state["download"], bool(feed))
            self.assertEqual(pref.read_bytes(), b"stable")

    def test_switch_clears_offer_but_keeps_signed_history(self):
        latest = self.base / "2/desktop.json"
        old = self.base / "1/desktop.json"
        history = self.root / ".desktop/last-index.json"
        index = json.loads(base64.b64decode(json.loads(latest.read_bytes())["payload"]))
        index["notes"] = "Release notes" * 80
        index["components"]["client"]["version"] = "2.0.0-beta"
        candidate = self.root / "beta.json"
        candidate.write_bytes(desktop.signed(index, self.key))
        self.assertIn(b"prereleases", self.channel(STABLE, "--catalog", candidate, ok=False))
        self.assertFalse(history.exists())
        state = self.channel(PREVIEW, "--catalog", candidate)
        self.assertIn("2.0.0-beta", state["info"])
        self.assertEqual(state["notes"], index["notes"])
        state = self.channel(PREVIEW, "--catalog", candidate, "0")
        self.assertEqual(state["feed"], STABLE)
        self.assertNotIn("2.0.0-beta", state["info"])
        self.assertEqual(state["notes"], "")
        self.assertIn(b"Downgrade blocked", self.channel(PREVIEW, "--catalog", old, ok=False))
        self.assertIn(b"conflicting component", self.channel(PREVIEW, "--catalog", latest, ok=False))
        self.assertEqual(history.read_bytes(), candidate.read_bytes())
        candidate.write_bytes(desktop.signed(index | {"sequence": 4}, self.key))
        envelope = json.loads(candidate.read_bytes())
        envelope["payload"] = json.loads(old.read_bytes())["payload"]
        candidate.write_text(json.dumps(envelope))
        self.assertIn(b"Invalid release signature", self.channel(PREVIEW, "--catalog", candidate, ok=False))

    def test_stable_older_than_installed_before_first_check(self):
        archive = self.base / "2" / desktop.release_zip(desktop.APP["client"], "2")
        with zipfile.ZipFile(archive) as z:
            z.extract("desktop-app.json", self.root)
        old = self.base / "1/desktop.json"
        index = json.loads(base64.b64decode(json.loads(old.read_bytes())["payload"]))
        index["components"]["client"]["url"] = "https://desktop.invalid/client.zip"
        candidate = self.root / "old.json"
        candidate.write_bytes(desktop.signed(index, self.key))
        state = self.channel(PREVIEW, "0", "--catalog", candidate)
        self.assertIn("Current  2", state["info"])
        self.assertIn("Downgrade blocked", state["status"])
        self.assertFalse(state["download"])
        self.assertTrue(state["launch"])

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

    def test_latest_compatible_hybrid_is_selected_from_verified_history(self):
        rows = []
        for i, (v, client) in enumerate([("1.16.0","0.2.0-beta"), ("1.18.0","1.0.0-rc.2"),
                                         ("1.19.0-rc.2","1.0.0-rc.2"), ("1.19.0-rc.10","1.0.0")], 3):
            name = f"rvc-hybrid-engine-{v}-windows-x64-cpu.zip"
            rows.append(dict(sequence=i, version=v, minClient=client, protocol=1, name=name, size=12,
                             url="https://desktop.invalid/"+name, sha256=str(i)*64))
        head = {k:v for k,v in rows[-1].items() if k!="minClient"}
        index = dict(schema=2, sequence=6, platform="windows-x64", components={"rvc-hybrid":head},
                     hybridReleases=rows)
        desktop.check_catalog(index)
        path = self.root / "desktop.json"
        def resolve(client, channel="preview", success=True):
            proc = subprocess.run([self.transfer,"--resolve",client,channel],cwd=self.root,
                                  capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(proc.returncode==0,success,proc.stderr)
            return proc.stdout.decode().strip()
        path.write_bytes(desktop.signed(index,self.key))
        self.assertEqual(resolve("0.1.0-alpha.1"),"none")
        self.assertEqual(resolve("1.0.0-rc.1"),"1.16.0")
        self.assertEqual(resolve("1.0.0-rc.2"),"1.19.0-rc.2")
        self.assertEqual(resolve("1.0.0-rc.10","stable"),"1.18.0")
        self.assertEqual(resolve("1.0.0"),"1.19.0-rc.10")
        self.assertEqual(resolve("standalone"),"1.19.0-rc.10")
        for bad in ([], rows[::-1], [rows[0],rows[0],*rows[1:]], [rows[0]|dict(minClient="*"),*rows[1:]]):
            invalid = index|dict(hybridReleases=bad)
            with self.assertRaises(ValueError):
                desktop.check_catalog(invalid)
            path.write_bytes(desktop.signed(invalid,self.key))
            resolve("1.0.0",success=False)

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
        vcc = self.root / "vcc3"
        vcc.mkdir()
        engine(vcc, "vcc", desktop.VCC_V3)
        with patch.dict(os.environ, VC_DESKTOP_NOTES="VCC", VC_DESKTOP_PREVIOUS=str(index),
                        VC_VCC_RELEASE="v3"):
            desktop.assemble(vcc, catalog_only=True, config=(None, feed, assets+"v3/", version, 4))
        upgraded = json.loads((vcc / desktop.INDEX).read_bytes())["components"]
        self.assertEqual(upgraded["vcc"]["version"], desktop.VCC_V3)
        for app in ("client", "server", "rvc-hybrid", "rvc-official"):
            self.assertEqual(upgraded[app], after["components"][app])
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

    def tls_server(self):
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
        return tls, cert

    def test_stable_https_independent_failure_and_verified_cache(self):
        manifests = self.stable_files()
        tls, cert = self.tls_server()
        feeds = {p: f"/yomihime/{p}/{'master' if p==stable.MAIN else 'main'}/{stable.FEED_PATH}"
                 for p in stable.OWNERS}
        responses = {feeds[p]: manifests[p, 2].read_bytes() for p in stable.OWNERS}
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_CONNECT(self):
                if self.path not in ("raw.githubusercontent.com:443", "github.com:443"):
                    self.send_error(403)
                    return
                self.send_response(200)
                self.end_headers()
                with tls.wrap_socket(self.connection, server_side=True) as sock:
                    Handler(sock, self.client_address, self.server)

            def do_GET(self):
                requests.append(self.path)
                data = responses.get(self.path)
                if data is None:
                    self.send_error(503)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def inspect(target, download=False):
                    state = self.channel(stable.FEED, "--inspect", desktop.b64(cert.public_bytes(serialization.Encoding.DER)),
                                         f"http://127.0.0.1:{server.server_port}", "--target", str(target),
                                         *(["--download"] if download else []))
                    self.assertCountEqual(requests, [*feeds.values(), *([asset_path] if download else [])])
                    requests.clear()
                    return state
                del responses[feeds[stable.HYBRID]]
                asset = manifests[stable.CLIENT, 2].parent / stable.filename("client", "1.1.0")
                asset_path = stable.url(stable.CLIENT, "1.1.0", asset.name).removeprefix("https://github.com")
                responses[asset_path] = asset.read_bytes()
                state = inspect(1, download=True)
                self.assertIn("Available  1.1.0", state["info"])
                self.assertTrue(state["apply"], state)
                self.assertFalse((self.root / "VoiceChangerNative.exe").exists())
                del responses[feeds[stable.CLIENT]]
                cached = inspect(1)
                self.assertIn("verified cache", cached["status"])
                self.assertTrue(cached["download"])
                responses[feeds[stable.CLIENT]] = manifests[stable.CLIENT, 1].read_bytes()
                replay = inspect(1)
                self.assertFalse(replay["download"])
                self.assertIn("conflicting Stable manifest", replay["status"])
                responses[feeds[stable.CLIENT]] = manifests[stable.MAIN, 2].read_bytes()
                self.assertIn("Wrong publisher", inspect(1)["status"])
                self.assertTrue(inspect(1)["launch"])
            finally:
                server.shutdown()
                thread.join()

    def test_proxy_https_cancel_resume_upgrade(self):
        self.apply(1)
        tls, cert = self.tls_server()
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
                if self.path not in {"desktop.invalid:443", "raw.githubusercontent.com:443"}:
                    self.send_error(403)
                    return
                self.send_response(200)
                self.end_headers()
                with tls.wrap_socket(self.connection, server_side=True) as sock:
                    Handler(sock, self.client_address, self.server)

            def do_GET(self):
                start = int(self.headers.get("Range", "bytes=0-")[6:-1])
                requests.append((self.path, start, self.headers.get("If-Range")))
                if self.path == STABLE.removeprefix("https://raw.githubusercontent.com"):
                    self.send_error(404)
                    return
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
                inspect = ("--inspect", desktop.b64(cert.public_bytes(serialization.Encoding.DER)),
                           f"http://127.0.0.1:{server.server_port}")
                state = self.channel(PREVIEW, "0", *inspect)
                self.assertIn("No Stable catalog", state["status"])
                self.assertTrue(state["launch"])
                state = self.channel(PREVIEW, "1", *inspect)
                self.assertIn("Available  2", state["info"])
                self.assertTrue(state["download"])
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual([p for p, _, _ in requests], ["/desktop.json", "/" + package.name,
                                                       "/" + package.name, "/redirect",
                                                       STABLE.removeprefix("https://raw.githubusercontent.com"),
                                                       PREVIEW.removeprefix("https://raw.githubusercontent.com")])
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
