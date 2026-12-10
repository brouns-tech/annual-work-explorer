import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "annual-work-explorer" / "scripts"))
from report import report


class ActivityLedgerTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = json.loads((ROOT / "examples" / "sample.json").read_text())

    def test_patch_equivalence_and_promotions(self):
        original = self.snapshot["prs"][0]
        rebased = copy.deepcopy(original["commits"][0])
        rebased["sha"] = "f" * 40
        original["commits"].append(rebased)
        promotion = dict(original, id=900, source="dev", target="main")
        self.snapshot["repos"]["studio/app"]["development"].append("main")
        self.snapshot["prs"].append(promotion)
        result = report(self.snapshot)
        self.assertEqual(result["buckets"], {"code": 3200, "data/config": 36, "prose": 84})
        self.assertEqual(result["closed"], {"merged": 12})
        self.assertEqual(result["peak_months"], [6])
        self.assertEqual(result["excluded"]["duplicate commit"], 1)

    def test_shared_issue_and_missing_logs(self):
        self.snapshot["verified_months"].remove(6)
        first = self.snapshot["worklogs"][0]
        first.pop("pr")
        self.snapshot["worklogs"].extend([first, dict(first, id="peer", author="j2")])
        r = report(self.snapshot)
        self.assertEqual(r["seconds"], 303*3600)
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
        self.assertEqual(len(r["reviewed"]), 4)
        self.assertEqual(r["closed"], {"merged": 11})


if __name__ == "__main__":
    unittest.main()
