"""Exercise the exported kit outside the checkout with isolated imports."""
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

import soundfile as sf

from scripts import build_scorekit
from scoring import score_kit, score_voice, test_protocol
from scripts import score_voice as legacy


def load_tests(loader, tests, pattern):
    tests.addTests(loader.loadTestsFromModule(test_protocol))
    return tests


class ScoreKit(unittest.TestCase):
    def test_single_implementation(self):
        self.assertIs(legacy.acoustic, score_voice.acoustic)
        self.assertIs(legacy.timing, score_voice.timing)
        self.assertIs(legacy.cost, score_voice.cost)

    def test_isolated_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with zipfile.ZipFile(build_scorekit.build(root / "kit.zip")) as archive:
                self.assertEqual(set(archive.namelist()), {"LICENSE", *build_scorekit.SOURCES, *build_scorekit.GUIDES, *build_scorekit.REFERENCE})
                for name in archive.namelist():
                    self.assertEqual(archive.read(name), (build_scorekit.ROOT / name).read_bytes())
                archive.extractall(root / "闊冲０ kit")
            cli = [sys.executable, "-IB", root / "闊冲０ kit" / "score_kit.py"]
            result = subprocess.run([*cli, "--demo", "--output", "score.json"], cwd=root,
                                    capture_output=True, check=True)
            report = json.loads(result.stdout)
            self.assertEqual(report, json.loads((root / "score.json").read_bytes()))
            self.assertTrue(report["demo"])
            self.assertAlmostEqual(report["voice"], 98.7457, delta=0.02)
            self.assertEqual(report["protocol"], 2)
            self.assertIn("numpyVersion", report)
            self.assertNotIn("performance", report)
            self.assertNotIn("p95_ms", report)
            source, target, candidate = score_kit.demo()
            for name, pcm in zip(("dry", "target", "out"), (source, target, candidate)):
                sf.write(root / (name + ".wav"), pcm, 48000, subtype="FLOAT")
            result = subprocess.run([*cli, "dry.wav", "out.wav", "--output", "pair.csv",
                                     "--gmac", "50"], cwd=root, capture_output=True, check=True)
            pair = json.loads(result.stdout)
            self.assertEqual(pair["mode"], "pair")
            self.assertNotIn("targetSha256", pair)
            self.assertEqual(pair["candidateSha256"], hashlib.sha256((root / "out.wav").read_bytes()).hexdigest())
            self.assertEqual(pair["performance"], 200)
            with (root / "pair.csv").open(encoding="utf-8-sig", newline="") as stream:
                line = next(csv.DictReader(stream))
                self.assertEqual(float(line["preservation"]), pair["preservation"])
                self.assertNotIn("voice", line)
            reference = json.loads(subprocess.check_output([*cli, "dry.wav", "target.wav", "out.wav",
                                                            "--aligned-target"], cwd=root))
            self.assertEqual(reference["mode"], "reference")
            self.assertAlmostEqual(reference["contour"], pair["contour"])
            self.assertAlmostEqual(reference["rhythm"], pair["rhythm"])
            self.assertIn("voice", reference)
            self.assertIn("targetSha256", reference)
            generate = [sys.executable, "-ISB", cli[-1].with_name("voice_reference.py")]
            subprocess.run([*generate, "--help"], cwd=root, capture_output=True, check=True)
            original = (root / "target.wav").read_bytes()
            for name in ("target.wav", "missing.wav"):
                bad = subprocess.run([*generate, "dry.wav", "model.pth", "pretrain", name],
                                     cwd=root, capture_output=True)
                self.assertEqual(bad.returncode, 2)
            self.assertEqual(original, (root / "target.wav").read_bytes())
            self.assertFalse((root / "missing.wav").exists())
            for args in (["dry.wav", "out.wav", "--aligned-target"], ["--demo", "--mac", "1"], ["one.wav"], ["--demo", "--output", "out.wav"]):
                with self.subTest(args=args):
                    invalid = subprocess.run([*cli, *args], cwd=root, capture_output=True)
                    self.assertEqual(invalid.returncode, 2)
