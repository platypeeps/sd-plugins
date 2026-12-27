"""`sd-ld sync` against a stand-in service (sd:15926): each row of the failure table in `ld_sync.py`, and `bin/sd-ld` itself."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.ld_support import DAY, FLAG, MINUTE, NOW, ONE, PROD, READ, T0, TWO, LdCase, changes, client, entry, flag, store
from tests.test_pages import PACK, ROOT

from sd_db import connect, initialise, writes  # noqa: E402
from sd_db.database import local_path  # noqa: E402

TOO_MANY = (429, {"code": "rate_limited", "message": "slow"}, {"X-RateLimit-Reset": str(T0 + 5 * MINUTE)})


class TheRead(LdCase):
    def test_with_no_project_set_nothing_is_called_or_stored(self):
        self.set("ld.projects", "")
        self.assertIn("off: Set ld.projects", self.sync())
        self.assertEqual((self.service.requests, self.rows("ld:")), ([], {}))

    def test_a_ticket_pattern_that_does_not_read_is_named_and_nothing_is_called(self):
        self.set("ld.ticket_pattern", "ABC-[0-9")
        self.assertIn("off: ld.ticket_pattern is not a regular expression", self.sync(1))
        self.assertEqual((self.service.requests, self.rows("ld:")), ([], {}))
        self.assertEqual(self.view("flags")["state"], "unset")

    def test_a_missing_reading_token_names_the_variable_and_no_value(self):
        with mock.patch.dict(os.environ, {"SD_LD_READ_TOKEN": ""}):
            self.assertIn("SD_LD_READ_TOKEN", self.sync(1))
        self.assertEqual(self.service.requests, [])
        self.assertEqual(self.rows("ld:read:")["ld:read:proj-alpha"]["state"], "unset")
        self.assertEqual(self.view("flags")["state"], "unset")

    def test_a_flag_is_stored_with_its_environments_its_use_and_its_ticket(self):
        self.set("ld.ticket_pattern", "[A-Z]{3}-[0-9]+")
        self.service.flags["proj-alpha"] = [flag(prod={"on": True, "version": 7})]
        self.service.use = {(PROD, FLAG): ("active", "2026-09-09T10:00:00Z")}
        self.sync()
        row = self.rows("ld:flag:")[f"ld:flag:proj-alpha:{FLAG}"]
        self.assertEqual((row["name"], row["ticket"], row["temporary"], set(row["env"])), ("New checkout", "ABC-12", True, {ONE, TWO, PROD}))
        self.assertEqual(row["env"][PROD], {"on": True, "version": 7, "changed": client.iso(T0 - 100 * DAY), "status": "active",
                                            "requested": "2026-09-09T10:00:00.000Z",
                                            "url": f"https://app.launchdarkly.com/projects/proj-alpha/flags/{FLAG}/targeting?env={PROD}"})
        self.assertNotIn("one@example.test", json.dumps(self.rows("ld:")))

    def test_every_page_is_read_and_a_flag_that_went_is_deleted(self):
        self.service.flags["proj-alpha"] = [flag(f"flag-{n}") for n in range(120)]
        self.sync()
        self.assertEqual(len(self.rows("ld:flag:")), 120)
        self.assertEqual([row[2]["offset"] for row in self.service.requests if row[1].endswith("/flags/proj-alpha")], [["0"], ["50"], ["100"]])
        del self.service.flags["proj-alpha"][0]
        self.sync()
        self.assertEqual(len(self.rows("ld:flag:")), 119)

    def test_a_partial_flag_read_deletes_no_row(self):
        self.service.flags["proj-alpha"] = [flag(f"flag-{n}") for n in range(60)]
        self.sync()
        self.service.flags["proj-alpha"] = self.service.flags["proj-alpha"][1:]
        self.service.fail["offset=50"] = (500, {}, {})
        self.assertIn("not every page of flags was read: HTTP 500", self.sync(1))
        self.assertEqual(len(self.rows("ld:flag:")), 60)
        self.assertEqual(self.view("flags")["state"], "partial")

    def test_a_count_that_does_not_match_deletes_no_row(self):
        self.service.flags["proj-alpha"] = [flag("flag-a"), flag("flag-b")]
        self.sync()
        self.service.fail["GET /api/v2/flags/proj-alpha"] = (200, {"items": [flag("flag-a")], "totalCount": 2}, {})
        self.assertIn("1 flags were read and the service counts 2", self.sync(1))
        self.assertEqual(len(self.rows("ld:flag:")), 2)

    def test_a_run_stopped_between_pages_leaves_whole_rows(self):
        self.service.flags["proj-alpha"] = [flag(f"flag-{n}") for n in range(60)]
        self.service.fail["offset=50"] = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.sync()
        self.assertEqual((len(self.rows("ld:flag:")), self.rows("ld:read:")), (50, {}))
        self.service.fail.clear()
        self.sync()
        self.assertEqual(len(self.rows("ld:flag:")), 60)

    def test_a_flag_that_does_not_read_is_counted_and_never_invented(self):
        broken = flag("flag-b")
        broken["environments"][PROD]["on"] = "yes"
        self.service.flags["proj-alpha"] = [{**flag("flag-a"), "tags": 5}, broken, {"key": 3}, None]
        self.assertIn("3 flags did not read in full", self.sync(1))
        self.assertEqual(list(self.rows("ld:flag:")["ld:flag:proj-alpha:flag-b"]["env"]), [ONE, TWO])

    def test_a_refused_reading_token_is_down_not_empty(self):
        self.sync()
        self.service.fail["GET"] = (401, {"code": "unauthorized", "message": f"bad {READ}"}, {})
        said = self.sync(1)
        self.assertIn("the token was refused (HTTP 401", said)
        self.assertNotIn(READ, said)
        self.assertEqual(self.rows("ld:read:")["ld:read:proj-alpha"]["state"], "down")
        self.assertEqual(len(self.rows("ld:flag:")), 1, "the last known flags stay")

    def test_a_rate_limit_stops_the_run_and_is_not_retried_in_it(self):
        self.service.fail["GET"] = TOO_MANY
        self.assertIn("limit resets at 2026-09-09T12:05:00.000Z", self.sync(1))
        self.assertEqual(len(self.service.requests), 1)
        self.moment = client.iso(T0 + 4 * MINUTE)
        self.assertIn("nothing was read", self.sync(1))
        self.assertEqual(len(self.service.requests), 1)
        self.service.fail.clear()
        self.moment = client.iso(T0 + 6 * MINUTE)
        self.sync()
        self.assertGreater(len(self.service.requests), 1)

    def test_a_flag_read_that_failed_fails_the_run_whatever_comes_after_it(self):
        self.service.fail[f"flag-statuses/proj-alpha/{ONE}"] = (500, {}, {})
        self.assertIn(f"no use of a flag in {ONE}: HTTP 500", self.sync(1))
        self.service.fail["auditlog"] = TOO_MANY
        self.assertIn("the run stops here", self.sync(1))

    def test_a_limit_at_any_read_fails_the_run(self):
        for part in (f"flag-statuses/proj-alpha/{ONE}", "GET /api/v2/flags/", "auditlog"):
            with self.subTest(part=part):
                self.service.fail = {part: TOO_MANY}
                store.drop(self.connection, ["ld:limit"])
                self.assertIn("the run stops here", self.sync(1))

    def test_the_same_run_twice_writes_the_same_rows(self):
        self.service.entries = [entry("e1", 10)]
        self.sync()
        before = {key: row for key, row in self.rows("ld:").items() if key != "ld:changes"}
        self.sync()
        self.assertEqual({key: row for key, row in self.rows("ld:").items() if key != "ld:changes"}, before)


class TheChanges(LdCase):
    def test_a_change_is_stored_once_with_who_and_no_mail_address(self):
        self.service.entries = [entry("e1", 10, comment="asked by two@example.test"),
                                entry("e2", 20, member=None, token={"name": "ci token"}, verb="updated the flag"),
                                entry("e3", 30, member={"_id": "m", "email": "x@example.test"})]
        self.sync()
        found = self.view("changes")["rows"]
        self.assertEqual([(row["who"], row["turned"], row["comment"]) for row in found],
                         [("Member One", "on", "asked by …"), ("token ci token", "", ""), ("a member", "on", "")])
        self.assertNotIn("@", json.dumps(self.rows("ld:")))

    def test_a_run_stopped_before_the_cursor_moves_doubles_no_change(self):
        self.service.entries = [entry(f"e{n}", n) for n in range(1, 31)]
        real, calls = store.put, []

        def put(connection, key, body):
            calls.append(key)
            if key == "ld:changes" and calls.count(key) == 2:
                raise KeyboardInterrupt
            return real(connection, key, body)

        with mock.patch.object(store._module(), "put", put), self.assertRaises(KeyboardInterrupt):
            self.sync()
        self.assertEqual(len(self.rows("ld:change:")), 20, "the first page and its window, and nothing of the second")
        self.sync()
        self.assertEqual(len(self.rows("ld:change:")), 30)

    def test_a_window_past_the_page_bound_continues_next_run(self):
        self.service.entries = [entry(f"e{n}", n) for n in range(1, 251)]
        self.assertIn("are read by the next runs", self.sync())
        self.assertEqual(self.view("changes")["state"], "partial")
        self.assertLess(len(self.rows("ld:change:")), 250)
        self.sync()
        self.assertEqual(len(self.rows("ld:change:")), 250)
        self.assertEqual(self.view("changes")["state"], "read")

    def test_an_environment_or_a_project_named_later_brings_its_earlier_changes(self):
        self.set("ld.environments", PROD)
        self.set("ld.notify", f"{ONE}, {PROD}")
        both, twin = entry("e1", 60), entry("e4", 90)
        both["accesses"] += entry("x", 1, environment=ONE)["accesses"]
        twin["accesses"] += entry("x", 1, project="proj-beta")["accesses"]
        self.service.entries = [both, entry("e2", 70, environment=ONE), entry("e3", 80, project="proj-beta"), twin]
        self.sync()
        self.moment = client.iso(T0 + 20 * MINUTE)
        for key, value in (("environments", f"{ONE}, {PROD}"), ("projects", "proj-alpha, proj-beta")):
            self.set(f"ld.{key}", value)
            found = self.view("changes")
            self.assertEqual(found["state"], "partial", "until the next run it says so")
            self.assertIn("not read yet", found["reason"])
            self.service.fail["auditlog"] = (500, {}, {})
            self.sync(1)
            self.service.fail.clear()
            self.sync()
            self.assertEqual(self.view("changes")["state"], "read")
        self.assertEqual({(row["id"].split(":")[0], row["project"], row["environment"]) for row in self.view("changes")["rows"]},
                         {("e1", "proj-alpha", PROD), ("e1", "proj-alpha", ONE), ("e2", "proj-alpha", ONE), ("e3", "proj-beta", PROD),
                          ("e4", "proj-alpha", PROD), ("e4", "proj-beta", PROD)})
        self.assertEqual(self.told, [], "what was before it was named is no news")

    def test_rows_of_before_the_key_held_the_project_are_moved_and_none_doubles(self):
        self.set("ld.notify", PROD)
        self.sync()
        self.service.entries = [entry("e1", -5), entry("e2", -6), entry("e3", -7)]
        self.moment = client.iso(T0 + 10 * MINUTE)
        self.sync()
        whole = self.rows("ld:change:")
        self.assertEqual([row.get("told") for row in whole.values()], [True] * 3)
        # As the reader before stored them: no project in a key, no scope in the history's row. e2 was not told yet,
        # and e3 is doubled already, by one run of the reader that had the new key and no move.
        for ident, row in (("e1", whole[f"ld:change:e1:proj-alpha:{FLAG}"]), ("e2", {**whole[f"ld:change:e2:proj-alpha:{FLAG}"], "told": False}),
                           ("e3", whole[f"ld:change:e3:proj-alpha:{FLAG}"])):
            store.put(self.connection, f"ld:change:{ident}:{FLAG}", {**row, "id": f"{ident}:{FLAG}"})
        store.drop(self.connection, [f"ld:change:{ident}:proj-alpha:{FLAG}" for ident in ("e1", "e2")])
        e3 = f"ld:change:e3:proj-alpha:{FLAG}"
        store.put(self.connection, e3, {name: value for name, value in whole[e3].items() if name != "told"})
        kept = self.rows("ld:changes")["ld:changes"]
        store.put(self.connection, "ld:changes", {"windows": [], "top": kept["top"], "first": NOW, "at": kept["at"], "state": "read", "reason": ""})
        self.told.clear()
        self.moment = client.iso(T0 + 20 * MINUTE)
        self.sync()
        self.assertEqual({key: row.get("told") for key, row in self.rows("ld:change:").items()},
                         {**dict.fromkeys(whole, True), f"ld:change:e2:proj-alpha:{FLAG}": False})
        self.assertEqual(len(self.view("changes")["rows"]), 3)
        self.assertEqual(self.told, [], "told once already, or from before this reader's first run")

    def test_a_new_environment_holds_back_no_message_of_the_others(self):
        self.set("ld.environments", ONE)
        self.set("ld.notify", ONE)
        self.sync()
        self.service.entries = [entry("e1", -10, environment=ONE)]
        self.set("ld.environments", f"{ONE}, {PROD}")
        self.moment = client.iso(T0 + 20 * MINUTE)
        self.sync()
        self.assertEqual(len(self.told), 1)

    def test_an_environment_that_left_and_came_back_has_what_changed_between(self):
        self.sync()
        self.set("ld.environments", PROD)
        self.service.entries = [entry("e1", -10, environment=ONE)]
        self.moment = client.iso(T0 + 20 * MINUTE)
        self.sync()
        self.assertEqual(self.rows("ld:change:"), {})
        self.set("ld.environments", f"{ONE}, {PROD}")
        self.moment = client.iso(T0 + 40 * MINUTE)
        self.sync()
        self.assertEqual([row["environment"] for row in self.view("changes")["rows"]], [ONE])

    def test_runs_that_fail_leave_one_window(self):
        self.sync()
        self.service.fail["auditlog"] = (500, {}, {})
        for hour in range(1, 5):
            self.moment = client.iso(T0 + hour * 60 * MINUTE)
            self.sync(1)
        self.assertEqual(len(self.rows("ld:changes")["ld:changes"]["windows"]), 1)

    def test_an_answer_that_is_not_newest_first_is_no_read(self):
        rows = [entry("e1", 20), entry("e2", 10)]
        self.service.fail["auditlog"] = (200, {"items": rows}, {})
        self.assertIn("did not come newest first", self.sync(1))
        self.assertEqual(self.rows("ld:change:"), {})

    def test_an_entry_of_another_project_is_never_stored(self):
        self.service.entries = [entry("e1", 10, project="proj-beta"), entry("e2", 11, environment="env-four"), entry("e3", 12, project="proj-alpha-two")]
        self.sync()
        self.assertEqual(self.rows("ld:change:"), {})

    def test_an_entry_that_does_not_parse_is_counted(self):
        self.service.entries = [entry("e1", 10), {**entry("e2", 11), "accesses": "x"}, {**entry("e3", 12), "accesses": [{"action": 1}]}]
        self.assertIn("2 entries were not understood", self.sync())
        self.assertEqual(len(self.rows("ld:change:")), 1)
        self.assertEqual(self.view("changes")["state"], "partial")

    def test_an_entry_of_two_flags_is_two_changes(self):
        two = entry("e1", 10)
        two["accesses"] += entry("x", 1, key="flag-b", environment="*")["accesses"]
        self.service.entries = [two]
        self.sync()
        self.assertEqual({(row["flag"], row["environment"]) for row in self.view("changes")["rows"]}, {(FLAG, PROD), ("flag-b", "*")})

    def test_a_prune_stopped_midway_is_finished_next_run(self):
        for n in range(4):
            store.put(self.connection, f"ld:change:old{n}:f", {"at": client.iso(T0 - (31 + n) * DAY)})
        store.put(self.connection, "ld:change:new:f", {"at": client.iso(T0 - 29 * DAY)})
        real, gone = store.drop, []

        def drop(connection, keys):
            real(connection, keys[:2])
            gone.append(keys)
            raise KeyboardInterrupt

        with mock.patch.object(store._module(), "drop", drop), self.assertRaises(KeyboardInterrupt):
            changes.prune(self.connection)
        self.assertEqual(len(self.rows("ld:change:")), 3)
        changes.prune(self.connection)
        self.assertEqual(list(self.rows("ld:change:")), ["ld:change:new:f"])


class TheMessage(LdCase):
    def setUp(self):
        super().setUp()
        self.sync()  # the first run: what was before it is no news
        self.moment = client.iso(T0 + 20 * MINUTE)

    def test_with_notify_unset_no_message_goes(self):
        self.service.entries = [entry("e1", -10)]
        self.sync()
        self.assertEqual(self.told, [])

    def test_a_change_is_sent_once_by_its_key(self):
        self.set("ld.notify", PROD)
        self.service.entries = [entry("e0", 30), entry("e1", -10), entry("e2", -11, environment=ONE), entry("e3", -12, verb="updated the flag")]
        self.sync()
        self.sync()
        self.assertEqual([argv[argv.index("--key") + 1] for argv in self.told], [f"ld:change:e1:proj-alpha:{FLAG}"])
        self.assertNotIn(FLAG, " ".join(self.told[0][:4]), "a message names no flag")
        self.assertNotIn("Member", " ".join(self.told[0]))

    def test_a_message_that_did_not_go_fails_the_run_and_goes_next_time(self):
        self.set("ld.notify", PROD)
        self.service.entries, self.notified = [entry("e1", -10)], 1
        self.sync(1)
        self.notified = 0
        self.sync()
        self.assertEqual(len(self.told), 2)


class TheCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = local_path(self.tmp)
        path.parent.mkdir(parents=True)
        initialise(path)
        self.connection = connect(path)
        self.addCleanup(self.connection.close)

    def run_it(self, *args, before="", **environ):
        """`bin/sd-ld` in its own process, `before` run first in it. A PATH of the system's own: no `sd` of the machine."""
        script = (f"import os, runpy, sys\nsys.argv = {['sd-ld', *args]!r}\n{before}\n"
                  f"runpy.run_path({str(ROOT / 'ld' / 'bin' / 'sd-ld')!r}, run_name='__main__')")
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.tmp), "SD_PACK": str(PACK), **environ}
        return subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60, env=env, check=False)

    def test_the_job_drops_the_writing_variable_first(self):
        spy = ("real = __import__\ndef spy(name, *rest, **named):\n    if name == 'shutil' and 'SD_LD_WRITE_TOKEN' in os.environ: print('HELD')\n"
               "    return real(name, *rest, **named)\n__import__('builtins').__import__ = spy\n"
               "import atexit; atexit.register(lambda: print('at the end', 'SD_LD_WRITE_TOKEN' in os.environ))")
        done = self.run_it("sync", before=spy, SD_LD_WRITE_TOKEN="WRITE-SENTINEL")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("at the end False", done.stdout)
        self.assertNotIn("HELD", done.stdout)

    def test_the_job_refuses_off_the_hub(self):
        config = self.tmp / ".config" / "sd"
        config.mkdir(parents=True)
        (config / "hub.json").write_text(json.dumps({"hub": "127.0.0.1", "port": 1}))
        done = self.run_it("sync")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertRegex(done.stderr, r"^sd-ld: .*sd-ld")

    def test_forget_deletes_every_ld_row_and_calls_nothing(self):
        for key in ("ld:flag:p:f", "ld:changes", "ldx", "calendar:x"):
            writes.record_state(self.connection, "watermark", key=key, body={"at": NOW})
        done = self.run_it("sync", "--forget")
        self.assertEqual((done.returncode, done.stdout), (0, "sd-ld: 2 rows deleted\n"), done.stderr)
        self.assertEqual({row[0] for row in self.connection.execute("SELECT key FROM state WHERE kind='watermark'")}, {"ldx", "calendar:x"})

    def test_an_unknown_verb_says_the_usage(self):
        done = self.run_it("flip")
        self.assertEqual(done.returncode, 2)
        self.assertIn("usage: sd-ld sync", done.stderr)


if __name__ == "__main__":
    unittest.main()
