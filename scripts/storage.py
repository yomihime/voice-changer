"""Plan maintenance under the same exclusive lease as activation and serving."""
from collections import Counter
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import stat

if __package__:
    from . import offline
else:
    import offline


def _index(directory):
    """Reject reparse points, including directory junctions, before descending."""
    result = {}
    if not offline._plain(directory, optional=True):
        return result

    def visit(parent):
        with os.scandir(parent) as entries:
            for entry in entries:
                path = Path(entry.path)
                info = offline._plain(path)
                if stat.S_ISDIR(info.st_mode):
                    visit(path)
                else:
                    result[path] = (info.st_dev, info.st_ino, info.st_size,
                                    info.st_mtime_ns, info.st_nlink)
    visit(directory)
    return result


def _digest(path):
    with path.open("rb") as reader:
        return file_digest(reader, "sha256").hexdigest()


def _owned(data, folder, kind):
    """Only complete installations with verifiable inventories can be retired."""
    receipt = offline._json(offline._read(folder / "receipt.json") or b"")
    if not isinstance(receipt, dict) or receipt.get("id") != folder.name:
        return False
    files = {p.name for p in folder.iterdir()}
    standard = {"receipt.json", offline.INDEX, offline.MANIFEST, "p"}
    if kind == "plugins":
        if files != standard:
            return False
        offline._validate_record(dict(current=receipt, previous=None, settings=None))
        offline._verified(data, receipt, verify_runtime=False)
    else:
        if receipt.get("mode") == "wheels":
            if files != {"receipt.json", offline.INDEX, "p", "wheels", "wheels.json"}:
                return False
            raw = (folder / "wheels.json").read_bytes()
            if sha256(raw).hexdigest() != receipt.get("wheels_sha256"):
                return False
            wheels = {"wheels/" + name: row for name, row in
                      offline._inventory(folder / "wheels").items()}
            if wheels != offline._json(raw):
                return False
        elif files != standard:
            return False
        offline._environment(data, receipt, verify=True)
    return True


def _plan(data):
    state = offline._state(data)
    keep = {"plugins": set(), "envs": set()}
    for item in offline._installations(state):
        offline._location(data, item)
        keep["plugins"].add(item["id"])
        if "runtime" in item:
            offline._environment(data, item["runtime"])
            keep["envs"].add(item["runtime"]["id"])

    inventory, selected, sizes, skipped = {}, {}, Counter(), 0
    seen = set()
    # Count shared wheel files only once, assigning them to the environment.
    for key, name in (("envs", "envs"), ("plugins", "plugins"), ("resources", "resources"),
                      ("server", "models"), ("tools", "tools"), ("cache", "cache")):
        folder = data / key
        if key == "server":
            if not offline._plain(folder, optional=True):
                continue
            folder = folder / "model_dir"
        files = _index(folder)
        inventory.update(files)
        for path, row in files.items():
            group = name
            if name == "cache":
                rel = path.relative_to(folder).as_posix()
                if re.fullmatch(r"downloads/[a-f0-9]{64}", rel) and _digest(path) == path.name:
                    selected[path] = group = "downloads"
                elif re.fullmatch(r"cuda/[a-f0-9]{2}/[a-f0-9]{62}\.bin", rel):
                    selected[path] = group = "gpu"
            if row[:2] not in seen:
                seen.add(row[:2])
                sizes[group] += row[2]

    obsolete = []
    # An unknown plugin may still need its environment. Keep all unreferenced
    # environments if the plugin registry is incomplete.
    for kind in ("plugins", "envs"):
        parent = data / kind
        if not state["current"] or not parent.exists() or (kind == "envs" and skipped):
            continue
        for folder in sorted(parent.iterdir()):
            if folder.name in keep[kind]:
                continue
            valid = False
            if re.fullmatch(r"[0-9a-f]{12}", folder.name) and folder.is_dir():
                try:
                    valid = _owned(data, folder, kind)
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            if valid:
                obsolete.append(folder)
                for path in inventory:
                    if folder in path.parents:
                        selected[path] = "unused"
            else:
                skipped += 1

    def estimate(kinds):
        paths = [path for path, kind in selected.items() if kind in kinds]
        counts = Counter(inventory[p][:2] for p in paths)
        return sum({row[:2]: row[2] for row in map(inventory.get, paths)
                    if row[1] and counts[row[:2]] == row[4]}.values())

    choices = {"safe": ("unused", "downloads"), "gpu": ("gpu",),
               "unused": ("unused",), "downloads": ("downloads",)}
    snapshot = sha256(str(data).encode())
    snapshot.update(json.dumps(state, sort_keys=True).encode())
    for path in sorted(selected):
        snapshot.update(json.dumps([str(path), inventory[path], selected[path]]).encode())
    summary = dict(bytes=dict(sizes), total=sum(sizes.values()), skipped=skipped,
                   unused=len(obsolete), token=snapshot.hexdigest(),
                   reclaimable={key: estimate(groups) for key, groups in choices.items()},
                   counts={key: sum(group in groups for group in selected.values())
                           for key, groups in choices.items()})
    return summary, selected, obsolete, choices, inventory


def manage(data, token=None, scope="safe"):
    data = data.absolute()
    offline._plain(data, optional=True)
    offline._plain(data / "state", optional=True)
    with offline.lock(data):
        summary, selected, obsolete, choices, inventory = _plan(data)
        if token is None:
            return summary
        if token != summary["token"]:
            raise ValueError("Storage changed. Scan again before cleaning.")
        groups = choices[scope]
        # Inactive engines and rollback slots were resolved again under lock.
        # Never recursively delete a newly appeared file. Only remove the
        # entries listed in the confirmed inventories, then empty directories.
        directories = set()
        if "unused" in groups:
            for folder in obsolete:
                directories.add(folder)
                for parent, children, _ in os.walk(folder):
                    for child in children:
                        directory = Path(parent) / child
                        offline._plain(directory)
                        directories.add(directory)
        for path, kind in selected.items():
            if kind not in groups:
                continue
            info = offline._plain(path)
            if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_nlink) != inventory[path]:
                raise ValueError("Storage changed during verification")
        for path, kind in selected.items():
            if kind in groups:
                if path.resolve() != path or not path.is_relative_to(data):
                    raise ValueError("Storage path changed during cleanup")
                info = offline._plain(path)
                if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != inventory[path][:4]:
                    raise ValueError("Storage file changed during cleanup")
                path.unlink()
        for directory in sorted(directories, key=lambda p: -len(p.parts)):
            if directory.resolve() == directory and not any(directory.iterdir()):
                directory.rmdir()
        return dict(removed=summary["counts"][scope], estimated=summary["reclaimable"][scope])
