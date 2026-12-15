"""Device preferences belong to the launcher, separate from model settings."""
import subprocess

if __package__:
    from . import offline
else:
    import offline

BASE = ("cpu", "cpu-compact", "ort", "npu", "npu-vec", "npu-f0", "npu-decoder")
CUDA = ("cuda", "cuda-vec", "cuda-all")


def _path(data, cuda):
    return data / "state" / ("hybrid-cuda-profile.json" if cuda else "hybrid-profile.json")


def details(data, *, cuda=None):
    if cuda is None:
        plugin = offline.active(data)
        cuda = bool(plugin and offline.is_hybrid_cuda(plugin))
    choices = BASE + (CUDA if cuda else ())
    raw = offline._read(_path(data, cuda))
    try:
        profile = offline._json(raw).get("profile") if raw is not None else "cpu"
    except ValueError:
        profile = None
    return dict(hybrid_profile=profile if profile in choices else "—", hybrid_profiles=list(choices),
                hybrid_profile_invalid=profile not in choices)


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
        cuda = offline.is_hybrid_cuda(plugin)
        if profile not in BASE + (CUDA if cuda else ()):
            raise ValueError("Unsupported profile for this Hybrid package")
        _check_device(plugin, profile)
        offline._save(_path(data, cuda), dict(profile=profile))
        return details(data, cuda=cuda)
