"""What the Flags plugin's tests share (sd:15926): a core with its page, and `Service`, a stand-in for the one way out of the
machine. It answers from a small account of invented names and records each request. No test reaches a network: the stand-in
replaces `ld_client.transport`, and a lookup of any other host fails the test."""

from __future__ import annotations

import json
import os
import socket
import sys
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from tests.test_pages import PACK, core_without_ours, entries  # first: it puts the core on the path
from tests.plugin_live import live

if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402
from sd_db import connect, writes  # noqa: E402
from test_workflow_actions import BrowserSession  # type: ignore[import-not-found]  # noqa: E402

client, store, changes, sync, health, window, flip = (live("ld", f"ld_{name}") for name in (
    "client", "store", "changes", "sync", "health", "window", "flip"))

NOW = "2026-09-09T12:00:00.000Z"
MINUTE, DAY = 60_000, 86_400_000
T0 = 1_788_955_200_000  # NOW in milliseconds
READ, WRITE = "READ-SENTINEL", "WRITE-SENTINEL"
ONE, TWO, PROD, FLAG = "env-one", "env-two", "env-prod", "flag-new-checkout"
SPEC = "proj/{project}:env/{env}:flag/{flag}"


def env(on=False, version=1, changed=T0 - 100 * DAY, name=PROD, key=FLAG):
    return {"on": on, "version": version, "lastModified": changed, "archived": False, "salt": "SALT",
            "_site": {"href": f"/projects/proj-alpha/flags/{key}/targeting?env={name}", "type": "text/html"}}


def flag(key=FLAG, name="New checkout", temporary=True, **envs):
    """A flag of the list answer; `envs` overrides `env(…)` arguments per environment, as `prod={"on": True}`."""
    return {"key": key, "name": name, "temporary": temporary, "archived": False, "tags": ["pay"], "creationDate": T0 - 200 * DAY,
            "description": "for ABC-12", "_maintainer": {"email": "one@example.test"},
            "environments": {each: env(name=each, key=key, **envs.get(each.removeprefix("env-"), {})) for each in (ONE, TWO, PROD)}}


def entry(ident, minutes, environment=PROD, project="proj-alpha", key=FLAG, action="updateOn", verb="turned on the flag", **over):
    """An audit entry `minutes` before NOW."""
    return {"_id": ident, "date": T0 - int(minutes * MINUTE), "kind": "flag", "titleVerb": verb, "shortDescription": "", "comment": "",
            "accesses": [{"action": action, "resource": SPEC.format(project=project, env=environment, flag=key)}],
            "member": {"_id": "m1", "firstName": "Member", "lastName": "One", "email": "one@example.test"}, **over}


class Service:
    """`requests` holds each `(method, path, query, headers, body)`. `fail` maps a path's part to `(status, body, headers)`,
    or to an exception the transport raises; `on_patch` runs in place of the change a PATCH makes."""

    def __init__(self):
        self.requests, self.fail, self.entries, self.on_patch, self.use = [], {}, [], None, {}
        self.flags = {"proj-alpha": [flag()], "proj-beta": []}

    def __call__(self, method, url, headers, data):
        parts, body = urlsplit(url), json.loads(data) if data else None
        query = parse_qs(parts.query)
        self.requests.append((method, parts.path, query, dict(headers), body))
        assert f"{parts.scheme}://{parts.netloc}" == "https://app.launchdarkly.com", url
        for part, answer in self.fail.items():
            if part in f"{method} {parts.path}?{parts.query}":
                if isinstance(answer, BaseException):
                    raise answer
                status, said, more = answer
                return status, more, said if isinstance(said, bytes) else json.dumps(said).encode()
        return 200, {}, json.dumps(self.answer(method, parts.path, query, body)).encode()

    def answer(self, method, path, query, body):
        words = path.split("/")[3:]
        if words[0] == "auditlog":
            after, before, limit = (int(query[name][0]) for name in ("after", "before", "limit"))
            found = sorted((row for row in self.entries if after <= row["date"] <= before), key=lambda row: -row["date"])
            return {"items": found[:limit]}
        if words[0] == "flag-statuses":
            return {"items": [{"name": name, "lastRequested": asked, "_links": {"parent": {"href": f"/api/v2/flags/{words[1]}/{key}"}}}
                              for (environment, key), (name, asked) in self.use.items() if environment == words[2]]}
        if len(words) == 2:
            rows, at, limit = self.flags[words[1]], int(query["offset"][0]), int(query["limit"][0])
            more = {"next": {"href": "x"}} if at + limit < len(rows) else {}
            return {"items": rows[at:at + limit], "totalCount": len(rows), "_links": more}
        one = next(row for row in self.flags[words[1]] if row["key"] == words[2])
        if method == "PATCH":
            state = one["environments"][body["environmentKey"]]
            if self.on_patch:
                return self.on_patch(state) or one
            state.update(on=body["instructions"][0]["kind"] == "turnFlagOn", version=state["version"] + 1, lastModified=T0)
        return one

    def sent(self, method="PATCH"):
        return [row for row in self.requests if row[0] == method]


class LdCase(BrowserSession):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(v2, "CORE", core_without_ours()))
        self.addCleanup(plugins.install, [])
        plugins.install(entries(["ld"]))
        self.assertEqual(plugins.SKIPPED, [])
        self.enterContext(mock.patch.dict(os.environ, {"SD_LD_READ_TOKEN": READ}))
        os.environ.pop("SD_LD_WRITE_TOKEN", None)
        self.service, self.moment, self.told, self.notified = Service(), NOW, [], 0
        for owner, name, stand_in in ((client, "transport", self.service), (client, "now", lambda: self.moment),
                                      (sync, "subprocess", SimpleNamespace(DEVNULL=None, run=self.notify))):
            self.enterContext(mock.patch.object(owner._module(), name, stand_in))
        client._HELD.clear()
        self.enterContext(mock.patch.object(socket, "getaddrinfo", self.no_name(socket.getaddrinfo)))
        for key, value in (("projects", "proj-alpha"), ("environments", f"{ONE}, {TWO}, {PROD}"), ("production", PROD)):
            self.set(f"ld.{key}", value)

    def notify(self, argv, **_):
        self.told.append(argv)
        return SimpleNamespace(returncode=self.notified)

    @staticmethod
    def no_name(real):
        def look(host, *args, **kwargs):
            if host not in ("127.0.0.1", "localhost", "::1", None):
                raise AssertionError(f"a test reached for {host}")
            return real(host, *args, **kwargs)
        return look

    def set(self, key, value):
        connection = connect(self.path)
        try:
            writes.set_setting(connection, key, value or None)
        finally:
            connection.close()

    def sync(self, code=0):
        said = []
        self.assertEqual(sync.run(self.connection, said.append), code, said)
        return "\n".join(said)

    def rows(self, prefix):
        return store.rows(self.connection, prefix)

    def view(self, path, status=200):
        got, _, body = self.request(f"/api/ld/{path}", headers={"Cookie": self.cookie})
        self.assertEqual(got, status, body)
        return json.loads(body)

    def off_the_hub(self):
        self.enterContext(mock.patch("sd_db.database.served_by", lambda connection: "a hub"))
