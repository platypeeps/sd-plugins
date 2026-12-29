"""The cutover, run: the core dashboard without its HOA and Home pages serves both from the plugins (sd:13691).

Review of build/sd-3596: the documents named a cutover (sd:11260 deletes the core's HOA code) under which the sweep,
the attachments, the votes and the download's journal broke. The cutover these plugins need is narrower, and this
runs it on the core's own server: the core registers no `/hoa` or `/home` page, and keeps what `CONTRACT` names.
Every route of both pages then answers, a POST's command reaches the journal, and each core part a plugin route
still runs through reads the same state the plugin's copy writes.
"""

from __future__ import annotations

import importlib
import io
import json
import re
import sys
import tempfile
import time
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from tests.test_pages import PACK, PLUGINS, ROOT, core_without_ours, entries

if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.insert(0, str(PACK / "dashboard" / "tests"))

import sd_dashboard  # noqa: E402
from sd_dashboard import command_journal, places, sweep, v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402
from sd_db import runner_exec  # noqa: E402
# Modules, not their cases: unittest runs a case it finds by name here.
import test_v2_briefs  # type: ignore[import-not-found]  # noqa: E402
import test_v2_decide_queue  # type: ignore[import-not-found]  # noqa: E402
from test_workflow_actions import BrowserSession  # type: ignore[import-not-found]  # noqa: E402

#: What the core keeps for these routes after the cutover, and the item that lets it go. README.md lists the same.
CONTRACT = {
    "the journal's rows (command_journal)": "sd:13737",
    "the raw upload staging at /api/<prefix>/attach/file (server)": "sd:13737",
    "the Settings rows home-map.js writes through /api/settings/row": "sd:13737",
    "the hoa area and its open items (places)": "sd:13737",
}
#: What the core keeps for good: the tables the plugins' own stores (sd:13736) read and write.
KEPT = "The core also keeps the `vote` and `home_asset` tables for good"


def lib(prefix: str, name: str):
    return importlib.import_module(f"sd_plugin_pages_{prefix}.lib.{name}")


class Plugged(BrowserSession):
    """The core as sd:11260 leaves it, with both plugins installed."""

    def setUp(self):
        super().setUp()
        # The core as sd:11260 leaves it: no HOA or Home page of its own, so the plugins' routes collide with none.
        self.enterContext(mock.patch.object(v2, "CORE", core_without_ours()))
        self.addCleanup(plugins.install, [])
        plugins.install(entries())
        self.assertEqual(plugins.SKIPPED, [])
        self.pages = {page.routes[0]: page for page in v2.registry.PAGES if page.routes[0] in ("/hoa", "/home", "/koi")}

    def get(self, path):
        return self.request(path, headers={"Cookie": self.cookie})


class TheCutover(Plugged):
    def test_the_core_itself_serves_neither_page(self):
        self.assertEqual({route for page in v2.CORE for route in page.routes} & {"/hoa", "/home"}, set())
        self.assertEqual(sorted(self.pages), ["/hoa", "/home", "/koi"])
        for route, page in self.pages.items():
            self.assertTrue(page.html.startswith(str(ROOT)), f"{route} is the plugin's page")

    def test_each_page_and_its_files_serve(self):
        for prefix, (section, routes) in PLUGINS.items():
            status, _, body = self.get(routes[0])
            self.assertEqual(status, 200, routes[0])
            names = re.findall(rf'/ui/({prefix}/[^"?]+)\?v=', body)
            self.assertTrue(names, f"{routes[0]} links its own files")
            for name in names:
                with self.subTest(name=name):
                    self.assertEqual(self.request(f"/ui/{name}")[0], 200)
            self.assertEqual(v2.SECTIONS[section], routes[0])

    def core_page(self, case):
        """One of the core's own page tests, set up to run its page on rows this test names."""
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        return case

    def test_an_area_pages_links_open_that_areas_rows_and_no_others(self):
        """Review of sd:16140: a core before sd-workflow sd:15783 opened Ideas and Followups on every area, and Briefs on
        the last 7 days. Each link runs its page's script on the core under test, so this change cannot land before that one."""
        for route in ("/hoa", "/home", "/mezmo"):
            area, text = route[1:], (ROOT / f"{route[1:]}/pages/{route[1:]}.html").read_text(encoding="utf-8")
            links = [urlsplit(href) for href, pick in re.findall(r'<a href="([^"]+)" data-area-pick="([^"]*)">', text) if pick == area]
            pick = f"window.SHELL_AREAS = [{{ id: '{area}', label: 'Area' }}]; window.shell.view.areaSet('{area}'); await flush();\n"
            views = [link.fragment.removeprefix("view=") for link in links if link.path == "/decide"]
            self.assertEqual(views, ["ideas", "followups"])
            for view in views:
                with self.subTest(page=route, link=view):
                    case = self.core_page(test_v2_decide_queue.TheQueues("run_page"))
                    for row in case.doc["rows"]:
                        row["place"] = area if row["id"] in (case.old, case.late) else "personal"
                    out = case.run_page(f"VIEW = '{view}'; {pick}R.on = [].concat(window.PAGE_AREAS);"
                                        "R.html = ['idea-card', 'owe-list', 'owed-list'].map(id => ELS[id].html).join('');")
                    self.assertIn(view, out["R"]["on"], "the core offers no Area pick on this view")
                    self.assertEqual(out["counts"][view], 1)
                    self.assertIn({"ideas": "The oldest idea", "followups": "Reply about the date"}[view], out["R"]["html"])
                    self.assertNotIn("Send the notes", out["R"]["html"])
            with self.subTest(page=route, link="briefs"):
                case = self.core_page(test_v2_briefs.TheScript("run_page"))
                first, *others = case.page_doc["briefs"]
                old = {**first, "id": "2020-01-02 - Old Brief", "subj": "2020-01-02 - Old Brief", "item": 9999, "day": "2020-01-02", "at": None, "area": area}
                case.page_doc["briefs"] = [{**first, "area": area}, *({**brief, "area": "personal"} for brief in others), old]
                query = next(link.query for link in links if link.path == "/briefs")
                rows = case.run_page(pick + "R.rows = ELS.rows.html;", search=f"?{query}")["R"]["rows"]
                self.assertEqual([brief["id"] for brief in case.page_doc["briefs"] if brief["id"] in rows], [first["id"], old["id"]])

    def test_every_read_answers(self):
        """No read is a 404 (a route the server lost) or a 500 (code the cutover broke); an id it does not know is a 4xx."""
        lost = self.get("/api/hoa/no-such-route")
        self.assertEqual(lost[0], 404)
        for route, page in self.pages.items():
            for api in page.api:
                if api.read is None:
                    continue
                path = api.path or api.example
                query = {"/attachments": "?asset=1", "/attachments/picture": "?id=abcdefghij"}
                path += next((value for end, value in query.items() if path.endswith(end)), "")
                with self.subTest(path=path):
                    status, _, body = self.get(path)
                    self.assertNotEqual(status, 500, body[:300])
                    # A 404 is the route's own (the aerial with no address set), never the server's for a lost route.
                    self.assertNotEqual((status, body), (404, lost[2]), "the server lost the route")
                    if status == 200 and not path.endswith(("/aerial", "/picture")):
                        json.loads(body)

    def test_every_write_reaches_its_own_checks(self):
        """An empty POST is refused by the route's own code, a 4xx with its reason: never a 404 or a 500."""
        for route, page in self.pages.items():
            for api in page.api:
                if api.write is None:
                    continue
                with self.subTest(path=api.path):
                    status, _, body = self.post(api.path, {"no-such-field": 1})
                    self.assertIn(status, (400, 409, 422, 503), body)
                    self.assertTrue(body.get("error"), body)

    def test_the_sweep_and_the_download_start_through_the_plugin_and_reach_the_journal(self):
        """With no hoa repo, each refuses by the plugin's own check; the journal has the route, so a start is recorded."""
        status, _, body = self.post("/api/hoa/sweep", {})
        self.assertEqual((status, "No repo named hoa" in body["error"]), (400, True), body)
        status, _, body = self.post("/api/hoa/download", {"source": "mission"})
        self.assertEqual((status, "No repo named hoa" in body["error"]), (400, True), body)
        commands = (*command_journal.COMMANDS, *(entry for page in v2.registry.PAGES for entry in page.commands))
        runs = {command.pattern: command.run for command in commands}
        for path in ("/api/hoa/sweep", "/api/hoa/download"):
            self.assertIsInstance(runs[path], command_journal.Settle)  # the plugin's own reader
        for path in ("/api/hoa/attach", "/api/home/attach", "/api/hoa/phone/plan", "/api/hoa/phone/redeploy"):
            self.assertIn(path, runs, f"the journal names {path}")

    def test_the_upload_staging_takes_what_the_plugins_attach(self):
        """`/api/<prefix>/attach/file` is the core's raw route (`CONTRACT`); each page declares its bounds."""
        for prefix in ("hoa", "home"):
            status, _, body = self.post(f"/api/{prefix}/attach/file", {})
            self.assertEqual(status, 415, body)  # the staging route itself: it wants the file's bytes, not JSON

    def test_a_vote_is_written_and_read_back(self):
        """The plugin's own vote store (sd:13736) on the core's table; with no hoa repo, the write names that."""
        status, _, body = self.get("/api/hoa/votes")
        self.assertEqual((status, json.loads(body)["state"]), (200, "unknown"), body)
        status, _, body = self.post("/api/hoa/vote", {"key": "CI-9", "revision": None, "fields": {"title": "Reserve study"}})
        self.assertEqual((status, body["error"].startswith("No vote written")), (400, True), body)
        self.repo("/repos/hoa")
        fields = {"topic": "Reserve study", "votes": "Ada, Ben Yes; Cy No", "outcome": "pending: café <b>"}
        status, _, body = self.post("/api/hoa/vote", {"key": "CI-9", "revision": None, "fields": fields})
        self.assertEqual(status, 200, body)
        status, _, body = self.post("/api/hoa/vote", {"key": "CI-9", "revision": None, "fields": fields})
        self.assertEqual(status, 400, body)  # a second add of the key writes nothing
        read = json.loads(self.get("/api/hoa/votes")[2])
        self.assertEqual([(row["key"], row["revision"], row["state"], row["tally"], row["outcome"]) for row in read["rows"]],
                         [("CI-9", 1, "open", {"Ada": "yes", "Ben": "yes", "Cy": "no"}, "pending: café <b>")])
        status, _, body = self.post("/api/hoa/vote", {"key": "CI-9", "revision": 1, "fields": {"outcome": "adopted"}})
        self.assertEqual(status, 200, body)
        status, _, body = self.post("/api/hoa/vote", {"key": "CI-9", "revision": 1, "fields": {"outcome": "failed"}})
        self.assertEqual(status, 409, body)  # stale: the vote is at revision 2
        stored = self.connection.execute("SELECT revision, state, outcome FROM vote WHERE key = 'CI-9'").fetchall()
        self.assertEqual([tuple(row) for row in stored], [(2, "closed", "adopted")])

    def test_an_areas_repos_key_places_its_checkouts_in_the_area(self):
        """sd:16420: the core reads each area plugin's `repos` key through its manifest, so a key it does not declare places nothing."""
        named = {"hoa": "/srv/hoa-*", "home": "/srv/house, /srv/garden", "mezmo": "/srv/example"}

        def declared(module, name, prefix):
            self.assertEqual((module, name), ("sd_main_config", "config_values"))
            keys = json.loads((ROOT / prefix / "sd-plugin.json").read_text(encoding="utf-8")).get("config", {})
            if "repos" in keys:
                self.assertIsNotNone(re.fullmatch(keys["repos"]["pattern"], named[prefix]))
                self.assertIsNone(re.fullmatch(keys["repos"]["pattern"], " ,"))
            return {key: {**entry, "value": named[prefix] if key == "repos" else None} for key, entry in keys.items()}

        self.enterContext(mock.patch.object(sd_dashboard, "pack_call", declared))
        self.enterContext(mock.patch.object(places, "_REPOS", {"at": float("-inf"), "found": {}}))
        area = places.placer(self.connection)
        self.assertEqual({repo: area(repo=repo) for repo in ("/srv/hoa-water", "/srv/house", "/srv/garden", "/srv/example", "/srv/hoa", "/srv/houses")},
                         {"/srv/hoa-water": "hoa", "/srv/house": "home", "/srv/garden": "home", "/srv/example": "mezmo",
                          "/srv/hoa": "personal", "/srv/houses": "personal"})

    def test_a_home_asset_is_saved_read_and_deleted(self):
        """The plugin's own home_asset store (sd:13736) on the core's table, through the Map's routes."""
        asset = {"kind": "pond", "name": "Pond", "geometry": {"type": "Point", "coordinates": [1, 2]}, "fields": {}}
        status, _, body = self.post("/api/home/asset", asset)
        self.assertEqual(status, 200, body)
        status, _, refused = self.post("/api/home/asset", {**asset, "kind": "no-such-kind"})
        self.assertEqual(status, 400, refused)
        read = json.loads(self.get("/api/home/map")[2])
        self.assertEqual([(row["id"], row["kind"], row["geometry"]) for row in read["assets"]],
                         [(body["id"], "pond", {"type": "Point", "coordinates": [1.0, 2.0]})])
        self.assertEqual(self.post("/api/home/asset/delete", {"id": body["id"]})[0], 200)
        self.assertEqual(self.post("/api/home/asset/delete", {"id": body["id"]})[0], 404)
        self.assertEqual(self.connection.execute("SELECT count(*) FROM home_asset").fetchone()[0], 0)

    def test_the_readme_names_the_cutover_and_each_part_the_core_keeps(self):
        """The documents named a cutover that deletes what the plugins run through; README.md names this one."""
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        self.assertIn("## Cutover", (ROOT / "README.md").read_text(encoding="utf-8"))
        for part, item in CONTRACT.items():
            with self.subTest(part=part):
                self.assertIn(f"{part}: {item}", readme)
        self.assertNotIn("which sd:11260 deletes", readme)
        self.assertIn(KEPT, readme)
        self.assertNotIn("sd_db.votes, sd_db.assets", readme)

    def test_the_settings_rows_the_map_reads_are_declared(self):
        """The Settings rows the Map's code reads are rows the Home page declares, so the core keeps them."""
        declared = {entry.key for entry in self.pages["/home"].settings}
        self.assertIn(lib("home", "home_map").EXTENT_KEY, declared)
        self.assertLessEqual(set(lib("home", "home_attach").HOME_SETTINGS), declared)


#: The hoa checkout's `tools/sweep.py`: `run` waits for `release`, then writes the record it holds; `status` prints it.
RUNNER = """import json, pathlib, sys, time
if sys.argv[1:] == ["status", "--json"]:
    record = pathlib.Path("last.json")
    print(record.read_text() if record.exists() else json.dumps({"running": False, "state": "never"}))
    sys.exit(0)
assert sys.argv[1:] == ["run"]
print("sweep: café <b>", flush=True)
for _ in range(600):
    if pathlib.Path("release").exists():
        break
    time.sleep(0.05)
end = pathlib.Path("release").read_text()
now = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
if end:
    pathlib.Path("last.json").write_text(json.dumps({"started": now, "running": False, **json.loads(end)}))
"""


class TheSweep(Plugged):
    """The core runs no hoa sweep (pack sd:14967): the page's own reader ends its record in the journal (sd:15164)."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(command_journal, "watch", lambda *a, **k: None))  # each test polls itself
        self.place = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "hoa"
        (self.place / "tools").mkdir(parents=True)
        (self.place / "tools" / "sweep.py").write_text(RUNNER, encoding="utf-8")
        self.repo(str(self.place))

    def start(self):
        (self.place / "release").unlink(missing_ok=True)
        status, _, body = self.post("/api/hoa/sweep", {})
        self.assertEqual((status, body.get("repo")), (202, str(self.place)), body)
        self.addCleanup((self.place / "release").touch)
        return self.connection.execute("SELECT max(id) FROM note WHERE kind = 'exec'").fetchone()[0]

    def release(self, **end):
        """Let the run write `end` as its record, or none, and wait until it dropped the lock."""
        ready = self.place / "ready"
        ready.write_text(json.dumps(end) if end else "", encoding="utf-8")
        ready.rename(self.place / "release")
        deadline = time.monotonic() + 30
        while sweep.lock_held(sweep.state_dir("hoa")):
            self.assertLess(time.monotonic(), deadline, "the sweep did not end")
            time.sleep(0.05)

    def look(self, note):
        """One poll: the record's exit code and output, or None while it is open."""
        if not command_journal.settle(self.connection, note):
            return None
        read = runner_exec.read_execution(self.connection, note)
        return read["exit_code"], read["output"]

    def test_a_sweep_s_record_ends_as_the_run_did(self):
        for end, code, says in (({"state": "done", "exit": 0}, 0, "hoa sweep done\n"),
                                ({"state": "failed", "exit": 3, "reason": "no mail"}, 3, "hoa sweep failed: no mail\n"),
                                ({"state": "failed", "exit": None}, 1, "hoa sweep failed\n"),
                                ({}, 1, "ended without a record of its own")):
            with self.subTest(end=end):
                (self.place / "last.json").unlink(missing_ok=True)
                note = self.start()
                self.assertIsNone(self.look(note), "it runs, so its record stays open")
                self.release(**end)
                seen = self.look(note)
                self.assertEqual(seen[0], code, seen)
                self.assertIn(says, seen[1])
                self.assertIn("sweep: café <b>", seen[1], "the run's own log")

    def test_a_sweep_never_takes_a_later_sweep_s_end(self):
        """The first ends and the next starts between two polls: the first's outcome is not known, not the next's."""
        first = self.start()
        self.release(state="failed", exit=1)
        lock = sweep.state_dir("hoa") / "lock"
        while sweep._now() == lock.read_text(encoding="utf-8"):  # a start is named to the second
            time.sleep(0.05)
        second = self.start()
        code, text = self.look(first)
        self.assertEqual(code, command_journal.UNKNOWN)
        self.assertIn("another hoa sweep has started since", text)
        self.assertIsNone(self.look(second))
        self.release(state="done", exit=0)
        self.assertEqual(self.look(second)[0], 0)

    def test_a_record_the_older_core_wrote_ends_and_a_failed_read_ends_none(self):
        note = self.start()
        body = json.loads(self.connection.execute("SELECT body FROM note WHERE id = ?", (note,)).fetchone()[0])
        body["run"] = {"kind": "sweep", "realm": "hoa", **{key: body["run"][key] for key in ("started", "repo")}}
        self.connection.execute("UPDATE note SET body = ? WHERE id = ?", (json.dumps(body), note))
        self.connection.commit()
        self.release(state="done", exit=0)
        (self.place / "last.json").rename(self.place / "kept.json")
        (self.place / "last.json").write_text("not a record", encoding="utf-8")
        with redirect_stderr(io.StringIO()) as said:
            self.assertIsNone(self.look(note))
        self.assertIn("printed no record", said.getvalue())
        (self.place / "kept.json").rename(self.place / "last.json")
        self.assertEqual(self.look(note)[0], 0)


#: What each plugin page declares for the core (pack sd:13737), as the core page did.
COMMANDS = {"/hoa": ["/api/hoa/sweep", "/api/hoa/download", "/api/hoa/phone/plan", "/api/hoa/phone/redeploy",
                     "/api/hoa/attach"], "/home": ["/api/home/attach"], "/koi": []}
UPLOADS = {"/hoa": ["/api/hoa/attach/file"], "/home": ["/api/home/attach/file"], "/koi": []}
SETTINGS = {"/hoa": ["dashboard.hoa_thresholds"],
            "/home": ["dashboard.home_map", "dashboard.home_map_extent", "dashboard.home_map_locator",
                      "dashboard.home_map_aerial", "dashboard.home_map_sr", "home.drive_folder", "home.google_account"],
            # Koi is a plugin of its own (sd:15772): the pond's water scripts are its row.
            "/koi": ["dashboard.koi_water"]}
#: Its Run actions and raw routes (pack sd:14967).
ACTIONS = {"/hoa": [], "/home": ["home.sensor_read"], "/koi": []}
RAW = {"/hoa": [], "/home": ["/home/assistant"], "/koi": []}


class TheDeclarations(Plugged):
    """Pack sd:13737 moved the journal's commands, the upload routes and the Settings rows onto `Page`: a page that
    declares none loses them at the cutover. Each plugin page declares what the core page did."""

    def test_each_page_declares_its_commands_uploads_and_settings(self):
        for route, page in self.pages.items():
            with self.subTest(route=route):
                self.assertEqual([entry.pattern for entry in page.commands], COMMANDS[route])
                self.assertEqual([entry.path for entry in page.uploads], UPLOADS[route])
                self.assertEqual([entry.key for entry in page.settings], SETTINGS[route])
                self.assertEqual([entry.name for entry in page.actions], ACTIONS[route])
                self.assertEqual([entry.path for entry in page.raw], RAW[route])
                for upload in page.uploads:
                    own = lib(route[1:], f"{route[1:]}_attach")
                    self.assertEqual((upload.suffixes, upload.limit), (own.SUFFIXES, own.UPLOAD_BYTES))

    def test_each_setting_checks_its_text(self):
        """A good text has no problem; a bad one, with markup and non-ASCII, names one."""
        bad = {"dashboard.hoa_thresholds": "tank|sideways|<b>é</b>", "dashboard.koi_water": "no bar here é",
               "dashboard.home_map_extent": "1,2", "dashboard.home_map": ""}
        good = {"dashboard.hoa_thresholds": "tank|below|3", "dashboard.home_map_extent": "200,800,200,200"}
        settings = {entry.key: entry for page in self.pages.values() for entry in page.settings}
        for key, text in bad.items():
            with self.subTest(key=key, text=text):
                self.assertTrue(settings[key].problems(text))
        for key, text in good.items():
            with self.subTest(key=key, text=text):
                self.assertEqual(settings[key].problems(text), [])
        self.assertIsNone(re.fullmatch(settings["home.drive_folder"].pattern, "../x"))

    def test_a_download_record_ends_by_the_plugins_reader(self):
        """The download's journal reader is the plugin's; a record of a source it does not know ends unknown."""
        run = next(entry.run for entry in self.pages["/hoa"].commands if entry.pattern == "/api/hoa/download")
        self.assertIsNone(run.handle({"started": 7}, {"target": "mission"}))
        self.assertEqual(run.handle({"started": "2026-12-16T08:00:00Z"}, {"target": "mission"}),
                         {"started": "2026-12-16T08:00:00Z", "source": "mission"})
        code, text = run.look({"started": "2026-12-16T08:00:00Z", "source": "no-such\nsource"})
        self.assertEqual(code, command_journal.UNKNOWN, text)
