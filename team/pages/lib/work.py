"""The team wall and the review load (sd:15870): what is worked on, and on whom it waits. The wall has a Notion copy (sd:15872).

Whose a pull request is, and whom it asks for a review, comes from the search that found it, one per person the gate
answers. Every other one shows as work: "a teammate" wrote it, "a reviewer" has it. No figure is about one person."""

from __future__ import annotations

from . import forge_read, optin
from .messages import capped, day, line, name, page_entry, parts, scope, slug

LANDING = ("pending", "running", "tripped")
REVIEW = "is:pr is:open draft:false archived:false"


def _me(login: str) -> str:
    return "me" if login == optin.ME else login


def _named(people, found, kind: str) -> dict[str, list[str]]:
    """`{url: names}` of the pull requests each person's `kind` search found, the operator's name first."""
    names: dict[str, list[str]] = {}
    for who in people:
        for pull in found.get((who["login"], kind), ()):
            names.setdefault(pull["url"], []).append(_me(who["login"]))
    return names


def _ours(found: dict, slugs, alone) -> dict:
    # A search by a repository's old name answers with the one that has it now, which may be nobody's on the team.
    return {key: [pull for pull in rows if alone or slug(pull).lower() in slugs] for key, rows in found.items()}


def _items(connection, now, alone) -> list[dict]:
    """The operator's items in progress, blocked or landing, and what each waits on."""
    from sd_db import reads, workflow

    owns, lanes, rows = optin.placed(connection), reads.lane_entries_by_item(connection), []
    for item in reads.backlog_items(connection, include_done_days=0, now=now.isoformat()):
        landing = next((entry for _, _, entry in lanes.get(item["id"], ()) if entry.get("status") in LANDING), None)
        if item["status"] == "done" or not (landing or item["status"] in ("in_progress", "blocked")) or not (alone or owns(item=item)):
            continue
        why = ["me", f"landing: {line(landing.get('step') or 'queued')}" if landing else item["status"].replace("_", " ")]
        try:
            named = workflow.item_blocked_by(item)
            there = reads.items_by_ids(connection, named)
            if waits := [f"sd:{each}" for each in named if each not in there or there[each]["status"] != "done"]:
                why.append(f"waits on {', '.join(waits)}")
        except ValueError:
            why.append("what it waits on was not read")
        rows.append({"what": f"{line(item['title'])} (sd:{item['id']})", "url": f"/items/{item['id']}",
                     "since": day(item["status_since"] or item["created"]), "why": ", ".join(why)})
    return rows


def wall(connection, now, people, slugs, alone) -> dict:
    from sd_db import pr_attention

    opened = "is:pr is:open archived:false"
    asked = {(who["login"], kind): f"{opened} {field}:{who['login']}{scope(slugs)}"
             for who in people for kind, field in (("by", "author"), ("on", "user-review-requested"))}
    asked.update({("", str(at)): opened + inside for at, inside in enumerate(parts(slugs))})
    found = _ours(forge_read.read("wall", asked) if alone or slugs else {}, slugs, alone)
    by, on = _named(people, found, "by"), _named(people, found, "on")
    pulls = {pull["url"]: pull for (_, kind), rows in found.items() if kind != "on" for pull in rows}
    rows = []
    for pull in sorted(pulls.values(), key=lambda pull: (pull["createdAt"], pull["url"])):
        waits = on.get(pull["url"]) or (["a reviewer"] if pull["reviewDecision"] == "REVIEW_REQUIRED" and not pull["isDraft"] else [])
        why = [f"by {(by.get(pull['url']) or ['a teammate'])[0]}", *(["draft"] if pull["isDraft"] else []),
               *([f"waits on {', '.join(waits)}"] if waits else []), *(pr_attention.LABELS[state] for state in pr_attention.states(pull, "author"))]
        rows.append({"what": name(pull), "url": pull["url"], "since": day(pull["createdAt"]), "why": ", ".join(why)})
    rows = _items(connection, now, alone) + rows
    text = capped("Open work, the oldest pull request first. \"me\" is the person who publishes this page.\n",
                  [f"- {row['what']}: {row['why']}, since {row['since']}" + (f" {row['url']}" if row["url"].startswith("https://") else "") for row in rows]
                  or ["Nothing is open."], 30000)
    return {"period": now.date().isoformat(), "rows": rows, "entries": [] if alone else [page_entry(connection, "wall", "wall", text)]}


def load(connection, now, people, slugs, alone) -> dict:
    asked = {(who["login"], "on"): f"{REVIEW} user-review-requested:{who['login']}{scope(slugs)}" for who in people}
    asked[optin.ME, "mine"] = f"{REVIEW} review:required author:@me{scope(slugs)}"
    asked.update({("", str(at)): f"{REVIEW} review:required{inside}" for at, inside in enumerate(parts(slugs))})
    found = _ours(forge_read.read("load", asked) if alone or slugs else {}, slugs, alone)
    on, mine = _named(people, found, "on"), _named(people, found, "mine")
    pulls = {pull["url"]: pull for rows in found.values() for pull in rows}
    others, knows, unread = [who["login"] for who in people[1:]], {}, ""
    # The operator asks for a review of their own pull request alone, so that is the one a suggestion helps.
    need = [pull for url, pull in sorted(pulls.items()) if url in mine and url not in on]
    if others and need:
        try:
            knows = forge_read.knows(need, others)
        except forge_read.Unread as problem:
            unread = str(problem)
    rows, queues = [], ["me", *others, "a reviewer"]  # the operator's queue, each person's in login order, then nobody's
    for url, pull in sorted(pulls.items(), key=lambda each: (queues.index(on.get(each[0], queues[-1:])[0]), each[1]["createdAt"], each[0])):
        why = [*(["by me"] if url in mine else []), f"waits on {', '.join(on.get(url, ['a reviewer']))}"]
        if knows.get(url):
            why.append(f"suggested: {knows[url]}")
        elif unread and pull in need:
            why.append(f"the suggested reviewer was not read: {line(unread)}")
        rows.append({"what": name(pull), "url": url, "since": day(pull["createdAt"]), "why": ", ".join(why)})
    return {"period": f"the oldest since {min(row['since'] for row in rows)}" if rows else "", "rows": rows}
