"""The 3D-Printing page's two readers (pack sd:15772): the printer over PrusaLink, and the library's catalogue.

The printer tests talk to a stub on 127.0.0.1 with a synthetic key, set in the environment, so no test reaches a real
printer or a secret store. They hold what the page promises: only the named fields leave the module, a refused key is
a named state whose reason never holds the key, and a redirect is not followed.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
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

_spec = importlib.util.spec_from_file_location("print_page_under_test", ROOT / "print" / "pages" / "print.py")
page = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(page)

KEY = "synthetic-key-0000"
READ = SimpleNamespace(connection=None, now="2026-01-01T00:00:00+00:00")
ANSWERS = {
    "/api/v1/status": {"printer": {"state": "PRINTING", "temp_nozzle": 229.6, "target_nozzle": 230.0, "serial": "not-kept"},
                       "storage": {"name": "usb"}},
    "/api/v1/job": {"id": 7, "state": "PRINTING", "progress": 37, "time_remaining": 5460, "time_printing": 3240,
                    "file": {"display_name": "bracket.bgcode", "path": "/usb", "refs": {"download": "/usb/x"}}},
    "/api/v1/info": {"nozzle_diameter": 0.4, "mmu": False, "serial": "not-kept", "hostname": "not-kept"},
}


class Stub(BaseHTTPRequestHandler):
    mode = "ok"
    seen: list[str] = []

    def do_GET(self):
        type(self).seen.append(self.path)
        if type(self).mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://198.51.100.7/elsewhere")
            self.end_headers()
            return
        if type(self).mode == "refuse" or self.headers.get("X-Api-Key") != KEY:
            self.send_response(401)
            self.end_headers()
            return
        body = json.dumps(ANSWERS[self.path]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


MARKUP_JS = (Path(v2.__file__).resolve().parent / "static" / "markup.js").read_text(encoding="utf-8")
PRINT_JS = (ROOT / "print" / "pages" / "static" / "print.js").read_text(encoding="utf-8")


def drawn(doc) -> dict:
    """print.js under JavaScriptCore, against the stand-in page and shell the core's page tests use: the Overview view
    drawn from `doc`, and the delay of each refresh the script set (the stand-in's own timer would run it at once)."""
    script = (STAND_IN + "\nvar TIMERS = []; setTimeout = (f, ms) => { TIMERS.push(ms); return 1; }; var clearTimeout = () => {};\n"
              + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL
              + "\nwindow.shell.row = () => null; window.shell.setContext = () => {}; window.shell.view.current = () => 'printer';\n"
              + READ_SHELL + f"\nANSWER = path => [200, {json.dumps(doc)}];\n" + PRINT_JS
              + "\nvar R = {};\n(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\n"
              + "document.dispatchEvent(new CustomEvent('shell:view', { detail: { id: 'printer' } }));\nawait flush();\n"
              + "R.printer = document.getElementById('printer').html; R.timers = TIMERS;\n"
              + "} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
              + "function run() { OUT.R = R; OUT.toasts = []; return JSON.stringify(OUT); }\n")
    result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["error"] is None, out["error"]
    return out["R"]


class PrinterCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def read(self, mode="ok", settings=None, environ=None):
        Stub.mode, Stub.seen = mode, []
        held = {"print.printer": self.base} if settings is None else settings
        with mock.patch.object(page.writes, "read_settings", return_value=held), \
                mock.patch.dict(os.environ, {"PRUSALINK_API_KEY": KEY} if environ is None else environ, clear=False):
            if environ == {}:
                os.environ.pop("PRUSALINK_API_KEY", None)
            return page._printer(READ)

    def test_a_printing_job_is_read_with_only_the_named_fields(self):
        doc = self.read()
        self.assertEqual(doc["state"], "read", doc["reason"])
        self.assertEqual(doc["printer"], {"state": "PRINTING", "temp_nozzle": 229.6, "target_nozzle": 230.0})
        self.assertEqual(doc["job"], {"id": 7, "state": "PRINTING", "progress": 37, "time_remaining": 5460, "time_printing": 3240})
        self.assertEqual((doc["file"], doc["info"]), ("bracket.bgcode", {"nozzle_diameter": 0.4, "mmu": False}))
        self.assertNotIn("not-kept", json.dumps(doc))

    def test_a_secret_that_holds_no_key_is_named_and_read_again_once_it_holds_one(self):
        """Review of sd:15830: an empty secret was kept until a restart, with "" as the state's reason."""
        page._HELD.clear()
        settings = {"print.printer": self.base, "print.key_secret": "printer-key"}
        with mock.patch("sd_db.config.secret", side_effect=["", KEY]) as secret:
            doc = self.read(settings=settings, environ={})
            self.assertEqual((doc["state"], doc["reason"]),
                             ("nokey", "The key was not read: the secret that print.key_secret names holds no value."))
            self.assertEqual((page._HELD, Stub.seen), ({}, []), "an empty value is not kept, and the printer is not asked")
            self.assertEqual(self.read(settings=settings, environ={})["state"], "read", "the stored key is read on the next load")
            self.assertEqual(self.read(settings=settings, environ={})["state"], "read")
        self.assertEqual((secret.call_count, page._HELD), (2, {"printer-key": KEY}), "a key that was read is kept")
        self.assertEqual(secret.call_args.args[:2], ("printer-key", "PRUSALINK_API_KEY"))
        page._HELD.clear()

    def test_a_refused_key_is_a_named_state_that_never_holds_the_key(self):
        page._HELD["stale"] = "x"
        doc = self.read("refuse")
        self.assertEqual(doc["state"], "refused")
        self.assertIn("HTTP 401", doc["reason"])
        self.assertNotIn(KEY, json.dumps(doc))
        self.assertEqual(page._HELD, {}, "a refused key is dropped, so a replaced one is read again")
        self.assertEqual(Stub.seen, ["/api/v1/status"], "nothing more is asked of a printer that refused")

    def test_a_redirect_is_not_followed(self):
        doc = self.read("redirect")
        self.assertEqual(doc["state"], "down")
        self.assertIn("HTTP 302", doc["reason"])
        self.assertEqual(Stub.seen, ["/api/v1/status"])

    def test_no_address_and_no_key_are_states_that_ask_nothing(self):
        for settings, environ, state in (({}, None, "unset"), ({"print.printer": "ftp://printer.example.test"}, None, "unset"),
                                         ({"print.printer": self.base}, {}, "nokey")):
            with self.subTest(state=state, settings=settings):
                doc = self.read(settings=settings, environ=environ)
                self.assertEqual(doc["state"], state)
                self.assertTrue(doc["reason"])
                self.assertEqual(Stub.seen, [])

    def test_a_printer_that_is_off_is_down_with_its_address(self):
        with socket.socket() as closed:  # a port nothing listens on: bound, read, then closed
            closed.bind(("127.0.0.1", 0))
            off = f"http://127.0.0.1:{closed.getsockname()[1]}"
        doc = self.read(settings={"print.printer": off})
        self.assertEqual(doc["state"], "down")
        self.assertIn(off, doc["reason"])

    def read_but(self, path, failure):
        """A read in which one address fails: an exception is raised, a number is the HTTP code it answers."""
        real = page._ask

        def ask(base, asked, key):
            if asked != path:
                return real(base, asked, key)
            if isinstance(failure, int):
                return failure, None
            raise failure

        with mock.patch.object(page, "_ask", ask):
            return self.read()

    def test_a_side_read_that_fails_keeps_the_status_and_names_its_address(self):
        for path, part in (("/api/v1/info", "info"), ("/api/v1/job", "job")):
            for failure, said in ((TimeoutError("timed out"), "TimeoutError"), (500, "HTTP 500")):
                with self.subTest(path=path, failure=said):
                    doc = self.read_but(path, failure)
                    self.assertEqual(doc["state"], "read", doc["reason"])
                    self.assertEqual(doc["printer"], {"state": "PRINTING", "temp_nozzle": 229.6, "target_nozzle": 230.0})
                    self.assertEqual(doc["reason"], f"Not read from the printer: {path} ({said}).")
                    self.assertEqual((doc[part], doc["unread"]), ({}, [part]), "empty, and said to be not read")
                    other = "job" if part == "info" else "info"
                    self.assertTrue(doc[other], f"the {other} read answered and is kept")
                    self.assertNotIn(KEY, json.dumps(doc))

    def test_both_side_reads_failing_names_both_and_a_printer_with_no_job_names_none(self):
        with mock.patch.object(page, "_ask", lambda base, asked, key: (200, ANSWERS[asked]) if asked.endswith("status") else (503, None)):
            doc = self.read()
        self.assertEqual((doc["state"], doc["reason"]), ("read", "Not read from the printer: /api/v1/job (HTTP 503), /api/v1/info (HTTP 503)."))
        self.assertEqual(doc["unread"], ["job", "info"])
        doc = self.read_but("/api/v1/job", 204)  # PrusaLink's answer while nothing prints
        self.assertEqual((doc["state"], doc["reason"], doc["job"], doc["unread"]), ("read", "", {}, []), "no job is an answer")
        self.assertEqual(self.read()["unread"], [])

    def test_a_side_read_that_answers_another_shape_is_unread_and_never_no_job(self):
        """The branch review: HTTP 200 with `[]` for the job and the info read as `job: {}`, `unread: []`, so the page
        said "No job on the printer." under PRINTING and stopped refreshing."""
        real = page._ask
        for body in ([], "busy", None, 7):
            with self.subTest(body=body), mock.patch.object(
                    page, "_ask", lambda base, asked, key, body=body: real(base, asked, key) if asked.endswith("status") else (200, body)):
                doc = self.read()
                self.assertEqual((doc["state"], doc["printer"]["state"], doc["job"], doc["info"], doc["unread"]),
                                 ("read", "PRINTING", {}, {}, ["job", "info"]))
                self.assertEqual(doc["reason"], "Not read from the printer: /api/v1/job (its answer is no object), "
                                                "/api/v1/info (its answer is no object).")
        out = drawn(doc)
        self.assertNotIn("No job on the printer.", out["printer"])
        self.assertIn("<dt>Progress</dt><dd>Not read</dd>", out["printer"])
        self.assertEqual(out["timers"], [30000], "a printer that prints is read again")

    def test_a_status_read_that_fails_is_still_down(self):
        doc = self.read_but("/api/v1/status", TimeoutError("timed out"))
        self.assertEqual((doc["state"], doc["printer"], doc["job"], doc["info"], doc["unread"]), ("down", {}, {}, {}, []))
        self.assertIn("TimeoutError", doc["reason"])

    def test_the_page_draws_a_side_read_that_failed_and_keeps_refreshing(self):
        for path in ("/api/v1/info", "/api/v1/job"):
            with self.subTest(path=path):
                out = drawn(self.read_but(path, TimeoutError("timed out")))
                self.assertIn("<b>Printing</b>", out["printer"])
                self.assertIn(f'<p class="why">Not read from the printer: {path} (TimeoutError).</p>', out["printer"])
                self.assertEqual(out["timers"], [30000], "a printing printer is read again in 30 s")
                self.assertEqual(out["printer"].count(path), 1, "the failed read is named once")
                self.assertNotIn("No job on the printer", out["printer"], "a job that was not read is not a printer with none")
                if path.endswith("info"):
                    self.assertNotIn("MMU", out["printer"], "an info that was not read says nothing of the printer's parts")
                    self.assertNotIn("Nozzle size", out["printer"])

    def test_the_page_stops_refreshing_when_nothing_prints_or_the_printer_is_down(self):
        idle = drawn({**self.read_but("/api/v1/job", 204), "printer": {"state": "IDLE"}})
        self.assertEqual(idle["timers"], [])
        self.assertIn('<p class="why">No job on the printer.</p>', idle["printer"], "the job read answered: there is none")
        self.assertIn("No job on the printer.", drawn(self.read_but("/api/v1/job", 204))["printer"], "so says a busy printer with none")
        down = drawn(self.read_but("/api/v1/status", TimeoutError("timed out")))
        self.assertEqual(down["timers"], [])
        self.assertIn("Not reachable", down["printer"])
        whole = drawn(self.read())
        self.assertEqual(whole["timers"], [30000])
        self.assertNotIn('<p class="why">', whole["printer"])


def answered(says="PRINTING", progress=62, **over) -> dict:
    """A read the printer answered, with a job at `progress` percent (None: the job read answered that there is none)."""
    job = {} if progress is None else {"id": 7, "state": says, "progress": progress, "time_remaining": 2940, "time_printing": 4860}
    return {"read": READ.now, "state": "read", "reason": "", "base": "http://printer.example.test", "job": job,
            "printer": {"state": says, "temp_nozzle": 215, "target_nozzle": 215, "temp_bed": 60, "target_bed": 60},
            "file": "widget-bracket.gcode" if job else "", "info": {"nozzle_diameter": 0.4, "mmu": False}, "unread": [], **over}


TRACK = '<circle class="trk" cx="64" cy="64" r="56"/>'
DISC = ('<defs><pattern id="pring-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<line x1="0" y1="0" x2="0" y2="6"/></pattern></defs><circle class="disc" cx="64" cy="64" r="60"/>')


class TheRing(unittest.TestCase):
    """The printer card's ring (pack visuals design, slice 6a): each state keeps its word and gains a shape. The data is
    invented and no printer is asked: print.js draws a document under JavaScriptCore."""

    def ring(self, doc):
        card = drawn(doc)["printer"]
        return re.search(r'<svg class="pring".*?</svg>', card, re.S).group(0), card

    def test_a_printing_job_is_a_solid_arc_with_the_percent_inside(self):
        for state, word in (("PRINTING", "Printing"), ("BUSY", "Busy")):
            with self.subTest(state=state):
                ring, card = self.ring(answered(state))
                self.assertIn(f'<svg class="pring" width="128" height="128" viewBox="0 0 128 128" role="img" aria-label="{word}, 62% printed">', ring)
                self.assertIn(TRACK + '<circle class="arc" cx="64" cy="64" r="56" pathLength="100" stroke-dasharray="62 100" transform="rotate(-90 64 64)"/>', ring)
                self.assertIn('<text class="pct" x="64" y="72" text-anchor="middle">62%</text>', ring)
                self.assertNotIn('class="bar"', card, "the ring replaces the bar")
                self.assertIn("<dt>Progress</dt><dd>62%</dd>", card, "the list holds the fact the ring holds")
                self.assertIn(f"<b>{word}</b>", card)

    def test_each_state_keeps_its_word_and_gains_its_shape(self):
        ring, _ = self.ring(answered("PAUSED"))
        dashes = re.search(r'<circle class="arc paused" cx="64" cy="64" r="56" pathLength="100" stroke-dasharray="([\d. ]+)" transform="rotate\(-90 64 64\)"/>', ring)
        lengths = [float(n) for n in dashes.group(1).split()]
        self.assertEqual((lengths[:2], round(sum(lengths), 1), round(sum(lengths[:-2]), 1)), ([2.2, 1.6], 100.0, 60.8),
                         "a dashed arc as long as the percent, and one turn in all")
        self.assertIn('aria-label="Paused, 62% printed"', ring)
        self.assertIn('<circle class="arc paused"', self.ring(answered("STOPPED"))[0])
        ring, card = self.ring(answered("ATTENTION"))
        self.assertIn('<circle class="arc attn" cx="64" cy="64" r="56" pathLength="100" stroke-dasharray="62 100"', ring)
        self.assertIn('<path class="gly-c" d="M64 28L74 45L54 45Z"/>', ring)
        self.assertIn('<text class="pct" x="64" y="80" text-anchor="middle">62%</text>', ring, "the percent sits under the triangle")
        ring, card = self.ring(answered("ERROR"))
        self.assertEqual(ring.count("<circle"), 1)
        self.assertIn('<circle class="seg" cx="64" cy="64" r="56"/><rect class="gly-w" x="53" y="53" width="22" height="22"/>', ring)
        self.assertNotIn("<text", ring)
        self.assertIn("<b>Error</b>", card)
        self.assertIn("<dt>Progress</dt><dd>62%</dd>", card, "the percent a broken ring does not draw stays in the list")
        ring, _ = self.ring(answered("FINISHED", 100))
        self.assertIn(TRACK + '<circle class="arc" cx="64" cy="64" r="56"/><circle class="gly-ok" cx="64" cy="64" r="9"/>', ring)
        self.assertIn('aria-label="Finished, 100% printed"', ring)
        for state, word in (("IDLE", "Idle"), ("READY", "Ready")):
            with self.subTest(state=state):
                ring, card = self.ring(answered(state, None))
                self.assertEqual(re.sub(r"^<svg[^>]*>|</svg>$", "", ring), TRACK, "an empty ring")
                self.assertIn(f'aria-label="{word}"', ring)
                self.assertIn('<p class="why">No job on the printer.</p>', card)

    def test_a_printer_that_is_down_draws_offline(self):
        reason = "The printer does not answer at http://printer.example.test (TimeoutError)."
        ring, card = self.ring(answered("", None, state="down", printer={}, info={}, reason=reason))
        self.assertEqual(ring, f'<svg class="pring" width="128" height="128" viewBox="0 0 128 128" role="img" aria-label="Not reachable">{DISC}</svg>')
        self.assertIn("<b>Not reachable</b>", card)
        self.assertIn(f'<p class="why">{reason}</p>', card)
        for gone in ("Idle", "No job on the printer", 'class="trk"', "<dt>Nozzle</dt>"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, card, "a printer that was not read is not an idle one")
        for state, word in (("unset", "No printer set"), ("nokey", "No key"), ("refused", "Key refused")):
            with self.subTest(state=state):
                ring, card = self.ring(answered("", None, state=state, printer={}, info={}, reason="why"))
                self.assertIn(f'aria-label="{word}">{DISC}</svg>', ring)
        # A state this page has no word's shape for is not drawn as an idle ring either.
        ring, card = self.ring(answered("CALIBRATING", None))
        self.assertIn(f'aria-label="Calibrating">{DISC}</svg>', ring)

    def test_a_job_not_read_is_not_no_job(self):
        reason = "Not read from the printer: /api/v1/job (TimeoutError)."
        out = drawn(answered("PRINTING", None, unread=["job"], reason=reason))
        ring = re.search(r'<svg class="pring".*?</svg>', out["printer"], re.S).group(0)
        self.assertIn('aria-label="Printing, progress not read"', ring)
        self.assertIn('progress not read"><circle class="trk unread" cx="64" cy="64" r="56"/></svg>', ring, "a ticked track: not the empty ring of an idle printer")
        self.assertNotIn("<text", ring, "no percent")
        self.assertNotIn('class="arc', ring)
        self.assertIn("<dt>Progress</dt><dd>Not read</dd>", out["printer"])
        self.assertNotIn("No job on the printer", out["printer"])
        self.assertIn(f'<p class="why">{reason}</p>', out["printer"])
        self.assertEqual(out["timers"], [30000], "it is read again, as before")

    def test_a_card_holds_no_camera_line_and_no_empty_box(self):
        """The page reads no camera picture (slice 6b is not built): a line saying so would be the same on every card."""
        for doc in (answered(), answered("IDLE", None)):
            card = drawn(doc)["printer"]
            for gone in ("amera", "<img", "<figure", 'class="cam"', 'class="slot"', 'class="note"'):
                with self.subTest(gone=gone):
                    self.assertNotIn(gone, card)

    def test_the_ring_is_still_tokened_and_stacks_on_a_narrow_page(self):
        css = (ROOT / "print" / "pages" / "static" / "print.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"transition|animation|@keyframes", "the ring does not move: nothing to reduce")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(|oklch\(", "every colour is a token")
        self.assertNotIn(".bar", css)
        self.assertIn("@media (max-width: 40rem)", css, "under 640 px the ring stacks above its list")
        self.assertIn("@media (forced-colors: active)", css)


CATALOGUE = """# Model Catalogue

Last updated: 2026-01-02

## Christmas

| Model | Path | Formats | Notes |
|---|---|---|---|
| Bell | `Christmas/Bell/` | 4 stl, 3 3mf | |
| Tree (multi-part) | `Christmas/Tree/` | ~10 stl | Parts in `files/` |

## Tools

| Model | Path | Formats |
|---|---|---|
| Clamp | `Tools/Clamp/` | 1 stl |

## Maintenance

Run the audit after a change.
"""


class CatalogueCase(unittest.TestCase):
    def models(self, folder):
        with mock.patch.object(page.writes, "read_settings", return_value={"print.library": folder} if folder else {}):
            return page._models(READ)

    def test_each_table_row_is_a_model_under_its_category(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "CATALOGUE.md").write_text(CATALOGUE)
            doc = self.models(folder)
        self.assertEqual((doc["state"], doc["updated"], doc["categories"]), ("read", "2026-01-02", ["Christmas", "Tools"]))
        self.assertEqual([(r["category"], r["name"], r["path"], r["formats"], r["notes"]) for r in doc["rows"]],
                         [("Christmas", "Bell", "Christmas/Bell/", "4 stl, 3 3mf", ""),
                          ("Christmas", "Tree (multi-part)", "Christmas/Tree/", "~10 stl", "Parts in files/"),
                          ("Tools", "Clamp", "Tools/Clamp/", "1 stl", "")])

    def test_no_library_and_no_catalogue_say_why(self):
        self.assertEqual(self.models("")["state"], "unknown")
        with tempfile.TemporaryDirectory() as folder:
            doc = self.models(folder)
        self.assertEqual((doc["state"], doc["rows"]), ("unknown", []))
        self.assertIn("CATALOGUE.md", doc["reason"])
        self.assertNotIn(folder, doc["reason"], "the reason names the file, not where the library sits")


class SliceCase(unittest.TestCase):
    """Open in PrusaSlicer, the Run action `print.slice`: only a model the catalogue lists, only files inside the
    library, its 3MF projects before its meshes, and never more than `MAX_FILES` at once. A refusal runs nothing."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "library"
        self.outside = Path(tmp.name).resolve() / "outside"
        for folder in ("Christmas/Bell", "Christmas/Tree/files", "Tools/Clamp", "Tools/Archive"):
            (self.root / folder).mkdir(parents=True)
        self.outside.mkdir()
        for name in ("Christmas/Bell/bell.stl", "Christmas/Bell/bell.3mf", "Christmas/Bell/._bell.3mf", "Christmas/Tree/files/a.STL",
                     "Christmas/Tree/files/b.stl", "Christmas/Tree/readme.txt", "Tools/Archive/all.zip"):
            (self.root / name).write_text("x")
        (self.outside / "secret.stl").write_text("x")
        (self.root / "Tools/Clamp/linked.stl").symlink_to(self.outside / "secret.stl")
        rows = "".join(f"| {name} | `{path}` | 1 stl | |\n" for name, path in (
            ("Bell", "Christmas/Bell/"), ("Tree", "Christmas/Tree/"), ("Clamp", "Tools/Clamp/"), ("Archive", "Tools/Archive/"),
            ("Away", "../outside/"), ("Gone", "Tools/Gone/")))
        (self.root / "CATALOGUE.md").write_text("## All\n\n| Model | Path | Formats | Notes |\n|---|---|---|---|\n" + rows)

    def step(self, model, **more):
        with mock.patch.object(page.writes, "read_settings", return_value={"print.library": str(self.root)}):
            return page._slice(None, {"action": "print.slice", "model": model, **more}, None)

    def test_a_models_projects_open_before_its_meshes_and_a_mesh_folder_opens_whole(self):
        bell = self.step("Christmas/Bell/")
        self.assertEqual(bell.argv, ("/usr/bin/open", "-a", "PrusaSlicer", str(self.root / "Christmas/Bell/bell.3mf")))
        self.assertIn("open -a PrusaSlicer", bell.line)
        tree = self.step("Christmas/Tree/")
        self.assertEqual(tree.argv[3:], (str(self.root / "Christmas/Tree/files/a.STL"), str(self.root / "Christmas/Tree/files/b.stl")))

    def test_the_shown_command_is_the_one_a_shell_reads_as_the_argv(self):
        """Review of sd:15830: the line put each path between apostrophes, so a name with one broke the command a
        person copies. It is the argv, quoted as a shell reads it, with each path from the library's folder."""
        import shlex

        (self.root / "Tools/O'Brien clamp").mkdir()
        (self.root / "Tools/O'Brien clamp/part.stl").write_text("x")
        with (self.root / "CATALOGUE.md").open("a") as catalogue:
            catalogue.write("| Clamp two | `Tools/O'Brien clamp/` | 1 stl | |\n")
        step = self.step("Tools/O'Brien clamp/")
        self.assertEqual(shlex.split(step.line), ["open", "-a", "PrusaSlicer", "Tools/O'Brien clamp/part.stl"])
        self.assertEqual((step.argv[3:], step.cwd), ((str(self.root / "Tools/O'Brien clamp/part.stl"),), str(self.root)))
        self.assertEqual(self.step("Christmas/Bell/").line, "open -a PrusaSlicer Christmas/Bell/bell.3mf")

    def test_a_long_catalogue_path_opens_its_own_model_and_no_other(self):
        """sd:15838: a path was cut at 300 characters, and the cut one can name another model's folder."""
        other = f"{'x' * 200}/{'y' * 99}"
        long = f"{other}-tall"
        self.assertEqual(len(other), 300)
        for folder in (other, long):
            (self.root / folder).mkdir(parents=True)
            (self.root / folder / "part.stl").write_text("x")
        with (self.root / "CATALOGUE.md").open("a") as catalogue:
            catalogue.write(f"| Tall | `{long}` | 1 stl | |\n")
        with mock.patch.object(page.writes, "read_settings", return_value={"print.library": str(self.root)}):
            model = page._models(READ)["rows"][-1]["path"]
        self.assertEqual(self.step(model).argv[3:], (str(self.root / long / "part.stl"),))

    def test_a_refusal_names_why_and_runs_nothing(self):
        for model, why in (("Tools/Archive/", "no file PrusaSlicer loads"), ("Tools/Clamp/", "no file PrusaSlicer loads"),
                           ("../outside/", "outside the library"), ("Tools/Gone/", "is not in the library"),
                           ("Christmas/Bell", "not a model the catalogue lists"), ("/etc/", "not a model the catalogue lists"),
                           (7, "Expected {model}")):
            with self.subTest(model=model), self.assertRaisesRegex(ValueError, why):
                self.step(model)
        with self.assertRaisesRegex(ValueError, "Expected {model}"):
            self.step("Christmas/Bell/", extra="x")

    def test_more_files_than_the_bound_are_not_opened_at_once(self):
        for n in range(page.MAX_FILES + 1):
            (self.root / "Christmas/Tree/files" / f"part{n}.stl").write_text("x")
        with self.assertRaisesRegex(ValueError, f"more than {page.MAX_FILES}"):
            self.step("Christmas/Tree/")


if __name__ == "__main__":
    unittest.main()
