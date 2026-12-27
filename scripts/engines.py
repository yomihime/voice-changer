"""Installed engines share verified runtimes. Only one engine is published to the Host."""

if __package__:
    from . import offline
else:
    import offline


def package_priority(package, active=""):
    """Keep a chosen engine first. A fresh launcher recommends Hybrid without installing it."""
    kind = package.get("kind", "legacy")
    if package.get("error") or kind == "runtime":
        return (2, 0)
    # Prefer local dependencies over fetching wheels, even if Python or uv still needs setup.
    local = kind == "legacy" or package.get("runtime_state") in ("available", "reused", "wheels")
    return (int(package.get("engine_id", "vcc") != (active or "rvc-hybrid")),
            int(bool(package.get("missing_tools"))) if local else 2)


def _stable_version(package):
    version = package.get("version", "")
    if not offline._matches(offline.VERSION, version) or len(version) > 100:
        return ()
    release = version.partition("+")[0]
    return () if "-" in release else tuple(map(int, release.split(".")))


def ordered_packages(packages, active=""):
    """Break ties by stable release within an engine, keeping other engines in their slots."""
    ordered = sorted(packages, key=lambda item: package_priority(item, active))
    slots = {}
    for index, item in enumerate(ordered):
        if not item.get("error") and item.get("kind") != "runtime":
            key = package_priority(item, active), item.get("engine_id", "vcc")
            slots.setdefault(key, []).append(index)
    for indices in slots.values():
        releases = sorted((ordered[i] for i in indices), key=_stable_version, reverse=True)
        for index, item in zip(indices, releases):
            ordered[index] = item
    return ordered


def list_engines(data):
    state = offline._state(data)
    active = offline._engine(state["current"])
    rows = []
    for key, record in offline._records(state).items():
        row = dict(offline._details(record), active=key == active)
        if record["previous"]:
            row["previous_version"] = record["previous"]["version"]
        if key == "rvc-hybrid":
            if __package__:
                from . import hybrid_profiles
            else:
                import hybrid_profiles
            row.update(hybrid_profiles.details(data, cuda=row["hybrid_cuda"], variant=row.get("hybrid_variant")))
            plugin = offline._location(data, record["current"]) / "p"
            runtimes = offline.HYBRID_RUNTIMES[row["hybrid_variant"]]
            if "torch-cuda" in offline.hybrid_variants(row["version"]):
                row.update(hybrid_torch="torch" in runtimes, hybrid_ort="ort" in runtimes, hybrid_ov="ov" in runtimes)
            row["hybrid_policy_version"] = int((plugin / "hybrid/policy.py").is_file())
            beatrice = all((plugin / name).is_file() for name in offline.BEATRICE_FILES)
            row["hybrid_beatrice_ov"] = (beatrice and "ov" in runtimes
                                         and (plugin / "hybrid/beatrice_ov.py").is_file())
            row["hybrid_beatrice"] = beatrice and ("ort" in runtimes or row["hybrid_beatrice_ov"])
            row["hybrid_precision"] = hybrid_profiles.supports_precision(plugin)
            row["hybrid_pitch_batch"] = "torch" in runtimes and hybrid_profiles.supports_pitch_batch(plugin)
            if ("ov" in runtimes or "ort" in runtimes) and hybrid_profiles.supports_cpu_policy(plugin):
                row["hybrid_cpu_sets"] = {k: len(v) for k, v in hybrid_profiles.cpu_sets().items()}
            row["hybrid_rtx_only"] = row["hybrid_variant"] == "rtx-only"
            if row["hybrid_rtx_only"]:
                row["hybrid_preset_cache"] = True
                row["hybrid_rtx_fast"] = hybrid_profiles.supports_rtx_fast(plugin)
            elif row["hybrid_variant"] in offline.HYBRID_RTX_VARIANTS:
                worker = plugin / "hybrid/hybrid_worker.py"
                row["hybrid_preset_cache"] = worker.is_file() and b"hybridPredict" in worker.read_bytes()
            row["hybrid_ov_gpu"] = ("ov" in runtimes and
                                   (plugin / "hybrid/ov_gpu.py").is_file())
            release, _, preview = row["version"].partition("+")[0].partition("-")
            version = tuple(map(int, release.split(".")))
            row["hybrid_beatrice_gpu"] = (row["hybrid_beatrice_ov"] and row["hybrid_ov_gpu"]
                                           and (version > (1, 15, 0) or (version == (1, 15, 0)
                                                and preview not in ("rc.1", "rc.2", "rc.3", "rc.4"))))
            row["hybrid_rocm"] = ("ort" in runtimes and
                                  (plugin / "hybrid/rocm.py").is_file())
            row["hybrid_npu"] = row["hybrid_ov_gpu"] and version >= (1, 14, 0)
            row["hybrid_stage_options"] = version > (1, 5, 0) or (version == (1, 5, 0) and not preview)
        rows.append(row)
    return rows


def _installed(records, engine_id):
    if engine_id not in records:
        raise ValueError(f"Engine is not installed: {engine_id}")
    return records[engine_id]


def select_engine(data, engine_id, probe=None):
    with offline.lock(data):
        records = offline._records(offline._state(data))
        item = _installed(records, engine_id)["current"]
        if probe is None:
            # Selecting an installed package only changes the pointer. Do not
            # execute it here. The start path verifies the entire runtime
            # under the component lock before handing it to a new process.
            offline._verified(data, item, verify_runtime=False)
            offline._plugin(data, item)
            offline._publish(data, records, engine_id)
            return offline.status(data)
        offline._verified(data, item)
        return offline._activate(data, item, probe, selecting=True)


def uninstall_engine(data, engine_id):
    """Remove only the requested engine. Preserve models, settings, weights and shared environments."""
    with offline.lock(data):
        state = offline._state(data)
        records = offline._records(state)
        active = offline._engine(state["current"])
        record = _installed(records, engine_id)
        if active == engine_id and len(records) > 1:
            raise RuntimeError("Select another engine before uninstalling the active one")
        folders = []
        for item in offline._installations(record):
            folder = offline._location(data, item)
            if {p.name for p in folder.iterdir()} != {"receipt.json", offline.MANIFEST, offline.INDEX, "p"}:
                raise ValueError("Unexpected files in engine directory")
            with offline._source(folder, installed=True) as source:
                if source.inspect()["sha256"] != item["manifest"] or source.manifest["engine"] != engine_id:
                    raise ValueError("Engine package mismatch")
                source.verify()
            folders.append((folder, offline._plain(folder)))
        del records[engine_id]
        if records:
            offline._publish(data, records, active)
        else:
            (data / "state/active.json").unlink()
        for folder, identity in folders:
            offline._discard_failed(data, folder, identity)
        return offline.status(data)
