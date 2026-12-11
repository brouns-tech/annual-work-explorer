import asyncio
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "annual-work-explorer/scripts"))
import capture
import normalize
import report
import stages


PROFILE = dict(version=1, site=dict(id="jira-id", name="Site", url="https://site.example",
                                  project=dict(id="p1", key="APP", name="App")),
               workspace=dict(id="workspace-id", name="Workspace", slug="test"),
               person=dict(display="Contributor", aliases=[], jira="jira-user", bitbucket="bb-user",
                           emails=["user@example.org"], excluded_emails=[]))
POLICY = dict(static=["main", "dev"], development=["dev"], branch_pattern=r"fix/APP-\d+", evidence="fixture")
SPEC = dict(start="2026-01-01", end="2026-02-01", timezone="Europe/Amsterdam", jira_issues=["APP-1"],
            repositories={"example": dict(pull_requests=[1], policy=POLICY)})


def jet_fixture(db_path, *, project="APP", additive=False):
    with sqlite3.connect(db_path) as db:
        db.executescript("""
            PRAGMA application_id = 1246057521;
            PRAGMA user_version = 2;
            CREATE TABLE export_metadata(site_id TEXT);
            CREATE TABLE snapshot_metadata(payload TEXT);
            CREATE TABLE issues(id TEXT, key TEXT, payload TEXT);
            CREATE TABLE issue_selection(issue_id TEXT, role TEXT);
            CREATE TABLE issue_comments(issue_id TEXT, id TEXT, position INTEGER, payload TEXT);
            CREATE TABLE worklogs(id TEXT, issue_id TEXT, author_account_id TEXT, started_at TEXT, duration_seconds INT, payload TEXT);
            INSERT INTO export_metadata VALUES ('jira-id');
            INSERT INTO issues VALUES ('issue', 'APP-1', '{"fields":{"summary":"Test"}}');
            INSERT INTO issue_selection VALUES ('issue', 'seed');
            INSERT INTO issue_comments VALUES ('issue', 'comment', 0, '{"body":"Comment read only from SQLite"}');
            INSERT INTO worklogs VALUES ('log', 'issue', 'jira-user', '2026-01-01T10:00:00+00:00', 3600, '{}');
        """)
        db.execute("INSERT INTO snapshot_metadata VALUES (?)", (json.dumps(dict(
            project=project, requested_keys=["APP-1"], seed_filter=None, context="related", gaps=[], additive=additive)),))


async def bb_fixture(bridge, repos, project, gaps):
    gaps.append("PR activity unavailable")
    commit = dict(sha="sha", author="user@example.org", subject="fix: test", date="2026-01-01T10:00:00+00:00",
                  files=[dict(path="script.py", lines=3)], patch="patch")
    pr = dict(id=1, state="MERGED", author=dict(uuid="bb-user"), source=dict(branch=dict(name="fix/APP-1")),
              destination=dict(branch=dict(name="dev")))
    return {"example": dict(repository=dict(uuid="repo-id"), policy=POLICY, selected_pull_requests=[1],
                            pull_requests={"1": dict(pr=pr, issue_keys=["APP-1"], activity=None,
                                                     git_records=[commit])})}


class CaptureTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def first_capture(self):
        with patch.object(capture, "capture_bitbucket", side_effect=bb_fixture):
            pending = capture.capture(self.root, PROFILE, SPEC, refresh=False, prepare=True)
        self.assertEqual(pending["status"], "awaiting-jet")
        self.assertFalse((self.root / "current.json").exists())
        jet = self.root / "export.sqlite"
        jet_fixture(jet)
        with patch.object(capture.BitbucketBridge, "call", side_effect=AssertionError("unexpected source access")):
            return capture.capture(self.root, PROFILE, SPEC, refresh=False, jira_db=jet)

    def test_completed_capture_reuses_without_sources_and_drives_report(self):
        first = self.first_capture()
        self.assertFalse(first["reused"])
        original_open = Path.open

        def read_only(path, mode="r", *args, **kwargs):
            self.assertIn(mode, {"r", "rb"}, "offline reuse must not open files for writing")
            return original_open(path, mode, *args, **kwargs)

        with patch.object(capture.BitbucketBridge, "call", side_effect=AssertionError("unexpected source access")), \
             patch.object(Path, "open", read_only):
            again = capture.capture(self.root, PROFILE, SPEC, refresh=False)
            result = report.report(normalize.normalize(self.root))
        self.assertTrue(again["reused"])
        self.assertEqual(again["directory"], first["directory"])
        self.assertEqual(result["seconds"], 3600)
        self.assertEqual(result["buckets"]["code"], 3)
        self.assertEqual(result["closed"], {})
        self.assertIn("PR activity unavailable", result["notes"])
        directory = Path(first["directory"])
        self.assertFalse((directory / "jira-context.json").exists())
        grouped = stages.group(normalize.normalize(self.root), "fixture")
        summary = stages.summarize(grouped, directory)["issues"]["APP-1"]
        self.assertEqual(summary["evidence"]["comments"], [{"id": "comment", "excerpt": "Comment read only from SQLite"}])

    def test_failed_refresh_preserves_current_and_tampering_is_rejected(self):
        first = self.first_capture()
        with patch.object(capture, "capture_bitbucket", side_effect=ValueError("interrupted")):
            with self.assertRaisesRegex(ValueError, "interrupted"):
                capture.capture(self.root, PROFILE, SPEC, refresh=True, prepare=True)
        directory, _ = capture.completed(self.root)
        self.assertEqual(directory, Path(first["directory"]))
        self.assertEqual(len(list(self.root.glob("capture-*"))), 2)
        with self.assertRaisesRegex(ValueError, "different profile or scope"):
            capture.capture(self.root, PROFILE, dict(SPEC, end="2026-03-01"), refresh=False)
        (directory / "bitbucket.json").write_text(json.dumps({}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "integrity check failed"):
            normalize.normalize(self.root)

    def test_rejects_mismatched_sqlite_without_replacing_current_capture(self):
        first = self.first_capture()
        with patch.object(capture, "capture_bitbucket", side_effect=bb_fixture):
            capture.capture(self.root, PROFILE, SPEC, refresh=True, prepare=True)
        bad = self.root / "wrong-scope.sqlite"
        jet_fixture(bad, project="OTHER")
        with self.assertRaisesRegex(ValueError, "does not match the prepared Jira scope"):
            capture.capture(self.root, PROFILE, SPEC, refresh=True, jira_db=bad)
        self.assertEqual(capture.completed(self.root)[0], Path(first["directory"]))

    def test_managed_index_requires_additive_and_rejects_narrowing(self):
        with patch.object(capture, "capture_bitbucket", side_effect=bb_fixture):
            pending = capture.capture(self.root, PROFILE, SPEC, refresh=False, prepare=True)
        index = self.root / "jet.sqlite"
        self.assertEqual(pending["jet_db"], str(index))
        self.assertIn("--additive", pending["jet_command"])
        jet_fixture(index)
        with self.assertRaisesRegex(ValueError, "Expected an additive JET snapshot"):
            capture.capture(self.root, PROFILE, SPEC, refresh=False, import_index=True)
        self.assertFalse((self.root / "current.json").exists())
        index.unlink()
        jet_fixture(index, additive=True)
        first = capture.capture(self.root, PROFILE, SPEC, refresh=False, import_index=True)
        saved = Path(first["directory"]) / "jira.sqlite"
        self.assertNotEqual(saved, index)
        with patch.object(capture, "capture_bitbucket", side_effect=bb_fixture):
            with self.assertRaisesRegex(ValueError, "different Jira scope"):
                capture.capture(self.root, PROFILE, dict(SPEC, jira_context="none"), refresh=True, prepare=True)
            again = capture.capture(self.root, PROFILE, dict(SPEC, jira_issues=["APP-1", "APP-2"]),
                                    refresh=True, prepare=True)
        self.assertEqual(again["jet_db"], str(index))
        self.assertEqual(capture.completed(self.root)[0], saved.parent)

    def test_squash_uses_provider_originals_and_skips_destination_commit(self):
        originals, squash = ["a" * 40, "b" * 40], "c" * 40

        class Bitbucket:
            workspace = "test"

            async def bb(self, name, slug, **kwargs):
                return {"getBitbucketRepository": dict(full_name="test/app", uuid="repo", mainbranch={"name": "main"}),
                        "getBitbucketRepoPullRequest": dict(id=1, title="fix(APP-1): do work", state="MERGED",
                            merge_commit={"hash": squash[:12]}, source={"branch": {"name": "fix/APP-1"}},
                            destination={"branch": {"name": "dev"}})}[name]

            async def bb_rest(self, slug, endpoint):
                return [{"hash": sha} for sha in originals] if endpoint.endswith("/commits") else []

            async def bb_pages(self, *args, **kwargs):
                return []

        squash_data = f"{squash}\0{'d' * 40}\0{ '2026-01-03T11:00:00+00:00'}\0Squash"
        repos = {"app": dict(pull_requests=[1], clone="clone", policy=POLICY)}
        with patch.object(capture, "verify_clone"), patch.object(capture, "git", side_effect=[squash, squash_data]), \
             patch.object(capture, "read_commit", side_effect=lambda _, sha: {"sha": sha}) as read_commit:
            captured = asyncio.run(capture.capture_bitbucket(Bitbucket(), repos, "APP", []))
        self.assertEqual(captured["app"]["pull_requests"]["1"]["git_records"], [{"sha": sha} for sha in originals])
        self.assertEqual(read_commit.call_count, 2)
