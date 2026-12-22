"""Shared desktop archive checks and the historical Alpha entry point."""
import argparse
import contextlib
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
                and (not member.lower().endswith(".pem") or member == "_support/site-packages/certifi/cacert.pem"
                     or member == "Server/_support/site-packages/certifi/cacert.pem")
                and not re.search(r"\.(wav|mp3|pt|pth|onnx|index|pfx|key|dpapi|whl|pyc)$", member, re.I),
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
    verify_archives(folder, catalog, VERSION, ASSETS, FEED, None, {})


def verify_sums(folder, assets):
    require({p.name for p in folder.iterdir()} == assets | {"SHA256SUMS"}, "Release directory differs")
    lines = (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    expected = {name: desktop.sha((folder / name).read_bytes()) for name in assets}
    require(len(lines) == len(assets) and
            {n: h.lower() for h, n in (line.split() for line in lines)} == expected, "Invalid checksums")
    return expected


def verify_package(path, key, item, feed, public_key, bundle=None, members=None):
    with zipfile.ZipFile(path) as package:
        names = audit_zip(package)
        if key in desktop.ENGINE_PROFILES:
            require("payload/LICENSE" in names and "payload/LICENSE-NOTICE" in names, key)
            if key != "rvc-hybrid":
                require("payload/third_party/rvc/LICENSE" in names, key)
            with offline._source(path) as engine:
                engine.inspect()
                engine.verify()
                manifest = engine.manifest
                require(manifest.get("kind") == "engine" and manifest["engine"] == key
                        and manifest["version"] == item["version"] and not manifest["wheels"]
                        and manifest["profile"] == desktop.ENGINE_PROFILES[key], key)
                if "runtimeFormat" in item:
                    require(manifest["format"] == item["runtimeFormat"] and manifest["ipc"] == item["workerABI"]
                            and not manifest["weights"], key)
                    prefix = "hybrid" if key == "rvc-hybrid" else "server"
                    worker = json.loads(package.read(f"payload/{prefix}/worker.json"))
                    require(worker["engine_id"] == key and worker["ipc_version"] == item["workerABI"], key)
                    for field, minimum in (("min_client_version", "minClient"), ("min_server_version", "minServer")):
                        if field in worker:
                            require(desktop.compatibility_version(worker[field]) <=
                                    desktop.compatibility_version(item[minimum]), field)
            return
        record = json.loads(package.read("desktop-app.json"))
        if public_key is not None:
            record = desktop.verified_payload(record, public_key)
        else:
            require(record["unsignedAlpha"] is True, key)
        require(desktop.trust_config(public_key, feed) in package.read("update.exe"), "Updater trust mismatch")
        require(record["publishedAt"] == item["publishedAt"] and record["app"] == key and record["version"] == item["version"]
                and record["sequence"] == item["sequence"]
                and record["protocol"] == 1, key)
        if "runtimeFormat" in item:
            require(all(record[field] == item[field] for field in ("minClient", "minServer")), key)
            require(("VoiceChangerNative.exe" if key == "client" else "VoiceChangerServer.exe") in names, key)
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
        if bundle is not None:
            for member in names:
                full = key.title() + "/" + member
                require(bundle.read(full) == package.read(member), full)
                members.add(full)


def verify_archives(folder, catalog, version, assets_url, feed, public_key, inherited, *,
                    engine_only=False, separate_hybrid=False):
    items = catalog["components"]
    published_at = catalog["publishedAt"]
    sequence = catalog["sequence"]
    combined = desktop.release_zip(desktop.BUNDLE, version)
    assets = {desktop.INDEX} | {item["name"] for k, item in items.items() if k not in inherited}
    if not engine_only:
        assets.add(combined)
    expected = verify_sums(folder, assets)
    with (contextlib.nullcontext() if engine_only else zipfile.ZipFile(folder / combined)) as bundle:
        members = {"Start.bat"}
        for key, item in items.items():
            if key in inherited:
                require(item == inherited[key], "Modified historical component: " + key)
                continue
            name = item["name"]
            path = folder / name
            base = desktop.hybrid_assets(item["version"]) if separate_hybrid and key == "rvc-hybrid" else assets_url
            require(item["publishedAt"] == published_at and item["url"] == base + name and item["sha256"] == expected[name]
                    and item["size"] == path.stat().st_size and item["sequence"] == sequence, name)
            if key in desktop.APP:
                require(item["version"] == version, key)
            verify_package(path, key, item, feed, public_key, bundle, members)
        if bundle is not None:
            require(audit_zip(bundle) == members, "Desktop contains unexpected files")
    print("Verified ZIPs, licenses, app manifests, engine payloads and checksums.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("job", choices=["verify"])
    parser.add_argument("folder", type=Path)
    verify(parser.parse_args().folder.resolve())
