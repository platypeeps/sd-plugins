"""The World Simulator page's reader (pack sd:15772): the studio's runs, jobs and experiments, read on the server.

The tests talk to a stub studio on 127.0.0.1, so none needs the real one. They hold what the page promises: the read
never leaves this machine's loopback address whatever a setting says, a studio that is down is a state with its reason,
one list that does not read is named while the others show, and only the named fields of a row leave the module.
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
import socket
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlsplit

from tests.test_pages import PACK, ROOT  # first: it puts the core on the path

if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))

from sd_dashboard import v2  # noqa: E402
from test_v2_read import READ_SHELL  # type: ignore[import-not-found]  # noqa: E402
from test_v2_tasks import SHELL, STAND_IN  # type: ignore[import-not-found]  # noqa: E402
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]  # noqa: E402

_spec = importlib.util.spec_from_file_location("mws_page_under_test", ROOT / "mws" / "pages" / "mws.py")
page = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(page)

READ = SimpleNamespace(connection=None, now="2026-01-01T00:00:00+00:00", parameters={})
ANSWERS = {
    "/api/runs": [{"run_id": "run-1", "live": 1, "endpoint": "http://127.0.0.1:9", "host": "h", "problem": None, "token": "not-kept"},
                  "not a run"],
    "/api/jobs": [{"id": "old", "kind": "fire", "run_id": "run-1", "state": "done", "exit_code": 0, "created": "2026-01-01T01:00:00Z",
                   "result_dir": "/tmp/r1", "problem": None, "env": {"KEY": "not-kept"}},
                  {"id": "new", "kind": "fire", "run_id": "run-1", "state": "failed", "exit_code": "2", "created": "2026-01-02T01:00:00Z",
                   "reason": "x" * 400}],
    "/api/experiments": {"profiles": [{"id": "p1", "title": "Baseline", "kind": "profile", "steps": [1, 2, 3], "secret": "not-kept"},
                                      {"id": "p2", "title": "No steps", "kind": "profile", "steps": "three"}]},
}


class Studio(BaseHTTPRequestHandler):
    fail: set[str] = set()
    other: dict = {}

    def do_GET(self):
        if self.path in type(self).fail:
            self.send_response(500)
            self.end_headers()
            return
        raw = json.dumps(type(self).other.get(self.path, ANSWERS[self.path])).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class TheStudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Studio)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def read(self, base=None, fail=(), other=None):
        Studio.fail, Studio.other = set(fail), other or {}
        with mock.patch.object(page.writes, "read_settings", return_value={"mws.studio": base or self.base}):
            return page._read(READ)

    def test_a_list_whose_entries_do_not_read_is_not_read_and_never_empty(self):
        """Closing review of sd:15830: an entry that is no record was left out in silence, so a job list of such
        entries drew "No job yet." and a 0. A list with no record in it is not read; one with some says how many."""
        out = self.read(other={"/api/jobs": ["starting", None], "/api/experiments": {"profiles": [7]}})
        self.assertEqual((out["state"], out["unread"], out["jobs"], out["experiments"]), ("partial", ["jobs", "experiments"], [], []))
        self.assertEqual(out["reason"], "Not every list was read: /api/jobs: none of its 2 entries is a record; "
                                        "/api/experiments: none of its 1 entries is a record; /api/runs: 1 of 2 entries did not read.")
        some = self.read(other={"/api/jobs": [ANSWERS["/api/jobs"][0], "starting"], "/api/runs": []})
        self.assertEqual((some["state"], some["unread"], [job["id"] for job in some["jobs"]]), ("partial", [], ["old"]))
        self.assertEqual(some["reason"], "Not everything was read: /api/jobs: 1 of 2 entries did not read.")
        whole = self.read(other={"/api/runs": [], "/api/jobs": []})
        self.assertEqual((whole["state"], whole["reason"], whole["unread"], whole["jobs"]), ("read", "", [], []), "a list that is there and empty is read")

    def test_the_runs_jobs_and_experiments_read_with_the_tile_the_page_names(self):
        out = self.read()
        # The fixture's runs hold one entry that is no run: it is left out, and the read says so.
        self.assertEqual((out["state"], out["reason"], out["unread"], out["tile"]),
                         ("partial", "Not everything was read: /api/runs: 1 of 2 entries did not read.", [], page.TILE))
        self.assertEqual(out["runs"], [{"id": "run-1", "live": True, "endpoint": "http://127.0.0.1:9", "host": "h", "problem": ""}])
        self.assertEqual(out["short"], ["runs"], "a list that left an entry out is named: its rows are no whole count")
        self.assertEqual([(e["id"], e["steps"]) for e in out["experiments"]], [("p1", 3), ("p2", 0)])

    def test_a_list_longer_than_the_limit_is_short_and_never_a_whole_count(self):
        """The branch review: 201 runs with only the last one live read as a whole list of 200 with none live. The
        jobs and the experiments were cut the same way."""
        runs = [{"run_id": f"run-{n}", "live": n == page.ROWS} for n in range(page.ROWS + 1)]
        out = self.read(other={"/api/runs": runs})
        self.assertEqual((out["state"], out["short"], out["unread"], len(out["runs"]), sum(run["live"] for run in out["runs"])),
                         ("partial", ["runs"], [], page.ROWS, 0))
        self.assertEqual(out["reason"], "Not everything was read: /api/runs: only 200 of its 201 records are listed.")
        jobs = [{"id": f"job-{n}", "created": f"2026-01-01T00:{n // 60:02}:{n % 60:02}Z"} for n in range(page.ROWS + 2)]
        found = {"profiles": [{"id": f"p{n}"} for n in range(page.ROWS + 1)]}
        out = self.read(other={"/api/runs": [*runs, "starting"], "/api/jobs": jobs, "/api/experiments": found})
        self.assertEqual((out["short"], [len(out[name]) for name in ("runs", "jobs", "experiments")]),
                         (["runs", "jobs", "experiments"], [page.ROWS] * 3))
        self.assertEqual(out["reason"], "Not everything was read: /api/runs: 1 of 202 entries did not read; /api/runs: only 200 of its 201 "
                                        "records are listed; /api/jobs: only 200 of its 202 records are listed; "
                                        "/api/experiments: only 200 of its 201 records are listed.")
        # A list that fits the limit is whole: it keeps its count.
        whole = self.read(other={"/api/runs": runs[1:]})
        self.assertEqual((whole["state"], whole["short"], len(whole["runs"]), sum(run["live"] for run in whole["runs"])),
                         ("read", [], page.ROWS, 1))

    def test_the_jobs_list_newest_first_with_a_whole_number_exit_or_none(self):
        jobs = self.read()["jobs"]
        self.assertEqual([(j["id"], j["exit"]) for j in jobs], [("new", None), ("old", 0)])
        self.assertEqual(len(jobs[0]["problem"]), 300, "a long reason is cut")

    def test_only_the_named_fields_of_a_row_leave_the_module(self):
        out = self.read()
        self.assertNotIn("not-kept", json.dumps(out))
        self.assertEqual(set(out["jobs"][0]), {"id", "kind", "run", "state", "exit", "created", "result", "problem"})

    def test_runs_that_do_not_read_are_one_list_not_read_and_no_studio_that_is_down(self):
        """The branch review: HTTP 500 from /api/runs with the jobs and the experiments answering read as `down` with
        no job, and the page offered Start for a studio that runs."""
        out = self.read(fail={"/api/runs"})
        self.assertEqual((out["state"], out["unread"], out["runs"]), ("partial", ["runs"], []))
        self.assertEqual(out["reason"], "Not every list was read: /api/runs: HTTPError.")
        self.assertEqual(([job["id"] for job in out["jobs"]], [e["id"] for e in out["experiments"]]), (["new", "old"], ["p1", "p2"]))
        # Down is a studio no list of which answered.
        none = self.read(fail={"/api/runs", "/api/jobs", "/api/experiments"})
        self.assertEqual((none["state"], none["unread"], none["jobs"]), ("down", [], []))
        self.assertEqual(none["reason"], f"The studio does not answer at {self.base} (HTTPError). Start it below.")

    def test_one_list_that_does_not_read_is_named_and_the_others_still_show(self):
        """Review of sd:15830: the document kept `state: "read"` and an empty list, so the page said "No job yet."."""
        out = self.read(fail={"/api/jobs"})
        self.assertEqual((out["state"], out["jobs"], out["unread"]), ("partial", [], ["jobs"]))
        self.assertEqual(out["reason"], "Not every list was read: /api/jobs: HTTPError; /api/runs: 1 of 2 entries did not read.")
        self.assertTrue(out["runs"] and out["experiments"])

    def test_a_list_that_answers_another_shape_is_not_read(self):
        out = self.read(other={"/api/jobs": {"error": "busy"}, "/api/experiments": ["p1"], "/api/runs": {"runs": []}})
        self.assertEqual((out["state"], out["unread"]), ("partial", ["runs", "jobs", "experiments"]))
        self.assertEqual(out["reason"], "Not every list was read: /api/runs: no list of runs; /api/jobs: no list of jobs; "
                                        "/api/experiments: no list of profiles.")
        self.assertEqual((out["runs"], out["jobs"], out["experiments"]), ([], [], []))

    def test_a_studio_that_is_down_is_a_state_with_its_reason(self):
        base = f"http://127.0.0.1:{free_port()}"
        out = self.read(base=base)
        self.assertEqual((out["state"], out["runs"], out["jobs"]), ("down", [], []))
        self.assertIn(base, out["reason"])

    #: A studio on another machine, as its `tailscale serve` route names it.
    FAR = "https://far.example-tailnet.ts.net:8740"

    def pick(self, asked, held=None, fail=()):
        """Read the studio `?studio=<asked>` names. The stub answers for the far one: no test leaves this machine."""
        Studio.fail, Studio.other = set(fail), {}
        asked_at, real = [], page._get

        def get(base, path):
            asked_at.append(base)
            return real(self.base, path)

        held = {"mws.studio": self.base, "mws.remotes": f"far={self.FAR}"} if held is None else held
        with mock.patch.object(page.writes, "read_settings", return_value=held), mock.patch.object(page, "_get", get):
            out = page._read(SimpleNamespace(connection=None, now=READ.now, parameters={"studio": [asked]} if asked else {}))
        return out, set(asked_at)

    def test_the_studio_the_address_names_is_the_one_read(self):
        """sd:16078: the page read this machine's studio alone, so one on another machine could not be seen."""
        out, asked = self.pick("")
        self.assertEqual((out["studio"], out["studios"], out["base"], out["tile"], asked), ("", ["far"], self.base, page.TILE, {self.base}))
        out, asked = self.pick("far")
        self.assertEqual((out["studio"], out["studios"], out["base"], asked), ("far", ["far"], self.FAR, {self.FAR}))
        self.assertEqual([job["id"] for job in out["jobs"]], ["new", "old"])
        self.assertEqual(out["tile"], "mezmo/simulator-far", "this machine's own tile is never a far studio's (sd:16129)")

    def test_a_picked_studio_has_a_tile_of_its_own_name(self):
        """sd:16129: `<mws.tile>-<name>`, from the tile the settings name; a studio they do not name has none."""
        held = {"mws.studio": self.base, "mws.tile": "lab/sim", "mws.remotes": f"far-2={self.FAR}"}
        self.assertEqual([self.pick(name, held)[0]["tile"] for name in ("", "far-2", "far")], ["lab/sim", "lab/sim-far-2", ""])

    def test_a_far_studio_that_is_down_offers_no_start_here(self):
        out, _ = self.pick("far", fail=ANSWERS)
        self.assertEqual((out["state"], out["reason"]), ("down", f"The studio on far does not answer at {self.FAR} (HTTPError)."))

    def test_a_name_the_settings_do_not_hold_reads_no_studio(self):
        """Another machine's lists under a name that is not its own would be a wrong answer, not a default."""
        for held in ({"mws.studio": self.base, "mws.remotes": f"far={self.FAR}"}, {"mws.studio": self.base}):
            out, asked = self.pick("gone", held)
            self.assertEqual((out["state"], out["studio"], out["base"], asked), ("down", "gone", "", set()))
            self.assertEqual(out["reason"], "No studio named gone is in this plugin's settings (mws.remotes).")


class TheSettings(unittest.TestCase):
    #: What the page reads with nothing set, spelled here and not taken from the module: compared with its own
    #: constants, a wrong address or tile there passed every test (sd:15843).
    STUDIO, TILE = "http://127.0.0.1:8740", "mezmo/simulator"

    def settings(self, **held):
        with mock.patch.object(page.writes, "read_settings", return_value=held):
            return page._settings(None)

    def test_unset_reads_the_studio_and_tile_the_page_names(self):
        self.assertEqual(self.settings(), (self.STUDIO, self.TILE))
        said = json.loads((ROOT / "mws" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]
        for key, value in (("studio", self.STUDIO), ("tile", self.TILE)):
            self.assertTrue(said[key]["description"].endswith(f"unset is {value}"), "Settings names the same default")

    def test_a_studio_address_off_the_loopback_is_never_read(self):
        for named in ("http://example.test:8740", "https://127.0.0.1:8740", "http://127.0.0.1:8740@example.test",
                      "http://127.0.0.1:8740/../x", "http://198.51.100.7:8740", "file:///etc/hosts"):
            with self.subTest(studio=named):
                self.assertEqual(self.settings(**{"mws.studio": named})[0], self.STUDIO)
        self.assertEqual(self.settings(**{"mws.studio": "http://localhost:8741"})[0], "http://localhost:8741")

    def test_only_a_tailnet_https_address_is_a_far_studio(self):
        good = "far=https://far.example-tailnet.ts.net:8740, two=https://two.example-tailnet.ts.net"
        self.assertEqual(page._remotes(good), {"far": "https://far.example-tailnet.ts.net:8740", "two": "https://two.example-tailnet.ts.net"})
        self.assertEqual(page._remotes(None), {})
        said = json.loads((ROOT / "mws" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]["remotes"]["pattern"]
        self.assertIsNotNone(re.fullmatch(said, good), "Settings takes what the page reads")
        for named in ("far=http://far.example-tailnet.ts.net:8740", "far=https://example.test:8740", "far=https://198.51.100.7:8740",
                      "far=https://far.example-tailnet.ts.net@example.test", "far=https://far.example-tailnet.ts.net.example.test",
                      "far=https://far.example-tailnet.ts.net:8740/x", "far=https://ts.net", "Far=https://far.example-tailnet.ts.net",
                      "=https://far.example-tailnet.ts.net", "https://far.example-tailnet.ts.net", "far=file:///etc/hosts", "far"):
            with self.subTest(remote=named):
                self.assertEqual(page._remotes(named), {})
                self.assertIsNone(re.fullmatch(said, named))

    def test_whatever_is_typed_an_accepted_address_is_the_tailnet_s(self):
        parts = ["far=", "https://", "http://", "far", ".tail", ".ts.net", "@", ":", "8740", "/", "\\", "#", "?", "%2e", "\n", " ", ".", "example.test", "\u2025", "=", "x" * 300, ""]
        rng, taken = random.Random(16078), 0
        for _ in range(20000):
            text = "".join(rng.choices(parts, k=rng.randint(0, 9))) if rng.random() < .7 else "far=https://far.tail.ts.net" + "".join(rng.choices(parts, k=rng.randint(0, 3)))
            for address in page._remotes(text).values():
                taken += 1
                url = urlsplit(address)
                self.assertEqual((url.scheme, url.username, url.path, url.query, url.fragment), ("https", None, "", "", ""), repr(text))
                self.assertTrue(url.hostname.endswith(".ts.net"), repr(text))
        self.assertGreater(taken, 100, "the check must see accepted addresses")

    def test_a_tile_that_is_no_place_slash_name_falls_back(self):
        for named in ("work", "../x/y", "Work/Simulator", "mezmo/simulator/extra"):
            with self.subTest(tile=named):
                self.assertEqual(self.settings(**{"mws.tile": named})[1], self.TILE)
        self.assertEqual(self.settings(**{"mws.tile": "work/sim-2"})[1], "work/sim-2")


MARKUP_JS = (Path(v2.__file__).resolve().parent / "static" / "markup.js").read_text(encoding="utf-8")
MWS_JS = (ROOT / "mws" / "pages" / "static" / "mws.js").read_text(encoding="utf-8")
DOC = {"read": READ.now, "base": "http://127.0.0.1:8090", "tile": "mezmo/simulator", "studio": "", "studios": [], "state": "read", "reason": "", "unread": [],
       "runs": [{"id": "run-1", "live": True, "endpoint": "", "host": "h", "problem": ""}], "jobs": [], "experiments": []}


class TheScript(unittest.TestCase):
    """mws.js under JavaScriptCore, against the stand-in page and shell the core's page tests use."""

    LISTS = ("const $ = id => ELS[id].html; for (const id of ['runs', 'jobs', 'experiments']) R[id] = [$(id), $(id + '-tally')];"
             " R.counts = COUNTS; R.said = OUT.states.at(-1); R.sub = document.getElementById('sub').textContent; R.studio = $('studio');")

    def run_page(self, doc, body=LISTS, search=""):
        answers = {"/api/mws/studio": doc, "/api/place/mezmo/overview": {"rows": [], "reason": ""}}
        script = (STAND_IN + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL
                  + "\nwindow.shell.row = () => null; window.shell.setContext = () => {};\n" + READ_SHELL
                  + "\nconst COUNTS = {}; window.shell.view = { ...(window.shell.view || {}), count: (id, n) => { COUNTS[id] = n; } };\n"
                  + f"location.search = {json.dumps(search)}; window.shell.url = p => {{ OUT.url = String(p); location.search = OUT.url && '?' + OUT.url; }};\n"
                  + "function clearTimeout() {}\n"  # the stand-in has none; the page clears its follow-up timer on each draw
                  # The stand-in's own timer fires at once: a run that is followed would be read again without end.
                  + "function setTimeout(f, ms) { (OUT.waits = OUT.waits || []).push(ms); return 0; }\n"
                  + f"\nANSWER = path => [200, {json.dumps(answers)}[path.split('?')[0]]];\n" + MWS_JS
                  + "\nvar R = {};\n(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\nawait flush();\n"
                  + body + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.toasts = []; return JSON.stringify(OUT); }\n")
        result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIsNone(out["error"])
        return out["R"]

    def test_a_list_that_was_not_read_says_so_and_shows_no_count(self):
        """Review of sd:15830: "No job yet." and a 0 for a list whose read failed."""
        why = "Not every list was read: /api/jobs: HTTPError."
        out = self.run_page({**DOC, "state": "partial", "reason": why, "unread": ["jobs"]})
        self.assertEqual(out["jobs"], ['<tr class="empty"><td colspan="6">The jobs were not read.</td></tr>', ""])
        self.assertEqual((out["counts"]["jobs"], out["counts"]["runs"], out["counts"]["experiments"]), (None, 1, 0))
        self.assertEqual(out["experiments"], ['<tr class="empty"><td colspan="4">No experiment yet.</td></tr>', "0"])
        self.assertEqual((out["runs"][1], out["sub"]), ("1", "The simulator studio's runs, jobs and experiments."))
        self.assertIn("The studio is running", out["studio"])
        self.assertEqual((out["said"]["kind"], out["said"]["title"], out["said"]["text"]), ("partial", "Partly read", why))
        runs = self.run_page({**DOC, "state": "partial", "reason": why, "unread": ["runs"], "runs": []}, self.LISTS + " R.live = $('studio-tally');")
        self.assertEqual((runs["runs"], runs["live"]), (['<tr class="empty"><td colspan="4">The runs were not read.</td></tr>', ""], ""))
        self.assertEqual(self.run_page(DOC, "R.live = ELS['studio-tally'].html;")["live"], "1 live of 1 runs")

    def test_an_answer_that_was_not_read_is_not_a_studio_that_is_not_running(self):
        """Closing review of sd:15830, second reviewer: the page's own read failed, the studio card said "Not read", and
        the three lists under it said the studio is not running."""
        failed = ("const was = ANSWER; ANSWER = path => path === '/api/mws/studio' ? [500, { error: 'Stub: down' }] : was(path);"
                  " await window.PAGE_AGAIN.run(); await flush();" + self.LISTS)
        out = self.run_page(DOC, failed)
        self.assertIn("<b>Not read</b>", out["studio"])
        self.assertEqual(out["runs"], ['<tr class="empty"><td colspan="4">Not read.</td></tr>', ""])
        self.assertEqual(out["jobs"], ['<tr class="empty"><td colspan="6">Not read.</td></tr>', ""])
        self.assertEqual(out["experiments"], ['<tr class="empty"><td colspan="4">Not read.</td></tr>', ""])
        self.assertEqual(out["counts"], {"runs": None, "jobs": None, "experiments": None})

    def test_a_list_that_left_an_entry_out_draws_its_rows_and_no_count(self):
        """Second pass over the closing review of sd:15830: a list with one record and one entry that is no record
        drew "1 live of 1 runs", a tally of 1 and a tab count of 1, though one of two entries did not read."""
        why = "Not everything was read: /api/runs: 1 of 2 entries did not read."
        out = self.run_page({**DOC, "state": "partial", "reason": why, "short": ["runs"]}, self.LISTS + " R.live = $('studio-tally');")
        self.assertIn('<tr data-id="run:run-1">', out["runs"][0], "the rows that read are drawn")
        self.assertEqual((out["runs"][1], out["live"], out["counts"]), ("", "", {"runs": None, "jobs": 0, "experiments": 0}))
        self.assertEqual(out["jobs"], ['<tr class="empty"><td colspan="6">No job yet.</td></tr>', "0"], "a list that read whole keeps its count")
        self.assertEqual((out["said"]["kind"], out["said"]["text"]), ("partial", why))

    def test_every_list_read_states_its_empty_lists_and_counts(self):
        out = self.run_page(DOC)
        self.assertEqual(out["jobs"], ['<tr class="empty"><td colspan="6">No job yet.</td></tr>', "0"])
        self.assertEqual((out["counts"], out["said"]), ({"runs": 1, "jobs": 0, "experiments": 0}, None))

    def test_a_studio_that_is_down_offers_its_start_and_counts_nothing(self):
        down = {**DOC, "state": "down", "reason": "The studio does not answer at http://127.0.0.1:8090 (URLError). Start it below.", "runs": []}
        out = self.run_page(down)
        self.assertEqual(out["jobs"], ['<tr class="empty"><td colspan="6">The studio is not running, so its lists are not read.</td></tr>', ""])
        self.assertEqual((out["counts"], out["said"], out["sub"]),
                         ({"runs": None, "jobs": None, "experiments": None}, None, "The simulator studio is not running."))
        self.assertIn("The studio is not running", out["studio"])

    #: Presses a studio in the picker, as calendar's tests press a range.
    PRESS = """const press = async v => { ELS.studios.listeners.click.forEach(f => f({ target: { closest: s => s === '[data-f="studio"]' ? { dataset: { f: 'studio', v } } : null } })); await flush(); };
"""
    FAR = {**DOC, "studio": "far", "studios": ["far"], "base": "https://far.example-tailnet.ts.net:8740", "tile": "mezmo/simulator-far"}

    def test_one_studio_draws_no_picker(self):
        self.assertEqual(self.run_page(DOC, "R.pick = ELS.studios.html;")["pick"], "")

    def test_a_press_reads_the_other_studio_and_the_address_holds_it(self):
        body = (self.PRESS + f"const was = ANSWER; ANSWER = path => path === '/api/mws/studio?studio=far' ? [200, {json.dumps(self.FAR)}] : was(path);"
                "R.first = ELS.studios.html; await press('far'); R.far = [ELS.studios.html, OUT.url, ELS.studio.html]; R.gets = OUT.gets.slice();"
                " await press(''); R.home = [ELS.studios.html, OUT.url];")
        out = self.run_page({**DOC, "studios": ["far"]}, body)
        on = lambda html: re.findall(r'data-v="([^"]*)" aria-pressed="true"', html)
        self.assertEqual((on(out["first"]), on(out["far"][0]), on(out["home"][0])), ([""], ["far"], [""]))
        self.assertIn("This machine", out["first"])
        self.assertEqual((out["far"][1], out["home"][1]), ("studio=far", ""))
        self.assertIn("/api/mws/studio?studio=far", out["gets"])
        self.assertIn('href="https://far.example-tailnet.ts.net:8740/studio"', out["far"][2])

    def test_a_switch_drops_this_machine_s_commands_before_the_far_read_answers(self):
        """The old studio's Stop stayed live until the new read landed, and for good when that read failed."""
        tile = {"rows": [{"id": "simulator", "actions": [{"label": "Stop"}]}], "reason": ""}
        body = (self.PRESS + f"ANSWER = path => path === '/api/place/mezmo/overview' ? [200, {json.dumps(tile)}] : path === '/api/mws/studio' ? [200, {json.dumps({**DOC, 'studios': ['far']})}] : [500, {{}}];"
                "await window.PAGE_AGAIN.run(); await flush(); R.before = ELS.studio.html; const p = press('far'); R.during = [ELS.studio.html, ELS.runs.html]; await p; R.after = ELS.studio.html;")
        out = self.run_page({**DOC, "studios": ["far"]}, body)
        self.assertIn('data-act="Stop"', out["before"])
        for html in (out["during"][0], out["after"]):
            self.assertNotIn("data-act", html)
            self.assertIn("Not read", html)
        self.assertIn("Not read.", out["during"][1], "the old studio's runs stood under the new name")

    def test_a_far_studio_out_of_reach_is_not_called_stopped(self):
        """A dropped tailnet link looks the same as a stopped studio: the page says only that it does not answer."""
        out = self.run_page({**self.FAR, "state": "down", "reason": f"The studio on far does not answer at {self.FAR['base']} (URLError).", "runs": []},
                            "R.all = [ELS.studio.html, ELS.runs.html, document.getElementById('sub').textContent];", search="?studio=far")["all"]
        for said in out:
            self.assertIn("The studio on far does not answer", said)
            self.assertNotIn("not running", said)

    def test_a_name_with_no_studio_is_not_called_stopped(self):
        out = self.run_page({**self.FAR, "studio": "gone", "base": "", "state": "down", "reason": "No studio named gone is in this plugin's settings (mws.remotes).", "runs": []},
                            "R.all = ELS.studio.html + ELS.runs.html + document.getElementById('sub').textContent;", search="?studio=gone")["all"]
        self.assertIn("No such studio", out)
        self.assertNotIn("not running", out)

    #: The Overview's rows: this machine's tile, and the far studio's own, hosted on that machine.
    HERE = {"id": "simulator", "host": "", "actions": [{"label": "Start"}, {"label": "Stop"}]}

    @staticmethod
    def hosted(**lasts):
        """The far studio's tile, with each action's last run; one with none did not run yet."""
        return {"id": "simulator-far", "host": "far-mac", "actions": [
            {"label": name, "last": {"host": "far-mac", **lasts.get(name, {"state": "none"})}} for name in ("Start", "Stop", "Restart", "Status")]}

    def far(self, *rows, doc=None, body="", **overview):
        """The far studio's card, with the Overview answering `rows`."""
        answer = (f"const was = ANSWER; ANSWER = path => path === '/api/place/mezmo/overview' ? [200, {json.dumps({'state': 'read', 'rows': rows, 'problems': [], 'reason': '', **overview})}] : was(path);"
                  " await window.PAGE_AGAIN.run(); await flush();")
        return self.run_page(doc or self.FAR, answer + body + "R.studio = ELS.studio.html; R.waits = OUT.waits || []; R.posts = OUT.posts;", search="?studio=far")

    #: Presses one of the card's buttons, and reads what the page says of it.
    ACT = """const b = { dataset: { act: 'Stop' } }; const click = async () => { ELS.studio.listeners.click.forEach(f => f({ target: { closest: () => b } })); await flush(); R.out = document.getElementById('studio-out').textContent; };
"""

    def test_a_far_studio_s_buttons_are_its_hosted_tile_s(self):
        """sd:16129: a picked studio showed no Start, Stop or Status at all."""
        for doc in (self.FAR, {**self.FAR, "state": "down", "reason": "The studio on far does not answer.", "runs": []}):
            out = self.far(self.HERE, self.hosted(), doc=doc)["studio"]
            self.assertEqual(re.findall(r'data-act="([^"]*)"', out), ["Start", "Stop", "Status"])
            self.assertIn("Runs on far-mac; a press takes up to five minutes to start.", out)

    def test_a_press_asks_the_far_tile_alone(self):
        out = self.far(self.HERE, self.hosted(), body=self.ACT + "const read = ANSWER; ANSWER = path => path === '/api/place/tiles' ? [202, { requested: 'r1', host: 'far-mac' }] : read(path); await click();")
        self.assertEqual([post[:2] for post in out["posts"]], [["/api/place/tiles", {"realm": "mezmo", "tile": "simulator-far", "action": "Stop"}]])
        self.assertEqual(out["out"], "Stop asked of far-mac; it starts within about five minutes.")

    def test_a_press_with_no_answer_is_not_called_refused(self):
        for answer, said in (("[400, { error: 'Nothing ran: no such line.' }]", "Stop did not start: Nothing ran: no such line."),
                             ("Promise.reject(new Error('gone'))", "Stop got no answer, so whether it started is not known: gone")):
            out = self.far(self.hosted(), body=self.ACT + f"const read = ANSWER; ANSWER = path => path === '/api/place/tiles' ? {answer} : read(path); await click();")
            self.assertEqual(out["out"], said)

    def test_a_far_studio_with_no_hosted_tile_names_the_line_that_is_missing(self):
        """This machine's tile is no fallback, and a tile that names no other machine would act on this one."""
        local, bare = {**self.hosted(), "host": ""}, {**self.hosted(), "actions": [{"label": "Update"}]}
        for rows in ((self.HERE,), (self.HERE, local), (bare,), ()):
            with self.subTest(rows=rows):
                out = self.far(*rows, problems=["line 7: expected tile"])["studio"]
                self.assertNotIn("data-act", out)
                self.assertIn("tile|mezmo|simulator-far|&lt;label&gt;|&lt;folder&gt;|-|&lt;host&gt;", out)
                self.assertIn("line 7: expected tile", out)
        unread = self.far(state="unknown", reason="place-tiles.conf was not read: PermissionError")["studio"]
        self.assertIn("place-tiles.conf was not read: PermissionError", unread)
        self.assertNotIn("simulator-far", unread, "a file that was not read is no missing line")

    def test_a_hosted_run_s_states_are_shown(self):
        old, new = "2026-01-01T00:00:00+00:00", "2026-01-01T00:09:00Z"
        done = {"state": "done", "exit": 0, "started": old, "written": old, "output": "studio: up"}
        when = lambda at: f'<time class="rel" datetime="{at}"></time>'
        for last, said, follows in (
                ({"state": "pending", "requested": new}, f"Stop: asked of far-mac {when(new)}; it starts within five minutes of that", True),
                ({"state": "starting", "started": new, "written": new}, f"Stop: starting on far-mac · {when(new)}", True),
                ({"state": "running", "started": new, "written": new}, f"Stop: running on far-mac · {when(new)}", True),
                ({"state": "done", "exit": 3, "started": new, "written": new, "output": 7}, f"Stop: done on far-mac, exit 3 · {when(new)}", False),
                ({"state": "refused", "reason": "Nothing ran: <no> line", "written": new}, f"Stop: refused on far-mac: Nothing ran: &lt;no&gt; line · {when(new)}", False)):
            with self.subTest(state=last["state"]):
                out = self.far(self.hosted(Stop=last, Status=done))
                self.assertIn(said, out["studio"])
                self.assertEqual((out["studio"].count(" disabled"), bool(out["waits"])), (3, True) if follows else (0, False))
        self.assertIn("<pre>studio: up</pre>", self.far(self.hosted(Status=done))["studio"])
        torn = {"state": "unknown", "reason": "its row holds no object"}
        self.assertIn("Start: unknown on far-mac: its row holds no object", self.far(self.hosted(Start=torn))["studio"])

    #: The Overview's answers that read no state of the far studio's commands: no answer, no file, no rows of its host.
    UNREAD = {"state": "unknown", "reason": "the host's rows were not read"}

    def unread(self):
        rows = [self.hosted(**dict.fromkeys(("Start", "Stop", "Restart", "Status"), self.UNREAD))]
        return ([500, {"error": "Stub: down"}], [200, {"state": "unknown", "reason": "the file was not read", "rows": []}],
                [200, {"state": "read", "reason": "", "rows": rows}])

    def test_an_accepted_request_outlives_a_refresh_that_fails(self):
        """Review of sd:16129: Stop was accepted, the next read failed, and the card offered Start, Stop and Status again."""
        press = self.ACT + "const read = ANSWER; ANSWER = path => path === '/api/place/tiles' ? [202, { requested: 'r1', host: 'far-mac' }] : read(path); await click();"
        reload = " await window.PAGE_AGAIN.run(); await flush(); R.said = document.getElementById('studio-out').textContent; OUT.waits = OUT.waits.slice(-1);"
        fails = [("/api/mws/studio", [500, {}]), *(("/api/place/mezmo/overview", answer) for answer in self.unread())]
        for path, answer in fails:
            with self.subTest(path=path, answer=answer):
                fail = f" ANSWER = path => path.startsWith({json.dumps(path)}) ? {json.dumps(answer)} : read(path);"
                out = self.far(self.hosted(), body=press + fail + reload + " await click();")
                self.assertEqual(out["studio"].count(" disabled"), 3)
                self.assertEqual(out["said"], "Stop asked of far-mac; it starts within about five minutes.")
                self.assertEqual((len(out["posts"]), out["waits"]), (1, [15000]), "no second press, and the page keeps reading")
        # The first read that answers says what holds: the request's own row, or none.
        out = self.far(self.hosted(), body=press + " ANSWER = read;" + reload)
        self.assertEqual((out["studio"].count(" disabled"), out["said"]), (0, ""))

    def test_a_press_with_no_answer_holds_the_buttons_until_a_read_answers(self):
        body = self.ACT + "const read = ANSWER; ANSWER = path => path === '/api/place/tiles' ? Promise.reject(new Error('gone')) : [500, {}]; await click(); await window.PAGE_AGAIN.run(); await flush();"
        self.assertEqual(self.far(self.hosted(), body=body)["studio"].count(" disabled"), 3)

    def test_a_request_the_page_has_read_outlives_an_overview_that_fails(self):
        pending = self.hosted(Stop={"state": "pending", "requested": "2026-01-01T00:09:00Z"})
        for answer in self.unread():
            with self.subTest(answer=answer):
                body = f"const read = ANSWER; ANSWER = path => path === '/api/place/mezmo/overview' ? {json.dumps(answer)} : read(path); await window.PAGE_AGAIN.run(); await flush(); OUT.waits = OUT.waits.slice(-1);"
                out = self.far(pending, body=body)
                self.assertIn("Stop: asked of far-mac", out["studio"])
                self.assertIn("commands were not read", out["studio"])
                self.assertEqual((out["studio"].count(" disabled"), out["waits"]), (3, [15000]))

    def test_a_failed_read_does_not_swap_this_machine_s_tile_for_the_default_one(self):
        """With no document the page asked for mezmo/simulator, so a press on a tile of another name was forgotten."""
        rows = json.dumps({"rows": [{"id": "sim", "host": "", "actions": [{"label": "Start"}, {"label": "Stop"}]}, self.HERE]})
        body = (self.ACT + f"const was = ANSWER; ANSWER = path => path.startsWith('/api/place/') && path.endsWith('/overview') ? [200, {rows}] : path === '/api/place/tiles' ? [202, {{ started: 'now' }}] : was(path);"
                " await window.PAGE_AGAIN.run(); await flush(); await click(); const read = ANSWER; ANSWER = path => path === '/api/mws/studio' ? [500, {}] : read(path);"
                " await window.PAGE_AGAIN.run(); await flush(); R.studio = ELS.studio.html; R.gets = OUT.gets;")
        out = self.run_page({**DOC, "tile": "lab/sim"}, body)
        self.assertEqual(out["studio"].count(" disabled"), 2)
        self.assertNotIn("/api/place/mezmo/overview", out["gets"])

    def test_a_read_that_began_before_the_press_does_not_free_the_buttons(self):
        body = (self.ACT + "let land; const read = ANSWER, row = read('/api/place/mezmo/overview'); ANSWER = path => path === '/api/place/mezmo/overview' ? new Promise(f => { land = f; })"
                " : path === '/api/place/tiles' ? [202, { requested: 'r1', host: 'far-mac' }] : read(path); await window.PAGE_AGAIN.run(); await flush(); await click(); land(row); await flush(); await click();")
        out = self.far(self.hosted(), body=body)
        self.assertEqual((out["studio"].count(" disabled"), len(out["posts"])), (3, 1))

    def test_this_machine_s_tile_that_answers_late_is_not_the_far_studio_s(self):
        """The pick moved while the tile was read, and the page's own read failed on both sides of it."""
        rows = json.dumps({"rows": [{**self.HERE, "host": "other-mac"}]})
        body = (self.PRESS + "let land; ANSWER = path => path === '/api/place/mezmo/overview' ? new Promise(f => { land = f; }) : [500, {}];"
                f"await window.PAGE_AGAIN.run(); await flush(); await press('far'); land([200, {rows}]); await flush(); R.studio = ELS.studio.html;")
        self.assertNotIn("data-act", self.run_page({**DOC, "studios": ["far"]}, body)["studio"])

    def test_a_studio_the_settings_drop_keeps_no_button(self):
        gone = {**self.FAR, "base": "", "tile": "", "state": "down", "reason": "No studio named far is in this plugin's settings (mws.remotes).", "runs": []}
        body = f"R.before = ELS.studio.html; const held = ANSWER; ANSWER = path => path.startsWith('/api/mws/') ? [200, {json.dumps(gone)}] : held(path); await window.PAGE_AGAIN.run(); await flush();"
        out = self.far(self.hosted(), body=body)
        self.assertIn("data-act", out["before"])
        self.assertNotIn("data-act", out["studio"])
        late = ("let land; const row = await ANSWER('/api/place/mezmo/overview'), first = ANSWER;"
                " ANSWER = path => path === '/api/place/mezmo/overview' ? new Promise(f => { land = f; }) : first(path); await window.PAGE_AGAIN.run(); await flush();"
                f" ANSWER = path => [200, {json.dumps(gone)}]; await window.PAGE_AGAIN.run(); await flush(); land(row); await flush();")
        self.assertNotIn("data-act", self.far(self.hosted(), body=late)["studio"], "a tile read before the drop landed after it")


if __name__ == "__main__":
    unittest.main()
