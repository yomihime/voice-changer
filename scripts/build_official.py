"""Build a lightweight Official engine from an isolated Git revision. No publication."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from . import build_offline as packages, offline, vendor_rvc as vendor


def resolve(work, upstream, latest, pin):
    if upstream is None:
        upstream = work / "git"
        subprocess.run(["git", "init", "-q", str(upstream)], check=True)
        subprocess.run(["git", "-C", str(upstream), "fetch", "--depth=1", "--no-tags",
                        pin["repository"], "HEAD" if latest else pin["upstreamCommit"]],
                       check=True, timeout=180)
        ref = "FETCH_HEAD"
    else:
        ref = "HEAD" if latest else pin["upstreamCommit"]
    revision = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "--verify",
                                        ref + "^{commit}"], text=True).strip()
    if not re.fullmatch("[a-f0-9]{40}", revision) or (not latest and revision != pin["upstreamCommit"]):
        raise ValueError("Unexpected Official revision")
    return upstream, revision


def replay(work, repo, revision, pin):
    # Execute only the checked-in adapter tooling. Upstream Python is never imported here.
    baseline = revision == pin["upstreamCommit"]
    manifest = pin if baseline else vendor.source_manifest(repo, revision)
    source = work / "rvc"
    vendor.materialize(repo, source, manifest)
    if baseline:
        vendor.compare_runtime(source, manifest)
    else:
        old = {e["source"]: e["sha256"] for e in pin["files"]}
        for entry in manifest["files"]:
            if entry["source"].startswith(("LICENSE", "requir")) and old.get(entry["source"]) != entry["sha256"]:
                raise ValueError("Review changed upstream dependencies or license before packaging")
    expected = vendor.runtime_paths(manifest)
    if {p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_file()} != expected:
        raise ValueError("Unexpected Official adapter output")
    for name in expected:
        if name.endswith(".py"):
            compile((source / name).read_bytes(), name, "exec")
    replacements = {"third_party/rvc/" + name: source / name for name in expected}
    if not baseline:
        metadata = work / "vendor-manifest.json"
        metadata.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
        replacements["third_party/rvc/vendor-manifest.json"] = metadata
        for name in ("third_party/rvc/UPSTREAM.md", "server/voice_changer/RVC/backend/upstream.py"):
            text = (packages.ROOT / name).read_text(encoding="utf8")
            if pin["upstreamCommit"] not in text:
                raise ValueError(f"Missing upstream reference in {name}")
            text = text.replace(pin["upstreamCommit"], revision)
            if name.endswith(".md"):
                text = re.sub(r"^- (Commit date|Imported): .*\n", "", text, flags=re.M)
            target = work / Path(name).name
            target.write_text(text, encoding="utf8")
            replacements[name] = target
    return replacements


def build(output, upstream=None, *, latest=False):
    pin = vendor.load_manifest()
    cache = packages.ROOT / ".runtime"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache, prefix="official-build-") as tmp:
        work = Path(tmp)
        repo, revision = resolve(work, upstream, latest, pin)
        replacements = replay(work, repo, revision, pin)
        sources = []
        for name, path, digest in packages.plugin_files(official=True):
            sources.append((name, replacements.pop(name, path), digest))
        if replacements:
            raise ValueError("Unexpected sources outside the packaging allowlist")
        label = packages.OFFICIAL_VERSION
        if latest:
            label += "-upstream." + revision[:12]
        output.mkdir(parents=True, exist_ok=False)
        archive = output / f"rvc-official-engine-{label}-windows-x64-cuda.zip"
        line = packages.build(archive, sources, kind="engine", official=True, official_version=label)
        with offline._source(archive.absolute()) as source:
            source.inspect()
            source.verify()
        (output / "SHA256SUMS").write_text(line, encoding="ascii")
        print("Official", revision, archive)
        return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fetch", action="store_true", help="Fetch the selected revision from upstream")
    source.add_argument("--upstream", type=Path, help="Read existing Git objects locally")
    parser.add_argument("--latest", action="store_true", help="Build an isolated candidate from upstream HEAD")
    args = parser.parse_args()
    build(args.output, args.upstream, latest=args.latest)
