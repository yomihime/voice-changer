"""Installed engines share verified runtimes. Only one engine is published to the Host."""

if __package__:
    from . import offline
else:
    import offline


def list_engines(data):
    state = offline._state(data)
    active = offline._engine(state["current"])
    rows = []
    for key, record in offline._records(state).items():
        row = dict(offline._details(record), active=key == active)
        if key == "rvc-hybrid":
            if __package__:
                from . import hybrid_profiles
            else:
                import hybrid_profiles
            row.update(hybrid_profiles.details(data, cuda=row["hybrid_cuda"]))
        rows.append(row)
    return rows


def _installed(records, engine_id):
    if engine_id not in records:
        raise ValueError(f"Engine is not installed: {engine_id}")
    return records[engine_id]


def select_engine(data, engine_id, probe):
    with offline.lock(data):
        records = offline._records(offline._state(data))
        item = _installed(records, engine_id)["current"]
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
