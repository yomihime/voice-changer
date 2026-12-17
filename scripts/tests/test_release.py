"""Signed preview migration and integrity tests. No production private key needed."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature

from scripts import build_desktop as desktop, release


class ReleaseTests(unittest.TestCase):
    def test_pinned_alpha_requires_exact_catalog_and_both_archives(self):
        with tempfile.TemporaryDirectory() as folder:
            index = Path(folder) / "desktop.json"
            index.write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "original Alpha"):
                desktop.bootstrap_alpha(index)
            items = {}
            for engine in ("vcc", "rvc-official"):
                path = index.with_name(engine + ".zip")
                path.write_bytes(engine.encode())
                items[engine] = dict(name=path.name, size=path.stat().st_size, sha256=desktop.sha(path.read_bytes()))
            index.write_bytes(desktop.encode(dict(components=items)))
            with patch.object(desktop, "ALPHA1_SHA256", desktop.sha(index.read_bytes())):
                self.assertEqual(desktop.bootstrap_alpha(index)["components"], items)
                path.write_bytes(b"x" * path.stat().st_size)
                with self.assertRaisesRegex(ValueError, "archive"):
                    desktop.bootstrap_alpha(index)

    def test_verifier_only_accepts_signed_payload(self):
        key = desktop.rsa.generate_private_key(public_exponent=65537, key_size=3072)
        data = {"version": "0.2.0-beta"}
        message = json.loads(desktop.signed(data, key))
        self.assertEqual(desktop.verified_payload(message, key.public_key()), data)
        with self.assertRaises(ValueError):
            desktop.verified_payload(dict(message, unsignedAlpha=True), key.public_key())
        message["payload"] = desktop.b64(b"{}")
        with self.assertRaises(InvalidSignature):
            desktop.verified_payload(message, key.public_key())

    def test_public_verifier_and_private_key_location(self):
        public = desktop.serialization.load_pem_public_key(release.PUBLIC.read_bytes())
        self.assertGreaterEqual(public.key_size, 3072)
        with self.assertRaises(ValueError):
            desktop.init_release_key(desktop.ROOT / "no-key.dpapi")
