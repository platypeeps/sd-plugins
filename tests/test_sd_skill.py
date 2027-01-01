"""`sd skill list` against a temporary database. The skill trial is gone (sd:13637)."""

import json
import tempfile
import unittest
from pathlib import Path

from tests.skills_support import clean_environment, sd, setUpModule  # noqa: F401

import sd_db  # noqa: E402


class TrialCase(unittest.TestCase):
    """A scratch home with a real database in it."""

    def setUp(self):
        self._scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self._scratch.cleanup)
        self.home = Path(self._scratch.name).resolve()
        sd_db.initialise(home=self.home)
        self.connection = sd_db.connect(sd_db.default_path(self.home))
        self.addCleanup(self.connection.close)


class TheTrialIsGone(TrialCase):
    def test_the_try_verb_is_gone(self):
        """sd:13637: `sd skill` lost its try verb with the trial table."""
        done = sd("skill", "try", "sd-watchlist", env=clean_environment(HOME=str(self.home)), cwd=tempfile.gettempdir())
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("invalid choice: 'try'", done.stderr)

class TheListVerb(TrialCase):
    """`sd skill list --usage` prints each skill's recorded uses, so a roster decision reads the data."""

    def run_list(self, *flags: str) -> tuple[int, str]:
        done = sd("skill", "list", *flags, env=clean_environment(HOME=str(self.home)), cwd=tempfile.gettempdir())
        return done.returncode, done.stdout + done.stderr

    def line(self, output: str, name: str) -> str:
        return next(line for line in output.splitlines() if line.startswith(f"{name}  "))

    def test_usage_prints_the_count_recorded_for_each_skill(self):
        for surface in ("claude", "claude", "codex"):
            sd_db.record_skill_use(self.connection, "sd-check", surface=surface)
        rc, output = self.run_list("--usage")
        self.assertEqual(rc, 0, output)
        self.assertIn("uses=3", self.line(output, "sd-check"))
        self.assertIn("uses=0", self.line(output, "sd-ship"))

    def test_usage_prints_each_skills_last_use_for_the_weekly_audit(self):
        """pack sd:5992: the KISS audit lists unused skills; an all-time count cannot say "not lately"."""
        sd_db.record_skill_use(self.connection, "sd-check", surface="claude", timestamp="2026-08-01T09:00:00Z")
        sd_db.record_skill_use(self.connection, "sd-check", surface="codex", timestamp="2026-09-02T09:00:00Z")
        rc, output = self.run_list("--usage")
        self.assertEqual(rc, 0, output)
        self.assertIn("uses=2  last=2026-09-02", self.line(output, "sd-check"))
        self.assertIn("uses=0  last=never", self.line(output, "sd-ship"))
        rc, output = self.run_list("--json")
        skills = {skill["name"]: skill for skill in json.loads(output)["skills"]}
        self.assertEqual(skills["sd-check"]["last"][:19], "2026-09-02T09:00:00")
        self.assertIsNone(skills["sd-ship"]["last"])

    def test_the_default_listing_prints_no_count(self):
        sd_db.record_skill_use(self.connection, "sd-check", surface="claude")
        rc, output = self.run_list()
        self.assertEqual(rc, 0, output)
        self.assertNotIn("uses=", output)

    def test_the_default_listing_prints_each_skills_last_use(self):
        """pack sd:5992: the audit reads the last use with no flag; the operator wants no new flags."""
        sd_db.record_skill_use(self.connection, "sd-check", surface="claude", timestamp="2026-09-02T09:00:00Z")
        rc, output = self.run_list()
        self.assertEqual(rc, 0, output)
        self.assertIn("sd-check  path  last=2026-09-02  ", self.line(output, "sd-check"))
        self.assertIn("sd-ship  path  last=never  ", self.line(output, "sd-ship"))


if __name__ == "__main__":
    unittest.main()
