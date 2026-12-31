"""Wins, badges and the quest (sd:15873): what landed, how well, and how far each shared goal is (sd:16525).

No figure is about one person: a win is a pull request with a name on it, a badge is a kind and not a count, people
stand in login order, and a goal's bar names nobody. A badge scores one person's pull request, so the gate decides
whose are read at all: the operator's, and those of a joined person who does not hide theirs."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from . import forge_read, jira_read, optin
from .messages import capped, day, landed, line, page_entry, scope, slug, week


class GoalsUnread(forge_read.Unread):
    """A goal with no figure, and why."""


FIX = re.compile(r"fix(?:\([^)]*\))?!?:", re.I)
PLAN = re.compile(r"^#+[ \t]*test plan\b(.*?)(?=^#|\Z)", re.I | re.M | re.S)
#: A failing run as a test tool or its reader names it.
FAILED = re.compile(r"\bFAIL(?:ED|URE)?\b|\bAssertionError\b|\b[Ff]ail(?:s|ed)?[- ]first\b")


def wins(connection, now, people, slugs, alone) -> dict:
    """What landed since this week's Monday, one patch for each pull request, in the order it landed."""
    monday = week(now)[2]
    pulls, by, _ = landed("wins", f"is:pr is:merged merged:>={monday.isoformat()}", people, slugs, alone)
    return {"patches": [{"title": line(pull["title"]), "url": pull["url"], "day": date.fromisoformat(day(pull["mergedAt"])).strftime("%A"),
                         "who": by.get(pull["url"], "a teammate")} for pull in pulls]}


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
    """Last week's kinds of badge, and who earned each one, in login order."""
    found, who = kinds(connection, now)[1], {}
    for login, earned in found.items():
        for kind in earned:
            who.setdefault(kind, []).append("me" if login == optin.ME else login)
    return {"stickers": [{"kind": kind, "who": who[kind]} for kind in (*(kind for kind, _ in KINDS), ANSWERED) if kind in who]}


def _part(connection, tracker: str, name: str, ours) -> dict | None:
    """One part of a goal, `state` done, open, blocked or unknown; None for one that does not count."""
    from sd_db import reads, tickets, workflow

    if tracker != "sd":
        held = tickets.issue_rows(connection, (tracker, name)).get((tracker, name))
        state = str(held["state"]).lower() if held is not None and held != tickets.PULL else None
        if state in ("open", "closed"):
            url = str(held["url"])
            return {"what": name, "url": url if url.startswith("https://") else "", "state": "done" if state == "closed" else "open"}
        return {"what": name, "url": "", "state": "unknown"}
    item = reads.item_by_id(connection, int(name))
    if item is None:
        return {"what": f"sd:{name}", "url": "", "state": "unknown"}
    if not ours(item=item):
        return None
    state = item["status"] if item["status"] in ("done", "blocked") else "open"
    if state == "open":
        try:
            named = workflow.item_blocked_by(item)
            there = reads.items_by_ids(connection, named)
            state = "blocked" if any(each not in there or there[each]["status"] != "done" for each in named) else "open"
        except ValueError:
            state = "unknown"
    return {"what": line(item["title"]), "url": f"/items/{name}", "state": state}


def _goal(connection, name: str, refs, epics: dict, alone: bool) -> dict:
    """One goal: what it names as `parts`, and how many tickets have each state, one ticket once."""
    owns, parts, states = (lambda item: True) if alone else optin.placed(connection), [], {}
    for ref in refs:
        if ref[1] in epics:
            url, held = epics[ref[1]]
            states.update({("jira", key): state for key, state in held.items()})
            parts.append({"what": ref[1], "url": url, "state": next((state for state in ("open", "blocked") if state in held.values()), "done")})
        elif part := _part(connection, *ref, owns):
            states[ref] = part["state"]
            parts.append(part)
    totals = {state: list(states.values()).count(state) for state in ("done", "open", "blocked", "unknown")}
    return {"name": line(name), "reason": "", "parts": parts, "totals": totals,
            "bar": f"{totals['done']} of {len(states)} done, {totals['open']} open, {totals['blocked']} blocked" + (f", {totals['unknown']} not known" if totals["unknown"] else "")}


def quest(connection, now, people, slugs, alone) -> dict:
    """Every goal of `team.quest`, and the one Notion page of them. A goal that was not read says why and has no figure, and
    no page is built then. The tickets below an epic are the team's, so with no team area none is read."""
    asked = optin.quest(connection)
    if not asked:
        return {"state": "unset", "reason": "Set team.quest to the items and tickets of the goal, as sd:12, github:owner/name#3 or jira:KEY-4."}
    epics, why = {}, ""
    try:
        epics = jira_read.tickets([] if alone else sorted({name for _, refs in asked for tracker, name in refs if tracker == "jira"}))
    except forge_read.Unread as problem:
        why = f"Jira was not read: {problem}."
    goals = [{"name": line(name), "reason": why, "parts": [], "totals": {}, "bar": ""} if why and any(tracker == "jira" for tracker, _ in refs)
             else _goal(connection, name, refs, epics, alone) for name, refs in asked]
    if any(goal["reason"] for goal in goals):
        return {"goals": goals, "state": "partial", "reason": "A goal was not read, so no page and no message is built."}
    rows = []
    for (_, refs), goal in zip(asked, goals):
        if goal["parts"]:
            # An item's title stays here, and so does a repository that is not the team's.
            named = {name for tracker, name in refs if tracker == "jira" or tracker == "github" and name.split("#")[0] in slugs}
            rows += [f"\n## {goal['name']}\n{goal['bar']}.", *(f"- {part['what']} {part['url']}".rstrip() for part in goal["parts"] if part["what"] in named and not part["url"].startswith("/"))]
    text = capped("The team's goals. A ticket counts once in each goal, and one that is blocked is not also open.", rows, 30000)
    return {"goals": goals, "entries": [page_entry(connection, "quest", "quest", text)] if rows and not alone else []}


def recap(connection, now, people) -> list[str]:
    """What the recap says of both, for the persons it may name; nothing of a feature that is off."""
    said = []
    if optin.on(connection, "badges"):
        named = {who["login"]: "me" if who["login"] == optin.ME else who["login"] for who in people}
        if earned := [f"{named[login]}: {', '.join(each)}" for login, each in kinds(connection, now)[1].items() if login in named]:
            said.append(f"Badges: {'; '.join(earned)}.")
    if optin.on(connection, "quest") and optin.quest(connection):
        for goal in quest(connection, now, people, (), False)["goals"]:
            if goal["reason"]:
                raise GoalsUnread(f"{goal['name']}: {goal['reason'].rstrip('.')}")
            if goal["parts"]:
                said.append(f"{goal['name']}: {goal['bar']}.")
    return said
