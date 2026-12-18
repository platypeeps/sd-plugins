"""The Work plugin's report (sd:14727): the operator's Mezmo work from a fixture shadow table.

Every name here is synthetic (`operator`, `example.test`): the repository is public.
"""

from __future__ import annotations

import importlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_cutover import Plugged
from tests.test_pages import PACK, ROOT, core_without_ours, entries

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402
from sd_db import connect  # noqa: E402
from sd_db.migrate import initialise  # noqa: E402
from sd_db.writes import set_setting, upsert_shadow  # noqa: E402

NOW = "2026-12-18T12:00:00Z"
JIRA = "https://jira.example.test/browse"
GH = "https://github.example.test"


def report():
    plugins.load([e for e in entries() if e["prefix"] == "work"], core_without_ours(), v2.TYPES, {})
    return importlib.import_module("sd_plugin_pages_work.lib.work_report")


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
        set_setting(self.db, "work.github_login", "operator")
        set_setting(self.db, "work.jira_account", "Operator Example")
        set_setting(self.db, "work.owners", "example-org, Other-Org")
        set_setting(self.db, "work.exempt_repos", "exempt-repo")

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
        set_setting(self.db, "work.github_login", "kelvin")
        set_setting(self.db, "work.owners", "kelvin-org")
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
        set_setting(self.db, "work.jira_account", "José Example")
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
        self.assertEqual([m["key"] for m in doc["missing"]], ["work.github_login", "work.jira_account", "work.owners"])
        set_setting(self.db, "work.github_login", "operator")
        set_setting(self.db, "work.owners", " , ")
        doc = self.report.document(self.db, now=NOW)
        self.assertEqual([m["key"] for m in doc["missing"]], ["work.jira_account", "work.owners"])
        self.assertEqual((doc["tickets"], doc["untracked"], doc["issues"]), ([], [], []))

    def test_the_manifest_declares_each_key(self):
        declared = json.loads((ROOT / "work" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]
        self.assertEqual({f"work.{key}" for key in declared}, {*self.report.KEYS, *self.report.OPTIONAL})


class Served(Plugged):
    """The core's own server answers the page and its read, with the work plugin installed."""

    def test_the_read_answers_and_names_the_unset_keys(self):
        status, _, body = self.get("/api/work/report")
        self.assertEqual(status, 200, body)
        self.assertEqual([m["key"] for m in json.loads(body)["missing"]], ["work.github_login", "work.jira_account",
                                                                        "work.owners"])
        self.assertEqual(self.get("/work/report")[0], 200)

    def test_the_work_realm_keeps_its_place_beside_the_page(self):
        """sd:14762: shell.js skips a realm place whose label a section holds, so no plugin section is `Work`."""
        self.assertEqual(v2.SECTIONS.get("Work report"), "/work/report")
        realm = {"id": "work", "label": "Work", "place": "briefcase"}
        shell = dict(re.findall(r"^window\.(\w+) = (.*);$", v2.sections(realms=[realm]).decode(), re.M))
        self.assertNotIn(realm["label"], json.loads(shell["SHELL_PAGES"]))
        self.assertEqual(json.loads(shell["SHELL_REALMS"]), [realm])
        self.assertIn({"label": "Work report", "route": "/work/report"}, json.loads(shell["SHELL_PLUGINS"]))


OSASCRIPT = "/usr/bin/osascript"
MARKUP_JS = (PACK / "dashboard" / "sd_dashboard" / "v2" / "static" / "markup.js").read_text(encoding="utf-8")
WORK_JS = (ROOT / "work" / "pages" / "static" / "work.js").read_text(encoding="utf-8")
# The stand-in page work.js draws into: each element keeps its attributes, its text and the markup put() gives it;
# fetch answers DOC; localStorage is STORE, or throws when STORE is null. run() presses the Show merged toggle and
# records the page after each press. osascript drains the promise jobs before run(), so the first draw is done.
STAND_IN = r"""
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
function fetch() { return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(DOC) }); }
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


class ShowMerged(unittest.TestCase):
    """sd:14757: Pull requests with no ticket shows the open ones; a Show merged toggle adds the merged ones."""

    def page(self, untracked, store):
        doc = {"missing": [], "tickets": [], "untracked": untracked, "issues": []}
        script = (STAND_IN + f"var DOC = {json.dumps(doc)}, STORE = {json.dumps(store)};\n" + MARKUP_JS + WORK_JS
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
        page = (ROOT / "work" / "pages" / "work.html").read_text(encoding="utf-8")
        self.assertRegex(page, r'<button class="chip" type="button" id="untracked-merged" aria-pressed="false">'
                               r'Show merged</button>')


if __name__ == "__main__":
    unittest.main()
