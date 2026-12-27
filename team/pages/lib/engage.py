"""Wins, badges and the quest (sd:15873): what landed, how well, and how far the shared goal is.

No figure is about one person: a win is a pull request with a name on it, a badge is a kind and not a count, people
stand in login order, and the quest's bar names nobody. A badge scores one person's pull request, so the gate decides
whose are read at all: the operator's, and those of a joined person who does not hide theirs."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import forge_read, optin
from .messages import day, landed, line, scope, slug, week

FIX = re.compile(r"fix(?:\([^)]*\))?!?:", re.I)
PLAN = re.compile(r"^#+[ \t]*test plan\b(.*?)(?=^#|\Z)", re.I | re.M | re.S)
#: A failing run as a test tool or its reader names it.
FAILED = re.compile(r"\bFAIL(?:ED|URE)?\b|\bAssertionError\b|\b[Ff]ail(?:s|ed)?[- ]first\b")


def wins(connection, now, people, slugs, alone) -> dict:
    since = (now - timedelta(days=7)).date().isoformat()
    rows, _ = landed("wins", f"is:pr is:merged merged:>={since}", people, slugs, alone)
    names = [f"by {name}" for name in ("me", *(who["login"] for who in people[1:]), "a teammate")]
    return {"period": f"since {since}", "rows": sorted(rows, key=lambda row: names.index(row["why"]))}


def _green(pull: dict) -> bool:
    """Green at the first try: no commit of it ever failed a check, and the last one passed."""
    # shortcut: a commit that a force-push took away is not seen, read the timeline's head changes if that misleads.
    states = [(node["commit"]["statusCheckRollup"] or {}).get("state") for node in pull["commits"]["nodes"]]
    return pull["commits"]["totalCount"] == len(states) > 0 and states[-1] == "SUCCESS" and not {"FAILURE", "ERROR"} & set(states)


def _tested(pull: dict) -> bool:
    plan = PLAN.search(pull["body"].replace("\r\n", "\n"))
    return bool(FIX.match(pull["title"]) and plan and FAILED.search(plan[1]))


KINDS = (("first-pass green", _green), ("a fix with its failing test", _tested),
         ("net lines deleted", lambda pull: pull["deletions"] > pull["additions"]))
ANSWERED = "a review answered within the hour"


def _answered(asked: list[datetime], given: list[datetime]) -> bool:
    return any(timedelta(0) <= answer - request <= timedelta(hours=1) for request in asked for answer in given)


def kinds(connection, now) -> tuple[str, dict[str, list[str]]]:
    """The last whole week, and the kinds of badge each person earned in it: `{login: kinds}`, those with none left out."""
    people, slugs = optin.people(connection, "badges"), optin.repositories(connection, "badges")
    alone = not optin.areas(connection) or bool(optin.roster(connection)[1])
    period, start, end = week(now)
    if not (alone or slugs):
        return period, {}
    merged = f"is:pr is:merged merged:{start.isoformat()}..{(end - timedelta(seconds=1)).isoformat()}{scope(slugs)}"
    # A review is of another person's work, so alone none is read.
    own, reviewed = forge_read.deeds({who["login"]: f"{merged} author:{who['login']}" for who in people},
                                     {} if alone else {who["login"]: f"{merged} -author:{who['login']} reviewed-by:{who['login']}" for who in people})
    found = {}
    for who in people:
        pulls = [pull for pull in own[who["login"]] if alone or slug(pull).lower() in slugs]
        earned = [kind for kind, holds in KINDS if any(holds(pull) for pull in pulls)]
        if any(_answered(pull["asked"], pull["given"]) for pull in reviewed.get(who["login"], ()) if slug(pull).lower() in slugs):
            earned.append(ANSWERED)
        if earned:
            found[who["login"]] = earned
    return period, found


def badges(connection, now, people, slugs, alone) -> dict:
    period, found = kinds(connection, now)
    return {"period": period, "rows": [{"what": "me" if login == optin.ME else login, "url": "", "since": "", "why": ", ".join(earned)}
                                       for login, earned in found.items()]}


def _part(connection, tracker: str, name: str, ours) -> tuple[dict, str]:
    """One part of the quest as a row, and `done`, `open`, `unknown`, or "" for one that does not count."""
    from sd_db import reads, tickets

    row = {"what": name, "url": "", "since": ""}
    if tracker != "sd":
        held = tickets.issue_rows(connection, (tracker, name)).get((tracker, name))
        state = str(held["state"]).lower() if held is not None and held != tickets.PULL else None
        if state in ("open", "closed"):
            url = str(held["url"])
            return {**row, "url": url if url.startswith("https://") else "", "why": "done" if state == "closed" else "open"}, "done" if state == "closed" else "open"
        return {**row, "why": "not known: " + ("no row of it was read here" if state is None else "its row has no open or closed state")}, "unknown"
    item, row["what"] = reads.item_by_id(connection, int(name)), f"sd:{name}"
    if item is None:
        return {**row, "why": "not known: no such item"}, "unknown"
    if not ours(item=item):
        return {**row, "why": "in no team area, so not counted"}, ""
    return {"what": f"{line(item['title'])} (sd:{name})", "url": f"/items/{name}", "since": day(item["status_since"] or item["created"]),
            "why": item["status"].replace("_", " ")}, "done" if item["status"] == "done" else "open"


def quest(connection, now, people, slugs, alone) -> dict:
    parts = optin.quest(connection)
    if not parts:
        return {"state": "unset", "reason": "Set team.quest to the items and tickets of the goal, as sd:12, github:owner/name#3 or jira:KEY-4."}
    found = [_part(connection, tracker, name, (lambda item: True) if alone else optin.placed(connection)) for tracker, name in parts]
    said = [state for _, state in found if state]
    done, unknown = said.count("done"), said.count("unknown")
    return {"period": f"{done} of {len(said)} done" + (f", {unknown} not known" if unknown else ""), "bar": {"done": done, "total": len(said)},
            "rows": [row for row, _ in found]}


def recap(connection, now, people) -> list[str]:
    """What the recap says of both, for the persons it may name; nothing of a feature that is off."""
    said = []
    if optin.on(connection, "badges"):
        named = {who["login"]: "me" if who["login"] == optin.ME else who["login"] for who in people}
        if earned := [f"{named[login]}: {', '.join(each)}" for login, each in kinds(connection, now)[1].items() if login in named]:
            said.append(f"Badges: {'; '.join(earned)}.")
    if optin.on(connection, "quest") and optin.quest(connection):
        said.append(f"Quest: {quest(connection, now, people, (), False)['period']}.")
    return said
