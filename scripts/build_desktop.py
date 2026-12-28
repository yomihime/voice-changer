"""Build the Windows desktop set and its component-specific update catalog."""
import argparse
import base64
from datetime import datetime, timezone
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
CENTER = "update.exe"
OLD_CENTER = "VoiceChangerCenter.exe"
# The native builders produce staging names. Only versioned archives are release assets.
BUNDLE = "voice-changer-desktop-windows-x64.zip"
APP = {"client": "voice-changer-native-windows-x64.zip",
       "server": "voice-changer-server-native-windows-x64.zip"}
ENGINE_PROFILES = {"vcc": "cuda", "rvc-official": "cuda", "rvc-hybrid": "cpu"}
VCC_V3 = "3.0.3"
INDEX = "desktop.json"
SOURCE = ROOT / "desktop-center"


def release_zip(name, version):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*(?:-[A-Za-z0-9_.-]+)?", version):
        raise ValueError("Invalid ZIP version")
    return name.removesuffix("-windows-x64.zip") + "-" + version + "-windows-x64.zip"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def b64(data):
    return base64.b64encode(data).decode("ascii")


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def signed(value, key):
    if key is None:
        return encode(dict(value, unsignedAlpha=True))
    data = encode(value)
    signature = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    return encode(dict(payload=b64(data), signature=b64(signature)))


def _protect(operation, data):
    if operation not in ("Protect", "Unprotect"):
        raise ValueError("Unknown DPAPI operation")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"

    script = (
        "$ErrorActionPreference='Stop';Add-Type -AssemblyName System.Security;"
        "$b=[Convert]::FromBase64String([Console]::In.ReadToEnd());"
        f"$r=[Security.Cryptography.ProtectedData]::{operation}($b,$null,'CurrentUser');"
        "[Console]::Write([Convert]::ToBase64String($r))")
    result = subprocess.run([str(shell), "-NonInteractive", "-NoProfile", "-Command", script],
                            input=base64.b64encode(data), stdout=subprocess.PIPE, check=True,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    return base64.b64decode(result.stdout, validate=True)

def init_release_key(path):
    """One-time provisioning only. Builds never replace or create release keys."""
    path = path.resolve()
    if path.is_relative_to(ROOT) or path.suffix != ".dpapi":
        raise ValueError("Choose a .dpapi file outside the checkout")
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    data = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())
    protected = _protect("Protect", data)
    if _protect("Unprotect", protected) != data:
        raise ValueError("Cannot recover protected release key")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(protected)


def _local_key():
    """Pair independent local builds in this checkout, never use this key for releases."""
    vault = ROOT / ".runtime/desktop-local/key.dpapi"
    vault.parent.mkdir(exist_ok=True, parents=True)
    if not vault.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        blob = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())
        protected = _protect("Protect", blob)
        with vault.open("xb") as f:
            f.write(protected)
    return serialization.load_der_private_key(_protect("Unprotect", vault.read_bytes()), password=None)


def load_release_key(path, *, verify):
    path = Path(path).resolve(strict=True)
    if path.is_relative_to(ROOT):
        raise ValueError("Keep the release signing key outside the repository")
    if path.suffix == ".dpapi":
        key = serialization.load_der_private_key(_protect("Unprotect", path.read_bytes()), password=None)
    else:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 3072:
        raise ValueError("Use an RSA release key of at least 3072 bits")
    if verify:
        public = serialization.load_pem_public_key(Path(__file__).with_name("release-public.pem").read_bytes())
        if public.public_numbers() != key.public_key().public_numbers():
            raise ValueError("Release signing key does not match the pinned public key")
    return key


def settings():
    path = os.environ.get("VC_DESKTOP_SIGNING_KEY")
    alpha = os.environ.get("VC_DESKTOP_UNSIGNED_ALPHA", "")
    if alpha not in ("", "1") or (alpha and path):
        raise ValueError("Select either unsigned Alpha or a signing key")
    if not path and not alpha:
        if any(os.environ.get("VC_DESKTOP_" + name) for name in ("FEED", "ASSETS", "VERSION", "SEQUENCE")):
            raise ValueError("Missing release signing key")
        return _local_key(), "", "", "0.0.0-local", int(datetime.now(timezone.utc).timestamp()*1000)
    key = None
    if path:
        key = load_release_key(path, verify=os.environ.get("VC_DESKTOP_VERIFY") == "1")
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
    if alpha and not re.fullmatch(r"\d+\.\d+\.\d+-alpha(?:\.\d+)?", version):
        raise ValueError("Unsigned releases require an Alpha desktop version")
    return key, feed, assets, version, sequence


def trust_config(public_key, feed):
    trust = dict(feed=feed, unsignedAlpha=public_key is None)
    if public_key is not None:
        numbers = public_key.public_numbers()
        trust.update(modulus=b64(numbers.n.to_bytes((numbers.n.bit_length()+7)//8)),
                     exponent=b64(numbers.e.to_bytes((numbers.e.bit_length()+7)//8)))
    return encode(trust)


def compile_center(folder, key, feed, version="0.0.0-local"):
    return compile_verifier(folder, key.public_key() if key is not None else None, feed, version)


def compile_verifier(folder, public_key, feed, version="0.0.0-local"):
    """The installed updater needs only the verification key, including in a source checkout."""
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,3}(?:-[A-Za-z0-9_.-]+)?", version):
        raise ValueError("Invalid updater version")
    parts = version.partition("-")[0].split(".")
    file_version = ".".join(parts + ["0"] * (4 - len(parts)))
    config = folder / "trust.json"
    config.write_bytes(trust_config(public_key, feed))
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    binary = folder / CENTER
    icon = ROOT / "native-server/server.ico"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        metadata = Path(tmp) / "AssemblyInfo.cs"
        metadata.write_text(
            'using System.Reflection;\n'
            '[assembly: AssemblyTitle("Voice Changer Update")]\n'
            '[assembly: AssemblyProduct("Voice Changer")]\n'
            '[assembly: AssemblyCompany("如月怜 (yomihime)")]\n'
            '[assembly: AssemblyCopyright("Copyright (c) 2026 如月怜 (yomihime) and Voice Changer contributors")]\n'
            f'[assembly: AssemblyFileVersion("{file_version}")]\n'
            f'[assembly: AssemblyInformationalVersion("{version}")]\n', encoding="utf8")
        subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                    "/win32icon:" + str(icon), "/win32manifest:" + str(SOURCE / "update.manifest"),
                    "/utf8output", "/codepage:65001", "/warnaserror+", "/out:" + str(binary),
                    "/resource:" + str(config) + ",trust.json",
                    "/r:System.IO.Compression.dll", "/r:System.Web.Extensions.dll",
                    "/r:System.Net.Http.dll", "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll",
                    str(metadata),
                    *[str(SOURCE / name) for name in ("Catalog.cs", "Stable.cs", "Install.cs", "Migration.cs", "Center.cs", "Presentation.cs")]],
                   check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return binary


def wrap(path, app, center, version, sequence, key, published_at, *, minimums=None):
    tmp = path.with_suffix(".partial")
    files = {}
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(tmp, "x", zipfile.ZIP_DEFLATED) as out:
        for item in source.infolist():
            name = item.filename
            if name in {CENTER, OLD_CENTER, "desktop-app.json", ".desktop/app.lock"}:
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
                                                      protocol=1, files=files, publishedAt=published_at, **(minimums or {})), key))
    with zipfile.ZipFile(tmp) as z:
        if z.testzip() or len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("Invalid desktop archive")
    tmp.replace(path)


ALPHA1_SHA256 = "218830b3e0ead7bb21b08e110aa9572f0c285436d1869df33e9c11d6c666bf2c"


def hybrid_assets(version):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-(?:beta|rc)(?:\.[0-9]+)?)?", version):
        raise ValueError("Invalid Hybrid version")
    return f"https://github.com/yomihime/voice-changer-hybrid/releases/download/v{version}/"


def bootstrap_alpha(path):
    """Pin the single historical unsigned release at build time, never in the updater."""
    path = Path(path)
    raw = path.read_bytes()
    if sha(raw) != ALPHA1_SHA256:
        raise ValueError("Expected the original Alpha 1 desktop.json")
    previous = json.loads(raw)
    for engine in ("vcc", "rvc-official"):
        row = previous["components"][engine]
        archive = path.with_name(row["name"])
        if archive.stat().st_size != row["size"] or sha(archive.read_bytes()) != row["sha256"]:
            raise ValueError(f"Invalid Alpha 1 archive: {engine}")
    return previous


def verified_payload(envelope, public_key):
    if set(envelope) != {"payload", "signature"}:
        raise ValueError("Expected a signed manifest")
    data = base64.b64decode(envelope["payload"], validate=True)
    public_key.verify(base64.b64decode(envelope["signature"], validate=True), data,
                      padding.PKCS1v15(), hashes.SHA256())
    return json.loads(data)


def previous_catalog(path, key):
    """Carry immutable assets forward, including their original release timestamps."""
    envelope = json.loads(Path(path).read_bytes())
    if key is None:
        if envelope.get("unsignedAlpha") is not True or {"payload", "signature"} & envelope.keys():
            raise ValueError("Expected an unsigned Alpha catalog")
        original = envelope
    else:
        original = verified_payload(envelope, key.public_key())
    return check_catalog(original)


def historical_hybrids():
    """Seed only the first upgrade of a known, signed pre-matrix feed."""
    folder = ROOT / "releases"
    rows = json.loads((folder / "hybrid-compatibility.json").read_bytes())
    for row in rows:
        floor = row["minClient"]
        compatibility_version(floor)
        receipt = json.loads((folder / "sources" / f"v{floor}.json").read_bytes())["catalog"]
        if (receipt["sequence"] != row["sequence"] or
                any(row[key] != value for key, value in receipt["engines"]["rvc-hybrid"].items())):
            raise ValueError("Historical Hybrid entry conflicts with release receipt")
    return rows


def compatibility_version(label):
    match = re.fullmatch(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})"
                         r"(?:-(alpha|beta|rc)(?:\.(0|[1-9][0-9]{0,8}))?)?", label or "")
    if not match:
        raise ValueError("Invalid Hybrid or minimum client version")
    major, minor, patch, phase, number = match.groups()
    return int(major), int(minor), int(patch), ("alpha", "beta", "rc", None).index(phase), int(number or -1)


def hybrid_history(prior):
    if "hybridReleases" in prior:
        return list(prior["hybridReleases"])
    item = prior["components"].get("rvc-hybrid")
    if not item:
        return []
    rows = historical_hybrids()
    for i, row in enumerate(rows):
        if row == dict(item, minClient=row["minClient"]):
            return rows[:i+1]
    return [dict(item, minClient=prior["components"]["client"]["version"])]


def validate_history(catalog):
    if "hybridReleases" not in catalog:
        return
    rows = catalog["hybridReleases"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 512:
        raise ValueError("Invalid Hybrid release history")
    last = None
    for row in rows:
        order = compatibility_version(row["version"])
        compatibility_version(row["minClient"])
        if last and (order <= last[0] or row["sequence"] <= last[1]):
            raise ValueError("Conflicting Hybrid release history")
        last = order, row["sequence"]
    if {k: v for k, v in rows[-1].items() if k != "minClient"} != catalog["components"].get("rvc-hybrid"):
        raise ValueError("Hybrid history does not match the current release")


def check_catalog(original):
    if (original["schema"] not in (1, 2) or original["platform"] != "windows-x64"
            or not 0 < original["sequence"] < 2**53):
        raise ValueError("Invalid previous release catalog")
    validate_history(original)
    entries = list(original["components"].items())
    entries.extend(("rvc-hybrid", row) for row in original.get("hybridReleases", []))
    for app, item in entries:
        if original["schema"] == 1:
            item["sequence"] = original["sequence"]
        label = item["version"]
        if app in APP:
            name = release_zip(APP[app], label)
        elif app in ENGINE_PROFILES and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[\w.-]+)?", label):
            name = f"{app}-engine-{label}-windows-x64-{ENGINE_PROFILES[app]}.zip"
        else:
            raise ValueError("Unknown component or version")
        url = urlsplit(item["url"])
        if (item["protocol"] != 1 or item["name"] != name or not 0 < item["sequence"] <= original["sequence"]
                or url.scheme != "https" or not url.hostname or url.username is not None or url.fragment
                or url.query or url.path.split("/")[-1] != name or not 0 < item["size"] <= 268435456
                or not re.fullmatch("[a-f0-9]{64}", item["sha256"])):
            raise ValueError(f"Invalid previous release entry: {app}")
    return original


def frozen_vcc(path, key):
    return previous_catalog(path, key)["components"]["vcc"]


START = ('@echo off\r\nsetlocal\r\n'
         'start "" /D "%~dp0Server" "%~dp0Server\\VoiceChangerServer.exe"\r\n'
         'start "" /D "%~dp0Client" "%~dp0Client\\VoiceChangerNative.exe" --local-server\r\n')


def combine(target, apps):
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("Start.bat", START)
        for app, path in apps.items():
            with zipfile.ZipFile(path) as package:
                for item in package.infolist():
                    bundle.writestr(app.title() + "/" + item.filename, package.read(item))


def assemble(output, *, combined=False, offline=False, config=None, local_center=None, catalog_only=False):
    key, feed, assets, version, sequence = config or settings()
    notes = os.environ.get("VC_DESKTOP_NOTES", "").strip() if feed else ""
    if feed and (not notes or len(notes) > 1200):
        raise ValueError("Provide a short release summary in VC_DESKTOP_NOTES")
    # Capture one instant for all new artifacts. Reused components keep their own dates.
    published_at = int(os.environ.get("VC_DESKTOP_PUBLISHED_AT", datetime.now(timezone.utc).timestamp()))
    if not 0 < published_at <= 32535215999:
        raise ValueError("VC_DESKTOP_PUBLISHED_AT must be a Unix timestamp in seconds")
    catalog = dict(schema=2, platform="windows-x64", sequence=sequence,
                   notes=notes, publishedAt=published_at, components={})
    components = catalog["components"]
    history = []
    upgrade_vcc = False
    if catalog_only and (combined or offline or any((output / name).exists() for name in APP.values())):
        raise ValueError("Catalog-only output must not contain staged applications")
    if feed and not offline:
        previous = os.environ.get("VC_DESKTOP_PREVIOUS", "").strip()
        legacy = os.environ.get("VC_VCC_RELEASE", "").strip()
        if previous:
            if os.environ.get("VC_BOOTSTRAP_ALPHA1") == "1":
                if key is None or not combined or version != "0.2.0-beta" or sequence != 3:
                    raise ValueError("Only signed Beta 1 may import Alpha 1")
                prior = bootstrap_alpha(previous)
            else:
                prior = previous_catalog(previous, key)
            if sequence <= prior["sequence"]:
                raise ValueError("Increase the catalog sequence")
            components.update(prior["components"])
            history = hybrid_history(prior)
        if (catalog_only or (combined and previous)) and not (APP.keys() | ENGINE_PROFILES.keys()) <= components.keys():
            raise ValueError("Supply the previous complete catalog for an engine-only release")
        upgrade_vcc = legacy == "v3"
        if upgrade_vcc:
            if (not (catalog_only or combined) or not previous or
                    not components["vcc"]["version"].startswith("1.") or
                    not (output / f"vcc-engine-{VCC_V3}-windows-x64-cuda.zip").is_file()):
                raise ValueError(f"VCC v3 requires a Legacy catalog and a separate {VCC_V3} engine package")
        elif legacy and legacy != "first":
            original = frozen_vcc(legacy, key)
            if components.setdefault("vcc", original) != original or original["sequence"] >= sequence:
                raise ValueError("VCC must match its original release")
        if legacy == "first" and "vcc" in components:
            raise ValueError("Legacy was already released")
        if not upgrade_vcc and legacy != "first" and any(output.glob("vcc-engine-*-windows-x64-cuda.zip")):
            raise ValueError("Publish VCC once with VC_VCC_RELEASE=first, then reuse the original entry")
        if combined and "vcc" not in components and (legacy != "first" or not any(
                output.glob("vcc-engine-*-windows-x64-cuda.zip"))):
            raise ValueError("Provide Legacy on first release or inherit its original entry")
    if not catalog_only:
        with tempfile.TemporaryDirectory() as folder:
            center = compile_center(Path(folder), key, feed, version).read_bytes()
        if local_center:
            local_center.mkdir(exist_ok=True, parents=True)
            temp = local_center / (CENTER + ".tmp")
            temp.write_bytes(center)
            temp.replace(local_center / CENTER)
    files = []
    app_names = {app: release_zip(name, version) for app, name in APP.items()}
    bundle_name = release_zip(BUNDLE, version)
    for app, name in APP.items():
        path = output / name
        if path.is_file():
            target = output / app_names[app]
            if target.exists():
                raise FileExistsError(target)
            wrap(path, app, center, version, sequence, key, published_at)
            path.rename(target)
            files.append(target)
    if combined:
        combine(output / bundle_name, {app: output / name for app, name in app_names.items()})
    if not offline:
        for engine, profile in ENGINE_PROFILES.items():
            paths = list(output.glob(f"{engine}-engine-*-windows-x64-{profile}.zip"))
            if len(paths) > 1:
                raise ValueError("Ambiguous engine version")
            if paths:
                files.append(paths[0])
        for path in files:
            app = next((k for k, v in app_names.items() if v == path.name), None)
            label = version
            if not app:
                with zipfile.ZipFile(path) as z:
                    manifest = json.loads(z.read("manifest.json"))
                    if manifest.get("engine") == "rvc-hybrid":
                        worker = "payload/hybrid/worker.json"
                        metadata = json.loads(z.read(worker)) if worker in z.namelist() else {}
                        minimum = metadata.get("min_client_version")
                        if minimum is None and key is None and not metadata and compatibility_version(manifest["version"]) < (1,16,0):
                            minimum = version  # pre-Beta unsigned archives
                        compatibility_version(minimum)
                app, label = manifest["engine"], manifest["version"]
                if (app not in ENGINE_PROFILES or manifest["wheels"] or manifest["profile"] != ENGINE_PROFILES[app]
                        or path.name != f"{app}-engine-{label}-windows-x64-{ENGINE_PROFILES[app]}.zip"
                        or (app == "vcc" and app in components and not upgrade_vcc) or manifest.get("weights")):
                    raise ValueError("Expected lightweight engines only")
            if app in components and components[app]["version"] == label:
                raise ValueError(f"Already published {app} {label}. Increment its version or reuse the old asset.")
            base = assets
            if app == "rvc-hybrid" and feed and os.environ.get("VC_DESKTOP_SEPARATE_HYBRID") == "1":
                base = hybrid_assets(label)
            components[app] = dict(version=label, sequence=sequence, protocol=1, name=path.name, publishedAt=published_at,
                size=path.stat().st_size, sha256=sha(path.read_bytes()), url=base + path.name if base else "")
            if app == "rvc-hybrid":
                history.append(dict(components[app], minClient=minimum))
        if history:
            catalog["hybridReleases"] = history
            validate_history(catalog)
        (output / INDEX).write_bytes(signed(catalog, key))
    names = {p.name for p in files}
    if combined:
        names.add(bundle_name)
    if not offline:
        names.add(INDEX)
    sums = output / "SHA256SUMS"
    lines = sums.read_text(encoding="ascii").splitlines() if sums.exists() else []
    lines = [line for line in lines if line.split(maxsplit=1)[1] not in names.union(APP.values())]
    for name in sorted(names):
        with (output / name).open("rb") as stream:
            lines.append(hashlib.file_digest(stream, "sha256").hexdigest() + "  " + name)
    sums.write_text("\n".join(lines) + "\n", encoding="ascii")
    print("Unsigned Alpha packages:" if key is None else "Signed desktop packages:", ", ".join(sorted(names)))
    if not feed:
        print("Local build only. No public feed or release key configured.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--combined", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--catalog-only", action="store_true", help="Reuse prior releases without compiling apps")
    args = parser.parse_args()
    assemble(args.output, combined=args.combined, offline=args.offline, catalog_only=args.catalog_only,
             local_center=None if os.environ.get("VC_DESKTOP_FEED") else ROOT / ".runtime/desktop")
