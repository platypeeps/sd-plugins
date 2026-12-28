"""The team wall (sd:15870), which goes to Notion (sd:15872), and where the operator's work meets another person's (sd:16162).

Whose a pull request is, and whom it asks for a review, comes from the search that found it, one per person the gate
answers. Every other one shows as work: "a teammate" wrote it, "a reviewer" has it. No figure is about one person."""

from __future__ import annotations

import re
from itertools import chain, zip_longest

from . import forge_read, optin
from .messages import capped, line, name, page_entry, parts, scope, slug

LANDING = ("pending", "running", "tripped")
OPENED = "is:pr is:open archived:false"
#: A ticket as a title names it: a tracker's key, or a number of the pull request's own repository. Not the name of a standard.
TICKET = re.compile(r"(?<![\w-])(?!(?:UTF|SHA|ISO|RFC|CVE)-)[A-Z][A-Z0-9]+-[1-9][0-9]*(?![\w-])|(?<![\w&])#[1-9][0-9]*\b")
#: The most meetings one answer holds. The page shows three of them, the next one once one is put aside.
MEETINGS = 12


def _me(login: str) -> str:
    return "me" if login == optin.ME else login


def _named(people, found, kind: str) -> dict[str, list[str]]:
    """`{url: names}` of the pull requests each person's `kind` search found, the operator's name first."""
    names: dict[str, list[str]] = {}
    for who in people:
        for pull in found.get((who["login"], kind), ()):
            names.setdefault(pull["url"], []).append(_me(who["login"]))
    return names


def _opened(feature: str, people, slugs, alone, more: dict | None = None) -> dict:
    """The open pull requests each person wrote (`by`) or is asked to review (`on`), and every other one of `slugs`."""
    asked = {(who["login"], kind): f"{OPENED} {field}:{who['login']}{scope(slugs)}"
             for who in people for kind, field in (("by", "author"), ("on", "user-review-requested"))}
    asked.update({("", str(at)): OPENED + inside for at, inside in enumerate(parts(slugs))})
    asked.update(more or {})
    found = forge_read.read(feature, asked if alone or slugs else {})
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
        rows.append({"what": f"{line(item['title'])} (sd:{item['id']})", "url": f"/items/{item['id']}", "why": ", ".join(why)})
    return rows


def wall(connection, now, people, slugs, alone) -> dict:
    from sd_db import pr_attention

    found = _opened("wall", people, slugs, alone)
    by, on = _named(people, found, "by"), _named(people, found, "on")
    pulls = {pull["url"]: pull for (_, kind), rows in found.items() if kind != "on" for pull in rows}
    rows = []
    # By place, and with no age and no name of who it waits on: the copy is not there to check on a person (sd:16180).
    for pull in sorted(pulls.values(), key=lambda pull: (slug(pull).lower(), pull["number"])):
        waits = pull["url"] in on or pull["reviewDecision"] == "REVIEW_REQUIRED" and not pull["isDraft"]
        why = [f"by {(by.get(pull['url']) or ['a teammate'])[0]}", *(["draft"] if pull["isDraft"] else []),
               *(["waits on a reviewer"] if waits else []), *(pr_attention.LABELS[state] for state in pr_attention.states(pull, "author"))]
        rows.append({"what": name(pull), "url": pull["url"], "why": ", ".join(why)})
    rows = _items(connection, now, alone) + rows
    text = capped("Open work. \"me\" is the person who publishes this page.\n",
                  [f"- {row['what']}: {row['why']}" + (f" {row['url']}" if row["url"].startswith("https://") else "") for row in rows]
                  or ["Nothing is open."], 30000)
    return {"period": now.date().isoformat(), "rows": rows, "entries": [] if alone else [page_entry(connection, "wall", "wall", text)]}


def _tickets(pull: dict) -> dict[str, str]:
    """`{key: name}` of the tickets a pull request's title names."""
    return {f"{slug(pull).lower()}{found}" if found[0] == "#" else found: found for found in TICKET.findall(pull["title"])}


def meetings(joined: dict[str, list[dict]], slugs, drafts) -> list[dict]:
    """Where the operator's open work meets another person's, the most pressing kind first. `joined` holds the people of
    `digest`, `load` and `wall`, nobody for one that is off; `drafts(who)` says whether a draft to that person is open.

    Each pull request is in one kind of meeting at most, and in one meeting but for the operator's own that waits on several
    people: each of them has one. None says how long it waits: that is no reason to talk."""
    from sd_db import pr_attention

    people = {who["login"]: who for each in joined.values() for who in each}
    people = [people[login] for login in sorted(people, key=lambda login: (login != optin.ME, login))]
    asks = {("", "mentioned"): dict(pr_attention.SEARCHES)["mentioned"] + scope(slugs)} if joined["digest"] else {}
    found = _opened("word", people, slugs, False, asks)

    def names(kind, *features):
        """`{url: persons}` of a search, those alone who joined one of `features`."""
        logins = {who["login"] for feature in features for who in joined[feature]}
        return {url: [who for who in people[1:] if who["login"] in some and who["login"] in logins] for url, some in _named(people, found, kind).items()}

    def first(some):
        return some[0] if some else None

    mine = {pull["url"]: pull for pull in found.get((optin.ME, "by"), ())}
    others = {pull["url"]: pull for (_, kind), rows in found.items() if kind != "on" for pull in rows if pull["url"] not in mine}

    def meeting(kind, who, pull, about="", key=None):
        return {"id": f"{kind}:{key or pull['url']}", "kind": kind, "who": who["login"] if who else "a teammate", "title": line(pull["title"]), "url": pull["url"],
                "about": about, "draft": kind == "waits" and drafts(who)}

    def order(rows):
        return sorted(rows, key=lambda pull: (pull["createdAt"], pull["url"]))

    kinds: list[list[dict]] = []
    if joined["digest"] or joined["load"]:
        by, on = names("by", "digest", "load"), names("on", "digest", "load")
        kinds.append([meeting("review", first(by.get(pull["url"])), pull) for pull in order(found.get((optin.ME, "on"), ())) if not pull["isDraft"]])
        if joined["digest"]:
            asking = names("by", "digest")  # the digest alone reads the mentions
            kinds.append([meeting("answer", first(asking.get(pull["url"])), pull) for pull in order(found.get(("", "mentioned"), ()))])
        kinds.append([meeting("changes", None, pull) for pull in order(mine.values()) if pull["reviewDecision"] == "CHANGES_REQUESTED"])
    if joined["wall"]:
        by = names("by", "wall")
        shared = [(own, other, _tickets(own)[key]) for own in order(mine.values()) for other in order(others.values()) for key in sorted(_tickets(own).keys() & _tickets(other))]
        kinds.append([meeting("ticket", first(by.get(other["url"])), other, ticket, f"{own['url']} {other['url']}") for own, other, ticket in shared])
    if joined["digest"] or joined["load"]:
        # A review that asks for something is the operator's turn, so that change waits on nobody.
        kinds.append([meeting("waits", who, pull, key=f"{pull['url']} {who['login']}") for pull in order(mine.values())
                      if not pull["isDraft"] and pull["reviewDecision"] != "CHANGES_REQUESTED" for who in on.get(pull["url"], ())])
    ranked = [each for some in zip_longest(*kinds) for each in some if each]
    if joined["digest"] or joined["load"]:
        # After every named card: a required review that waits on nobody who joined is still a wait (sd:16194).
        ranked += [meeting("reviewer", None, pull) for pull in order(mine.values())
                   if not pull["isDraft"] and pull["reviewDecision"] == "REVIEW_REQUIRED" and not on.get(pull["url"])]
    if joined["wall"]:
        # One repository says little, so it comes last, and with a name alone: the read does not tell a bot from a person.
        ranked += [meeting("repository", first(by[url]), pull, slug(pull)) for url, pull in sorted(others.items())
                   if by.get(url) and slug(pull).lower() in {slug(own).lower() for own in mine.values()}]
    # A change is in the most pressing kind that holds it, wherever the turns above put it.
    best = {each["url"]: each["kind"] for each in reversed([*chain(*kinds), *ranked])}
    kept, used, taken = [], set(), set()
    for each in ranked:
        one = (each["who"], each["about"]) if each["kind"] == "repository" else each["id"]
        if one not in used and each["kind"] == best[each["url"]] and (each["url"] not in taken or each["kind"] == "waits"):
            used.add(one)
            taken.add(each["url"])
            kept.append(each)
    return kept[:MEETINGS]
