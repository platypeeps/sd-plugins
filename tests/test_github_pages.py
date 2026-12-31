"""The GitHub plugin's pages (pack sd:15772, sd:15784): GitHub, Repos under it, and Checkouts under the core's Machines
(pack sd:15977).

Checkouts and Repos were views of core pages. Each is now a page of this
plugin that the core's own script draws: the plugin's document holds the view's panel, the core's document does not,
and the script lists a view only where its panel is. These tests hold that split from the plugin's side, so a core
page that grows a frame element, or takes a panel back, fails here and not on the operator's screen.

The GitHub page itself left the core with its tests (pack sd:15772): `TheGitHubDocument` holds what they held, the
registration, the panels the core's github.js names, each head's Sync line, and `Served` the page on the core's server.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from html.parser import HTMLParser
from unittest import mock

from tests.test_pages import PACK, ROOT  # first: it puts the core on the path

if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402
from test_workflow_actions import BrowserSession  # type: ignore[import-not-found]  # noqa: E402

PAGES = ROOT / "github" / "pages"
CORE = PACK / "dashboard" / "sd_dashboard" / "v2"
#: Machines is the pack's built-in plugin (pack sd:16361).
MACHINES = PACK / "plugins" / "machines" / "pages" / "machines.html"
#: Each sub-page: its route, the plugin's document, the core document it came from, its one panel, the core script.
SUBS = {"Checkouts": ("/github/checkouts", "checkouts.html", MACHINES, "view-checkouts", "health.js"),
        "Repos": ("/github/repos", "repos.html", MACHINES, "view-repos", "management.js")}
#: The entry each is listed under in the rail: this machine's worktrees and branches are about the machine (operator
#: 2026-12-26), whichever plugin feeds them.
UNDER = {"Checkouts": "Machines", "Repos": "GitHub"}
#: What the core's Machines loads for its other views alone.
OTHERS = {"Checkouts": {"management.js"}, "Repos": {"health.js", "snooze.js", "report-details.js"}}


class Ids(HTMLParser):
    """A document's element ids, split into the page frame's and the ones inside a `view-…` panel."""

    def __init__(self, text: str):
        super().__init__()
        self.frame: set[str] = set()
        self.panels: dict[str, set[str]] = {}
        self._open: tuple[str, str, int] | None = None  # the panel's id, its tag, how many of that tag are open
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        ident = dict(attrs).get("id")
        if self._open is None and ident and ident.startswith("view-"):
            self._open = (ident, tag, 1)
            self.panels[ident] = set()
            return
        if self._open is not None:
            panel, name, depth = self._open
            if tag == name:
                self._open = (panel, name, depth + 1)
            if ident:
                self.panels[panel].add(ident)
        elif ident:
            self.frame.add(ident)

    def handle_endtag(self, tag):
        if self._open is not None and tag == self._open[1]:
            panel, name, depth = self._open
            self._open = (panel, name, depth - 1) if depth > 1 else None


def ids(path) -> Ids:
    return Ids(path.read_text(encoding="utf-8"))


def scripts(path) -> list[str]:
    return re.findall(r'<script src="/ui/([^"]+)"', path.read_text(encoding="utf-8"))


OURS = {"/github", *(route for route, *_ in SUBS.values())}
#: `sd plugin list --json`'s entry for the GitHub plugin.
ENTRY = {"prefix": "github", "root": str(ROOT / "github"), "readable": True, "pages": str(PAGES)}


def core_without_ours():
    return tuple(page for page in v2.CORE if not OURS & set(page.routes))


class TheGitHubPages(unittest.TestCase):
    def loaded(self):
        pages, _, _, _, skipped = plugins.load([ENTRY], core_without_ours(), v2.TYPES, dict(v2.ASSETS))
        self.assertEqual(skipped, [])
        return {page.section: page for page in pages if page.routes[0] in OURS}

    def test_the_plugin_serves_github_and_its_two_sub_pages(self):
        pages = self.loaded()
        self.assertEqual(sorted(pages), ["Checkouts", "GitHub", "Repos"])
        self.assertEqual(pages["GitHub"].routes, ("/github",))
        self.assertEqual(pages["GitHub"].area.group, "Work")

    def test_each_sub_page_sits_under_its_entry_at_its_own_address(self):
        pages = self.loaded()
        for section, (route, *_rest) in SUBS.items():
            with self.subTest(page=section):
                self.assertEqual(pages[section].routes, (route,))
                self.assertEqual(pages[section].area.under, UNDER[section])

    def test_each_document_names_its_own_rail_entry(self):
        """The shell finds a page's rail entry by `data-page`; a copied document that kept the core page's name
        would light Machines instead."""
        for section, (_, html, *_rest) in {"GitHub": ("/github", "github.html"), **SUBS}.items():
            with self.subTest(page=section):
                self.assertIn(f'<body data-page="{section}"', (PAGES / html).read_text(encoding="utf-8"))

    def test_each_sub_page_holds_its_one_panel_and_the_core_page_holds_it_no_more(self):
        for section, (_, html, core, panel, _script) in SUBS.items():
            with self.subTest(page=section):
                self.assertEqual(sorted(ids(PAGES / html).panels), [panel], "one view, so the rail lists no views")
                self.assertNotIn(panel, ids(core).panels, f"{core.name} still draws {panel}: the view has two homes")

    def test_each_sub_page_keeps_the_frame_the_core_script_draws_into(self):
        """The core script writes the subhead, the annunciator, the toolbar and the details pane by id. A frame id
        the core page has and the plugin's copy lacks is a script error on the plugin's page alone."""
        for section, (_, html, core, _panel, script) in SUBS.items():
            with self.subTest(page=section):
                read = {name for name in ids(core).frame if f"'{name}'" in static(script)}
                #: health.js takes #annunciator where a page has no second strip.
                self.assertLessEqual(read - {"annunciator-health"}, ids(PAGES / html).frame)
                self.assertIn("annunciator", read)

    def test_each_sub_page_loads_the_core_script_before_the_shell(self):
        """The page script sets `PAGE_VIEWS` before shell.js reads it, as on the core page."""
        for section, (_, html, core, _panel, script) in SUBS.items():
            with self.subTest(page=section):
                mine, theirs = scripts(PAGES / html), scripts(core)
                self.assertIn(script, mine)
                self.assertLess(mine.index(script), mine.index("shell.js"))
                self.assertEqual(mine, [name for name in theirs if name not in OTHERS[section]], "the core page's scripts and order, less the other views'")


GITHUB_HTML = (PAGES / "github.html").read_text(encoding="utf-8")
#: The page's views, as the core's github.js declares them for the rail: `(id, label)`, and the one that opens first.
DECLARED = re.search(r"window\.PAGE_VIEWS = (\[.*?\]);", (CORE / "static" / "github.js").read_text(encoding="utf-8"), re.S)
VIEWS = re.findall(r"\{ id: '([a-z-]+)', label: '([^']+)'(, first: true)? \}", DECLARED.group(1)) if DECLARED else []


#: The core scripts every page loads for the shell itself, which are no page's own.
SHELL_SCRIPTS = ("theme.js", "markup.js", "icons.js", "sections.js", "shell.js", "annunciator-strip.js")


def static(name: str) -> str:
    """A script of the core's static folder: the GitHub scripts stay in the core and keep their tests there."""
    return (CORE / "static" / name).read_text(encoding="utf-8")


def panel(view: str) -> str:
    """One `view-<id>` panel of github.html: from its opening tag to the next panel, or the end of `<main>`."""
    found = re.search(rf'<(?:div|section)[^>]*\bid="view-{view}"[^>]*>.*?(?=<(?:div|section)[^>]*\bid="view-|</main>)', GITHUB_HTML, re.S)
    return found.group(0) if found else ""


class TheGitHubDocument(unittest.TestCase):
    """github.html, the page's document since the page left the core (pack sd:15772)."""

    def test_the_page_registers_its_section_its_place_in_the_rail_and_its_badge(self):
        pages, _, _, _, skipped = plugins.load([ENTRY], core_without_ours(), v2.TYPES, dict(v2.ASSETS))
        self.assertEqual(skipped, [])
        (page,) = [page for page in pages if page.routes == ("/github",)]
        self.assertEqual((page.section, page.html.endswith("github/pages/github.html"), page.item), ("GitHub", True, "sd:15772"))
        self.assertEqual((page.area.group, page.area.icon, page.area.key, page.area.under, page.area.realm),
                         ("Work", "git-branch", "b", "", ""))
        # The badge is the contributions that want the operator, read from the database alone after each rail request.
        self.assertEqual(([api.path for api in page.api], page.count, page.live), (["/api/github/attention"], "/api/github/attention", True))
        self.assertIn("<title>GitHub · system</title>", GITHUB_HTML)
        self.assertEqual(re.findall(r"<h1>([^<]+)</h1>", GITHUB_HTML), ["GitHub"])

    def test_the_document_holds_one_panel_for_each_view_the_script_declares(self):
        """The shell lists a view only where the document holds its `view-<id>` panel, and shows the others hidden: a
        view with no panel is a rail entry that opens nothing, and a panel with no view can never be reached."""
        self.assertEqual(sorted(VIEWS), [("dependabot", "Dependabot", ""), ("open", "Contributions", ""), ("protection", "Protection", ""),
                                         ("pulls", "Pull requests", ", first: true"), ("tracked", "Tracked", "")])
        panels = re.findall(r'<(?:div|section)[^>]*\bid="view-([a-z-]+)"([^>]*)>', GITHUB_HTML)
        # Pull requests leads the document and is the one panel drawn before the shell picks a view.
        self.assertEqual([view for view, _ in panels], ["pulls", "open", "dependabot", "tracked", "protection"])
        self.assertEqual({view for view, _ in panels}, {view for view, _, _ in VIEWS})
        self.assertEqual([view for view, rest in panels if not re.search(r"\bhidden\b", rest)], ["pulls"])
        self.assertEqual([view for view, _, first in VIEWS if first], ["pulls"])
        for view, label in (("pulls", "Pull requests"), ("dependabot", "Dependabot"), ("tracked", "Tracked"), ("protection", "Protection")):
            with self.subTest(view=view):
                self.assertIn(f'<div id="view-{view}" aria-label="{label}"', GITHUB_HTML)
        for there in ('id="github-sections"', '<tbody id="dependabot">', '<tbody id="tracked">', 'id="protection"', 'id="security"',
                      'id="protection-snoozed"', 'id="details"'):
            with self.subTest(there=there):
                self.assertIn(there, GITHUB_HTML)
        # Your issues and Issue Intake are the core's Tickets plugin's page: no panel, table or script of theirs here.
        for gone in ('<tbody id="issues">', '<tbody id="intake">', "/ui/issues.js", 'id="view-issues"', 'id="view-intake"', 'id="issues-sync"'):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, GITHUB_HTML)

    def test_the_contributions_part_is_the_open_view_with_its_own_head(self):
        """sd:15772: the Contributions page is this page's Contributions view. Its lane lamps, filter row and collector
        line sit above the views, hidden until contributions.js shows them on its view; its ledger is the `open` panel."""
        head = re.search(r'<div class="contrib" id="contrib-top" hidden>(.*?)\n    </div>\n', GITHUB_HTML, re.S)
        self.assertIsNotNone(head, "the Contributions head is above the views, hidden")
        self.assertLess(GITHUB_HTML.index('id="contrib-top"'), GITHUB_HTML.index('id="view-pulls"'))
        self.assertEqual(re.findall(r'\bid="([a-z-]+)"', head.group(1)),
                         ["state-contributions", "annunciator", "open-filters", "hidden-seg", "scope", "ckind", "source"])
        self.assertIn('<annunciator-strip><ul class="annunciator" id="annunciator"></ul></annunciator-strip>', head.group(1))
        body = panel("open")
        self.assertTrue(body.startswith('<section class="contrib" id="view-open" aria-labelledby="open-h" hidden>'), body[:120])
        self.assertIn('<h2 id="open-h"><span id="open-title">Contributions</span>', body)
        self.assertRegex(body, r'</h2>\s*<p class="tally" id="tally"></p>')
        self.assertIn('<table class="ledger" aria-labelledby="open-h" data-tfilter="page" data-toolbar="toolbar">', body)
        for there in ('<thead id="rows-head"></thead>', '<tbody id="rows"></tbody>', '<p class="filtered" id="filtered" hidden></p>'):
            self.assertIn(there, body)
        # Settled is a view of Metrics (operator ruling): this page holds no panel for it.
        self.assertNotIn('id="view-settled"', GITHUB_HTML)
        mine = scripts(PAGES / "github.html")
        for name in ("github.js", "dependabot.js", "tracked.js", "protection.js", "today-github.js", "contributions.js"):
            with self.subTest(script=name):
                self.assertTrue((CORE / "static" / name).is_file(), f"the core ships no {name}")
                self.assertLess(mine.index("commands.js"), mine.index(name))
                self.assertLess(mine.index(name), mine.index("shell.js"))
        self.assertLess(mine.index("github.js"), mine.index("today-github.js"), "github.js declares the views the others read")
        for sheet in ("contributions.css", "annunciator-strip.css", "today.css", "issues.css"):
            self.assertIn(f'<link rel="stylesheet" href="/ui/{sheet}">', GITHUB_HTML)

    def test_sync_sits_alone_in_each_heads_tools_with_its_status_line_under_the_head(self):
        """pack sd:7214: the tally is the head's own item and `.tools` holds the Sync from GitHub slot alone, so the
        button stays at the head's right edge. What a sync said is a line of its own under the head, above the rows."""
        for view, tally in (("pulls", "github-tally"), ("dependabot", "dependabot-tally"), ("tracked", "tracked-tally"),
                            ("protection", "protection-tally")):
            with self.subTest(view=view):
                body = panel(view)
                self.assertRegex(body, rf'</h2>\s*<p class="tally" id="{tally}"></p>\s*<div class="tools"><span id="{view}-sync"></span></div>\s*</div>')
                self.assertEqual(body.count(f'id="{view}-sync"'), 1)
                said = f'<p class="why" id="{view}-said"></p>'
                self.assertEqual(body.count(said), 1)
                head = body.index(f'id="{view}-sync"')
                rows = min(body.index(mark) for mark in ("<table", 'id="github-sections"', 'id="protection"') if mark in body)
                self.assertLess(head, body.index(said))
                self.assertLess(body.index(said), rows, "the line a sync writes sits above the rows it changed")

    def test_each_view_has_one_filter_row_its_table_joins(self):
        """pack sd:7215: a table that names no toolbar row gets its column filter as a second row (shell.js); each
        view's table names its view's one filter row. Protection is a status matrix with no column filter."""
        # Pull requests' table is drawn into `github-sections` by the core's today-github.js, so it is read from there.
        drawn = {"pulls": re.findall(r'<table class="ledger st[^"]*"[^>]*>', static("today-github.js"))}
        for view in ("pulls", "dependabot", "tracked"):
            with self.subTest(view=view):
                body = panel(view)
                rows = re.findall(r'<div class="filters toolbar-2" id="([a-z-]+)"', body)
                self.assertEqual(len(rows), 1)
                tables = re.findall(r"<table[^>]*>", body) + drawn.get(view, [])
                self.assertTrue(tables, "the view has no table to join its filter row")
                for table in tables:
                    self.assertIn(f'data-toolbar="{rows[0]}"', table)
        self.assertNotIn("toolbar-2", panel("protection"))
        self.assertNotIn("<table", panel("protection"))

    def test_a_script_that_registers_a_shared_command_loads_after_the_shared_module(self):
        """The core's commands.js declares each shared command once (`window.commands`); a script that registers one
        reads it as it loads, so on every document of this plugin the module comes first."""
        users = {name for name in sorted(path.name for path in (CORE / "static").glob("*.js"))
                 if name != "commands.js" and re.search(r"window\.commands\b", static(name))}
        found = {}
        for html in sorted(PAGES.glob("*.html")):
            mine = [name for name in scripts(html) if "/" not in name]
            found[html.name] = [name for name in mine if name in users]
            for name in found[html.name]:
                with self.subTest(page=html.name, script=name):
                    self.assertLess(mine.index("commands.js"), mine.index(name))
        # Pull requests (today-github.js), Dependabot, the Contributions part and github.js's Sync, on the one page.
        self.assertEqual(found["github.html"], ["github.js", "dependabot.js", "today-github.js", "contributions.js"])
        self.assertEqual((found["checkouts.html"], found["repos.html"]), (["report-details.js", "health.js"], ["management.js"]))

    def test_each_document_marks_row_one_for_the_shells_one_bar_and_keeps_no_box_of_its_own(self):
        """sd:5539: one "Filter, capture or ask" bar on every page with a table. The shell draws it in the row the
        document marks `data-shift`; a page-filtered table's column filter joins that row, and the page's scripts hear
        the bar's text as `shell:filter` and keep no box, no `/` key and no Shapeshift of their own."""
        for html in sorted(PAGES.glob("*.html")):
            text = html.read_text(encoding="utf-8")
            tags = re.findall(r"<[a-z][^>]*>", text)
            with self.subTest(page=html.name):
                marked = [tag for tag in tags if re.search(r"\sdata-shift\b", tag)]
                self.assertEqual(marked, ['<div class="toolbar" id="toolbar" data-shift>'])
                self.assertEqual([tag for tag in tags if re.search(r'class="[^"]*\bshift\b', tag)], [], "a Shapeshift of the page's own")
                self.assertEqual([tag for tag in tags if re.match(r'<input[^>]*type="(search|text)"', tag)], [], "a text box beside the bar")
                for tag in tags:
                    if re.search(r'class="[^"]*\b(filters|facets)\b', tag):
                        self.assertIn("toolbar-2", tag)
                    if 'data-tfilter="page"' in tag:
                        self.assertIn('data-toolbar="toolbar"', tag)
                own = "".join(static(name) for name in scripts(html) if "/" not in name and name not in SHELL_SCRIPTS)
                if 'data-tfilter="page"' in text:
                    self.assertIn("addEventListener('shell:filter'", own)
                self.assertNotIn("getElementById('shift')", own)
                self.assertNotIn("$('q')", own)
                self.assertNotRegex(own, r"\[\s*'/'\s*,", "a / key of the page's own: the shell's bar owns /")
        self.assertIn('data-tfilter="page"', GITHUB_HTML, "the Contributions ledger is page-filtered")


class Served(BrowserSession):
    """The core's own server, with the GitHub plugin loaded through the core's plugin loader."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(v2, "CORE", core_without_ours()))
        self.addCleanup(plugins.install, [])
        plugins.install([ENTRY])
        self.assertEqual(plugins.SKIPPED, [])

    def get(self, path):
        return self.request(path, headers={"Cookie": self.cookie})

    def test_the_plugin_serves_github_and_its_sub_pages_with_their_titles(self):
        self.assertEqual({route for page in v2.CORE for route in page.routes} & OURS, set(), "the core serves none of them")
        for route, title, section in (("/github", "GitHub", "GitHub"), ("/github/checkouts", "Checkouts", "Checkouts"),
                                      ("/github/repos", "Repos", "Repos")):
            with self.subTest(route=route):
                status, _, body = self.get(route)
                self.assertEqual(status, 200, body[:300])
                self.assertIn(f"<title>{title} · system</title>", body)
                self.assertIn(f'<body data-page="{section}"', body)
        self.assertEqual(v2.SECTIONS["GitHub"], "/github")

    def test_the_page_shows_the_pull_request_read_in_its_own_view(self):
        """sd:5608, sd:5781: Pull requests is the page's first view, drawn by the core's today-github.js from
        /api/today/github. The reads stay the core's (Settings hosts them since pack sd:16363), so with the plugin
        loaded each read a script of this page makes is a route the server has, and the first one answers."""
        self.assertIn('<div id="view-pulls" aria-label="Pull requests">', GITHUB_HTML)
        self.assertLess(GITHUB_HTML.index('src="/ui/today-github.js"'), GITHUB_HTML.index('src="/ui/shell.js"'))
        self.assertIn("{ id: 'pulls', label: 'Pull requests', first: true }", static("github.js"))
        reads = {"today-github.js": "/api/today/github", "github.js": "/api/github/sync", "dependabot.js": "/api/github/dependabot",
                 "tracked.js": "/api/github/tracked", "protection.js": "/api/github/protection", "contributions.js": "/api/contributions/page"}
        served = {api.path for page in v2.registry.PAGES for api in page.api if api.read is not None}
        for script, path in reads.items():
            with self.subTest(script=script):
                self.assertIn(script, scripts(PAGES / "github.html"))
                self.assertIn(f"'{path}'", static(script))
                self.assertIn(path, served)
        status, _, body = self.get("/api/today/github")
        self.assertEqual(status, 200, body[:300])
        doc = json.loads(body)
        self.assertEqual((doc["pulls"], doc["settled"]), ([], []))

    def test_the_rail_badge_read_answers_from_the_database_alone(self):
        status, _, body = self.get("/api/github/attention")
        self.assertEqual(status, 200, body[:300])
        self.assertIn("attention", json.loads(body))
        self.assertEqual(self.get("/api/github/no-such-read")[0], 404)


if __name__ == "__main__":
    unittest.main()
