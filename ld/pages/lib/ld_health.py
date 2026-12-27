"""The Health view, the rail badge, the rows on Tickets, and the Trains view (sd:15926), from the stored flags.

    stale    not requested in any read environment for `ld.stale_days` days, by the service's own `inactive`
    differs  on in one read environment and off in another, with no change for `ld.stale_days` days
    remove   a temporary flag that is `launched` in every production environment, or off in every read one, with no
             change for `ld.debt_days` days

A flag with an environment that was not read, or whose use was not read, is in no list that needs it: a finding is
never claimed from what is not known."""

from __future__ import annotations

from sd_dashboard.v2.pages import attention

from . import ld_store

LABELS = {"remove": "Remove", "stale": "Stale", "differs": "Differs"}


def findings(flag: dict, held: dict, now: str) -> list[tuple[str, str, str]]:
    """`(kind, reason, since)` of each rule that names the flag."""
    env = [flag["env"].get(name) for name in held["environments"]]
    if not all(env) or not all(each["changed"] for each in env):
        return []
    stale, debt = (ld_store.before(now, days=held[name]) for name in ("stale_days", "debt_days"))
    changed, found = max(each["changed"] for each in env), []
    if all(each["status"] == "inactive" and each["requested"] <= stale for each in env):
        asked = max(each["requested"] for each in env)
        found.append(("stale", "nothing asked for it" if not asked else "last asked for", asked))
    if len({each["on"] for each in env}) == 2 and changed <= stale:
        on = [name for name, each in zip(held["environments"], env) if each["on"]]
        found.append(("differs", f"on in {', '.join(on)} alone", changed))
    if flag["temporary"] and changed <= debt:
        live = [flag["env"].get(name) for name in held["production"]]
        if live and all(each and each["status"] == "launched" for each in live):
            found.append(("remove", "one value for everybody in production", changed))
        elif not any(each["on"] for each in env):
            found.append(("remove", "off everywhere", changed))
    return found


def rows(connection, held: dict, now: str) -> list[dict]:
    items = {(line["project"], line["flag"]): line["item"] for line in lines(connection)[0]}
    order = list(LABELS)
    found = [{"id": f"{kind}:{flag['project']}:{flag['key']}", "kind": kind, "label": LABELS[kind], "reason": reason, "since": since,
              "project": flag["project"], "flag": flag["key"], "name": flag["name"], "ticket": flag["ticket"],
              "item": items.get((flag["project"], flag["key"])),
              "url": next((each["url"] for each in flag["env"].values() if each["url"]), "")}
             for flag in ld_store.flags(connection, held) for kind, reason, since in findings(flag, held, now)]
    return sorted(found, key=lambda row: (order.index(row["kind"]), row["since"], row["id"]))


def document(connection, held: dict, now: str) -> dict:
    said = ld_store.read_state(connection, held, now)
    found = [] if held["unset"] else rows(connection, held, now)
    return {**said, "rows": found, "attention": attention(["caution"] * len(found), {"caution": "flags to look at", "ok": "flags to look at"})}


def issues(connection, now: str) -> list[dict]:
    """The flags to remove, as rows of Your tickets. A read that was not whole says so on each."""
    held = ld_store.settings(connection)
    if held["unset"]:
        return []
    said = ld_store.read_state(connection, held, now)
    unsure = "" if said["state"] == "read" else f" (from a read that was not whole: {said['reason']})"
    return [{"key": f"ld:{row['project']}:{row['flag']}", "title": f"Remove the flag {row['name']}", "tracker": "launchdarkly", "ref": row["flag"],
             "url": row["url"], "state": "open" if said["state"] == "read" else said["state"],
             "reason": f"{row['reason']} since {row['since'][:10]}{unsure}", "updated_at": row["since"]}
            for row in rows(connection, held, now) if row["kind"] == "remove"]


def lines(connection) -> tuple[list[dict], str]:
    """`ld.switches` as it is stored, and why it did not read in full."""
    from sd_dashboard import setting_rows

    text, _, problem = setting_rows.text(connection, "ld.switches")
    found, wrong = ld_store.switches(text or "")
    return found, f"ld.switches was {problem}" if problem else f"ld.switches: {wrong[0]}" if wrong else ""


def trains(connection, held: dict, now: str) -> dict:
    """Each train that `ld.switches` names, with its flag as it was last read."""
    said = ld_store.read_state(connection, held, now)
    found, problem = lines(connection)
    if held["unset"]:
        return {**said, "rows": []}
    if problem:
        said = {**said, "state": "partial" if said["state"] == "read" else said["state"], "reason": "; ".join(filter(None, (said["reason"], problem)))}
    elif not found:
        return {**said, "state": "unset", "reason": "No train is named. Add a line for each to ld.switches on Settings, Plugins, Flags.", "rows": []}
    flags = {(flag["project"], flag["key"]): flag for flag in ld_store.flags(connection, held)}
    return {**said, "rows": [{"id": f"{line['item']}:{line['project']}:{line['flag']}", "repo": line["repo"], "item": line["item"], **shown(flags.get(
        (line["project"], line["flag"])), held, line)} for line in found]}


def shown(flag: dict | None, held: dict, line: dict | None = None) -> dict:
    """A flag as the page draws it: every environment that is set, None for one that was not read."""
    if flag is None:
        return {"project": line["project"], "flag": line["flag"], "name": line["flag"], "ticket": "", "changed": "", "read": False,
                "env": dict.fromkeys(held["environments"])}
    return {"project": flag["project"], "flag": flag["key"], "name": flag["name"], "ticket": flag["ticket"], "read": True,
            "changed": max((each["changed"] for each in flag["env"].values()), default=""),
            "env": {name: flag["env"].get(name) for name in held["environments"]}}


def flags(connection, held: dict, now: str) -> dict:
    said = ld_store.read_state(connection, held, now)
    items = {(line["project"], line["flag"]): line["item"] for line in lines(connection)[0]}
    return {**said, "rows": [] if held["unset"] else [
        {"id": f"{flag['project']}:{flag['key']}", "item": items.get((flag["project"], flag["key"])), "temporary": flag["temporary"],
         **shown(flag, held)} for flag in ld_store.flags(connection, held)]}
