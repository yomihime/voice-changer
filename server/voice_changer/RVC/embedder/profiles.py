"""VCClient slot identifiers. Paths are resolved exclusively by the Worker."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Profile:
    kind: str
    layer: int
    project: bool
    path: Path
    channels: int


def resolve(params, key, channels):
    if channels not in (256, 768) or not isinstance(key, str):
        return None
    base = Path(params.hubert_base).parent
    if key == "contentvec":
        return Profile("contentvec", 9 if channels == 256 else 12, channels == 256,
                       Path(params.content_vec_500_onnx), channels)
    if key == "whisper":
        return Profile("whisper", 0, False, Path(params.whisper_tiny), 768)
    if key in APPLIO:
        return Profile("applio", 12, False, base / key, 768)
    if key not in HUBERT:
        return None
    jp = "japanese" in key
    project = key.endswith("_l9fp")
    return Profile("hubert-base-japanese" if jp else "hubert_base", 9 if project else 12,
                   project, Path(params.hubert_base_jp if jp else params.hubert_base), 256 if project else 768)


HUBERT = ("hubert_base_l9fp", "hubert_base_l12", "hubert_base_japanese_l9fp", "hubert_base_japanese_l12")
APPLIO = tuple(f"applio_{lang}_hubert_base_l12" for lang in ("japanese", "chinese", "korean"))
KEYS = (*HUBERT[:2], "contentvec", *HUBERT[2:], "whisper", *APPLIO)


def available(profile):
    if profile.kind == "applio":
        return all((profile.path / f).is_file() for f in ("config.json", "model.safetensors"))
    return profile.path.is_file()


def options(params, channels):
    choices = []
    for key in KEYS:
        profile = resolve(params, key, channels)
        if profile and profile.channels == channels and available(profile):
            choices.append(key)
    return choices
