"""Flags, at /ld (sd:15926): LaunchDarkly's feature flags, from the rows `sd-ld sync` keeps in the workflow database.

Every view reads those rows, so it works on every machine and costs the service no call. Two reads are live, on the hub:
the Incident view (`lib/ld_window.py`) and the dialog of a flip (`lib/ld_flip.py`). The one write is that flip: the
operator's own press, one flag and one environment at a time, a command of the execution journal. The page has no `Area`:
a public repository names no employer's area, so the operator's `ld.area` places it, and unset it lists under Plugins."""

from __future__ import annotations

from sd_dashboard.command_journal import Command, key
from sd_dashboard.v2.pages import Api, Page, Setting

from .lib import ld_store


def _view(name: str):
    def read(read):
        from .lib import ld_changes, ld_client, ld_flip, ld_health

        held, now = ld_store.settings(read.connection), ld_client.now()
        build = {"flags": ld_health.flags, "changes": ld_changes.document, "health": ld_health.document, "trains": ld_health.trains}[name]
        return {"read": read.now, "environments": held["environments"], "production": held["production"], **build(read.connection, held, now),
                "unknown": [] if held["unset"] else ld_flip.recent(read.connection, held, now)}

    return read


def _one(read, name: str) -> str:
    return (read.parameters.get(name) or [""])[0]


def _window(read):
    from .lib import ld_client, ld_window

    held = ld_store.settings(read.connection)
    try:
        found = ld_window.document(read.connection, held, _one(read, "at"), _one(read, "minutes"), ld_client.now())
    except ValueError as problem:
        return 400, {"error": str(problem)}
    return {"read": read.now, "environments": held["environments"], **found}


def _preview(read):
    from .lib import ld_client, ld_flip

    try:
        return ld_flip.preview(read.connection, {name: _one(read, name) for name in ld_flip.SUBJECT}, ld_client.now())
    except ValueError as problem:
        return 400, {"error": str(problem)}


def _flip(payload, principal):
    from .lib import ld_flip

    return ld_flip.flip(payload, principal)


def _issues(read):
    from .lib import ld_client, ld_health

    return ld_health.issues(read.connection, ld_client.now())


PAGE = Page(section="Flags", routes=("/ld",), html="ld.html", item="sd:15926",
            api=(*(Api(f"/api/ld/{name}", _view(name)) for name in ("flags", "changes", "health", "trains")),
                 Api("/api/ld/window", _window, query=True), Api("/api/ld/flip/preview", _preview, query=True),
                 Api("/api/ld/flip", write=_flip)),
            count="/api/ld/health", live=True, issues=_issues,
            commands=(Command(r"/api/ld/flip", "Flip flag", key("flag", "env", "to")),),
            settings=(Setting("ld.switches", "The flag that is a train's switch, one train a line: repo=<owner/name> "
                              "item=<id> project=<key> flag=<key>.", lines=True, problems=lambda text: ld_store.switches(text)[1]),))
