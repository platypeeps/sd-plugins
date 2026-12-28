"""The Flags page's views and its script (sd:15926): Health, Trains and Incident through the dashboard's own reads, the client's
one way out, and each control of `ld.js` under JavaScriptCore."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from tests.ld_support import DAY, FLAG, MINUTE, NOW, ONE, PROD, T0, TWO, LdCase, client, entry, flag, health, store  # first: the core's path
from tests.test_pages import ROOT

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402
from test_v2_read import READ_SHELL  # type: ignore[import-not-found]  # noqa: E402
from test_v2_tasks import SHELL, STAND_IN  # type: ignore[import-not-found]  # noqa: E402
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]  # noqa: E402

MARKUP_JS = (Path(v2.__file__).resolve().parent / "static" / "markup.js").read_text(encoding="utf-8")


class TheClient(unittest.TestCase):
    def test_a_redirect_is_not_followed(self):
        hits = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        status, _, _ = client.transport("GET", f"http://127.0.0.1:{server.server_port}/first", {}, None)
        self.assertEqual((status, hits), (302, ["/first"]))

    def test_a_limit_waits_an_hour_at_most_and_a_second_at_least(self):
        with mock.patch.object(client._module(), "now", lambda: NOW):
            for headers, wait in (({"x-ratelimit-reset": str(T0 + 10 * MINUTE)}, 10 * MINUTE), ({"retry-after": "30"}, 30_000), ({}, MINUTE),
                                  ({"x-ratelimit-reset": "9" * 30}, 60 * MINUTE), ({"x-ratelimit-reset": "1"}, 1000), ({"retry-after": "soon"}, MINUTE)):
                self.assertEqual(client._reset(headers), client.iso(T0 + wait), headers)

    def test_a_time_that_is_none_is_no_time(self):
        for value in (None, "1", True, 0, -5, 10**20, 1.5):
            self.assertEqual(client.iso(value), "")


class TheHealth(LdCase):
    def found(self, state="read", **envs):
        self.service.flags["proj-alpha"] = [flag(**envs)]
        self.sync(int(state != "read"))
        document = self.view("health")
        self.assertEqual(document["state"], state)
        return [(row["kind"], row["reason"]) for row in document["rows"]]

    def test_a_flag_nothing_asked_for_is_stale_from_the_day_that_is_set(self):
        self.set("ld.stale_days", "14")
        for days, kinds in ((13, []), (14, ["stale"])):
            self.service.use = {(name, FLAG): ("inactive", client.iso(T0 - days * DAY)) for name in (ONE, TWO, PROD)}
            self.assertEqual([kind for kind, _ in self.found(prod={"on": True, "changed": T0}) if kind == "stale"], kinds)

    def test_a_flag_asked_for_in_one_environment_or_new_is_not_stale(self):
        for status, asked in (("active", client.iso(T0 - 90 * DAY)), ("new", "")):
            self.service.use = {(name, FLAG): ("inactive", "") for name in (ONE, TWO)} | {(PROD, FLAG): (status, asked)}
            self.assertNotIn("stale", [kind for kind, _ in self.found()])

    def test_a_use_that_was_not_read_claims_nothing(self):
        self.service.use = {(name, FLAG): ("inactive", "") for name in (ONE, TWO, PROD)}
        self.service.fail[f"flag-statuses/proj-alpha/{ONE}"] = (500, {}, {})
        self.assertNotIn("stale", [kind for kind, _ in self.found("partial")])

    def test_a_flag_that_differs_shows_from_the_day_that_is_set(self):
        for days, expected in ((29, []), (30, [("differs", f"on in {ONE} alone")])):
            self.assertEqual(self.found(one={"on": True, "changed": T0 - days * DAY}, two={"changed": T0 - 99 * DAY}), expected)

    def test_a_temporary_flag_is_one_to_remove(self):
        self.assertEqual(self.found(), [("remove", "off everywhere")])
        self.assertEqual(self.found(one={"changed": T0 - 29 * DAY}), [])
        self.service.use = {(PROD, FLAG): ("launched", NOW)}
        everywhere = {"on": True}
        self.assertEqual(self.found(one=everywhere, two=everywhere, prod=everywhere), [("remove", "one value for everybody in production")])
        self.service.flags["proj-alpha"] = [flag(temporary=False)]
        self.sync()
        self.assertEqual(self.view("health")["rows"], [])

    def test_debt_is_on_your_tickets_and_a_partial_read_says_so(self):
        self.sync()
        row, = health.issues(self.connection, NOW)
        self.assertEqual((row["title"], row["state"], row["reason"]), ("Remove the flag New checkout", "open", "off everywhere since 2026-06-01"))
        self.service.fail["GET /api/v2/flags/"] = (500, {}, {})
        self.sync(1)
        row, = health.issues(self.connection, NOW)
        self.assertEqual(row["state"], "partial")
        self.assertIn("from a read that was not whole", row["reason"])

    def test_the_badge_counts_the_flags_to_look_at(self):
        self.sync()
        self.assertEqual(self.view("health")["attention"]["n"], 1)

    def test_an_old_read_and_a_new_project_are_not_a_whole_read(self):
        self.sync()
        self.moment = client.iso(T0 + 2 * DAY)
        self.assertIn("more than a day ago", self.view("flags")["reason"])
        self.moment = NOW
        self.set("ld.projects", "proj-alpha,proj-beta")
        self.assertEqual((self.view("flags")["state"], self.view("flags")["reason"]), ("partial", "proj-beta: not read yet"))

    def test_before_any_read_the_page_is_not_empty(self):
        self.assertEqual(self.view("flags")["state"], "down")
        self.set("ld.environments", "")
        self.assertEqual(self.view("health")["state"], "unset")


class TheTrains(LdCase):
    LINE = f"repo=example/app item=12 project=proj-alpha flag={FLAG}"

    def test_a_train_shows_its_flag_and_a_flag_that_was_not_read_says_so(self):
        self.sync()
        self.assertEqual(self.view("trains")["state"], "unset")
        self.set("ld.switches", f"# trains\n{self.LINE}\nrepo=example/app item=13 project=proj-alpha flag=flag-gone")
        rows = self.view("trains")["rows"]
        self.assertEqual([(row["item"], row["read"], row["env"][PROD] and row["env"][PROD]["on"]) for row in rows], [(12, True, False), (13, False, None)])
        self.assertEqual(self.view("flags")["rows"][0]["item"], 12)

    def test_a_line_that_does_not_read_is_named(self):
        for bad in ("repo=x item=12 project=p", f"{self.LINE} flag=b", "repo=a item=x project=p flag=f", "repo=a item=0 project=p flag=f",
                    "repo=a item=1 project=p flag=f/g", "repo= item=1 project=p flag=f", "just words"):
            with self.subTest(bad):
                found, wrong = store.switches(f"{self.LINE}\n{bad}")
                self.assertEqual((len(found), len(wrong)), (1, 1))
                self.assertTrue(wrong[0].startswith("line 2: "))


class TheIncident(LdCase):
    def setUp(self):
        super().setUp()
        self.service.entries = [entry("in-1", 5, environment=ONE), entry("in-2", 60), entry("in-3", 119, verb="updated the flag"),
                                entry("out-1", 121), entry("out-2", -1)]

    def test_the_window_lists_only_its_environment_and_its_minutes(self):
        document = self.view(f"window?at={NOW}&minutes=120")
        self.assertEqual((document["state"], document["live"], document["minutes"]), ("read", True, 120))
        self.assertEqual([(row["id"].split(":")[0], row["before"], row["production"]) for row in document["rows"]],
                         [("in-2", 60, True), ("in-3", 119, True), ("in-1", 5, False)], "production first, then the newest")
        self.assertEqual(len(self.view(f"window?at={NOW}&minutes=30")["rows"]), 1)

    def test_a_failed_window_read_is_never_no_change(self):
        self.service.fail["auditlog"] = (500, {}, {})
        document = self.view(f"window?at={NOW}")
        self.assertEqual((document["state"], document["rows"]), ("down", []))
        self.assertIn("The live read failed: HTTP 500", document["reason"])
        self.service.fail.clear()
        self.sync()
        self.service.fail["auditlog"] = (500, {}, {})
        document = self.view(f"window?at={NOW}")
        self.assertEqual((document["state"], len(document["rows"])), ("partial", 3))
        self.assertIn("These are the stored changes, read 2026-09-09", document["reason"])

    def test_off_the_hub_the_stored_changes_answer_and_say_so(self):
        self.sync()
        calls = len(self.service.requests)
        self.off_the_hub()
        document = self.view(f"window?at={NOW}")
        self.assertEqual((document["state"], len(document["rows"]), len(self.service.requests)), ("partial", 3, calls))
        self.assertIn("This machine is not the hub", document["reason"])

    def test_a_window_past_the_page_bound_says_where_it_stopped(self):
        self.service.entries = [entry(f"e{n}", n / 3) for n in range(1, 301)]
        document = self.view(f"window?at={NOW}&minutes=1440")
        self.assertEqual(document["state"], "partial")
        self.assertIn("what is older in the window is not listed", document["reason"])

    def test_a_window_that_is_no_window_is_refused(self):
        for query in ("at=yesterday", "minutes=0", "minutes=1441", "minutes=-5", "minutes=1e3", "minutes=%C2%B2", "at=9999-99-99", "minutes=99999999999"):
            with self.subTest(query):
                self.view(f"window?{query}", 400)


class ThePlugin(unittest.TestCase):
    def test_the_previous_core_pages_load_beside_it(self):
        assets = {name: kind for name, kind in v2.ASSETS.items() if name not in v2.PLUGIN_ASSETS}
        from tests.test_pages import core_without_ours, entries

        self.assertEqual(plugins.load(entries(["ld"]), core_without_ours(), v2.TYPES, assets)[4], [])

    def test_its_area_key_places_the_page_and_the_code_names_no_area(self):
        """sd:16125, ruling 7: this repository is public, so the operator's `ld.area` names the area, never the page's code."""
        from sd_dashboard import places
        from sd_dashboard.v2 import pages
        from tests.test_pages import core_without_ours, entries

        config = json.loads((ROOT / "ld" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]
        self.enterContext(mock.patch.object(v2, "CORE", core_without_ours()))
        self.addCleanup(plugins.install, [])
        said = {}
        self.enterContext(mock.patch("sd_dashboard.pack_call", lambda *_: {"area": {"value": said["area"]}}))
        for value, placed in ((None, {}), ("home", {"ld": ("home", "")}), ("personal", {"ld": ("personal", "")})):
            with self.subTest(value=value):
                said["area"] = value
                plugins.install([{**each, "config": config} if each["prefix"] == "ld" else each for each in entries(["home", "ld"])])
                self.assertEqual(plugins.SKIPPED, [])
                self.assertIsNone(next(page for page in pages.PAGES if page.routes[0] == "/ld").area)
                self.assertEqual(places.setting_areas(), placed)
                self.assertEqual(places.owner_areas().get("ld"), value)
        for value, takes in (("home", True), ("a-1", True), ("Home", False), ("-a", False), ("a,b", False), ("a\n", False), ("", False)):
            with self.subTest(pattern=value):
                self.assertEqual(bool(re.fullmatch(config["area"]["pattern"], value)), takes)

    def test_no_rule_of_the_page_shows_an_element_it_hides(self):
        css, page = ((ROOT / "ld" / "pages" / name).read_text(encoding="utf-8") for name in ("static/ld.css", "ld.html"))
        hides = {f"#{found}" for found in re.findall(r'id="([a-z]+)"[^>]* hidden', page)} | {".window"}
        for selector, body in re.findall(r"^([^/{}\n]+) \{([^}]*)\}", css, re.M):
            if "display:" in body:
                self.assertNotIn(selector, hides)


def side(on=False, **over):
    return {"on": on, "version": 1, "changed": NOW, "url": "https://app.launchdarkly.com/x", "status": "", "requested": "", **over}


def row(**over):
    return {"id": f"proj-alpha:{FLAG}", "project": "proj-alpha", "flag": FLAG, "name": "New <b>checkout", "ticket": "ABC-12", "item": None,
            "temporary": True, "changed": NOW, "read": True, "env": {ONE: side(True), PROD: side()}, **over}


def document(rows=(), **over):
    return {"state": "read", "reason": "", "at": NOW, "read": NOW, "environments": [ONE, PROD], "production": [PROD], "rows": list(rows), "unknown": [], **over}


SHOWN = {"project": "proj-alpha", "flag": FLAG, "env": PROD, "to": "on", "state": "read", "reason": "", "name": "New checkout", "production": True,
         "from": "off", "changed": NOW, "who": "Member One", "read": NOW, "url": "https://app.launchdarkly.com/x", "can": True, "why": "",
         "chat": "Please turn on the flag.", "key": "k" * 64, "nonce": "a" * 32}


class TheScript(unittest.TestCase):
    def run_page(self, body, doc, answers="", yes=True, typed=FLAG, search=""):
        """`answers` are cases before the document's: `if (path === …) return [status, answer];`. `ASKED` holds each dialog."""
        script = (STAND_IN + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL + "window.shell.row = () => null;\n" + READ_SHELL
                  + f"\nlocation.search = {json.dumps(search)}; var DOC = {json.dumps(doc)}, SHOWN = {json.dumps(SHOWN)}, ASKED = [], COPIED = [];"
                  + "\nvar navigator = { clipboard: { writeText: async t => { COPIED.push(t); } } };"
                  + "\nwindow.shell.ask = async a => { ASKED.push({ title: a.title, body: String(a.body), ok: a.ok, cli: a.cli || '', labels: (a.fields || []).map(f => f.label),"
                    f" bad: (a.fields || []).map(f => f.check('other')) }}); return {{ yes: {json.dumps(yes)}, values: {{ typed: {json.dumps(typed)} }} }}; }};"
                  + f"\nANSWER = (path, body) => {{ {answers} if (path.startsWith('/api/ld/flip/preview')) return [200, SHOWN]; return [200, DOC]; }};\n"
                  + (ROOT / "ld" / "pages" / "static" / "ld.js").read_text(encoding="utf-8")
                  + "\nvar R = {};\nconst view = async id => { document.dispatchEvent(new CustomEvent('shell:view', { detail: { id } })); await flush(); };"
                  + "\nconst press = async (env, to) => { ELS.rows.listeners.click.forEach(f => f({ target: { closest: () => ({ dataset: { flip: 'flag-new-checkout', project: 'proj-alpha', env, to } }) } })); await flush(); await flush(); };"
                  + "\n(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\n" + body
                  + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.asked = ASKED; OUT.copied = COPIED; OUT.toasts = []; return JSON.stringify(OUT); }\n")
        done = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertIsNone(out["error"])
        return out

    def test_each_environment_offers_the_other_state_and_the_text_is_escaped(self):
        out = self.run_page("await view('flags'); R.rows = ELS.rows.html; R.cols = ELS.cols.html;", document([row()]))
        self.assertIn(f'data-env="{ONE}" data-to="off"', out["R"]["rows"])
        self.assertIn(f'data-env="{PROD}" data-to="on"', out["R"]["rows"])
        self.assertIn("New &lt;b&gt;checkout", out["R"]["rows"])
        self.assertIn(f"<th scope=\"col\">{PROD}</th>", out["R"]["cols"])

    def test_a_confirmed_flip_posts_what_the_dialog_showed_and_reads_again(self):
        out = self.run_page(f"await view('flags'); await press('{PROD}', 'on'); R.said = ELS.said.textContent;", document([row()]),
                            "if (path === '/api/ld/flip') return [200, { outcome: 'done', said: 'It is on.' }];")
        asked, = out["asked"]
        for fact in (FLAG, PROD, "production", "from off to on", "Member One"):
            self.assertIn(fact, asked["body"])
        self.assertEqual((asked["labels"], asked["bad"]), ([f"Production: type {FLAG}"], ["That is not the flag's key."]))
        self.assertEqual([post[:2] for post in out["posts"]], [["/api/ld/flip", {
            "project": "proj-alpha", "flag": FLAG, "env": PROD, "to": "on", "key": "k" * 64, "nonce": "a" * 32, "typed": FLAG}]])
        self.assertEqual((out["R"]["said"], out["gets"][-1]), ("It is on.", "/api/ld/flags"))

    def test_a_dialog_that_is_closed_sends_nothing(self):
        out = self.run_page(f"await view('flags'); await press('{PROD}', 'on'); R.said = ELS.said.textContent;", document([row()]), yes=False)
        self.assertEqual((out["posts"], out["R"]["said"]), ([], "Nothing was sent."))

    def test_a_flip_this_page_cannot_send_is_a_text_to_copy(self):
        out = self.run_page(f"SHOWN = {{ ...SHOWN, can: false, why: 'ld.flip is not on.', key: undefined, nonce: undefined }};"
                            f" await view('flags'); await press('{PROD}', 'on'); R.said = ELS.said.textContent;", document([row()]))
        asked, = out["asked"]
        self.assertIn("ld.flip is not on.", asked["body"])
        self.assertEqual((asked["ok"], out["copied"], out["posts"]), ("Copy the text", ["Please turn on the flag."], []))

    def test_a_flip_with_no_answer_says_not_known_and_does_not_press_again(self):
        out = self.run_page(f"await view('flags'); await press('{PROD}', 'on'); R.said = ELS.said.textContent;", document([row()]),
                            "if (path === '/api/ld/flip') return [200, new Error('cut')];")
        self.assertIn("not known", out["R"]["said"])
        self.assertEqual(len(out["posts"]), 1)

    def test_a_refused_flip_says_why(self):
        out = self.run_page(f"await view('flags'); await press('{PROD}', 'on'); R.said = ELS.said.textContent;", document([row()]),
                            "if (path === '/api/ld/flip') return [409, { error: 'The flag changed.' }];")
        self.assertEqual(out["R"]["said"], "The flag changed.")

    def test_a_list_that_was_not_read_whole_never_says_none(self):
        for state, text in (("read", "No change in this window."), ("partial", "Nothing in what was read, and not all was read."), ("down", "Not read.")):
            out = self.run_page("await view('incident'); R.rows = ELS.rows.html;", document(state=state, reason="why", minutes=120, live=False))
            self.assertIn(text, out["R"]["rows"])

    def test_the_incident_takes_its_window_from_the_address_and_from_the_form(self):
        change = {"id": "e1", "at": NOW, "project": "proj-alpha", "flag": FLAG, "name": "New checkout", "environment": PROD, "production": True, "turned": "on",
                  "what": "turned on", "comment": "", "who": "Member One", "here": False, "url": "", "on": True, "before": 7}
        out = self.run_page("await view('incident'); R.rows = ELS.rows.html; R.form = ELS.window.hidden; ELS.at.value = '2026-09-09T05:00:00'; ELS.minutes.value = '30';"
                            " ELS.window.listeners.submit.forEach(f => f({ preventDefault() {} })); await flush(); await view('flags'); R.after = ELS.window.hidden;",
                            document([change], minutes=120, live=True), search="?at=2026-09-09T12:00:00Z&minutes=120")
        self.assertEqual(out["gets"][0], "/api/ld/window?minutes=120&at=2026-09-09T12%3A00%3A00Z")
        self.assertRegex(out["gets"][1], r"^/api/ld/window\?minutes=30&at=2026-09-\d\dT\d\d%3A00%3A00\.000Z$")
        self.assertIn("Turned on", out["R"]["rows"])
        self.assertIn('data-to="off"', out["R"]["rows"], "the way back is one press away")
        self.assertEqual((out["R"]["form"], out["R"]["after"]), (False, True))

    def test_the_environment_pick_narrows_the_changes(self):
        rows = [{"id": name, "at": NOW, "project": "proj-alpha", "flag": f"flag-{name}", "name": f"flag-{name}", "environment": name, "production": False,
                 "turned": "", "what": "x", "comment": "", "who": "a", "here": False, "url": ""} for name in (ONE, PROD)]
        out = self.run_page("await view('changes'); R.pick = ELS.filters.html; const n = () => ELS.rows.html.split('<tr').length - 1; R.all = n();"
                            f" ELS.filters.listeners.change.forEach(f => f({{ target: {{ dataset: {{ pick: 'env' }}, value: '{ONE}', closest: () => null }} }})); R.one = n();", document(rows))
        self.assertIn(PROD, out["R"]["pick"])
        self.assertEqual((out["R"]["all"], out["R"]["one"]), (2, 1))

    def test_a_press_whose_outcome_is_not_known_stays_on_the_page(self):
        out = self.run_page("await view('flags'); R.unknown = ELS.unknown.html;", document([row()], unknown=[{"id": "x", "at": NOW, "said": "flag in env-prod"}]))
        self.assertIn("no known outcome", out["R"]["unknown"])


if __name__ == "__main__":
    unittest.main()
