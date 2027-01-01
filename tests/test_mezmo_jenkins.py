"""Mezmo's Jenkins view (sd:16130): `sd-mezmo jenkins` reads each open pull request's newest build into the workflow
database, and the page reads those rows alone.

A fake command stands in for `jenkins.sh`: it prints what the real one prints for each state. Every name is synthetic, as
the repository is public.
"""

from __future__ import annotations

import json
import os
import re
import select
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from tests.mezmo_support import PACK, PLUGIN, screens  # first: it puts the core on the path
from tests.test_cutover import Plugged
from sd_db import connect, initialise, writes
from sd_db.database import local_path
from sd_db.remote import BuildMismatch
from support import NOW, ScreenCase  # type: ignore[import-not-found]
from test_v2_read import READ_SHELL  # type: ignore[import-not-found]
from test_v2_tasks import MARKUP_JS, SHELL, STAND_IN  # type: ignore[import-not-found]
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]

JOB = "https://jenkins.example.test/job/tool/"
TOKEN = "ghp_" + "a" * 30
#: The real command's words for each state, by pull request number: what it prints, what it says on stderr, its exit.
TIMED = "jenkins.sh: timed out after 0 minutes waiting for example-org/tool#{n}: "
DOWN = "jenkins.sh: jenkins.example.test does not answer, and sdm status lists no answering port for it; is the SDM client connected?"
#: `$2` is `owner/repo#N`; `$HERE/<N>` holds a script body that answers for it.
FAKE = '#!/bin/sh\nHERE=$(dirname "$0")\necho "$*" >> "$HERE/calls"\nn=${2##*#}\n. "$HERE/$n"\n'


def later(minutes: int) -> str:
    return (datetime.fromisoformat(NOW.replace("Z", "+00:00")) + timedelta(minutes=minutes)).isoformat()


class Case(ScreenCase):
    def setUp(self):
        super().setUp()
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        self.command = self.bin / "jenkins.sh"
        self.command.write_text(FAKE)
        self.command.chmod(self.command.stat().st_mode | stat.S_IXUSR)
        writes.set_setting(self.connection, "mezmo.owners", "Example-Org, second-org")
        self.at = NOW
        clock = mock.patch.object(writes, "now", lambda: self.at)
        clock.start()
        self.addCleanup(clock.stop)

    def pull(self, number, answer="", *, repo="example-org/tool", state="open", filed=True, reason="filed", kind="pull"):
        writes.upsert_shadow(self.connection, tracker="github", url=f"https://github.com/{repo}/pull/{number}", repo=repo, number=number,
                             kind=kind, title="A change", state=state, author="operator", reason=reason, filed=filed)
        self.answers(number, answer)

    def answers(self, number, answer):
        (self.bin / str(number)).write_text(answer + "\n")

    def finished(self, number, build=7, result="SUCCESS", lines=()):
        said = "".join(f"printf '%s\\n' {shlex.quote(line)}\n" for line in lines)
        self.pull(number, f"echo 'job: {JOB}'\necho 'build {build}: {result}'\n{said}exit {int(result != 'SUCCESS')}")

    def waits(self, number, said):
        self.pull(number, f"echo 'job: {JOB}'\necho '{TIMED.format(n=number)}{said}' >&2\nexit 1")

    def down(self, number):
        self.pull(number, f"echo '{DOWN}' >&2\nexit 1")

    def run_it(self, code=0):
        said = []
        self.assertEqual(screens.jenkins.run(lambda: connect(self.path), str(self.command), said.append), code, said)
        return " ".join(said)

    def document(self, now=None):
        return screens.jenkins.document(self.connection, now or self.at)

    def rows(self, now=None):
        return {row["number"]: row for row in self.document(now)["rows"]}

    def calls(self):
        path = self.bin / "calls"
        return path.read_text().splitlines() if path.exists() else []


class TheCollector(Case):
    def test_it_asks_once_for_each_open_pull_request_the_operator_opened_for_a_named_owner(self):
        self.finished(1)
        self.finished(2)
        self.pull(3, state="merged")
        self.pull(4, filed=False, reason="watched")
        self.pull(5, repo="example-org-two/tool")
        self.pull(6, kind="issue")
        self.pull(8, repo="example-org/tool x")
        self.pull(9, f"echo 'job: {JOB}'\necho 'build 1: SUCCESS'", repo="SECOND-ORG/other", filed=None)
        self.run_it()
        self.assertEqual(sorted(self.calls()), ["wait SECOND-ORG/other#9 --timeout 0", "wait example-org/tool#1 --timeout 0",
                                                "wait example-org/tool#2 --timeout 0"])

    def test_a_passed_build_is_read_with_its_number_and_the_builds_own_page(self):
        self.finished(1, build=12)
        self.run_it()
        row = self.rows()[1]
        self.assertEqual((row["tone"], row["state"], row["build"], row["result"], row["problem"], row["read"]),
                         ("ok", "done", 12, "SUCCESS", "", NOW))
        self.assertEqual((row["url"], row["jenkins"]), ("https://github.com/example-org/tool/pull/1", f"{JOB}12/"))
        self.assertEqual((self.document()["state"], self.document()["reason"]), ("read", ""))

    def test_a_failed_build_keeps_ten_lines_of_300_characters(self):
        self.finished(1, result="FAILURE", lines=["", *(f"FAIL {n} " + "é" * 400 for n in range(20))])
        self.run_it()
        row = self.rows()[1]
        self.assertEqual((row["tone"], row["result"], len(row["lines"])), ("warning", "FAILURE", 10))
        self.assertEqual({len(line) for line in row["lines"]}, {300})
        self.assertTrue(row["lines"][0].startswith("FAIL 0 "))

    def test_a_secret_in_a_console_line_or_a_reason_is_gone_before_the_write(self):
        """The cap comes after the redaction: a cap first would cut a token short, and a short one matches no pattern."""
        self.finished(1, result="UNSTABLE", lines=[f"Error: token {TOKEN} was refused", "\x1b[31m" + TOKEN + "\x1b[0m error",
                                                    "Error " + "x" * 285 + " " + TOKEN])
        self.pull(2, f"echo 'job: {JOB}'\necho 'curl: bearer {TOKEN}' >&2\nexit 1")
        self.run_it(1)
        held = json.dumps([dict(row) for row in self.connection.execute("SELECT key, body FROM state WHERE key LIKE 'mezmo:%'")])
        self.assertNotIn("ghp_", held)
        self.assertEqual(self.rows()[1]["lines"][0], "Error: token [removed] was refused")
        self.assertIn("[removed]", self.rows()[2]["problem"])

    def test_a_running_build_and_no_build_yet_are_two_states(self):
        self.waits(1, "build 41 is still running")
        self.waits(2, "no build yet")
        self.run_it()
        one, two = self.rows()[1], self.rows()[2]
        self.assertEqual((one["tone"], one["state"], one["build"], one["jenkins"]), ("queued", "running", 41, f"{JOB}41/"))
        self.assertEqual((two["tone"], two["state"], two["build"], two["jenkins"]), ("queued", "none", None, JOB))

    def test_any_other_text_is_a_failed_read_and_keeps_the_last_result(self):
        self.finished(1)
        self.run_it()
        for answer in ("echo 'jenkins.sh: HTTP 500 from Jenkins while waiting for example-org/tool#1' >&2; exit 1",
                       "echo '<p>no build yet' >&2; exit 1", "echo 'build 9: SUCCESS'; exit 1", "echo 'build 9: FAILURE'; exit 0",
                       "echo 'build x: SUCCESS'; exit 0", f"echo '{TIMED.format(n=2)}no build yet' >&2; exit 1", "exit 0"):
            with self.subTest(answer=answer):
                self.answers(1, f"echo 'job: {JOB}'\n{answer}")
                self.at = later(5)
                self.assertIn("1 of 1", self.run_it(1))
                row = self.rows()[1]
                self.assertEqual((row["tone"], row["result"], row["build"], row["read"]), ("unknown", "SUCCESS", 7, NOW))
                self.assertTrue(row["problem"])
                self.assertNotEqual(row["problem"], "[removed]")

    def test_with_strongdm_down_one_call_is_made_and_each_result_stays_with_its_age_and_the_reason(self):
        self.finished(1)
        self.finished(2, result="FAILURE", lines=["FAIL two"])
        self.run_it()
        (self.bin / "calls").unlink()
        self.at = later(10)
        self.down(1)
        self.down(2)
        self.down(3)
        self.assertIn("does not answer", self.run_it())
        self.assertEqual(len(self.calls()), 1)
        rows, document = self.rows(), self.document()
        self.assertEqual({n: (row["tone"], row["result"], row["read"]) for n, row in rows.items()},
                         {1: ("unknown", "SUCCESS", NOW), 2: ("warning", "FAILURE", NOW), 3: ("unknown", "", "")})
        self.assertTrue(all("SDM client" in row["problem"] for row in rows.values()))
        self.assertEqual(rows[2]["lines"], ["FAIL two"])
        self.assertEqual(document["state"], "partial")
        self.assertIn("SDM client", document["reason"])

    def test_a_missing_command_or_owner_is_named_and_drops_no_result(self):
        self.finished(1)
        self.run_it()
        self.command.unlink()
        self.assertIn("did not start", self.run_it(1))
        self.assertEqual((self.rows()[1]["tone"], self.rows()[1]["result"]), ("unknown", "SUCCESS"))
        writes.set_setting(self.connection, "mezmo.owners", None)
        self.assertIn("mezmo.owners", self.run_it(1))
        self.assertEqual((self.rows()[1]["tone"], self.rows()[1]["result"]), ("unknown", "SUCCESS"))
        self.assertIn("mezmo.owners", self.document()["reason"])

    def test_the_row_of_a_closed_pull_request_goes_and_one_whose_number_starts_the_same_stays(self):
        self.finished(1)
        self.finished(12)
        self.run_it()
        self.pull(1, state="merged")
        self.run_it()
        self.assertEqual(list(self.rows()), [12])

    def test_a_pull_request_that_closes_while_the_run_reads_gets_no_row(self):
        self.finished(1)
        real = screens.jenkins.read

        def closes(*args):
            found = real(*args)
            self.pull(1, state="closed")
            return found
        with mock.patch.object(screens.jenkins, "read", closes):
            self.run_it()
        self.assertEqual(self.rows(), {})

    def test_a_second_run_keeps_one_row_per_pull_request(self):
        self.finished(1)
        self.run_it()
        self.run_it()
        self.assertEqual(self.connection.execute("SELECT count(*) FROM state WHERE key LIKE 'mezmo:jenkins%'").fetchone()[0], 2)

    def test_a_call_that_hangs_is_ended_with_its_children(self):
        # The child alone holds the pipe's write end, so its end of file proves the exit where a sandbox refuses `ps`.
        os.mkfifo(self.bin / "held")
        held = os.open(self.bin / "held", os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, held)
        self.pull(1, f"echo 'job: {JOB}'\n(echo up >&3; exec sleep 60) 3> \"$HERE/held\" &\nwait")
        start = time.monotonic()
        with mock.patch.object(screens.jenkins, "CALL_SECONDS", 1):
            self.run_it(1)
        self.assertLess(time.monotonic() - start, 20)
        self.assertIn("no answer in 1 s", self.rows()[1]["problem"])
        self.assertEqual(os.read(held, 3), b"up\n", "the child never started")
        self.assertTrue(select.select([held], [], [], 5)[0], "the command's child still runs")
        self.assertEqual(os.read(held, 1), b"")

    def test_a_run_past_its_time_stops_and_the_next_starts_with_what_it_left(self):
        for number in (1, 2, 3):
            self.finished(number)
        with mock.patch.object(screens.jenkins, "RUN_SECONDS", 0):
            self.run_it(1)
        self.assertEqual(self.calls(), [])
        self.assertIn("ran out", self.rows()[1]["problem"])
        clock = [0]

        def slow(command, spec, seconds):
            clock[0] += 10_000
            return {**screens.jenkins.BLANK, "state": "none"}, True
        with mock.patch.object(screens.jenkins.time, "monotonic", lambda: clock[0]), mock.patch.object(screens.jenkins, "read", slow):
            self.run_it(1)
        self.assertEqual({n: row["state"] for n, row in self.rows().items()}, {1: "none", 2: "", 3: ""})
        self.at = later(10)
        self.run_it()
        self.assertEqual([call.split()[1][-1] for call in self.calls()], ["2", "3", "1"])


class TheAlert(Case):
    """A run that exits 1 opens an alert. A StrongDM logout loses nothing, so it opens one after 4 working hours alone (sd:16407)."""

    def setUp(self):
        super().setUp()
        zone = mock.patch.dict(os.environ, {"TZ": "UTC"})
        zone.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(zone.stop)
        self.finished(1)
        self.at = "2026-12-25T16:50:00+00:00"  # a Friday
        self.run_it()

    def runs(self, *steps):
        for at, code in steps:
            with self.subTest(at=at):
                self.at = f"2026-12-{at}:00+00:00"
                self.run_it(code)

    def test_a_logout_gives_no_alert_before_four_working_hours_and_one_after_them(self):
        self.down(1)
        # Ten minutes on Friday, no weekend and no night, then Monday from 09:00.
        self.runs(("25T16:50", 0), ("25T23:00", 0), ("27T12:00", 0), ("28T09:00", 0), ("28T12:40", 0), ("28T12:50", 1), ("28T22:00", 1))
        self.finished(1)
        self.runs(("28T22:10", 0))
        self.down(1)
        self.runs(("28T22:20", 0))

    def test_the_four_working_hours_end_to_the_minute_whenever_the_logout_began(self):
        for began, waits, alerts in (("28T08:59", "28T12:59", "28T13:00"), ("28T09:05", "28T13:04", "28T13:05"),
                                     ("28T16:55", "29T12:54", "29T12:55"), ("25T16:55", "28T12:54", "28T12:55")):
            self.finished(1)
            self.runs((began, 0))
            self.down(1)
            self.runs((began, 0), (waits, 0), (alerts, 1))

    def test_any_other_failed_read_alerts_at_once_and_a_logout_after_it_does_not_close_the_alert(self):
        for said in ("jenkins.sh: HTTP 500 from Jenkins", f"{DOWN} no", "jenkins.sh: no JENKINS_URL"):
            self.finished(1)
            self.runs(("28T09:00", 0))
            self.pull(1, f"echo '{said}' >&2\nexit 1")
            self.runs(("28T09:10", 1))
            self.down(1)
            self.runs(("28T09:20", 1), ("28T09:30", 1))

    def test_a_logout_does_not_hide_another_failure_of_the_same_run(self):
        self.pull(1, f"echo 'job: {JOB}'\necho 'jenkins.sh: HTTP 500 from Jenkins' >&2\nexit 1")
        self.down(2)
        self.at = later(5)
        with mock.patch.object(screens.jenkins, "_held", return_value={"example-org/tool#2": {**screens.jenkins.BLANK, "tried": "9"}}):
            self.assertIn("2 of 2", self.run_it(1))

    def test_a_hub_of_another_build_at_the_write_hides_no_failed_read(self):
        """The hub may take a new build while Jenkins answers: the run exits as its reads alone say (sd:16656)."""
        failed = "echo 'jenkins.sh: HTTP 500 from Jenkins' >&2\nexit 1"
        logout = f"echo '{DOWN}' >&2\nexit 1"
        self.down(1)
        self.runs(("28T09:00", 0))
        held = [tuple(row) for row in self.connection.execute("SELECT key, body FROM state ORDER BY key")]
        for at, answer, code, reason in (("28T12:50", logout, 0, "does not answer"), ("28T13:10", logout, 1, "does not answer"),
                                         ("28T09:10", failed, 1, "HTTP 500")):
            with self.subTest(at=at, reason=reason):
                self.at = f"2026-12-{at}:00+00:00"
                self.answers(1, answer)
                sessions = mock.Mock(side_effect=[connect(self.path), BuildMismatch("build", "a" * 16, "b" * 16)])
                said = []
                self.assertEqual(screens.jenkins.run(sessions, str(self.command), said.append), code, said)
                self.assertIn("1 of 1 pull request not read: ", said[0])
                self.assertIn(reason, said[0])
                self.assertIn("Nothing was written: sd_db build mismatch", said[0])
                self.assertEqual([tuple(row) for row in self.connection.execute("SELECT key, body FROM state ORDER BY key")], held)

    def test_the_view_says_how_long_strongdm_has_not_answered(self):
        self.down(1)
        self.runs(("28T09:00", 0), ("28T11:05", 0))
        self.assertTrue(self.document()["reason"].startswith("Not connected for 2h 5m: 1 of 1 pull request not read: "), self.document()["reason"])
        self.finished(1)
        self.runs(("28T11:10", 0))
        self.assertEqual(self.document()["reason"], "")


class TheDocument(Case):
    def test_no_run_yet_says_the_collector_has_not_run(self):
        document = self.document()
        self.assertEqual((document["state"], document["rows"]), ("unset", []))
        self.assertIn("has not run", document["reason"])

    def test_a_run_with_no_open_pull_request_is_read_and_empty(self):
        self.run_it()
        self.assertEqual((self.document()["state"], self.document()["rows"]), ("read", []))

    def test_failed_comes_first_then_unfinished_then_passed(self):
        self.finished(1)
        self.waits(2, "no build yet")
        self.finished(3, result="ABORTED")
        self.waits(4, "build 5 is still running")
        self.finished(5, result="FAILURE")
        self.finished(6)
        self.run_it()
        self.assertEqual([row["number"] for row in self.document()["rows"]], [3, 5, 2, 4, 1, 6])

    def test_a_passed_build_read_long_ago_no_longer_reads_as_passed(self):
        self.finished(1)
        self.run_it()
        self.assertEqual(self.rows(later(29))[1]["tone"], "ok")
        self.assertEqual(self.rows(later(31))[1]["tone"], "unknown")
        self.assertEqual(self.document(later(31))["state"], "partial")
        self.assertIn("has not run for more than 30 minutes", self.document(later(31))["reason"])

    def test_only_an_http_address_becomes_a_link(self):
        for job, link in (("http://jenkins.example.test/job/x/", "http://jenkins.example.test/job/x/7/"), ("javascript:alert(1)", ""),
                          ("https://", ""), ("", ""), ("https://jenkins.example.test/job/x y/", ""), ("file:///etc/hosts", "")):
            with self.subTest(job=job):
                self.pull(1, f"echo 'job: {job}'\necho 'build 7: SUCCESS'")
                self.run_it()
                self.assertEqual(self.rows()[1]["jenkins"], link)


class TheCommand(unittest.TestCase):
    """`bin/sd-mezmo` in its own process, with a home of its own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        path = local_path(self.home)
        path.parent.mkdir(parents=True, exist_ok=True)
        initialise(path)
        self.connection = connect(path)
        self.addCleanup(self.connection.close)

    def run_it(self, *args, path="/usr/bin:/bin"):
        return subprocess.run([sys.executable, str(PLUGIN / "bin" / "sd-mezmo"), *args], capture_output=True, text=True, timeout=60, check=False,
                              env={"PATH": path, "HOME": str(self.home), "SD_PACK": str(PACK)})

    def test_it_reads_one_pull_request_from_the_shadow_to_a_row(self):
        writes.set_setting(self.connection, "mezmo.owners", "example-org")
        writes.upsert_shadow(self.connection, tracker="github", url="https://github.com/example-org/tool/pull/1", repo="example-org/tool",
                             number=1, kind="pull", title="A change", state="open", author="operator", reason="filed", filed=True)
        command = self.home / "jenkins.sh"
        command.write_text(f"#!/bin/sh\necho 'job: {JOB}'\necho 'build 3: FAILURE'\necho 'FAIL {TOKEN}'\nexit 1\n")
        command.chmod(0o755)
        done = self.run_it("jenkins", str(command))
        self.assertEqual((done.returncode, done.stdout), (0, "sd-mezmo: 1 pull request read\n"), done.stderr)
        body = json.loads(self.connection.execute("SELECT body FROM state WHERE key = 'mezmo:jenkins:example-org/tool#1:'").fetchone()[0])
        self.assertEqual((body["build"], body["result"], body["lines"]), (3, "FAILURE", ["FAIL [removed]"]))

    def test_an_sd_of_an_older_build_follows_the_hub_before_the_first_session(self):
        """As the on-call rollouts job does: a pack merge leaves this machine a build behind, and only `sd` can follow it."""
        folder = self.home / "bin"
        folder.mkdir()
        (folder / "sd").write_text(f"#!/bin/sh\necho \"$*\" >> '{self.home}/sd-calls'\n"
                                   "case \"$3\" in mezmo.*) echo \"no plugin registered under prefix 'mezmo'\" >&2; exit 1;; esac\n"
                                   "echo 'a real fault' >&2\n")
        (folder / "sd").chmod(0o755)
        done = self.run_it("jenkins", "/nowhere/jenkins.sh", path=f"{folder}:/usr/bin:/bin")
        self.assertEqual(done.returncode, 1)
        # The collector's machine need not register this plugin, and a fault of `sd` still shows.
        self.assertEqual(done.stderr, "a real fault\n")
        self.assertEqual((self.home / "sd-calls").read_text(), "config get sd.hub_name\n")

    def test_a_hub_of_another_build_is_a_note_for_jenkins_and_a_failure_for_readiness(self):
        """A pack merge reaches the hub first, and the next run follows it (sd:16656)."""
        refuse = ("import runpy, sys\n"
                  "sys.path.insert(0, sys.argv[2])\n"
                  "import sd_db\n"
                  "from sd_db import remote\n"
                  "real, left = sd_db.connect, [None] * int(sys.argv[4])\n"
                  "fault = remote.BuildMismatch('build', 'a' * 16, 'b' * 16) if sys.argv[3] == 'mismatch' else sd_db.SdDbError('another fault')\n"
                  "def connect(*args, **named):\n"
                  "    if not left:\n"
                  "        raise fault\n"
                  "    left.pop()\n"
                  "    return real(*args, **named)\n"
                  "sd_db.connect = connect\n"
                  "sys.argv = [sys.argv[1], *sys.argv[5:]]\n"
                  "runpy.run_path(sys.argv[0], run_name='__main__')\n")
        jenkins = ("jenkins", "/nowhere/jenkins.sh")
        # The number is how many sessions open first: a mismatch may also come after Jenkins answered, before the write.
        for owners, fault, opened, args, code in (("", "mismatch", 1, jenkins, 1), ("example-org", "mismatch", 0, jenkins, 0),
                                                  ("example-org", "mismatch", 1, jenkins, 0), ("example-org", "mismatch", 0, ("readiness",), 1),
                                                  ("example-org", "other", 0, jenkins, 1)):
            with self.subTest(owners=owners, fault=fault, opened=opened, args=args):
                if owners:
                    writes.set_setting(self.connection, "mezmo.owners", owners)
                done = subprocess.run([sys.executable, "-c", refuse, str(PLUGIN / "bin" / "sd-mezmo"), str(PACK / "lib"), fault, str(opened), *args],
                                      capture_output=True, text=True, timeout=60, check=False,
                                      env={"PATH": "/usr/bin:/bin", "HOME": str(self.home), "SD_PACK": str(PACK)})
                self.assertEqual(done.returncode, code, done.stderr)
                said, silent = (done.stderr, done.stdout) if code and owners else (done.stdout, done.stderr)
                self.assertIn("another fault" if fault == "other" else "sd_db build mismatch", said)
                self.assertEqual(("Nothing was written" in said, silent), (not code or not owners, ""))
                self.assertEqual("mezmo.owners is not set" in said, not owners)
                self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM state WHERE key LIKE 'mezmo:%'").fetchone()[0], 0)

    def test_a_wrong_line_says_the_usage(self):
        for args in ((), ("jenkins",), ("other", "x"), ("jenkins", "x", "y")):
            done = self.run_it(*args)
            self.assertEqual(done.returncode, 2)
            self.assertIn("usage: sd-mezmo jenkins", done.stderr)

    def test_the_manifest_installs_the_command(self):
        self.assertEqual(json.loads((PLUGIN / "sd-plugin.json").read_text(encoding="utf-8")).get("bin"), ["sd-mezmo"])
        self.assertTrue(os.access(PLUGIN / "bin" / "sd-mezmo", os.X_OK))


class Served(Plugged):
    def test_the_route_answers_from_the_database(self):
        status, _, body = self.get("/api/mezmo/jenkins")
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["state"], "unset")


def row(number=1, **over):
    return {"repo": "example-org/tool", "number": number, "url": f"https://github.com/example-org/tool/pull/{number}", "tone": "ok", "state": "done",
            "build": 7, "result": "SUCCESS", "lines": [], "jenkins": f"{JOB}7/", "read": NOW, "problem": "", **over}


class TheScript(unittest.TestCase):
    """jenkins.js in the shell's stand-in page, with the core's own reader."""

    def show(self, *rows, answer=None, body="", **over):
        document = {"state": "read", "reason": "", "rows": list(rows), **over}
        script = (STAND_IN + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL + "window.shell.row = () => null; var VIEW = 'overview', AGAIN = 0;\n"
                  "window.shell.view = Object.assign({}, window.shell.view, { current: () => VIEW });\n" + READ_SHELL
                  + "\nwindow.PAGE_AGAIN = { title: 'Again', run: () => { AGAIN++; } };"
                  + f"\nANSWER = () => {json.dumps(answer or [200, document])};\n" + (PLUGIN / "pages" / "static" / "jenkins.js").read_text(encoding="utf-8")
                  + "\nvar R = {};\nconst view = async id => { VIEW = id; document.dispatchEvent(new CustomEvent('shell:view', { detail: { id } })); await flush(); };"
                  + "\n(async () => { try {\n" + (body or "await view('jenkins');") + "\nR.rows = ELS['jenkins-rows']?.html;"
                  + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.again = AGAIN; OUT.toasts = []; return JSON.stringify(OUT); }\n")
        done = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertIsNone(out["error"])
        return out

    def test_a_failed_build_shows_its_lines_folded_escaped_and_with_both_links(self):
        rows = self.show(row(tone="warning", result="FAILURE", lines=["FAIL <script>x</script>", "Error two"]))["R"]["rows"]
        self.assertIn('href="https://github.com/example-org/tool/pull/1"', rows)
        self.assertIn(f'href="{JOB}7/"', rows)
        self.assertIn("FAILURE", rows)
        self.assertIn("<details><summary>2 failing lines</summary>", rows)
        self.assertIn("FAIL &lt;script&gt;x&lt;/script&gt;\nError two", rows)
        self.assertNotIn("<script>", rows)
        self.assertIn(f'<time class="rel" datetime="{NOW}">', rows)

    def test_each_state_has_its_own_words(self):
        for over, words, not_words in (
                ({}, ["build 7: SUCCESS", "g-ok"], ["Last read"]),
                ({"tone": "queued", "state": "running", "result": ""}, ["build 7 is running", "g-queued"], ["SUCCESS"]),
                ({"tone": "queued", "state": "none", "build": None, "result": ""}, ["no build yet"], ["running"]),
                ({"tone": "warning", "result": "FAILURE"}, ["The console holds no failing line."], ["<details>"]),
                ({"tone": "unknown", "problem": "The name does not answer"}, ["Last read: build 7: SUCCESS", "The name does not answer", "g-unknown"], ["g-ok"]),
                ({"tone": "unknown", "state": "", "build": None, "result": "", "read": "", "jenkins": "", "problem": "No."},
                 ["not read yet", "No."], ["Last read", "<time", ">Jenkins"])):
            with self.subTest(over=over):
                rows = self.show(row(**over))["R"]["rows"]
                self.assertEqual([word for word in words if word not in rows], [])
                self.assertEqual([word for word in not_words if word in rows], [])

    def test_a_document_that_is_not_whole_says_why_above_its_rows(self):
        out = self.show(row(tone="unknown", problem="Down."), state="partial", reason="Down.")
        self.assertEqual((out["states"][-1]["kind"], out["states"][-1]["text"]), ("partial", "Down."))
        self.assertIn("Last read", out["R"]["rows"])
        out = self.show(state="unset", reason="The collector has not run yet.")
        self.assertEqual((out["states"][-1]["kind"], out["states"][-1]["text"]), ("empty", "The collector has not run yet."))
        self.assertNotIn("No open pull request", out["R"]["rows"])
        self.assertIn("No open pull request", self.show()["R"]["rows"])

    def test_a_read_that_fails_leaves_no_row(self):
        out = self.show(answer=[500, {"error": "no database"}])
        self.assertEqual(out["states"][-1]["kind"], "error")
        self.assertNotIn("No open pull request", out["R"]["rows"])

    def test_it_reads_only_while_it_shows_and_again_with_the_page(self):
        out = self.show(row(), body="await view('overview'); R.before = OUT.gets.length; await window.PAGE_AGAIN.run(); R.hidden = OUT.gets.length;"
                                    " await view('jenkins'); await window.PAGE_AGAIN.run(); await flush();")
        self.assertEqual((out["R"]["before"], out["R"]["hidden"], out["gets"]), (0, 0, ["/api/mezmo/jenkins"] * 2))
        self.assertEqual(out["again"], 2)


    def test_status_narrows_the_rows_and_counts_each_status(self):
        rows = [row(1), row(2), row(3, tone="warning", result="FAILURE"), row(4, tone="unknown", problem="Down.")]
        pick = "ELS['jenkins-filters'].listeners.change[0]({ target: { value: '%s', dataset: { pick: 'tone' } } });"
        out = self.show(*rows, body="await view('jenkins'); R.all = ELS['jenkins-rows'].html; R.bar = ELS['jenkins-filters'].html; "
                        + pick % "ok" + " await window.PAGE_AGAIN.run(); await flush(); R.picked = ELS['jenkins-filters'].html;")
        for word in ("All", "Failed · 1", "Passed · 2", "Not known now · 1"):
            self.assertIn(word, out["R"]["bar"])
        self.assertNotIn("Not finished", out["R"]["bar"])
        numbers = lambda text: re.findall(r"example-org/tool#(\d)", text)
        self.assertEqual(numbers(out["R"]["all"]), ["1", "2", "3", "4"])
        # A pass read too long ago is no pass, and a new read keeps the pick.
        self.assertEqual(numbers(out["R"]["rows"]), ["1", "2"])
        self.assertIn('value="ok" selected', out["R"]["picked"])
        self.assertEqual(out["counts"], {"jenkins": 4})

    def test_a_picked_status_that_no_build_has_any_more_says_so(self):
        out = self.show(row(), body="await view('jenkins'); ELS['jenkins-filters'].listeners.change[0]({ target: { value: 'warning', dataset: { pick: 'tone' } } });"
                                    " R.bar = ELS['jenkins-filters'].html;")
        self.assertIn("No build has this status.", out["R"]["rows"])
        self.assertIn("Failed · 0", out["R"]["bar"])

    def test_the_rail_shows_no_count_until_the_rows_are_read_whole(self):
        """The shell counts a table nobody counted, so the empty one read as 0 builds before its first read."""
        body = "document.dispatchEvent(new CustomEvent('DOMContentLoaded')); R.before = { ...OUT.counts }; await view('jenkins');"
        self.assertEqual(self.show(row(), body=body)["R"]["before"], {"jenkins": None})
        self.assertEqual(self.show(row(), body=body)["counts"], {"jenkins": 1})
        self.assertEqual(self.show(row(), body=body, state="partial", reason="Down.")["counts"], {"jenkins": None})


class TheMarkup(unittest.TestCase):
    def test_the_page_holds_every_element_the_script_draws_and_loads_it_after_the_experiments(self):
        page = (PLUGIN / "pages" / "mezmo.html").read_text(encoding="utf-8")
        script = (PLUGIN / "pages" / "static" / "jenkins.js").read_text(encoding="utf-8")
        for name in {*re.findall(r"getElementById\('([^']+)'\)", script), *re.findall(r"slot: '([^']+)'", script)}:
            self.assertIn(f'id="{name}"', page)
        self.assertLess(page.index("/ui/mezmo/experiments.js"), page.index("/ui/mezmo/jenkins.js"))


if __name__ == "__main__":
    unittest.main()
