"""Device preferences belong to the launcher, separate from model settings."""
import subprocess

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
}


def _path(data, variant):
    name = "hybrid-profile.json" if variant == "cpu" else f"hybrid-{variant}-profile.json"
    return data / "state" / name


def supports_precision(plugin):
    return all((plugin / "hybrid" / name).is_file() for name in ("policy.py", "precision.py"))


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
