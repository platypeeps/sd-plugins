"""The plugin's rows and settings (sd:15926): what `sd-ld sync` keeps in the workflow database and every view reads.

One `state` row of kind `watermark` per key: `ld:flag:<project>:<flag>`, `ld:change:<entry>:<flag>`, `ld:flip:<nonce>`,
`ld:read:<project>`, and the change history's own `ld:changes`. No row holds a token or a mail address."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from . import ld_client

KEEP_DAYS = 30
#: The settings that say which changes are kept. A name new in one was left out of every earlier read of the history.
SCOPE = ("projects", "environments")
WORDS = ("projects", "environments", "production", "notify")
OLD = timedelta(days=1)


def settings(connection) -> dict:
    """The settings as the views and the job read them; `unset` is why the plugin is off, "" when it is on."""
    from sd_db import writes

    names = (*WORDS, "flip", "stale_days", "debt_days", "ticket_pattern")
    held = writes.read_settings(connection, [f"ld.{name}" for name in names])
    out = {name: str(held.get(f"ld.{name}") or "").strip() for name in names}
    for name in WORDS:
        words = dict.fromkeys(word.strip() for word in out[name].split(","))
        out[name] = [word for word in words if ld_client.KEY.fullmatch(word)]
    for name in ("stale_days", "debt_days"):
        out[name] = int(out[name]) if out[name].isdecimal() and int(out[name]) else 30
    out["production"] = out["production"] or out["environments"]
    missing = [f"ld.{name}" for name in ("projects", "environments") if not out[name]]
    out["unset"] = f"Set {' and '.join(missing)} on Settings, Plugins, Flags." if missing else ""
    try:
        re.compile(out["ticket_pattern"])
    except re.error as problem:
        out["unset"] = out["unset"] or f"ld.ticket_pattern is not a regular expression: {problem}."
    return out


def rows(connection, prefix: str) -> dict[str, dict]:
    """Every row under `prefix`, by key. A body that is no object is left out."""
    found = {}
    for row in connection.execute("SELECT key, body FROM state WHERE kind='watermark' AND substr(key, 1, ?)=? ORDER BY id",
                                  (len(prefix), prefix)):
        try:
            body = json.loads(row["body"])
        except (TypeError, ValueError):
            continue
        if isinstance(body, dict):
            found[row["key"]] = body
    return found


def row(connection, key: str) -> dict | None:
    return rows(connection, key).get(key)


def put(connection, key: str, body: dict) -> None:
    from sd_db import writes

    writes.record_state(connection, "watermark", key=key, body=body)


def drop(connection, keys) -> None:
    for key in keys:
        connection.execute("DELETE FROM state WHERE kind='watermark' AND key=?", (key,))


def forget(connection) -> int:
    """Delete every row of the plugin, in one statement: a stop leaves all of them or none."""
    return connection.execute("DELETE FROM state WHERE kind='watermark' AND (substr(key, 1, 3)='ld:')").rowcount


def before(moment: str, **past) -> str:
    """The time `past` (days, minutes) before `moment`, in the rows' own form."""
    return ld_client.iso(ld_client.ms(moment) - round(timedelta(**past).total_seconds() * 1000))


def on_hub(connection) -> bool:
    from sd_db.database import served_by

    return served_by(connection) is None


def flags(connection, held: dict) -> list[dict]:
    """The stored flags of the projects that are set, by project and key, archived ones left out."""
    order = {project: at for at, project in enumerate(held["projects"])}
    found = [body for body in rows(connection, "ld:flag:").values() if body.get("project") in order and not body.get("archived")]
    return sorted(found, key=lambda body: (order[body["project"]], body["key"]))


def unread(kept: dict, held: dict) -> list[str]:
    """The projects and environments of the settings that the change history `kept` was not read for."""
    return [name for kind in SCOPE for name in held[kind] if name not in kept.get(kind, {})]


def read_state(connection, held: dict, now: str, changes: bool = False) -> dict:
    """`{state, reason, at}` of the stored read, as a page's document says it: the flags', or the change history's."""
    if held["unset"]:
        return {"state": "unset", "reason": held["unset"], "at": ""}
    named = {"the change history": "ld:changes"} if changes else {project: f"ld:read:{project}" for project in held["projects"]}
    found = {name: row(connection, key) for name, key in named.items()}
    if not any(found.values()):
        return {"state": "down", "reason": "No read has ended yet. sd-ld sync reads, on the hub.", "at": ""}
    said = [f"{name}: {body['reason'] if body else 'not read yet'}" for name, body in found.items() if not body or body["state"] != "read"]
    if changes and (new := unread(found["the change history"], held)):
        said.append(f"the changes of {', '.join(new)} are not read yet")
    at = min((body["at"] for body in found.values() if body), default="")
    if datetime.fromisoformat(now.replace("Z", "+00:00")) - datetime.fromisoformat(at.replace("Z", "+00:00")) > OLD:
        said.append(f"the last read ended {at}, more than a day ago")
    unset = {body["state"] for body in found.values() if body} == {"unset"}
    return {"state": ("unset" if unset else "partial") if said else "read", "reason": "; ".join(said), "at": at}


def switches(text: str) -> tuple[list[dict], list[str]]:
    """`ld.switches`: each train and its flag, and what is wrong with a line that does not read."""
    found, problems = [], []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        pairs = [word.partition("=") for word in line.split()]
        fields = {name: value for name, _, value in pairs}
        if len(pairs) != 4 or set(fields) != {"repo", "item", "project", "flag"} or not all(fields.values()):
            problems.append(f"line {number}: not repo=<owner/name> item=<id> project=<key> flag=<key>, each once")
        elif not fields["item"].isdecimal() or not int(fields["item"]):
            problems.append(f"line {number}: item is not an item's number")
        elif not (ld_client.KEY.fullmatch(fields["project"]) and ld_client.KEY.fullmatch(fields["flag"])):
            problems.append(f"line {number}: project or flag is not a key")
        else:
            found.append({**fields, "item": int(fields["item"])})
    return found, problems
