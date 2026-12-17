"""Local release checks. Does not create tags, publish files or contact GitHub."""
import argparse
import json
from pathlib import Path

if __package__:
    from . import alpha, build_desktop as desktop
else:
    import alpha
    import build_desktop as desktop


VERSION = "0.2.0-beta"
SEQUENCE = 3
HYBRID = "1.16.0"
FEED = "https://raw.githubusercontent.com/yomihime/voice-changer/updates/preview/windows-x64/desktop.json"
ASSETS = f"https://github.com/yomihime/voice-changer/releases/download/v{VERSION}/"
PUBLIC = Path(__file__).with_name("release-public.pem")


def verify(folder, previous):
    key = desktop.serialization.load_pem_public_key(PUBLIC.read_bytes())
    raw = json.loads((folder / desktop.INDEX).read_bytes())
    catalog = desktop.check_catalog(desktop.verified_payload(raw, key))
    date = catalog.get("publishedAt")
    alpha.require(catalog["schema"] == 2 and catalog["sequence"] == SEQUENCE and "expires" not in catalog
                  and type(date) is int and 0 < date <= 32535215999, "Unexpected release metadata")
    items = catalog["components"]
    alpha.require(items.keys() == desktop.APP.keys() | desktop.ENGINE_PROFILES.keys(), "Incomplete release")
    alpha.require(items["rvc-hybrid"]["version"] == HYBRID, "Unexpected Hybrid version")
    old = desktop.bootstrap_alpha(previous)["components"]
    inherited = {k: old[k] for k in ("vcc", "rvc-official")}
    alpha.verify_archives(folder, catalog, VERSION, ASSETS, FEED, key, inherited)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--previous", type=Path, required=True)
    args = parser.parse_args()
    verify(args.folder.resolve(), args.previous.resolve())
