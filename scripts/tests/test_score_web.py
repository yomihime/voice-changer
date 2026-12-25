"""Regression checks for the local Score Kit UI and its standalone reports."""
import http.client
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile

from scoring import score_web
from scripts import build_scorekit


class WebTests(unittest.TestCase):
    def test_bounded_upload(self):
        with tempfile.TemporaryDirectory() as d:
            directory = Path(d)
            for invalid in ({"../source": 1}, {"model": 1}, {"source": -1},
                            {"source": True}, {"source": 2}, {"source": 1 << 30}):
                with self.assertRaises(ValueError):
                    score_web.receive(io.BytesIO(b"x"), directory, 1, invalid, {"source"})
            self.assertFalse(list(directory.iterdir()))
            files = score_web.receive(io.BytesIO(b"abc"), directory, 3, {"source": 1, "target": 2},
                                      {"source", "target"})
            self.assertEqual(files["target"].read_bytes(), b"bc")

    def test_local_session(self):
        with score_web.make_server() as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def request(method, path, **headers):
                conn = http.client.HTTPConnection(server.address, timeout=10)
                try:
                    conn.request(method, path, headers=headers)
                    r = conn.getresponse()
                    return r.status, r.read()
                finally:
                    conn.close()

            try:
                code, body = request("GET", "/")
                self.assertEqual(code, 200)
                self.assertNotIn(server.key.encode(), body)
                self.assertEqual(request("GET", "/score_web.py")[0], 404)
                key = {"X-Key": server.key, "Origin": "http://" + server.address}
                self.assertEqual(request("POST", "/status")[0], 403)
                for edit in ({"X-Key": "bad"}, {"Host": "foreign"}, {"Origin": "https://foreign"}):
                    self.assertEqual(request("POST", "/status", **(key | edit))[0], 403)
                self.assertEqual(request("POST", "/status", **key)[0], 200)
                self.assertEqual(request("POST", "/score", **key)[0], 400)
                self.assertEqual(request("POST", "/demo", **key)[0], 200)
            finally:
                server.shutdown()
                thread.join(2)

    def test_report_escapes_user_data(self):
        html = score_web.report_html({"slot": "</script><img onerror=1>"}, {})
        self.assertNotIn("<img onerror", html)
        self.assertNotIn('id="form"', html)
        self.assertNotIn("fetch(", html)
        self.assertNotIn("{{", html)

    def test_extracted_cli_html(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with zipfile.ZipFile(build_scorekit.build(root / "kit.zip")) as package:
                package.extractall(root / "kit")
            cli = [sys.executable, "-IB", root / "kit/score_kit.py", "--demo", "--output", "result.html"]
            doc = json.loads(subprocess.check_output(cli, cwd=root))
            text = (root / "result.html").read_text(encoding="utf8")
            data = json.loads(re.search(r'application/json">(.*?)</script>', text).group(1))
            self.assertEqual(doc, data["report"])
            self.assertEqual(set(data["waves"]), {"source", "target", "candidate"})
            self.assertTrue(all(len(wave) == 3000 for wave in data["waves"].values()))
            self.assertNotIn(str(root), text)
            self.assertNotIn("data:audio", text)
            self.assertNotIn("{{", text)
