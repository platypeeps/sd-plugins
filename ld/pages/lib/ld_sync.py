"""What `sd-ld sync` does (sd:15926), every 10 minutes on the hub: read the flags and the changes, prune, and notify.

    step      state moved                       a stop or failure there          what recovers it
    limit     `ld:limit`                        a 429 ends the run, exit 1       the first run after the reset; exit 1 until then
    flags     `ld:flag:`, one page at a time    a page fails, the count differs  exit 1, no row deleted; the next run reads all
    record    `ld:read:<project>`               the run stops before it          the views show the last read's age
    changes   `ld:change:` and its window       the run stops, a page fails      the window left is read by the next run
    changes   the window, all 30 days           a new project or environment     its earlier changes are read, with no message
    prune     old `ld:change:` and `ld:flip:`   the run stops                    the next run drops the rest
    notify    `told` on the change              the run stops after the send     the pack's key sends it once

Every request is a GET with the reading token."""

from __future__ import annotations

import re
import subprocess

from . import ld_changes, ld_client, ld_store

LAUNCHED = ("new", "active", "inactive", "launched")


def _ticket(pattern: str, row: dict) -> str:
    texts = [row.get("key"), row.get("name"), *(row.get("tags") if isinstance(row.get("tags"), list) else []), row.get("description")]
    found = next(filter(None, (re.search(pattern, text) for text in texts if isinstance(text, str))), None) if pattern else None
    return found[0][:60] if found else ""


def environment(row, asked: str = "", status: str = "") -> dict | None:
    """One environment of a flag's answer as it is stored, or None when it does not read."""
    if not isinstance(row, dict) or type(row.get("on")) is not bool or type(row.get("version")) is not int:
        return None
    site = row.get("_site") if isinstance(row.get("_site"), dict) else {}
    href = site.get("href") if isinstance(site.get("href"), str) else ""
    return {"on": row["on"], "version": row["version"], "changed": ld_client.iso(row.get("lastModified")),
            "url": f"{ld_client.HOST}{href}" if re.fullmatch(r"/(?!/)[!-~]*", href) else "", "status": status, "requested": asked}


def flag(row, project: str, held: dict, statuses: dict) -> tuple[dict | None, bool]:
    """One flag of the list as its row, and whether every environment asked for read."""
    if not isinstance(row, dict) or not isinstance(row.get("key"), str) or not ld_client.KEY.fullmatch(row["key"]):
        return None, False
    given = row.get("environments") if isinstance(row.get("environments"), dict) else {}
    found = {}
    for name in held["environments"]:
        status, asked = statuses.get(name, {}).get(row["key"], ("", ""))
        found[name] = environment(given.get(name), asked, status if status in LAUNCHED else "")
    read = {name: each for name, each in found.items() if each}
    return {"project": project, "key": row["key"], "name": ld_changes._text(row.get("name")) or row["key"], "temporary": row.get("temporary") is True,
            "archived": row.get("archived") is True, "tags": [ld_changes._text(tag, 60) for tag in (row.get("tags") if isinstance(row.get("tags"), list) else []) if isinstance(tag, str)],
            "created": ld_client.iso(row.get("creationDate")), "ticket": _ticket(held["ticket_pattern"], row), "env": read}, len(read) == len(found)


def _project(connection, project: str, held: dict, token: str) -> tuple[str, str]:
    """Read one project's flags; `(state, reason)`. A row is deleted only after a read whose count matched."""
    from sd_db.database import transaction

    statuses, said, odd = {}, [], 0
    for name in held["environments"]:
        try:
            statuses[name] = ld_client.statuses(project, name, token)
        except ld_client.LdError as error:
            if error.status in (401, 403, 429):
                raise
            said.append(f"no use of a flag in {name}: {error}")
    prefix, listed, total = f"ld:flag:{project}:", set(), None
    before = ld_store.rows(connection, prefix)
    try:
        for items, total, last in ld_client.flags(project, held["environments"], token):
            with transaction(connection):
                for each in items:
                    row, whole = flag(each, project, held, statuses)
                    odd += not whole
                    if row:
                        listed.add(prefix + row["key"])
                        if before.get(prefix + row["key"]) != row:
                            ld_store.put(connection, prefix + row["key"], row)
    except ld_client.LdError as error:
        if error.status in (401, 403, 429):
            raise
        return "partial", "; ".join([*said, f"not every page of flags was read: {error}"])
    if odd:
        said.append(f"{odd} flag{'' if odd == 1 else 's'} did not read in full")
    if not last or total != len(listed):
        said.append(f"{len(listed)} flags were read and the service counts {total if total is not None else 'none'}")
    else:
        with transaction(connection):
            ld_store.drop(connection, set(before) - listed)
    return ("partial" if said else "read"), "; ".join(said)


def _notify(connection, held: dict) -> bool:
    """One message for each new on or off change of the last day in an environment `ld.notify` names; false when one did
    not go. It holds the environment and where to look: no flag and no name. What was before the job first read a project
    or an environment is no news."""
    kept, edge = ld_store.row(connection, "ld:changes") or {}, ld_store.before(ld_client.now(), days=1)
    projects, since = (kept.get(kind, {}) for kind in ld_store.SCOPE)
    sent = True
    for key, row in ld_store.rows(connection, "ld:change:").items():
        environments = [name for name in row["environments"] if name in held["notify"] and name in since
                        and row["at"] >= max(edge, since[name], projects.get(row["project"], ""))]
        if not environments or not row["turned"] or row.get("told"):
            continue
        done = subprocess.run(["sd", "notify", f"A flag changed in {', '.join(environments)}",  # noqa: S603, S607
                               "See Flags, Changes, on the dashboard: /ld#view=changes", "--key", key],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=120, check=False)
        if done.returncode == 0:
            ld_store.put(connection, key, {**row, "told": True})
        sent = sent and done.returncode == 0
    return sent


def run(connection, say=print) -> int:
    """One run; its exit code. 0: the plugin is off, or every flag read in full and every message went. 1: a read or a
    message failed, the service's limit left a read out, or a setting is wrong."""
    held, now = ld_store.settings(connection), ld_client.now()
    if held["unset"]:
        say(f"sd-ld: off: {held['unset']}")
        return int(all(held[kind] for kind in ld_store.SCOPE))  # both are set, so another setting stops every read
    limited = (ld_store.row(connection, "ld:limit") or {}).get("until", "")
    if limited > now:
        say(f"sd-ld: the service's limit resets at {limited}: nothing was read")
        return 1
    token, why = ld_client.reading_token(connection)

    def record(project: str, state: str, reason: str) -> None:
        ld_store.put(connection, f"ld:read:{project}", {"at": ld_client.now(), "state": state, "reason": reason})
        say(f"sd-ld: {project}: {state}{f': {reason}' if reason else ''}")

    if not token:
        for project in held["projects"]:
            record(project, "unset", why)
        return 1
    failed = False
    for name in (*held["projects"], None):
        try:
            if name is None:
                state, reason = ld_changes.sync(connection, held, token)
                say(f"sd-ld: changes: {state}{f': {reason}' if reason else ''}")
            else:
                state, reason = _project(connection, name, held, token)
                record(name, state, reason)
                failed |= state != "read"
        except ld_client.LdError as error:
            state = "down" if error.status in (401, 403) else "partial"
            reason = f"the token was refused ({error})" if state == "down" else str(error)
            if name is None:
                say(f"sd-ld: changes: {state}: {reason}")
            else:
                record(name, state, reason)
            if error.status == 429:
                ld_store.put(connection, "ld:limit", {"until": error.until})
                say(f"sd-ld: the service's limit resets at {error.until}: the run stops here")
                return 1
            failed = True
    ld_changes.prune(connection)
    return int(not _notify(connection, held) or failed)
