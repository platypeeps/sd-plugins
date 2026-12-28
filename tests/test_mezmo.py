"""The Mezmo plugin's report and page (sd:14727; the Work plugin until sd:15772): the operator's Mezmo work from a
fixture shadow table, and the page's Untracked PRs view among the realm's views.

Every name here is synthetic (`operator`, `example.test`): the repository is public. The Experiments view and the
Slides import have their own files (tests/test_mezmo_experiments.py, tests/test_mezmo_slides.py).
"""

from __future__ import annotations

import importlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from tests.test_cutover import Plugged
from tests.test_pages import ROOT, core_without_ours, entries

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402
from sd_db import connect  # noqa: E402
from sd_db.migrate import initialise  # noqa: E402
from sd_db.writes import set_setting, upsert_shadow  # noqa: E402
from test_v2_tasks import MARKUP_JS  # type: ignore[import-not-found]  # noqa: E402
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]  # noqa: E402

NOW = "2026-12-18T12:00:00Z"
JIRA = "https://jira.example.test/browse"
GH = "https://github.example.test"


def report():
    plugins.load([e for e in entries() if e["prefix"] == "mezmo"], core_without_ours(), v2.TYPES, {})
    return importlib.import_module("sd_plugin_pages_mezmo.lib.work_report")


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "sd.db"
        initialise(path)
        self.db = connect(path)
        self.addCleanup(self.db.close)
        self.report = report()

    def configure(self):
        set_setting(self.db, "mezmo.github_login", "operator")
        set_setting(self.db, "mezmo.jira_account", "Operator Example")
        set_setting(self.db, "mezmo.owners", "example-org, Other-Org")
        set_setting(self.db, "mezmo.exempt_repos", "exempt-repo")

    def jira(self, key, state, **fields):
        upsert_shadow(self.db, tracker="jira", url=f"{JIRA}/{key}", repo=key.split("-")[0], kind="issue",
                      title=f"ticket {key}", state=state, status="In Progress" if state == "open" else "Done",
                      updated_at=fields.pop("updated_at", "2026-12-10T00:00:00Z"), **fields)

    def pull(self, repo, number, state, **fields):
        upsert_shadow(self.db, tracker="github", url=f"{GH}/{repo}/pull/{number}", repo=repo, number=number,
                      kind="pull", title=fields.pop("title", f"change {number}"), state=state,
                      author=fields.pop("author", "operator"), linked_issues=fields.pop("linked_issues", []),
                      updated_at="2026-12-12T00:00:00Z", **fields)


class TheReport(Fixture):
    def setUp(self):
        super().setUp()
        self.configure()
        # Three Jira tickets: one with an open and a merged PR, one with none, one closed.
        self.jira("LOG-1", "open", reason="assigned", assignee="Operator Example")
        self.jira("LOG-2", "open", reason="watched", assignee="Operator Example", updated_at="2026-12-01T00:00:00Z")
        self.jira("LOG-3", "closed", reason="assigned", assignee="Operator Example")
        self.pull("example-org/svc", 10, "open", linked_issues=["LOG-1"])
        self.pull("example-org/svc", 11, "merged", merged_at="2026-12-05T00:00:00Z", branch="feature/LOG-1-fix")
        self.pull("example-org/svc", 12, "open", linked_issues=["LOG-3"])
        # Two operator PRs with no ticket, one in an exempt repo; one names no ticket but carries a look-alike key.
        self.pull("example-org/svc", 20, "open", title="Handle UTF-8 names")
        self.pull("example-org/exempt-repo", 21, "open")
        # Not the operator's work: another author, another owner, a merge too old, a closed unmerged PR.
        self.pull("example-org/svc", 30, "open", author="someone")
        self.pull("elsewhere/svc", 31, "open")
        self.pull("other-org/svc", 32, "merged", merged_at="2026-10-01T00:00:00Z")
        self.pull("other-org/svc", 33, "closed")
        # One open assigned issue; a watched one, a closed one and one outside the owners are left out.
        for number, state, reason, repo in ((40, "open", "assigned", "example-org/svc"),
                                            (41, "open", "watched", "example-org/svc"),
                                            (42, "closed", "assigned", "other-org/svc"),
                                            (43, "open", "filed", "elsewhere/svc")):
            upsert_shadow(self.db, tracker="github", url=f"{GH}/{repo}/issues/{number}", repo=repo, number=number,
                          kind="issue", title=f"issue {number}", state=state, reason=reason)
        self.doc = self.report.document(self.db, now=NOW)

    def test_two_open_tickets_each_with_its_pull_requests(self):
        self.assertEqual(self.doc["missing"], [])
        tickets = {t["key"]: t for t in self.doc["tickets"]}
        self.assertEqual(sorted(tickets), ["LOG-1", "LOG-2"])
        pulls = {p["number"]: p for p in tickets["LOG-1"]["pulls"]}
        self.assertEqual({n: p["state"] for n, p in pulls.items()}, {10: "open", 11: "merged"})
        self.assertEqual(pulls[11]["merged_at"], "2026-12-05T00:00:00Z")
        self.assertEqual(tickets["LOG-2"]["pulls"], [])
        self.assertEqual(tickets["LOG-1"]["url"], f"{JIRA}/LOG-1")

    def test_one_untracked_pull_request_with_the_exempt_repo_left_out(self):
        self.assertEqual([(p["repo"], p["number"]) for p in self.doc["untracked"]], [("example-org/svc", 20)])

    def test_one_github_issue(self):
        self.assertEqual([(i["repo"], i["number"]) for i in self.doc["issues"]], [("example-org/svc", 40)])

    def test_a_merge_inside_the_window_lists(self):
        self.pull("other-org/svc", 34, "merged", merged_at="2026-12-01T00:00:00Z")
        doc = self.report.document(self.db, now=NOW)
        self.assertIn(34, [p["number"] for p in doc["untracked"]])


class Matching(Fixture):
    def setUp(self):
        super().setUp()
        self.configure()

    def test_a_key_is_matched_whole(self):
        self.jira("LOG-1", "open", reason="assigned")
        self.pull("example-org/svc", 1, "open", title="LOG-10 and XLOG-1")
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual(doc["tickets"][0]["pulls"], [])

    #: Texts that hold a known key only as part of a longer token (review of build/sd-4348).
    PARTIAL = ("LOG-1a", "PRE-LOG-1", "LOG-1.5", "LOG-1_2", "_LOG-1")

    def test_a_partial_key_in_a_title_or_branch_links_no_ticket(self):
        self.jira("LOG-1", "open", reason="assigned")
        for number, text in enumerate(self.PARTIAL, 1):
            self.pull("example-org/svc", number, "open", title=f"change {text}")
            self.pull("example-org/svc", 100 + number, "open", branch=f"feature/{text}")
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual(doc["tickets"][0]["pulls"], [])
        # Each names no ticket, so it lists as untracked, not hidden.
        self.assertEqual(len(doc["untracked"]), 2 * len(self.PARTIAL))

    def test_a_key_inside_a_linked_url_path_links_no_ticket(self):
        self.jira("LOG-1", "open", reason="assigned")
        self.pull("example-org/svc", 1, "open", linked_issues=[f"{GH}/example-org/LOG-1/issues/5"])
        self.assertEqual(self.report.document(self.db, now=NOW)["tickets"][0]["pulls"], [])

    def test_a_whole_key_links(self):
        self.jira("LOG-1", "open", reason="assigned")
        for number, (title, branch, linked) in enumerate((
                ("[LOG-1] fix", None, []), ("Ref: LOG-1.", None, []), ("change", "feature/LOG-1-fix", []),
                ("change", "LOG-1", []), ("change", None, ["LOG-1"]), ("change", None, [f"{JIRA}/LOG-1"])), 1):
            self.pull("example-org/svc", number, "open", title=title, branch=branch, linked_issues=linked)
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual(sorted(p["number"] for p in doc["tickets"][0]["pulls"]), [1, 2, 3, 4, 5, 6])
        self.assertEqual(doc["untracked"], [])

    #: A known key beside a character no ASCII class names (review round 2): a letter, a combining mark, a
    #: fullwidth digit, a zero-width space before a digit. Each is one longer token, never `LOG-1`.
    BESIDE = ("LOG-1é", "éLOG-1", "LOG-1́", "LOG-1１", "１LOG-1", "LOG-1.５",
              "LOG-1​2", "ЛLOG-1")

    def test_a_key_beside_a_non_ascii_character_links_no_ticket(self):
        self.jira("LOG-1", "open", reason="assigned")
        for number, text in enumerate(self.BESIDE, 1):
            self.pull("example-org/svc", number, "open", title=f"change {text}")
            self.pull("example-org/svc", 100 + number, "open", branch=f"feature/{text}")
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual(doc["tickets"][0]["pulls"], [])
        self.assertEqual(len(doc["untracked"]), 2 * len(self.BESIDE))

    def test_only_a_listed_separator_bounds_a_key(self):
        """Every code point, before a key, after it and after its full stop: the separators are a closed list."""
        key = self.report.KEY
        lead, trail, stop = set("/([{:,;#\"'`<=|+&"), set("/)]}:,;\"'`>|!?+&-."), set(")]}\"'`")
        wrong = []
        for point in range(sys.maxunicode + 1):
            c = chr(point)
            for text, bounds in ((f"{c}LOG-1", c.isspace() or c in lead), (f"LOG-1{c}", c.isspace() or c in trail),
                                 (f"LOG-1.{c}", c.isspace() or c in stop)):
                if ("LOG-1" in key.findall(text)) != bounds:
                    wrong.append(ascii(text))
        self.assertEqual((len(wrong), wrong[:10]), (0, []))

    def test_a_key_between_separators_links(self):
        self.jira("LOG-1", "open", reason="assigned")
        titles = ("(LOG-1)", "LOG-1, LOG-2", 'Revert "LOG-1: x"', "LOG-2/LOG-1", "see LOG-1.)", "LOG-1 fix", "LOG-1")
        for number, title in enumerate(titles, 1):
            self.pull("example-org/svc", number, "open", title=title)
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual(sorted(p["number"] for p in doc["tickets"][0]["pulls"]), list(range(1, len(titles) + 1)))

    def test_a_linked_url_of_another_host_links_no_ticket(self):
        self.jira("LOG-1", "open", reason="assigned")
        self.pull("example-org/svc", 1, "open", linked_issues=["https://other.example.test/browse/LOG-1"])
        self.assertEqual(self.report.document(self.db, now=NOW)["tickets"][0]["pulls"], [])

    def test_a_look_alike_letter_is_another_name(self):
        """U+212A, the Kelvin sign, lowers to an ASCII k: a name that holds it is not the name with a k."""
        set_setting(self.db, "mezmo.github_login", "kelvin")
        set_setting(self.db, "mezmo.owners", "kelvin-org")
        self.jira("KEY-1", "open", reason="assigned")
        self.pull("kelvin-org/svc", 1, "open", author="Kelvin")
        self.pull("Kelvin-org/svc", 2, "open", author="kelvin")
        self.pull("kelvin-org/svc", 3, "open", author="kelvin", linked_issues=[f"{JIRA}/KEY-1"])
        self.pull("Kelvin-Org/svc", 4, "open", author="KELVIN")
        upsert_shadow(self.db, tracker="github", url=f"{GH}/k/issues/5", repo="Kelvin-org/svc", number=5,
                      kind="issue", title="issue 5", state="open", reason="assigned")
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual([p["number"] for p in doc["untracked"]], [4], "ASCII case alone folds")
        self.assertEqual(doc["tickets"][0]["pulls"], [])
        self.assertEqual(doc["issues"], [])

    def test_the_jira_name_matches_in_either_unicode_form(self):
        set_setting(self.db, "mezmo.jira_account", "José Example")
        self.jira("LOG-1", "open", reason="watched", assignee="José Example")
        self.assertEqual([t["key"] for t in self.report.document(self.db, now=NOW)["tickets"]], ["LOG-1"])

    def test_the_jira_name_is_matched_exactly(self):
        self.jira("LOG-1", "open", reason="watched", assignee="Operator Example Two")
        self.assertEqual(self.report.document(self.db, now=NOW)["tickets"], [])

    def test_a_linked_ticket_url_links(self):
        self.jira("LOG-1", "open", reason="assigned")
        self.pull("example-org/svc", 1, "open", linked_issues=[f"{JIRA}/LOG-1/"])
        self.assertEqual([p["number"] for p in self.report.document(self.db, now=NOW)["tickets"][0]["pulls"]], [1])

    def test_markup_and_script_links_are_data(self):
        upsert_shadow(self.db, tracker="github", url="javascript:alert(1)", repo="example-org/svc", number=1,
                      kind="pull", title="<b>x</b>\nline", state="open", author="OPERATOR", linked_issues=None)
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual([(p["url"], p["title"]) for p in doc["untracked"]], [("", "<b>x</b>\nline")])

    def test_an_unreadable_merge_time_lists(self):
        self.pull("example-org/svc", 1, "merged", merged_at="not a time")
        self.assertEqual([p["number"] for p in self.report.document(self.db, now=NOW)["untracked"]], [1])


class NoConfig(Fixture):
    def test_the_page_names_each_unset_key(self):
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual([m["key"] for m in doc["missing"]], ["mezmo.github_login", "mezmo.owners"])
        set_setting(self.db, "mezmo.github_login", "operator")
        set_setting(self.db, "mezmo.owners", " , ")
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual([m["key"] for m in doc["missing"]], ["mezmo.owners"])
        self.assertEqual((doc["tickets"], doc["untracked"], doc["issues"]), ([], [], []))

    def test_the_jira_name_is_asked_of_no_view_and_unset_it_matches_no_assignee(self):
        """Review of sd:15830: the page draws Untracked PRs alone, which reads no Jira name, and still asked for one.
        Only the `tickets` list reads it; unset, a ticket with no assignee is nobody's."""
        set_setting(self.db, "mezmo.github_login", "operator")
        set_setting(self.db, "mezmo.owners", "example-org")
        self.jira("LOG-1", "open", reason="assigned")
        self.jira("LOG-2", "open", reason="watched", assignee="")
        self.pull("example-org/svc", 1, "open")
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual((doc["missing"], [p["number"] for p in doc["untracked"]], [t["key"] for t in doc["tickets"]]),
                         ([], [1], ["LOG-1"]))

    def test_the_manifest_declares_each_key(self):
        """Each key the report reads is declared, so `sd config set mezmo.<key>` takes it. sd:15772 adds the area's own
        keys, which the core reads (`places.plugin_repos`) and the report does not: its checkouts and its watchers."""
        declared = json.loads((ROOT / "mezmo" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]
        self.assertEqual({f"mezmo.{key}" for key in declared} - {"mezmo.repos", "mezmo.watchers"},
                         {*self.report.KEYS, *self.report.OPTIONAL})
        self.assertLessEqual({"repos", "watchers"}, set(declared))
        for key, good, bad in (("repos", "~/repos/example-org/*, /srv/example", " ,"), ("watchers", "work-mail, work-slack", "Work Mail")):
            with self.subTest(key=key):
                self.assertTrue(declared[key]["description"])
                self.assertIsNotNone(re.fullmatch(declared[key]["pattern"], good))
                self.assertIsNone(re.fullmatch(declared[key]["pattern"], bad))


MEZMO_JS = (ROOT / "mezmo" / "pages" / "static" / "mezmo.js").read_text(encoding="utf-8")
MEZMO_HTML = (ROOT / "mezmo" / "pages" / "mezmo.html").read_text(encoding="utf-8")


class Served(Plugged):
    """The core's own server answers the page and its read, with the Mezmo plugin installed."""

    def test_the_read_answers_and_names_the_unset_keys(self):
        status, _, body = self.get("/api/mezmo/report")
        self.assertEqual(status, 200, body)
        self.assertEqual([m["key"] for m in json.loads(body)["missing"]], ["mezmo.github_login", "mezmo.owners"])
        status, _, body = self.get("/mezmo")
        self.assertEqual(status, 200)
        self.assertIn("<title>Mezmo · system</title>", body)
        # The page left its old address with the rename; an old address gets no redirect (operator ruling).
        self.assertEqual(self.get("/work/report")[0], 404)
        self.assertEqual(self.get("/api/work/report")[0], 404)

    def test_the_page_stands_for_the_mezmo_realm_of_type_work_and_the_area_goes_by_its_name(self):
        """sd:15772: the page is the realm `mezmo`'s, of type work (sd:16133). The rail lists it and not the realm's built-in place, every page
        that lists realms names the realm as the page, and each dashboard's Area pick offers it after Personal."""
        self.assertEqual(v2.SECTIONS.get("Mezmo"), "/mezmo")
        self.assertNotIn("Work report", v2.SECTIONS)
        realm = {"id": "mezmo", "label": "Day job", "place": "briefcase"}
        shell = dict(re.findall(r"^window\.(\w+) = (.*);$", v2.sections(realms=[realm]).decode(), re.M))
        self.assertEqual(json.loads(shell["SHELL_REALMS"]), [{**realm, "label": "Mezmo"}])
        areas = json.loads(shell["SHELL_AREAS"])
        self.assertEqual(areas[0], {"id": "personal", "label": "Personal", "type": "personal"})
        self.assertIn({"id": "mezmo", "label": "Mezmo", "type": "work"}, areas)


# The stand-in page mezmo.js draws into: each element keeps its attributes, its text and the markup put() gives it;
# fetch answers DOC, or refuses with REFUSE; localStorage is STORE, or throws when STORE is null. run() presses the Show merged toggle and
# records the page after each press. osascript drains the promise jobs before run(), so the first draw is done.
PAGE = r"""
var window = globalThis, ELS = {}, DOC_LISTENERS = {};
function El(id) { var e = { id: id, html: null, hidden: false, textContent: '', attrs: {}, listeners: {},
  setAttribute(k, v) { e.attrs[k] = String(v); }, getAttribute(k) { return k in e.attrs ? e.attrs[k] : null; },
  addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); },
  replaceChildren(f) { e.html = f ? f.parsed : ''; } };
  return e; }
var document = { getElementById(id) { return ELS[id] = ELS[id] || El(id); },
  createElement() { var t = {}; Object.defineProperty(t, 'innerHTML', { set(v) { t.content = { parsed: v }; } }); return t; },
  addEventListener(t, f) { (DOC_LISTENERS[t] = DOC_LISTENERS[t] || []).push(f); } };
var localStorage = { getItem(k) { if (!STORE) throw new Error('blocked'); return k in STORE ? STORE[k] : null; },
  setItem(k, v) { if (!STORE) throw new Error('blocked'); STORE[k] = String(v); } };
var FETCHED = [], AGAIN = [], REFUSE = null;
function fetch(path) { FETCHED.push(path);
  return Promise.resolve(REFUSE ? { ok: false, status: 503, json: () => Promise.resolve({ error: REFUSE }) }
    : { ok: true, status: 200, json: () => Promise.resolve(DOC) }); }
window.places = { again: () => AGAIN.push('places') }; window.mezmoExperiments = { again: () => AGAIN.push('experiments') };
"""
RUN = r"""
(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());
function run() {
  var t = document.getElementById('untracked-merged'), seen = [];
  var look = () => seen.push({ pressed: t.getAttribute('aria-pressed'), count: document.getElementById('untracked-n').textContent,
    rows: document.getElementById('untracked').html, kept: STORE ? (STORE['work.untracked.merged'] ?? null) : 'blocked' });
  look();
  for (var i = 0; i < 2; i++) { (t.listeners.click || []).forEach(f => f({})); look(); }
  return JSON.stringify(seen);
}
"""


def pull(number, state, merged_at=""):
    return {"repo": "example-org/svc", "number": number, "title": f"change {number}", "url": "", "state": state,
            "merged_at": merged_at}


class Panels(HTMLParser):
    """The `h2` ids inside each `view-<id>` element, and those outside every view."""

    def __init__(self):
        super().__init__()
        self.headings: dict[str, list[str]] = {}
        self.outside: list[str] = []
        self.open: list[str | None] = []

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        found = dict(attrs).get("id") or ""
        self.open.append(found if found.startswith("view-") else None)
        if found.startswith("view-"):
            self.headings[found] = []
        if tag == "h2":
            view = next((name for name in reversed(self.open) if name), None)
            (self.headings[view] if view else self.outside).append(found)

    def handle_endtag(self, tag):
        if tag not in VOID and self.open:
            self.open.pop()


VOID = {"meta", "link", "br", "img", "input", "hr"}


class ShowMerged(unittest.TestCase):
    """sd:14757: Pull requests with no ticket shows the open ones; a Show merged toggle adds the merged ones."""

    def page(self, untracked, store):
        doc = {"missing": [], "tickets": [], "untracked": untracked, "issues": []}
        script = (PAGE + f"var DOC = {json.dumps(doc)}, STORE = {json.dumps(store)};\n" + MARKUP_JS + MEZMO_JS
                  + RUN)
        result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True,
                                timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    ROWS = [pull(1, "open"), pull(2, "merged", "2026-12-05T00:00:00Z")]

    def test_the_default_hides_a_merged_row_and_each_press_flips_it(self):
        first, pressed, again = self.page(self.ROWS, {})
        self.assertEqual((first["pressed"], first["kept"]), ("false", None))
        self.assertIn("example-org/svc#1", first["rows"])
        self.assertNotIn("example-org/svc#2", first["rows"])
        self.assertEqual(first["count"], "(1 open · 1 merged)")
        self.assertEqual((pressed["pressed"], pressed["kept"]), ("true", "1"))
        self.assertIn("example-org/svc#1", pressed["rows"])
        self.assertIn("example-org/svc#2", pressed["rows"])
        self.assertEqual(pressed["count"], "(1 open · 1 merged)")
        self.assertEqual((again["pressed"], again["kept"]), ("false", "0"))
        self.assertNotIn("example-org/svc#2", again["rows"])

    def test_the_choice_stays_across_a_reload(self):
        first = self.page(self.ROWS, {"work.untracked.merged": "1"})[0]
        self.assertEqual(first["pressed"], "true")
        self.assertIn("example-org/svc#2", first["rows"])

    def test_a_blocked_store_starts_off_and_the_toggle_still_works(self):
        first, pressed, _ = self.page(self.ROWS, None)
        self.assertEqual(first["pressed"], "false")
        self.assertNotIn("example-org/svc#2", first["rows"])
        self.assertIn("example-org/svc#2", pressed["rows"])

    def test_only_merged_rows_say_every_open_one_has_a_ticket(self):
        first, pressed, _ = self.page([pull(2, "merged", "2026-12-05T00:00:00Z")], {})
        self.assertIn("Every open pull request has a ticket.", first["rows"])
        self.assertEqual(first["count"], "(0 open · 1 merged)")
        self.assertIn("example-org/svc#2", pressed["rows"])

    def test_the_page_holds_the_toggle_off(self):
        page = MEZMO_HTML
        self.assertRegex(page, r'<button class="chip" type="button" id="untracked-merged" aria-pressed="false">'
                               r'Show merged</button>')


class TheViews(unittest.TestCase):
    """sd:15772: Mezmo is the area `mezmo`'s page. Its views are the place views places.js lists from the document, the
    realm's four, then Experiments and Untracked PRs; the ticket and issue tables left the page."""

    def script(self, setup, tail):
        script = PAGE + setup + MARKUP_JS + MEZMO_JS + "\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\n" + tail
        result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True,
                                timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_the_views_are_the_realms_four_then_experiments_and_untracked_pull_requests(self):
        views = re.findall(r'<(?:section|div)[^>]*\bid="view-([\w-]+)" data-place-view="([\w-]+)"[^>]*data-label="([^"]+)"', MEZMO_HTML)
        self.assertEqual(views, [("overview", "overview", "Overview"), ("tasks", "tasks", "Tasks"), ("briefs", "briefs", "Briefs"),
                                 ("reports", "reports", "Reports"), ("experiments", "experiments", "Experiments"),
                                 ("untracked", "untracked", "Untracked PRs")])
        # The realm's own views read the core's place routes for `mezmo`; the page's two read their own.
        self.assertEqual(re.findall(r'data-api="([^"]+)"', MEZMO_HTML), [f"/api/place/mezmo/{view}" for view in ("overview", "tasks", "briefs", "reports")])
        self.assertIn('<body data-page="Mezmo" data-scope="realm" data-scope-note="dashboard.realms" data-place="mezmo">', MEZMO_HTML)
        panels = Panels()
        panels.feed(MEZMO_HTML)
        self.assertEqual(panels.headings, {"view-overview": ["overview-h"], "view-tasks": ["tasks-h"], "view-briefs": ["briefs-h"],
                                           "view-reports": ["reports-h"], "view-experiments": ["xp-h"], "view-untracked": ["untracked-h"]})
        self.assertEqual(panels.outside, [], "every section sits in a view")
        # places.js lists the views from the document, so the script declares none of its own.
        self.assertIsNone(self.script("var DOC = {}, STORE = {};\n", "function run() { return JSON.stringify(window.PAGE_VIEWS || null); }"))

    def test_the_subhead_names_the_views_the_page_draws(self):
        """Second reviewer: the subhead still named tickets, a table that left the page, and not Experiments or Untracked PRs."""
        subhead = re.search(r'<p id="subhead">(.*?)</p>', MEZMO_HTML)[1]
        labels = re.findall(r'data-place-view="[\w-]+"[^>]*data-label="([^"]+)"', MEZMO_HTML)
        self.assertEqual(len(labels), 6)
        self.assertEqual([label for label in labels if label.lower() not in subhead.lower()], [])
        self.assertNotIn("tickets", subhead)

    def test_the_ticket_and_issue_tables_left_the_page(self):
        """Tickets is the core's page (the former Issues); this page lists only what no ticket names."""
        for gone in ('id="view-tickets"', 'id="tickets"', 'id="issues"', "tickets-h", "issues-h"):
            self.assertNotIn(gone, MEZMO_HTML)
        self.assertNotRegex(MEZMO_JS, r"doc\.(tickets|issues)\b")
        doc = {"missing": [], "untracked": [pull(1, "open")], "issues": [{"repo": "example-org/svc", "number": 40, "title": "issue 40"}],
               "tickets": [{"key": "ABC-1", "title": "first", "pulls": []}]}
        drawn = self.script(f"var DOC = {json.dumps(doc)}, STORE = {{}};\n",
                            "function run() { return JSON.stringify(Object.keys(ELS).sort()); }")
        self.assertEqual(drawn, ["missing", "untracked", "untracked-merged", "untracked-n"])

    def test_the_unset_key_notice_sits_in_the_view_that_needs_the_keys(self):
        """Review of sd:15830: the notice was a sibling of every view, so Overview and Experiments showed it too."""
        view = re.search(r'<div id="view-untracked"[^>]*>(.*?)</div>\s*</main>', MEZMO_HTML, re.S)
        self.assertIsNotNone(view)
        self.assertEqual((MEZMO_HTML.count('id="missing"'), view[1].count('<div id="missing" hidden></div>')), (1, 1))

    def test_an_unset_key_is_named_with_the_command_that_sets_it(self):
        doc = {"missing": [{"key": "mezmo.owners", "text": "the GitHub owners"}], "tickets": [], "untracked": [], "issues": []}
        missing = self.script(f"var DOC = {json.dumps(doc)}, STORE = {{}};\n",
                              "function run() { var m = document.getElementById('missing'); return JSON.stringify([m.hidden, m.html]); }")
        self.assertEqual(missing, [False, '<p class="why">Untracked PRs needs its config: <code>sd config set mezmo.owners &lt;value&gt;</code> (the GitHub owners) </p>'])
        set_ = self.script("var DOC = { missing: [], tickets: [], untracked: [], issues: [] }, STORE = {};\n",
                           "function run() { var m = document.getElementById('missing'); return JSON.stringify([m.hidden, m.html]); }")
        self.assertEqual(set_, [True, ""])

    def test_an_unset_key_shows_no_count_and_says_nothing_was_checked(self):
        """Second reviewer: with a key unset the report holds no pull request, and the view said "(0 open · 0 merged)"
        and "Every open pull request has a ticket." under the notice. Nothing was checked: no count, and the row says so."""
        tail = ("function run() { var before = [document.getElementById('untracked-n').textContent, document.getElementById('untracked').html];"
                " ELS['untracked-merged'].listeners.click[0](); return JSON.stringify([before, document.getElementById('untracked-n').textContent,"
                " document.getElementById('untracked').html]); }")
        unset = {"missing": [{"key": "mezmo.owners", "text": "the GitHub owners"}], "tickets": [], "untracked": [], "issues": []}
        row = '<tr class="empty"><td colspan="4">Not checked: no pull request is read until the config above is set.</td></tr>'
        self.assertEqual(self.script(f"var DOC = {json.dumps(unset)}, STORE = {{}};\n", tail), [["", row], "", row])
        # With every key set, an empty list is a checked one.
        checked = self.script("var DOC = { missing: [], tickets: [], untracked: [], issues: [] }, STORE = {};\n", tail)
        self.assertEqual(checked, [["(0 open · 0 merged)", '<tr class="empty"><td colspan="4">Every open pull request has a ticket.</td></tr>'],
                                   "(0 open · 0 merged)", '<tr class="empty"><td colspan="4">Every pull request has a ticket.</td></tr>'])

    def test_a_failed_read_says_so_and_lists_no_row_as_if_none_were_untracked(self):
        seen = self.script("var DOC = {}, STORE = {}; REFUSE = 'the database is locked';\n",
                           "function run() { var m = document.getElementById('missing');"
                           " return JSON.stringify([m.hidden, m.html, document.getElementById('untracked').html, FETCHED]); }")
        self.assertEqual(seen, [False, '<p class="why">The pull requests did not read: the database is locked</p>',
                                '<tr class="empty"><td colspan="4">Not read.</td></tr>', ["/api/mezmo/report"]])

    def test_a_failed_reload_drops_the_last_good_read_so_the_toggle_draws_not_read(self):
        """Second pass over the fixes: a failed reload replaced the rows and kept the count and the cached list, so
        Show merged drew "(0 open · 0 merged)" and "Every pull request has a ticket." over a read that failed."""
        tail = ("var look = () => [document.getElementById('untracked-n').textContent, document.getElementById('untracked').html], SEEN = [];\n"
                "(async () => { for (var i = 0; i < 20; i++) await null; SEEN.push(look());"
                " REFUSE = 'the database is locked'; await window.PAGE_AGAIN.run(); })();\n"
                "function run() { SEEN.push(look()); ELS['untracked-merged'].listeners.click[0](); SEEN.push(look()); return JSON.stringify(SEEN); }")
        unread = ["", '<tr class="empty"><td colspan="4">Not read.</td></tr>']
        for held, count, row in (([], "(0 open · 0 merged)", '<tr class="empty"><td colspan="4">Every open pull request has a ticket.</td></tr>'),
                                 ([pull(1, "merged")], "(0 open · 1 merged)", '<tr class="empty"><td colspan="4">Every open pull request has a ticket.</td></tr>')):
            with self.subTest(held=len(held)):
                doc = {"missing": [], "tickets": [], "untracked": held, "issues": []}
                self.assertEqual(self.script(f"var DOC = {json.dumps(doc)}, STORE = {{}};\n", tail), [[count, row], unread, unread])
        # Second reviewer: a first read with a config key unset left "Not checked: …" for the toggle to draw.
        unset = {"missing": [{"key": "mezmo.owners", "text": "the GitHub owners"}], "tickets": [], "untracked": [], "issues": []}
        seen = self.script(f"var DOC = {json.dumps(unset)}, STORE = {{}};\n", tail)
        self.assertEqual(seen, [["", '<tr class="empty"><td colspan="4">Not checked: no pull request is read until the config above is set.</td></tr>'],
                                unread, unread])

    def test_read_again_reads_the_shown_place_view_the_pull_requests_and_the_experiments(self):
        seen = self.script("var DOC = { missing: [], tickets: [], untracked: [], issues: [] }, STORE = {};\n",
                           "function run() { var title = window.PAGE_AGAIN.title; window.PAGE_AGAIN.run();"
                           " return JSON.stringify([title, AGAIN, FETCHED]); }")
        self.assertEqual(seen, ["Read the shown view again", ["places", "experiments"], ["/api/mezmo/report", "/api/mezmo/report"]])


if __name__ == "__main__":
    unittest.main()
