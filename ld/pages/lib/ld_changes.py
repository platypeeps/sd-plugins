"""The change history (sd:15926): an audit entry as rows, the job's read of what is new, and the Changes view.

`ld:changes` holds the windows of time still to read, oldest first, and since when each project and environment is read.
A page's rows and its window move in one transaction, so a run that stops anywhere reads on from there and stores no
change twice. A project or environment that is new in the settings puts the whole time kept back to read.

A row names who by the member's name as the service gives it, or by the token's or the application's. A mail address
is cut out of every text."""

from __future__ import annotations

import re

from . import ld_client, ld_store

#: The most pages one run, or one incident window, reads.
PAGES = 10
#: A window starts this long before the last one's end: the service's clock may be behind this machine's.
OVERLAP_MS = 5 * 60 * 1000
RESOURCE = re.compile(r"proj/([^:;/]+)(?:;[^:]*)?:env/([^:;/]+)(?:;[^:]*)?:flag/([^:;/]+)(?:;.*)?")
TURNED = re.compile(r"\bturned (on|off)\b", re.IGNORECASE)
MAIL = re.compile(r"[^\s@<>()]+@[^\s@<>()]+\.[^\s@<>()]+")
OWN = re.compile(r"sd dashboard flip ([0-9a-f]{32})")


def _text(value, most: int = 300) -> str:
    return MAIL.sub("…", " ".join(value.split()))[:most] if isinstance(value, str) else ""


def _who(entry: dict) -> str:
    member, token, app = (entry.get(name) if isinstance(entry.get(name), dict) else {} for name in ("member", "token", "app"))
    name = _text(f"{member.get('firstName') or ''} {member.get('lastName') or ''}")
    return name or ("a member" if member else f"token {_text(token.get('name')) or 'with no name'}" if token
                    else _text(app.get("name")) or "not known")


def parse(entry, held: dict) -> tuple[list[dict], bool]:
    """One audit entry as a row per flag of the projects and environments that are set, and whether all of it read."""
    accesses = entry.get("accesses") if isinstance(entry, dict) else None
    if not isinstance(accesses, list):
        return [], False
    at, ident = ld_client.iso(entry.get("date")), entry.get("_id")
    known = bool(at) and isinstance(ident, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", ident) is not None
    found, whole = {}, known
    for access in accesses:
        if not isinstance(access, dict) or not isinstance(access.get("resource"), str) or not isinstance(access.get("action"), str):
            whole = False
            continue
        match = RESOURCE.fullmatch(access["resource"])
        if not match or match[1] not in held["projects"] or match[2] != "*" and match[2] not in held["environments"]:
            continue
        row = found.setdefault((match[1], match[3]), {"environments": [], "actions": []})
        for name, value in (("environments", match[2]), ("actions", _text(access["action"], 60))):
            row[name] += [value] if value not in row[name] else []
    if not known:
        return [], False
    verb = _text(entry.get("titleVerb"))
    turned, own = TURNED.search(verb), OWN.search(str(entry.get("comment") or ""))
    return [{"id": f"{ident}:{project}:{flag}", "at": at, "project": project, "flag": flag, **row,
             "turned": turned[1].lower() if turned and "updateOn" in row["actions"] else "",
             "what": _text(entry.get("shortDescription")) or verb or ", ".join(row["actions"]),
             "comment": _text(entry.get("comment")), "who": _who(entry), "flip": own[1] if own else ""}
            for (project, flag), row in found.items()], whole


def _settle(connection, row: dict) -> None:
    """A flip whose end was not recorded is done once its own entry, of the same flag, environment and direction, is read."""
    key = f"ld:flip:{row['flip']}"
    flip = ld_store.row(connection, key) if row["flip"] else None
    if flip and flip["state"] in ("sending", "unknown") and (flip["project"], flip["flag"], flip["to"]) == (
            row["project"], row["flag"], row["turned"]) and flip["env"] in row["environments"]:
        ld_store.put(connection, key, {**flip, "state": "done", "said": f"{row['flag']} is {row['turned']} in {flip['env']}: "
                                       "the service's change history names this press."})


def _rekey(connection) -> None:
    """Move each change stored before its key held the project (sd:15926) to that key, what was told with it: the read
    would else store it a second time. One transaction, so a stop leaves every row where it was."""
    from sd_db.database import transaction

    # shortcut: every run looks at each row, drop this once no database holds such a row: KEEP_DAYS after its upgrade.
    with transaction(connection):
        for key, row in ld_store.rows(connection, "ld:change:").items():
            ident, project, flag = str(row.get("id")).split(":")[0], row.get("project"), row.get("flag")
            if project and flag and row["id"] == f"{ident}:{flag}":
                new = f"{ident}:{project}:{flag}"
                ld_store.put(connection, f"ld:change:{new}", {**row, **(ld_store.row(connection, f"ld:change:{new}") or {}), "id": new})
                ld_store.drop(connection, [key])


def sync(connection, held: dict, token: str) -> tuple[str, str]:
    """Read what is new, a bounded number of pages; `(state, reason)`. An `LdError` leaves the windows that remain."""
    from sd_db.database import transaction

    _rekey(connection)
    now = ld_client.now()
    top = ld_client.ms(now)
    kept = ld_store.row(connection, "ld:changes") or {}
    if ld_store.unread(kept, held):  # what an earlier run read of their time, it left out
        windows, start = [], top - ld_store.KEEP_DAYS * 86_400_000
    else:
        windows, start = [*kept["windows"]], kept["top"] - OVERLAP_MS
        if windows and windows[-1][1] >= start:  # nothing of it was read: one window, however many runs failed
            start = windows.pop()[0]
    windows.append([start, top])
    since = {kind: {name: kept.get(kind, {}).get(name, now) for name in held[kind]} for kind in ld_store.SCOPE}
    odd, body = 0, {**since, "windows": windows, "top": top, "at": now, "state": "partial", "reason": "the read did not end"}
    try:
        for _ in range(PAGES):
            if not windows:
                break
            start, end = windows[-1]
            entries = ld_client.changes(start - 1, end, token)
            read = [parse(entry, held) for entry in entries]
            odd += sum(not whole for _, whole in read)
            dates = [entry["date"] for entry in entries if isinstance(entry, dict) and type(entry.get("date")) is int]
            if len(entries) < ld_client.ENTRIES or not dates or min(dates) < start:
                windows.pop()
            else:
                # One more than the oldest, as `before` may leave its own moment out; never the same end twice.
                windows[-1] = [start, min(dates) + 1 if min(dates) + 1 < end else min(dates)]
            with transaction(connection):
                for rows, _ in read:
                    for row in rows:
                        key = f"ld:change:{row['id']}"
                        stored = ld_store.row(connection, key) or {}
                        if {**stored, **row} != stored:  # new, or of one more environment now
                            ld_store.put(connection, key, {**stored, **row})
                            _settle(connection, row)
                ld_store.put(connection, "ld:changes", body)
    except ld_client.LdError as error:
        refused = error.status in (401, 403)
        reason = f"the token was refused ({error})" if refused else str(error)
        ld_store.put(connection, "ld:changes", {**body, "state": "down" if refused else "partial", "reason": reason})
        raise
    said = [f"{odd} entr{'y was' if odd == 1 else 'ies were'} not understood"] if odd else []
    said += [f"changes before {ld_client.iso(windows[-1][1])} are read by the next runs"] if windows else []
    state = "partial" if said else "read"
    ld_store.put(connection, "ld:changes", {**body, "state": state, "reason": "; ".join(said)})
    return state, "; ".join(said)


def prune(connection) -> None:
    """Drop the changes and the flips past `KEEP_DAYS`. A stop leaves the rest to the next run."""
    edge = ld_store.before(ld_client.now(), days=ld_store.KEEP_DAYS)
    ld_store.drop(connection, [key for prefix in ("ld:change:", "ld:flip:")
                               for key, body in ld_store.rows(connection, prefix).items() if str(body.get("at")) < edge])


def shown(connection, held: dict, changes) -> list[dict]:
    """Changes as the views list them: one row per environment, with the flag's name and link, newest first."""
    names = {(flag["project"], flag["key"]): flag for flag in ld_store.flags(connection, held)}
    found = []
    for change in changes:
        flag = names.get((change["project"], change["flag"]), {})
        for environment in change["environments"]:
            if change["project"] in held["projects"] and environment in (*held["environments"], "*"):
                found.append({**{name: change[name] for name in ("at", "project", "flag", "turned", "what", "comment", "who")},
                              "id": f"{change['id']}:{environment}", "environment": environment, "name": flag.get("name") or change["flag"],
                              "production": environment == "*" or environment in held["production"], "here": bool(change["flip"]),
                              "url": (flag.get("env") or {}).get(environment, {}).get("url", ""),
                              "on": (flag.get("env") or {}).get(environment, {}).get("on")})
    return sorted(found, key=lambda row: (row["at"], row["id"]), reverse=True)


def document(connection, held: dict, now: str) -> dict:
    said = ld_store.read_state(connection, held, now, changes=True)
    rows = [] if held["unset"] else shown(connection, held, ld_store.rows(connection, "ld:change:").values())
    return {**said, "environments": held["environments"], "rows": rows}
