from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import offline, storage, vcctl
from scripts.tests.test_offline import archive
from scripts.tests.test_offline_split import split


class StorageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.data = self.root / "server data"

    def put(self, key, body=b"abc"):
        path = self.data / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return path

    def test_shared_files_count_once_per_distinct_environment(self):
        src = self.put("envs/a/one")
        for name in ("envs/a/two", "envs/b/one", "envs/c/one", "cache/copy"):
            target = self.data / name
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(src, target)
        report = storage.manage(self.data)
        self.assertEqual((report["shared_bytes"], report["saved_bytes"]), (3, 6))
        self.assertEqual(report["bytes"]["envs"], 3)

    def test_rtx_plan_must_match_its_digest_and_is_never_safe_cleanup(self):
        prefix = "cache/tensorrt-rtx/"
        blob = b"local compiled plan"
        payload = sha256(blob).digest() + blob
        valid = self.put(prefix + "a" * 64 + ".rtx", payload)
        other = self.put(prefix + "b" * 64 + ".rtx", b"unrelated")
        report = storage.manage(self.data)
        self.assertEqual(report["reclaimable"]["gpu"], len(payload))
        self.assertEqual(report["counts"]["safe"], 0)
        storage.manage(self.data, report["token"], "gpu")
        self.assertFalse(valid.exists())
        self.assertTrue(other.exists())

    def test_rtx_store_is_opt_in_and_schema_checked(self):
        import sqlite3
        path = self.put("cache/tensorrt-rtx/standalone.sqlite3", b"")
        db = sqlite3.connect(path)
        db.executescript("CREATE TABLE plans(name,digest,size,used);CREATE TABLE chunks(id,digest,data);")
        db.close()
        self.assertEqual(storage.manage(self.data)["counts"]["gpu"], 0)
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE parts(name,seq,chunk)")
        db.close()
        report = storage.manage(self.data)
        self.assertEqual(report["counts"]["gpu"], 1)
        self.assertEqual(report["counts"]["safe"], 0)
        self.put("cache/tensorrt-rtx/standalone.sqlite3-wal")
        self.assertEqual(storage.manage(self.data)["counts"]["gpu"], 0)

    def install(self, revision):
        runtime = archive(self.root / "runtime.zip", split("runtime", revision=revision))
        files = {}
        if revision == "3":
            files = {
                "third_party/rvcn/LICENSE": b"test",
                "third_party/rvcn/third_party/DirectX-Headers/LICENSE": b"test",
                **{"server/voice_changer/RVC/backend/" + name: b"fixture"
                   for name in ("native.py", "rvcn.py", "rvcn.dll")},
            }
        engine = archive(self.root / "engine.zip", split(version=revision + ".0.0", revision=revision, files=files))
        plan = offline.plan(self.data, engine, runtime=runtime)
        offline.apply(self.data, plan, lambda _: None)
        return offline._state(self.data)["current"]

    def test_unused_and_rollback(self):
        first, second, third = map(self.install, ("1", "2", "3"))
        report = storage.manage(self.data)
        self.assertEqual(report["unused"], 2)
        storage.manage(self.data, report["token"])
        for key, get_id in (("plugins", lambda row: row["id"]), ("envs", lambda row: row["runtime"]["id"])):
            self.assertEqual({p.name for p in (self.data / key).iterdir()}, {get_id(second), get_id(third)})
        offline.rollback(self.data, lambda _: None)
        self.assertEqual(offline._state(self.data)["current"], second)
        self.assertEqual(storage.manage(self.data)["unused"], 0)

    def test_unmanaged_file_blocks_retirement(self):
        first = self.install("1")
        self.install("2")
        self.install("3")
        mine = self.put(f"plugins/{first['id']}/notes.txt")
        report = storage.manage(self.data)
        self.assertEqual(report["skipped"], 1)
        storage.manage(self.data, report["token"])
        self.assertTrue(mine.exists())
        self.assertTrue((self.data / "envs" / first["runtime"]["id"]).exists())

    def test_inactive_engine_and_shared_runtime_stay(self):
        first = self.install("1")
        self.install("2")
        self.install("3")
        # An engine registered outside the selected slot owns both directories.
        active = offline._state(self.data)
        records = offline._records(active)
        records["other"] = dict(current=first, previous=None, settings=None)
        with patch.object(offline, "_records", return_value=records):
            report = storage.manage(self.data)
            self.assertEqual(report["unused"], 0)
        with offline.lock(self.data), self.assertRaises(RuntimeError):
            storage.manage(self.data)

    def test_scopes_and_shared_bytes(self):
        model = self.put("server/model_dir/0/my.hybrid.onnx")
        shared = self.data / "cache/downloads" / sha256(b"abc").hexdigest()
        shared.parent.mkdir(parents=True)
        os.link(model, shared)
        gpu = self.put("cache/cuda/ab/" + "f" * 62 + ".bin")
        other = self.put("cache/downloads/" + "c" * 64)
        plan = storage.manage(self.data)
        self.assertEqual(plan["reclaimable"]["safe"], 0)
        self.assertEqual(plan["reclaimable"]["gpu"], 3)
        self.assertEqual(plan["total"], 9)
        storage.manage(self.data, plan["token"])
        self.assertFalse(shared.exists())
        self.assertTrue(model.exists() and gpu.exists() and other.exists())
        storage.manage(self.data, storage.manage(self.data)["token"], "gpu")
        self.assertFalse(gpu.exists())

    def test_stale_scan_and_untrusted_path(self):
        plan = storage.manage(self.data)
        file = self.put("cache/downloads/" + sha256(b"abc").hexdigest())
        with self.assertRaisesRegex(ValueError, "changed"):
            storage.manage(self.data, plan["token"])
        self.assertTrue(file.exists())
        with patch.object(offline, "_plain", side_effect=ValueError("junction")):
            with self.assertRaises(ValueError):
                storage.manage(self.data, plan["token"])
        self.assertEqual(file.read_bytes(), b"abc")

    def test_cli(self):
        args = vcctl._parser().parse_args(["storage", "scan", "--data-dir", str(self.data), "--offline"])
        token = vcctl._execute(args)["storage"]["token"]
        args = vcctl._parser().parse_args(["storage", "clean", "--data-dir", str(self.data), "--token", token])
        self.assertEqual(vcctl._execute(args)["storage"]["removed"], 0)

    def test_identical_wheels_only_and_copy_fallback(self):
        env = self.data / "env"
        plugin = self.data / "new/p"
        first = self.put("env/wheels/demo.whl")
        second = self.put("new/p/wheels/demo.whl")
        raw = json.dumps({"wheels/demo.whl": {"size": 3, "sha256": sha256(b"abc").hexdigest()}}).encode()
        self.put("env/wheels.json", raw)
        self.put("new/files.json", raw)
        binding = dict(mode="wheels", wheels_sha256=sha256(raw).hexdigest())
        with patch.object(os, "link", side_effect=OSError):
            offline._share_wheels(env, binding, plugin)
        self.assertFalse(first.samefile(second))
        first.write_bytes(b"bad")
        offline._share_wheels(env, binding, plugin)
        self.assertFalse(first.samefile(second))
        first.write_bytes(b"abc")
        offline._share_wheels(env, binding, plugin)
        self.assertTrue(first.samefile(second))
