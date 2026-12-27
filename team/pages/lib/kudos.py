"""The Kudos view (sd:15886): each deed toward the operator that has no thanks yet, tied to the company value that claims it.

A deed is a roster person's review of the operator's merged pull request, or an item handed to them that is done, in the
last 7 days. The operator sets the values (`team.values`): code matches a deed's kind to the one line that claims it, and no
model picks. With a service, its token and `kudos` in `team.send` a press gives; else it saves a Slack draft. With no value
and no service set, the view is the plain thanks it was. A review by a person with no line is a link and a day, with no name."""

from __future__ import annotations

import calendar
import json
from datetime import datetime, timedelta

from . import forge_read, messages, optin, recognition

DAYS = 7
#: A give that started and has no known end: no second press, since each one costs points.
HELD = "held"


def _reviews(connection, now, people, slugs, alone) -> list[dict]:
    """Each roster person's reviews: the plain thanks' own read, so a deed keeps its one id and mark."""
    plain = messages._kudos(connection, now, people, slugs, alone)["entries"]
    return [{"login": each["id"].split(":")[0], "id": each["id"], "kind": "review", "text": f"for the review of {each['text'].rsplit(chr(10), 1)[1]}"}
            for each in plain]


def _handoffs(connection, now, people) -> list[dict]:
    """Each item a Handoff press named for a person, and that is done since, in the last 7 days."""
    from sd_db import forge, reads

    owns, found = optin.placed(connection), []
    for who in people[1:]:
        start = f"team:handoff:{who['login']}:"
        for row in connection.execute("SELECT DISTINCT key FROM state WHERE kind='watermark' AND substr(key, 1, ?) = ? ORDER BY key", (len(start), start)):
            was, number = messages.mark(connection, row["key"]), row["key"][len(start):]
            item = reads.item_by_id(connection, int(number)) if number.isdecimal() else None
            if item is None or item["status"] != "done" or was.get("state") not in ("drafted", "sent") or not owns(item=item):
                continue
            done = _moment(item["status_since"])
            if done and (_moment(was.get("at")) or now) < done and now - timedelta(days=DAYS) < done:
                ref = forge.parse_ref(item["external_id"])
                link = f": {forge.GitHub().issue_url(ref[1], ref[2])}" if ref and ref[0] == "github" else ""
                found.append({"login": who["login"], "id": f"{who['login']}:handoff:{number}", "kind": "handoff",
                              "text": f"for the work you took over from me and finished on {done.astimezone().date().isoformat()}{link}"})
    return found


def _moment(text) -> datetime | None:
    try:
        found = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo else None


def _claimed(connection, ident: str) -> tuple[dict | None, dict | None]:
    """The person of the deed `ident` and the value that claims it, by the settings as they are now."""
    login, kind = ident.split(":")[0], "handoff" if ident.split(":")[1] == "handoff" else "review"
    return (next((who for who in optin.people(connection, "kudos")[1:] if who["login"] == login), None),
            next((value for value in recognition.values_set(connection)[0] if kind in value["for"]), None))


def terms(connection, ident: str) -> dict | None:
    """What the settings say now of a give for the deed `ident`: read for the view, and again before each give."""
    who, value = _claimed(connection, ident)
    service = recognition.service(connection)
    if not who or not value or not service:
        return None
    return {"service": service["name"], "url": service["url"], "name": who["recognition"], "tag": value["tag"], "points": value["points"]}


def destination(connection, ident: str) -> str:
    """Where a Slack draft for the deed `ident` goes now: a set value's thanks to the channel, else to the person."""
    who, value = _claimed(connection, ident)
    return (value and optin.channel(connection) or who["slack"]) if who else ""


def _entry(connection, deed, value, who, texts, way: str, amounts: list[int] | None, channel: str) -> dict:
    """One suggestion. `way` is `give`, or `draft` for a Slack draft to the channel, else to the person. `amounts` is None unasked."""
    give, points, missing, to = None, 0, "", channel or who["slack"]
    if way == "give":
        give, points = terms(connection, deed["id"]), value["points"] or min(amounts or (), default=0)
        to = f"{give['service']}:{who['recognition']}"
        missing = ("their roster line has no recognition name" if not who["recognition"] else "" if amounts is None else "no amount is set and the service names none" if not points
                   else f"the service does not allow {points} points" if amounts and points not in amounts else "")
    elif not to:
        missing = "team.channel is not set and their roster line has no slack id"
    built = f"{deed['text']}. {value['name']}" if way == "give" else f"Thank you, {deed['login']}, {deed['text']}. {value['name']}"
    text = recognition.sentence(texts.get(deed["id"]) or "", way == "give") or built
    entry = messages._entry(connection, deed["id"], f"team:kudos:{deed['id']}", to, text, missing)
    if entry["was"] and entry["was"].get("way") == "give" and entry["was"].get("state") != "given":
        entry.update(state=HELD, why=messages.line(entry["was"].get("why", ""), 200))
    return {**entry, "value": value["name"], "tag": value["tag"], "points": points, "give": give}


def _nameless(now, people, slugs) -> list[dict]:
    """The operator's merged pulls with a review by a person who has no line. Their logins end here."""
    since = now - timedelta(days=DAYS)
    asked = {str(at): f"is:pr is:merged author:@me -review:none merged:>={since.date().isoformat()}"
             + "".join(f" repo:{each}" for each in sorted(slugs)[at:at + 20]) for at in range(0, len(slugs), 20)}
    joined, found = {who["login"] for who in people[1:]}, {}
    for pull in (pull for rows in forge_read.reviewed(asked).values() for pull in rows) if asked else ():
        if messages.slug(pull).lower() in slugs and _moment(pull["mergedAt"]) > since and pull["reviewers"] - joined:
            found[pull["url"]] = {"what": f"A review of your pull {messages.slug(pull)}#{pull['number']} has no thanks yet", "url": pull["url"],
                                  "since": messages.day(pull["mergedAt"]), "why": ""}
    return sorted(found.values(), key=lambda row: (row["since"], row["url"]))


def _giving(connection, now, known: list[dict], left: int | None) -> dict:
    """The operator's own gives of this month by value, from the marks: no login, and nothing about another person."""
    names, by = {value["tag"]: value["name"] for value in known}, {}
    for row in connection.execute("SELECT body FROM state WHERE kind='watermark' AND substr(key, 1, 11) = 'team:kudos:'"):
        try:
            was = json.loads(row["body"])
        except (TypeError, ValueError):
            continue
        at = _moment(was.get("at")) if isinstance(was, dict) and was.get("state") == "given" else None
        if at and (at.astimezone().year, at.astimezone().month) == (now.year, now.month):
            each = by.setdefault(was["tag"], {"value": names.get(was["tag"], was["tag"]), "gives": 0, "points": 0})
            each["gives"], each["points"] = each["gives"] + 1, each["points"] + was["points"]
    return {"month": f"{now.year}-{now.month:02d}", "by": sorted(by.values(), key=lambda each: each["value"]), "left": left,
            "days": calendar.monthrange(now.year, now.month)[1] - now.day}


def build(connection, now, people, slugs, alone, texts: dict, job: bool) -> dict:
    """The view's part of the document. `texts` holds the operator's own sentences by entry id; an empty one is the built one.
    A `job` counts what waits alone: it reads no token and asks no service."""
    known, wrong = recognition.values_set(connection)
    try:
        service, bad = recognition.service(connection), ""
    except recognition.Refused as problem:
        service, bad = None, str(problem)
    if wrong or bad:
        return {"state": "partial", "reason": f"Nothing is suggested: {wrong or bad}."}
    # Without a service a thanks is a draft, whatever team.send holds: the operator reads it in Slack before it goes.
    out = {**messages._kudos(connection, now, people, slugs, alone), "send": False}
    if alone or not slugs:
        return out
    out["rows"] = _nameless(now, people, slugs)
    hint = next((value["name"] for value in known if "review" in value["for"]), "")
    for row in out["rows"]:
        row["why"] = f"fits {hint}" if hint else ""
    if not known and not service:
        return out
    if not known:
        return {**out, "entries": [], "state": "unset", "reason": "No value is set, so nothing is suggested: write your company's values in team.values on Settings."}
    claims = {kind: value for value in known for kind in value["for"]}
    persons = {who["login"]: who for who in people[1:]}
    deeds = [deed for deed in (*_reviews(connection, now, people, slugs, alone), *_handoffs(connection, now, people)) if deed["kind"] in claims]
    way, amounts, left, notes = "draft", [], None, []
    if service and people[1:]:
        if not optin.sends(connection, "kudos"):
            notes.append("team.send does not hold kudos, so a press saves a Slack draft and gives nothing")
        elif job:
            way, amounts = "give", None
        elif why := recognition.token(service)[1]:
            notes.append(f"{why}. A press saves a Slack draft and gives nothing")
        else:
            way = "give"
            try:
                tags, amounts = recognition.values(service)
                left = recognition.left(service)
            except (recognition.Refused, recognition.Silent) as problem:
                return {**out, "entries": [], "state": "partial", "reason": f"The recognition service was not read: {problem}. What there is to give is not known.",
                        "giving": _giving(connection, now, known, None)}
            strange = sorted({claims[deed["kind"]]["tag"] for deed in deeds if claims[deed["kind"]]["tag"].casefold() not in tags})
            deeds = [deed for deed in deeds if claims[deed["kind"]]["tag"] not in strange]
            if strange:
                notes.append(f"The service does not list {', '.join(f'#{tag}' for tag in strange)}, so nothing is suggested for it: correct team.values")
    channel = optin.channel(connection)
    entries = [_entry(connection, deed, claims[deed["kind"]], persons[deed["login"]], texts, way, amounts, channel) for deed in deeds]
    out["entries"] = [entry for entry in entries if entry["state"] in (*messages.OPEN, "none", HELD)]
    out.update(gives=way == "give", send=way == "give", giving=_giving(connection, now, known, left))
    return {**out, **({"state": "unset", "reason": f"{'. '.join(notes)}."} if notes else {})}
