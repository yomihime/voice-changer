"""Resolve Voice Changer source revisions. Only explicit 'tags --apply' creates local refs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / "releases/sources"
REPOS = {"voice-changer": ".", "voice-changer-client": "client/frontend",
         "voice-changer-hybrid": "hybrid"}
TAG = re.compile(r"v\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)(?:\.\d+)?)?", re.ASCII)
SHA = re.compile(r"[0-9a-f]{40}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(repo, *args, raw=False, env=None):
    path = ROOT / REPOS[repo]
    require((path / ".git").exists(), f"Initialize {path} with git submodule update --init")
    out = subprocess.check_output(["git", "-C", str(path), *args], env=env)
    return out if raw else out.decode("utf8").strip()


def commit(repo, ref):
    return git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")


def branch(repo):
    if repo == "voice-changer":
        return "master"
    return git("voice-changer", "config", "-f", ".gitmodules", "--get",
               f"submodule.{REPOS[repo]}.branch")


def pinned(root):
    result = {"voice-changer": root}
    for name, path in list(REPOS.items())[1:]:
        mode, kind, sha, actual = git("voice-changer", "ls-tree", root, "--", path).split()
        require((mode, kind, actual) == ("160000", "commit", path), f"Invalid gitlink: {path}")
        result[name] = sha
    return result


def freeze():
    """Release builds require an exact, clean checkout, including both product gitlinks."""
    refs = pinned(commit("voice-changer", "HEAD"))
    for name, sha in refs.items():
        require(commit(name, "HEAD") == sha and not git(name, "status", "--porcelain",
                "--untracked-files=normal", "--ignore-submodules=untracked"), f"Dirty or unpinned: {name}")
    return refs


def record(refs, catalog, digest):
    items = catalog["components"]
    result = {"schema": 1, "repositories": {}, "catalog": {
        "sequence": catalog["sequence"], "sha256": digest,
        "engines": {name: {key: items[name][key] for key in ("version", "sha256", "url")}
                    for name in ("vcc", "rvc-official", "rvc-hybrid")}}}
    for name, component in zip(REPOS, ("server", "client", "rvc-hybrid")):
        result["repositories"][name] = dict(branch=branch(name), commit=refs[name],
                                             tag="v" + items[component]["version"])
    validate(result)
    return result


def record_stable(refs, catalogs, digests):
    """Bind a desktop snapshot to three independently verified publisher feeds."""
    require(refs.keys() == catalogs.keys() == digests.keys() == REPOS.keys(), "Expected three publishers")
    result = {"schema": 2, "repositories": {}, "catalogs": {}, "engines": {}}
    for name, component in zip(REPOS, ("server", "client", "rvc-hybrid")):
        payload = catalogs[name]
        require(payload["publisher"] == name and payload["channel"] == "stable"
                and payload["schema"] == 3 and payload["platform"] == "windows-x64", "Wrong publisher feed")
        items = payload["components"]
        result["repositories"][name] = dict(branch=branch(name), commit=refs[name],
                                             tag="v" + items[component]["version"])
        result["catalogs"][name] = dict(sequence=payload["sequence"], sha256=digests[name])
        for key in ("vcc", "rvc-official", "rvc-hybrid"):
            if key in items:
                require(key not in result["engines"], "Duplicate component")
                result["engines"][key] = {field: items[key][field] for field in ("version", "sha256", "url")}
    validate(result)
    return result


def validate(data):
    rows = data["repositories"]
    require(type(data["schema"]) is int and data["schema"] in (1, 2) and rows.keys() == REPOS.keys(), "Unexpected source manifest")
    for name, row in rows.items():
        require(SHA.fullmatch(row["commit"]) and TAG.fullmatch(row["tag"]),
                f"Invalid commit or tag for {name}")
    if data["schema"] == 2:
        require(data["catalogs"].keys() == REPOS.keys(), "Missing publisher")
        require(all("-" not in row["tag"] for row in rows.values()), "Prerelease in stable snapshot")
        catalogs, engines = data["catalogs"].values(), data["engines"]
    else:
        catalogs, engines = [data["catalog"]], data["catalog"]["engines"]
    for catalog in catalogs:
        require(re.fullmatch("[a-f0-9]{64}", catalog["sha256"]) and
                type(catalog["sequence"]) is int and catalog["sequence"] > 0, "Invalid catalog")
    require(set(engines) == {"vcc", "rvc-official", "rvc-hybrid"}, "Invalid engines")
    for item in engines.values():
        require(re.fullmatch("[a-f0-9]{64}", item["sha256"]) and
                item["url"].startswith("https://github.com/yomihime/"), "Invalid engine metadata")
    require(rows["voice-changer-hybrid"]["tag"] ==
            "v" + engines["rvc-hybrid"]["version"], "Wrong Hybrid tag")
    return {name: rows[name]["commit"] for name in REPOS}


def check(data, *, allow_missing=False):
    refs = validate(data)
    require(refs == pinned(refs["voice-changer"]), "Manifest and product gitlinks differ")
    version = git("voice-changer-hybrid", "show", refs["voice-changer-hybrid"] + ":VERSION")
    require("v" + version == data["repositories"]["voice-changer-hybrid"]["tag"],
            "Hybrid VERSION mismatch")
    missing = {}
    for name, sha in refs.items():
        tag = data["repositories"][name]["tag"]
        require(commit(name, sha) == sha, f"Missing {name} {sha}")
        if git(name, "tag", "--list", tag):
            require(commit(name, "refs/tags/" + tag) == sha, f"Conflicting {name} tag {tag}")
        else:
            require(allow_missing, f"Missing {name} tag {tag}")
            missing[name, tag] = sha
    return missing


def write(path, data):
    body = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if path.exists():
        require(json.loads(path.read_bytes()) == data, f"Refusing to change {path}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf8", newline="\n") as out:
            out.write(body)


def verify_snapshot(data, folder):
    if __package__:
        from . import release, stable_release
    else:
        import release, stable_release
    refs = validate(data)
    if data["schema"] == 1:
        raw = (folder / "desktop.json").read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        catalog = (json.loads(raw) if digest == release.desktop.ALPHA1_SHA256 else
                   release.desktop.verified_payload(json.loads(raw), release.public_key()))
        expected = record(refs, catalog, digest)
    else:
        feeds, digests = {}, {}
        for name in REPOS:
            path = folder / (name + ".json")
            feeds[name] = stable_release.read_signed(path, name, stable_release.pinned_key())
            digests[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        expected = record_stable(refs, feeds, digests)
    require(expected == data, "Source receipt differs from signed manifests")


def archive(folder):
    """Import the verified output of a complete stable build. Never replace prior history."""
    data = json.loads((folder / "voice-changer/source-manifest.json").read_bytes())
    require(data["schema"] == 2, "Expected a stable release")
    check(data)
    tag = data["repositories"]["voice-changer"]["tag"]
    target = HISTORY / "catalogs" / tag
    with tempfile.TemporaryDirectory() as tmp:
        for name in REPOS:
            (Path(tmp) / (name + ".json")).write_bytes((folder / name / "manifest.json").read_bytes())
        verify_snapshot(data, Path(tmp))
        target.mkdir(parents=True, exist_ok=True)
        for file in Path(tmp).iterdir():
            path = target / file.name
            if path.exists():
                require(path.read_bytes() == file.read_bytes(), f"Refusing to change {path}")
            else:
                with path.open("xb") as out:
                    out.write(file.read_bytes())
    write(HISTORY / (tag + ".json"), data)


def verify_history():
    files = sorted(HISTORY.glob("v*.json"))
    require(files and {p.stem for p in files} ==
            {d.name for d in (HISTORY / "catalogs").iterdir() if d.is_dir()}, "Incomplete history")
    for path in files:
        verify_snapshot(json.loads(path.read_bytes()), HISTORY / "catalogs" / path.stem)
    tag_plan(files, verify=True)


def tag_plan(files, apply=False, verify=False):
    pending = {}
    for file in files:
        data = json.loads(file.read_bytes())
        if file.parent.resolve() == HISTORY.resolve():
            require(file.stem == data["repositories"]["voice-changer"]["tag"], "Incorrect filename")
        for key, sha in check(data, allow_missing=not verify).items():
            require(pending.setdefault(key, sha) == sha, f"Inconsistent tag: {key}")
    for (repo, tag), sha in pending.items():
        print(repo, tag, sha)
        if apply:
            git(repo, "tag", "-a", tag, sha, "-m", f"{repo} {tag} (Voice Changer source manifest)")
    print(len(files), "manifests,", len(pending), "tags", "created" if apply else "missing")


def latest():
    refs = {}
    for name in REPOS:
        ref = "refs/heads/" + branch(name)
        sha, advertised = git(name, "ls-remote", "--exit-code", "origin", ref).split()
        require(advertised == ref and SHA.fullmatch(sha), f"Invalid remote ref: {ref}")
        refs[name] = sha
    for name, sha in refs.items():
        git(name, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", "origin", sha)
        require(commit(name, sha) == sha, f"Failed to fetch {sha}")
    return {"schema": 1, "repositories": {
        name: dict(branch=branch(name), commit=sha) for name, sha in refs.items()}}


def historic(tag):
    require(TAG.fullmatch(tag), "Expected a Voice Changer tag, e.g. v1.0.0-rc.2")
    data = json.loads((HISTORY / (tag + ".json")).read_bytes())
    require(data["repositories"]["voice-changer"]["tag"] == tag, "Incorrect desktop tag")
    verify_snapshot(data, HISTORY / "catalogs" / tag)
    for name, row in data["repositories"].items():
        label = row["tag"]
        if not git(name, "tag", "--list", label):
            git(name, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
                "origin", "tag", label)
    check(data)
    return data


def export(data, dest):
    """Checkout through disposable Git indexes. Leave the original branches and indexes alone."""
    for name, path in REPOS.items():
        sha = data["repositories"][name]["commit"]
        target = dest / path
        target.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
            git(name, "read-tree", sha, env=env)
            git(name, "checkout-index", "--all", "--prefix=" + target.as_posix() + "/", env=env)


def build_environment(dest):
    """Use the installed compiler dependencies, never the active desktop or its data."""
    import shutil
    python = Path(sys.base_prefix)
    require(python.is_relative_to(ROOT / ".runtime/python") and Path(sys.prefix) == ROOT / ".venv",
            "Use the project's Windows Python environment")
    version = json.loads((dest / "scripts/runtime-versions.json").read_bytes())["python"]
    require(sys.version.split()[0] == version, f"Build requires Python {version}")
    base = dest / ".runtime/python" / python.name
    shutil.copytree(python, base, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / ".runtime/native-deps", dest / ".runtime/native-deps")
    subprocess.run([base / "python.exe", "-I", "-B", "-m", "venv", "--without-pip",
                    dest / ".venv"], check=True)
    # The Server packager validates both the installation root and wheel RECORD hashes.
    from importlib.metadata import distribution
    if __package__:
        from . import manage
    else:
        import manage
    site = Path(sys.prefix) / "Lib/site-packages"
    target = dest / ".venv/Lib/site-packages"
    direct = re.findall(r"^([\w.-]+)==", (dest / "host/requirements.txt").read_text("utf8"), re.M)
    for name in [*direct, *manage.HOST_TRANSITIVE, "psutil"]:
        wheel = distribution(name)
        require(Path(wheel.locate_file("")) == site and wheel.files, f"Missing local wheel: {name}")
        for item in wheel.files:
            if item.is_absolute() or ".." in item.parts or item.suffix == ".pyc":
                continue
            source = site / item
            require(source.resolve() == source, f"Linked dependency: {item}")
            (target / item).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(source, target / item)


def attach_snapshot(output, data):
    manifest = output / "source-manifest.json"
    write(manifest, data)
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    with (output / "SHA256SUMS").open("a", encoding="ascii") as sums:
        sums.write(f"{digest}  {manifest.name}\n")


def build(data, dry_run):
    for name, row in data["repositories"].items():
        print(name, row["commit"], row.get("tag", row["branch"]), flush=True)
    if dry_run:
        return
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vc-", dir=dist) as tmp:
        dest = Path(tmp) / "src"
        export(data, dest)
        build_environment(dest)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("VC_", "GIT_"))}
        subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        dest / "scripts/desktop.ps1", "-Action", "Build", "-Desktop"],
                       cwd=dest, env=env, check=True)
        output, = (dest / "dist").glob("windows-*")
        require(any(output.glob("voice-changer-desktop-*.zip")), "Missing desktop build")
        out = dist / ("snapshot-" + output.name)
        attach_snapshot(output, data)
        if out.exists():
            raise FileExistsError(out)
        output.rename(out)
        print("Local snapshot:", out)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("history", help="Archive a verified stable all build").add_argument(
        "folder", type=Path, nargs="?")
    for name in ("tags", "check"):
        cmd = sub.add_parser(name)
        cmd.add_argument("files", type=Path, nargs="*")
        if name == "tags":
            cmd.add_argument("--apply", action="store_true", help="Create missing local tags only")
    cmd = sub.add_parser("build")
    source = cmd.add_mutually_exclusive_group(required=True)
    source.add_argument("-Latest", "-latest", action="store_true")
    source.add_argument("-Tag", "-tag")
    cmd.add_argument("-DryRun", "-dryrun", action="store_true")
    args = cli.parse_args()
    if args.command == "build":
        build(latest() if args.Latest else historic(args.Tag), args.DryRun)
    elif args.command == "history":
        if args.folder:
            archive(args.folder)
        verify_history()
    elif args.command == "check" and not args.files:
        verify_history()
    else:
        files = args.files or sorted(HISTORY.glob("v*.json"))
        require(files, "No source manifests")
        tag_plan(files, getattr(args, "apply", False), args.command == "check")


if __name__ == "__main__":
    main()
