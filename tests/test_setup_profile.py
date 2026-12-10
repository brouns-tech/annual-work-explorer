import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "annual-work-explorer/scripts/setup_profile.py"


class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *args, data=None, check=True):
        return subprocess.run([sys.executable, SCRIPT, *args], input=data, text=True,
                              capture_output=True, check=check)

    def test_exact_author_and_optional_alias(self):
        repo = self.root / "clone"
        subprocess.run(["git", "init", "-q", repo], check=True)
        for name, email in [("Avery", "first@example.org"), ("AVERY", "FIRST@example.org"),
                            ("Avery Chen", "other@example.org"), ("A. Chen", "alias@example.org")]:
            env = dict(os.environ, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email,
                       GIT_COMMITTER_NAME="Bot", GIT_COMMITTER_EMAIL="bot@example.org")
            subprocess.run(["git", "-C", repo, "-c", "commit.gpgsign=false", "commit",
                            "--allow-empty", "-qm", "example"], env=env, check=True)
        base = ["discover", "--repo", repo, "--name", "Avery"]
        self.assertEqual(json.loads(self.cli(*base).stdout), ["first@example.org"])
        self.assertEqual(json.loads(self.cli(*base, "--name", "A. Chen").stdout),
                         ["alias@example.org", "first@example.org"])
        self.assertEqual(json.loads(self.cli("discover", "--repo", repo, "--name", "Missing").stdout), [])

    def test_private_resume_and_explicit_edits(self):
        directory = self.root / "year"
        p = dict(version=1, site=dict(id="site", name="Studio", url="https://studio.atlassian.net"),
                 workspace=dict(id="workspace", name="Studio", slug="studio"),
                 person=dict(display="Avery", aliases=[], jira="j", bitbucket="b",
                             emails=["a@example.org"], excluded_emails=["old@example.org"]))
        self.cli("save", directory, data=json.dumps(p))
        self.assertEqual((directory / "profile.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.cli("show", directory).stdout), p)
        p["person"]["display"] = "New name"
        self.assertNotEqual(self.cli("save", directory, data=json.dumps(p), check=False).returncode, 0)
        self.cli("save", directory, "--replace", data=json.dumps(p))
        bad = dict(p, person=dict(p["person"], emails=["OLD@example.org"]))
        self.assertNotEqual(self.cli("save", directory, "--replace", data=json.dumps(bad),
                                     check=False).returncode, 0)
        self.assertEqual(json.loads(self.cli("show", directory).stdout), p)
