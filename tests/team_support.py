"""What the Team plugin's tests share (sd:15871): a core with the plugin's page, a team area, a roster of invented logins, and
stand-ins for the ways out of the machine. `Gh` answers the plugin's searches and records each argv; `Claude`
records each run and says how it ended; `Tickets` holds the comments; `Jira` holds a goal's tickets. No test starts gh or
claude, or calls Jira."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from tests.test_pages import PACK, core_without_ours, entries  # first: it puts the core on the path
from tests.plugin_live import live

if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))

from sd_dashboard import issue_filing, places, realm_sweep, v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402
from sd_db import add_note, connect, forge, shadow_jira, shadow_sync, upsert_repo, writes  # noqa: E402
from sd_db.testing import patience  # noqa: E402
from test_workflow_actions import BrowserSession  # type: ignore[import-not-found]  # noqa: E402

optin, forge_read, messages, press, slack = (live("team", name) for name in ("optin", "forge_read", "messages", "press", "slack_message"))

NOW = datetime(2026, 9, 9, 12, 0).astimezone()  # a Wednesday
ANA, BO, CY = "ana-example", "bo-example", "cy-example"
ALL = "digest,recap,handoff,kudos,decisions,wall,load,wins,badges,quest,catalogue"
ROSTER = "\n".join(f"login={login} features={ALL} agreed=2026-09-01 how=said yes in chat slack=U0000000{n}"
                   for n, login in enumerate((ANA, BO, CY), 1))
SLUG = "example/app"


def pull(number, title="A change", slug=SLUG, **over):
    return {"url": f"https://github.com/{slug}/pull/{number}", "number": number, "title": title,
            "repository": {"nameWithOwner": slug}, "reviewDecision": None, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN",
            "isDraft": False, "createdAt": "2026-09-01T12:00:00Z", "mergedAt": None, "author": {"login": "me-example"}, "reviews": {"totalCount": 0, "nodes": []},
            "commits": {"nodes": [{"commit": {"statusCheckRollup": None}}]}, **over}


class Gh:
    """`rows(query)` answers a search, `deeds(query)` one that asks what a badge reads, and `graph(query)` any
    other query; `broken` stands for an answer of another shape, or a failure to raise."""

    DEVNULL, TimeoutExpired = subprocess.DEVNULL, subprocess.TimeoutExpired

    def __init__(self):
        self.searches, self.argvs, self.rows, self.broken = [], [], lambda query: [], None
        self.deeds, self.graph = lambda query: [], lambda query: {"viewer": {"login": "op-example"}}

    def run(self, argv, **_):
        self.argvs.append(argv)
        query = next((each[2:] for each in argv if each.startswith("q=")), None)
        if query is None:
            data = self.graph(next(each[6:] for each in argv if each.startswith("query=")))
            return data if isinstance(data, SimpleNamespace) else SimpleNamespace(returncode=0, stdout=json.dumps({"data": data}), stderr="")
        self.searches.append(query)
        if isinstance(self.broken, Exception):
            raise self.broken
        if self.broken is not None:
            return self.broken
        shape = next(each for each in argv if each.startswith("query="))
        rows = (self.deeds if "submittedAt" in shape or "deletions" in shape else self.rows)(query)
        rows = [{key: value for key, value in row.items() if re.search(rf"\b{key}\b", shape)} if isinstance(row, dict) else row for row in rows]  # the forge gives what was asked, and counts a pull request once
        found = {"issueCount": len({json.dumps(row) for row in rows}), "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": rows}
        return SimpleNamespace(returncode=0, stdout=json.dumps({"data": {"search": found}}), stderr="")


class Claude:
    """`realm_sweep.ask` for the team plugin: each run's (stdin, line). `reply` is its last lines, an exception that says
    why there is none (a `FileNotFoundError` for a run that never started), or a function of the stdin."""

    def __init__(self):
        self.runs, self.reply = [], "RESULT: ok"

    def __call__(self, argv, cwd, timeout, out, keep=(), plugin=None):
        assert plugin == "team", "the run is in no plugin's budget"
        prompt = cwd / "prompt"
        text = prompt.read_text(encoding="utf-8")
        self.runs.append((text, shlex.join(argv)))
        reply = self.reply(text) if callable(self.reply) else self.reply
        if not isinstance(reply, FileNotFoundError):
            prompt.unlink()  # as claude_stdin.sh does before it becomes claude
        if isinstance(reply, Exception):
            return realm_sweep.EXIT_ERROR, str(reply), []
        print(f"Called the tool.\n{reply}", file=out)
        last = (reply.splitlines() or [""])[-1]
        return (realm_sweep.EXIT_OK if last == "RESULT: ok" else realm_sweep.EXIT_ERROR), last, []


class Tickets:
    """The forge's comment calls: `failing` fails a post after it landed, and `unread` fails the list."""

    def __init__(self):
        self.comments, self.posts, self.failing, self.unread = [], [], False, False

    def __call__(self, argv, runner=None, *, stdin=None, timeout=0):
        if "POST" in argv:
            self.posts.append(argv[argv.index("POST") + 1])
            self.comments.append(json.loads(stdin))
            return (1, "", "no answer") if self.failing else (0, "{}", "")
        return (1, "", "no list") if self.unread else (0, json.dumps(self.comments), "")


class Jira:
    """`shadow_jira._http` (sd:16525): the tickets of a site, `size` to a page. It gives the fields that were asked alone, as
    Jira does. `broken(path, body)` answers in its place when it gives something."""

    FLAG = "customfield_10021"

    def __init__(self):
        self.calls, self.held, self.size, self.broken = [], {}, 100, lambda path, body: None

    def add(self, key, status="To Do", category="To Do", level=0, parent=None, links=(), flag=None):
        self.held[key] = {"key": key, "fields": {
            "status": self.status(status, category), "issuetype": {"name": "x", "hierarchyLevel": level}, "issuelinks": list(links), self.FLAG: flag,
            "summary": f"Title of {key}", "assignee": {"displayName": "Eve Example"}, **({"parent": {"key": parent}} if parent else {})}}

    @staticmethod
    def status(name, category):
        return {"name": name, "statusCategory": {"name": category}}

    @classmethod
    def link(cls, side, category="To Do", inward="is blocked by", outward="blocks"):
        return {"type": {"name": "Blocks", "inward": inward, "outward": outward}, f"{side}Issue": {"key": "APP-99", "fields": {"status": cls.status("x", category)}}}

    def __call__(self, url, headers, body, method=None):
        path = url.removeprefix("https://jira.example.test")
        self.calls.append((path, body))
        if (answer := self.broken(path, body)) is not None:
            return answer
        if path == "/rest/api/3/myself":
            return {"accountId": "op"}, ""
        if path == "/rest/api/3/field":
            return [{"id": "summary", "name": "Summary"}, {"id": self.FLAG, "name": "Flagged"}, {"id": "customfield_1", "name": "Flagged by"}], ""
        assert path == "/rest/api/3/search/jql", path
        by, keys = re.fullmatch(r"(key|parent) in \((.*)\)", body["jql"]).groups()
        keys = [re.fullmatch(r'"([A-Z0-9_]+-[0-9]+)"', each)[1] for each in keys.split(", ")]
        rows = [each for each in self.held.values() if (each["key"] if by == "key" else each["fields"].get("parent", {}).get("key")) in keys]
        at = int(body.get("nextPageToken") or 0)
        found = [{"key": each["key"], "fields": {name: value for name, value in each["fields"].items() if name in body["fields"]}} for each in rows[at:at + self.size]]
        last = at + self.size >= len(rows)
        return {"issues": found, "isLast": last, **({} if last else {"nextPageToken": str(at + self.size)})}, ""


class TeamCase(BrowserSession):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(v2, "CORE", core_without_ours()))
        self.addCleanup(plugins.install, [])
        plugins.install(entries(["team"]))
        self.assertEqual(plugins.SKIPPED, [])
        self.gh, self.claude, self.tickets, self.check, self.jira = Gh(), Claude(), Tickets(), mock.Mock(return_value=[]), Jira()
        self.enterContext(mock.patch.dict(os.environ, {"JIRA_BASE_URL": "https://jira.example.test", "JIRA_EMAIL": "op@example.test", "JIRA_API_TOKEN": "x"}))
        for owner, name, stand_in in ((forge_read, "subprocess", self.gh), (realm_sweep, "ask", self.claude), (forge, "_run", self.tickets),
                                      (shadow_jira, "_http", self.jira), (shadow_sync, "trackers", lambda: ("github", "jira")),
                                      (issue_filing, "comment_findings", self.check), (messages, "_now", lambda: NOW),
                                      (places, "plugin_areas", lambda: {"work": "Work"}),
                                      (places, "_REPOS", {"at": float("inf"), "found": {}})):
            owner = owner._module() if hasattr(owner, "_module") else owner
            self.enterContext(mock.patch.object(owner, name, stand_in))
        forge_read._KEPT.clear()
        upsert_repo(self.connection, "/repos/team/app", remote="git@github.com:Example/app.git")
        upsert_repo(self.connection, "/repos/own/site", remote="https://github.com/example/site")
        self.set("dashboard.realms", "realm|work|Work|/repos/team/*")

    def set(self, key, value):
        connection = connect(self.path)  # its own: a test's stand-in run changes a setting from the run's thread
        try:
            writes.set_setting(connection, key, value or None)
        finally:
            connection.close()

    def ask(self, item, question):
        add_note(self.connection, item, "question", f"{question}\nOption: users (Recommended)\nOption: teams")

    def team(self, features=ALL, send="", roster=ROSTER):
        for key, value in (("features", features), ("send", send), ("areas", "work"), ("roster", roster), ("channel", "C00000001")):
            self.set(f"team.{key}", value)

    def view(self, path):
        status, _, body = self.request(f"/api/team/{path}", headers={"Cookie": self.cookie})
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def push(self, document, ids, mode="draft", **over):
        """The page's press on a shown document: `(status, answer)`, once its run ended."""
        body = {"feature": document["feature"], "mode": mode, "key": document["key"], "ids": ids, **over}
        status, _, answer = self.post("/api/team/press", body)
        return status, answer if status != 202 else self.ended(answer["run"])

    def ended(self, run):
        deadline = time.monotonic() + patience(20)
        while time.monotonic() < deadline:
            if press.RUNS[run]["state"] == "done" and not press._BUSY.locked():
                return press.RUNS[run]
            time.sleep(0.01)
        self.fail(f"the run did not end: {press.RUNS[run]}")

    def marks(self):
        return {row["key"]: json.loads(row["body"])["state"] for row in self.connection.execute(
            "SELECT key, body FROM state WHERE kind='watermark' AND key LIKE 'team:%' ORDER BY key")}

    def journal(self):
        """The `Team messages` rows, once each one ended."""
        deadline = time.monotonic() + patience(20)
        while time.monotonic() < deadline:
            rows = [row for row in self.journalled() if row[0].startswith("Team messages")]
            if all(code is not None for _, code in rows):
                return rows
            time.sleep(0.02)
        self.fail(f"a journal row did not end: {rows}")

    def everything(self):
        """Every place a name could stay: the whole database, and each run's stdin."""
        return "\n".join([*self.connection.iterdump(), *(text for text, _ in self.claude.runs)])


def login_of(query):
    """The login a search names by author, review or mention; "" for a search by repository."""
    found = re.search(r"(?<!-)(?:author|user-review-requested|mentions|reviewed-by):(\S+)", query.replace("author:@me reviewed-by", "reviewed-by"))
    return found[1] if found else ""
