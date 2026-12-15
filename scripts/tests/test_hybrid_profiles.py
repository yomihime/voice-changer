import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import hybrid_profiles as profiles, offline, vcctl


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.plugin = self.data / "plugin/payload"
        self.plugin.mkdir(parents=True)
        self.enterContext(patch.object(offline, "active", return_value=self.plugin))
        self.receipt()

    def receipt(self, engine="rvc-hybrid", profile="cpu"):
        (self.plugin.parent / "receipt.json").write_text(json.dumps(dict(engine_id=engine, profile=profile)))

    def test_profile_selection_is_per_distribution_and_host(self):
        profiles.set_profile(self.data, "cpu-compact")
        with self.assertRaises(ValueError):
            profiles.set_profile(self.data, "cuda")
        self.receipt(profile="cuda")
        with patch.object(profiles, "_check_device"):
            profiles.set_profile(self.data, "cuda-vec")
        self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_PROFILE"], "cuda-vec")
        self.receipt()
        with patch.dict(os.environ, VC_HYBRID_SLOT="8", VC_HYBRID_PROFILE="cuda", VC_HYBRID_FALLBACK="cpu"):
            env = vcctl._env(self.data, self.plugin)
            self.assertEqual(env["VC_HYBRID_PROFILE"], "cpu-compact")
            self.assertNotIn("VC_HYBRID_SLOT", env)
            self.assertNotIn("VC_HYBRID_FALLBACK", env)
            self.receipt("vcc")
            self.assertNotIn("VC_HYBRID_PROFILE", vcctl._env(self.data, self.plugin))
            with self.assertRaises(ValueError):
                profiles.set_profile(self.data, "cpu")

    def test_device_failure_lock_and_repair(self):
        profiles.set_profile(self.data, "ort")
        with patch.object(profiles, "_check_device", side_effect=RuntimeError("unavailable")):
            with self.assertRaises(RuntimeError):
                profiles.set_profile(self.data, "npu")
        if os.name == "nt":
            with offline.lock(self.data), self.assertRaises(RuntimeError):
                profiles.set_profile(self.data, "cpu")
        self.assertEqual(profiles.details(self.data)["hybrid_profile"], "ort")
        (self.data / "state/hybrid-profile.json").write_bytes(b"{")
        self.assertTrue(profiles.details(self.data)["hybrid_profile_invalid"])
        self.assertNotIn(profiles.details(self.data)["hybrid_profile"], profiles.BASE)
        with self.assertRaises(ValueError):
            vcctl._env(self.data, self.plugin)
        args = vcctl._parser().parse_args(["engines", "profile", "cpu", "--data-dir", str(self.data)])
        self.assertEqual(vcctl._execute(args)["hybrid_profile"], "cpu")
        self.assertFalse(profiles.details(self.data)["hybrid_profile_invalid"])

    def test_no_auto_fallback_to_gpu_or_worker_import_in_host(self):
        with patch.object(offline, "worker_python", return_value=self.plugin / "python.exe"):
            cmd = vcctl._command(self.data, self.plugin, 18888, "test")
        self.assertEqual(cmd[cmd.index("--plugin-dir") + 1], str(self.plugin / "hybrid"))
        self.assertEqual(vcctl._env(self.data, self.plugin)["VC_HYBRID_PROFILE"], "cpu")
