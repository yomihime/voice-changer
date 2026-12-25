"""Recipe and E installer integration, with no live index or real CUDA downloads."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tarfile
import tempfile
from argparse import Namespace
from threading import Barrier
import unittest
from unittest.mock import patch
import zipfile

import httpx

from scripts import build_offline, download_sources, downloads, offline, recipes, vcctl


def record(body):
    return dict(size=len(body), sha256=sha256(body).hexdigest())


def engine(path, lock):
    payload = {
        offline.LOCK_FILE: lock,
        "server/vcc_worker.py": b"# test",
        "server/worker.json": b"{}",
        "third_party/rvc/LICENSE": b"test",
        "third_party/rvcn/LICENSE": b"test",
        "third_party/rvcn/third_party/DirectX-Headers/LICENSE": b"test",
        **{"server/voice_changer/RVC/backend/" + name: b"fixture"
           for name in ("native.py", "rvcn.py", "rvcn.dll")},
    }
    files = {key: record(body) for key, body in payload.items()}
    with zipfile.ZipFile(path, "w") as bundle:
        for key, body in payload.items():
            bundle.writestr("payload/" + key, body)
        for key, body in build_offline.package_metadata(files, "engine").items():
            bundle.writestr(key, body)


def wheel(name, data):
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as bundle:
        bundle.writestr(name + ".py", data)
        for key in ("WHEEL", "METADATA", "RECORD"):
            bundle.writestr(f"{name}-1.0.dist-info/{key}", b"test")
    return buf.getvalue()


class RecipeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "data"
        self.package = self.root / "engine.zip"
        self.lock = self.root / "requirements.lock"
        self.catalog = self.root / "catalog.json"
        self.url = download_sources.PYPI["tuna"]
        self.network = download_sources.Network(pypi="tuna", mode="proxy", proxy="http://localhost:12345")

    def sample(self):
        self.objects = {key: wheel(key, b"") for key in ("first", "second")}
        rows = [dict(filename=f"{k}-1.0-py3-none-any.whl", **record(b)) for k, b in self.objects.items()]
        self.catalog.write_text(json.dumps(rows))
        self.lock.write_text("".join(f"{k}==1.0 --hash=sha256:{record(b)['sha256']}\n" for k, b in self.objects.items()))
        engine(self.package, self.lock.read_bytes())
        self.enterContext(patch.multiple(recipes, LOCK=self.lock, CATALOG=self.catalog))

    def test_real_catalog_is_complete_and_read_only(self):
        engine(self.package, recipes.LOCK.read_bytes())
        with patch.object(downloads.httpx, "Client") as client:
            result = recipes.plan(self.data, self.package, online=True, network=self.network)
            self.assertNotIn("hybrid_variants", result)
            with self.assertRaisesRegex(ValueError, "variant"):
                recipes.plan(self.data, self.package, variant="cuda")
            client.assert_not_called()
        self.assertTrue(result["ready"])
        self.assertFalse(self.data.exists())
        self.assertEqual(result["count"], 119)
        self.assertEqual(result["download_bytes"], 2446048392)
        by_name = {r["name"]: r for r in result["wheels"]}
        for key in ("torch", "torchaudio"):
            self.assertEqual(by_name[key]["url"], f"https://download.pytorch.org/whl/cu130/{key}/")
        antlr = by_name["antlr4-python3-runtime"]
        self.assertEqual(antlr["source_file"], recipes.ANTLR_SOURCE["filename"])
        self.assertTrue(antlr["url"].startswith(self.url))
        self.assertNotEqual(antlr["sha256"], antlr["source_sha256"])

    def test_reuse_other_engine_without_download_cache(self):
        self.sample()
        binding = dict(id="a"*12, mode="wheels")
        item = dict(engine_id="rvc-official", id="b"*12, version="1.2.0",
                    manifest="c"*64, sha256="d"*64, runtime=binding)
        folder = self.data / "envs" / binding["id"]
        (folder / "wheels").mkdir(parents=True)
        (folder / "receipt.json").write_text(json.dumps(binding))
        (self.data / "state").mkdir()
        (self.data / "state/active.json").write_text(json.dumps(
            dict(current=item, previous=None, settings={})))
        for key, body in self.objects.items():
            path = folder / "wheels" / (key + "-1.0-py3-none-any.whl")
            path.write_bytes(body)
        with patch.object(downloads.httpx, "Client") as client:
            plan = recipes.plan(self.data, self.package)
            self.assertEqual(plan["download_bytes"], 0)
            self.assertEqual(plan["reused_wheel_bytes"], sum(map(len, self.objects.values())))
            self.assertFalse((self.data / "cache").exists())
            path.write_bytes(b"x" * len(body))
            self.assertEqual(recipes.plan(self.data, self.package)["download_bytes"], len(body))
            with self.assertRaisesRegex(ValueError, "Recipe changed"):
                recipes.fetch(self.data, self.package, online=True, plan=plan)
            path.write_bytes(body)
            result = recipes.fetch(self.data, self.package, plan=plan)
            self.assertEqual(result["downloaded_bytes"], 0)
            self.assertTrue(all(r["origin"] == "installed" for r in result["wheels"]))
            self.assertFalse((self.data / "cache/downloads").exists())
            client.assert_not_called()

    def test_cancel_then_explicit_resume_and_offline_reuse(self):
        self.sample()
        calls = []
        transfer = downloads.Transfer()
        client = httpx.Client

        def handler(request):
            calls.append(str(request.url))
            key = request.url.path.split("/")[2]
            if request.url.path.endswith("/"):
                if key == "second" and len(calls) == 3:
                    transfer.cancelled.set()
                return httpx.Response(200, text=f'<a href="{key}-1.0-py3-none-any.whl">get</a>')
            return httpx.Response(200, content=self.objects[key])

        def factory(**options):
            self.assertFalse(options["trust_env"])
            self.assertEqual(options["proxy"], self.network.proxy)
            return client(transport=httpx.MockTransport(handler), trust_env=False)

        p = recipes.plan(self.data, self.package, network=self.network)
        args = dict(plan=p, online=True, network=self.network)
        with patch.object(downloads.httpx, "Client", side_effect=factory):
            with self.assertRaises(downloads.Cancelled):
                recipes.fetch(self.data, self.package, transfer=transfer, **args)
        self.assertFalse(Path(p["output"]).exists())
        with patch.object(downloads.httpx, "Client") as mocked:
            self.assertEqual(recipes.plan(self.data, self.package)["cached"], 1)
            with self.assertRaisesRegex(ValueError, "online"):
                recipes.fetch(self.data, self.package)
            mocked.assert_not_called()
        with patch.object(downloads.httpx, "Client", side_effect=factory):
            result = recipes.fetch(self.data, self.package, **args)
        self.assertEqual(result["downloaded"], 1)
        self.assertEqual(result["downloaded_bytes"], len(self.objects["second"]))
        self.assertEqual(calls.count(self.url + "first/"), 1)
        output = Path(result["output"])
        with offline._source(output) as source:
            source.inspect()
            source.verify()
        self.assertEqual(offline.plan(self.data, output, root=self.root)["runtime_state"], "wheels")
        with patch.object(downloads.httpx, "Client") as mocked:
            again = recipes.fetch(self.data, self.package, online=True)
            self.assertEqual(again["downloaded"], 0)
            self.assertEqual(again["output"], str(output))
            mocked.assert_not_called()

    def test_detect_arbitrary_zip_and_parallel_progress(self):
        self.sample()
        self.package = self.package.rename(self.root / "complete-looking.zip")
        detected = offline.plan(self.data, self.package, root=self.root, detect="auto")
        self.assertEqual(detected["runtime_state"], "recipe")
        path = self.root / "progress.json"
        transfer = vcctl._transfer_options(downloads, Namespace(progress_file=path, cancel_file=None))["transfer"]
        barrier = Barrier(2)
        client = httpx.Client

        def handler(request):
            key = request.url.path.split("/")[2]
            if request.url.path.endswith("/"):
                barrier.wait(timeout=5)
                return httpx.Response(200, text=f'<a href="{key}-1.0-py3-none-any.whl?token=private">get</a>')
            return httpx.Response(200, content=self.objects[key])

        def factory(**options):
            return client(transport=httpx.MockTransport(handler), trust_env=False)

        plan = recipes.plan(self.data, self.package, network=self.network)
        with patch.object(downloads.httpx, "Client", side_effect=factory):
            result = recipes.fetch(self.data, self.package, network=self.network, plan=plan,
                                   online=True, jobs=3, transfer=transfer)
        self.assertEqual(result["downloaded_bytes"], sum(map(len, self.objects.values())))
        self.assertEqual(result["downloaded"], 2)
        output = Path(result["output"]).rename(self.root / "tiny-looking.zip")
        self.assertEqual(offline.plan(self.data, output, root=self.root, detect="auto")["runtime_state"], "wheels")
        log = json.loads(path.read_bytes())
        self.assertEqual(log["stage"], "assemble")
        self.assertEqual(sum("[verified]" in line for line in log["lines"]), 2)
        self.assertNotIn("private", str(log))
        self.assertNotIn(self.network.proxy, str(log))

    def test_parallel_counters_replace_restarted_bytes(self):
        transfer = downloads.Transfer()
        progress = recipes._Progress(transfer, 200)
        first, second = [progress.file(dict(name=name, version="1")) for name in ("a", "b")]
        first.progress = (50, 100)
        second.progress = (90, 100)
        self.assertEqual(transfer.progress, (140, 200))
        first.progress = (0, 100)
        self.assertEqual(transfer.progress, (90, 200))
        first.progress = second.progress = (100, 100)
        self.assertEqual(transfer.progress, (200, 200))
        self.assertFalse(transfer.active)

    def test_custom_lock_applies_only_to_local_wheels(self):
        self.sample()
        folder = self.root / "wheels"
        folder.mkdir()
        body = wheel("first", b"local")
        extra = self.root / "trusted.lock"
        extra.write_text(f"first==1.0 --hash=sha256:{record(body)['sha256']}")
        p = recipes.plan(self.data, self.package, wheel_lock=extra)
        self.assertEqual(p["local_required"], ["first==1.0"])
        with patch.object(downloads.httpx, "Client") as mocked:
            with self.assertRaisesRegex(ValueError, "Missing trusted"):
                recipes.fetch(self.data, self.package, wheel_lock=extra, online=True)
            (folder / "first-1.0-py3-none-any.whl").write_bytes(body)
            (folder / "second-1.0-py3-none-any.whl").write_bytes(self.objects["second"])
            with self.assertRaisesRegex(ValueError, "Untrusted"):
                recipes.plan(self.data, self.package, wheel_dir=folder)
            result = recipes.fetch(self.data, self.package, wheel_dir=folder, wheel_lock=extra)
            mocked.assert_not_called()
        with zipfile.ZipFile(result["output"]) as z:
            lock = z.read("payload/" + offline.LOCK_FILE).decode()
            self.assertIn(record(body)["sha256"], lock)
            self.assertNotIn(record(self.objects["first"])["sha256"], lock)

    def test_untrusted_package_and_changed_plan_stop_before_network(self):
        self.sample()
        plan = recipes.plan(self.data, self.package)
        with patch.object(downloads.httpx, "Client") as mocked:
            plan["wheels"][0]["url"] = "https://example.invalid/file"
            with self.assertRaisesRegex(ValueError, "Recipe changed"):
                recipes.fetch(self.data, self.package, online=True, plan=plan)
            engine(self.package, b"untrusted")
            with self.assertRaisesRegex(ValueError, "lock differs"):
                recipes.fetch(self.data, self.package, online=True)
            mocked.assert_not_called()

    def test_native_venv_is_a_fallback_after_the_bundled_interpreter(self):
        paths = recipes.offline_tools.managed_paths(self.root)["python"]
        self.assertEqual(paths[:2], (self.root / "_runtime/python.exe", self.root / "_runtime/Scripts/python.exe"))

    def test_lost_cache_and_insufficient_space_stop_before_network(self):
        self.sample()
        data = self.objects["first"]
        cache = self.data / "cache/downloads" / record(data)["sha256"]
        cache.parent.mkdir(parents=True)
        cache.write_bytes(data)
        saved = recipes.plan(self.data, self.package)
        cache.write_bytes(b"bad")
        with patch.object(downloads.httpx, "Client") as mocked:
            with self.assertRaisesRegex(ValueError, "Recipe changed"):
                recipes.fetch(self.data, self.package, online=True, plan=saved)
            with patch.object(recipes.shutil, "disk_usage") as usage:
                usage.return_value.free = 0
                with self.assertRaisesRegex(OSError, "space"):
                    recipes.fetch(self.data, self.package, online=True)
            mocked.assert_not_called()

    def test_antlr_runtime_only_never_runs_or_extracts_build_scripts(self):
        archive = self.root / "local.tar.gz"
        prefix = recipes.ANTLR_SOURCE["filename"][:-7]
        with tarfile.open(archive, "w:gz") as tar:
            for name in ["setup.py", "PKG-INFO", "src/antlr4/../../unsafe.py", "bin/pygrun"] + [
                    f"src/antlr4/module{i}.py" for i in range(56)]:
                item = tarfile.TarInfo(f"{prefix}/{name}")
                body = b'raise Exception("never execute")'
                item.size = len(body)
                tar.addfile(item, BytesIO(body))
        wheel = recipes._antlr_wheel(archive)
        self.assertEqual(wheel, recipes._antlr_wheel(archive))
        with zipfile.ZipFile(BytesIO(wheel)) as z:
            self.assertEqual(len(z.namelist()), 60)
            self.assertFalse(any(".." in s or "setup" in s or "pygrun" in s for s in z.namelist()))
        self.assertFalse((self.root / "unsafe.py").exists())

        # Exercise the conversion and lock substitution through the full fetch path.
        source = dict(filename=prefix + ".tar.gz", **record(archive.read_bytes()))
        item = dict(filename="antlr4_python3_runtime-4.9.3-py3-none-any.whl", **record(wheel))
        self.catalog.write_text(json.dumps([item]))
        self.lock.write_text(f"antlr4-python3-runtime==4.9.3 --hash=sha256:{source['sha256']}")
        engine(self.package, self.lock.read_bytes())
        cache = self.data / "cache/downloads" / source["sha256"]
        cache.parent.mkdir(parents=True)
        cache.write_bytes(archive.read_bytes())
        with patch.multiple(recipes, LOCK=self.lock, CATALOG=self.catalog, ANTLR_SOURCE=source), \
                patch.object(downloads.httpx, "Client") as mocked:
            saved = recipes.plan(self.data, self.package)
            self.assertEqual(saved["download_bytes"], 0)
            result = recipes.fetch(self.data, self.package, plan=saved)
            mocked.assert_not_called()
        with zipfile.ZipFile(result["output"]) as z:
            self.assertEqual(z.read("payload/wheels/" + item["filename"]), wheel)
            self.assertEqual(z.read("payload/" + offline.LOCK_FILE), self.lock.read_bytes())
            self.assertEqual(json.loads(z.read("manifest.json"))["runtime"]["lock_sha256"],
                             record(self.lock.read_bytes())["sha256"])
