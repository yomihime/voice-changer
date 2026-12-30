"""Offline Stable builds with temporary keys, stand-in executables and real engine payload auditing."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from cryptography.exceptions import InvalidSignature

from scripts import build_desktop as desktop, build_offline as packages, stable_release as stable
from scripts.tests.test_offline import archive
from scripts.tests.test_offline_split import split


class StableRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.root = Path(work.name).resolve()
        cls.inputs = cls.root / "inputs"
        cls.inputs.mkdir()
        cls.key = desktop.rsa.generate_private_key(public_exponent=65537, key_size=3072)
        cls.public = cls.key.public_key()
        cls.output, cls.baseline = cls.root / "build", cls.root / "stage"
        cls.refs = {name: str(i) * 40 for i, name in enumerate(stable.OWNERS, 1)}
        for mock in (patch.object(stable, "pinned_key", return_value=cls.public),
                     patch.object(stable.sources, "check"),  # Synthetic commits, no real tags.
                     patch.object(packages, "HYBRID_VERSION", "1.19.0"),
                     patch.object(desktop, "compile_center", side_effect=cls.center)):
            mock.start()
            cls.addClassCleanup(mock.stop)
        for app, files in {
            "client": ("VoiceChangerNative.exe", "licenses/VoiceChangerNative/LICENSE",
                       "licenses/VoiceChangerNative/THIRD-PARTY-NOTICES.txt"),
            "server": ("VoiceChangerServer.exe", "Native-Notices.txt", "LICENSE", "LICENSE-NOTICE",
                       "third_party/rvc/LICENSE",
                       "scripts/converter_env.py", "scripts/windows-converter-wheels.json"),
        }.items():
            with zipfile.ZipFile(cls.inputs / desktop.APP[app], "x") as archive:
                for name in files:
                    source = "client/frontend/LICENSE" if name == "licenses/VoiceChangerNative/LICENSE" else name
                    archive.writestr(name, (packages.ROOT / source).read_bytes()
                                     if name.endswith(("LICENSE", "LICENSE-NOTICE")) else b"test")
        with patch.object(packages.subprocess, "run", side_effect=lambda *args, cwd, check:
                          (Path(cwd) / "rvcn.dll").write_bytes(b"test")), \
                patch.object(sys, "prefix", str(desktop.ROOT / ".venv")), \
                patch.object(sys, "base_prefix", str(desktop.ROOT / ".runtime/python/local")), \
                patch.object(packages.sysconfig, "get_platform", return_value="win-amd64"), \
                patch.object(sys, "version", packages.manage.VERSIONS["python"]):
            for target in ("plugin", "official"):
                out = cls.root / target
                with patch.object(sys, "argv", ["build_offline.py", "--stable", target, str(out)]):
                    packages.main()
                path, = out.glob("*.zip")
                path.rename(cls.inputs / path.name)
        cls.hybrid("1.19.0")
        cls.hybrid("1.20.0")
        with patch.dict(os.environ, VC_DESKTOP_PREVIOUS="missing", VC_DESKTOP_UNSIGNED_ALPHA="1",
                        VC_DESKTOP_FEED="https://example.invalid/updates", VC_VCC_RELEASE="v3"):
            cls.first = stable.plan("all", "1.0.0", client_version="1.0.1")
            stable.assemble(cls.inputs, cls.output, cls.first, cls.key, "初回", cls.refs)
            stable.stage(cls.output, cls.first, cls.baseline)

    @staticmethod
    def center(folder, key, feed, label):
        path = folder / desktop.CENTER
        path.write_bytes(desktop.trust_config(key.public_key(), feed))
        return path

    @classmethod
    def hybrid(cls, label):
        # Historical package fixtures must retain their own compatibility floor.
        def files():
            for name, source, digest in packages.hybrid_files():
                if name == "hybrid/worker.json":
                    worker = json.loads(source.read_bytes())
                    worker["min_client_version"] = {"1.19.0": "1.0.0-rc.2", "1.20.0": "1.1.0-rc.1"}[label]
                    if label == "1.19.0":
                        worker.pop("min_server_version", None)
                    source = cls.root / label / "worker.json"
                    source.parent.mkdir(exist_ok=True)
                    source.write_bytes(desktop.encode(worker))
                    digest = desktop.sha(source.read_bytes())
                yield name, source, digest

        packages.build(cls.inputs / stable.filename("rvc-hybrid", label), files(),
                       kind="engine", hybrid="cpu", engine_version=label)

    def test_stale_client_attribution(self):
        path = self.root / "stale-license.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("licenses/VoiceChangerNative/LICENSE", b"old license")
        with self.assertRaisesRegex(ValueError, "Stale app notice"):
            stable.verify_app_notices(path, "client")

    def test_engine_attribution(self):
        for key, label, member in [
            ("vcc", packages.VERSION, "third_party/rvcn/third_party/DirectX-Headers/LICENSE"),
            ("vcc", packages.VERSION, "third_party/rvcn/UPSTREAM.md"),
            ("vcc", packages.VERSION, "third_party/rvc/vendor-manifest.json"),
            ("rvc-official", packages.OFFICIAL_VERSION, "third_party/rvc/LICENSE"),
            ("rvc-hybrid", "1.19.0", "LICENSE-NOTICE"),
        ]:
            with self.subTest(key=key, member=member):
                path = self.inputs / stable.filename(key, label)
                stable.verify_engine_notices(path, key)
                broken = self.root / "missing-notice.zip"
                with zipfile.ZipFile(path) as src, zipfile.ZipFile(broken, "w") as dest:
                    for name in src.namelist():
                        if name != "payload/" + member:
                            dest.writestr(name, src.read(name))
                with self.assertRaisesRegex(ValueError, "Missing attribution"):
                    stable.verify_engine_notices(broken, key)

    def test_first_desktop_and_separate_feeds(self):
        self.assertEqual({p.name for p in self.baseline.iterdir()}, set(stable.OWNERS))
        source = json.loads((self.output / stable.MAIN / stable.RECEIPT).read_bytes())
        self.assertEqual(stable.sources.validate(source), self.refs)
        for publisher, ids in stable.OWNERS.items():
            feed = self.baseline / publisher / stable.FEED_PATH
            upload = self.baseline / publisher / ("v" + self.first.tag(publisher))
            self.assertEqual(feed.read_bytes(), (upload / "manifest.json").read_bytes())
            self.assertEqual(source["catalogs"][publisher]["sha256"], desktop.sha(feed.read_bytes()))
            payload = stable.read_signed(feed, publisher, self.public)
            self.assertEqual(payload["sequence"], 1)
            self.assertEqual(set(payload["components"]), set(ids))
            for component, item in payload["components"].items():
                self.assertEqual(payload["releases"][component], [item])
                self.assertEqual(item["minClient"], "1.0.0")
                self.assertEqual(item["minServer"], "1.0.0")
                self.assertIn("/" + publisher + "/releases/download/" + upload.name + "/", item["url"])
                if component in desktop.APP:
                    with zipfile.ZipFile(upload / item["name"]) as app:
                        self.assertIn(stable.FEED.encode(), app.read("update.exe"))
                        self.assertNotIn(b"/updates/", app.read("update.exe"))
            names = {"SHA256SUMS", stable.INDEX} | {item["name"] for item in payload["components"].values()}
            if publisher == stable.MAIN:
                names.update({self.first.bundle, stable.RECEIPT})
            self.assertEqual({p.name for p in upload.iterdir()}, names)

    def test_independent_releases_keep_their_own_history(self):
        for target, label, repo in (("server", "1.1.0", stable.MAIN), ("client", "1.0.2", stable.CLIENT),
                                    ("hybrid", None, stable.HYBRID)):
            with self.subTest(target=target), patch.object(packages, "HYBRID_VERSION", "1.20.0"):
                out, stage = self.root / target, self.root / (target + "-stage")
                plan = stable.plan(target, label, self.baseline, min_server="1.1.0",
                                   min_client="1.1.0" if target == "hybrid" else "1.0.0")
                stable.assemble(self.inputs, out, plan, self.key, "Independent release")
                stable.stage(out, plan, stage)
                self.assertEqual([p.name for p in stage.iterdir()], [repo])
                manifest = stable.read_signed(stage / repo / stable.FEED_PATH, repo, self.public)
                self.assertEqual(manifest["sequence"], 2)
                component = stable.OWNERS[repo][0]
                self.assertEqual([i["minServer"] for i in manifest["releases"][component]], ["1.0.0", "1.1.0"])
                if target == "server":
                    self.assertEqual(len(list((out / repo).glob("*.zip"))), 1)
                    for k in ("vcc", "rvc-official"):
                        self.assertEqual(manifest["components"][k], plan.prior[repo]["components"][k])
                        self.assertIn("/v1.0.0/", manifest["components"][k]["url"])
                if target == "client":
                    # An isolated baseline needs neither sibling feed.
                    next_plan = stable.plan("client", "1.0.3", stage)
                    self.assertEqual(next_plan.sequence(repo), 3)

    def test_hybrid_rejects_understated_client_minimum(self):
        with patch.object(packages, "HYBRID_VERSION", "1.20.0"):
            plan = stable.plan("hybrid", baseline=self.baseline, min_server="1.1.0")
            with self.assertRaisesRegex(ValueError, "min_client_version"):
                stable.assemble(self.inputs, self.root / "understated", plan, self.key, "Hybrid")

    @patch.object(packages, "HYBRID_VERSION", "1.20.0")
    def test_paired_release_can_upgrade_either_app_before_hybrid(self):
        plan = stable.plan("all", "1.1.0", self.baseline,
                           engine_floors=[("rvc-hybrid", "1.1.0", "1.1.0")])
        out = self.root / "paired"
        published = 1798729200
        stable.assemble(self.inputs, out, plan, self.key, "Paired release", self.refs, published_at=published)
        catalogs = stable.verify(out, plan, self.public)
        for repo, index in catalogs.items():
            self.assertEqual(index["publishedAt"], published)
            for name, current in index["components"].items():
                history = index["releases"][name]
                self.assertEqual(history[0], plan.history(repo, name)[0])
                if current["sequence"] == 2:
                    self.assertEqual(current["publishedAt"], published)
                    expected = "1.1.0" if name == "rvc-hybrid" else "1.0.0"
                    self.assertEqual((current["minClient"], current["minServer"]), (expected, expected))
        other = stable.plan("all", "1.1.0", self.baseline)
        with self.assertRaisesRegex(ValueError, "Wrong stable asset: rvc-hybrid"):
            stable.verify(out, other, self.public)

    @patch.object(packages, "HYBRID_VERSION", "1.20.0")
    def test_reject_unreachable_peer_upgrades_and_invalid_overrides(self):
        with self.assertRaisesRegex(ValueError, "Neither installed app"):
            stable.plan("all", "1.1.0", self.baseline, min_client="1.1.0", min_server="1.1.0")
        # A one-way dependency can still be fulfilled by installing Server first.
        stable.plan("all", "1.1.0", self.baseline, min_server="1.1.0")
        floor = ("rvc-hybrid", "1.1.0", "1.1.0")
        for overrides in [[floor, floor], [("server", "1.0.0", "1.0.0")],
                          [("vcc", "1.0.0", "1.0.0")], [("rvc-hybrid", "1.0.0", "1.1.1")],
                          [("rvc-hybrid", "1.1.0-rc.1", "1.0.0")]]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                stable.plan("all", "1.1.0", self.baseline, engine_floors=overrides)
        with self.assertRaisesRegex(ValueError, "lower the global"):
            stable.plan("all", "1.1.0", self.baseline, min_server="1.1.0",
                        engine_floors=[("rvc-hybrid", "1.1.0", "1.0.0")])
        for when in (0, -1, 1798729200000, True, 32535216000):
            with self.subTest(when=when), self.assertRaisesRegex(ValueError, "Unix publication time"):
                stable.assemble(self.inputs, self.root / "bad-time", self.first, self.key, "Test", published_at=when)

    def test_stable_and_standalone_recipes_use_current_engine_versions(self):
        self.assertEqual((packages.VERSION, packages.OFFICIAL_VERSION), ("3.0.3", "1.2.2"))
        for name, label in (("vcc", packages.VERSION), ("rvc-official", packages.OFFICIAL_VERSION)):
            path = self.inputs / stable.filename(name, label)
            installation = packages.offline.plan(self.root / "empty", path, root=self.inputs, detect="recipe")
            self.assertEqual(installation["version"], label)
            self.assertEqual(installation["engine_id"], name)
            self.assertEqual(installation["runtime_state"], "recipe")
            self.assertEqual(installation["sha256"], desktop.sha(path.read_bytes()))

    def test_engine_revision_install_upgrade_and_rollback_with_inert_runtime(self):
        offline = packages.offline
        runtime = archive(self.root / "environment.zip", split("runtime", lock=packages.manage.LOCK.read_bytes()))
        for engine, previous in (("vcc", "3.0.1"), ("rvc-official", "1.2.1")):
            label = self.first.versions[engine]
            new = self.inputs / stable.filename(engine, label)
            # Synthesize a predecessor without consulting any published archive.
            with zipfile.ZipFile(new) as package:
                entries = {name: package.read(name) for name in package.namelist()}
            entries["manifest.json"] = desktop.encode(dict(json.loads(entries["manifest.json"]), version=previous))
            old = archive(self.root / stable.filename(engine, previous), entries)
            for upgrade in (False, True):
                data = self.root / (engine + str(upgrade))
                probe = Mock()
                if upgrade:
                    offline.apply(data, offline.plan(data, old, runtime=runtime), probe)
                plan = offline.plan(data, new, root=self.inputs, runtime=None if upgrade else runtime)
                installed = offline.apply(data, plan, probe)
                self.assertEqual(installed["version"], label)
                self.assertEqual(installed["can_rollback"], upgrade)
                self.assertIsNotNone(offline.active(data, verify=True))
                if upgrade:
                    self.assertEqual(offline.rollback(data, probe)["version"], previous)

    def test_archive_is_repeatable_and_rejects_replacement(self):
        history = self.root / "history"
        snapshot = self.root / "snapshot"
        for publisher in stable.OWNERS:
            out = snapshot / publisher
            out.mkdir(parents=True)
            shutil.copyfile(self.output / publisher / stable.INDEX, out / stable.INDEX)
        receipt = snapshot / stable.MAIN / stable.RECEIPT
        shutil.copyfile(self.output / stable.MAIN / stable.RECEIPT, receipt)
        with patch.object(stable.sources, "HISTORY", history):
            stable.sources.archive(snapshot)
            archived = history / "catalogs/v1.0.0"
            self.assertEqual((history / "v1.0.0.json").read_bytes(), receipt.read_bytes())
            expected = {name + ".json": (snapshot / name / stable.INDEX).read_bytes() for name in stable.OWNERS}
            stable.sources.archive(snapshot)
            self.assertEqual({p.name: p.read_bytes() for p in archived.iterdir()}, expected)
            # A different, validly signed feed must still match the build receipt.
            path = snapshot / stable.CLIENT / stable.INDEX
            payload = stable.read_signed(path, stable.CLIENT, self.public)
            path.write_bytes(desktop.signed(dict(payload, notes="changed"), self.key))
            with self.assertRaisesRegex(ValueError, "receipt differs"):
                stable.sources.archive(snapshot)
            self.assertEqual({p.name: p.read_bytes() for p in archived.iterdir()}, expected)
            path.write_bytes(expected[stable.CLIENT + ".json"])
            (archived / (stable.CLIENT + ".json")).write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "Refusing to change"):
                stable.sources.archive(snapshot)

    def test_raw_builds_keep_distinct_versions_and_filter_legacy_settings(self):
        inputs = self.root / "raw"
        inputs.mkdir()
        calls = {}

        def fake_builder(cmd, *, cwd, env, check):
            self.assertTrue(check)
            self.assertEqual(cwd, desktop.ROOT)
            self.assertFalse({"VC_VCC_RELEASE", "VC_BUILD_HYBRID", "VC_BOOTSTRAP_ALPHA1", "VC_DESKTOP_SIGNING_KEY",
                              "VC_DESKTOP_FEED", "VC_DESKTOP_PREVIOUS", "VC_DESKTOP_UNSIGNED_ALPHA"} & env.keys())
            if "-StableInputs" in cmd:
                out = cmd[cmd.index("-StableInputs") + 1]
                self.assertIn("-NativeOnly" if out.name == "client" else "-ServerOnly", cmd)
            else:
                out = cmd[-1]
                self.assertEqual(cmd[-2], {"rvc-hybrid": "hybrid", "vcc": "plugin", "rvc-official": "official"}[out.name])
                self.assertEqual("--stable" in cmd, out.name != "rvc-hybrid")
            label = calls[out.name] = env["VC_DESKTOP_VERSION"]
            out.mkdir()
            (out / desktop.APP.get(out.name, stable.filename(out.name, label))).touch()

        with patch.object(stable.subprocess, "run", side_effect=fake_builder), patch.dict(
                os.environ, VC_DESKTOP_SIGNING_KEY="stub.dpapi", VC_DESKTOP_PREVIOUS="preview", VC_VCC_RELEASE="first",
                VC_BUILD_HYBRID="0", VC_DESKTOP_FEED="old", VC_DESKTOP_UNSIGNED_ALPHA="1", VC_BOOTSTRAP_ALPHA1="1"):
            stable.build_inputs(inputs, self.first)
        self.assertEqual(calls, self.first.versions)
        self.assertEqual(len(list(inputs.glob("*.zip"))), 5)

    def test_reject_wrong_origin_sequence_or_schema_even_with_valid_signature(self):
        original = self.output / stable.CLIENT / stable.INDEX
        with self.assertRaises(ValueError):
            stable.read_signed(original, stable.MAIN, self.public)
        forged = self.root / "forged.json"
        for mutation in ("schema", "channel", "tag", "publisher", "minimum", "sequence", "latest", "protocol"):
            data = stable.read_signed(original, stable.CLIENT, self.public)
            row = data["releases"]["client"][0]
            if mutation == "schema":
                data["schema"] = 2
            elif mutation == "channel":
                data["channel"] = "preview"
            elif mutation == "tag":
                row["url"] = row["url"].replace("/v1.0.1/", "/v1.0.0-rc.3/")
            elif mutation == "publisher":
                row["url"] = row["url"].replace(stable.CLIENT, stable.MAIN)
            elif mutation == "minimum":
                row["minClient"] = "1.0.0-rc.2"
            elif mutation == "sequence":
                data["releases"]["client"].append(row)
            elif mutation == "protocol":
                row["protocol"] = True
            elif mutation == "latest":
                data["components"]["client"]["size"] += 1
            if mutation != "latest":
                data["components"]["client"] = row
            forged.write_bytes(desktop.signed(data, self.key))
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                stable.read_signed(forged, stable.CLIENT, self.public)
        envelope = json.loads(original.read_bytes())
        envelope["payload"] = desktop.b64(b"{}")
        forged.write_bytes(desktop.encode(envelope))
        with self.assertRaises(InvalidSignature):
            stable.read_signed(forged, stable.CLIENT, self.public)

    def test_reject_stale_versions_and_missing_baseline(self):
        for label in ("0.9.0", "1.0.0-rc.3", "1.0.0", "1.0.1", "1.0.02"):
            with self.subTest(label=label), self.assertRaises(ValueError):
                stable.plan("client", label, self.baseline)
        with self.assertRaises(ValueError):
            stable.plan("client", "1.0.2")
        with self.assertRaises(ValueError):
            stable.plan("hybrid", None, self.baseline)
        with self.assertRaises(ValueError):
            stable.plan("all", "1.0.0", min_server="1.0.1")

    def test_stage_rejects_tampered_asset_and_unexpected_files(self):
        out = self.root / "corrupt"
        plan = stable.plan("client", "1.0.2", self.baseline)
        stable.assemble(self.inputs, out, plan, self.key, "Client")
        extra = out / stable.CLIENT / "AGENTS.md"
        extra.write_text("private")
        with self.assertRaisesRegex(ValueError, "directory differs"):
            stable.stage(out, plan, out / "stage")
        extra.unlink()
        next((out / stable.CLIENT).glob("*.zip")).write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "checksums"):
            stable.stage(out, plan, out / "stage")
        self.assertFalse((out / "stage").exists())


if __name__ == "__main__":
    unittest.main()
