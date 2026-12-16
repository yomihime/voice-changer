"""Local-only first Alpha verification. No publishing credentials."""
import argparse
import json
from pathlib import Path
import re
import zipfile

if __package__:
    from . import build_desktop as desktop, offline
else:
    import build_desktop as desktop
    import offline


VERSION = "0.1.0-alpha.1"
ASSETS = "https://github.com/yomihime/voice-changer/releases/download/v" + VERSION + "/"
FEED = "https://raw.githubusercontent.com/yomihime/voice-changer/updates/alpha/windows-x64/desktop.json"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def audit_zip(package):
    names = set(package.namelist())
    require(len(names) == len(package.infolist()) and package.testzip() is None, package.filename)
    for member in names:
        parts = member.replace(chr(92), "/").lower().split("/")
        require(not set(parts).intersection({"..", ".git", ".venv", ".agent-workspace", "agents.md",
                                              "agents.override.md", "model_dir", "stored_setting.json",
                                              "recordings", "upload_dir", ".env", "__pycache__"})
                and not re.search(r"\.(wav|mp3|pt|pth|onnx|index|pfx|key|whl|pyc)$", member, re.I),
                "Unexpected file " + member)
    return names


def verify(folder):
    catalog = desktop.previous_catalog(folder / desktop.INDEX, None)
    items = catalog["components"]
    published_at = catalog.get("publishedAt")
    require(type(published_at) is int and 0 < published_at <= 32535215999 and "expires" not in catalog
            and catalog["schema"] == 2 and catalog["sequence"] == 2, "Unexpected Alpha catalog")
    require(items.keys() == desktop.APP.keys() | desktop.ENGINE_PROFILES.keys(), "Incomplete catalog")
    require(items["rvc-hybrid"]["version"] == "1.15.0", "Unexpected Hybrid version")
    combined = desktop.release_zip(desktop.BUNDLE, VERSION)
    assets = {combined, desktop.INDEX} | {item["name"] for item in items.values()}
    require({p.name for p in folder.iterdir()} == assets | {"SHA256SUMS"}, "Release directory differs")
    lines = (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    expected = {name: desktop.sha((folder / name).read_bytes()) for name in assets}
    require(len(lines) == len(assets) and
            {n: h.lower() for h, n in (line.split() for line in lines)} == expected, "Invalid checksums")
    with zipfile.ZipFile(folder / combined) as bundle:
        members = {"Start.bat"}
        for key, item in items.items():
            name = item["name"]
            path = folder / name
            require(item["publishedAt"] == published_at and item["url"] == ASSETS + name and item["sha256"] == expected[name]
                    and item["size"] == path.stat().st_size and item["sequence"] == 2, name)
            with zipfile.ZipFile(path) as package:
                names = audit_zip(package)
                if key in desktop.ENGINE_PROFILES:
                    require("payload/LICENSE" in names and "payload/LICENSE-NOTICE" in names, key)
                    if key != "rvc-hybrid":
                        require("payload/third_party/rvc/LICENSE" in names, key)
                    with offline._source(path) as engine:
                        engine.inspect()
                        engine.verify()
                        require(engine.manifest["engine"] == key and engine.manifest["version"] == item["version"], key)
                    continue
                record = json.loads(package.read("desktop-app.json"))
                require(record["publishedAt"] == published_at and record["app"] == key and record["version"] == item["version"] == VERSION
                        and record["unsignedAlpha"] is True and record["sequence"] == 2
                        and record["protocol"] == 1, key)
                require(set(record["files"]) == names - {"desktop-app.json", ".desktop/app.lock", "packages/"}
                        and "update.exe" in record["files"], key)
                for member, digest in record["files"].items():
                    require(desktop.sha(package.read(member)) == digest, member)
                if key == "client":
                    require({"licenses/VoiceChangerNative/LICENSE", "licenses/VoiceChangerNative/THIRD-PARTY-NOTICES.txt"}
                            <= names, key)
                else:
                    require({"Native-Notices.txt", "LICENSE", "LICENSE-NOTICE", "scripts/converter_env.py",
                             "scripts/windows-converter-wheels.json"} <= names, key)
                    for meta in (n for n in names if n.endswith(".dist-info/METADATA")):
                        require(any(n.startswith(meta[:-8]) and "license" in n.lower() for n in names), meta)
                for member in names:
                    full = key.title() + "/" + member
                    require(bundle.read(full) == package.read(member), full)
                    members.add(full)
        require(audit_zip(bundle) == members, "Desktop contains unexpected files")
    print("Verified six ZIPs, licenses, app manifests, engine payloads and checksums.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("job", choices=["verify"])
    parser.add_argument("folder", type=Path)
    verify(parser.parse_args().folder.resolve())
