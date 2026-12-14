"""Local diagnostics, called only from background tasks. No Qt or inference imports."""

import atexit
import ctypes
from functools import lru_cache
from importlib import metadata
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from .i18n import Message
from .runtime import probe_endpoint


@lru_cache(maxsize=1)
def _nvml():
    if sys.platform != "win32":
        return None
    try:
        driver = ctypes.WinDLL(str(Path(os.environ["SystemRoot"]) / "System32/nvml.dll"))
        if driver.nvmlInit_v2() == 0:
            atexit.register(driver.nvmlShutdown)
            return driver
    except (AttributeError, OSError, KeyError):
        pass
    return None


def _gpu():
    """Physical NVIDIA GPU 0, not necessarily the selected CUDA device."""
    driver = _nvml()
    handle = ctypes.c_void_p()
    if not driver or driver.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)):
        return None, None, ""
    name = ctypes.create_string_buffer(128)
    driver.nvmlDeviceGetName(handle, name, len(name))
    rates = (ctypes.c_uint * 2)()  # gpu, memory controller
    memory = (ctypes.c_ulonglong * 3)()  # total, free, used
    load = None if driver.nvmlDeviceGetUtilizationRates(handle, rates) else rates[0]
    usage = None if driver.nvmlDeviceGetMemoryInfo(handle, memory) else (memory[2], memory[0])
    return load, usage, name.value.decode(errors="replace")


def sample_system():
    cpu = ram = gpu = vram = None
    name = ""
    try:
        import psutil
        cpu = psutil.cpu_percent(interval=.1)
        mem = psutil.virtual_memory()
        ram = mem.total - mem.available, mem.total
    except (ImportError, OSError, RuntimeError):
        pass
    try:
        gpu, vram, name = _gpu()
    except (AttributeError, OSError, ValueError):
        pass

    def usage(pair):
        if not pair or not pair[1]:
            return None, ""
        used, total = pair
        return used / total * 100, f"{used / 2**30:.1f} / {total / 2**30:.1f} GiB"

    return name, ((cpu, "处理器利用率"), usage(ram), (gpu, "NVIDIA GPU 0"), usage(vram))


def repair_available(root):
    return (not (root / ".runtime/portable/python.exe").is_file()
            and (root / ".runtime/uv/uv.exe").is_file()
            and Path(sys.prefix).resolve() == (root / ".venv").resolve()
            and sys.version_info[:2] == (3, 12))


def scan_environment(root, native):
    """Check distribution metadata and file presence, never load a user's models."""
    server = root / "server"
    weights = server / "pretrain"
    upstream = weights / "rvc-upstream-hubert-base"
    results = [("Python", sys.version_info[:2] == (3, 12), Message("{0}  ·  需要 3.12", sys.version.split()[0]))]
    locks = (("推理依赖", "windows-cuda.lock"), ("界面依赖", "windows-gui.lock")) if sys.platform == "win32" else ()
    for title, lock in locks:
        path = server / "requirements" / lock
        if not path.is_file():
            results.append((title, False, Message("缺少 {0}，请还原安装文件。", lock)))
            continue
        pins = re.findall(r"^([\w.-]+)==(\S+)", path.read_text("utf-8"), re.MULTILINE)
        issues = []
        for name, expected in pins:
            try:
                actual = metadata.version(name)
                if actual != expected:
                    issues.append(f"{name} {actual} → {expected}")
            except metadata.PackageNotFoundError:
                issues.append(Message("缺少 {0}", name))
        detail = Message("{0} 个固定版本一致", len(pins)) if pins else "未找到固定版本"
        if issues:
            summary = issues[0]
            for issue in issues[1:3]:
                summary = Message("{0}，{1}", summary, issue)
            detail = Message("{0} 项不符  ·  {1}", len(issues), summary)
        results.append((title, bool(pins) and not issues, detail))
    worker = all((server / file).is_file() for file in ("worker.json", "vcc_worker.py"))
    # OnnxContentvec is still a stub. Both standard legacy embedders use this checkpoint.
    legacy = (weights / "hubert_base.pt").is_file()
    pitch = (weights / "rmvpe.pt").is_file()
    official = all((upstream / f).is_file() for f in ("config.json", "preprocessor_config.json", "pytorch_model.bin"))
    results.extend([
        ("Worker 入口", worker, "已找到清单与入口" if worker else "请还原 worker.json 与 vcc_worker.py"),
        ("Legacy 权重", legacy and pitch, Message(
            "{0}  ·  {1}", Message("已找到 hubert_base.pt" if legacy else "缺少 hubert_base.pt"),
            Message("已找到 RMVPE" if pitch else "缺少 rmvpe.pt"),
        )),
        ("Official 权重", official, "已找到 HuBERT 文件" if official else "可选  ·  缺少完整的 rvc-upstream-hubert-base"),
        ("C++ 客户端", bool(native), "已找到可执行文件" if native else "可选  ·  请单独构建，或使用网页版"),
    ])
    return results


def run_diagnostic(root, port, repair=False):
    if probe_endpoint(port, host_first=True).kind != "Closed":
        raise RuntimeError("端口仍在使用。请先停止服务，再执行验证或修复。")
    if repair and not repair_available(root):
        raise RuntimeError("仅支持带 uv 的源码虚拟环境。便携版请重新解压完整服务包。")
    command = [sys.executable, "-B", "-u", str(root / "scripts/manage.py"), "repair" if repair else "check"]
    with tempfile.TemporaryFile() as report:
        code = subprocess.call(
            command, cwd=root, stdout=report, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env={**os.environ, "PYTHONUTF8": "1", "VC_GUI_DIAGNOSTIC": "1", "UV_CACHE_DIR": str(root / ".runtime/cache")},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        report.seek(max(0, report.seek(0, os.SEEK_END) - 16384))
        output = report.read().decode("utf-8", errors="replace").strip()
    return code == 0, output
