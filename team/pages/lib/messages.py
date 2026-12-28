"""The team plugin's documents and its four messages (sd:15871): what each holds, for whom, and what became of it.

`build` answers one document for the page, the job and the press alike, so a press checks the same texts the operator
saw. A text is built in code, from the operator's database and the forge read. Its people come from the gate
(`optin.people`): a pull request of anyone else says "a teammate", and no login of theirs is read.

An entry's watermark is one `state` row, `team:<feature>:<login>:<period>`: `channel` and `ticket` stand for the
login where the text goes to no person. `press.py` writes it before a run, so an entry whose mark names no end was
cut off, or gave no answer: that is `unknown`, and only an operator who looked may press it again."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta

from . import forge_read, optin

#: The most of a title, and of one Slack message: Slack cuts a longer one, and a cut text is not the text shown.
TITLE, TEXT = 160, 4000
OPEN = ("open", "unknown")
#: A give that started and has no known end: no second press, since each one costs points.
HELD = "held"
NEEDS_AREAS = ("These are your own rows alone. Set team.areas to the areas whose repositories are the team's: until "
               "then nobody else is read and nothing leaves.")


#: A home-folder path or a `file:` address; a web address (group 1) is matched whole and stays.
LOCAL = re.compile(r"""(https?://[^\s|)<>"',]+)|(?i:file)://\S*|(?<![\w.~/-])(?i:file):\S+|/(?:Users|home)/\S+""")


class NoItem(Exception):
    """The item a handoff names is none the team may hand over."""


def _now() -> datetime:
    return datetime.now().astimezone()


def line(value, most: int = TITLE) -> str:
    """One line of outside text that stays text: no control or invisible character, no Slack or Markdown mark-up
    that would make a link or call a channel, and an `@` that names nobody."""
    text = "".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in str(value or ""))
    text = " ".join(text.split()).translate({ord("<"): "‹", ord(">"): "›"}).replace("](", "] (")
    text = text if len(text) <= most else text[:most - 1].rstrip() + "…"
    return re.sub(r"@(?=\w)", "@\u200b", text)


def day(moment: str) -> str:
    """An ISO moment's day on this machine."""
    return datetime.fromisoformat(moment.replace("Z", "+00:00")).astimezone().date().isoformat()


def slug(pull: dict) -> str:
    return pull["repository"]["nameWithOwner"]


def name(pull: dict) -> str:
    return f"{line(pull['title'])} ({slug(pull)}#{pull['number']})"


def capped(head: str, rows: list[str], most: int = TEXT) -> str:
    """`head` and as many rows as one message holds; the last line says how many it leaves out."""
    kept, size = [], len(head) + 40
    for row in rows:
        size += len(row) + 1
        if size > most:
            break
        kept.append(row)
    more = len(rows) - len(kept)
    return "\n".join([head, *kept, *([f"and {more} more"] if more else [])])


def mark(connection, key: str) -> dict | None:
    row = connection.execute("SELECT body FROM state WHERE kind='watermark' AND key=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
    if row is None:
        return None
    try:
        body = json.loads(row["body"])
    except (TypeError, ValueError):
        body = None
    return body if isinstance(body, dict) else {"state": "not readable"}


def _entry(connection, ident: str, key: str, to: str, text: str, missing: str = "", held: str = "") -> dict:
    """One message as the page and the press read it. `state` is `open`, `unknown`, what a finished mark says, or
    `none` with `why`: nothing to send, or nowhere to send it. A page published with another text than `held` is open."""
    was = mark(connection, key)
    state = was.get("state") if was else "open"
    if state not in ("open", "drafted", "sent", "posted", "given", "published"):
        state = "unknown"
    if state == "published" and was.get("held") != held:
        state = "open"
    if state in OPEN and missing:
        state = "none"
    if was and was.get("way") == "give" and was.get("state") != "given":
        state, was = HELD, {**was, "why": line(was.get("why", ""), 200)}
    return {"id": ident, "to": to, "text": text, "mark": key, "was": was, "held": held, "state": state,
            "why": missing if state == "none" else (was or {}).get("why", "")}


def page_entry(connection, feature: str, ident: str, text: str) -> dict:
    """One Notion page as a message (sd:15872). Its one mark holds what the page has, as a digest of text and place, so
    another text is open again, and so is an earlier one. No address of this machine is in it: the kit refuses such a page."""
    text, to = LOCAL.sub(lambda found: found[1] or "(a local path)", text), optin.page(connection)
    held = hashlib.sha256(f"{to}\n{text}".encode("utf-8")).hexdigest()[:16]
    return _entry(connection, ident, f"team:{feature}:{ident}", to, text, "" if to else "team.notion_page is not set to a Notion page", held)


def pressable(feature: str, entry: dict) -> bool:
    """Whether a press may take the entry. A decision page that holds its text already is still pressed for its comments."""
    return entry["state"] in OPEN or feature == "decisions" and entry["state"] == "published"


def _whose(connection, feature: str) -> tuple[list[dict], frozenset, bool]:
    """The people, the repositories, and whether the operator's own rows are all there is."""
    slugs = optin.repositories(connection, feature)
    alone = not optin.areas(connection) or bool(optin.roster(connection)[1])
    return optin.people(connection, feature), slugs, alone


def reach(connection, slugs, alone) -> dict:
    """The `state` and `reason` of a read of `slugs`, before anything is read: whose work it can hold."""
    if unread := optin.roster(connection)[1] if optin.areas(connection) else "":
        return {"state": "partial", "reason": f"You see your own rows alone: {unread}."}
    if alone:
        return {"state": "unset", "reason": NEEDS_AREAS}
    return {"state": "read", "reason": ""} if slugs else {"state": "unset", "reason": "No registered repository is in the areas team.areas names, so none is read."}


def scope(slugs) -> str:
    return "".join(f" user:{owner}" for owner in sorted({each.split("/")[0] for each in slugs}))


def parts(slugs) -> list[str]:
    """The search terms that name every one of `slugs`, 20 repositories a search."""
    return ["".join(f" repo:{each}" for each in sorted(slugs)[at:at + 20]) for at in range(0, len(slugs), 20)]


def _digest(connection, now, people, slugs, alone) -> dict:
    from sd_dashboard import decisions
    from sd_db import pr_attention, reads

    asked = {(who["login"], why): query.replace("@me", who["login"]) + scope(slugs)
             for who in people for why, query in pr_attention.SEARCHES
             # A text to another person asks for a look and checks on nothing: what they wrote themselves is not read (sd:16162).
             if who["login"] == optin.ME or why != "author"}
    # With a team area set and no repository in one, a search would be narrowed to nothing: it is not made.
    found = forge_read.read("digest", asked) if alone or slugs else {}
    lists: dict[str, list] = {who["login"]: [] for who in people}
    for who in people:
        seen = set()
        for why, _ in pr_attention.SEARCHES:
            for pull in found.get((who["login"], why), ()):
                # shortcut: a red optional check counts as failing, read `_optional_red` too when that misleads.
                states = pr_attention.states(pull, why, now=now)
                if states and pull["url"] not in seen and (alone or slug(pull).lower() in slugs):
                    seen.add(pull["url"])
                    lists[who["login"]].append({"what": name(pull), "url": pull["url"], "since": day(pull["createdAt"]),
                                                "why": ", ".join(pr_attention.LABELS[state] for state in states)})
        lists[who["login"]].sort(key=lambda row: (row["since"], row["url"]))
    owns = optin.placed(connection)
    questions = [{"what": line(row["question"]), "url": "/decide#view=decisions", "since": day(row["asked"]), "why": "your ruling"}
                 for row in decisions.document(connection)["decisions"]
                 if alone or owns(item=reads.item_by_id(connection, row["item"]))]
    period = now.date().isoformat()
    entries = []
    for who in people[1:]:
        rows = [f"- {row['what']}\n  {row['url']}" for row in lists[who["login"]]]
        entries.append(_entry(connection, who["login"], f"team:digest:{who['login']}:{period}", who["slack"],
                              capped("When you have a moment, these could use your eyes:", rows) if rows else "",
                              "nothing waits on them" if not rows else "" if who["slack"] else "their roster line has no slack id"))
    return {"period": period, "rows": lists.get(optin.ME, []) + questions, "entries": entries}


def digest_open(connection, who: dict, now: datetime) -> bool:
    """Whether today's digest to this person may still be drafted."""
    return _entry(connection, who["login"], f"team:digest:{who['login']}:{now.date().isoformat()}", who["slack"], "")["state"] in OPEN


def week(now: datetime) -> tuple[str, datetime, datetime]:
    """The last whole week, Monday to Monday at this machine's midnight, and its ISO name."""
    monday = now.date() - timedelta(days=now.weekday())
    start, end = (datetime(d.year, d.month, d.day).astimezone() for d in (monday - timedelta(days=7), monday))
    year, number, _ = start.isocalendar()
    return f"{year}-W{number:02d}", start, end


def landed(feature: str, merged: str, people, slugs, alone, more: dict | None = None) -> tuple[list[dict], dict, dict]:
    """The pull requests the search `merged` finds in the team's repositories, the oldest first and each once; `{url: name}`
    of those a person here wrote; and all that was found, with the searches of `more`."""
    asked = {who["login"]: f"{merged} author:{who['login']}{scope(slugs)}" for who in people}
    asked.update({f"all {at}": merged + inside for at, inside in enumerate(parts(slugs))}, **(more or {}))
    found = forge_read.read(feature, asked) if alone or slugs else {}
    # A search by a repository's old name answers with the one that has it now, which may be nobody's on the team.
    found = {key: [pull for pull in each if alone or slug(pull).lower() in slugs] for key, each in found.items()}
    by = {pull["url"]: "me" if who["login"] == optin.ME else who["login"] for who in reversed(people) for pull in found.get(who["login"], ())}
    pulls = {pull["url"]: pull for key, rows in found.items() if key == optin.ME and alone or key.startswith("all ")
             for pull in rows if pull["mergedAt"]}
    return sorted(pulls.values(), key=lambda pull: (pull["mergedAt"], pull["url"])), by, found


def _recap(connection, now, people, slugs, alone) -> dict:
    from . import engage

    period, start, end = week(now)
    pulls, by, found = landed("recap", f"is:pr is:merged merged:{start.isoformat()}..{(end - timedelta(seconds=1)).isoformat()}", people, slugs, alone,
                         {f"waits {at}": f"is:pr is:open draft:false review:required{inside}" for at, inside in enumerate(parts(slugs))})
    rows = [{"what": name(pull), "url": pull["url"], "since": day(pull["mergedAt"]), "why": f"by {by.get(pull['url'], 'a teammate')}"} for pull in pulls]
    waits = min((pull for key, each in found.items() if key.startswith("waits ") for pull in each),
                key=lambda pull: (pull["createdAt"], pull["url"]), default=None)
    entries = []
    if not alone:
        to, last = optin.channel(connection), (end - timedelta(days=1)).date().isoformat()
        head = f"Week {period}, {start.date().isoformat()} to {last}: {len(rows)} pull request{'' if len(rows) == 1 else 's'} merged."
        if waits:
            head += f"\nThe oldest open review: {name(waits)}, open since {day(waits['createdAt'])}\n  {waits['url']}"
        head = "\n".join([head, *engage.recap(connection, now, people)])
        entries = [_entry(connection, "channel", f"team:recap:channel:{period}", to,
                          capped(head, [f"- {row['what']} {row['why']}\n  {row['url']}" for row in rows]) if rows or waits else "",
                          "nothing merged and no review waits" if not (rows or waits) else "" if to else "team.channel is not set")]
    return {"period": period, "rows": rows, "entries": entries}


def _kudos(connection, now, people, slugs, alone) -> dict:
    start = now - timedelta(days=7)
    since = start.date()  # the forge searches by day, so the first day's early merges are dropped below
    asked = {who["login"]: f"is:pr is:merged author:@me reviewed-by:{who['login']} merged:>={since.isoformat()}{scope(slugs)}"
             for who in people[1:]}
    found = forge_read.read("kudos", asked) if asked and slugs else {}
    entries = []
    for who in people[1:]:
        for _, pull in sorted({pull["url"]: pull for pull in found.get(who["login"], ())}.items()):
            if not pull["mergedAt"]:
                raise forge_read.Unread("a merged pull request has no merge moment")
            if slug(pull).lower() in slugs and datetime.fromisoformat(pull["mergedAt"].replace("Z", "+00:00")) > start:
                ident = f"{who['login']}:{slug(pull).lower()}#{pull['number']}"
                entries.append(_entry(connection, ident, f"team:kudos:{ident}", who["slack"],
                                      f"Thank you for the review of {name(pull)}.\n{pull['url']}",
                                      "" if who["slack"] else "their roster line has no slack id"))
    # A thanks that went is done for good: its mark stays, and the list keeps to what is still to thank for.
    return {"period": f"since {since.isoformat()}", "rows": [], "entries": [each for each in entries if each["state"] in (*OPEN, "none", HELD)]}


def _note(item, notes) -> str:
    """The handoff's first text, from the item's own rows. The operator edits it, and that text alone goes."""
    def said(kind, most):
        found = [note for note in notes if note["kind"] == kind and note["body"].strip() and (kind != "question" or not note["resolved_at"])]
        return [f"- {line(note['body'].split(chr(10) + 'Option:')[0], 300)}" for note in found[-most:]]

    text = [f"Handoff: {line(item['title'])}", f"State: {line(item['status']).replace('_', ' ')}"]
    for title, rows in (("Open questions:", said("question", 5)), ("Decisions:", said("decision", 5)), ("Last notes:", said("comment", 3))):
        text += [title, *rows] if rows else []
    return "\n".join(text)


def _handoff(connection, now, people, slugs, alone, number: int | None) -> dict:
    from sd_db import forge, reads, tickets

    empty = {"period": "", "rows": [], "entries": [], "item": number, "text": "", "ticket": None}
    if number is None:
        return empty
    item = reads.item_by_id(connection, number)
    if item is None or not alone and not optin.placed(connection)(item=item):
        raise NoItem(f"sd:{number} is no item of a team area")
    ref, found = tickets.ref_of(item), forge.parse_ref(item["external_id"])
    entries, ticket = [], None
    if ref and ref[0] == "jira":
        row = tickets.issue_rows(connection, ref).get(ref)
        url = row["url"] if row and str(row["url"]).startswith("https://") else ""
        ticket = {"name": ref[1], "url": url, "why": "paste the text there: the pack posts on no Jira ticket"}
    elif ref and found:
        ticket = {"name": f"{found[1]}#{found[2]}", "url": forge.GitHub().issue_url(found[1], found[2]), "why": ""}
        if found[1].lower() in slugs:
            entries.append(_entry(connection, "ticket", f"team:handoff:ticket:{number}", f"github:{found[1]}#{found[2]}", "",
                                  "" if optin.sends(connection, "handoff") else "team.send does not hold handoff"))
        else:
            ticket["why"] = "its repository is in no team area, so nothing is posted there"
    entries += [_entry(connection, who["login"], f"team:handoff:{who['login']}:{number}", who["slack"], "",
                       "" if who["slack"] else "their roster line has no slack id") for who in people[1:]] if not alone else []
    return {**empty, "period": f"sd:{number}", "entries": entries, "text": _note(item, reads.item_notes(connection, number)), "ticket": ticket}


def key(document: dict) -> str:
    """What a press must send back: each entry's destination, text and watermark. A handoff's text is the operator's own
    and comes with the press."""
    held = [document["feature"], document["period"], [[e["id"], e["to"], e["text"], e["mark"], e["was"], *([e["give"], e["points"]] if e.get("give") else [])] for e in document["entries"]]]
    return hashlib.sha256(json.dumps(held, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def build(connection, feature: str, item: int | None = None, texts: dict | None = None, job: bool = False) -> dict:
    """One feature's document, with the operator's own `texts` for a kudos by entry id. A `job` asks no recognition service. `state` is `off`, `down` for a read that failed, `unset` and `partial` with `reason`, or `read`."""
    out = {"feature": feature, "state": "off", "reason": f"{feature} is off. Turn it on: add it to team.features.",
           "period": "", "rows": [], "entries": [], "send": False, "key": ""}
    if not optin.on(connection, feature):
        return out
    if feature == "catalogue":
        from . import catalogue

        return {**out, "state": "read", "reason": "", **catalogue.build(connection)}
    from . import engage, rulings, work  # they read this module's texts

    now = _now()
    people, slugs, alone = _whose(connection, feature)
    out.update(send=optin.sends(connection, feature), **reach(connection, slugs, alone))
    if feature == "kudos" and out["reason"] == NEEDS_AREAS:
        out["reason"] = "A thanks needs a second person. Set team.areas, and give them a roster line with kudos."
    try:
        if feature == "kudos":
            from . import kudos

            out.update(kudos.build(connection, now, people, slugs, alone, texts or {}, job))
        elif feature == "handoff":
            out.update(_handoff(connection, now, people, slugs, alone, item))
        else:
            out.update({"digest": _digest, "recap": _recap, "wall": work.wall,
                        "decisions": rulings.decisions, "wins": engage.wins, "badges": engage.badges, "quest": engage.quest}[feature](connection, now, people, slugs, alone))
    except forge_read.Unread as problem:
        return {**out, "state": "down", "reason": f"The forge was not read: {problem}. What waits is not known."}
    except NoItem as problem:
        return {**out, "state": "unset", "reason": f"{problem}."}
    out["key"] = key(out)
    return out


def destination(connection, feature: str, ident: str, item: int | None) -> str:
    """Where an entry goes by the settings as they are now, "" for nowhere: read again before each message."""
    from sd_db import forge, reads, tickets

    if feature in optin.PUBLISHES:
        from . import rulings

        ours = optin.on(connection, feature) and not _whose(connection, feature)[2] and (feature == "wall" or ident in rulings.log(connection, False))
        return optin.page(connection) if ours else ""
    if ident == "channel":
        return optin.channel(connection) if feature == "recap" and optin.on(connection, feature) and not _whose(connection, feature)[2] else ""
    if ident == "ticket":
        row = reads.item_by_id(connection, item)
        ref = forge.parse_ref(row["external_id"]) if row is not None and tickets.ref_of(row) else None
        ours = ref and ref[1].lower() in optin.repositories(connection, feature) and optin.placed(connection)(item=row)
        return f"github:{ref[1]}#{ref[2]}" if ours else ""
    if feature == "kudos":
        from . import kudos

        return kudos.destination(connection, ident)
    login = ident.split(":")[0]
    return next((who["slack"] for who in optin.people(connection, feature)[1:] if who["login"] == login), "")
