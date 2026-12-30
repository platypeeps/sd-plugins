"""Mezmo's experiments (sd:5296; the Research plugin's until sd:15772): a research checkout tied to a row of the team's
experiments database.

What this slice promises: each run's argv allows exactly its tools and denies none of them; a run starts only under the
one lock and writes nothing when refused; a list run replaces the cache only with rows it could read; a draft leaves a
draft the page can show, with its SHA-256; an apply starts only while that draft, the link and the settings still hold,
and never twice; and each stop between an apply's steps leaves state the next apply finishes or refuses (the design's
failure table). The link is the checkout's repo declaration of kind `experiment`; until the pack knows that kind,
attach says so and every checkout reads "not linked".

No test calls claude, Notion or Drive: `realm_sweep.ask` is a fake that writes what a model run would leave, and the
spawned runner is a stub. The pack's `DECLARATION_KINDS` gains `experiment` where a test needs the pack change.

The Experiments view (pack sd:5525, sd:15772) is `experiments.js`, which `TheScript` runs under JavaScriptCore
(osascript) against the stand-in page and shell `test_v2_tasks` uses, as the Research page's script runs. It reads the
Research plugin's board, so the board here is one `research_screen.document` builds.
"""

from __future__ import annotations

import fcntl
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

from tests.mezmo_support import PACK, PLUGIN, Plugged, loaded, page, screens  # first: it puts the core on the path
from tests.research_support import screens as research  # the Research plugin reads the briefs this view lists
from sd_dashboard import realm_sweep, sweep
from sd_db import connect, repos, writes
from support import NOW, ScreenCase  # type: ignore[import-not-found]
from test_v2_registry import api_paths  # type: ignore[import-not-found]
from test_v2_tasks import MARKUP_JS, SHELL, STAND_IN  # type: ignore[import-not-found]
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]
from test_workflow_actions import BrowserSession  # type: ignore[import-not-found]

EXPERIMENTS_JS = (PLUGIN / "pages" / "static" / "experiments.js").read_text(encoding="utf-8")
MEZMO_HTML = (PLUGIN / "pages" / "mezmo.html").read_text(encoding="utf-8")


SOURCE = "0000000a-0000-4000-8000-000000000001"
OTHER = "0000000b-0000-4000-8000-000000000002"
PAGE = "1" * 32
PAGE2 = "2" * 32
#: The spawned runner: it exits at once, or waits for `release` beside the state folder when `hold` is there.
STUB = r'''import pathlib, sys, time
state = pathlib.Path(sys.argv[2]).parent.parent
if (state / "hold").exists():
    for _ in range(400):
        if (state / "release").exists():
            break
        time.sleep(0.05)
'''
ROWS = [{"page": PAGE, "url": "https://example.test/one", "title": "Span sampling", "stage": "Running",
         "status": "In Progress", "edited": "2026-10-18T09:00:00Z"},
        {"page": PAGE2, "url": "https://example.test/two", "title": "Trace budgets", "stage": "Idea", "status": "Todo",
         "edited": "2026-10-17T09:00:00Z"}]
CREATE = {"title": "Span sampling", "problem": "Sampling drops the spans that matter.", "body": "## Hypothesis\nTail."}
STATUS = {"before": {"section": "## Status\n2026-10-01 started", "status": "Todo"},
          "after": {"section": "## Status\n### 2026-10-19\nRan.\n2026-10-01 started", "status": "In Progress"},
          "entry": "Ran."}
def dead_pid() -> int:
    return int(subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True,
                              text=True, check=True).stdout)


class Case(Plugged, ScreenCase):
    """With the plugin's page registered: the mezmo area is an area only while a page stands for it (`places.placer`)."""

    def setUp(self):
        super().setUp()
        # Resolved: the pack keys a repository by its real path, and macOS tmp is a /var symlink.
        self.root = (Path(self.tmp.name) / "repos").resolve()
        self.alpha = self.root / "research" / "alpha"
        self.alpha.mkdir(parents=True)
        (self.alpha / "research.conf.py").write_text("DOCUMENTS = []\n")
        self.repo(str(self.alpha))
        env = mock.patch.dict(os.environ, {"REPO_ROOT": str(self.root), "SYSTEM_TOOLS_CONFIG": str(Path(self.tmp.name) / "config"),
                                           "XDG_CONFIG_HOME": str(Path(self.tmp.name) / "xdg")})
        env.start()
        self.addCleanup(env.stop)
        runner = mock.patch.object(screens.experiments, "RUNNER", (sys.executable, "-c", STUB))
        runner.start()
        self.addCleanup(runner.stop)
        # The runner's link write opens this fixture database, never the operator's.
        opened = mock.patch.object(screens.experiments, "_connect", lambda: connect(self.path))
        opened.start()
        self.addCleanup(opened.stop)
        writes.set_setting(self.connection, screens.experiments.SOURCE_KEY, f"collection://{SOURCE}")
        # The checkouts under research/ are the mezmo area's, as the operator's realm rows place them.
        writes.set_setting(self.connection, "dashboard.realms", f"realm|mezmo|Mezmo|{self.root}/research/*\n")
        self.state = screens.experiments.state_dir()

    def knows(self):
        """The pack change (pack sd:5302): `experiment` is a `DECLARATION_KINDS` entry, also on a pack before it."""
        patch = mock.patch.object(repos, "DECLARATION_KINDS", (*repos.DECLARATION_KINDS, "experiment"))
        patch.start()
        self.addCleanup(patch.stop)

    def lacks(self):
        """A pack from before the change: `experiment` is not a declaration kind."""
        patch = mock.patch.object(repos, "DECLARATION_KINDS", tuple(k for k in repos.DECLARATION_KINDS if k != "experiment"))
        patch.start()
        self.addCleanup(patch.stop)

    def post(self, values):
        status, body = screens.experiments.request(values)(self.connection)
        for _ in range(200):
            if not sweep.lock_held(self.state):
                break
            time.sleep(0.05)
        return status, body

    def cache(self, source=SOURCE, rows=ROWS):
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "experiments.json").write_text(json.dumps({"read": "2026-10-19T10:00:00+00:00", "source": source, "rows": rows}))

    def link(self, page=PAGE):
        self.knows()
        repos.set_declaration(self.connection, self.alpha, "experiment", {"page": page, "data_source": SOURCE})

    def model(self, run, files=None, last="RESULT: ok", code=0, locked=True):
        """The run as the runner does it, holding the lock as `spawn` hands it over, with a fake model that leaves
        `files` in its folder."""
        seen = {}

        def ask(argv, cwd, timeout, out, keep=(), plugin=None):
            self.assertEqual(plugin, "mezmo", "the run is in no plugin's budget")
            seen["argv"], seen["keep"] = argv, keep
            for name, value in (files or {}).items():
                (Path(cwd) / name).write_text(value if isinstance(value, str) else json.dumps(value))
            return (realm_sweep.EXIT_OK if code == 0 and last == "RESULT: ok" else realm_sweep.EXIT_ERROR), last, []

        with open(self.state / "lock", "a+", encoding="utf-8") as lock, mock.patch.object(realm_sweep, "ask", ask):
            if locked:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.lock = lock.fileno()
            screens.experiments.run(self.state / "runs" / run, io.StringIO(), io.StringIO())
        self.seen = seen
        return json.loads((self.state / "runs" / run / "record.json").read_text())

    def draft(self, action, body, **more):
        status, started = self.post({"verb": "draft", "project": "research/alpha", "action": action, **more})
        self.assertEqual(status, 202, started)
        record = self.model(started["run"], {"draft.json": body})
        self.assertEqual(record["state"], "done", record)
        return started["run"], record["fingerprint"]

    def apply(self, run, fingerprint, recreate=False):
        return self.post({"verb": "apply", "run": run, "fingerprint": fingerprint, "recreate": recreate})

    def prompt(self, run):
        asked = json.loads((self.state / "runs" / run / "request.json").read_text())
        return screens.experiments.prompt(asked, self.state / "runs" / run)

    def held(self):
        return (repos.declarations(self.connection, self.alpha) or {}).get("experiment")


class TheTools(Case):
    def test_each_run_allows_its_own_tools_and_denies_none_of_them(self):
        folder = Path("/state/runs/x")
        for (verb, action), mcp in screens.experiments.MCP.items():
            asked = {"verb": verb, "action": action, "checkout": "/repos/research/alpha"}
            allowed, denied = screens.experiments.tools(asked, folder)
            with self.subTest(run=(verb, action)):
                self.assertEqual(set(allowed) & set(denied), set())
                self.assertEqual([t for t in allowed if t.startswith("mcp__")], list(mcp))
                self.assertIn("Bash", denied)
                self.assertNotIn("Edit", allowed)
                # Read and Write reach the run folder; a draft also reads its checkout.
                # Claude Code matches only Edit(path) rules for Write; it ignores a Write(path) rule (sd:5751).
                self.assertIn("Edit(//state/runs/x/**)", allowed)
                self.assertEqual([t for t in allowed if t.startswith("Write")], [])
                self.assertEqual("Read(//repos/research/alpha/**)" in allowed, verb == "draft")
        # realm_sweep.DENIED denies the Notion writers; each apply allows its own and still denies the rest.
        allowed, denied = screens.experiments.tools({"verb": "apply", "action": "status"}, folder)
        self.assertIn("mcp__notion__notion-update-page", allowed)
        self.assertIn("mcp__notion__notion-create-pages", denied)
        self.assertIn("mcp__notion__notion-move-pages", denied)

    def test_every_run_reads_notion_pages_as_outside_text(self):
        """sd:12599. A run fetches Notion pages itself: its appended system prompt carries the shared rule."""
        from sd_db import untrusted

        for verb, action in screens.experiments.MCP:
            argv = screens.experiments.claude_argv({"verb": verb, "action": action, "checkout": "/c"}, Path("/s/runs/x"), "p")
            with self.subTest(run=(verb, action)):
                self.assertIn(untrusted.RULE, argv[argv.index("--append-system-prompt") + 1])

    def test_each_run_loads_its_one_server_alone(self):
        # Every run loads notion; strict, so no claude.ai connector competes with the granted tools: the first draft called the claude.ai Notion fetch and was refused (sd:5751).
        for verb, action in screens.experiments.MCP:
            argv = screens.experiments.claude_argv({"verb": verb, "action": action, "checkout": "/c"},
                                  Path("/s/runs/x"), "p")
            with self.subTest(run=(verb, action)):
                self.assertIn("--strict-mcp-config", argv)
                self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
                servers = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]
                self.assertEqual(list(servers), ["notion"])


class TheStart(Case):
    def test_a_second_start_while_a_run_holds_the_lock_is_refused_and_writes_no_run(self):
        self.state.mkdir(parents=True)
        (self.state / "hold").touch()
        status, first = screens.experiments.request({"verb": "list"})(self.connection)
        self.assertEqual(status, 202, first)
        status, second = screens.experiments.request({"verb": "list"})(self.connection)
        self.assertEqual(status, 409, second)
        self.assertIn("An experiments run is already running", second["error"])
        self.assertEqual([p.name for p in (self.state / "runs").iterdir()], [first["run"]])
        doc = screens.experiments.document(self.connection)
        self.assertTrue(doc["running"])
        self.assertEqual(doc["runs"][0]["state"], "running")
        (self.state / "release").touch()
        for _ in range(200):
            if not sweep.lock_held(self.state):
                break
            time.sleep(0.05)
        # The stub wrote no record: once the lock is free, the run reads failed, naming the start log.
        run = screens.experiments.document(self.connection)["runs"][0]
        self.assertEqual(run["state"], "failed")
        self.assertIn("start.log", run["reason"])

    def test_the_model_run_inherits_the_lock_and_a_runner_without_it_refuses(self):
        status, started = self.post({"verb": "list"})
        self.model(started["run"], {"rows.json": ROWS})
        self.assertEqual(self.seen["keep"], (self.lock,))
        # A runner killed mid-run leaves its model run holding the lock: the run reads running, and nothing starts.
        realm_sweep.write_record(self.state / "runs" / started["run"] / "record.json", {"state": "running", "pid": dead_pid()})
        with open(self.state / "lock", "a+", encoding="utf-8") as writer:
            fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run = screens.experiments.document(self.connection)["runs"][0]
            self.assertEqual((run["state"], "still holds the lock" in run["reason"]), ("running", True))
            self.assertEqual(screens.experiments.request({"verb": "list"})(self.connection)[0], 409)
        # Started by hand, outside the lock, the runner refuses before the model runs.
        os.unlink(self.state / "lock")
        status, started = self.post({"verb": "list"})
        os.unlink(self.state / "lock")
        record = self.model(started["run"], {"rows.json": ROWS}, locked=False)
        self.assertNotIn("argv", self.seen)
        self.assertIn("holds no experiments lock", record["reason"])

    def test_an_unset_data_source_refuses_every_run_naming_it_and_an_unread_one_is_unknown(self):
        writes.set_setting(self.connection, screens.experiments.SOURCE_KEY, None)
        status, body = self.post({"verb": "list"})
        self.assertEqual(status, 409)
        self.assertIn("sd.notion_experiments is not set", body["error"])
        self.assertFalse((self.state / "runs").exists())
        with mock.patch.object(writes, "read_settings", side_effect=OSError("disk gone")):
            status, body = self.post({"verb": "list"})
        self.assertEqual(status, 409)
        self.assertIn("did not read", body["error"])
        self.assertNotIn("not set", body["error"])

    def test_a_deck_draft_is_refused_as_an_unknown_action_and_starts_no_run(self):
        self.link()
        with self.assertRaises(ValueError) as caught:
            screens.experiments.request({"verb": "draft", "project": "research/alpha", "action": "deck"})
        self.assertIn("action is one of create, status.", str(caught.exception))
        self.assertFalse((self.state / "runs").exists())

    def test_the_post_takes_only_its_fields(self):
        for values in ({"verb": "drop"}, {"verb": "list", "page": PAGE}, {"verb": "draft", "project": "p", "action": "create"},
                       {"verb": "draft", "project": "p", "action": "status", "description": "x"},
                       {"verb": "attach", "project": "p", "page": "nope"}, {"verb": "apply", "run": "x", "fingerprint": "y"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                screens.experiments.request(values)


class TheList(Case):
    def test_a_list_run_replaces_the_cache_and_a_bad_one_keeps_the_old(self):
        status, started = self.post({"verb": "list"})
        self.assertEqual(status, 202, started)
        record = self.model(started["run"], {"rows.json": ROWS})
        self.assertEqual(record["state"], "done")
        cache = screens.experiments.document(self.connection)["cache"]
        self.assertEqual((cache["source"], cache["current"], [r["page"] for r in cache["rows"]]), (SOURCE, True, [PAGE, PAGE2]))
        self.assertIn("notion-search", self.seen["argv"][2])
        for bad in ("[1", json.dumps([{"title": "no page"}])):
            status, started = self.post({"verb": "list"})
            record = self.model(started["run"], {"rows.json": bad})
            self.assertEqual(record["state"], "failed")
            self.assertEqual([r["page"] for r in screens.experiments.document(self.connection)["cache"]["rows"]], [PAGE, PAGE2])
        status, started = self.post({"verb": "list"})
        self.assertEqual(self.model(started["run"], {"rows.json": ROWS}, last="RESULT: failed, 2: notion down")["state"], "failed")


class TheAttach(Case):
    def test_attach_takes_only_a_listed_page_from_the_current_source(self):
        self.knows()
        status, body = self.post({"verb": "attach", "project": "research/alpha", "page": PAGE})
        self.assertEqual(status, 400)
        self.assertIn("refresh it first", body["error"])
        self.cache(source=OTHER)
        status, body = self.post({"verb": "attach", "project": "research/alpha", "page": PAGE})
        self.assertEqual(status, 400)
        self.cache()
        status, body = self.post({"verb": "attach", "project": "research/alpha", "page": "3" * 32})
        self.assertEqual(status, 400)
        self.assertIn("not in the experiments list", body["error"])
        self.assertIsNone(self.held())
        status, body = self.post({"verb": "attach", "project": "research/alpha", "page": PAGE})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.held(), {"page": PAGE, "data_source": SOURCE, "url": "https://example.test/one",
                                       "title": "Span sampling"})
        self.assertEqual(screens.experiments.document(self.connection, "research/alpha")["link"]["page"], PAGE)

    def test_attach_over_a_link_that_moved_since_the_read_is_stale(self):
        self.link(PAGE2)
        self.cache()
        status, body = self.post({"verb": "attach", "project": "research/alpha", "page": PAGE, "replaces": None})
        self.assertEqual(status, 409)
        self.assertTrue(body["stale"])
        status, body = self.post({"verb": "attach", "project": "research/alpha", "page": PAGE, "replaces": PAGE2})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["before"]["page"], PAGE2)

    def test_the_document_lists_every_linked_checkout_and_a_relink_that_names_its_link_is_taken(self):
        """A linked checkout with no status brief has no other way onto the page: the list is read for no project too."""
        for key in ("research/beta", "group/gamma"):
            (self.root / key).mkdir(parents=True)
            (self.root / key / "research.conf.py").write_text("DOCUMENTS = []\n")
            self.repo(str(self.root / key))
        self.knows()
        writes.set_setting(self.connection, "dashboard.realms", f"realm|mezmo|Mezmo|{self.root}/group/*\n")  # gamma is the mezmo area's
        repos.set_declaration(self.connection, self.root / "group" / "gamma", "experiment", {"page": PAGE, "data_source": SOURCE})
        self.cache()
        for asked in ("", "research/alpha"):
            with self.subTest(project=asked):
                links = screens.experiments.document(self.connection, asked)["links"]
                self.assertEqual({key: link["page"] for key, link in links.items()}, {"group/gamma": PAGE})
        status, body = self.post({"verb": "attach", "project": "group/gamma", "page": PAGE2, "replaces": links["group/gamma"]["page"]})
        self.assertEqual((status, body["before"]["page"]), (200, PAGE), body)
        self.assertEqual(screens.experiments.document(self.connection)["links"]["group/gamma"]["page"], PAGE2)

    def test_a_pack_without_the_kind_reads_not_linked_and_attach_says_to_update_it(self):
        self.lacks()
        self.cache()
        doc = screens.experiments.document(self.connection, "research/alpha")
        self.assertEqual((doc["link"], doc["link_error"]), (None, ""))
        status, body = self.post({"verb": "attach", "project": "research/alpha", "page": PAGE})
        self.assertEqual(status, 409)
        self.assertIn("does not know the experiment declaration yet; update the command pack", body["error"])

    def test_a_declaration_that_does_not_read_refuses_attach_and_is_never_overwritten(self):
        self.knows()
        # Written past the pack's own check, as an older or hand-edited row could hold it.
        self.connection.execute("UPDATE repo SET declarations = ? WHERE path = ?",
                                (json.dumps({"experiment": {"page": "x"}}), str(self.alpha)))
        self.connection.commit()
        self.cache()
        doc = screens.experiments.document(self.connection, "research/alpha")
        self.assertIn("does not read", doc["link_error"])
        status, body = self.post({"verb": "attach", "project": "research/alpha", "page": PAGE})
        self.assertEqual(status, 409)
        self.assertEqual(self.held(), {"page": "x"})

    def test_a_declaration_read_that_fails_is_unknown_never_not_linked(self):
        from sd_db.errors import SdDbError

        with mock.patch.object(repos, "declarations", side_effect=SdDbError("column unreadable")):
            doc = screens.experiments.document(self.connection, "research/alpha")
            status, body = self.post({"verb": "draft", "project": "research/alpha", "action": "status"})
        self.assertEqual((doc["link"], doc["link_error"]), (None, "not read: column unreadable"))
        self.assertEqual(status, 409)
        self.assertIn("not read: column unreadable", body["error"])
        # A store that does not answer is unknown too, never a 500 and never "not linked".
        with mock.patch.object(repos, "declarations", side_effect=sqlite3.OperationalError("database is locked")):
            doc = screens.experiments.document(self.connection, "research/alpha")
        self.assertEqual((doc["link"], doc["link_error"]), (None, "not read: database is locked"))


class TheArea(Case):
    """Closing review of sd:15830: the page's picker lists the mezmo area's checkouts, and the Slides route checks the
    area again at the write. The attach, draft and apply routes checked the checkout and its link, not its area: a
    personal checkout's key reached the draft launcher, which reads that checkout for a work experiment."""

    REFUSED = ("notes/home is not a checkout of the mezmo area (its area is personal): an experiment is linked, drafted "
               "and applied only for a checkout of that area. Nothing was read or written.")

    def setUp(self):
        super().setUp()
        self.home = self.root / "notes" / "home"
        self.home.mkdir(parents=True)
        (self.home / "research.conf.py").write_text("DOCUMENTS = []\n")
        self.repo(str(self.home))

    def test_a_checkout_of_another_area_takes_no_link_and_no_draft(self):
        self.knows()
        self.cache()
        with mock.patch.object(screens.experiments, "spawn", wraps=screens.experiments.spawn) as spawned:
            for values in ({"verb": "attach", "project": "notes/home", "page": PAGE},
                           {"verb": "draft", "project": "notes/home", "action": "create", "description": "Tail sampling"},
                           {"verb": "draft", "project": "notes/home", "action": "status"}):
                with self.subTest(values=values):
                    self.assertEqual(self.post(values), (409, {"error": self.REFUSED}))
        self.assertEqual(spawned.call_count, 0, "no run starts")
        self.assertIsNone((repos.declarations(self.connection, self.home) or {}).get("experiment"))
        self.assertFalse((self.state / "runs").exists())

    def test_a_checkout_of_another_area_is_not_listed_and_its_link_is_not_exported(self):
        """Second reviewer: the GET walked every checkout, so it listed and exported a personal checkout's link."""
        self.link()
        repos.set_declaration(self.connection, self.home, "experiment", {"page": PAGE2, "data_source": SOURCE})
        doc = screens.experiments.document(self.connection, "notes/home")
        self.assertEqual({key: link["page"] for key, link in doc["links"].items()}, {"research/alpha": PAGE})
        self.assertEqual((doc["link"], doc["link_error"]), (None, self.REFUSED))
        self.assertNotIn(PAGE2, json.dumps(doc))
        self.assertEqual(screens.experiments.document(self.connection, "research/alpha")["link"]["page"], PAGE)
        # An area that was not read is not the mezmo area: no link is listed, and the project's own read says why.
        with mock.patch("sd_dashboard.places.placer", return_value=lambda **_: None):
            doc = screens.experiments.document(self.connection, "research/alpha")
        self.assertEqual((doc["links"], doc["link"], doc["link_error"].split(":")[0]),
                         ({}, None, "research/alpha is not a checkout of the mezmo area (its area was not read)"))

    def test_a_run_of_a_checkout_of_another_area_is_not_in_the_answer(self):
        """Second pass over the fixes: the GET filtered `link` and `links` and returned the recent runs whole, so a
        finished run of a checkout that left the area still carried its link and its draft."""
        self.link()
        mine, _ = self.draft("status", STATUS)
        theirs = {"20261019-100000-000001": {"verb": "draft", "action": "create", "project": "notes/home"},
                  "20261019-100001-000001": {"verb": "apply", "action": "create", "project": "notes/home", "page": PAGE2,
                                             "draft": "20261019-100000-000001"},
                  "20261019-100002-000001": {"verb": "apply", "action": "create", "project": "research/gone", "page": PAGE2},
                  "20261019-100003-000001": {"verb": "list"}}
        for stamp, asked in theirs.items():
            folder = self.state / "runs" / stamp
            folder.mkdir(parents=True)
            (folder / "request.json").write_text(json.dumps(asked))
            linked = {"linked": {"page": PAGE2, "url": "https://notion.example.test/pond"}} if "project" in asked else {}
            (folder / "record.json").write_text(json.dumps({"state": "done", **linked}))
            (folder / "draft.json").write_text(json.dumps({"title": "Pond pump", "problem": "p", "body": "b"}))
        for project in ("", "research/alpha", "notes/home"):
            with self.subTest(project=project):
                doc = screens.experiments.document(self.connection, project)
                # The list run names no checkout and stays; a checkout that is gone has no area to read.
                self.assertEqual([run["run"] for run in doc["runs"]], [mine, "20261019-100003-000001"])
                text = json.dumps(doc)
                self.assertEqual([held for held in (PAGE2, "notion.example.test", "Pond pump", "research/gone", *list(theirs)[:3])
                                  if held in text], [])
        # An area that was not read is not the mezmo area: only the run that names no checkout is listed.
        with mock.patch("sd_dashboard.places.placer", return_value=lambda **_: None):
            doc = screens.experiments.document(self.connection)
        self.assertEqual([run["run"] for run in doc["runs"]], ["20261019-100003-000001"])

    def test_a_draft_of_a_checkout_that_left_the_area_is_not_applied(self):
        self.link()
        run, fingerprint = self.draft("status", STATUS)
        work = f"realm|mezmo|Mezmo|{self.root}/research/*\n"
        writes.set_setting(self.connection, "dashboard.realms", f"realm|mezmo|Mezmo|{self.root}/elsewhere/*\n")
        status, body = self.apply(run, fingerprint)
        self.assertEqual((status, body["error"].split(":")[0]),
                         (409, "research/alpha is not a checkout of the mezmo area (its area is personal)"))
        # An area that was not read is not the mezmo area.
        writes.set_setting(self.connection, "dashboard.realms", work)
        with mock.patch("sd_dashboard.places.placer", return_value=lambda **_: None):
            status, body = self.apply(run, fingerprint)
        self.assertEqual((status, body["error"].split(":")[0]),
                         (409, "research/alpha is not a checkout of the mezmo area (its area was not read)"))
        self.assertEqual([p.name for p in (self.state / "runs").iterdir()], [run], "no apply run starts")
        status, started = self.apply(run, fingerprint)
        self.assertEqual(status, 202, started)


class TheDraft(Case):
    def test_a_draft_that_stops_or_ends_without_result_ok_or_a_shaped_draft_fails(self):
        self.link()
        status, started = self.post({"verb": "draft", "project": "research/alpha", "action": "status"})
        self.assertEqual(status, 202, started)
        self.assertEqual(self.model(started["run"], {"draft.json": STATUS}, last="")["state"], "failed")
        status, started = self.post({"verb": "draft", "project": "research/alpha", "action": "status"})
        self.assertEqual(self.model(started["run"], {"draft.json": {**STATUS, "after": {"section": "", "status": "Shipped"}}})["state"], "failed")
        # A run killed mid-way leaves `running` with a dead pid: it reads failed, never running.
        status, started = self.post({"verb": "draft", "project": "research/alpha", "action": "status"})
        realm_sweep.write_record(self.state / "runs" / started["run"] / "record.json", {"state": "running", "pid": dead_pid()})
        run = next(r for r in screens.experiments.document(self.connection)["runs"] if r["run"] == started["run"])
        self.assertEqual(run["state"], "failed")
        self.assertIn("stopped without recording an outcome", run["reason"])

    def test_a_done_draft_shows_its_body_and_hash(self):
        self.link()
        run, fingerprint = self.draft("status", STATUS)
        shown = next(r for r in screens.experiments.document(self.connection)["runs"] if r["run"] == run)
        self.assertEqual((shown["draft"], shown["fingerprint"]), (STATUS, fingerprint))
        self.assertEqual(fingerprint, hashlib.sha256((self.state / "runs" / run / "draft.json").read_bytes()).hexdigest())

    def test_create_takes_a_description_and_refuses_a_linked_project(self):
        status, body = self.post({"verb": "draft", "project": "research/alpha", "action": "create", "description": "Tail sampling"})
        self.assertEqual(status, 202, body)
        self.link()
        status, body = self.post({"verb": "draft", "project": "research/alpha", "action": "create", "description": "Again"})
        self.assertEqual(status, 409)
        self.assertIn("linked already", body["error"])


class TheApply(Case):
    def test_apply_refuses_a_changed_draft_a_moved_link_a_changed_source_and_a_second_apply(self):
        self.link()
        run, fingerprint = self.draft("status", STATUS)
        status, body = self.apply(run, "0" * 64)
        self.assertEqual(status, 409)
        self.assertIn("fingerprint", body["error"])
        repos.set_declaration(self.connection, self.alpha, "experiment", {"page": PAGE2, "data_source": SOURCE})
        status, body = self.apply(run, fingerprint)
        self.assertEqual(status, 409)
        self.assertTrue(body["error"].startswith("page:"), body)
        repos.set_declaration(self.connection, self.alpha, "experiment", {"page": PAGE, "data_source": SOURCE})
        writes.set_setting(self.connection, screens.experiments.SOURCE_KEY, f"collection://{OTHER}")
        status, body = self.apply(run, fingerprint)
        self.assertEqual(status, 409)
        self.assertTrue(body["error"].startswith("source:"), body)
        writes.set_setting(self.connection, screens.experiments.SOURCE_KEY, f"collection://{SOURCE}")
        status, started = self.apply(run, fingerprint)
        self.assertEqual(status, 202, started)
        self.assertEqual(self.model(started["run"], {"out.json": {"page": PAGE, "section": "written", "status": "written"}})["state"], "done")
        status, body = self.apply(run, fingerprint)
        self.assertEqual(status, 409)
        self.assertIn("applied", body["error"])

    def test_a_link_to_another_data_source_refuses_the_draft_and_the_apply(self):
        self.knows()
        repos.set_declaration(self.connection, self.alpha, "experiment", {"page": PAGE, "data_source": OTHER})
        status, body = self.post({"verb": "draft", "project": "research/alpha", "action": "status"})
        self.assertEqual(status, 409)
        self.assertTrue(body["error"].startswith("source:"), body)
        repos.set_declaration(self.connection, self.alpha, "experiment", {"page": PAGE, "data_source": SOURCE})
        run, fingerprint = self.draft("status", STATUS)
        repos.set_declaration(self.connection, self.alpha, "experiment", {"page": PAGE, "data_source": OTHER})
        status, body = self.apply(run, fingerprint)
        self.assertEqual(status, 409)
        self.assertTrue(body["error"].startswith("source:"), body)

    def test_create_stopped_after_out_json_links_from_it_without_a_run(self):
        self.knows()
        run, fingerprint = self.draft("create", CREATE, description="Tail sampling")
        status, started = self.apply(run, fingerprint)
        self.assertEqual(status, 202, started)
        self.assertIn("Linked from research project research/alpha, draft", self.prompt(started["run"]))
        # The model created the row and wrote out.json; the runner was killed before the link.
        folder = self.state / "runs" / started["run"]
        (folder / "out.json").write_text(json.dumps({"outcome": "created", "page": PAGE, "url": "https://example.test/one"}))
        realm_sweep.write_record(folder / "record.json", {"state": "running", "pid": dead_pid()})
        runs = len(list((self.state / "runs").iterdir()))
        status, body = self.apply(run, fingerprint)
        self.assertEqual(status, 200, body)
        self.assertEqual(len(list((self.state / "runs").iterdir())), runs)
        self.assertEqual(self.held(), {"page": PAGE, "data_source": SOURCE, "url": "https://example.test/one", "title": "Span sampling"})

    def test_create_stopped_before_out_json_searches_and_a_miss_is_unknown_that_only_recreate_passes(self):
        self.knows()
        run, fingerprint = self.draft("create", CREATE, description="Tail sampling")
        status, first = self.apply(run, fingerprint)
        self.assertNotIn("notion-search", self.prompt(first["run"]))
        realm_sweep.write_record(self.state / "runs" / first["run"] / "record.json", {"state": "running", "pid": dead_pid()})
        status, second = self.apply(run, fingerprint)
        self.assertEqual(status, 202, second)
        text = self.prompt(second["run"])
        self.assertIn("notion-search", text)
        self.assertIn("create nothing", text)
        self.assertEqual(self.model(second["run"], {"out.json": {"outcome": "unknown"}})["state"], "unknown")
        self.assertIsNone(self.held())
        status, body = self.apply(run, fingerprint)
        self.assertEqual(status, 409)
        self.assertIn("recreate", body["error"])
        status, third = self.apply(run, fingerprint, recreate=True)
        self.assertEqual(status, 202, third)
        self.assertIn("chose to create it again", self.prompt(third["run"]))
        record = self.model(third["run"], {"out.json": {"outcome": "created", "page": PAGE, "url": "https://example.test/one"}})
        self.assertEqual(record["state"], "done", record)
        self.assertEqual(self.held()["page"], PAGE)

    def test_a_create_link_refused_keeps_out_json_for_the_next_apply(self):
        self.lacks()
        run, fingerprint = self.draft("create", CREATE, description="Tail sampling")
        status, started = self.apply(run, fingerprint)
        # The pack does not know the kind yet: the row exists, the link does not; the next apply links it.
        record = self.model(started["run"], {"out.json": {"outcome": "created", "page": PAGE, "url": "https://example.test/one"}})
        self.assertEqual(record["state"], "failed")
        self.assertIn("apply again to link it", record["reason"])
        self.knows()
        status, body = self.apply(run, fingerprint)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.held()["page"], PAGE)

    def test_status_stale_or_another_page_fails_and_a_failed_apply_does_not_block_the_next(self):
        self.link()
        run, fingerprint = self.draft("status", STATUS)
        text = self.prompt(self.apply(run, fingerprint)[1]["run"])
        self.assertIn("before.section", text)
        first = sorted((self.state / "runs").iterdir())[-1].name
        record = self.model(first, {"out.json": {"page": PAGE, "section": "stale", "status": "skipped"}})
        self.assertEqual(record["state"], "failed")
        self.assertIn("stale", record["reason"])
        status, second = self.apply(run, fingerprint)
        self.assertEqual(status, 202, second)
        record = self.model(second["run"], {"out.json": {"page": PAGE2, "section": "written", "status": "written"}})
        self.assertEqual(record["state"], "failed")
        self.assertIn(PAGE2, record["reason"])
        status, third = self.apply(run, fingerprint)
        record = self.model(third["run"], {"out.json": {"page": PAGE, "section": "skipped", "status": "written"}})
        self.assertEqual(record["state"], "done", record)

class TheOlderState(Case):
    def test_a_deck_draft_an_earlier_version_left_is_listed_but_never_applied(self):
        self.link()
        stamp = "20261019-160000-000001"
        folder = self.state / "runs" / stamp
        folder.mkdir(parents=True)
        body = json.dumps({"title": "Span sampling", "slides": []}).encode()
        (folder / "draft.json").write_bytes(body)
        realm_sweep.write_record(folder / "request.json", {"verb": "draft", "action": "deck", "project": "research/alpha",
                                                           "source": SOURCE, "page": PAGE, "account": "operator@example.test"})
        realm_sweep.write_record(folder / "record.json", {"state": "done", "pid": dead_pid()})
        shown = screens.experiments.document(self.connection, "research/alpha")["runs"][0]
        self.assertEqual((shown["run"], shown["action"], shown["state"]), (stamp, "deck", "done"))
        status, refused = self.apply(stamp, hashlib.sha256(body).hexdigest())
        self.assertEqual(status, 409, refused)
        self.assertIn("no longer applies", refused["error"])
        self.assertEqual([p.name for p in (self.state / "runs").iterdir()], [stamp])

    def test_no_state_folder_reads_never_listed_not_linked_and_no_runs(self):
        doc = screens.experiments.document(self.connection, "research/alpha")
        self.assertEqual((doc["cache"], doc["runs"], doc["link"], doc["running"]), (None, [], None, ""))
        self.assertEqual(doc["problems"], {"source": ""})


class TheRoute(Plugged, BrowserSession):
    def test_the_route_answers_before_the_checkout_pattern_and_a_bad_post_is_refused(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Nothing of this machine's: the state, the config and the checkouts' root (the links walk it) are the test's.
        with mock.patch.object(screens.experiments, "state_dir", return_value=Path(tmp.name)), \
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp.name, "REPO_ROOT": tmp.name}):
            status, _, body = self.request("/api/mezmo/experiments", headers={"Cookie": self.cookie})
            self.assertEqual(status, 200, body)
            self.assertEqual(json.loads(body)["runs"], [])
            status, _, body = self.post("/api/mezmo/experiments/act", {"verb": "drop"})
            self.assertEqual(status, 400, body)
            status, _, body = self.post("/api/mezmo/experiments/act", {"verb": "draft", "project": "research/alpha", "action": "deck"})
            self.assertEqual(status, 400, body)
            self.assertIn("action is one of create, status.", body["error"])


class TheRunner(ScreenCase):
    """The Research plugin ran `research_experiments.py`; the Mezmo plugin runs its own file (sd:15772)."""

    def test_the_experiments_runner_is_the_plugins_file_and_imports_as_a_runner(self):
        runner = screens.experiments.RUNNER
        self.assertEqual(runner[-1], str(PLUGIN / "pages" / "lib" / "experiments.py"))
        done = subprocess.run([*runner, "help"], capture_output=True, text=True, timeout=60, check=False,
                              env={**os.environ, "PYTHONPATH": str(PACK / "lib")})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.strip(), "the runner printed its help")
        wrong = subprocess.run([*runner, "no-such-verb"], capture_output=True, text=True, timeout=60, check=False,
                               env={**os.environ, "PYTHONPATH": str(PACK / "lib")})
        self.assertEqual((wrong.returncode, wrong.stderr.strip()), (realm_sweep.EXIT_ERROR, "usage: experiments.py run <run folder>"))

    def test_an_experiment_run_reads_running_done_and_failed(self):
        """The page's own `Settle` reader (`EXPERIMENT`), which the journal runs for a POST to `/api/mezmo/experiments/act`."""
        state = screens.experiments.state_dir()
        reader = page().EXPERIMENT
        self.assertEqual(reader.handle({"run": "r1"}, {}), {"run": "r1"})
        self.assertIsNone(reader.handle({"run": 7}, {}))
        for name, record, code in (("done", {"state": "done"}, 0), ("failed", {"state": "failed", "reason": "no model"}, 1),
                                   ("running", {"state": "running", "pid": os.getpid()}, None)):
            folder = state / "runs" / name
            folder.mkdir(parents=True)
            (folder / "request.json").write_text(json.dumps({"verb": "list"}))
            (folder / "record.json").write_text(json.dumps(record))
            found = reader.look({"run": name})
            if code is None:
                self.assertIsNone(found)
            else:
                self.assertEqual((found[0], found[1].splitlines()[0]),
                                 (code, f"run {name} {record['state']}" + (": no model" if code else "")))


class TheRegistration(ScreenCase):
    """sd:15772: the Mezmo page serves the experiments and Slides routes the Research page served, under its own
    prefix, and tells the journal which POSTs start a run."""

    def test_the_page_registers_its_routes_its_area_and_the_commands_the_journal_records(self):
        pages, assets, _ = loaded()
        (found,) = [entry for entry in pages if entry.routes[0] == "/mezmo"]
        self.assertEqual((found.section, found.routes, tuple(api_paths(found))),
                         ("Mezmo", ("/mezmo",), ("/api/mezmo/experiments", "/api/mezmo/experiments/act", "/api/mezmo/slides", "/api/mezmo/slides/status",
                                                "/api/mezmo/jenkins", "/api/mezmo/readiness")))
        # The page stands for the realm `mezmo`: the rail lists it in place of the realm's built-in page.
        self.assertEqual((found.area.icon, found.area.realm, found.area.group, found.area.under), ("monitor", "mezmo", "", ""))
        self.assertEqual(sorted(name for name in assets if name.startswith("mezmo/")),
                         ["mezmo/experiments.js", "mezmo/jenkins.js", "mezmo/mezmo.css", "mezmo/readiness.js"])
        slides, act = found.commands
        self.assertEqual((slides.pattern, slides.label, slides.run), ("/api/mezmo/slides", "Import to Slides", None))
        self.assertEqual((act.pattern, act.label, act.run), ("/api/mezmo/experiments/act", "Experiments", page().EXPERIMENT))
        # Attach links a checkout in the database and starts nothing; list, draft and apply each start a run.
        self.assertEqual([act.runs({"verb": verb}) for verb in ("attach", "list", "draft", "apply")], [False, True, True, True])


def inner(script: str) -> str:
    """A page script without its `(() => { … })();` wrapper, so a test reaches its functions and its state."""
    head, opened, rest = script.partition("(() => {\n")
    body, closed, tail = rest.rpartition("})();")
    if not (opened and closed) or tail.strip() or not all(line.startswith("//") for line in head.splitlines()):
        raise AssertionError("experiments.js is no longer one wrapped function under its header comment")
    return body


# The stand-in additions experiments.js needs beyond test_v2_tasks: the row in the address, the view shown (VIEW), the
# counts put on the views, the panes opened, and a clearTimeout.
SHELL_MORE = r"""
var ROW = null, VIEW = 'experiments'; window.shell.row = () => ROW; OUT.counts = {}; OUT.panes = []; function clearTimeout() {}
window.shell.openPane = id => OUT.panes.push(id);
window.shell.view = Object.assign({}, window.shell.view, { count: (id, n) => { OUT.counts[id] = n; }, current: () => VIEW });
"""
#: The Experiments view's commands: id, object type, label, key, risk. The three page actions, then a row's own.
COMMANDS = [
    ["experiment.create", "experiments page", "Draft experiment", None, "safe"],
    ["experiment.refresh", "experiments page", "Refresh experiments", None, "safe"],
    ["experiment.link", "experiments page", "Link a project", None, "safe"],
    ["experiment.attach", "experiment", "Attach experiment", None, "safe"],
    ["experiment.status", "experiment", "Draft status update", None, "safe"],
    ["experiment.apply", "experiment", "Apply draft", None, "safe"],
    ["research.deck", "experiment", "Build deck", None, "safe"],
    ["research.slides", "experiment", "Import to Slides", None, "safe"],
]
#: `experiments.document`'s shape for a project with no link, no list and no run.
UNLINKED = {"read": NOW, "running": "", "source": "u", "problems": {"source": ""}, "cache": None, "cache_error": "",
            "runs": [], "runs_error": "", "project": "research/beta", "link": None, "link_error": ""}
READY = {"ready": True, "why": "", "imports": {}}
LISTED = {"read": NOW, "source": "u", "current": True,
          "rows": [{"page": "2" * 32, "title": "Trace budgets", "stage": "Idea", "status": "Todo"}]}


def project(key, label):
    return {"key": key, "label": label, "path": f"~/repos/{key}", "dirs": None, "render": {"s": "ok", "txt": "1 of 1 fresh", "sub": ""},
            "conf": None, "docs": [], "git": None}


class TheScript(ScreenCase):
    """experiments.js against the Research plugin's board and `experiments.document`'s shape. Alpha keeps a stale brief
    with three asks and a deck.json, beta a brief that was not read; gamma keeps none."""

    def setUp(self):
        super().setUp()
        self.doc = research.research_screen.document(now=NOW, backend=lambda *_: {"root": "~/repos", "projects": [
            project("research/alpha", "Alpha"), project("research/beta", "Beta"), project("group/gamma", "Gamma")]})
        rows = {row["key"]: row for row in self.doc["projects"]}
        for row in rows.values():
            row["area"] = "mezmo"  # as the Research plugin's board places each checkout (`research._board`)
        rows["research/alpha"]["experiment"] = {
            "state": "Waiting on review", "tone": "caution", "updated": "2026-08-20", "stale": True,
            "line": "11 pull requests are open.", "error": "", "deck": True, "deck_url": "https://example.test/deck",
            "links": [{"text": "Alpha: execution", "url": "https://example.test/exp/2"}], "built": "",
            "asks": [{"who": "Owners", "what": "Review #1"}, {"who": "Docs", "what": "Review #2"}, {"who": "QA", "what": "Run it"}],
            "asks_total": 3}
        rows["research/beta"]["experiment"] = {"error": "30-brief/BRIEF-status.md exceeds the bounded read size.", "deck": False, "built": ""}

    def answer(self, exp=None, *, doc=None, first="", status="{ run: null }", slides=READY):
        """The page's reads: the Research plugin's board and last deck run, then this plugin's Slides state, experiment
        document (`exp` over `UNLINKED`, for any project) and act route. `first` is `path === … ? […] : ` put before them."""
        return (f"(path, body) => {first}path === '/api/research/page' ? [200, {json.dumps(doc or self.doc)}]"
                f" : path === '/api/research/deck/status' ? [200, {status}]"
                f" : path === '/api/mezmo/slides/status' ? [200, {json.dumps(slides)}]"
                f" : path.startsWith('/api/mezmo/experiments?project=') ? [200, {json.dumps({**UNLINKED, **(exp or {})})}]"
                " : path === '/api/mezmo/experiments/act' ? [202, { run: '20261019-170000-000001', started: 'x' }]"
                " : [404, { error: 'no' }]")

    def run_page(self, body, answer=None, *, row="null", view="'experiments'"):
        script = (STAND_IN + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL + SHELL_MORE
                  + f"\nROW = {row}; VIEW = {view};\ndocument.body.dataset.place = 'mezmo';\nANSWER = {answer or self.answer()};\n" + inner(EXPERIMENTS_JS)
                  + "\nvar R = {};\n(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\nawait flush();\n"
                  + body + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.toasts = OUT.toasts.map(t => [t.msg, !!t.undo]); return JSON.stringify(OUT); }\n")
        result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIsNone(out["error"])
        return out

    def test_the_commands_are_registered_with_their_ids_labels_keys_and_risks(self):
        out = self.run_page("R.reg = REG.map(c => [c.id, c.on, c.label, c.key, c.risk]); R.page = C.get('experiments:page');"
                            " R.types = ['research/alpha', 'group/gamma'].map(k => C.get(k).type);")
        self.assertEqual(out["R"]["reg"], COMMANDS)
        self.assertEqual(out["R"]["page"], {"id": "experiments:page", "type": "experiments page", "label": "Experiments"})
        # Every checkout is an `experiment` here, so the Research page's project commands reach none of these rows.
        self.assertEqual(out["R"]["types"], ["experiment", "experiment"])

    def test_the_view_reads_the_research_plugins_board_and_deck_run_and_its_own_slides_and_experiment(self):
        out = self.run_page("R.selected = PAGE_LIST.current();")
        self.assertEqual(sorted(out["gets"]), ["/api/mezmo/experiments?project=research%2Falpha", "/api/mezmo/slides/status",
                                               "/api/research/deck/status", "/api/research/page"])
        self.assertEqual(out["R"]["selected"], "research/alpha", "the first brief is selected while the view shows")
        self.assertEqual(out["posts"], [])

    def test_a_checkout_whose_git_was_not_read_keeps_its_row_and_its_details_say_why(self):
        # sd:16084: the brief is a file read, so a slow git call takes no experiment off the list.
        self.doc["projects"][0]["git"] = {"error": "git took longer than 1 second"}
        out = self.run_page("R.rows = ELS['xp-rows'].html; R.det = ELS.details.html;")
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), ["research/alpha", "research/beta"])
        self.assertIn("<dt>Git</dt><dd>not read: git took longer than 1 second</dd>", out["R"]["det"])

    def test_experiments_lists_each_status_brief_with_its_state_staleness_asks_and_links(self):
        """pack sd:5525: one row per brief; a stale Updated day and an unread brief each say so; each row has its action."""
        out = self.run_page("""window.shell.commands.rowActions = (id, o) => mk`<span data-for="${id}" data-icons="${String(!!o?.icons)}"></span>`; renderExperiments();
R.rows = ELS['xp-rows'].html; R.tally = ELS['xp-tally'].html; R.empty = ELS['xp-empty'].hidden;""")
        rows, r = re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), out["R"]
        self.assertEqual(rows, ["research/alpha", "research/beta"])
        self.assertIn('<td class="g g-caution" title="waiting">', r["rows"])
        self.assertIn("Waiting on review", r["rows"])
        self.assertIn("stale: over 7 days", r["rows"])
        self.assertIn("<b>Owners</b>: Review #1", r["rows"])
        self.assertIn("1 more in the brief", r["rows"])
        self.assertNotIn("Run it", r["rows"])
        self.assertIn('href="https://example.test/exp/2"', r["rows"])
        self.assertIn('href="https://example.test/deck"', r["rows"])
        self.assertIn("deck.json ●, no deck built yet", r["rows"])
        self.assertIn("The status brief was not read: 30-brief/BRIEF-status.md exceeds the bounded read size.</span>", r["rows"])
        self.assertEqual(re.findall(r'<td class="acts"><span data-for="([^"]+)" data-icons="true">', r["rows"]), ["research/alpha", "research/beta"])
        # The tally counts briefs, stale ones and asks; there is no deck count and no run line above the ledger.
        self.assertEqual(re.findall(r"<span>([^<]+)</span>", r["tally"]), ["2 briefs", "1 stale", "3 asks"])
        self.assertNotIn("xp-run", MEZMO_HTML)
        self.assertEqual((out["counts"]["experiments"], r["empty"]), (2, True))

    def test_a_checkout_of_another_area_has_no_row_and_no_draft_or_link(self):
        """Review of sd:15830: the view listed every checkout with a brief, so a personal one offered Import to Slides,
        which sends its deck to the work account. The page lists the checkouts whose area is its own."""
        doc = json.loads(json.dumps(self.doc))
        rows = {row["key"]: row for row in doc["projects"]}
        rows["research/beta"]["area"], rows["group/gamma"]["area"] = "personal", None
        out = self.run_page("""R.rows = ELS['xp-rows'].html; R.tally = ELS['xp-tally'].html;
R.draft = CREATE.fields()[0].options.map(o => o.value);""", self.answer(doc=doc))
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), ["research/alpha"])
        self.assertEqual(re.findall(r"<span>([^<]+)</span>", out["R"]["tally"])[0], "1 brief")
        self.assertEqual(out["R"]["draft"], ["research/alpha"])

    def test_projects_the_board_cut_from_its_list_are_counted_as_not_read(self):
        """Review of sd:15830: the Research board drops whole projects past its size budget and counts them in `cut`.
        A linked or briefed project among them had no row here and no word said why."""
        doc = {**json.loads(json.dumps(self.doc)), "cut": 2}
        out = self.run_page("R.tally = ELS['xp-tally'].html; R.empty = [ELS['xp-empty'].hidden, ELS['xp-empty'].html];", self.answer(doc=doc))
        self.assertEqual(re.findall(r"<span>([^<]+)</span>", out["R"]["tally"]),
                         ["2 briefs", "1 stale", "3 asks", "2 projects not read: the Research board cut them from its list"])
        self.assertTrue(out["R"]["empty"][0])
        none = self.run_page("R.tally = ELS['xp-tally'].html; R.empty = [ELS['xp-empty'].hidden, ELS['xp-empty'].html];",
                             self.answer(doc={**doc, "projects": [], "cut": 1}))
        self.assertEqual((none["R"]["tally"], none["R"]["empty"]),
                         ("", [False, "No listed checkout keeps a status brief, and 1 project was not read: the Research board cut it from its list."]))
        whole = self.run_page("R.tally = ELS['xp-tally'].html;")
        self.assertNotIn("not read", whole["R"]["tally"])
        # Second pass over the fixes: a cut list is a part of the board, so the view's count is unknown, as for an error.
        self.assertEqual((out["counts"]["experiments"], none["counts"]["experiments"], whole["counts"]["experiments"]), (None, None, 2))

    def test_a_board_that_was_not_read_says_so_and_names_the_research_plugin(self):
        """sd:15772: the briefs are the Research plugin's read. Without it, or when its read fails, the rows are unknown,
        not none: the view says why, draws no row and counts nothing."""
        lost = "path === '/api/research/page' ? [404, { error: 'Not found.' }] : "
        out = self.run_page("R.rows = ELS['xp-rows'].html; R.empty = [ELS['xp-empty'].hidden, ELS['xp-empty'].html]; R.off = cmd('experiment.create').when(C.get('experiments:page'));",
                            answer=self.answer(first=lost))
        self.assertEqual(out["R"]["rows"], "")
        self.assertEqual(out["R"]["empty"], [False, "The status briefs were not read: Not found.. The Research plugin reads them."])
        self.assertIsNone(out["counts"]["experiments"])
        self.assertEqual(out["R"]["off"], "no research project to draft for")
        # The board's own failure, read whole: it names the error, and nothing is listed as if there were no brief.
        failed = dict(self.doc, error="over budget", projects=[])
        out = self.run_page("R.empty = [ELS['xp-empty'].hidden, ELS['xp-empty'].html];", answer=self.answer(doc=failed))
        self.assertEqual(out["R"]["empty"], [False, "The status briefs were not read: over budget. The Research plugin reads them."])
        self.assertIsNone(out["counts"]["experiments"], "an answer that carries an error is not read: the count is unknown, not 0")

    def test_no_brief_says_what_makes_one_and_still_reads_the_teams_list(self):
        for row in self.doc["projects"]:
            row.pop("experiment", None)
        out = self.run_page("R.empty = [ELS['xp-empty'].hidden, ELS['xp-empty'].html]; R.det = ELS.details.html; R.selected = PAGE_LIST.current();")
        self.assertEqual(out["R"]["empty"], [False, "No checkout keeps a status brief: 30-brief/BRIEF-status.md, in the research standard&#39;s six sections."])
        self.assertEqual(out["R"]["det"], '<p class="why">Select an experiment to see its brief, deck and Notion link.</p>')
        self.assertIsNone(out["R"]["selected"])
        # With no row to select, the list and the runs are read for no project, so Link a project and Refresh know them.
        self.assertIn("/api/mezmo/experiments?project=", out["gets"])
        self.assertEqual(out["counts"]["experiments"], 0)

    def test_a_draft_that_waits_for_apply_gives_its_checkout_a_row_before_it_keeps_a_brief(self):
        """sd:15772: a new experiment has no status brief yet, so its finished draft is the row: Apply is reached from it."""
        draft = {"run": "20261019-160000-000003", "verb": "draft", "action": "create", "project": "group/gamma", "state": "done",
                 "reason": "RESULT: ok", "log": "/s/run.log", "fingerprint": "c" * 64,
                 "draft": {"title": "Trace budgets", "problem": "Budgets drift.", "body": "## Hypothesis"}}
        out = self.run_page("""R.rows = ELS['xp-rows'].html; R.tally = ELS['xp-tally'].html;
PAGE_LIST.select('group/gamma'); await flush(); R.det = ELS.details.html; R.apply = cmd('experiment.apply').when(C.get('group/gamma'));
R.deck = cmd('research.deck').when(C.get('group/gamma'));""", answer=self.answer({"runs": [draft]}))
        r = out["R"]
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', r["rows"]), ["research/alpha", "research/beta", "group/gamma"])
        row = re.search(r'<tr data-id="group/gamma".*?</tr>', r["rows"], re.S).group(0)
        self.assertIn('<td class="g g-queued"><span aria-hidden="true">◌</span><span class="sr">draft</span></td>', row)
        self.assertIn('<span class="line">A draft waits for Apply; this checkout keeps no status brief yet.</span>', row)
        self.assertEqual(re.findall(r"<span>([^<]+)</span>", r["tally"]), ["2 briefs", "1 stale", "3 asks", "1 with no brief"])
        self.assertIn("Waiting for Apply: the new experiment drafted 2026-10-19 16:00 UTC", r["det"])
        self.assertNotIn("<h3>Deck</h3>", r["det"])
        self.assertIs(r["apply"], True)
        self.assertEqual(r["deck"], "this project keeps no status brief (30-brief/BRIEF-status.md)")
        # Once its apply is done the draft waits no more, and the row goes with it.
        applied = {"run": "20261019-170000-000004", "verb": "apply", "draft": draft["run"], "project": "group/gamma", "state": "done"}
        out = self.run_page("R.rows = ELS['xp-rows'].html;", answer=self.answer({"runs": [applied, draft]}))
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), ["research/alpha", "research/beta"])

    def test_the_row_in_the_address_wins_and_leaving_the_view_drops_the_selection(self):
        """The Research page links `/mezmo?row=<key>#view=experiments`. Another view's row owns the Details pane, so
        leaving this one drops the selection, and a row opened while another view shows is not this view's."""
        out = self.run_page("""R.first = PAGE_LIST.current(); R.det = ELS.details.html;
VIEW = 'tasks'; document.dispatchEvent(new CustomEvent('shell:view', { detail: { id: 'tasks' } })); R.left = PAGE_LIST.current();
open('research/alpha'); R.other = PAGE_LIST.current();
VIEW = 'experiments'; document.dispatchEvent(new CustomEvent('shell:view', { detail: { id: 'experiments' } })); R.back = PAGE_LIST.current();
open('research/alpha'); R.opened = PAGE_LIST.current(); R.panes = OUT.panes.slice();""", row="'research/beta'")
        r = out["R"]
        self.assertEqual((r["first"], r["left"], r["other"], r["back"], r["opened"]),
                         ("research/beta", None, None, "research/beta", "research/alpha"))
        self.assertIn("<h2>Beta</h2>", r["det"])
        self.assertEqual(r["panes"], ["tab-details"], "only a row the viewer opens brings Details forward")
        # While another view shows at load, nothing is selected and no experiment is read.
        out = self.run_page("R.selected = PAGE_LIST.current(); R.rows = ELS['xp-rows'].html;", view="'tasks'")
        self.assertIsNone(out["R"]["selected"])
        self.assertEqual([g for g in out["gets"] if g.startswith("/api/mezmo/experiments")], [])
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), ["research/alpha", "research/beta"])

    def test_build_deck_posts_the_rows_checkout_follows_the_run_and_links_the_deck_it_wrote(self):
        """pack sd:5525: a row's Build deck queues `sd-research-kit deck` in its checkout through the Research plugin's
        route; once the run is done the board is read again and the row links the built deck."""
        built = json.loads(json.dumps(self.doc))
        built["projects"][0]["experiment"]["built"] = NOW
        run = {"id": "deck-20260906T120000Z", "state": "queued", "reason": None, "repo": "research/alpha",
               "out": "/r/alpha/docs/dashboard/deck.pptx", "started": NOW, "finished": None}
        done = {**run, "state": "done", "finished": NOW}
        first = (f"path === '/api/research/page' ? [200, (BOARDS = (typeof BOARDS === 'number' ? BOARDS : 0) + 1) > 1 ? {json.dumps(built)} : {json.dumps(self.doc)}]"
                 f" : path === '/api/research/deck' ? [202, {json.dumps(run)}] : path === '/api/research/deck/{run['id']}' ? [200, {json.dumps(done)}] : ")
        out = self.run_page("""const o = C.get('research/alpha'), c = cmd('research.deck');
R.when = c.when(o); R.primary = !!c.primary; R.cli = c.cli(o); R.sends = c.sends(o); R.icon = c.icon; shellRun(c, o); await flush(); await flush(); await flush();
R.rows = ELS['xp-rows'].html; R.after = c.when(C.get('research/alpha'));""", answer=self.answer(first=first))
        r = out["R"]
        self.assertEqual((r["when"], r["primary"], r["icon"]), (True, False, "file-text"))
        self.assertEqual(r["cli"], "cd ~/'repos/research/alpha' && sd-research-kit deck")
        self.assertEqual(r["sends"], 'POST /api/research/deck {"repo": "research/alpha"}')
        self.assertEqual([p[:2] for p in out["posts"]], [["/api/research/deck", {"repo": "research/alpha"}]], out["toasts"])
        self.assertIn(f"/api/research/deck/{run['id']}", out["gets"])
        self.assertEqual(out["gets"].count("/api/research/page"), 2)
        self.assertIn('<a href="/research/deck/research/alpha" download>deck.pptx</a>', r["rows"])
        self.assertIn(["Deck built · research/alpha", False], out["toasts"])
        self.assertIs(r["after"], True)

    def test_an_experiments_details_name_its_brief_its_project_and_offer_one_act_bar_with_its_deck(self):
        # sd:5747: the selected experiment's Details carry its deck line, and its one Act bar holds Build deck and Import to Slides.
        out = self.run_page("window.shell.commands.bar = id => mk`<div data-bar=\"${id}\"></div>`;"
                            " select('research/alpha', false); R.det = ELS.details.html; select('research/beta', false); R.unread = ELS.details.html;")
        det = out["R"]["det"]
        self.assertIn('<span class="g-caution" aria-hidden="true">▲</span> Experiment · Waiting on review</p>', det)
        self.assertIn("<h2>Alpha</h2>", det)
        self.assertIn("<dt>Checkout</dt><dd>~/repos/research/alpha</dd>", det)
        self.assertIn("stale: over 7 days", det)
        self.assertIn("<b>Owners</b>: Review #1", det)
        # sd:15772: the project itself, its ledger and its claims stay on the Research page.
        self.assertIn('<dt>Research</dt><dd><a href="/research?row=research%2Falpha">Open the project</a></dd>', det)
        self.assertIn("<h3>Deck</h3>", det)
        self.assertIn("deck.json ●, no deck built yet", det)
        self.assertEqual(det.count('<div data-bar="research/alpha"></div>'), 1)
        self.assertIn("<h3>Experiment</h3>", det)
        # A brief that was not read has no Updated or Asks to show; its deck line still says where the deck stands.
        self.assertNotIn("<dt>Updated</dt>", out["R"]["unread"])
        self.assertIn("no deck.json: Build deck is off", out["R"]["unread"])

    def test_the_experiment_actions_sit_in_the_experiments_head_as_other_pages_place_view_actions(self):
        # sd:5747 moved Draft to the tab; operator 2026-11-01: the actions in the section head's tools, as Watches and Briefs.
        xp = MEZMO_HTML[MEZMO_HTML.index('<section id="view-experiments"'):]
        xp = xp[:xp.index("</section>")]
        head = xp[:xp.index("<table")]
        toolbar = MEZMO_HTML[MEZMO_HTML.index('<div class="toolbar"'):MEZMO_HTML.index('<div id="state"')]
        tools = head[head.index('<div class="tools">'):]
        self.assertEqual(re.findall(r'<button class="btn quiet" type="button" id="([\w-]+)"', tools), ["refresh-exp", "draft-exp", "link-exp"])
        for button in ("refresh-exp", "draft-exp", "link-exp"):
            self.assertNotIn(f'id="{button}"', toolbar)
        self.assertNotIn("btn quiet sm", tools)
        # The view is one of the place page's: places.js lists it by its label and shows its panel.
        self.assertIn('<section id="view-experiments" data-place-view="experiments" data-label="Experiments" hidden aria-labelledby="xp-h">', xp)
        for element in ('id="xp-rows"', 'id="xp-tally"', 'id="xp-empty"'):
            self.assertIn(element, xp)
        # experiments.js loads before mezmo.js, whose Read again calls it, and both before places.js and the shell.
        scripts = re.findall(r'<script src="/ui/([^"]+)"></script>', MEZMO_HTML)
        self.assertEqual(scripts[-5:], ["mezmo/experiments.js", "mezmo/jenkins.js", "mezmo/readiness.js", "places.js", "shell.js"])

    def test_build_deck_is_off_without_a_deck_json_and_while_a_run_builds(self):
        # The poll's first read fails, which is not known, not settled; the stand-in's timers fire at once, so the second answers.
        running = {"id": "deck-20260906T120000Z", "state": "running", "repo": "research/alpha", "out": "/x.pptx", "started": NOW}
        first = (f"path === '/api/research/deck/{running['id']}' ? ((POLLS = (typeof POLLS === 'number' ? POLLS : 0) + 1) < 2 ? [503, {{ error: 'unread' }}]"
                 f" : [200, {json.dumps({**running, 'state': 'failed', 'reason': 'the kit exited 1'})}]) : ")
        out = self.run_page("""R.rows = ELS['xp-rows'].html; R.beta = cmd('research.deck').when(C.get('research/beta'));
R.alpha = cmd('research.deck').when(C.get('research/alpha'));""", answer=self.answer(first=first, status=f"{{ run: {json.dumps(running)} }}"))
        self.assertIn("Last build failed: the kit exited 1", out["R"]["rows"])
        self.assertIn("no deck.json: Build deck is off", out["R"]["rows"])
        self.assertEqual(out["gets"].count("/api/research/deck/deck-20260906T120000Z"), 2)
        self.assertEqual(out["R"]["beta"], "this checkout keeps no 30-brief/deck.json")
        self.assertIs(out["R"]["alpha"], True)
        # While a run builds, every row's action is off and names it.
        out = self.run_page(f"""setTimeout = () => 0; followBuild({{ ...{json.dumps(running)}, unread: 'unread' }}, false);
R.when = cmd('research.deck').when(C.get('research/alpha')); R.rows = ELS['xp-rows'].html;""")
        self.assertEqual(out["R"]["when"], "run deck-20260906T120000Z is building research/alpha's deck")
        self.assertIn("Building: run deck-20260906T120000Z is running; its state was not read: unread", out["R"]["rows"])
        # A render or review the Research page started is no deck build: no row says it builds.
        other = {**running, "id": "render-20260906T120000Z"}
        out = self.run_page("R.when = cmd('research.deck').when(C.get('research/alpha')); R.rows = ELS['xp-rows'].html;",
                            answer=self.answer(status=f"{{ run: {json.dumps(other)} }}"))
        self.assertIs(out["R"]["when"], True)
        self.assertNotIn("Building:", out["R"]["rows"])
        # The last build's state that did not read is said in the tally, not taken as no build.
        out = self.run_page("R.tally = ELS['xp-tally'].html;", answer=self.answer(first="path === '/api/research/deck/status' ? [503, { error: 'mid-write' }] : "))
        self.assertIn("<span>last deck build not read: mid-write</span>", out["R"]["tally"])

    def test_import_to_slides_posts_the_rows_checkout_and_links_the_slides_file(self):
        """#25693 option A: a built deck goes to Slides through workspace-mcp; the row links the file and says when the deck
        changed since; the action is off with no built deck or while workspace-mcp does not answer."""
        self.doc["projects"][0]["experiment"]["built"] = NOW
        slides = {"id": "p-1", "link": "https://docs.google.com/presentation/d/p-1/edit", "built": NOW, "imported": NOW}
        first = f"path === '/api/mezmo/slides' ? [200, {json.dumps({'slides': slides, 'reused': False, 'replaces': None})}] : "
        out = self.run_page("""const c = cmd('research.slides'), o = C.get('research/alpha');
R.when = c.when(o); R.beta = c.when(C.get('research/beta')); R.ask = c.askFirst; R.sends = c.sends(o); R.before = ELS['xp-rows'].html;
R.said = await c.run(o); R.rows = ELS['xp-rows'].html;
SLIDES.imports['research/alpha'] = { ...SLIDES.imports['research/alpha'], built: '2026-09-01T00:00:00Z' }; renderExperiments(); R.older = ELS['xp-rows'].html;
SLIDES = { ready: false, why: 'workspace-mcp at http://127.0.0.1:8083/mcp did not answer: refused', imports: {} }; R.down = c.when(o);""",
                            answer=self.answer(first=first))
        r = out["R"]
        self.assertEqual((r["when"], r["ask"]), (True, True))
        self.assertEqual(r["beta"], "no deck is built: press Build deck first")
        self.assertEqual(r["sends"], 'POST /api/mezmo/slides {"repo": "research/alpha"}')
        self.assertNotIn("docs.google.com", r["before"])
        self.assertEqual([p[:2] for p in out["posts"]], [["/api/mezmo/slides", {"repo": "research/alpha"}]])
        self.assertEqual(r["said"], "Imported to Slides · Alpha")
        self.assertIn('href="https://docs.google.com/presentation/d/p-1/edit"', r["rows"])
        self.assertIn("current deck", r["rows"])
        self.assertIn("an older deck: import again", r["older"])
        self.assertEqual(r["down"], "workspace-mcp at http://127.0.0.1:8083/mcp did not answer: refused")
        # A Slides state that did not read is not ready: the action is off and says why.
        out = self.run_page("R.when = cmd('research.slides').when(C.get('research/alpha'));",
                            answer=self.answer(first="path === '/api/mezmo/slides/status' ? [503, { error: 'mid-write' }] : "))
        self.assertEqual(out["R"]["when"], "the Slides state was not read: mid-write")

    def test_import_to_slides_says_a_changed_deck_updated_the_same_file(self):
        """sd:5761: a changed deck replaces its Slides file's content in place; the confirm and the answer say so."""
        self.doc["projects"][0]["experiment"]["built"] = NOW
        slides = {"id": "p-1", "link": "https://docs.google.com/presentation/d/p-1/edit", "built": NOW, "imported": NOW}
        first = f"path === '/api/mezmo/slides' ? [200, {json.dumps({'slides': slides, 'reused': False, 'updated': True, 'replaces': None})}] : "
        out = self.run_page("""const c = cmd('research.slides'), o = C.get('research/alpha');
R.consequence = c.consequence(o); R.said = await c.run(o);""", answer=self.answer(first=first))
        self.assertEqual(out["R"]["said"], "Updated in Slides · Alpha: same file and link")
        self.assertIn("a changed one replaces that file's content, keeping its link and sharing", out["R"]["consequence"])

    def test_a_dead_page_session_says_reload_not_reselect(self):
        # sd:5664: after a restart the experiment read answered 403 and the page told the viewer to select again, which
        # reads again with the same dead session. The server's refusal says to reload; the page adds nothing.
        gone = "Reload the page to read Mezmo: its session ended, as it does after an hour or when the dashboard restarts."
        dead = f"path.startsWith('/api/mezmo/experiments') ? [403, {{ error: {json.dumps(gone)} }}] : "
        out = self.run_page("PAGE_LIST.select('research/beta'); await flush(); R.det = ELS.details.html;", answer=self.answer(first=dead))
        self.assertIn("Not read: Reload the page to read Mezmo: its session ended, as it does after an hour or when the dashboard restarts.</p>",
                      out["R"]["det"])
        self.assertNotIn("again to retry", out["R"]["det"])
        # Any other failed read is worth a second try, and the section says how.
        boom = "path.startsWith('/api/mezmo/experiments') ? [500, { error: 'boom' }] : "
        out = self.run_page("PAGE_LIST.select('research/beta'); await flush(); R.det = ELS.details.html; R.off = cmd('experiment.attach').when(C.get('research/beta'));",
                            answer=self.answer(first=boom))
        self.assertIn("Not read: boom. Select the experiment again to retry.</p>", out["R"]["det"])
        self.assertEqual(out["R"]["off"], "not read: boom")

    def test_apply_shows_the_draft_it_writes_asks_first_and_posts_the_drafts_hash(self):
        # sd:5296: a finished status draft waits for Apply; the confirm shows the old and new section before anything is sent.
        draft = {"before": {"section": "2026-10-01 started", "status": "Todo"},
                 "after": {"section": "2026-10-19 ran the probe. 2026-10-01 started", "status": "In Progress"}, "entry": "ran"}
        run = {"run": "20261019-160000-000001", "verb": "draft", "action": "status", "project": "research/beta", "state": "done",
               "reason": "RESULT: ok", "log": "/s/run.log", "fingerprint": "f" * 64, "draft": draft}
        answer = self.answer({"link": {"page": "1" * 32, "data_source": "u", "url": "https://example.test/x", "title": "Span sampling"},
                              "cache": {"read": NOW, "source": "u", "current": True, "rows": [{"page": "1" * 32, "title": "Span sampling", "stage": "Running", "status": "Todo"}]},
                              "runs": [run]})
        out = self.run_page("""PAGE_LIST.select('research/beta'); await flush(); const o = C.get('research/beta');
R.section = ELS.details.html; R.on = cmd('experiment.apply').when(o); R.shows = cmd('experiment.apply').consequence(o);
shellRun(cmd('experiment.apply'), o); await flush();""", answer=answer)
        self.assertIn('href="https://example.test/x"', out["R"]["section"])
        self.assertIn("Stage</dt><dd>Running · Status Todo", out["R"]["section"])
        self.assertIn("Waiting for Apply: the status update drafted 2026-10-19 16:00 UTC", out["R"]["section"])
        self.assertTrue(out["R"]["on"])
        self.assertIn("Now: “2026-10-01 started”. After: “2026-10-19 ran the probe. 2026-10-01 started”. Status Todo becomes In Progress.",
                      out["R"]["shows"])
        self.assertEqual(out["confirms"], ["experiment.apply"])
        self.assertEqual(out["posts"], [["/api/mezmo/experiments/act", {"verb": "apply", "run": run["run"], "fingerprint": "f" * 64,
                                                                    "recreate": False}, 64]])

    def test_the_apply_confirm_shows_the_whole_draft_and_apply_posts_only_the_draft_it_showed(self):
        # sd:5296: the confirm shows every field Apply writes, and Apply posts the draft that confirm showed, never a newer one.
        create = {"title": "Trace budgets", "problem": "Budgets drift.", "body": "## Hypothesis\nTail."}
        done = {"verb": "draft", "project": "research/beta", "state": "done", "reason": "RESULT: ok", "log": "/s/run.log"}
        linked = {"page": "1" * 32, "data_source": "u", "title": "Span sampling"}
        out = self.run_page("""PAGE_LIST.select('research/beta'); await flush(); const o = C.get('research/beta');
R.create = cmd('experiment.apply').consequence(o); shellRun(cmd('experiment.apply'), o); await flush();
R.again = cmd('experiment.apply').run(o);""", answer=self.answer({"link": linked, "runs": [
            {**done, "run": "20261019-160000-000003", "action": "create", "fingerprint": "c" * 64, "draft": create}]}))
        self.assertIn("its body “## Hypothesis\nTail.”", out["R"]["create"])
        self.assertEqual([p[1]["fingerprint"] for p in out["posts"]], ["c" * 64])
        self.assertEqual(out["R"]["again"], "Apply writes only a draft its confirm showed: choose Apply draft again")

    def test_a_deck_draft_an_earlier_version_left_offers_no_apply(self):
        # sd:5536: Draft deck is gone; its finished drafts stay in the run list but nothing applies them.
        deck = {"title": "Span sampling", "slides": []}
        old = {"verb": "draft", "project": "research/beta", "state": "done", "reason": "RESULT: ok", "log": "/s/run.log",
               "run": "20261019-160000-000002", "action": "deck", "fingerprint": "d" * 64, "draft": deck}
        out = self.run_page("""PAGE_LIST.select('research/beta'); await flush(); const o = C.get('research/beta');
R.on = cmd('experiment.apply').when(o); R.section = ELS.details.html;""",
                            answer=self.answer({"link": {"page": "1" * 32, "data_source": "u", "title": "Span sampling"}, "runs": [old]}))
        self.assertEqual(out["R"]["on"], "no finished draft waits for Apply")
        self.assertNotIn("Waiting for Apply", out["R"]["section"])

    def test_refresh_and_drafts_post_without_asking_and_attach_asks_naming_what_it_writes(self):
        out = self.run_page("""PAGE_LIST.select('research/beta'); await flush(); const o = C.get('research/beta'), page = C.get('experiments:page');
R.section = ELS.details.html; R.status = cmd('experiment.status').when(o); R.apply = cmd('experiment.apply').when(o);
R.options = cmd('experiment.attach').fields(o)[0].options; R.says = cmd('experiment.attach').consequence(o);
R.refreshOff = cmd('experiment.refresh').when(page); ELS['refresh-exp'].listeners.click[0]({}); await flush();
FIELD_VALUES = { page: '2'.repeat(32), project: 'research/beta', description: 'Tail sampling keeps the slow spans' };
shellRun(cmd('experiment.attach'), o); await flush(); ELS['draft-exp'].listeners.click[0]({}); await flush();
R.projects = cmd('experiment.create').fields(page)[0].options.map(x => x.value);""", answer=self.answer({"cache": LISTED}))
        self.assertIn("Not linked. Attach one, or use Draft experiment in the head.", out["R"]["section"])
        # Draft experiment and Refresh experiments are page actions (the head's tools), not a row's commands (sd:5631, sd:5656).
        self.assertTrue(out["R"]["refreshOff"])
        self.assertIn("Refresh experiments, in the toolbar, reads it", self.run_page("PAGE_LIST.select('research/beta'); await flush(); R.s = ELS.details.html;")["R"]["s"])
        # Its first project is the one shown.
        self.assertEqual(out["R"]["projects"][0], "research/beta")
        self.assertEqual(out["R"]["status"], "not linked: attach or create an experiment first")
        self.assertEqual(out["R"]["apply"], "no finished draft waits for Apply")
        self.assertEqual(out["R"]["options"], [{"value": "2" * 32, "label": "Trace budgets · Idea"}])
        self.assertEqual(out["R"]["says"], "Links Beta to the chosen experiment in the workflow database. Notion is not written.")
        self.assertEqual(out["confirms"], ["experiment.attach", "experiment.create"])
        self.assertEqual([p[:2] for p in out["posts"]], [[path, body] for path, body in (
            ("/api/mezmo/experiments/act", {"verb": "list"}),
            ("/api/mezmo/experiments/act", {"verb": "attach", "page": "2" * 32, "replaces": None, "project": "research/beta"}),
            ("/api/mezmo/experiments/act", {"verb": "draft", "action": "create", "description": "Tail sampling keeps the slow spans",
                                            "project": "research/beta"}))])

    def test_a_failed_experiments_read_says_so_and_draws_no_count_and_no_none_line(self):
        """The branch review: with HTTP 500 from this plugin's own read, a linked checkout with no brief had no row,
        the view counted 0 and said "No checkout keeps a status brief"."""
        failed = "path.startsWith('/api/mezmo/experiments?project=') ? [500, { error: 'the database is locked' }] : "
        look = "R.rows = ELS['xp-rows'].html; R.tally = ELS['xp-tally'].html; R.empty = [ELS['xp-empty'].hidden, ELS['xp-empty'].html];"
        bare = json.loads(json.dumps(self.doc))
        for row in bare["projects"]:
            row.pop("experiment", None)
        out = self.run_page(look, self.answer(doc=bare, first=failed))
        self.assertEqual(out["R"]["empty"], [False, "The links and the drafts were not read: the database is locked. "
                                                    "A linked or drafted project that keeps no status brief is not listed."])
        self.assertNotIn("No checkout keeps", out["R"]["empty"][1])
        self.assertIsNone(out["counts"]["experiments"])
        # With briefs on the board the rows are drawn; the tally says what is missing, and the count stays unknown.
        out = self.run_page(look, self.answer(first=failed))
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), ["research/alpha", "research/beta"])
        self.assertEqual(re.findall(r"<span>([^<]+)</span>", out["R"]["tally"])[-1], "links and drafts not read: the database is locked")
        self.assertEqual((out["R"]["empty"][0], out["counts"]["experiments"]), (True, None))
        # A read that answered counts as before.
        self.assertEqual(self.run_page(look)["counts"]["experiments"], 2)

    def test_runs_that_do_not_read_lose_the_drafts_and_not_the_links(self):
        """sd:15923: with the runs folder alone unread the page said the links were not read, though they were."""
        look = "R.rows = ELS['xp-rows'].html; R.tally = ELS['xp-tally'].html; R.empty = [ELS['xp-empty'].hidden, ELS['xp-empty'].html];"
        unread = {"runs_error": "the runs did not read: [Errno 13] Permission denied"}
        bare = json.loads(json.dumps(self.doc))
        for row in bare["projects"]:
            row.pop("experiment", None)
        out = self.run_page(look, self.answer(unread, doc=bare))
        self.assertEqual(out["R"]["empty"], [False, "The drafts were not read: the runs did not read: [Errno 13] Permission denied. "
                                                    "A drafted project that keeps no status brief is not listed."])
        link = {"page": "1" * 32, "title": "Span sampling", "url": "https://example.test/one"}
        out = self.run_page(look, self.answer({**unread, "links": {"group/gamma": link}}))
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), ["research/alpha", "research/beta", "group/gamma"])
        self.assertEqual(re.findall(r"<span>([^<]+)</span>", out["R"]["tally"])[-1],
                         "drafts not read: the runs did not read: [Errno 13] Permission denied")
        self.assertIsNone(out["counts"]["experiments"], "a drafted project may be missing, so the count stays unknown")

    def test_a_linked_checkout_with_no_brief_has_a_row_with_its_status_update_and_its_relink(self):
        """The Research page gave every project both actions. Here a row carries them, so a linked project keeps one."""
        link = {"page": "1" * 32, "title": "Span sampling", "url": "https://example.test/one"}
        out = self.run_page("""R.rows = ELS['xp-rows'].html; R.tally = ELS['xp-tally'].html; const g = C.get('group/gamma');
PAGE_LIST.select('group/gamma'); await flush(); R.det = ELS.details.html;
R.status = cmd('experiment.status').when(g); R.attach = cmd('experiment.attach').when(g);
R.offered = cmd('experiment.link').fields(C.get('experiments:page'))[0].options.map(x => x.value);
FIELD_VALUES = { page: '2'.repeat(32) }; C.run(cmd('experiment.attach'), g); await flush(); C.run(cmd('experiment.status'), g); await flush();""",
                            answer=self.answer({"cache": LISTED, "link": link, "links": {"group/gamma": link}}))
        r = out["R"]
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', r["rows"]), ["research/alpha", "research/beta", "group/gamma"])
        row = re.search(r'<tr data-id="group/gamma".*?</tr>', r["rows"], re.S).group(0)
        self.assertIn('<span class="line">Linked to Span sampling; this checkout keeps no status brief yet.</span>', row)
        self.assertIn("Waiting on review", re.search(r'<tr data-id="research/alpha".*?</tr>', r["rows"], re.S).group(0), "a brief draws as before")
        self.assertIn("Span sampling", r["det"])
        self.assertEqual(re.findall(r"<span>([^<]+)</span>", r["tally"]), ["2 briefs", "1 stale", "3 asks", "1 with no brief"],
                         "two briefs and one linked row: the tally counts each as what it is")
        self.assertEqual((r["status"], r["attach"]), (True, True))
        self.assertEqual(r["offered"], ["research/alpha", "research/beta"], "Link a project offers no project that is linked")
        self.assertEqual([p[:2] for p in out["posts"]], [[path, body] for path, body in (
            ("/api/mezmo/experiments/act", {"verb": "attach", "page": "2" * 32, "replaces": "1" * 32, "project": "group/gamma"}),
            ("/api/mezmo/experiments/act", {"verb": "draft", "action": "status", "project": "group/gamma"}))])

    def test_link_a_project_attaches_a_checkout_that_keeps_no_brief_and_so_has_no_row(self):
        """sd:15772: a project with no status brief has no row to attach from. The head's Link a project names it and a
        listed experiment, writes the workflow database only, and is off until the team's list is read."""
        linked = "path === '/api/mezmo/experiments/act' ? [200, { linked: { page: '2'.repeat(32), title: 'Trace budgets' } }] : "
        out = self.run_page("""const page = C.get('experiments:page'), c = cmd('experiment.link');
R.when = c.when(page); R.fields = c.fields(page).map(f => [f.name, f.options.map(x => x.value)]); R.does = c.does; R.sends = c.sends();
FIELD_VALUES = { project: 'group/gamma', page: '2'.repeat(32) }; ELS['link-exp'].listeners.click[0]({}); await flush();""",
                            answer=self.answer({"cache": LISTED}, first=linked))
        r = out["R"]
        self.assertIs(r["when"], True)
        self.assertEqual(r["fields"], [["project", ["research/alpha", "research/beta", "group/gamma"]], ["page", ["2" * 32]]])
        self.assertEqual(r["does"], "Links a research project to a listed experiment, in the workflow database only.")
        self.assertEqual(r["sends"], 'POST /api/mezmo/experiments/act {"verb":"attach"}')
        self.assertEqual(out["confirms"], ["experiment.link"])
        self.assertEqual([p[:2] for p in out["posts"]], [["/api/mezmo/experiments/act", {"verb": "attach", "project": "group/gamma",
                                                                                      "page": "2" * 32, "replaces": None}]])
        self.assertIn(["Linked to Trace budgets", False], out["toasts"])
        # Off with the reason: the list never read, or read from another data source; and with no project at all.
        for cache, why in ((None, "refresh the experiments list first"), ({**LISTED, "current": False}, "refresh the experiments list first")):
            out = self.run_page("R.when = cmd('experiment.link').when(C.get('experiments:page')); ELS['link-exp'].listeners.click[0]({}); await flush();",
                                answer=self.answer({"cache": cache}))
            self.assertEqual((out["R"]["when"], out["posts"]), (why, []))
        out = self.run_page("R.when = cmd('experiment.link').when(C.get('experiments:page'));",
                            answer=self.answer({"cache": LISTED}, doc=dict(self.doc, projects=[])))
        self.assertEqual(out["R"]["when"], "no research project to link")

    def test_the_script_adds_no_sink_no_inline_style_and_calls_only_its_own_and_the_research_plugins_routes(self):
        self.assertNotIn("innerHTML", EXPERIMENTS_JS)
        self.assertNotIn("setAttribute('style'", EXPERIMENTS_JS)
        self.assertNotRegex(EXPERIMENTS_JS, r"style=\\?\"")
        paths = set(re.findall(r"['`](/api/[a-z/]+)", EXPERIMENTS_JS))
        self.assertEqual(paths, {"/api/mezmo/experiments", "/api/mezmo/experiments/act", "/api/mezmo/slides", "/api/mezmo/slides/status",
                                 "/api/research/page", "/api/research/deck", "/api/research/deck/", "/api/research/deck/status"})

