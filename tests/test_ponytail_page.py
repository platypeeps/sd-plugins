"""The Ponytail Board page (pack sd:15772), at /ponytail: the board the Ponytail coding plugin writes, a view of Today
until then. The page reads nothing of its own: it frames the pinned document of the root `ponytail`, sandboxed, and asks
only that document's time. Every address here is synthetic; no test reaches a board.

`ponytail.js` runs under JavaScriptCore (osascript) against the stand-in page and shell the core's page tests use.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from tests.test_pages import PACK, ROOT  # first: it puts the core on the path

if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))

from sd_dashboard import v2  # noqa: E402
from test_v2_tasks import SHELL, STAND_IN  # type: ignore[import-not-found]  # noqa: E402
from test_v2_today import OSASCRIPT, Refused  # type: ignore[import-not-found]  # noqa: E402

PAGES = ROOT / "ponytail" / "pages"
PONYTAIL_JS = (PAGES / "static" / "ponytail.js").read_text(encoding="utf-8")
PONYTAIL_HTML = (PAGES / "ponytail.html").read_text(encoding="utf-8")
MARKUP_JS = (Path(v2.__file__).resolve().parent / "static" / "markup.js").read_text(encoding="utf-8")
PIN = {"href": "/documents/ponytail/board.app.html", "label": "Ponytail"}
OTHER = {"href": "/documents/notes/today.html", "label": "Notes"}


class TheScript(unittest.TestCase):
    def run_page(self, pins, head="{ ok: true, status: 200, modified: 'Mon, 05 Jan 2026 10:00:00 GMT' }", body=""):
        script = (STAND_IN + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL
                  + f"\nwindow.TODAY_PINS = {json.dumps(pins)}; OUT.heads = []; var HEAD = {head};\n"
                  + "fetch = (path, how) => { OUT.heads.push([path, how.method, how.cache, how.credentials]);"
                  + " return HEAD.fail ? Promise.reject(new Error(HEAD.fail))"
                  + " : Promise.resolve({ ok: HEAD.ok, status: HEAD.status, headers: { get: n => n === 'Last-Modified' ? HEAD.modified : null } }); };\n"
                  + PONYTAIL_JS
                  + "\nvar R = {};\n(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\nawait flush();\n"
                  + "R.at = ELS.at.textContent; R.board = ELS.board.html; R.own = ELS.own ? [ELS.own.href, ELS.own.hidden] : ['', true];"
                  + " R.views = window.PAGE_VIEWS; R.again = window.PAGE_AGAIN.title;\n" + body
                  + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.toasts = []; return JSON.stringify(OUT); }\n")
        result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIsNone(out["error"])
        return out

    def test_the_pinned_board_is_framed_sandboxed_with_a_link_to_open_it_alone(self):
        out = self.run_page([OTHER, PIN])
        self.assertEqual(out["R"]["board"], '<iframe src="/documents/ponytail/board.app.html" sandbox="allow-scripts allow-downloads"'
                                            ' title="Ponytail board" referrerpolicy="no-referrer"></iframe>')
        # The frame runs the board's scripts and nothing else: no same origin, no forms, no top navigation.
        self.assertNotRegex(out["R"]["board"], r"allow-(same-origin|forms|top-navigation|popups)")
        self.assertEqual(out["R"]["own"], ["/documents/ponytail/board.app.html", False])
        self.assertEqual((out["R"]["views"], out["R"]["again"]), ([{"id": "board", "label": "Board", "key": "b"}], "Read the board again"))

    def test_the_time_is_the_documents_last_modified_asked_by_head_and_nothing_else_is_read(self):
        out = self.run_page([PIN])
        self.assertEqual(out["heads"], [["/documents/ponytail/board.app.html", "HEAD", "no-store", "same-origin"]])
        self.assertEqual(out["gets"], [])
        self.assertRegex(out["R"]["at"], r"^Written \w+ \d+.*\d\d:\d\d.*\.$")
        again = self.run_page([PIN], body="window.PAGE_AGAIN.run(); await flush(); R.reads = OUT.heads.length;")
        self.assertEqual(again["R"]["reads"], 2)

    def test_a_board_that_does_not_answer_or_carries_no_time_says_so(self):
        for head, said in (("{ ok: false, status: 404 }", "The board did not answer: 404."),
                           ("{ ok: true, status: 200, modified: null }", "When it was written is not known."),
                           ("{ ok: true, status: 200, modified: 'not a date' }", "When it was written is not known."),
                           ("{ fail: 'offline' }", "When it was written was not read: offline.")):
            with self.subTest(head=head):
                self.assertEqual(self.run_page([PIN], head)["R"]["at"], said)

    def test_with_no_pin_the_page_frames_nothing_and_names_the_two_lines_to_add(self):
        for pins in ([], [OTHER], [{"href": "/documents/ponytail-other/board.html"}]):
            with self.subTest(pins=pins):
                out = self.run_page(pins)
                self.assertEqual((out["R"]["at"], out["heads"], out["R"]["own"][1]), ("No board is served here.", [], True))
                self.assertNotIn("<iframe", out["R"]["board"])
                for line in ("<code>root|ponytail|Ponytail|~/.config/ponytail/band</code>", "<code>pin|ponytail|board.app.html|Ponytail</code>"):
                    self.assertIn(line, out["R"]["board"])


class TheDocument(unittest.TestCase):
    def test_the_document_holds_the_one_view_the_script_declares_and_passes_the_page_policy(self):
        self.assertIn("<title>Ponytail Board · system</title>", PONYTAIL_HTML)
        self.assertIn('<body data-page="Ponytail Board">', PONYTAIL_HTML)
        self.assertIn('<section id="view-board" aria-label="Board"><div class="frame" id="board"></div></section>', PONYTAIL_HTML)
        for there in ('<span id="at">', '<a id="own" target="_blank" rel="noopener noreferrer" hidden>'):
            self.assertIn(there, PONYTAIL_HTML)
        # sections.js carries the pins the script reads, so it loads first; the shell loads last.
        order = [PONYTAIL_HTML.index(f'src="/ui/{name}"') for name in ("sections.js", "ponytail/ponytail.js", "shell.js")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(Refused(PONYTAIL_HTML).found, [])


if __name__ == "__main__":
    unittest.main()
