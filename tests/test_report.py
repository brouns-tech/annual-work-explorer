import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "annual-work-explorer" / "scripts"))
from report import report


class ActivityLedgerTests(unittest.TestCase):
    def setUp(self):
        repo = "studio/app"
        author = "contributor@example.org"
        pull_requests, worklogs = [], []
        for number, (month, lines) in enumerate(((1, 12), (6, 45), (9, 28)), start=101):
            timestamp = f"2025-{month:02d}-15T10:00:00+01:00"
            issue = f"APP-{number}"
            pull_requests.append(dict(
                repo=repo, id=number, author="bb1", source=f"feat/{issue}-update", target="dev",
                state="merged", closed=timestamp, issue=issue, reviews=[],
                commits=[dict(sha=str(number), patch=str(number), author=author, date=timestamp,
                              subject="feat(app): update", files=[dict(path="app.py", lines=lines),
                              dict(path="config.json", lines=3), dict(path="notes.md", lines=7)])],
            ))
            worklogs.append(dict(id=str(number), issue=issue, author="j1", started=timestamp,
                                 seconds=3600, pr=[repo, number]))

        pull_requests.append(dict(
            repo=repo, id=104, author="bb2", source="fix/APP-104-update", target="dev",
            state="open", closed=None, issue="APP-104", commits=[],
            reviews=[dict(actor="bb1", date="2025-01-16T10:00:00+01:00", kind="review-comment")],
        ))
        self.snapshot = dict(
            year=2025, timezone="Europe/Amsterdam",
            person=dict(display="Contributor", jira="j1", bitbucket="bb1", emails=[author]),
            repos={repo: dict(static=["main", "dev"], development=["dev"],
                             branch_pattern=r"(feat|fix)/APP-\d+-[a-z-]+")},
            issues={}, verified_months=list(range(1, 13)), prs=pull_requests, worklogs=worklogs,
        )

    def test_patch_equivalence_and_promotions(self):
        original = self.snapshot["prs"][0]
        rebased = copy.deepcopy(original["commits"][0])
        rebased["sha"] = "f" * 40
        original["commits"].append(rebased)
        promotion = dict(original, id=900, source="dev", target="main")
        self.snapshot["repos"]["studio/app"]["development"].append("main")
        self.snapshot["prs"].append(promotion)
        result = report(self.snapshot)
        self.assertEqual(result["buckets"], {"code": 85, "data/config": 9, "prose": 21})
        self.assertEqual(result["closed"], {"merged": 3})
        self.assertEqual(result["peak_months"], [6])
        self.assertEqual(result["excluded"]["duplicate commit"], 1)

    def test_shared_issue_and_missing_logs(self):
        self.snapshot["verified_months"].remove(6)
        first = self.snapshot["worklogs"][0]
        first.pop("pr")
        self.snapshot["worklogs"].extend([first, dict(first, id="peer", author="j2")])
        r = report(self.snapshot)
        self.assertEqual(r["seconds"], 3 * 3600)
        self.assertNotIn(101, [p["pr"] for p in r["pr_effort"]])
        self.assertIsNone(r["months"][5]["rate"])
        self.assertIsNone(r["annual_rate"])
        self.assertEqual(r["peak_months"], [9])

    def test_dates_are_local_and_reviews_count_once(self):
        pr = self.snapshot["prs"][-1]
        pr["reviews"] *= 2
        self.snapshot["prs"][0]["closed"] = "2024-12-31T23:45:00Z"
        self.snapshot["prs"][1]["closed"] = "2025-12-31T23:45:00Z"
        r = report(self.snapshot)
        self.assertEqual(r["reviewed"], [("studio/app", 104)])
        self.assertEqual(r["closed"], {"merged": 2})


if __name__ == "__main__":
    unittest.main()
