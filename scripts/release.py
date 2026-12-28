"""Plan, build or verify a Windows desktop release locally. Never publish or tag."""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

if __package__:
    from . import alpha, build_desktop as desktop, source_manifest as sources
else:
    import alpha
    import build_desktop as desktop
    import source_manifest as sources


PUBLIC = Path(__file__).with_name("release-public.pem")
BETA1 = "0.2.0-beta"
COMPONENTS = desktop.APP.keys() | desktop.ENGINE_PROFILES.keys()
NUMBER = r"(0|[1-9][0-9]*)"


def version_order(version):
    match = re.fullmatch(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:-(beta|rc)(?:\.{NUMBER})?)?", version)
    if not match:
        raise ValueError("Use x.y.z, x.y.z-beta or x.y.z-rc.1")
    major, minor, patch, phase, revision = match.groups()
    return (int(major), int(minor), int(patch), {"beta": 0, "rc": 1, None: 2}[phase],
            int(revision) if revision is not None else -1)


def public_key():
    return desktop.serialization.load_pem_public_key(PUBLIC.read_bytes())


def read_signed(path):
    data = desktop.verified_payload(json.loads(path.read_bytes()), public_key())
    alpha.require(data.get("schema") == 2 and data["components"].keys() == COMPONENTS,
                  "Expected a complete signed catalog")
    return desktop.check_catalog(data)


@dataclass(frozen=True)
class Plan:
    version: str
    previous: Path
    sequence: int
    hybrid: str
    inherited: dict
    engine_only: bool = False
    vcc_v3: bool = False

    @property
    def channel(self):
        return "preview" if "-" in self.version or "-" in self.hybrid else "stable"

    @property
    def feed(self):
        return f"https://raw.githubusercontent.com/yomihime/voice-changer/updates/{self.channel}/windows-x64/desktop.json"

    @property
    def assets(self):
        return f"https://github.com/yomihime/voice-changer/releases/download/v{self.version}/"

    def environment(self, notes):
        if not notes.strip() or len(notes) > 1200:
            raise ValueError("Provide a short release summary with --notes")
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("VC_DESKTOP_") and k != "VC_VCC_RELEASE"}
        key = os.environ.get("VC_DESKTOP_SIGNING_KEY") or str(
            Path(os.environ["LOCALAPPDATA"]) / "Yomihime/VoiceChanger/Signing/release.dpapi")
        env.update(VC_DESKTOP_SIGNING_KEY=key, VC_DESKTOP_FEED=self.feed,
                   VC_DESKTOP_ASSETS=self.assets.rstrip("/"), VC_DESKTOP_VERSION=self.version,
                   VC_DESKTOP_NOTES=notes, VC_DESKTOP_SEQUENCE=str(self.sequence),
                   VC_DESKTOP_PREVIOUS=str(self.previous), VC_DESKTOP_VERIFY="1",
                   VC_DESKTOP_SEPARATE_HYBRID="0" if self.version == BETA1 and not self.engine_only else "1",
                   VC_BOOTSTRAP_ALPHA1="1" if self.version == BETA1 and not self.engine_only else "0",
                   VC_BUILD_HYBRID="0" if "rvc-hybrid" in self.inherited else "1")
        if self.vcc_v3:
            env["VC_VCC_RELEASE"] = "v3"
        return env


def plan(version, previous, hybrid=None, sequence=None, *, vcc_v3=False):
    engine_only = version == "hybrid"
    version = version.removeprefix("v")
    if vcc_v3 and (engine_only or version == BETA1):
        raise ValueError("--vcc-v3 requires a desktop release after Beta 1")
    previous = previous.resolve(strict=True)
    prior = desktop.bootstrap_alpha(previous) if version == BETA1 else read_signed(previous)
    items = prior["components"]
    if engine_only:
        version = items["server"]["version"]
    order = version_order(version)
    if not engine_only and version != BETA1 and any(order <= version_order(items[app]["version"]) for app in desktop.APP):
        raise ValueError("Desktop version must increase")
    if sequence is None:
        sequence = prior["sequence"] + 1
    if not prior["sequence"] < sequence < 2**53 or (not engine_only and version == BETA1 and sequence != 3):
        raise ValueError("Invalid release sequence")
    hybrid = hybrid or (desktop.ROOT / "hybrid/VERSION").read_text(encoding="utf8").strip()
    if not engine_only and version == BETA1 and hybrid != "1.16.0":
        raise ValueError("Beta 1 requires Hybrid 1.16.0")
    old_hybrid = items["rvc-hybrid"]["version"]
    if version_order(hybrid) < version_order(old_hybrid):
        raise ValueError("Hybrid downgrade")
    inherited = {k: items[k] for k in ("vcc", "rvc-official")}
    if vcc_v3:
        if not inherited["vcc"]["version"].startswith("1."):
            raise ValueError("--vcc-v3 requires a previous VCC 1.x release")
        del inherited["vcc"]
    if engine_only:
        if old_hybrid == hybrid:
            raise ValueError("Hybrid is already published. Increment hybrid/VERSION first.")
        inherited.update({k: items[k] for k in desktop.APP})
        if "-" in items["client"]["version"]:
            version = items["client"]["version"]
    elif "-" not in version and "-" in hybrid:
        raise ValueError("A stable desktop needs a stable Hybrid")
    if old_hybrid == hybrid:
        inherited["rvc-hybrid"] = items["rvc-hybrid"]
    return Plan(version, previous, sequence, hybrid, inherited, engine_only, vcc_v3)


def verify(folder, release):
    catalog = read_signed(folder / desktop.INDEX)
    date = catalog.get("publishedAt")
    alpha.require(catalog["sequence"] == release.sequence and "expires" not in catalog
                  and type(date) is int and 0 < date <= 32535215999, "Unexpected release metadata")
    alpha.require(catalog["components"]["rvc-hybrid"]["version"] == release.hybrid, "Unexpected Hybrid")
    if release.vcc_v3:
        alpha.require(catalog["components"]["vcc"]["version"] == desktop.VCC_V3, "Unexpected VCC version")
    alpha.verify_archives(folder, catalog, release.version, release.assets, release.feed,
                          public_key(), release.inherited, engine_only=release.engine_only,
                          separate_hybrid=release.engine_only or release.version != BETA1)


def source_receipt(folder, refs=None):
    # Keep provenance outside the updater's strictly enumerated archive directory.
    receipt = folder.with_name(folder.name + ".sources.json")
    catalog = folder / desktop.INDEX
    payload = read_signed(catalog)
    digest = desktop.sha(catalog.read_bytes())
    if refs is None:
        if not receipt.is_file():
            # Published packages from before build receipts can use an exact archived manifest.
            version = payload["components"]["server"]["version"]
            version_order(version)
            receipt = sources.HISTORY / f"v{version}.json"
        saved = json.loads(receipt.read_bytes())
        refs = sources.validate(saved)
    data = sources.record(refs, payload, digest)
    sources.check(data, allow_missing=True)
    if receipt.is_file():
        if json.loads(receipt.read_bytes()) != data:
            raise ValueError("Build receipt does not match the signed catalog and source revisions")
    else:
        sources.write(receipt, data)
    return data


def stage(folder, release, destination):
    """Only verified artifacts. Separate uploads from the final feed switch."""
    verify(folder, release)
    snapshot = None if release.engine_only else source_receipt(folder)
    destination.mkdir(parents=True, exist_ok=False)
    index = folder / desktop.INDEX
    channels = ["preview"] if release.channel == "preview" else ["stable", "preview"]
    for channel in channels:
        feed = destination / "updates" / channel / "windows-x64"
        feed.mkdir(parents=True)
        shutil.copyfile(index, feed / desktop.INDEX)
    groups = {}
    for file in sorted(folder.glob("*.zip")):
        external = file.name.startswith("rvc-hybrid-engine-") and (release.engine_only or release.version != BETA1)
        repo = "voice-changer-hybrid" if external else "voice-changer"
        groups.setdefault(repo, []).append(file)
    # Desktop downloads and offline engine updates both require the matching signed catalog.
    for repo, files in groups.items():
        tag = release.hybrid if repo == "voice-changer-hybrid" else release.version
        out = destination / repo / ("v" + tag)
        out.mkdir(parents=True)
        sums = []
        for file in [*files, index]:
            target = out / file.name
            shutil.copyfile(file, target)
            sums.append(f"{desktop.sha(target.read_bytes())}  {file.name}\n")
        if snapshot and repo == "voice-changer":
            target = out / "source-manifest.json"
            sources.write(target, snapshot)
            sums.append(f"{desktop.sha(target.read_bytes())}  {target.name}\n")
        (out / "SHA256SUMS").write_text("".join(sums), encoding="ascii", newline="\n")
        print("Upload", out)
    print("Update feeds after checking public downloads:", ", ".join(channels))


def main():
    if sys.argv[1:2] == ["stable"]:
        if __package__:
            from . import stable_release
        else:
            import stable_release
        return stable_release.main(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="For independent Stable publishers, use release.py stable --help.")
    parser.add_argument("version", help="Prerelease desktop version or 'hybrid' for a preview engine release")
    parser.add_argument("--previous", type=Path, required=True, help="Most recent desktop.json across all channels")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", type=Path, metavar="DIR")
    mode.add_argument("--build", action="store_true")
    parser.add_argument("--notes", default="")
    parser.add_argument("--vcc-v3", action="store_true", help=f"Upgrade VCC 1.x to {desktop.VCC_V3} with the desktop release")
    parser.add_argument("--sequence", type=int, help="Override the next catalog number when maintaining multiple channels")
    parser.add_argument("--stage", type=Path, help="Group verified assets by GitHub repository in a new folder")
    args = parser.parse_args()
    if args.stage and not args.verify:
        parser.error("--stage requires --verify DIR")
    if args.version != "hybrid" and "-" not in args.version:
        parser.error("Use release.py stable all --version X.Y.Z for a stable release")
    release = plan(args.version, args.previous, sequence=args.sequence, vcc_v3=args.vcc_v3)
    if release.channel == "stable":
        parser.error("Use release.py stable hybrid --baseline DIR for a stable Hybrid release")
    print(f"v{release.version} / {release.channel} / #{release.sequence} / Hybrid {release.hybrid}", flush=True)
    if release.vcc_v3:
        print("Upgrading VCC to", desktop.VCC_V3, flush=True)
    print("Reusing:", ", ".join(sorted(release.inherited)), flush=True)
    if args.stage:
        stage(args.verify.resolve(), release, args.stage.resolve())
    elif args.verify:
        verify(args.verify.resolve(), release)
        if not release.engine_only and os.environ.get("VC_DESKTOP_SOURCE_REFS"):
            refs = json.loads(os.environ["VC_DESKTOP_SOURCE_REFS"])
            if refs != sources.freeze():
                raise ValueError("Sources changed during the build")
            source_receipt(args.verify.resolve(), refs)
    elif args.build:
        env = release.environment(args.notes)
        if not release.engine_only:
            env["VC_DESKTOP_SOURCE_REFS"] = json.dumps(sources.freeze())
        subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        str(desktop.ROOT / "scripts/desktop.ps1"), "-Action", "Build",
                        "-HybridOnly" if release.engine_only else "-Desktop"],
                       check=True, env=env, cwd=desktop.ROOT)
    else:
        print("Plan only. Use --build --notes TEXT or --verify DIR.")


if __name__ == "__main__":
    main()
