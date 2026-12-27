"""Server-owned weight actions use a pinned catalog and a verified installed Worker."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import downloads, hybrid_weights as banks


class WeightManagerTests(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plugin = self.enterContext(patch.object(banks, "_plugin", return_value=self.data))
        self.name = "rmvpe_256.pth"
        self.root = self.data / "resources/pretrain"
        self.root.mkdir(parents=True)
        self.target = self.root / self.name
        self.registry = json.loads(banks.CATALOG.read_bytes())
        self.source = self.registry["vcc_resources"]["rmvpe.pt"]
        self.original = self.root / "rmvpe.pt"
        self.source.update(size=4)
        payload = b"fixture"
        self.blob = banks.HEADER.pack(b"VCFRONT1", b"w256", bytes.fromhex(self.source["sha256"]),
                                      len(payload), hashlib.sha256(payload).digest()) + payload
        self.item = self.registry["hybrid_weights"][self.name]
        self.item.update(size=len(self.blob))
        self.catalog = self.data / "pins.json"
        self.save()
        self.enterContext(patch.object(banks, "CATALOG", self.catalog))

    def save(self):
        self.catalog.write_text(json.dumps(self.registry), encoding="utf-8")

    def test_catalog_contract(self):
        from hybrid import front_selection as selection
        # A source checkout has independent Server and Hybrid version pins.
        registry = json.loads((Path(banks.__file__).parent / "runtime-versions.json").read_bytes())
        for name, entry in registry["hybrid_weights"].items():
            tag = entry["tag"]
            family, filename, _ = selection.VARIANTS[tag]
            self.assertEqual((filename, selection.SIZES[tag]), (name, entry["size"]))
            self.assertEqual(selection.SOURCES[family], registry["vcc_resources"][entry["base"]]["sha256"])
            self.assertEqual(bool(entry.get("requires_base")), tag == "core32")
        self.assertEqual(banks.HEADER.format, selection.HEADER.format)

    def test_no_sources_no_action_no_worker_and_no_arbitrary_path(self):
        self.plugin.return_value = None
        self.assertEqual(banks.inventory(self.data), [])
        self.plugin.return_value = self.data
        with patch.object(downloads, "acquire") as acquire, patch.object(banks, "_convert") as convert:
            self.assertFalse(banks.plan(self.data, self.name)["can_generate"])
            for args in ({}, {"online": True}, {"generate": True}, {"generate": True, "online": True}):
                with self.assertRaises(ValueError):
                    banks.install(self.data, self.name, **args)
            with self.assertRaises(ValueError):
                banks.install(self.data, "../x.pth", generate=True)
            with self.assertRaises(ValueError):
                banks.install(self.data, "rmvpe_core32.pth", archive=self.target)
            acquire.assert_not_called()
            convert.assert_not_called()
            self.assertFalse(self.target.exists())

    def test_compact_only_can_start_and_core_alone_cannot_replace_the_original(self):
        from scripts import vcctl

        required = ["hubert_base.pt", "rmvpe.pt"]
        state = dict(engine_id="rvc-hybrid", resources=required)
        compact = [dict(installed=True, base=name) for name in required]
        with patch.object(banks, "inventory", return_value=compact):
            report = vcctl._installed_resources(self.data, state)
            self.assertEqual(report["optional_resources"], required)
            self.assertEqual(report["missing_resources"], [])
            compact[1]["requires_base"] = True
            self.assertEqual(vcctl._installed_resources(self.data, state)["missing_resources"], ["rmvpe.pt"])
            state["engine_id"] = "vcc"
            self.assertEqual(vcctl._installed_resources(self.data, state)["missing_resources"], required)

    def test_older_engines_do_not_advertise_install_actions(self):
        from scripts import offline, hybrid_profiles

        manifest = self.data / "hybrid/worker.json"
        manifest.parent.mkdir()
        manifest.write_text("{}")
        self.assertFalse(hybrid_profiles.supports_front_bank(self.data))
        manifest.write_text('{"front_bank":true}')
        self.assertFalse(hybrid_profiles.supports_front_bank(self.data))
        for name in offline.HYBRID_BANK_FILES:
            (self.data / name).touch()
        self.assertTrue(hybrid_profiles.supports_front_bank(self.data))

    def test_local_generation_never_fetches_or_overwrites(self):
        self.original.write_bytes(b"full")

        def generate(plugin, output, tag, pretrain, transfer):
            self.assertEqual((plugin, tag, pretrain), (self.data, "w256", self.root))
            output.write_bytes(self.blob)

        with patch.object(downloads, "acquire") as acquire, patch.object(banks, "_convert", side_effect=generate) as convert:
            self.assertEqual(banks.install(self.data, self.name, generate=True)["source"], "generated")
            self.assertEqual(banks.install(self.data, self.name, generate=True)["source"], "installed")
            self.assertEqual(self.target.read_bytes(), self.blob)
            self.assertEqual(self.original.read_bytes(), b"full")
            convert.assert_called_once()
            acquire.assert_not_called()
            self.target.write_bytes(b"owned")
            with self.assertRaises(ValueError):
                banks.install(self.data, self.name, generate=True)
            self.assertEqual(self.target.read_bytes(), b"owned")

    def test_import_requires_validation_and_cancel_keeps_directory_clean(self):
        archive = self.data / "file.pth"
        archive.write_bytes(self.blob)
        with patch.object(banks, "_convert", side_effect=ValueError("invalid tensors")):
            with self.assertRaisesRegex(ValueError, "invalid tensors"):
                banks.install(self.data, self.name, archive=archive)
        with patch.object(banks, "_convert", side_effect=lambda *args: args[-1].cancelled.set()):
            with self.assertRaises(downloads.Cancelled):
                banks.install(self.data, self.name, archive=archive)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(archive.read_bytes(), self.blob)

    def test_future_pinned_download_is_explicit_and_validated_like_an_import(self):
        cache = self.data / "cache"
        cache.write_bytes(self.blob)
        self.item.update(url="https://example.invalid/weight", sha256=hashlib.sha256(self.blob).hexdigest())
        self.save()
        with patch.object(downloads, "acquire", return_value=(cache, "cache")) as acquire, \
                patch.object(banks, "_convert") as convert:
            self.assertTrue(banks.plan(self.data, self.name)["downloadable"])
            acquire.assert_not_called()
            banks.install(self.data, self.name, online=True)
            acquire.assert_called_once()
            self.assertEqual(acquire.call_args.args[1].digest, self.item["sha256"])
            self.assertIsNone(convert.call_args.args[3])
            self.assertEqual(self.target.read_bytes(), self.blob)
        with self.assertRaises(ValueError):
            banks._asset(dict(self.item, url="http://example.invalid/file"))
