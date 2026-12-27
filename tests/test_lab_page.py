"""The Gen-AI lab page's two readers (pack sd:15772): the trace projects of the local Phoenix, and the collected files.

The Phoenix tests talk to a stub on 127.0.0.1 whose port the environment names, as the telemetry wrapper's does, so no
test needs a running Phoenix. The folder tests build their own folders. They hold what the page promises: a Phoenix
that is down is a state with its reason, one project's failed read costs that row alone, and the collected view opens
no file.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_pages import PACK, ROOT  # first: it puts the core on the path

if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))

from sd_dashboard import v2  # noqa: E402
from test_v2_read import READ_SHELL  # type: ignore[import-not-found]  # noqa: E402
from test_v2_tasks import SHELL, STAND_IN  # type: ignore[import-not-found]  # noqa: E402
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]  # noqa: E402

_spec = importlib.util.spec_from_file_location("lab_page_under_test", ROOT / "lab" / "pages" / "lab.py")
page = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(page)

READ = SimpleNamespace(connection=None, now="2026-01-01T00:00:00+00:00")
PROJECTS = [{"id": "UHJvamVjdDox", "name": "older"}, {"id": "UHJvamVjdDoy", "name": "newer"},
            {"id": "UHJvamVjdDoz", "name": "broken"}, {"id": "../../etc", "name": "no node id"}, "not a project"]
SPANS = {"UHJvamVjdDox": [{"name": "chat", "start_time": "2026-01-01T08:00:00Z", "status_code": "OK", "attributes": {"k": "v"}}],
         "UHJvamVjdDoy": [{"name": "tool", "start_time": "2026-01-02T08:00:00Z", "status_code": "ERROR"}]}


class Phoenix(BaseHTTPRequestHandler):
    seen: list[str] = []
    other: dict = {}  # a path's answer for one test, in place of the fixture's

    def do_GET(self):
        type(self).seen.append(self.path)
        if self.path in type(self).other:
            return self.answer(type(self).other[self.path])
        if self.path == "/v1/projects":
            return self.answer({"data": PROJECTS})
        ident = self.path.split("/")[3]
        if ident not in SPANS:
            self.send_response(500)
            self.end_headers()
            return None
        return self.answer({"data": SPANS[ident]})

    def answer(self, body):
        raw = json.dumps(body).encode()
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


class TheProjects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Phoenix)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def read(self, port, other=None):
        Phoenix.seen, Phoenix.other = [], other or {}
        with mock.patch.dict(os.environ, {"GENAI_TRACES_UI_PORT": str(port)}):
            return page._read(READ)

    def test_an_answer_without_its_list_is_not_read_and_never_no_project(self):
        """Closing review of sd:15830: a missing `data` read as an empty list, so an answer in another shape drew
        "Phoenix holds no project yet." and "0 projects". The shape is checked before the count."""
        port = self.server.server_address[1]
        for body in ({"error": "starting"}, {"data": None}, {"data": {"UHJvamVjdDox": {}}}, [], "busy"):
            with self.subTest(body=body):
                out = self.read(port, {"/v1/projects": body})
                self.assertEqual((out["state"], out["rows"]), ("down", []))
                self.assertEqual(out["reason"], f"Phoenix answered at http://127.0.0.1:{port} without its list of projects: they were not read.")
        out = self.read(port, {"/v1/projects": {"data": ["not a project", {"id": "../../etc"}]}})
        self.assertEqual((out["state"], out["rows"]), ("down", []))
        self.assertEqual(out["reason"], f"Phoenix listed 2 projects at http://127.0.0.1:{port} and none of them read: no row is a project with a node id.")
        self.assertEqual([(out["state"], out["rows"], out["reason"]) for out in [self.read(port, {"/v1/projects": {"data": []}})]],
                         [("read", [], "")], "a list that is there and empty is read")

    def test_a_span_answer_without_its_list_is_the_rows_reason_and_never_no_span(self):
        port = self.server.server_address[1]
        out = self.read(port, {"/v1/projects/UHJvamVjdDox/spans?limit=1": {"error": "busy"}})
        older = next(row for row in out["rows"] if row["name"] == "older")
        self.assertEqual((older["span"], older["why"]), ("", "its answer holds no list of spans"))

    def test_a_newest_span_that_is_no_object_is_the_rows_reason_and_never_no_span(self):
        """Second pass over the fixes: `{"data": [null]}` gave the row of an empty list, and the page said "no span yet"."""
        port = self.server.server_address[1]
        for entry in (None, "span", ["tool"], 7):
            with self.subTest(entry=entry):
                out = self.read(port, {"/v1/projects/UHJvamVjdDox/spans?limit=1": {"data": [entry]}})
                older = next(row for row in out["rows"] if row["name"] == "older")
                self.assertEqual((older["span"], older["why"]), ("", "its newest span is not an object"))
        out = self.read(port, {"/v1/projects/UHJvamVjdDox/spans?limit=1": {"data": []}})
        self.assertEqual([(row["span"], row["why"]) for row in out["rows"] if row["name"] == "older"], [("", "")],
                         "a list that is there and empty is no span yet")

    def test_each_project_is_a_row_with_its_newest_span_newest_first(self):
        out = self.read(self.server.server_address[1])
        # Two of the fixture's five entries are no project: they are left out and counted, and the read is partial.
        self.assertEqual((out["state"], out["reason"], out["read"]), ("partial", "Not every project was read: 2 of 5 entries did not read.", READ.now))
        self.assertEqual([row["name"] for row in out["rows"]], ["newer", "older", "broken"])
        self.assertEqual(out["rows"][0], {"id": "UHJvamVjdDoy", "name": "newer", "span": "tool",
                                          "at": "2026-01-02T08:00:00Z", "status": "ERROR", "why": ""})

    def test_only_the_named_fields_of_a_span_leave_the_module(self):
        out = self.read(self.server.server_address[1])
        self.assertTrue(all(set(row) == {"id", "name", "span", "at", "status", "why"} for row in out["rows"]))

    def test_a_project_whose_spans_do_not_read_keeps_its_row_and_says_why(self):
        broken = next(row for row in self.read(self.server.server_address[1])["rows"] if row["name"] == "broken")
        self.assertEqual((broken["span"], broken["at"]), ("", ""))
        self.assertIn("HTTPError", broken["why"])

    def test_an_id_that_is_no_node_id_is_never_part_of_an_address(self):
        self.read(self.server.server_address[1])
        self.assertFalse([path for path in Phoenix.seen if ".." in path or "etc" in path], Phoenix.seen)

    def test_a_phoenix_that_is_down_is_a_state_with_its_reason(self):
        port = free_port()
        out = self.read(port)
        self.assertEqual((out["state"], out["rows"]), ("down", []))
        self.assertIn(f"http://127.0.0.1:{port}", out["reason"])
        self.assertIn("start", out["reason"], "it names the way to start Phoenix")

    def test_a_port_that_is_no_number_reads_the_default_port_on_the_loopback(self):
        for named in ("6016@example.test", "example.test:80/", ""):
            with self.subTest(port=named), mock.patch.dict(os.environ, {"GENAI_TRACES_UI_PORT": named}):
                self.assertEqual(page._base(), "http://127.0.0.1:6016")


class TheCollectedFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, name, size, day):
        path = self.root / name
        path.write_bytes(b"x" * size)
        at = (day - 1) * 86400 + 12 * 3600 + 1_767_225_600  # noon UTC of 2026-01-<day>
        os.utime(path, (at, at))
        return path

    def test_a_folder_counts_its_files_by_day_and_signal_from_their_names(self):
        self.put("traces-1.json", 10, 1)
        self.put("metrics-1.json", 20, 1)
        self.put("logs-1.json", 30, 2)
        self.put("notes.txt", 5, 2)
        self.put(".hidden", 99, 2)
        out = page.folder(str(self.root))
        self.assertEqual((out["state"], out["files"], out["bytes"]), ("read", 4, 65))
        self.assertEqual([(d["files"], d["traces"], d["metrics"], d["logs"], d["other"]) for d in out["days"]],
                         [(2, 10, 20, 0, 0), (2, 0, 0, 30, 5)])
        self.assertTrue(out["newest"].startswith("2026-01-0"))

    def test_a_signal_is_the_whole_first_word_of_a_name(self):
        """sd:15842: `logstash.json` counted as logs, as its name starts with the letters."""
        for name in ("logs.jsonl", "logs-2026-01-01T00-00-00.000-size.jsonl", "logs_old.json", "logs"):
            self.put(name, 1, 1)
        for name in ("logstash.json", "metricsdb.json", "traces2.json", "tracesets-1.json"):
            self.put(name, 10, 1)
        self.assertEqual([{k: day[k] for k in ("traces", "metrics", "logs", "other")} for day in page.folder(str(self.root))["days"]],
                         [{"traces": 0, "metrics": 0, "logs": 4, "other": 40}])

    def test_no_file_is_opened(self):
        """Sizes and times come from the folder's entries: a file the process cannot read still counts."""
        self.put("traces-locked.json", 7, 1).chmod(0)
        with mock.patch("builtins.open", side_effect=AssertionError("the collected view opened a file")):
            out = page.folder(str(self.root))
        self.assertEqual((out["files"], out["bytes"]), (1, 7))

    def test_the_chart_holds_the_last_thirty_days_and_the_totals_every_file(self):
        for day in range(1, 36):
            self.put(f"traces-{day}.json", 1, day)
        out = page.folder(str(self.root))
        self.assertEqual((len(out["days"]), out["files"]), (page.DAYS, 35))

    def test_a_folder_that_is_missing_is_a_state_with_its_reason(self):
        out = page.folder(str(self.root / "gone"))
        self.assertEqual((out["state"], out["files"]), ("unknown", 0))
        self.assertIn("FileNotFoundError", out["reason"])

    def test_a_folder_that_is_missing_has_the_shape_of_one_that_was_read(self):
        """lab.js maps `days`: a key whose type differs on the error path throws in the page."""
        self.put("traces-1.json", 10, 1)
        shape = {key: type(value) for key, value in page.folder(str(self.root)).items()}
        self.assertEqual({key: type(value) for key, value in page.folder(str(self.root / "gone")).items()}, shape)
        with mock.patch("sd_db.writes.read_settings", return_value={"lab.raw": str(self.root)}):
            out = page._collected(READ)
        self.assertEqual(out["live"]["path"], str(self.root), "the test's own folder, never the one under the home folder")
        self.assertEqual({key: type(value) for key, value in out["archive"].items()}, shape)

    def test_the_archive_is_unset_until_its_setting_names_a_folder(self):
        self.put("traces-1.json", 10, 1)
        with mock.patch("sd_db.writes.read_settings", return_value={"lab.raw": str(self.root)}):
            out = page._collected(READ)
        self.assertEqual((out["live"]["files"], out["archive"]["state"]), (1, "unset"))
        self.assertIn("lab.archive", out["archive"]["reason"])
        with mock.patch("sd_db.writes.read_settings", return_value={"lab.raw": str(self.root), "lab.archive": str(self.root)}):
            self.assertEqual(page._collected(READ)["archive"]["files"], 1)


MARKUP_JS = (Path(v2.__file__).resolve().parent / "static" / "markup.js").read_text(encoding="utf-8")
LAB_JS = (ROOT / "lab" / "pages" / "static" / "lab.js").read_text(encoding="utf-8")


class TheScript(unittest.TestCase):
    """lab.js under JavaScriptCore, against the stand-in page and shell the core's page tests use."""

    def run_page(self, collected, body, projects=None):
        answers = {"/api/lab/projects": projects or {"read": READ.now, "state": "read", "base": "http://127.0.0.1:6016", "rows": [], "reason": ""},
                   "/api/lab/collected": collected}
        script = (STAND_IN + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL
                  + "\nwindow.shell.row = () => null; window.shell.setContext = () => {};\n" + READ_SHELL
                  + f"\nANSWER = path => [200, {json.dumps(answers)}[path]];\n" + LAB_JS
                  + "\nvar R = {};\n(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\nawait flush();\n"
                  + body + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.toasts = []; return JSON.stringify(OUT); }\n")
        result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIsNone(out["error"])
        return out["R"]

    def collected(self, settings):
        with mock.patch("sd_db.writes.read_settings", return_value=settings):
            return page._collected(READ)

    def test_folders_that_do_not_read_draw_their_reasons_and_an_empty_chart(self):
        """What the reader returns for a machine with no telemetry folder and no archive setting, drawn by the script."""
        with tempfile.TemporaryDirectory() as tmp:
            for settings in ({"lab.raw": f"{tmp}/gone"}, {"lab.raw": f"{tmp}/gone", "lab.archive": f"{tmp}/none"}):
                with self.subTest(settings=sorted(settings)):
                    out = self.run_page(self.collected(settings), "const $ = id => document.getElementById(id).html;"
                                        " R.folders = $('folders'); R.chart = $('chart'); R.days = $('days'); R.n = $('collected-n');")
                    self.assertNotIn("did not read", out["folders"])
                    self.assertIn('data-state="unknown"', out["folders"])
                    self.assertIn("FileNotFoundError", out["folders"])
                    # Review of sd:15830: "0 B in 0 files" and "No file yet." stated what no read had measured.
                    self.assertIn("The collected files were not read.", out["chart"])
                    self.assertIn('<td colspan="5">Not read.</td>', out["days"])
                    self.assertEqual(out["n"], "")
                    self.assertNotRegex(out["chart"] + out["days"] + out["n"], r"No file|0 B|0 files")

    def test_one_folder_read_counts_it_and_names_the_one_that_was_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "traces-1.json").write_bytes(b"x" * 2048)
            cases = (({"lab.raw": tmp, "lab.archive": f"{tmp}/gone"}, "2 KB in 1 file; the archive was not read"),
                     ({"lab.raw": f"{tmp}/gone", "lab.archive": tmp}, "2 KB in 1 file; the live folder was not read"),
                     ({"lab.raw": tmp}, "2 KB in 1 file"), ({"lab.raw": tmp, "lab.archive": tmp}, "4 KB in 2 files"))
            for settings, said in cases:
                with self.subTest(said=said):
                    self.assertEqual(self.run_page(self.collected(settings), "R.n = ELS['collected-n'].html;")["n"], said)

    def test_an_empty_folder_beside_one_not_read_is_not_no_file_yet(self):
        """Closing review of sd:15830, second reviewer: the live folder read with no file in it while the archive did
        not read, and the chart and the table said "No file yet." of files nobody had looked for."""
        with tempfile.TemporaryDirectory() as tmp:
            out = self.run_page(self.collected({"lab.raw": tmp, "lab.archive": f"{tmp}/gone"}),
                                "R.chart = ELS.chart.html; R.days = ELS.days.html; R.n = ELS['collected-n'].html;")
            self.assertEqual(out["chart"], '<figcaption class="ph">Not read: the archive.</figcaption>')
            self.assertEqual(out["days"], '<tr class="empty"><td colspan="5">Not read: the archive.</td></tr>')
            self.assertEqual(out["n"], "0 B in 0 files; the archive was not read")
            read = self.run_page(self.collected({"lab.raw": tmp}), "R.chart = ELS.chart.html; R.days = ELS.days.html;")
        self.assertEqual(read["chart"], '<figcaption class="ph">No file to chart yet.</figcaption>', "an unset archive is no failed read")
        self.assertEqual(read["days"], '<tr class="empty"><td colspan="5">No file yet.</td></tr>')

    def test_a_reload_that_fails_takes_the_old_chart_table_and_count(self):
        """The failed reload replaced the folders' cards alone: the chart, the days and the total of the read before it
        stayed on screen under "did not read"."""
        again = ("const was = ANSWER; ANSWER = path => path === '/api/lab/collected' ? [500, { error: 'Stub: down' }] : was(path);"
                 " await window.PAGE_AGAIN.run(); await flush();"
                 " R.folders = ELS.folders.html; R.chart = ELS.chart.html; R.days = ELS.days.html; R.n = ELS['collected-n'].html;")
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "traces-1.json").write_bytes(b"x" * 2048)
            out = self.run_page(self.collected({"lab.raw": tmp}), "R.before = ELS.days.html;" + again)
        self.assertIn('<td class="num">2 KB</td>', out["before"], "the fixture: the first read drew a day")
        self.assertIn("The collected files did not read: Stub: down", out["folders"])
        self.assertEqual((out["chart"], out["days"], out["n"]),
                         ('<figcaption class="ph">The collected files were not read.</figcaption>', '<tr class="empty"><td colspan="5">Not read.</td></tr>', ""))

    def test_a_phoenix_that_did_not_answer_holds_no_project_count(self):
        """Review of sd:15830: "Phoenix holds no project yet." and "0 projects" for a reply that was not read."""
        down = {"read": READ.now, "state": "down", "base": "http://127.0.0.1:6016", "rows": [],
                "reason": "Phoenix did not answer at http://127.0.0.1:6016: Stub: down."}
        none = self.collected({"lab.raw": "/nonexistent/example-telemetry"})  # never the folder under the home folder
        out = self.run_page(none, "R.rows = ELS.rows.html; R.tally = ELS.tally.html; R.sub = ELS.sub.textContent; R.said = OUT.states.at(-1);", down)
        self.assertEqual((out["rows"], out["tally"], out["sub"]),
                         ('<tr class="empty"><td colspan="5">Phoenix was not read.</td></tr>', "", "Phoenix was not read."))
        self.assertEqual((out["said"]["kind"], out["said"]["title"], out["said"]["text"]), ("error", "Not reachable", down["reason"]))
        read = self.run_page(none, "R.rows = ELS.rows.html; R.tally = ELS.tally.html; R.said = OUT.states.at(-1);")
        self.assertEqual((read["rows"], read["tally"], read["said"]),
                         ('<tr class="empty"><td colspan="5">Phoenix holds no project yet.</td></tr>', "0 projects", None))

    def test_a_partial_read_draws_its_rows_and_no_count(self):
        partial = {"read": READ.now, "state": "partial", "base": "http://127.0.0.1:6016", "reason": "Not every project was read: 2 of 5 entries did not read.",
                   "rows": [{"id": "UHJvamVjdDox", "name": "older", "span": "chat", "at": "2026-01-01T08:00:00Z", "status": "OK", "why": ""}]}
        none = self.collected({"lab.raw": "/nonexistent/example-telemetry"})
        out = self.run_page(none, "R.rows = ELS.rows.html; R.tally = ELS.tally.html; R.sub = ELS.sub.textContent; R.said = OUT.states.at(-1);", partial)
        self.assertIn('<tr data-id="UHJvamVjdDox">', out["rows"])
        self.assertEqual((out["tally"], out["sub"]), ("", "Experiment traces in the local Phoenix at http://127.0.0.1:6016."))
        self.assertEqual((out["said"]["kind"], out["said"]["text"]), ("partial", partial["reason"]))

    def test_a_folder_that_reads_draws_its_days(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "traces-1.json").write_bytes(b"x" * 2048)
            out = self.run_page(self.collected({"lab.raw": tmp}), "R.chart = ELS.chart.html; R.days = ELS.days.html;")
        self.assertIn("Live folder: bytes written per day, last 1 day with files", out["chart"])
        self.assertEqual(out["days"].count("<tr>"), 1)
        self.assertIn('<td class="num">2 KB</td>', out["days"])


if __name__ == "__main__":
    unittest.main()
