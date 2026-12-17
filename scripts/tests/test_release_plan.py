"""Release planning uses only test keys and synthetic component metadata."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import build_desktop as desktop, release


class PlanTests(unittest.TestCase):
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

    def test_prerelease_order(self):
        versions = ["1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.10", "1.0.0-rc.1", "1.0.0"]
        self.assertEqual(sorted(reversed(versions), key=release.version_order), versions)

    def test_hybrid_only_does_not_rebuild_apps_or_publish_to_desktop(self):
        from scripts import build_offline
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
        self.assertEqual(signed["components"]["rvc-hybrid"]["url"], desktop.hybrid_assets(p.hybrid) + name)
        for k, row in p.inherited.items():
            self.assertEqual(signed["components"][k], row)
        with self.assertRaises(ValueError):
            release.plan("v0.3.0-beta", self.index, "1.17.0", sequence=3)
        with self.assertRaises(ValueError):
            release.plan("v1.0.0", self.index, "1.17.0-rc.1")
