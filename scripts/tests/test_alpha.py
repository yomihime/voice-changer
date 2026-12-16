"""First Alpha catalog and optional export component regressions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import alpha, build_desktop, converter_env, downloads, vcctl


class AlphaTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.data = Path(work.name).resolve()

    def test_reusing_legacy_catalog_does_not_invent_component_dates(self):
        components = {}
        for app in (*build_desktop.APP, *build_desktop.ENGINE_PROFILES):
            if app in build_desktop.APP:
                name = build_desktop.release_zip(build_desktop.APP[app], alpha.VERSION)
            else:
                name = f"{app}-engine-{alpha.VERSION}-windows-x64-{build_desktop.ENGINE_PROFILES[app]}.zip"
            components[app] = dict(name=name, version=alpha.VERSION, size=1, sequence=2,
                                   url=alpha.ASSETS + name, sha256="a"*64, protocol=1)
        old = self.data / "old.json"
        old.write_text(json.dumps(dict(components=components, expires=1, schema=2, platform="windows-x64",
                                       sequence=7, notes="Alpha", unsignedAlpha=True)))
        out = self.data / "new"
        out.mkdir()
        with patch.dict("os.environ", VC_DESKTOP_PREVIOUS=str(old), VC_VCC_RELEASE="",
                        VC_DESKTOP_NOTES="Alpha", VC_DESKTOP_PUBLISHED_AT="1704067200"):
            build_desktop.assemble(out, catalog_only=True, config=(None, alpha.FEED, alpha.ASSETS, alpha.VERSION, 8))
        result = json.loads((out / "desktop.json").read_bytes())
        self.assertEqual(result["sequence"], 8)
        self.assertEqual(result["components"], components)
        self.assertNotIn("expires", result)
        self.assertEqual(result["publishedAt"], 1704067200)
        self.assertFalse(list(out.glob("*.zip")))

    def test_milliseconds_are_not_release_seconds(self):
        with patch.dict("os.environ", VC_DESKTOP_PUBLISHED_AT="1704067200000", VC_DESKTOP_NOTES="Alpha"):
            with self.assertRaisesRegex(ValueError, "Unix timestamp"):
                build_desktop.assemble(self.data, config=(None, alpha.FEED, alpha.ASSETS, alpha.VERSION, 2))

    def test_converter_requires_explicit_download(self):
        with patch.object(converter_env.offline_tools, "resolve", return_value={}), patch.object(
                downloads.httpx, "Client", side_effect=AssertionError("network attempted")):
            with self.assertRaisesRegex(ValueError, "explicitly allow"):
                converter_env.install(self.data, downloads.sources.load(self.data))
        self.assertIsNone(converter_env.interpreter(self.data))

    def test_conversion_is_available_only_after_publish(self):
        folder = converter_env._folder(self.data)
        exe = folder / "Scripts/python.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        self.assertIsNone(converter_env.interpreter(self.data))
        (folder / "ready").touch()
        self.assertEqual(vcctl._hybrid_exporter(self.data)[0], str(exe))
        result = converter_env.install(self.data, downloads.sources.load(self.data))
        self.assertTrue(result["reused"])

    def test_converter_uses_cpu_wheels_only(self):
        rows = json.loads(converter_env.CATALOG.read_bytes())
        names = [converter_env.recipes._pin(row["filename"]) for row in rows]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn(("torch", "2.11.0"), names)
        self.assertFalse(any("+cu" in version or name.startswith("nvidia") for name, version in names))
        self.assertLess(sum(row["size"] for row in rows), 149*1024**2)
