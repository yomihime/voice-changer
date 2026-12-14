"""Per-launcher download settings. Source selection never changes artifact identity."""
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

# The first entry of each family is the default. Index mirrors are not release CDNs.
PYPI = {
    "official": "https://pypi.org/simple/",
    "tuna": "https://pypi.tuna.tsinghua.edu.cn/simple/",
    "ustc": "https://mirrors.ustc.edu.cn/pypi/simple/",
    "aliyun": "https://mirrors.aliyun.com/pypi/simple/",
    "sjtu": "https://mirrors.sjtug.sjtu.edu.cn/pypi/web/simple/",
    "kakao": "https://mirror.kakao.com/pypi/simple/",
}
PYTHON = {
    "official": "https://releases.astral.sh/github/python-build-standalone/releases/download/",
    "github": "https://github.com/astral-sh/python-build-standalone/releases/download/",
    "ustc": "https://mirrors.ustc.edu.cn/github-release/astral-sh/python-build-standalone/",
    "nju": "https://mirror.nju.edu.cn/github-release/astral-sh/python-build-standalone/",
}
UV = {
    "official": "https://github.com/astral-sh/uv/releases/download/",
    "astral": "https://releases.astral.sh/github/uv/releases/download/",
}
SOURCES = {"uv": UV, "python": PYTHON, "pypi": PYPI}
MODES = ("system", "direct", "proxy")


@dataclass(frozen=True)
class Network:
    uv: str = "official"
    python: str = "official"
    pypi: str = "official"
    mode: str = "system"
    proxy: str = ""

    def __post_init__(self):
        if self.mode not in MODES or not isinstance(self.proxy, str):
            raise ValueError("Invalid network settings")
        for family, choices in SOURCES.items():
            if getattr(self, family) not in choices:
                raise ValueError(f"Unknown {family} download source")
        if self.proxy:
            try:
                url = urlsplit(self.proxy)
                if (url.scheme not in ("http", "https") or not url.hostname or not url.port
                        or url.username is not None or url.path not in ("", "/") or url.query
                        or url.fragment or "\\" in self.proxy or any(c.isspace() for c in self.proxy)):
                    raise ValueError()
            except ValueError:
                raise ValueError("Expected a proxy such as http://127.0.0.1:7890 without credentials") from None

    def client_options(self):
        if self.mode == "proxy":
            if not self.proxy:
                raise ValueError("Proxy-only downloads require a proxy address")
            # One explicit transport, including redirects and retries. No NO_PROXY bypass.
            return {"proxy": self.proxy, "trust_env": False}
        return {"trust_env": self.mode == "system"}

    def release_url(self, kind, url):
        mapping = SOURCES[kind]
        if not url.startswith(mapping["official"]):
            raise ValueError("Unexpected release URL")
        return mapping[getattr(self, kind)] + url.removeprefix(mapping["official"])

    def override(self, family, source=None, proxy=None, proxy_only=False):
        changes = {family: source} if source is not None else {}
        if proxy is not None:
            changes["proxy"] = proxy
        if proxy is not None or proxy_only:
            changes["mode"] = "proxy"
        return replace(self, **changes)


def settings_path(data: Path):
    return data / "state" / "downloads.json"


def load(data):
    try:
        raw = settings_path(data).read_bytes()
    except FileNotFoundError:
        return Network()
    try:
        obj = json.loads(raw)
        if not isinstance(obj, dict) or obj.keys() != Network.__dataclass_fields__.keys():
            raise ValueError()
        return Network(**obj)
    except (ValueError, TypeError):
        # Invalid preferences must never silently disable proxy-only mode.
        raise ValueError("Invalid download preferences. Reconfigure download settings.") from None


def save(data, network):
    path = settings_path(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(json.dumps(asdict(network), indent=2).encode())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
