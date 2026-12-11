import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "annual-work-explorer/scripts"))
from report import highlights
from stages import group, metrics, propose, topic_plan
from normalize import normalize_pr


class StageTests(unittest.TestCase):
    def test_grouped_unassigned_and_non_epic_work_reconcile(self):
        def epic(title):
            return dict(summary=title, issue_type="Epic", parent=None, components=[])

        issues = {"APP-1": epic("Sync publishing"), "APP-2": epic("Sync notifications"),
                  "APP-3": epic("Unrelated infrastructure"),
                  "APP-11": dict(summary="Publishing task", issue_type="Task", parent="APP-1", components=[]),
                  "APP-12": dict(summary="Publishing subtask", issue_type="Subtask", parent="APP-11", components=[]),
                  "APP-31": dict(summary="Infrastructure task", issue_type="Task", parent="APP-3", components=[]),
                  "APP-99": dict(summary="Standalone task", issue_type="Task", parent=None, components=[])}
        time = "2026-01-03T11:00:00+00:00"
        prs, worklogs = [], []
        for number, (key, hours, lines) in enumerate((("APP-12", 1, 10), ("APP-31", 2, 20), ("APP-99", 3, 30)), 1):
            pr = dict(repo="app", id=number, author="bb", source=f"fix/{key}", target="dev", state="merged",
                      closed=time, issue=key, reviews=[], commits=[dict(sha=str(number), patch=str(number),
                      date=time, author="test@example.org", subject=f"fix({key}): implement work",
                      files=[dict(path="app.py", lines=lines), dict(path="README.md", lines=1)])])
            prs.append(pr)
            worklogs.append(dict(id=str(number), issue=key, author="jira", started=time,
                                 seconds=hours*3600, pr=["app", number]))
        worklogs.append(worklogs[0])
        prs.append(dict(repo="app", id=4, author="other", source="fix/APP-11", target="dev", state="open",
                        closed=None, issue="APP-11", reviews=[dict(actor="bb", date=time, kind="review-comment")]*2,
                        commits=[]))
        snapshot = dict(year=2026, timezone="Europe/Amsterdam", verified_months=list(range(1, 13)), issues=issues,
                        person=dict(display="Fixture", jira="jira", bitbucket="bb", emails=["test@example.org"]),
                        repos={"app": dict(static=["dev", "main"], development=["dev"], branch_pattern=r"fix/APP-\d+")},
                        prs=prs, worklogs=worklogs)
        grouped = group(snapshot, "fixture")
        summaries = dict(epics={key: {} for key in ("APP-1", "APP-2", "APP-3")},
                         issues={key: dict(epic=row["epic"]) for key, row in grouped["issues"].items()})
        plan = topic_plan(summaries, [dict(name="Sync", epics=["APP-1", "APP-2"], rationale="Two Sync epics")])
        recorded = metrics(grouped, plan)
        result = highlights(recorded, recorded["issue_topics"])
        self.assertEqual(grouped["issues"]["APP-12"]["epic"], "APP-1")
        self.assertIsNone(grouped["issues"]["APP-99"]["epic"])
        self.assertEqual(plan["unassigned_epics"], ["APP-3"])
        self.assertEqual(result["seconds"], 21600)
        self.assertEqual(result["buckets"], {"code": 60, "prose": 3})
        self.assertEqual(result["annual_rate"], 10)
        self.assertEqual(result["peak_months"], [1])
        self.assertEqual(result["topic_coverage"], {"seconds": 3600, "code_lines": 10})
        self.assertEqual(result["leading_topics"], {"hours": ["Sync"], "churn": ["Sync"]})
        self.assertEqual(result["closed"], {"merged": 3})
        self.assertEqual(result["reviewed"], [("app", 4)])
        self.assertEqual(result["pr_effort"][0], dict(repo="app", pr=3, seconds=10800))
        distinct = topic_plan(summaries, [dict(name="Infrastructure", epics=["APP-3"], rationale="Manual refinement")])
        refined = metrics(grouped, distinct)
        self.assertEqual(refined["grouping"], recorded["grouping"])
        self.assertEqual(highlights(refined, refined["issue_topics"])["topic_coverage"],
                         {"seconds": 7200, "code_lines": 20})

    def test_discovery_leaves_an_unrelated_epic_unassigned(self):
        summaries = dict(epics={
            "APP-1": dict(title="Sync publishing exports", components=[], summary="Sync publishing", children=[], related=[]),
            "APP-2": dict(title="Sync publishing notices", components=[], summary="Sync publishing", children=[], related=[]),
            "APP-3": dict(title="Unrelated monitoring", components=[], summary="Logs", children=[], related=[]),
        }, issues={})
        topics = propose(summaries, 0.3)
        self.assertEqual([row["epics"] for row in topics], [["APP-1", "APP-2"]])

    def test_merge_and_review_evidence_without_full_activity(self):
        date = "2026-01-03T11:00:00+00:00"
        payload = dict(pr=dict(id=1, state="MERGED", author={"uuid": "author"}, updated_on="2026-03-01T10:00:00Z",
                               created_on="2026-01-03T08:00:00Z",
                               source={"branch": {"name": "fix/APP-1"}}, destination={"branch": {"name": "dev"}}),
                       activity=None, comments=[dict(id=42, user={"uuid": "reviewer"}, created_on="2026-01-03T09:00:00Z",
                                                     content={"raw": "Add a test for this regression."}),
                                                dict(id=43, user={"uuid": "reviewer"}, created_on=date, pending=True)],
                       issue_keys=["APP-1"], git_records=[],
                       git_merge=dict(provider_hash="verified", sha="verified-sha", committed=date))
        window = dict(start="2026-01-01", end="2026-02-01", timezone="Europe/Amsterdam")
        pr = normalize_pr("app", payload, window, "APP")
        self.assertEqual(pr["closed"], date)
        self.assertIn("Bitbucket merge commit", pr["closure_source"])
        self.assertEqual([event["id"] for event in pr["reviews"]], [42])
        self.assertEqual(pr["reviews"][0]["themes"], ["Correctness and edge cases", "Tests and validation"])
        self.assertEqual(pr["timing"]["creation_to_merge_seconds"], 10800)
        self.assertEqual(pr["timing"]["creation_to_first_pre_merge_comment_seconds"], 3600)
        self.assertEqual(pr["timing"]["first_comment_to_merge_seconds"], 7200)
        payload["git_merge"].pop("provider_hash")
        self.assertIsNone(normalize_pr("app", payload, window, "APP")["closed"])


if __name__ == "__main__":
    unittest.main()
