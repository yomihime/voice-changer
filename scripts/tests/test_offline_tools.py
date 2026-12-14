"""Offline resolver and isolated uv installation tests. No package downloads."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import offline_tools as tools


ROOT = Path(__file__).resolve().parents[2]
HASH = "--hash=sha256:" + "a" * 64


def make_wheel(folder, dependency=""):
    path = folder / "vc_offline_test-1.0-py3-none-any.whl"
    info = "vc_offline_test-1.0.dist-info"
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr("vc_offline_test/__init__.py", "VALUE = 42\n")
        wheel.writestr(f"{info}/METADATA", "Metadata-Version: 2.1\nName: vc-offline-test\n"
                       "Version: 1.0\n" + (f"Requires-Dist: {dependency}\n" if dependency else ""))
        wheel.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr(f"{info}/RECORD", "".join(f"{name},,\n" for name in [*wheel.namelist(), f"{info}/RECORD"]))
    return hashlib.sha256(path.read_bytes()).hexdigest()


class OfflineTools(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve() / "launcher 空"
        self.root.mkdir()
        self.lock = self.root / "test.lock"

    def test_tool_pins_match_windows_bootstrap(self):
        versions = json.loads((ROOT / "scripts/runtime-versions.json").read_text(encoding="utf-8"))
        self.assertEqual((tools.PYTHON, tools.UV), (versions["python"], versions["uv"]["version"]))

    def test_exact_pins_with_comments_and_continuations(self):
        self.lock.write_text(f"# lock\nA_B==2.0+cu130 \\\n  {HASH} \\\n  {HASH.replace('a' * 64, 'b' * 64)}\n  # via demo\n")
        self.assertEqual(tools.locked_hashes(self.lock), {("a-b", "2.0+cu130"): {"a" * 64, "b" * 64}})
        actual = tools.locked_hashes(ROOT / "server/requirements/windows-cuda.lock")
        self.assertIn("torch", {key[0] for key in actual})

    def test_reject_other_requirement_sources_and_ambiguous_syntax(self):
        for bad in ("", "pkg==1", "foo>=1", "--no-binary :all:", "-r ../more", "--find-links local",
                    "pkg @ file:///external.whl", "https://host/file.whl", "../package", "pkg==1 --no-hashes",
                    "pkg==1 " + HASH + " \\", "pkg==1 " + HASH + "\nPkg==2 " + HASH):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.lock.write_text(bad)
                tools.locked_hashes(self.lock)

    def test_no_path_lookup_or_implicit_relative_paths(self):
        exe = self.root / "python.exe"
        exe.touch()
        with patch.dict(os.environ, PATH=str(self.root)), patch.object(tools, "_run") as run:
            for python in (None, Path("python.exe"), self.root / "missing.exe"):
                with self.assertRaisesRegex(ValueError, "--python"):
                    tools.resolve(self.root, python=python)
            with self.assertRaisesRegex(ValueError, "--uv"):
                tools.resolve(self.root, python=exe)
            run.assert_not_called()

    def test_managed_precedence_and_version_checks(self):
        runtime = self.root / "_runtime"
        runtime.mkdir()
        python, uv = runtime / "python.exe", runtime / "uv.exe"
        python.touch()
        uv.touch()
        good = "cpython 3.12.14 win32 win-amd64"
        with patch.object(tools, "_run", side_effect=[good, "uv 0.12.7 (build)"]):
            resolved = tools.resolve(self.root, self.root / "external", self.root / "other")
            self.assertEqual(resolved["python"], str(python))
            self.assertEqual(resolved["uv"], str(uv))
            self.assertEqual(resolved["uv_source"], "managed")
            self.assertEqual(resolved, json.loads(json.dumps(resolved)))
        for output in ([good.replace("14", "13")], [good.replace("amd64", "arm64")],
                       [good.replace("cpython", "pypy")], [good, "uv 0.12.70"]):
            with patch.object(tools, "_run", side_effect=output), self.assertRaises(ValueError):
                tools.resolve(self.root)
        uv.unlink()
        external = self.root / "external.exe"
        external.touch()
        with patch.object(tools, "_run", side_effect=[good, "uv 0.12.7"]):
            mixed = tools.resolve(self.root, uv=external)
            self.assertEqual((mixed["python_source"], mixed["uv_source"]), ("managed", "explicit"))


@unittest.skipUnless(os.name == "nt" and (ROOT / ".runtime/uv/uv.exe").exists()
                     and (ROOT / f".runtime/python/cpython-{tools.PYTHON}-windows-x86_64-none/python.exe").exists(),
                     "requires the managed Windows Python and uv")
class UvIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = tools.resolve(ROOT)

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.wheels = self.root / "wheels 空"
        self.wheels.mkdir()
        self.lock = self.root / "requirements.lock"
        self.destination = self.root / "venv 私有"
        self.prepare()

    def prepare(self, dependency=""):
        digest = make_wheel(self.wheels, dependency)
        self.lock.write_text(f"vc-offline-test==1.0 \\\n  --hash=sha256:{digest}\n")

    def test_offline_assembly_ignores_external_targets_and_isolated_import_succeeds(self):
        explicit = tools.resolve(self.root, Path(self.tools["python"]), Path(self.tools["uv"]))
        self.assertEqual((explicit["python_source"], explicit["uv_source"]), ("explicit", "explicit"))
        external = self.root / "external"
        with patch.dict(os.environ, UV_TARGET=str(external), UV_SYSTEM_PYTHON="true", UV_VENV_SEED="true",
                        UV_CONFIG_FILE=str(external), UV_NO_BINARY="true", UV_PROJECT_ENVIRONMENT=str(external)):
            tools.assemble(explicit, self.wheels, self.lock, self.destination)
        self.assertFalse(external.exists())
        python = self.destination / "Scripts/python.exe"
        result = subprocess.check_output([python, "-I", "-B", "-c",
                                          "import vc_offline_test as t, sys; print(t.VALUE, sys.prefix != sys.base_prefix)"],
                                         creationflags=tools.HIDDEN)
        self.assertEqual(result.strip(), b"42 True")
        with self.assertRaises(FileExistsError):
            tools.assemble(explicit, self.wheels, self.lock, self.destination)
        self.assertTrue(python.is_file())

    def test_missing_wheel_fails_even_with_external_find_links(self):
        other = self.root / "other"
        self.wheels.rename(other)
        self.wheels.mkdir()
        with patch.dict(os.environ, UV_FIND_LINKS=str(other)), self.assertRaisesRegex(RuntimeError, "vc-offline-test"):
            tools.assemble(self.tools, self.wheels, self.lock, self.destination)

    def test_incorrect_wheel_hash_fails(self):
        self.lock.write_text(f"vc-offline-test==1.0 {HASH}")
        with self.assertRaisesRegex(RuntimeError, "(?i)hash"):
            tools.assemble(self.tools, self.wheels, self.lock, self.destination)

    def test_unlocked_transitive_dependency_fails(self):
        self.prepare("unlocked-package==1")
        with self.assertRaisesRegex(RuntimeError, "unlocked-package"):
            tools.assemble(self.tools, self.wheels, self.lock, self.destination)

    def test_wheel_metadata_cannot_introduce_another_source(self):
        outside = self.root / "private" / "not_in_lock-1.0-py3-none-any.whl"
        self.prepare(f"not-in-lock @ {outside.as_uri()}")
        with self.assertRaisesRegex(RuntimeError, "not-in-lock.*not installed"):
            tools.assemble(self.tools, self.wheels, self.lock, self.destination)

    def test_changed_tool_or_source_archive_fails_before_creation(self):
        with self.assertRaisesRegex(ValueError, "tool changed"):
            tools.assemble(dict(self.tools, uv_sha256="0" * 64), self.wheels, self.lock, self.destination)
        (self.wheels / "sdist.tar.gz").touch()
        with self.assertRaisesRegex(ValueError, "regular wheels"):
            tools.assemble(self.tools, self.wheels, self.lock, self.destination)
        self.assertFalse(self.destination.exists())
