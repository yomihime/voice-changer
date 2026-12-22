"""Source history, immutable tags and the release / snapshot boundary."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import release, source_manifest as sources


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.data = json.loads((sources.HISTORY / "v1.0.0-rc.2.json").read_bytes())
        self.refs = sources.validate(self.data)

    def test_history(self):
        files = sorted(sources.HISTORY.glob("v*.json"))
        history = {f.stem: json.loads(f.read_bytes()) for f in files}
        for label, data in history.items():
            sources.validate(data)
            self.assertEqual(data["repositories"]["voice-changer"]["tag"], label)
        self.assertEqual(history["v0.2.0-beta"]["repositories"]["voice-changer-hybrid"],
                         history["v0.3.0-beta"]["repositories"]["voice-changer-hybrid"])
        self.assertEqual(history["v0.1.0-alpha.1"]["catalog"]["sha256"], release.desktop.ALPHA1_SHA256)

    def test_archived_catalogs_need_no_channel_branch(self):
        def branch(repo):
            return "master" if repo == "voice-changer" else "main"

        with patch.object(sources, "git") as git, patch.object(sources, "branch", side_effect=branch):
            for path in sources.HISTORY.glob("v*.json"):
                sources.verify_snapshot(json.loads(path.read_bytes()), path.parent / "catalogs" / path.stem)
            git.assert_not_called()
            self.data["catalog"]["sequence"] += 1
            with self.assertRaisesRegex(ValueError, "differs"):
                sources.verify_snapshot(self.data, sources.HISTORY / "catalogs/v1.0.0-rc.2")

    def test_no_silent_loss_of_snapshot(self):
        with patch.object(sources, "HISTORY", self.dir):
            sources.write(self.dir / "v1.0.0-rc.2.json", self.data)
            (self.dir / "catalogs").mkdir()
            with self.assertRaisesRegex(ValueError, "Incomplete history"):
                sources.verify_history()

    def test_invalid_ref_and_path_never_reach_git(self):
        with patch.object(sources, "git") as git:
            for label in ["../../master", "--help", "main", "v1.0.0^{}"]:
                with self.assertRaises(ValueError):
                    sources.historic(label)
            self.data["repositories"]["voice-changer"]["commit"] = "master"
            with self.assertRaises(ValueError):
                sources.check(self.data)
            git.assert_not_called()

    def test_moved_tag_or_gitlink_is_rejected(self):
        with patch.object(sources, "pinned", return_value={}):
            with self.assertRaisesRegex(ValueError, "gitlinks"):
                sources.check(self.data)
        with patch.object(sources, "pinned", return_value=self.refs), \
                patch.object(sources, "git", return_value="1.18.0-rc.2"), \
                patch.object(sources, "commit", side_effect=lambda name, ref:
                             "a" * 40 if ref.startswith("refs/") else ref):
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                sources.check(self.data, allow_missing=True)

    def test_no_partial_tag_creation_on_inconsistent_history(self):
        f = self.dir / "manifest.json"
        sources.write(f, self.data)
        with patch.object(sources, "check", side_effect=[{("repo", "tag"): "x"},
                                                       {("repo", "tag"): "y"}]), \
                patch.object(sources, "git") as git:
            with self.assertRaisesRegex(ValueError, "Inconsistent"):
                sources.tag_plan([f, f], apply=True)
            git.assert_not_called()

    def test_dirty_worktree_blocks_public_build(self):
        with patch.object(sources, "pinned", return_value=self.refs), \
                patch.object(sources, "commit", return_value=self.refs["voice-changer"]), \
                patch.object(sources, "git", return_value=" M file"):
            with self.assertRaisesRegex(ValueError, "Dirty"):
                sources.freeze()

    def test_dry_run_never_builds(self):
        with patch.object(sources, "export") as export:
            sources.build(self.data, True)
            export.assert_not_called()

    def test_latest_uses_exact_branch_tips_after_discovery(self):
        def remote(name, *args):
            if args[0] == "ls-remote":
                return self.refs[name] + "\t" + args[-1]
            if args[0] == "fetch":
                self.assertEqual(args[-1], self.refs[name])
                return ""
            self.fail(args)

        with patch.object(sources, "git", side_effect=remote), \
                patch.object(sources, "branch", return_value="main"), \
                patch.object(sources, "commit", side_effect=lambda _, sha: sha):
            result = sources.latest()
        self.assertEqual({k: v["commit"] for k, v in result["repositories"].items()}, self.refs)

    def test_receipt_binds_sources_to_catalog(self):
        def record(refs, payload, digest):
            return dict(self.data, catalog=dict(self.data["catalog"], sha256=digest))

        with patch.object(release, "read_signed", return_value={}), \
                patch.object(sources, "record", side_effect=record), \
                patch.object(sources, "check"):
            folder = self.dir / "build"
            folder.mkdir()
            index = folder / "desktop.json"
            index.write_bytes(b"original")
            expected = release.source_receipt(folder, self.refs)
            self.assertEqual(release.source_receipt(folder), expected)
            index.write_bytes(b"another")
            with self.assertRaisesRegex(ValueError, "receipt"):
                release.source_receipt(folder)
