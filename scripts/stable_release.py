"""Build and stage independent signed Windows releases. No publishing or git writes."""
import argparse
import contextlib
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import zipfile

if __package__:
    from . import alpha, build_desktop as desktop, build_offline as packages, source_manifest as sources
else:
    import alpha
    import build_desktop as desktop
    import build_offline as packages
    import source_manifest as sources


MAIN = "voice-changer"
CLIENT = "voice-changer-client"
HYBRID = "voice-changer-hybrid"
OWNERS = {MAIN: ("server", "vcc", "rvc-official"), CLIENT: ("client",), HYBRID: ("rvc-hybrid",)}
TARGETS = {"all": tuple(OWNERS), "server": (MAIN,), "client": (CLIENT,), "hybrid": (HYBRID,)}
FEED_PATH = "releases/windows-x64/stable.json"
FEED = f"https://raw.githubusercontent.com/yomihime/{MAIN}/master/{FEED_PATH}"
INDEX = "manifest.json"
RECEIPT = "source-manifest.json"
MAX_PUBLISHED_AT = 32535215999
MANIFEST_FIELDS = {"schema", "publisher", "channel", "platform", "sequence", "publishedAt",
                   "notes", "components", "releases"}
ITEM_FIELDS = {"name", "url", "sha256", "size", "sequence", "publishedAt", "version", "minClient",
               "minServer", "protocol", "workerABI", "runtimeFormat"}
require = alpha.require


def pinned_key():
    return desktop.serialization.load_pem_public_key(Path(__file__).with_name("release-public.pem").read_bytes())


def version(label):
    require(isinstance(label, str) and "-" not in label and desktop.compatibility_version(label) >= (1, 0, 0),
            f"Expected stable x.y.z starting at 1.0.0: {label}")
    return tuple(map(int, label.split(".")))


def filename(component, label):
    if component in desktop.APP:
        return desktop.release_zip(desktop.APP[component], label)
    return f"{component}-engine-{label}-windows-x64-{desktop.ENGINE_PROFILES[component]}.zip"


def url(publisher, tag, name):
    return f"https://github.com/yomihime/{publisher}/releases/download/v{tag}/{name}"


def positive(n, limit):
    return type(n) is int and 0 < n <= limit


def valid_notes(notes):
    # .NET counts UTF-16 code units, including both halves of a surrogate pair.
    return isinstance(notes, str) and notes.strip() and len(notes.encode("utf-16-le")) <= 2400


def read_signed(path, publisher, public_key):
    """Validate even historical entries before trusting or carrying them forward."""
    require(path.stat().st_size <= 2 * 1024 * 1024, "Oversized manifest")
    data = desktop.verified_payload(json.loads(path.read_bytes()), public_key)
    require(isinstance(data, dict) and data.keys() == MANIFEST_FIELDS and type(data["schema"]) is int
            and data["schema"] == 3 and data["publisher"] == publisher and data["channel"] == "stable",
            "Unexpected stable publisher or schema")
    ids = OWNERS[publisher]
    sequence = data["sequence"]
    histories = data["releases"]
    require(data["platform"] == "windows-x64" and positive(sequence, 2**53 - 1)
            and positive(data["publishedAt"], MAX_PUBLISHED_AT) and valid_notes(data["notes"])
            and isinstance(histories, dict) and isinstance(data["components"], dict)
            and histories.keys() == data["components"].keys() == set(ids), "Unexpected stable manifest")
    tags = {}
    for component in ids:
        rows = histories[component]
        require(isinstance(rows, list) and 1 <= len(rows) <= 512
                and desktop.encode(rows[-1]) == desktop.encode(data["components"][component]),
                f"Invalid release history: {component}")
        last, order = 0, ()
        for item in rows:
            require(isinstance(item, dict) and item.keys() == ITEM_FIELDS, "Invalid stable component fields")
            label, number = item["version"], item["sequence"]
            current = version(label)
            require(current > order and positive(number, sequence) and number > last,
                    f"Unordered release history: {component}")
            last, order = number, current
            if component == ids[0]:
                tags[number] = label
            name = filename(component, label)
            minimums = {k: version(item[k]) for k in ("minClient", "minServer")}
            require(number in tags and item["name"] == name and item["url"] == url(publisher, tags[number], name)
                    and positive(item["size"], 268435456) and isinstance(item["sha256"], str)
                    and re.fullmatch("[a-f0-9]{64}", item["sha256"])
                    and positive(item["publishedAt"], MAX_PUBLISHED_AT)
                    and (number != sequence or item["publishedAt"] == data["publishedAt"])
                    and all(type(item[k]) is int and item[k] == v
                            for k, v in (("protocol", 1), ("workerABI", 1), ("runtimeFormat", 2)))
                    and (component not in desktop.APP or minimums["min" + component.title()] <= current),
                    f"Invalid stable component: {component}")
    require(sequence in tags, "Missing publisher release")
    return data


@dataclass(frozen=True)
class Plan:
    publishers: tuple
    versions: dict
    prior: dict
    minimums: dict
    engine_floors: dict = field(default_factory=dict)

    def requirements(self, component):
        return self.engine_floors.get(component, self.minimums)

    @property
    def bundle(self):
        if len(self.publishers) > 1:
            return desktop.release_zip(desktop.BUNDLE, self.versions["server"])

    def tag(self, publisher):
        return self.versions[OWNERS[publisher][0]]

    def sequence(self, publisher):
        return self.prior.get(publisher, {}).get("sequence", 0) + 1

    def history(self, publisher, component):
        return self.prior.get(publisher, {}).get("releases", {}).get(component, [])

    def changed(self, publisher):
        for component in OWNERS[publisher]:
            rows = self.history(publisher, component)
            if not rows or rows[-1]["version"] != self.versions[component]:
                yield component


def plan(target, version_label=None, baseline=None, *, client_version=None, min_client="1.0.0",
         min_server="1.0.0", public_key=None, engine_floors=()):
    require((target == "hybrid") == (version_label is None), "Supply --version except for Hybrid (hybrid/VERSION)")
    require(not client_version or target == "all", "--client-version requires all")
    require(target == "all" or baseline is not None, "Independent releases need a signed stable --baseline")
    publishers = TARGETS[target]
    candidates = {"client": client_version or version_label, "server": version_label,
                  "rvc-hybrid": packages.HYBRID_VERSION, **packages.STABLE_ENGINES}
    floors = {"minClient": min_client, "minServer": min_server}
    versions, prior = {}, {}
    for publisher in publishers:
        old = {}
        if baseline is not None:
            old = prior[publisher] = read_signed(baseline / publisher / FEED_PATH, publisher, public_key or pinned_key())
        for component in OWNERS[publisher]:
            label = versions[component] = candidates[component]
            current = version(label)
            if old:
                previous = version(old["components"][component]["version"])
                require(current > previous or (component in ("vcc", "rvc-official") and current == previous),
                        f"Increase {component} version")
    for app in desktop.APP:
        floor = version(floors["min" + app.title()])
        require(app not in versions or version(versions[app]) >= floor, f"{app} below minimum version")
    release = Plan(publishers, versions, prior, floors)
    # update.exe replaces one application at a time. Never issue a paired update
    # which requires both older peers to have already installed the other one.
    if prior and release.bundle:
        previous_client = prior[CLIENT]["components"]["client"]["version"]
        previous_server = prior[MAIN]["components"]["server"]["version"]
        require(version(min_client) <= version(previous_client) or version(min_server) <= version(previous_server),
                "Neither installed app can update first. Set stricter engine requirements with --engine-floor.")
    changed = {key for repo in publishers for key in release.changed(repo)}
    for engine, client, server in engine_floors:
        require(engine in desktop.ENGINE_PROFILES and engine in changed and engine not in release.engine_floors,
                f"Expected a new engine exactly once: {engine}")
        for app, label in (("client", client), ("server", server)):
            require(version(label) >= version(floors["min" + app.title()]),
                    f"{engine} cannot lower the global {app} minimum")
            require(app not in versions or version(label) <= version(versions[app]),
                    f"{engine} needs a newer {app} than the selected release")
        release.engine_floors[engine] = dict(minClient=client, minServer=server)
    return release


def assemble(inputs, folder, release, key, notes, refs=None, *, published_at=None):
    """Use only explicitly named raw inputs. Never read or replace a local installation."""
    require(key is not None and valid_notes(notes), "Signing key and short notes required")
    published = int(time.time()) if published_at is None else published_at
    require(positive(published, MAX_PUBLISHED_AT), "Expected Unix publication time in seconds")
    folder.mkdir(parents=True, exist_ok=False)
    catalogs, digests, apps = {}, {}, {}
    for publisher in release.publishers:
        out = folder / publisher
        out.mkdir()
        sequence = release.sequence(publisher)
        rows = {k: list(release.history(publisher, k)) for k in OWNERS[publisher]}
        for component in release.changed(publisher):
            label = release.versions[component]
            minimums = release.requirements(component)
            path = out / filename(component, label)
            shutil.copyfile(inputs / desktop.APP.get(component, path.name), path)
            if component in desktop.ENGINE_PROFILES:
                verify_engine_notices(path, component)
            if component in desktop.APP:
                verify_app_notices(path, component)
                with tempfile.TemporaryDirectory() as temp:
                    center = desktop.compile_center(Path(temp), key, FEED, label).read_bytes()
                desktop.wrap(path, component, center, label, sequence, key, published, minimums=minimums)
                apps[component] = path
            rows[component].append(dict(version=label, sequence=sequence, publishedAt=published, name=path.name,
                                        url=url(publisher, release.tag(publisher), path.name),
                                        size=path.stat().st_size, sha256=desktop.sha(path.read_bytes()),
                                        protocol=1, workerABI=1, runtimeFormat=2, **minimums))
        payload = dict(schema=3, publisher=publisher, channel="stable", platform="windows-x64", sequence=sequence,
                       notes=notes, publishedAt=published, components={k: v[-1] for k, v in rows.items()}, releases=rows)
        path = out / INDEX
        path.write_bytes(desktop.signed(payload, key))
        catalogs[publisher] = read_signed(path, publisher, key.public_key())
        digests[publisher] = desktop.sha(path.read_bytes())
    if release.bundle:
        desktop.combine(folder / MAIN / release.bundle, apps)
        if refs is not None:
            sources.write(folder / MAIN / RECEIPT, sources.record_stable(refs, catalogs, digests))
    for publisher in release.publishers:
        out = folder / publisher
        sums = "".join(f"{desktop.sha(p.read_bytes())}  {p.name}\n" for p in sorted(out.iterdir()))
        (out / "SHA256SUMS").write_text(sums, encoding="ascii", newline="\n")
    verify(folder, release, key.public_key(), require_receipt=refs is not None)


def verify_app_notices(path, component):
    files = ({"licenses/VoiceChangerNative/LICENSE": "client/frontend/LICENSE"}
             if component == "client" else
             {name: name for name in ("LICENSE", "LICENSE-NOTICE", "third_party/rvc/LICENSE")})
    with zipfile.ZipFile(path) as archive:
        for name, source in files.items():
            require(name in archive.namelist(), f"Missing attribution: {name}")
            require(archive.read(name).splitlines() == (packages.ROOT / source).read_bytes().splitlines(),
                    f"Stale app notice: {name}")


def verify_engine_notices(path, component):
    """Check the upstream attribution inside a new Stable engine, before staging."""
    with zipfile.ZipFile(path) as archive:
        def payload(name):
            member = "payload/" + name
            require(member in archive.namelist(), f"Missing attribution: {name}")
            return archive.read(member)

        notice = payload("LICENSE-NOTICE").decode("utf8")
        for name in ("LICENSE", "LICENSE-NOTICE"):
            require(payload(name).splitlines() == (packages.ROOT / name).read_bytes().splitlines(),
                    f"Stale engine notice: {name}")
        require("Copyright (c) 2022 Wataru Okada" in notice, "Missing VCClient credit")
        if component == "rvc-hybrid":
            return
        vendor = "third_party/rvc/"
        manifest = json.loads(payload(vendor + "vendor-manifest.json"))
        require(manifest == json.loads((packages.ROOT / vendor / "vendor-manifest.json").read_bytes()),
                "Wrong RVC file map")
        upstream = payload(vendor + "UPSTREAM.md").decode("utf8")
        require(manifest["upstreamCommit"] in upstream, "Wrong RVC source revision")
        # A Git checkout can normalize the upstream CRLF license to LF.
        license_text = payload(vendor + "LICENSE").replace(b"\r\n", b"\n")
        hashes = {desktop.sha(license_text), desktop.sha(license_text.replace(b"\n", b"\r\n"))}
        require(any(row["source"] == row["destination"] == "LICENSE" and row["sha256"] in hashes
                    for row in manifest["files"]), "Wrong RVC license")
        licenses = [vendor + "LICENSE"]
        if component == "vcc":
            native = "third_party/rvcn/"
            licenses.extend([native + "LICENSE", native + "third_party/DirectX-Headers/LICENSE"])
            for name in ("UPSTREAM.md", "LICENSE", "third_party/DirectX-Headers/LICENSE"):
                member = native + name
                require(payload(member).splitlines() == (packages.ROOT / member).read_bytes().splitlines(),
                        f"Wrong rvcn attribution: {name}")
            require(native + "LICENSE" in notice, "Missing rvcn attribution")
        for name in licenses:
            credits = [line for line in payload(name).decode("utf-8-sig").splitlines()
                       if line.startswith("Copyright (c)")]
            require(credits and all(line in notice for line in credits), f"Missing author credit: {name}")


def verify(folder, release, public_key, *, require_receipt=True):
    require({p.name for p in folder.iterdir()} == set(release.publishers), "Unexpected publisher directories")
    catalogs, digests = {}, {}
    bundle_path = folder / MAIN / release.bundle if release.bundle else None
    with (zipfile.ZipFile(bundle_path) if bundle_path else contextlib.nullcontext()) as bundle:
        members = {"Start.bat"}
        for publisher in release.publishers:
            out = folder / publisher
            data = catalogs[publisher] = read_signed(out / INDEX, publisher, public_key)
            sequence = release.sequence(publisher)
            require(data["sequence"] == sequence, "Unexpected sequence")
            changed = set(release.changed(publisher))
            names = {INDEX} | {data["components"][k]["name"] for k in changed}
            if bundle and publisher == MAIN:
                names.add(release.bundle)
                if require_receipt or (out / RECEIPT).exists():
                    names.add(RECEIPT)
            sums = alpha.verify_sums(out, names)
            digests[publisher] = sums[INDEX]
            for component, item in data["components"].items():
                expected = release.history(publisher, component)
                if component in changed:
                    path = out / item["name"]
                    require(item["version"] == release.versions[component] and item["sequence"] == sequence
                            and all(item[k] == v for k, v in release.requirements(component).items())
                            and item["size"] == path.stat().st_size and item["sha256"] == sums[path.name],
                            f"Wrong stable asset: {component}")
                    alpha.verify_package(path, component, item, FEED, public_key, bundle, members)
                    expected = [*expected, item]
                require(expected == data["releases"][component], f"Modified history: {component}")
        if bundle:
            require(alpha.audit_zip(bundle) == members and bundle.read("Start.bat") == desktop.START.encode("ascii"),
                    "Invalid Desktop bundle")
            if require_receipt or (folder / MAIN / RECEIPT).exists():
                receipt = json.loads((folder / MAIN / RECEIPT).read_bytes())
                require(receipt == sources.record_stable(sources.validate(receipt), catalogs, digests),
                        "Source manifest differs")
                sources.check(receipt, allow_missing=True)
    return catalogs


def stage(folder, release, destination):
    catalogs = verify(folder, release, pinned_key())
    destination.mkdir(parents=True, exist_ok=False)
    for publisher in release.publishers:
        out = destination / publisher
        upload = out / ("v" + release.tag(publisher))
        upload.mkdir(parents=True)
        names = {INDEX} | {catalogs[publisher]["components"][k]["name"] for k in release.changed(publisher)}
        if publisher == MAIN and release.bundle:
            names.update({release.bundle, RECEIPT})
        for name in names | {"SHA256SUMS"}:
            shutil.copyfile(folder / publisher / name, upload / name)
        alpha.verify_sums(upload, names)
        feed = out / FEED_PATH
        feed.parent.mkdir(parents=True)
        shutil.copyfile(upload / INDEX, feed)
        print("Upload", upload, "before switching", feed)


def build_inputs(inputs, release):
    """Run raw builders separately, without propagating old channel or signing settings."""
    root = desktop.ROOT
    env = {k: v for k, v in os.environ.items() if not k.startswith("VC_DESKTOP_")
           and k not in ("VC_VCC_RELEASE", "VC_BUILD_HYBRID", "VC_BOOTSTRAP_ALPHA1")}
    targets = {"vcc": "plugin", "rvc-official": "official", "rvc-hybrid": "hybrid"}
    for publisher in release.publishers:
        for component in release.changed(publisher):
            out = inputs / component
            label = release.versions[component]
            if component in desktop.APP:
                cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                       root / "scripts/desktop.ps1", "-Action", "Build", "-StableInputs", out,
                       "-NativeOnly" if component == "client" else "-ServerOnly"]
            else:
                cmd = [root / ".venv/Scripts/python.exe", "-E", "-s", "-B", root / "scripts/build_offline.py"]
                if component in packages.STABLE_ENGINES:
                    cmd.append("--stable")
                cmd.extend([targets[component], out])
            subprocess.run(cmd, cwd=root, check=True, env=dict(env, VC_DESKTOP_VERSION=label))
            name = desktop.APP.get(component, filename(component, label))
            (out / name).rename(inputs / name)


def freeze(release):
    if release.bundle:
        return sources.freeze()
    publisher, = release.publishers
    # Standalone releases can precede a gitlink bump in the desktop checkout.
    refs = {}
    for repo in dict.fromkeys((MAIN, publisher)):
        require(not sources.git(repo, "status", "--porcelain", "--ignore-submodules=all"), f"Dirty source: {repo}")
        refs[repo] = sources.commit(repo, "HEAD")
    tag = "v" + release.tag(publisher)
    if sources.git(publisher, "tag", "--list", tag):
        require(sources.commit(publisher, "refs/tags/" + tag) == refs[publisher], f"Conflicting tag: {tag}")
    return refs


def build(folder, release, notes, *, published_at=None):
    require(valid_notes(notes), "Supply --notes (1-1200 UTF-16 code units)")
    require(not folder.exists(), "Use a fresh build directory")
    refs = freeze(release)
    signing = os.environ.get("VC_DESKTOP_SIGNING_KEY") or (
        Path(os.environ["LOCALAPPDATA"]) / "Yomihime/VoiceChanger/Signing/release.dpapi")
    key = desktop.load_release_key(signing, verify=True)
    with tempfile.TemporaryDirectory() as temp:
        inputs = Path(temp)
        build_inputs(inputs, release)
        require(freeze(release) == refs, "Sources changed during build")
        assemble(inputs, folder, release, key, notes, refs if release.bundle else None, published_at=published_at)
    require(freeze(release) == refs, "Sources changed during packaging")
    for repo in release.publishers:
        print(repo, "v" + release.tag(repo), refs[repo])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, prog="release.py stable")
    parser.add_argument("target", choices=TARGETS)
    parser.add_argument("--version", help="Server or standalone Client version. Hybrid uses hybrid/VERSION.")
    parser.add_argument("--client-version", help="Override Client version in an all build")
    parser.add_argument("--min-client", default="1.0.0")
    parser.add_argument("--min-server", default="1.0.0")
    parser.add_argument("--engine-floor", action="append", nargs=3, default=[],
                        metavar=("ENGINE", "MIN_CLIENT", "MIN_SERVER"),
                        help="Stricter minimums for a new engine, without blocking app updates. Repeat per engine.")
    parser.add_argument("--published-at", type=int, help="Publication time in Unix seconds (build only)")
    parser.add_argument("--baseline", type=Path, help="Prior staging root containing PUBLISHER/" + FEED_PATH)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", type=Path, metavar="DIR")
    mode.add_argument("--verify", type=Path, metavar="DIR")
    parser.add_argument("--notes", default="")
    parser.add_argument("--stage", type=Path, metavar="DIR")
    args = parser.parse_args(argv)
    if args.stage and not args.verify:
        parser.error("--stage requires --verify DIR")
    if args.published_at is not None and (not args.build or not positive(args.published_at, MAX_PUBLISHED_AT)):
        parser.error("--published-at requires --build and Unix seconds")
    release = plan(args.target, args.version, args.baseline, client_version=args.client_version,
                   min_client=args.min_client, min_server=args.min_server, engine_floors=args.engine_floor)
    for repo in release.publishers:
        print(f"{repo} v{release.tag(repo)} stable #{release.sequence(repo)}:", ", ".join(release.changed(repo)))
    for component, floor in release.engine_floors.items():
        print(f"{component} requires Client >= {floor['minClient']}, Server >= {floor['minServer']}")
    if args.build:
        build(args.build.resolve(), release, args.notes, published_at=args.published_at)
    elif args.stage:
        stage(args.verify.resolve(), release, args.stage.resolve())
    elif args.verify:
        verify(args.verify.resolve(), release, pinned_key())
        print("Verified signed manifests, archives and checksums.")
    else:
        print("Plan only. Use --build DIR --notes TEXT or --verify DIR.")


if __name__ == "__main__":
    main()
