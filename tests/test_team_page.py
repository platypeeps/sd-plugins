"""The Team page's script under JavaScriptCore, and `sd-team` against a stand-in `sd` (sd:15871)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.team_support import ANA, BO, CY, SLUG  # first: it puts the core on the path
from tests.test_pages import ROOT

from sd_dashboard import v2  # noqa: E402
from test_v2_read import READ_SHELL  # type: ignore[import-not-found]  # noqa: E402
from test_v2_tasks import SHELL, STAND_IN  # type: ignore[import-not-found]  # noqa: E402
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]  # noqa: E402

MARKUP_JS = (Path(v2.__file__).resolve().parent / "static" / "markup.js").read_text(encoding="utf-8")
TEAM = ROOT / "team"


def entry(ident, state="open", **over):
    return {"id": ident, "to": "U00000001", "text": "Waiting <b>", "mark": "m", "was": None, "state": state, "why": "", **over}


def document(entries=(), **over):
    return {"feature": "digest", "state": "read", "reason": "", "period": "2026-09-09", "rows": [], "entries": list(entries), "send": False,
            "key": "k" * 64, "running": False, "read": "2026-09-09T12:00:00Z", **over}


def cheers(*entries, **over):
    """Cheers with these thanks: `over` goes into the thanks, the kudos document a press takes."""
    return {**document(), "stickers": None, "thanks": document(entries, **{"feature": "kudos", "gives": True, "send": True, "giving": {"by": [{"value": "Quality first", "gives": 2, "points": 20}], "left": 75}, "nameless": [], **over})}


class ScriptCase(unittest.TestCase):
    def run_page(self, body, doc, answers="", search="", hash="", store=None):
        """`answers` are cases before the document's: `if (path === …) return [status, answer];`."""
        script = (STAND_IN + f"\nvar STORE = {json.dumps(store or {})}, " + "localStorage = { getItem: k => STORE[k] ?? null, setItem(k, v) { STORE[k] = v; } }, CSS = { escape: s => s },"
                  + " history = { state: null, replaceState(_, __, url) { location.hash = url; (OUT.hash = OUT.hash || []).push(url); } };\n" + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL + "window.shell.row = () => null;\n" + READ_SHELL
                  + f"\nlocation.search = {json.dumps(search)}; location.hash = {json.dumps(hash)}; location.assign = u => {{ OUT.went = u; }}; var DOC = {json.dumps(doc)};"
                  + f"\nANSWER = (path, body) => {{ {answers} return [200, DOC]; }};\n"
                  + (TEAM / "pages" / "static" / "team.js").read_text(encoding="utf-8")
                  + "\nvar R = {};\nconst view = async id => { document.dispatchEvent(new CustomEvent('shell:view', { detail: { id } })); await flush(); };"
                  + "\nconst hit = async (id, dataset) => { ELS[id].listeners.click.forEach(f => f({ target: { closest: () => ({ dataset }) } })); await flush(); await flush(); };"
                  + "\nconst press = async mode => { ELS.acts.listeners.click.forEach(f => f({ target: { closest: () => ({ dataset: { mode } }) } })); await flush(); await flush(); };"
                  + "\nconst tick = (n, checked) => ELS.msgs.listeners.change.forEach(f => f({ target: { dataset: { n: String(n) }, checked } }));"
                  + "\n(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\n" + body
                  + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.toasts = []; return JSON.stringify(OUT); }\n")
        done = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertIsNone(out["error"])
        return out


class TheScript(ScriptCase):
    def test_a_press_posts_the_ticked_messages_with_the_key_of_what_was_shown(self):
        doc = document([entry(ANA), entry(BO), entry("cy-example", "unknown"), entry("di-example", "drafted"), entry("ed-example", "none", why="no slack id")])
        out = self.run_page("await view('recap'); R.msgs = ELS.msgs.html; tick(1, false); await press('draft'); R.said = ELS.said.textContent;",
                            doc, "if (path === '/api/team/press') return [202, { run: 'r' }]; "
                                 "if (path === '/api/team/run') return [200, { run: 'r', state: 'done', lines: ['ana-example: drafted'] }];")
        self.assertEqual([post[:2] for post in out["posts"]], [["/api/team/press", {"feature": "recap", "mode": "draft", "key": "k" * 64, "ids": [ANA]}]])
        self.assertEqual(out["R"]["said"], "ana-example: drafted")
        self.assertEqual(out["gets"], ["/api/team/recap", "/api/team/run", "/api/team/recap"])
        rows = out["R"]["msgs"].split("<li>")[1:]
        self.assertEqual([("checkbox" in row, " checked" in row) for row in rows], [(True, True), (True, True), (True, False), (False, False), (False, False)])
        self.assertIn("Waiting &lt;b&gt;", rows[0])
        self.assertIn("It may have gone already", rows[2])
        self.assertIn("Not offered: no slack id.", rows[4])

    def test_an_old_answer_is_shown_with_its_time_and_read_once_more(self):
        out = self.run_page("await view('cheers'); await flush(); R.sub = ELS.sub.textContent; R.msgs = ELS.msgs.html;",
                            cheers(entry(ANA, **self.GIVE)),
                            "if (OUT.gets.length === 1) return [200, { ...DOC, refreshing: true }]; R.first = ELS.sub.textContent;"
                            " R.box = ELS.msgs.html;")
        self.assertEqual(out["gets"], ["/api/team/cheers"] * 2)
        self.assertIn("As of 2026-09-09 12:00 UTC, refreshing", out["R"]["first"])
        self.assertNotIn("refreshing", out["R"]["sub"])
        # A redraw would take the box from under the operator's cursor.
        self.assertRegex(out["R"]["box"], r"<textarea[^>]* disabled")
        self.assertNotRegex(out["R"]["msgs"], r"<textarea[^>]* disabled")

    def test_a_second_unknown_outcome_takes_a_second_tick(self):
        out = self.run_page("await view('recap'); tick(0, true); R.ticked = ELS.msgs.html.includes(' checked'); await press('send'); R.after = ELS.msgs.html.includes(' checked');"
                            " await press('send');", document([entry(ANA, "unknown", was={"state": "unknown", "at": "1"})], send=True),
                            "if (path === '/api/team/press') { DOC = { ...DOC, entries: [{ ...DOC.entries[0], was: { state: 'unknown', at: '2' } }] }; return [202, { run: 'r' }]; }"
                            " if (path === '/api/team/run') return [200, { run: 'r', state: 'done', lines: ['x'] }];")
        self.assertEqual((out["R"], len(out["posts"])), ({"ticked": True, "after": False}, 1))

    def test_the_catalogue_names_its_columns_and_links_only_what_has_an_address(self):
        rows = [{"what": "say <b>", "url": "https://github.com/example/tools", "why": "not measured", "since": "not known"},
                {"what": "local", "url": "", "why": "not measured", "since": "not known"}]
        out = self.run_page("await view('catalogue'); R.cols = ELS.cols.html; R.rows = ELS.rows.html; R.out = ELS.out.hidden; await view('recap'); R.back = ELS.cols.html;",
                            document(feature="catalogue", rows=rows, period="", key=""))
        self.assertEqual([re.findall(r"<th[^>]*>([^<]+)", out["R"][key]) for key in ("cols", "back")], [["Name", "Score", "Installs"], ["Title", "Why", "Since"]])
        self.assertIn('<a href="https://github.com/example/tools" target="_blank" rel="noopener noreferrer">say &lt;b&gt;</a>', out["R"]["rows"])
        self.assertIn('<td class="what">local</td>', out["R"]["rows"])
        self.assertTrue(out["R"]["out"])
        out = self.run_page("await view('catalogue'); R.rows = ELS.rows.html;", document(feature="catalogue", period="", key=""))
        self.assertIn("No registered repository holds a plugin", out["R"]["rows"])

    GIVE = {"value": "Quality <first>", "tag": "quality", "points": 10, "give": {"name": "ana.w", "service": "bonusly"}, "text": "for the review"}
    TYPE = "const type = (n, value) => ELS.msgs.listeners.input.forEach(f => f({ target: { dataset: { own: String(n) }, value } })); const leave = async n => { ELS.msgs.listeners.change.forEach(f => f({ target: { dataset: { own: String(n) } } })); await flush(); await flush(); }; "

    def test_a_give_names_the_person_value_and_points_and_is_the_one_button(self):
        doc = cheers(entry(ANA, **self.GIVE), entry(BO, "held", why="HTTP 502", **self.GIVE))
        out = self.run_page("await view('cheers'); R.msgs = ELS.msgs.html; R.acts = ELS.acts.html; R.giving = ELS.stickers.html; await hit('acts', { next: '' }); R.held = ELS.msgs.html; await hit('acts', { next: '' }); await press('send');", doc,
                            "if (path === '/api/team/press') return [202, { run: 'r' }]; if (path === '/api/team/run') return [200, { state: 'done', lines: ['x'] }];")
        rows = [out["R"]["msgs"], out["R"]["held"]]
        self.assertIn(f"{ANA}: Quality &lt;first&gt; (#quality), 10 points, to ana.w in bonusly</p>", rows[0])
        self.assertIn(">for the review</textarea>", rows[0])
        self.assertNotIn("checkbox", rows[1])
        self.assertNotIn("textarea", rows[1])
        self.assertIn("this page does not give it again", rows[1])
        self.assertIn(f">Thank {ANA}</button>", out["R"]["acts"])
        self.assertNotIn("draft", out["R"]["acts"])
        self.assertIn("Gives 10 points. You have 75 left this month.", out["R"]["acts"])
        self.assertIn("You gave this month: 20 points for Quality first.", out["R"]["giving"])
        self.assertEqual(out["posts"][0][:2], ["/api/team/press", {"feature": "kudos", "mode": "send", "key": "k" * 64, "ids": [ANA], "texts": {}}])

    def test_each_open_message_names_where_it_goes(self):
        doc = document([entry(ANA, to="C00000001", value="Quality", tag="quality", points=0, give=None), entry(BO, to="U00000002"), entry("channel", to="G00000003"),
                        entry("cy-example", "none", to="", why="no slack id"), entry("ticket", to="github:example/app#12")])
        rows = self.run_page("await view('recap'); R.msgs = ELS.msgs.html;", doc)["R"]["msgs"].split("<li>")[1:]
        for row, said in zip(rows, (f"{ANA}: Quality (#quality), to the Slack channel C00000001</label>", f"{BO}, to the Slack member U00000002</label>",
                                    "The team's channel, to the Slack channel G00000003</label>", "<b>cy-example</b>", "The ticket example/app#12</label>")):
            self.assertIn(said, row.replace("&#39;", "'"))

    def test_an_edited_sentence_is_shown_again_before_a_press_takes_it(self):
        doc = cheers(entry(ANA, **self.GIVE), entry(BO, **self.GIVE))
        out = self.run_page(self.TYPE + "await view('cheers'); type('ana-example', 'Mine'); await leave('ana-example'); R.msgs = ELS.msgs.html; await press('send');", doc,
                            "if (path === '/api/team/preview') return [200, { ...DOC.thanks, key: 'n'.repeat(64), entries: DOC.thanks.entries.map((e, n) => n ? e : { ...e, text: 'Mine' }) }];"
                            " if (path === '/api/team/press') return [202, { run: 'r' }]; if (path === '/api/team/run') return [200, { state: 'done', lines: ['x'] }];")
        self.assertEqual(out["posts"][0][:2], ["/api/team/preview", {"texts": {ANA: "Mine"}}])
        self.assertEqual(out["posts"][1][1], {"feature": "kudos", "mode": "send", "key": "n" * 64, "ids": [ANA], "texts": {ANA: "Mine"}})
        self.assertIn(">Mine</textarea>", out["R"]["msgs"])

    def test_the_box_shows_the_sentence_as_the_server_sends_it(self):
        out = self.run_page(self.TYPE + "await view('cheers'); type('ana-example', ' Mine,\\n  too '); await leave('ana-example'); R.msgs = ELS.msgs.html; R.acts = ELS.acts.html;"
                            " window.PAGE_AGAIN.run(); await flush(); await flush(); R.again = ELS.msgs.html;", cheers(entry(ANA, **self.GIVE)),
                            "if (path === '/api/team/preview') return [200, { ...DOC.thanks, entries: [{ ...DOC.thanks.entries[0], text: 'Mine, too' }] }];")
        self.assertEqual([post[:2] for post in out["posts"]], [["/api/team/preview", {"texts": {ANA: " Mine,\n  too "}}]] * 2)
        for shown in ("msgs", "again"):
            self.assertIn(">Mine, too</textarea>", out["R"][shown])
        self.assertNotIn(" disabled", out["R"]["acts"])

    def test_a_sentence_that_does_not_preview_stops_the_press_and_stays_in_its_box(self):
        out = self.run_page(self.TYPE + "await view('cheers'); type('ana-example', 'Hi @bo'); await leave('ana-example'); R.said = ELS.said.textContent; R.acts = ELS.acts.html; R.msgs = ELS.msgs.html;"
                            " await press('send');", cheers(entry(ANA, **self.GIVE)),
                            "if (path === '/api/team/preview') return [400, { error: 'A sentence cannot hold @' }];")
        self.assertEqual((out["R"]["said"], [post[0] for post in out["posts"]]), ("A sentence cannot hold @", ["/api/team/preview"]))
        self.assertIn(" disabled", out["R"]["acts"])
        self.assertIn(">Hi @bo</textarea>", out["R"]["msgs"])

    def test_a_sentence_that_does_not_preview_can_be_reached_and_corrected(self):
        """The view opens on the first thanks, so "Show another" is the way back to the bad sentence of the second."""
        look = "R.{0} = [ELS.msgs.html, ELS.acts.html, ELS.said.textContent]; "
        out = self.run_page(self.TYPE + "await view('cheers'); await hit('acts', { next: '' }); type('bo-example', 'Hi @bo'); await leave('bo-example'); await view('recap'); await view('cheers'); await flush(); "
                            + look.format("back") + "await press('send'); await hit('acts', { next: '' }); " + look.format("bad") + "await press('send'); type('bo-example', 'Hi Bo'); await leave('bo-example'); "
                            + look.format("good") + "await press('send');", cheers(entry(ANA, **self.GIVE), entry(BO, **self.GIVE)),
                            "if (path === '/api/team/recap') return [200, DOC.thanks]; if (path === '/api/team/press') return [202, { run: 'r' }]; if (path === '/api/team/run') return [200, { state: 'done', lines: ['x'] }];"
                            " if (path === '/api/team/preview') return body.texts['bo-example'].includes('@') ? [400, { error: 'A sentence cannot hold @' }]"
                            " : [200, { ...DOC.thanks, key: 'n'.repeat(64), entries: DOC.thanks.entries.map((e, n) => n ? { ...e, text: body.texts['bo-example'] } : e) }];")
        for at in ("back", "bad"):
            self.assertRegex(out["R"][at][1], r'data-mode="send" disabled')
            self.assertRegex(out["R"][at][1], r"data-next>")
            self.assertEqual(out["R"][at][2], "A sentence cannot hold @")
        self.assertIn(">Hi @bo</textarea>", out["R"]["bad"][0])
        self.assertNotIn(" disabled", out["R"]["good"][1])
        self.assertEqual([(post[1]["ids"], post[1]["key"], post[1]["texts"]) for post in out["posts"] if post[0] == "/api/team/press"], [([BO], "n" * 64, {BO: "Hi Bo"})])

    def test_a_refused_item_number_keeps_the_box_that_takes_another(self):
        refused = self.run_page("await view('handoff'); R.pick = ELS.pick.hidden;", document(), "if (path.startsWith('/api/team/handoff')) return [400, { error: \"item is not an item's number\" }];", "?item=1234567890123")
        self.assertIs(refused["R"]["pick"], False)

    def test_an_emptied_handoff_keeps_its_box(self):
        out = self.run_page("await view('handoff'); ELS.text.listeners.input.forEach(f => f({ target: { value: '' } })); await view('recap'); await view('handoff'); R.out = ELS.out.hidden; R.edit = ELS.edit.hidden;",
                            document([], feature="handoff", item=5, text="Built text", ticket=None), search="?item=5")
        self.assertEqual(out["R"], {"out": False, "edit": False})

    def test_an_edited_sentence_outlives_a_look_at_another_view(self):
        out = self.run_page(self.TYPE + "await view('cheers'); type('ana-example', 'Mine'); await leave('ana-example'); await view('recap'); await view('cheers'); await flush();",
                            cheers(entry(ANA, **self.GIVE)),
                            "if (path === '/api/team/preview') return [200, DOC.thanks]; if (path === '/api/team/recap') return [200, DOC.thanks];")
        self.assertEqual([post[1] for post in out["posts"]], [{"texts": {ANA: "Mine"}}] * 2)

    def test_a_preview_that_read_nothing_says_why_and_keeps_the_sentence(self):
        for state in ("partial", "down"):
            out = self.run_page(self.TYPE + "await view('cheers'); type('ana-example', 'Mine'); await leave('ana-example'); R.said = ELS.said.textContent; R.msgs = ELS.msgs.html; await press('send');",
                                cheers(entry(ANA, **self.GIVE)),
                                f"if (path === '/api/team/preview') return [200, {{ ...DOC.thanks, state: '{state}', reason: 'HTTP 502', entries: [] }}];")
            self.assertEqual((out["R"]["said"], [post[0] for post in out["posts"]]), ("HTTP 502", ["/api/team/preview"]))
            self.assertIn(">Mine</textarea>", out["R"]["msgs"])

    def test_a_refused_give_stays_said_when_its_sentence_is_shown_again(self):
        out = self.run_page(self.TYPE + "await view('cheers'); type('ana-example', 'Mine'); await leave('ana-example'); await press('send'); await flush(); R.said = ELS.said.textContent;",
                            cheers(entry(ANA, **self.GIVE)),
                            "if (path === '/api/team/preview') return [200, DOC.thanks]; if (path === '/api/team/press') return [202, { run: 'r' }];"
                            " if (path === '/api/team/run') return [200, { state: 'done', lines: ['not given: HTTP 400'] }];")
        self.assertEqual((out["R"]["said"], [post[0] for post in out["posts"]]), ("not given: HTTP 400", ["/api/team/preview", "/api/team/press", "/api/team/preview"]))

    def test_send_shows_only_when_the_feature_may_send(self):
        for send in (False, True):
            out = self.run_page("await view('recap'); R.acts = ELS.acts.html;", document([entry(ANA)], send=send))
            self.assertEqual('data-mode="send"' in out["R"]["acts"], send)
            self.assertIn('data-mode="draft"', out["R"]["acts"])

    def test_a_refused_press_says_why_and_reads_the_messages_again(self):
        out = self.run_page("await view('recap'); await press('draft'); R.said = ELS.said.textContent; R.acts = ELS.acts.html;",
                            document([entry(ANA)]), "if (path === '/api/team/press') return [409, { error: 'The messages changed.' }];")
        self.assertEqual((out["R"]["said"], out["gets"]), ("The messages changed.", ["/api/team/recap", "/api/team/recap"]))
        self.assertNotIn("disabled", out["R"]["acts"])

    def test_a_press_with_no_readable_answer_does_not_say_it_failed(self):
        out = self.run_page("await view('recap'); await press('draft'); R.said = ELS.said.textContent;", document([entry(ANA)]),
                            "if (path === '/api/team/press') return [202, new Error('cut')]; if (path === '/api/team/run') return [200, { run: '', state: 'none', lines: [] }];")
        self.assertIn("got no answer", out["R"]["said"])
        self.assertEqual(len(out["posts"]), 1)

    def test_a_feature_that_is_off_or_unread_shows_no_empty_list(self):
        for state, kind in (("off", "empty"), ("down", "error")):
            out = self.run_page("await view('recap'); R.mine = ELS.mine.hidden; R.out = ELS.out.hidden;", document(state=state, reason="why", key=""))
            self.assertEqual((out["R"], out["states"][-1]["kind"], out["states"][-1]["text"]), ({"mine": True, "out": True}, kind, "why"))

    def test_each_small_page_says_what_it_shows_and_reads_its_own_document(self):
        for page in ("decisions", "recap", "handoff", "catalogue"):
            out = self.run_page(f"await view('{page}'); R.sub = ELS.sub.textContent; R.rows = ELS.rows.html;", document(feature=page, item=None, text="", ticket=None))
            self.assertEqual(out["gets"], [f"/api/team/{page}"])
            self.assertTrue(out["R"]["sub"])
            self.assertNotIn("undefined", out["R"]["rows"])

    def test_the_recap_says_how_long_its_first_read_can_take_until_it_is_read(self):
        out = self.run_page("const shown = view('recap'); R.reading = ELS.sub.textContent; await shown; R.read = ELS.sub.textContent;", document(feature="recap"))
        self.assertIn("first read after a restart can take up to a minute", out["R"]["reading"])
        self.assertNotIn("minute", out["R"]["read"])

    def test_the_pages_of_the_log_are_published_and_never_sent(self):
        url = "https://www.notion.so/x"
        doc = document([entry("app"), entry("tool", "published", was={"state": "published", "url": url}), entry("web", "unknown"),
                        entry("bad", "published", was={"state": "published", "url": "javascript:x"})], feature="decisions", send=True)
        out = self.run_page("await view('decisions'); R.msgs = ELS.msgs.html; R.acts = ELS.acts.html; tick(1, true); await press('publish');", doc,
                            "if (path === '/api/team/press') return [202, { run: 'r' }]; if (path === '/api/team/run') return [200, { run: 'r', state: 'done', lines: ['x'] }];")
        self.assertEqual(out["posts"][0][1], {"feature": "decisions", "mode": "publish", "key": "k" * 64, "ids": ["app", "tool"]})
        self.assertIn("Publish to Notion", out["R"]["acts"])
        self.assertNotIn('data-mode="send"', out["R"]["acts"])
        self.assertNotIn('data-mode="draft"', out["R"]["acts"])
        self.assertIn(f'href="{url}"', out["R"]["msgs"])
        self.assertNotIn("javascript:", out["R"]["msgs"])
        self.assertIn("Look in Notion before", out["R"]["msgs"])

    def test_no_rule_of_the_page_shows_an_element_it_hides(self):
        """A `display` of the page's own beats the `hidden` attribute, so the handoff's box stood on every view."""
        css, page = ((TEAM / "pages" / name).read_text(encoding="utf-8") for name in ("static/team.css", "team.html"))
        hides = {f"#{found}" for found in re.findall(r'id="([a-z]+)"[^>]* hidden', page)} | {".pick"}
        for selector, body in re.findall(r"^([^/{}\n]+) \{([^}]*)\}", css, re.M):
            if "display:" in body:
                self.assertNotIn(selector, hides)

    def test_a_handoff_goes_to_the_ticket_and_the_one_person_the_operator_ticks(self):
        doc = document([entry("ticket", to="github:example/app#12"), entry(ANA), entry(BO)], feature="handoff", item=5, text="x", ticket=None, send=True)
        out = self.run_page("const ticks = () => ELS.msgs.html.split('<li>').slice(1).map(row => row.includes(' checked'));"
                            " await view('handoff'); R.first = ticks(); tick(1, true); R.ana = ticks(); tick(2, true); R.bo = ticks();", doc, search="?item=5")
        self.assertEqual(out["R"], {"first": [True, False, False], "ana": [True, True, False], "bo": [True, False, True]})

    def test_the_handoff_sends_the_edited_text_and_drafts_to_no_ticket(self):
        doc = document([entry("ticket", to="github:example/app#12", text=""), entry(BO, text="")], feature="handoff", item=5, text="Built text", send=True,
                       ticket={"name": f"{SLUG}#12", "url": "https://github.com/example/app/issues/12", "why": ""})
        out = self.run_page("await view('handoff'); R.text = ELS.text.value; ELS.text.value = 'Mine'; ELS.text.listeners.input.forEach(f => f({ target: ELS.text }));"
                            " tick(1, true); await press('draft'); await press('send'); R.kept = ELS.text.value; ELS.item.value = '7';"
                            " ELS.pick.listeners.submit.forEach(f => f({ preventDefault() {} }));", doc,
                            "if (path === '/api/team/press') return [202, { run: 'r' }]; if (path === '/api/team/run') return [200, { state: 'done', lines: ['x'] }];", "?item=5")
        self.assertEqual(out["gets"][0], "/api/team/handoff?item=5")
        self.assertEqual([(post[1]["mode"], post[1]["ids"], post[1]["item"], post[1]["text"]) for post in out["posts"]],
                         [("draft", [BO], 5, "Mine"), ("send", ["ticket", BO], 5, "Mine")])
        self.assertEqual((out["R"]["text"], out["R"]["kept"], out["went"]), ("Built text", "Mine", "/team?item=7#view=handoff"))


SD = """#!{python}
import json, os, sys
with open(os.environ["LOG"], "a") as log: log.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "notify": sys.exit(int(os.environ.get("NOTIFY", "0")))
found = json.loads(os.environ["DOCS"]).get(sys.argv[3].rsplit("/", 1)[1].split("?")[0])
if found is None: sys.exit("sd: no answer")
print(json.dumps(found))
"""


class TheCommand(unittest.TestCase):
    def run_command(self, *argv, docs=None, **environ):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "sd").write_text(SD.format(python=sys.executable), encoding="utf-8")
            (Path(tmp) / "sd").chmod(0o755)
            log = Path(tmp) / "log"
            log.touch()
            done = subprocess.run([sys.executable, str(TEAM / "bin" / "sd-team"), *argv], capture_output=True, text=True, timeout=60, check=False,
                                  env={"PATH": f"{tmp}{os.pathsep}/usr/bin:/bin", "LOG": str(log), "DOCS": json.dumps(docs or {}), **environ})
            return done, [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    ROW = {"what": "A secret title", "url": "https://example.test", "since": "2026-09-01", "why": "x"}

    @staticmethod
    def cards(*drafts, **over):
        """Worth a word's document with a card for each `(who, whether a draft is offered)`."""
        return {"word": {"state": "read", "reason": "", "cards": [{"who": who, "draft": draft} for who, draft in drafts], **over}}

    def test_the_command_drafts_sends_and_queues_nothing(self):
        done, calls = self.run_command("digest", docs=self.cards((ANA, True)))
        self.assertRegex(calls[1].pop(), r"^team:digest:\d{4}-\d\d-\d\d$")
        self.assertEqual((done.returncode, calls), (0, [["plugin", "api", "/api/team/word?job=1"], ["notify", "Team: what waits", "1 message for your press on /team.", "--key"]]))
        done, calls = self.run_command("recap", docs={"recap": document([entry("channel")], rows=[self.ROW], period="2026-W36")})
        self.assertEqual(calls, [["plugin", "api", "/api/team/recap?job=1"],
                                 ["notify", "Team: week 2026-W36", "1 pull request merged, 1 message for your press on /team.", "--key", "team:recap:2026-W36"]])
        self.assertNotIn("secret", json.dumps(calls) + done.stdout)

    def test_the_digest_announces_the_people_whose_card_offers_a_message_and_nothing_else(self):
        """The page shows three cards. What waits on the operator is on Tasks and Decide, a thanks on Cheers."""
        other = {"digest": document([entry(ANA), entry(BO)], rows=[self.ROW] * 2), "kudos": document([entry("x")])}
        for drafts, said in ((((ANA, True), (ANA, True), (BO, False), (CY, True)), "1 message for your press on /team."),
                             (((ANA, True), (BO, True)), "2 messages for your press on /team."), (((ANA, False),), None), ((), None)):
            with self.subTest(drafts=drafts):
                done, calls = self.run_command("digest", docs={**other, **self.cards(*drafts)})
                self.assertEqual((done.returncode, next((call[2] for call in calls if call[0] == "notify"), None)), (0, said))
                self.assertEqual("digest: nothing waits" in done.stdout, said is None)

    def test_what_was_not_read_is_no_nothing_waits(self):
        for docs, code, said in ((self.cards(state="down", reason="HTTP 502"), 1, "HTTP 502"), ({}, 1, "no answer"), (self.cards(state="partial", reason="line 4"), 1, "not all was read"),
                                 ({"word": {"state": "off", "reason": "x"}}, 0, "nothing waits")):
            with self.subTest(said=said):
                done, calls = self.run_command("digest", docs=docs)
                self.assertEqual((done.returncode, "nothing waits" in done.stdout), (code, not code))
                self.assertIn(said, done.stdout + done.stderr)
                self.assertNotIn("notify", [call[0] for call in calls])

    def test_a_recap_that_was_not_read_whole_says_so_and_counts_no_rows(self):
        reason = "You see your own rows alone: the roster does not read: line 4: agreed is not a date"
        for rows, notice in (([], None), ([self.ROW], "Not all was read: look on /team. 0 messages wait for your press there.")):
            with self.subTest(rows=len(rows)):
                done, calls = self.run_command("recap", docs={"recap": document(state="partial", reason=reason, rows=rows)})
                self.assertEqual((done.returncode, next((call[2] for call in calls if call[0] == "notify"), None)), (1, notice))
                self.assertIn("line 4", done.stderr)
                self.assertNotIn("nothing waits", done.stdout)

    def test_a_notice_that_did_not_go_fails_and_another_verb_is_refused(self):
        self.assertEqual(self.run_command("recap", docs={"recap": document(rows=[self.ROW])}, NOTIFY="1")[0].returncode, 1)
        for argv in ((), ("send",), ("digest", "--send")):
            done, calls = self.run_command(*argv)
            self.assertEqual((done.returncode, calls), (2, []))


if __name__ == "__main__":
    unittest.main()
