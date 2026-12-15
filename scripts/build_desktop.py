"""Build the Windows desktop set and its signed, component-specific update catalog."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlsplit
import zipfile

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT = Path(__file__).resolve().parents[1]
CENTER = "VoiceChangerCenter.exe"
BUNDLE = "voice-changer-desktop-windows-x64.zip"
APP = {"client": "voice-changer-native-windows-x64.zip",
       "server": "voice-changer-server-native-windows-x64.zip"}
ENGINE_PROFILES = {"vcc": "cuda", "rvc-official": "cuda", "rvc-hybrid": "cpu"}
INDEX = "desktop.json"
SOURCE = ROOT / "desktop-center"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def b64(data):
    return base64.b64encode(data).decode("ascii")


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def signed(value, key):
    data = encode(value)
    signature = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    return encode(dict(payload=b64(data), signature=b64(signature)))


def _local_key():
    """Pair independent local builds in this checkout, never use this key for releases."""
    vault = ROOT / ".runtime/desktop-local/key.dpapi"
    vault.parent.mkdir(exist_ok=True, parents=True)
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"

    def protect(operation, data):
        script = (
            "$ErrorActionPreference='Stop';Add-Type -AssemblyName System.Security;"
            "$b=[Convert]::FromBase64String([Console]::In.ReadToEnd());"
            f"$r=[Security.Cryptography.ProtectedData]::{operation}($b,$null,'CurrentUser');"
            "[Console]::Write([Convert]::ToBase64String($r))")
        result = subprocess.run([str(shell), "-NonInteractive", "-NoProfile", "-Command", script],
                                input=base64.b64encode(data), stdout=subprocess.PIPE, check=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        return base64.b64decode(result.stdout, validate=True)

    if not vault.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        blob = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())
        protected = protect("Protect", blob)
        with vault.open("xb") as f:
            f.write(protected)
    return serialization.load_der_private_key(protect("Unprotect", vault.read_bytes()), password=None)


def settings():
    path = os.environ.get("VC_DESKTOP_SIGNING_KEY")
    if not path:
        if any(os.environ.get("VC_DESKTOP_" + name) for name in ("FEED", "ASSETS", "VERSION", "SEQUENCE")):
            raise ValueError("Missing release signing key")
        return _local_key(), "", "", "0.0.0-local", int(datetime.now(timezone.utc).timestamp()*1000)
    path = Path(path).resolve(strict=True)
    if path.is_relative_to(ROOT):
        raise ValueError("Keep the release signing key outside the repository")
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 3072:
        raise ValueError("Use an RSA release key of at least 3072 bits")
    feed = os.environ["VC_DESKTOP_FEED"]
    assets = os.environ["VC_DESKTOP_ASSETS"].rstrip("/") + "/"
    for url in (feed, assets):
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.query or parsed.fragment):
            raise ValueError("Expected HTTPS release URLs without credentials")
    version = os.environ["VC_DESKTOP_VERSION"]
    sequence = int(os.environ["VC_DESKTOP_SEQUENCE"])
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.-]+)?", version) or not 1 < sequence < 2**53:
        raise ValueError("Invalid version or release sequence")
    return key, feed, assets, version, sequence


def compile_center(folder, key, feed):
    numbers = key.public_key().public_numbers()
    trust = dict(feed=feed, modulus=b64(numbers.n.to_bytes((numbers.n.bit_length()+7)//8)),
                 exponent=b64(numbers.e.to_bytes((numbers.e.bit_length()+7)//8)))
    config = folder / "trust.json"
    config.write_bytes(encode(trust))
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    binary = folder / CENTER
    subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                    "/utf8output", "/codepage:65001", "/warnaserror+", "/out:" + str(binary),
                    "/resource:" + str(config) + ",trust.json",
                    "/r:System.IO.Compression.dll", "/r:System.Web.Extensions.dll",
                    "/r:System.Net.Http.dll", "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll",
                    *[str(SOURCE / name) for name in ("Catalog.cs", "Install.cs", "Center.cs")]],
                   check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return binary


def wrap(path, app, center, version, sequence, key):
    tmp = path.with_suffix(".partial")
    files = {}
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(tmp, "x", zipfile.ZIP_DEFLATED) as out:
        for item in source.infolist():
            name = item.filename
            if name in {CENTER, "desktop-app.json", ".desktop/app.lock"}:
                continue
            if (name.startswith(("/", ".")) or "\\" in name or ".." in name.split("/")
                    or name.lower().endswith((".wav", ".pth", ".pem.key", "agents.md", "agents.override.md"))
                    or name.split("/")[0].lower() in {"config", "state", "resources", "recordings", "plugins", "cache"}):
                raise ValueError("Not a program file: " + name)
            data = source.read(item)
            out.writestr(name, data)
            if not item.is_dir() and not name.startswith("_runtime/"):
                files[name] = sha(data)
        out.writestr(CENTER, center)
        files[CENTER] = sha(center)
        out.writestr(".desktop/app.lock", b"")
        out.writestr("desktop-app.json", signed(dict(app=app, version=version, sequence=sequence,
                                                      protocol=1, files=files), key))
    with zipfile.ZipFile(tmp) as z:
        if z.testzip() or len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("Invalid desktop archive")
    tmp.replace(path)


def assemble(output, *, combined=False, offline=False, config=None, local_center=None):
    key, feed, assets, version, sequence = config or settings()
    notes = os.environ.get("VC_DESKTOP_NOTES", "").strip() if feed else ""
    if feed and (not notes or len(notes) > 1200):
        raise ValueError("Provide a short release summary in VC_DESKTOP_NOTES")
    catalog = dict(schema=1, platform="windows-x64", sequence=sequence,
                   notes=notes,
                   expires=int((datetime.now(timezone.utc) + timedelta(days=90)).timestamp()),
                   components={})
    with tempfile.TemporaryDirectory() as folder:
        center = compile_center(Path(folder), key, feed).read_bytes()
    if local_center:
        local_center.mkdir(exist_ok=True, parents=True)
        temp = local_center / (CENTER + ".tmp")
        temp.write_bytes(center)
        temp.replace(local_center / CENTER)
    files = []
    for app, name in APP.items():
        path = output / name
        if path.is_file():
            wrap(path, app, center, version, sequence, key)
            files.append(path)
    if combined:
        with zipfile.ZipFile(output / BUNDLE, "x", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("Start.bat", '@echo off\r\nsetlocal\r\n'
                            'start "" /D "%~dp0Server" "%~dp0Server\\VoiceChangerServer.exe"\r\n'
                            'start "" /D "%~dp0Client" "%~dp0Client\\VoiceChangerNative.exe" --local-server\r\n')
            for app, name in APP.items():
                with zipfile.ZipFile(output / name) as package:
                    for item in package.infolist():
                        bundle.writestr(app.title() + "/" + item.filename, package.read(item))
    if not offline:
        for engine, profile in ENGINE_PROFILES.items():
            paths = list(output.glob(f"{engine}-engine-*-windows-x64-{profile}.zip"))
            if len(paths) > 1:
                raise ValueError("Ambiguous engine version")
            if paths:
                files.append(paths[0])
        for path in files:
            app = next((k for k, v in APP.items() if v == path.name), None)
            label = version
            if not app:
                with zipfile.ZipFile(path) as z:
                    manifest = json.loads(z.read("manifest.json"))
                app, label = manifest["engine"], manifest["version"]
                if (app not in ENGINE_PROFILES or manifest["wheels"] or manifest["profile"] != ENGINE_PROFILES[app]
                        or path.name != f"{app}-engine-{label}-windows-x64-{ENGINE_PROFILES[app]}.zip"
                        or app in catalog["components"]):
                    raise ValueError("Expected lightweight engines only")
            catalog["components"][app] = dict(version=label, protocol=1, name=path.name,
                size=path.stat().st_size, sha256=sha(path.read_bytes()), url=assets + path.name if assets else "")
        (output / INDEX).write_bytes(signed(catalog, key))
    names = {p.name for p in files}
    if combined:
        names.add(BUNDLE)
    if not offline:
        names.add(INDEX)
    sums = output / "SHA256SUMS"
    lines = sums.read_text(encoding="ascii").splitlines() if sums.exists() else []
    lines = [line for line in lines if line.split(maxsplit=1)[1] not in names]
    for name in sorted(names):
        with (output / name).open("rb") as stream:
            lines.append(hashlib.file_digest(stream, "sha256").hexdigest() + "  " + name)
    sums.write_text("\n".join(lines) + "\n", encoding="ascii")
    print("Signed desktop packages:", ", ".join(sorted(names)))
    if not feed:
        print("Local build only. No public feed or release key configured.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--combined", action="store_true")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    assemble(args.output, combined=args.combined, offline=args.offline, local_center=ROOT / ".runtime/desktop")
