from pathlib import Path

from voice_changer.RVC.backend.base import RvcBackend, RvcBackendConfig
from voice_changer.RVC.backend.exceptions import RvcBackendConfigError


def create_rvc_backend(kind: str, config: RvcBackendConfig) -> RvcBackend:
    # Hybrid is reserved in hybrid.py, not a selectable or implemented backend.
    if kind == "legacy":
        if Path(__file__).with_name("rvcn.dll").is_file():
            from voice_changer.RVC.backend.native import NativeRvcBackend, compatible
            if compatible(config.slot):
                return NativeRvcBackend(config)
        from voice_changer.RVC.backend.legacy import LegacyRvcBackend

        return LegacyRvcBackend(config)
    if kind == "official":
        from voice_changer.RVC.backend.upstream import UpstreamRvcBackend

        return UpstreamRvcBackend(config)
    raise RvcBackendConfigError(f"Unknown RVC backend: {kind!r}")
