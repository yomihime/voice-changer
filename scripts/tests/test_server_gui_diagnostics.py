"""Local console checks without installing dependencies or touching hardware."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.server_gui import diagnostics as diag
from scripts.server_gui.runtime import EndpointState


class DiagnosticTests(unittest.TestCase):
    def test_scan_reports_optional_weights_separately_from_bad_pins(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            locks = root / "server/requirements"
            locks.mkdir(parents=True)
            (locks / "windows-cuda.lock").write_text("torch==2.0")
            (locks / "windows-gui.lock").write_text("pyqt6==6.0")
            with patch.object(diag.metadata, "version", side_effect=["1.0", diag.metadata.PackageNotFoundError()]):
                rows = {name: (ok, note) for name, ok, note in diag.scan_environment(root, None)}
            self.assertIn("1.0 → 2.0", rows["推理依赖"][1])
            self.assertIn("缺少 pyqt6", rows["界面依赖"][1])
            self.assertIn("可选", rows["Official 权重"][1])

    def test_diagnostic_rechecks_port_and_rejects_portable_repair(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(diag.subprocess, "call") as run, \
                patch.object(diag, "probe_endpoint") as probe:
            root = Path(folder)
            probe.return_value = EndpointState("TcpOnly", 18888)
            with self.assertRaisesRegex(RuntimeError, "端口"):
                diag.run_diagnostic(root, 18888)
            probe.return_value = EndpointState("Closed", 18888)
            portable = root / ".runtime/portable/python.exe"
            portable.parent.mkdir(parents=True)
            portable.touch()
            with self.assertRaisesRegex(RuntimeError, "便携版"):
                diag.run_diagnostic(root, 18888, True)
            run.assert_not_called()

    def test_legacy_needs_fairseq_weights_even_when_onnx_file_is_present(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            weights = root / "server/pretrain"
            weights.mkdir(parents=True)
            (weights / "content_vec_500.onnx").touch()
            (weights / "rmvpe.pt").touch()
            def legacy_row():
                return next((ok, detail) for name, ok, detail in diag.scan_environment(root, None)
                            if name == "Legacy 权重")
            self.assertEqual(legacy_row(), (False, "缺少 hubert_base.pt  ·  已找到 RMVPE"))
            (weights / "hubert_base.pt").touch()
            self.assertTrue(legacy_row()[0])

    def test_missing_gpu_keeps_cpu_counters(self):
        with patch.object(diag, "_gpu", side_effect=OSError()), \
                patch.dict("sys.modules", {"psutil": unittest.mock.Mock()}):
            import psutil
            psutil.cpu_percent.return_value = 19
            psutil.virtual_memory.return_value = unittest.mock.Mock(total=8000, available=2000)
            name, readings = diag.sample_system()
        self.assertFalse(name)
        self.assertEqual([pair[0] for pair in readings], [19, 75, None, None])
