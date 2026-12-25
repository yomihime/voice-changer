"""Offline tool provisioning and deterministic transport tests. No external requests."""
import hashlib
import io
import os
import socket
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import httpx

from scripts import download_sources as sources, downloads, offline_tools


def digest(value):
    return hashlib.sha256(value).hexdigest()


class DownloadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "data"
        self.body = b"sample"
        self.url = "https://example.invalid/object"
        self.asset = downloads.Artifact(len(self.body), digest(self.body), (self.url,))

    def client(self, handler):
        client = httpx.Client(transport=httpx.MockTransport(handler), trust_env=False)
        return patch.object(downloads.httpx, "Client", return_value=client)

    def test_plan_and_missing_offline_never_create_client(self):
        with patch.object(downloads.httpx, "Client") as client:
            self.assertFalse(downloads.uv_plan(self.root, self.data)["installed"])
            self.assertFalse(self.data.exists())
            with self.assertRaisesRegex(ValueError, "No verified cache"):
                downloads.install_uv(self.root, self.data)
            client.assert_not_called()

    def test_settings_roundtrip_and_invalid_config_never_enables_direct_access(self):
        self.assertEqual(sources.load(self.data), sources.Network())
        prefs = sources.Network(uv="astral", python="nju", pypi="tuna",
                                mode="proxy", proxy="http://127.0.0.1:7897")
        sources.save(self.data, prefs)
        self.assertEqual(sources.load(self.data), prefs)
        self.assertEqual(prefs.client_options(), {"trust_env": False, "proxy": prefs.proxy})
        self.assertTrue(downloads.uv_plan(self.root, self.data)["url"].startswith(sources.UV["astral"]))
        sources.settings_path(self.data).write_bytes(b"{}")
        with patch.object(downloads.httpx, "Client") as client, self.assertRaises(ValueError):
            downloads.acquire(self.data, self.asset, online=True)
        client.assert_not_called()
        for url in ("http://user:secret@host:12", "ftp://host:12", "host:1", "https://host:88888",
                    "http://host:0", "http://host:42/path"):
            with self.assertRaises(ValueError):
                sources.Network(proxy=url)

    def test_proxy_only_never_uses_no_proxy_or_retries_directly(self):
        route = sources.Network().override("uv", proxy="http://127.0.0.1:17001")
        with patch.dict(os.environ, NO_PROXY="*", HTTPS_PROXY="http://127.0.0.1:18002"), \
                patch.object(socket, "create_connection", side_effect=ConnectionRefusedError) as connect, \
                patch.object(downloads.time, "sleep"), self.assertRaises(RuntimeError):
            downloads.acquire(self.data, self.asset, online=True, network=route)
        self.assertEqual([call.args[0] for call in connect.call_args_list], [("127.0.0.1", 17001)] * 2)
        with patch.object(downloads.httpx, "Client") as client, self.assertRaises(ValueError):
            downloads.acquire(self.data, self.asset, online=True, network=sources.Network(mode="proxy"))
        client.assert_not_called()

    def test_pinned_python_sources(self):
        default = downloads.python_archive(sources.Network())
        for source in sources.PYTHON:
            variant = downloads.python_archive(sources.Network(python=source))
            self.assertEqual(variant.cache_path(self.data), default.cache_path(self.data))
            self.assertTrue(variant.sources[0].startswith(sources.PYTHON[source]))
            self.assertIn(offline_tools.PYTHON, variant.sources[0])

    def test_wheel_mirror_uses_exact_filename_and_lock(self):
        lock = self.root / "requirements.lock"
        lock.write_text(f"example-pkg==1.0 --hash=sha256:{self.asset.digest}")
        name = "example_pkg-1.0-py3-none-any.whl"
        calls = []

        def handler(request):
            calls.append(request.url)
            if len(calls) == 1:
                return httpx.Response(200, text=f'<a href="wrong.whl">x</a><a href="/files/{name}#sha256=x">y</a>')
            return httpx.Response(200, content=self.body)

        net = sources.Network(pypi="tuna")
        asset = downloads.locked_wheel(net, lock, name, self.asset.size, self.asset.digest)
        with self.client(handler):
            downloads.acquire(self.data, asset, online=True, network=net)
        self.assertEqual(str(calls[0]), sources.PYPI["tuna"] + "example-pkg/")
        self.assertEqual(calls[1].path, "/files/" + name)
        for bad, sha in ((name, "0" * 64), ("../" + name, self.asset.digest),
                         (name.replace("1.0", "2.0"), self.asset.digest)):
            with self.assertRaises(ValueError):
                downloads.locked_wheel(net, lock, bad, self.asset.size, sha)

    def test_cuda_wheel_does_not_use_pypi_mirror(self):
        lock = self.root / "requirements.lock"
        lock.write_text(f"torch==2.11.0+cu130 --hash=sha256:{self.asset.digest}")
        asset = downloads.locked_wheel(sources.Network(pypi="tuna"), lock,
                                       "torch-2.11.0+cu130-cp312-cp312-win_amd64.whl",
                                       self.asset.size, self.asset.digest)
        self.assertEqual(asset.sources, ("https://download.pytorch.org/whl/cu130/torch/",))

    def test_network_then_verified_cache(self):
        seen = []

        def handler(request):
            seen.append(request.url.path)
            if len(seen) == 1:
                return httpx.Response(302, headers={"Location": "/final"})
            return httpx.Response(200, content=self.body)

        with self.client(handler):
            path, src = downloads.acquire(self.data, self.asset, online=True)
        self.assertEqual(seen, ["/object", "/final"])
        self.assertEqual(src, "download")
        self.assertEqual(path.read_bytes(), self.body)
        self.assertEqual(downloads.acquire(self.data, self.asset, archive=path), (path, "cache"))
        with patch.object(downloads.httpx, "Client") as client:
            self.assertEqual(downloads.acquire(self.data, self.asset, online=True), (path, "cache"))
            client.assert_not_called()
        path.write_bytes(b"damage")
        with self.assertRaises(ValueError):
            downloads.acquire(self.data, self.asset)

    def test_bounded_retries_and_same_digest_mirror(self):
        seen = []

        def handler(request):
            seen.append(request.url.host)
            if request.url.host == "example.invalid":
                return httpx.Response(503)
            return httpx.Response(200, content=self.body)

        asset = downloads.Artifact(self.asset.size, self.asset.digest,
                                   (self.url, "https://mirror.invalid/other"))
        with self.client(handler), patch.object(downloads.time, "sleep"):
            self.assertEqual(downloads.acquire(self.data, asset, online=True)[1], "download")
        self.assertEqual(seen, ["example.invalid", "example.invalid", "mirror.invalid"])

    def test_hybrid_pt_reuses_verified_shared_files(self):
        names = ["hubert_base.pt", "rmvpe.pt"]
        with patch.object(downloads.offline, "status", return_value={"resources": names}):
            for name in names:
                plan = downloads.resource_plan(self.data, name)
                self.assertIn("/lj1995/VoiceConversionWebUI/resolve/", plan["url"])
                self.assertTrue(plan["mirrors"])
                path = Path(plan["path"])
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fixture")
                with patch.object(downloads, "_valid", side_effect=lambda p, *_: p == path):
                    self.assertEqual(downloads.resource_plan(self.data, name)["download_bytes"], 0)

    def test_hybrid_mirrors_keep_pins_and_never_mix_partial_files(self):
        names = ["content_vec_500.onnx", "rmvpe.onnx"]
        with patch.object(downloads.offline, "status", return_value={"resources": names}):
            for name in names:
                plan = downloads.resource_plan(self.data, name)
                self.assertIn("/wok000/weights_gpl/", plan["url"])
                mirror, = plan["mirrors"]
                self.assertTrue(mirror.startswith("https://huggingface.co/wok000/vcclient_modules/resolve/"))
                payload = name.encode()
                plan.update(size=len(payload), sha256=digest(payload))
                cached = self.data / "cache/downloads" / plan["sha256"]
                cached.parent.mkdir(parents=True, exist_ok=True)
                cached.with_suffix(".part").write_bytes(payload[:2])
                cached.with_suffix(".etag").write_text('"primary"')
                seen = []

                def serve(request):
                    seen.append(str(request.url))
                    if len(seen) == 1:
                        self.assertEqual(request.headers["Range"], "bytes=2-")
                        return httpx.Response(404)
                    self.assertNotIn("Range", request.headers)
                    self.assertNotIn("If-Range", request.headers)
                    return httpx.Response(200, content=payload)

                with self.client(serve), patch.object(downloads, "resource_plan", return_value=plan):
                    downloads.install_resource(self.data, name, online=True)
                self.assertEqual(seen, [plan["url"], mirror])
                self.assertEqual(Path(plan["path"]).read_bytes(), payload)

    def test_corrupt_mirror_never_publishes_a_weight(self):
        asset = downloads.Artifact(self.asset.size, self.asset.digest,
                                   (self.url, "https://mirror.invalid/other"))
        with self.client(lambda req: httpx.Response(200, content=b"damage")), self.assertRaises(RuntimeError):
            downloads.acquire(self.data, asset, online=True)
        self.assertFalse(asset.cache_path(self.data).exists())

    def test_downgrade_corruption_and_size_limits(self):
        for reply in (httpx.Response(302, headers={"Location": "http://example.invalid/unsafe"}),
                      httpx.Response(200, content=b"damage"),
                      httpx.Response(200, content=b"excessive"),
                      httpx.Response(206, content=self.body),
                      httpx.Response(200, headers={"Content-Encoding": "unexpected"}, content=self.body)):
            with self.subTest(status=reply.status_code), self.client(lambda req: reply):
                with self.assertRaises(RuntimeError):
                    downloads.acquire(self.data, self.asset, online=True)
                self.assertFalse(self.asset.cache_path(self.data).exists())
                self.assertFalse(list(self.data.rglob("*.partial")))

    def test_resume_only_after_new_request_and_matching_strong_validator(self):
        body = b"A" * 262144 + b"tail"
        asset = downloads.Artifact(len(body), digest(body), (self.url,))
        transfer = downloads.Transfer()

        def interrupted():
            yield body[:-4]
            transfer.cancelled.set()
            yield body[-4:]

        class ResponseStream(httpx.SyncByteStream):
            def __iter__(self):
                return interrupted()

        with self.client(lambda _: httpx.Response(200, headers={"etag": '"v1"'}, stream=ResponseStream())):
            with self.assertRaises(downloads.Cancelled):
                downloads.acquire(self.data, asset, online=True, transfer=transfer)
        path = asset.cache_path(self.data)
        self.assertFalse(path.exists())
        self.assertEqual(path.with_suffix(".part").stat().st_size, 262144)
        with patch.object(downloads.httpx, "Client") as client, self.assertRaises(ValueError):
            downloads.acquire(self.data, asset)
        client.assert_not_called()

        def resume(req):
            self.assertEqual(req.headers["range"], "bytes=262144-")
            self.assertEqual(req.headers["if-range"], '"v1"')
            return httpx.Response(206, headers={"etag": '"v1"', "content-range": "bytes 262144-262147/262148"},
                                  content=b"tail")

        with self.client(resume):
            downloads.acquire(self.data, asset, online=True)
        self.assertEqual(path.read_bytes(), body)
        self.assertFalse(path.with_suffix(".part").exists())
        self.assertFalse(path.with_suffix(".etag").exists())

    def test_stale_range_retries_full_file_once(self):
        path = self.asset.cache_path(self.data)
        path.parent.mkdir(parents=True)
        path.with_suffix(".part").write_bytes(b"sam")
        path.with_suffix(".etag").write_text('"v1"')
        calls = []

        def handler(req):
            calls.append(req.headers.get("range"))
            if len(calls) == 1:
                return httpx.Response(416)
            return httpx.Response(200, content=self.body)

        with self.client(handler), patch.object(downloads.time, "sleep"):
            downloads.acquire(self.data, self.asset, online=True)
        self.assertEqual(calls, ["bytes=3-", None])
        self.assertEqual(path.read_bytes(), self.body)

    def test_batch_keeps_verified_weights_and_retries_only_missing(self):
        names = ["content_vec_500.onnx", "rmvpe.onnx"]
        calls, events = [], []
        transfer = downloads.Transfer()
        transfer.event = lambda stage, text: events.append((stage, text))

        def plan(data, name):
            return dict(name=name, path=str(data / "resources/pretrain" / name),
                        size=len(name), sha256=digest(name.encode()), url=self.url + "/" + name,
                        installed=(data / "resources/pretrain" / name).exists())

        def handler(req):
            calls.append(req.url.path.split("/")[-1])
            if len(calls) == 2:
                return httpx.Response(404)
            return httpx.Response(200, content=calls[-1].encode())

        client = httpx.Client
        with patch.object(downloads, "resource_plan", side_effect=plan), \
                patch.object(downloads.httpx, "Client", side_effect=lambda **_: client(
                    transport=httpx.MockTransport(handler), trust_env=False)):
            with self.assertRaisesRegex(RuntimeError, "2/2  rmvpe.onnx.*HTTP 404"):
                downloads.install_resources(self.data, names, online=True, transfer=transfer)
            self.assertFalse((self.data / "resources/pretrain" / names[1]).exists())
            result = downloads.install_resources(self.data, names, online=True, transfer=transfer)
        self.assertEqual([item["source"] for item in result], ["installed", "download"])
        self.assertEqual(calls, [names[0], names[1], names[1]])
        self.assertTrue(any(s == "download" and "2/2  rmvpe.onnx" in t for s, t in events))

    def test_resume_rejects_changed_object_or_wrong_range(self):
        path = self.asset.cache_path(self.data)
        path.parent.mkdir(parents=True)
        for etag, span in (('"v2"', "bytes 3-5/6"), ('"v1"', "bytes 0-2/6")):
            path.with_suffix(".part").write_bytes(self.body[:3])
            path.with_suffix(".etag").write_text('"v1"')
            with self.client(lambda _: httpx.Response(206, headers={"etag": etag, "content-range": span},
                                                     content=self.body[3:])), self.assertRaises(RuntimeError):
                downloads.acquire(self.data, self.asset, online=True)
            self.assertFalse(path.exists())
            self.assertFalse(path.with_suffix(".etag").exists())

    def test_insufficient_space_prevents_transfer(self):
        from types import SimpleNamespace
        with self.client(lambda _: self.fail("Download started")), \
                patch.object(downloads.shutil, "disk_usage", return_value=SimpleNamespace(free=0)), \
                self.assertRaisesRegex(OSError, "free space"):
            downloads.acquire(self.data, self.asset, online=True)

    def test_interrupted_transfer_does_not_replace_cache(self):
        path = self.root / "old"
        path.write_bytes(b"old")

        def cancel():
            yield b"a"
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            downloads._publish(path, cancel(), self.asset.digest, self.asset.size)
        self.assertEqual(path.read_bytes(), b"old")
        self.assertFalse(list(self.root.glob("*.partial")))

    def test_local_archive_install_and_offline_repair(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("uv.exe", self.body)
            z.writestr("../ignored", b"ignored")
        path = self.root / "uv.zip"
        path.write_bytes(buf.getvalue())
        asset = downloads.Artifact(len(buf.getvalue()), digest(buf.getvalue()), (self.url,))
        pin = {"version": offline_tools.UV, "exe_sha256": digest(self.body), "url": offline_tools.uv_pin()["url"]}
        target = offline_tools.managed_uv(self.data)
        with patch.object(downloads, "_uv", return_value=(pin, asset)):
            result = downloads.install_uv(self.root, self.data, archive=path)
            self.assertEqual(result["source"], "archive")
            self.assertEqual(target.read_bytes(), self.body)
            self.assertFalse(list(self.root.rglob("ignored")))
            target.write_bytes(b"altered")
            self.assertEqual(downloads.install_uv(self.root, self.data)["source"], "cache")
            self.assertEqual(target.read_bytes(), self.body)
            self.assertEqual(downloads.install_uv(self.root, self.data)["source"], "installed")
            target.write_bytes(b"old")
            pin["exe_sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                downloads.install_uv(self.root, self.data)
            self.assertEqual(target.read_bytes(), b"old")

    def test_invalid_managed_executable_is_never_probed(self):
        path = offline_tools.managed_uv(self.data)
        path.parent.mkdir(parents=True)
        path.touch()
        with patch.object(offline_tools, "_run") as run, self.assertRaisesRegex(ValueError, "checksum"):
            offline_tools.resolve(self.root, python=path, data=self.data)
        run.assert_not_called()
