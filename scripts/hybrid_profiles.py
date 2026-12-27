"""Device preferences belong to the launcher, separate from model settings."""
import os
import re
import subprocess
import sys

if __package__:
    from . import offline
else:
    import offline

BASE = ("cpu", "cpu-compact", "ort", "npu", "npu-vec", "npu-f0", "npu-decoder")
CUDA = ("cuda", "cuda-vec", "cuda-all")
VARIANTS = {
    "cpu": BASE,
    "cuda": BASE + CUDA,
    "ov-only": ("cpu",),
    "ort-only": ("ort",),
    "cuda-only": ("ort", "cuda-all"),
    "rtx-only": ("cuda-all",),
    "torch-cuda": ("cuda-all",),
    "torch-ort": ("cuda-all", "ort"),
    "torch-ov": ("cuda-all", "cpu"),
    "torch-all": ("cuda-all",) + BASE + ("cuda", "cuda-vec"),
}
VARIANTS.update({key: VARIANTS[base] for key, base in offline.HYBRID_RTX_VARIANTS.items()})


def _path(data, variant):
    name = "hybrid-profile.json" if variant == "cpu" else f"hybrid-{variant}-profile.json"
    return data / "state" / name


def supports_precision(plugin):
    return all((plugin / "hybrid" / name).is_file() for name in ("policy.py", "precision.py"))


def supports_pitch_batch(plugin):
    return _feature(plugin, "pitch_batch")


def supports_cpu_policy(plugin):
    return _feature(plugin, "cpu_policy")


def supports_front_bank(plugin):
    return _feature(plugin, "front_bank") and all((plugin / name).is_file() for name in offline.HYBRID_BANK_FILES)


def supports_rtx_fast(plugin):
    return _feature(plugin, "rtx_fast")


def _feature(plugin, key):
    """Older engines do not advertise these optional controls."""
    path = plugin / "hybrid/worker.json"
    try:
        with path.open("rb") as stream:
            raw = stream.read(65537)
        return len(raw) <= 65536 and offline._json(raw).get(key) is True
    except (OSError, ValueError):
        return False


def _cpu_sets(rows, mask):
    """Order allowed CPUs by physical core, efficiency tier and cache locality."""
    from collections import Counter

    classes = sorted({tier for _, _, tier, _ in rows}, reverse=True)
    names = {2: ("p", "e"), 3: ("p", "e", "lpe")}.get(len(classes), ())
    domains = {cache for _, _, _, cache in rows}
    groups = {"auto": []}
    seen = set()
    for logical, core, tier, cache in sorted(rows):
        if not (mask & (1 << logical)):
            continue
        item = (core in seen, -tier, cache, logical)
        seen.add(core)
        groups["auto"].append(item)
        if names:
            groups.setdefault(names[classes.index(tier)], []).append(item)
        if len(domains) > 1:
            groups.setdefault(f"llc{cache}", []).append(item)

    def ordered(group):
        # A partial process affinity can leave a small fragment of the
        # first cache. Prefer the largest intact pool within each tier.
        capacity = Counter((tier, cache) for smt, tier, cache, _ in group if not smt)

        def rank(item):
            smt, tier, cache, logical = item
            return smt, tier, -capacity[tier, cache], cache, logical

        return [item[-1] for item in sorted(group, key=rank)]

    return {key: ordered(group) for key, group in groups.items() if group}


def cpu_sets():
    if sys.platform != "win32":
        return {}
    import ctypes as ct
    import struct

    try:
        api = ct.WinDLL("kernel32", use_last_error=True)
        # Process masks are group-local. Do not guess on multi-group systems.
        if api.GetActiveProcessorGroupCount() != 1:
            return {}
        proc = ct.c_void_p(-1)
        mask, system = ct.c_size_t(), ct.c_size_t()
        if not api.GetProcessAffinityMask(proc, ct.byref(mask), ct.byref(system)):
            return {}
        size = ct.c_ulong()
        api.GetSystemCpuSetInformation(None, 0, ct.byref(size), proc, 0)
        if not size.value:
            return {}
        buf = ct.create_string_buffer(size.value)
        if not api.GetSystemCpuSetInformation(buf, size, ct.byref(size), proc, 0):
            return {}
        rows = []
        pos = 0
        while pos < size.value:
            length, kind = struct.unpack_from("<II", buf, pos)
            if length < 8 or length > size.value - pos:
                return {}
            if kind == 0 and length >= 20:
                group, idx, core, cache, tier, flags = struct.unpack_from("<HBBBxBB", buf, pos + 12)
                if not group and flags & 6 != 2:  # exclude sets reserved for another process
                    rows.append((idx, core, tier, cache))
            pos += length
        return _cpu_sets(rows, mask.value)
    except (OSError, AttributeError, struct.error):
        return {}


def cpu_options(native):
    count = str(os.environ.get("VC_HYBRID_CPU_THREADS", native.get("cpuThreads", 0)))
    family = os.environ.get("VC_HYBRID_CPU_CORES", native.get("cpuCores", "auto"))
    if not (count.isascii() and count.isdecimal() and len(count) <= 2 and int(count) <= 64):
        raise ValueError("Hybrid CPU threads must be 0 (auto) or 1–64")
    if not isinstance(family, str) or not re.fullmatch(r"auto|p|e|lpe|llc[0-9]{1,3}", family):
        raise ValueError("Invalid Hybrid CPU core class")
    n = int(count)
    if not n and family == "auto":
        return {}
    pools = cpu_sets()
    if family != "auto" and family not in pools:
        raise ValueError("CPU core class or cache group unavailable. Select Auto in Hybrid CPU settings.")
    env = {}
    if pools:
        selected = pools[family][:n or None]
        env["VC_HYBRID_CPU_MASK"] = str(sum(1 << i for i in selected))
        if n:
            n = len(selected)
    if n:
        env["VC_HYBRID_CPU_THREADS"] = str(n)
    return env


def check_fixed_policy(profile, native):
    """A fixed profile must still satisfy the server's stage limits."""
    mask = native["policy"]
    if len(mask) != 3 or not set(mask) <= set("123"):
        raise ValueError("Invalid saved Hybrid device policy")
    route = {"cuda": "112", "cuda-vec": "212", "cuda-all": "222"}.get(profile, "111")
    if profile.startswith("npu"):
        if native.get("npu") is not True:
            raise ValueError("Hybrid NPU is disabled by the server policy")
        route = {"npu": "---", "npu-vec": "-11", "npu-f0": "1-1", "npu-decoder": "11-"}[profile]
    if any(need != "-" and allow not in ("3", need) for need, allow in zip(route, mask)):
        raise ValueError("Fixed Hybrid profile conflicts with the server policy")


def details(data, *, cuda=None, variant=None):
    if variant is None and cuda is None:
        plugin = offline.active(data)
        variant = offline.hybrid_variant(plugin) if plugin else None
    variant = variant or ("cuda" if cuda else "cpu")
    choices = VARIANTS[variant]
    raw = offline._read(_path(data, variant))
    try:
        profile = offline._json(raw).get("profile") if raw is not None else "auto"
    except ValueError:
        profile = None
    saved = profile != "auto"
    if not saved:
        profile = choices[0]
    return dict(hybrid_profile=profile if profile in choices else "—", hybrid_profiles=list(choices),
                hybrid_profile_invalid=profile not in choices, hybrid_profile_saved=saved)


def _check_device(plugin, profile):
    if profile.startswith("npu"):
        check = "import openvino as ov; print(int(any(d.split('.')[0]=='NPU' for d in ov.Core().available_devices)))"
    elif profile == "cuda-all" and offline.hybrid_variant(plugin) == "rtx-only":
        check = (f"import sys;sys.path.insert(0,{str(plugin.resolve())!r});"
                 "from hybrid.policy import standalone_devices;print(int(bool(standalone_devices())))")
    elif profile == "cuda-all" and offline.hybrid_variant(plugin) in offline.HYBRID_TORCH_VARIANTS:
        check = "import torch; print(int(bool(torch.version.cuda) and torch.cuda.is_available()))"
    elif profile in CUDA:
        check = "import onnxruntime as ort; print(int('CUDAExecutionProvider' in ort.get_available_providers()))"
    else:
        return
    result = subprocess.run([str(offline.worker_python(plugin)), "-I", "-B", "-c", check],
                            capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode or result.stdout.strip() != b"1":
        raise RuntimeError(f"Hybrid device or provider unavailable: {profile}")


def set_profile(data, profile):
    with offline.lock(data):
        plugin = offline.active(data)
        if not plugin or offline.engine_id(plugin) != "rvc-hybrid":
            raise ValueError("Select RVC Hybrid first")
        variant = offline.hybrid_variant(plugin)
        if profile != "auto" and profile not in VARIANTS[variant]:
            raise ValueError("Unsupported profile for this Hybrid package")
        _check_device(plugin, profile)
        offline._save(_path(data, variant), dict(profile=profile))
        return details(data, variant=variant)
