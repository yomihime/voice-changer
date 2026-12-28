"""Release planning uses only test keys and synthetic component metadata."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import build_desktop as desktop, build_native_server as native, build_offline, release


class PlanTests(unittest.TestCase):
    def test_signed_release_history_seed(self):
        rows = desktop.historical_hybrids()
        latest = {k: v for k, v in rows[-1].items() if k != "minClient"}
        prior = {"components": {"rvc-hybrid": latest}}
        self.assertEqual(desktop.hybrid_history(prior), rows)
        self.assertEqual(rows[0]["minClient"], "0.2.0-beta")
        desktop.validate_history(dict(prior, hybridReleases=rows))

    @classmethod
    def setUpClass(cls):
        cls.key = desktop.rsa.generate_private_key(public_exponent=65537, key_size=3072)

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.index = Path(work.name) / "desktop.json"
        items = {}
        for k in release.COMPONENTS:
            v = "0.2.0-beta" if k in desktop.APP else "1.16.0"
            name = (desktop.release_zip(desktop.APP[k], v) if k in desktop.APP
                    else f"{k}-engine-{v}-windows-x64-{desktop.ENGINE_PROFILES[k]}.zip")
            items[k] = dict(name=name, version=v, protocol=1, sequence=3, size=7,
                            sha256="a"*64, url="https://example.invalid/"+name)
        self.index.write_bytes(desktop.signed(dict(components=items, sequence=3, schema=2,
                                                   platform="windows-x64"), self.key))
        mock = patch.object(release, "public_key", return_value=self.key.public_key())
        mock.start()
        self.addCleanup(mock.stop)

    def test_preview_stable_and_reuse(self):
        for version, channel in (("v0.3.0-beta", "preview"), ("1.0.0-rc.1", "preview"), ("1.0.0", "stable")):
            p = release.plan(version, self.index, "1.16.0")
            self.assertEqual(p.channel, channel)
            self.assertIn("/"+channel+"/windows-x64/", p.feed)
            self.assertEqual(p.sequence, 4)
            self.assertEqual(p.inherited.keys(), desktop.ENGINE_PROFILES.keys())

    def test_changed_hybrid_and_environment_isolation(self):
        p = release.plan("0.3.0-beta", self.index, "1.17.0")
        with patch.dict(os.environ, VC_DESKTOP_UNSIGNED_ALPHA="1", VC_VCC_RELEASE="first",
                        VC_DESKTOP_SIGNING_KEY="test.dpapi", VC_BOOTSTRAP_ALPHA1="1"):
            env = p.environment("Release")
        self.assertEqual(env["VC_BUILD_HYBRID"], "1")
        self.assertEqual(env["VC_BOOTSTRAP_ALPHA1"], "0")
        self.assertNotIn("VC_VCC_RELEASE", env)
        self.assertNotIn("VC_DESKTOP_UNSIGNED_ALPHA", env)
        self.assertEqual(set(p.inherited), {"vcc", "rvc-official"})

    def test_reject_downgrades_and_ambiguous_labels(self):
        for version in ("0.1.0", "0.2.0-alpha", "v01.1.1", "1.0.0-rc.00", "1.0.0/other"):
            with self.assertRaises(ValueError):
                release.plan(version, self.index, "1.16.0")
        with self.assertRaisesRegex(ValueError, "downgrade"):
            release.plan("0.3.0-beta", self.index, "1.15.0")

    def test_vcc_upgrade_requires_a_desktop_and_legacy_catalog(self):
        for version in ("hybrid", release.BETA1):
            with self.assertRaisesRegex(ValueError, "desktop release"):
                release.plan(version, self.index, "1.19.0-rc.1", vcc_v3=True)
        prior = release.read_signed(self.index)
        item = prior["components"]["vcc"]
        name = "vcc-engine-3.0.0-windows-x64-cuda.zip"
        item.update(version="3.0.0", name=name, url="https://example.invalid/" + name)
        self.index.write_bytes(desktop.signed(prior, self.key))
        with self.assertRaisesRegex(ValueError, "VCC 1.x"):
            release.plan("1.0.0-rc.3", self.index, "1.19.0-rc.1", vcc_v3=True)
        self.assertEqual(release.plan("1.0.0-rc.3", self.index, "1.19.0-rc.1").inherited["vcc"], item)

    def test_combined_desktop_vcc_and_hybrid_release(self):
        p = release.plan("1.0.0-rc.3", self.index, build_offline.HYBRID_VERSION, sequence=8, vcc_v3=True)
        self.assertEqual(set(p.inherited), {"rvc-official"})
        folder = self.index.parent / "build"
        with patch.dict(os.environ, VC_DESKTOP_SIGNING_KEY="test.dpapi"):
            env = p.environment("Combined upgrade")
        self.assertEqual(env["VC_VCC_RELEASE"], "v3")
        self.assertEqual(env["VC_BUILD_HYBRID"], "1")
        config = self.key, p.feed, p.assets, p.version, p.sequence
        center = self.index.parent / "center"
        center.write_bytes(desktop.trust_config(self.key.public_key(), p.feed))

        # Exercise lightweight package selection with stand-ins for the native binaries.
        def compile_stub(command, *, cwd, check):
            (Path(cwd) / "rvcn.dll").write_bytes(b"test")

        with patch.dict(os.environ, env, clear=True), \
                patch.object(sys, "prefix", str(desktop.ROOT / ".venv")), \
                patch.object(sys, "base_prefix", str(desktop.ROOT / ".runtime/python/local")), \
                patch.object(build_offline.sysconfig, "get_platform", return_value="win-amd64"), \
                patch.object(sys, "version", build_offline.manage.VERSIONS["python"]), \
                patch.object(sys, "argv", ["build_offline.py", "lightweight", str(folder)]), \
                patch.object(build_offline.subprocess, "run", side_effect=compile_stub), \
                patch.object(native, "archive", return_value=""), \
                patch.object(desktop, "compile_center", return_value=center):
            build_offline.main()
            self.assertEqual({f.name for f in folder.glob("*.zip")}, {build_offline.PLUGIN, build_offline.HYBRID})
            with zipfile.ZipFile(folder / desktop.APP["server"], "x") as z:
                for file in ("Native-Notices.txt", "LICENSE", "LICENSE-NOTICE", "scripts/converter_env.py",
                             "scripts/windows-converter-wheels.json"):
                    z.writestr(file, b"test")
            with zipfile.ZipFile(folder / desktop.APP["client"], "x") as z:
                for file in ("LICENSE", "THIRD-PARTY-NOTICES.txt"):
                    z.writestr("licenses/VoiceChangerNative/" + file, b"test")
            with patch.dict(os.environ, VC_VCC_RELEASE=""):
                with self.assertRaisesRegex(ValueError, "Publish VCC once"):
                    desktop.assemble(folder, combined=True, config=config)
            desktop.assemble(folder, combined=True, config=config)

        dest = self.index.parent / "stage"
        with patch.object(release, "source_receipt", return_value={"schema": 1}):
            release.stage(folder, p, dest)
        main = dest / "voice-changer" / ("v" + p.version)
        external = dest / "voice-changer-hybrid" / ("v" + p.hybrid)
        apps = {desktop.release_zip(name, p.version) for name in (*desktop.APP.values(), desktop.BUNDLE)}
        self.assertEqual({f.name for f in main.iterdir()}, apps | {
            desktop.INDEX, "SHA256SUMS", "source-manifest.json", build_offline.PLUGIN})
        self.assertEqual({f.name for f in external.iterdir()}, {desktop.INDEX, "SHA256SUMS", build_offline.HYBRID})
        signed = release.read_signed(dest / "updates/preview/windows-x64/desktop.json")
        self.assertEqual(signed["sequence"], 8)
        items = signed["components"]
        self.assertEqual(items["vcc"]["version"], build_offline.VERSION)
        self.assertEqual(desktop.VCC_V3, build_offline.VERSION)
        self.assertEqual(items["vcc"]["url"], p.assets + build_offline.PLUGIN)
        self.assertEqual(items["rvc-official"], p.inherited["rvc-official"])
        self.assertEqual(items["rvc-hybrid"]["url"], desktop.hybrid_assets(p.hybrid) + build_offline.HYBRID)
        with self.assertRaisesRegex(ValueError, "Release directory differs"):
            release.verify(folder, release.plan(p.version, p.previous, p.hybrid, sequence=8))
        (folder / build_offline.OFFICIAL).touch()
        with self.assertRaisesRegex(ValueError, "Release directory differs"):
            release.verify(folder, p)

    def test_prerelease_order(self):
        versions = ["1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.10", "1.0.0-rc.1", "1.0.0"]
        self.assertEqual(sorted(reversed(versions), key=release.version_order), versions)

    def test_hybrid_only_does_not_rebuild_apps_or_publish_to_desktop(self):
        with self.assertRaisesRegex(ValueError, "already published"):
            release.plan("hybrid", self.index, "1.16.0")
        p = release.plan("hybrid", self.index, "1.17.0", sequence=8)
        self.assertEqual(p.channel, "preview")
        folder = self.index.parent / "build"
        folder.mkdir()
        name = "rvc-hybrid-engine-1.17.0-windows-x64-cpu.zip"
        build_offline.build(folder / name, build_offline.hybrid_files(), kind="engine",
                            hybrid="cpu", engine_version=p.hybrid)
        with patch.dict(os.environ, VC_DESKTOP_SIGNING_KEY="test.dpapi"):
            env = p.environment("Hybrid")
        with patch.dict(os.environ, env, clear=True):
            desktop.assemble(folder, catalog_only=True, config=(self.key, p.feed, p.assets, p.version, p.sequence))
        dest = self.index.parent / "stage"
        release.stage(folder, p, dest)
        self.assertFalse((dest / "voice-changer").exists())
        self.assertFalse((dest / "updates/stable").exists())
        self.assertEqual((dest / "voice-changer-hybrid/v1.17.0" / name).read_bytes(), (folder / name).read_bytes())
        signed = release.read_signed(dest / "updates/preview/windows-x64/desktop.json")
        self.assertEqual(signed["sequence"], 8)
        self.assertEqual([row["version"] for row in signed["hybridReleases"]], ["1.16.0", "1.17.0"])
        self.assertEqual(signed["hybridReleases"][-1]["minClient"],
                         json.loads((desktop.ROOT/"hybrid/worker.json").read_bytes())["min_client_version"])
        self.assertEqual(signed["components"]["rvc-hybrid"]["url"], desktop.hybrid_assets(p.hybrid) + name)
        for k, row in p.inherited.items():
            self.assertEqual(signed["components"][k], row)
        with self.assertRaises(ValueError):
            release.plan("v0.3.0-beta", self.index, "1.17.0", sequence=3)
        with self.assertRaises(ValueError):
            release.plan("v1.0.0", self.index, "1.17.0-rc.1")
