"""Run sweep for the Work and Personal realms (sd:5096, sd:5097), ported from the core's `test_v2_tasks_sweep` (sd:15142).

`request` starts that realm's sweep in the background and answers 202 at once; a second start for the same realm while
its run holds the lock is a 409 and starts nothing, while the other realm still starts; any other body raises
`ValueError`. `status` reads each realm's record and whether a run holds its lock.

The runner here is a stub (`sd_mail_realm_sweep.RUNNER`) that counts its runs, waits for a release file and writes the record a
finished run writes. No test calls claude, Gmail or launchctl.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.mail_support import LIB

import sd_mail_realm_sweep as realm_sweep
import sd_mail_sweep as sweep

STUB = r'''import json, os, pathlib, sys, time
here = pathlib.Path(__file__).resolve().parent
realm = sys.argv[2]
assert sys.argv[1] == "run"
with open(here / f"runs-{realm}.txt", "a") as runs:
    runs.write("run\n")
started = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
for _ in range(600):
    if (here / f"release-{realm}").exists():
        break
    time.sleep(0.05)
state = pathlib.Path(os.environ["XDG_STATE_HOME"]) / "system" / f"{realm}-sweep"
(state / "last.json").write_text(json.dumps({"state": "done", "exit": 0, "started": started, "finished": started,
                                             "reason": "filed brief; RESULT: ok", "log": "x.log"}))
'''


def wait(test, until, what):
    for _ in range(200):
        if until():
            return
        time.sleep(0.05)
    test.fail(f"timed out waiting for {what}")


class RunRealmSweep(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "stub.py").write_text(STUB)
        for patch in (mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "state")}),
                      mock.patch.object(realm_sweep, "RUNNER", (sys.executable, str(self.root / "stub.py")))):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.finish)

    def finish(self):
        for realm in ("work", "personal"):
            (self.root / f"release-{realm}").touch()
            wait(self, lambda *, realm=realm: not sweep.status(realm)["running"], f"the {realm} run to end")

    def runs(self, realm):
        try:
            return len((self.root / f"runs-{realm}.txt").read_text().splitlines())
        except FileNotFoundError:
            return 0

    def start(self, realm):
        return sweep.request({"realm": realm})(None)

    def test_one_run_per_realm_and_the_other_realm_still_starts(self):
        status, body = self.start("work")
        self.assertEqual(status, 202, body)
        self.assertEqual(body["command"], f"PYTHONPATH={sweep.DASHBOARD} python3 {LIB / 'sd_mail_realm_sweep.py'} run work")
        wait(self, lambda: self.runs("work") == 1, "the work run")
        self.assertTrue(sweep.status("work")["running"])

        status, body = self.start("work")
        self.assertEqual(status, 409, body)
        self.assertIn("A work sweep is already running", body["error"])
        status, body = self.start("personal")
        self.assertEqual(status, 202, body)
        wait(self, lambda: self.runs("personal") == 1, "the personal run")
        time.sleep(0.3)
        self.assertEqual(self.runs("work"), 1)

        self.finish()
        doc = {realm: sweep.status(realm) for realm in sweep.REALMS}
        self.assertEqual([(doc[r]["running"], doc[r]["last"]["state"]) for r in ("work", "personal")],
                         [(False, "done"), (False, "done")])
        status, body = self.start("work")
        self.assertEqual(status, 202, body)
        wait(self, lambda: self.runs("work") == 2, "the second work run")

    def test_any_other_body_is_refused_before_anything_starts(self):
        for payload in ({}, {"realm": "hoa"}, {"realm": "elsewhere"}, {"realm": "work", "repo": "/elsewhere"}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                sweep.request(payload)
        self.assertEqual((self.runs("work"), self.runs("personal")), (0, 0))

    def test_before_any_run_each_realm_reads_never(self):
        doc = {realm: sweep.status(realm) for realm in sweep.REALMS}
        self.assertEqual({r: (w["running"], w["last"]["state"]) for r, w in doc.items()},
                         {"work": (False, "never"), "personal": (False, "never")})

    def test_a_start_whose_run_left_no_record_reads_failed(self):
        (self.root / "stub.py").write_text("raise SystemExit('no such interpreter')\n")
        self.assertEqual(self.start("work")[0], 202)
        wait(self, lambda: not sweep.status("work")["running"], "the work run to end")
        last = sweep.status("work")["last"]
        self.assertEqual((last["state"], last["exit"]), ("failed", None))
        self.assertIn("no such interpreter", Path(last["log"]).read_text())

    def test_a_record_that_is_no_object_is_named_not_raised(self):
        record = sweep.state_dir("work") / "last.json"
        record.parent.mkdir(parents=True)
        for text in ("[]", "7", "{"):
            with self.subTest(text=text):
                record.write_text(text)
                self.assertIn("last.json did not read", sweep.status("work")["error"])


if __name__ == "__main__":
    unittest.main()
