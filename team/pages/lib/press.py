"""One press of the team page (sd:15871): a batch of drafts, sends or pages the operator confirmed, run one after another.

    step      state moved                         a stop or failure there             what recovers it
    check     nothing                             400, 404 or 409, and no run         the page reads again
    start     nothing; the run is in memory       the run is gone with the process    no mark is held: press again
    claim     the entry's mark: `sending`, or     nothing left the machine yet, but   the entry reads `unknown`: an
              `posting` with a token              that is not known afterwards        operator looks, then ticks it
    deliver   a draft, a message or a comment     `not` puts the old mark back;       as above; a comment's token is
              outside this machine                `unknown` keeps the claim           looked for before a second post
    finish    the mark: drafted, sent, posted     the claim stays                     as above
    give      `giving`, then a recognition with   a refusal puts the old mark back    none on this page: the operator
              points in the service, then `given` and a lost answer keeps the claim   looks in the service (`_give`)

A Publish press (sd:15872) claims and finishes in the same way, `publishing` to `published`; `notion.py` holds its steps.

The key a press returns covers every destination, text and mark, so a press sent twice, or after a change, is refused.
Before each message the settings are read again: a feature turned off, or a line that went, stops the rest."""

from __future__ import annotations

import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import kudos, messages, notion, optin, recognition, slack_message

#: One run at a time, in this process: held from the check until the last message ended.
_BUSY = threading.Lock()
#: The latest runs, by id. A dashboard that restarted holds none, and says so.
RUNS: dict[str, dict] = {}
KEPT = 20
MOST = 50
FIELDS = {"feature", "mode", "key", "ids", "item", "text", "texts"}


class _Stop(Exception):
    """Nothing left the machine for this entry, and why."""


class _End(_Stop):
    """Nothing left for this entry, and nothing would for the rest."""


class _Unknown(Exception):
    """The entry may have left the machine: where to look, and why."""


def _utc() -> datetime:
    return datetime.now(timezone.utc)


def _checked(payload: dict) -> dict:
    feature, mode, ids, text = (payload.get(name) for name in ("feature", "mode", "ids", "text"))
    modes = ("publish",) if feature in optin.PUBLISHES else tuple(slack_message.TOOL) if feature in optin.SENDS else ()
    if set(payload) - FIELDS or mode not in modes:
        raise ValueError("Name one feature and draft or send, or publish for a page.")
    if not isinstance(payload.get("key"), str) or not re.fullmatch(r"[0-9a-f]{64}", payload["key"]):
        raise ValueError("The press holds no key of a shown batch.")
    if (not isinstance(ids, list) or not 0 < len(ids) <= MOST or not all(isinstance(each, str) for each in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError(f"Name between 1 and {MOST} messages, each once.")
    texts = _texts(payload)
    if texts and feature != "kudos":
        raise ValueError("Only a kudos takes a sentence of yours.")
    handoff = feature == "handoff"
    if handoff != (type(payload.get("item")) is int and payload["item"] > 0) or handoff != isinstance(text, str):
        raise ValueError("A handoff names its item and its text, and no other message does.")
    if handoff:
        text = "".join(c for c in text.replace("\r\n", "\n") if c in "\n\t" or c.isprintable() or c == "\u200b").strip()
        if not 0 < len(text) <= messages.TEXT:
            raise ValueError(f"A handoff's text holds between 1 and {messages.TEXT} characters.")
        if len(set(ids) - {"ticket"}) > 1:
            raise ValueError("A handoff goes to its ticket and one person at most.")
        if mode == "draft" and "ticket" in ids:
            raise ValueError("A ticket takes a comment, not a draft: press Send, or skip it.")
    return {**payload, "text": text, "texts": texts}


def _texts(payload: dict) -> dict:
    texts = payload.get("texts", {})
    if not isinstance(texts, dict) or len(texts) > MOST or not all(isinstance(text, str) for text in texts.values()):
        raise ValueError("The sentences are not one text for each suggestion.")
    return texts


def preview(payload: dict):
    """The Kudos document with the operator's sentences in it, whose key covers each one. It writes nothing."""
    texts = _texts(payload)
    if set(payload) - {"texts"}:
        raise ValueError("A preview holds sentences alone.")
    return lambda connection: messages.build(connection, "kudos", None, texts)


def request(payload: dict, principal: str):
    asked = _checked(payload)

    def press(connection):
        if not _BUSY.acquire(blocking=False):
            return 409, {"error": "A batch is running. Wait for its end, then press again."}
        started = False
        try:
            feature = asked["feature"]
            if asked["mode"] == "send" and not optin.sends(connection, feature):
                raise ValueError(f"team.send does not hold {feature}: this press can only draft.")
            shown = messages.build(connection, feature, asked.get("item"), asked["texts"])
            if shown["state"] == "down":
                return 409, {"error": shown["reason"]}
            if shown["key"] != asked["key"]:
                return 409, {"error": "The messages changed since the page showed them. Read them again, then press."}
            entries = {entry["id"]: entry for entry in shown["entries"] if messages.pressable(feature, entry)}
            if not set(asked["ids"]) <= set(entries):
                raise ValueError("The press names a message that is not open.")
            chosen = [entries[ident] for ident in asked["ids"]]
            if shown.get("gives") and asked["mode"] != "send" or asked["mode"] == "send" and not shown["send"]:
                raise ValueError("This batch is given in the service, not drafted." if shown.get("gives") else "This batch can only be drafted.")
            if shown.get("gives"):
                left, points = shown["giving"]["left"], sum(entry["points"] for entry in chosen)
                if left is None or points > left:
                    return 409, {"error": f"This batch gives {points} points and you have {'an allowance the service did not name' if left is None else f'{left} left'}. "
                                          "Skip some, then press again."}
            run = secrets.token_hex(8)
            for old in list(RUNS)[:max(0, len(RUNS) - KEPT + 1)]:
                RUNS.pop(old, None)
            record = {"run": run, "feature": feature, "state": "running", "failed": False, "lines": []}
            path = Path(connection.execute("PRAGMA database_list").fetchone()[2])
            threading.Thread(target=_run, args=(path, record, asked, chosen), name=f"team press {run}", daemon=True).start()
            started = True
            RUNS[run] = record  # after the start: a run that never began would read as running for good
            return 202, {"run": run, "to": [entry["to"] + (f" #{entry['tag']} +{entry['points']}" if entry.get("give") else "") for entry in chosen]}
        finally:
            if not started:
                _BUSY.release()

    return press


def _run(path: Path, record: dict, asked: dict, chosen: list[dict]) -> None:
    try:
        from sd_db import connect

        connection = connect(path)
        try:
            for at, entry in enumerate(chosen, 1):
                ended = False
                try:
                    said, failed = _one(connection, asked, entry), False
                except _Unknown as why:
                    said, failed = f"not known, look {why}", True
                except _Stop as why:
                    said, failed = f"not {'posted' if entry['id'] == 'ticket' else 'given' if entry.get('give') else 'published' if asked['mode'] == 'publish' else 'sent'}: {why}", True
                    ended = isinstance(why, _End)
                except Exception as error:  # noqa: BLE001 - one entry's failure stops no other, and is named
                    said, failed = f"not known, look there before you press again: {type(error).__name__}", True
                record["lines"].append(f"{entry['id']}: {said}")
                record["failed"] |= failed
                if ended:
                    record["lines"] += [f"{rest['id']}: not tried" for rest in chosen[at:]]
                    break
        finally:
            connection.close()
    except Exception as error:  # noqa: BLE001 - the run ends either way, and says why
        record["lines"].append(f"the run stopped: {type(error).__name__}: {error}"[:300])
        record["failed"] = True
    finally:
        record["state"] = "done"
        _BUSY.release()


def _write(connection, entry: dict, expected, body: dict | None) -> None:
    """The entry's mark from `expected` to `body`, in one transaction; `_Stop` when it holds something else."""
    from sd_db import writes
    from sd_db.database import transaction

    with transaction(connection):
        if messages.mark(connection, entry["mark"]) != expected:
            raise _Stop("another press took it")
        if body is None:
            connection.execute("DELETE FROM state WHERE kind='watermark' AND key=?", (entry["mark"],))
        else:
            writes.record_state(connection, "watermark", key=entry["mark"], body=body)


def _one(connection, asked: dict, entry: dict) -> str:
    """Claim, deliver and finish one entry; the line the run's log says of it."""
    feature, mode = asked["feature"], asked["mode"]
    if mode == "send" and not optin.sends(connection, feature):
        raise _Stop("sending was turned off")
    if entry.get("give"):
        return _give(connection, entry)
    new = _questions(connection, entry["id"]) if feature == "decisions" else 0  # before the check: it can take minutes
    if not entry["to"] or messages.destination(connection, feature, entry["id"], asked.get("item")) != entry["to"]:
        raise _Stop("its destination changed after the press")
    if entry["id"] == "ticket":
        return _comment(connection, asked, entry)
    claim = {"state": "publishing" if mode == "publish" else "sending", "at": _utc().isoformat(),
             **({"held": entry["held"]} if mode == "publish" else {})}
    _write(connection, entry, entry["was"], claim)
    if mode == "publish":
        ended, why = notion.publish(connection, feature, entry["id"], entry["to"], entry["text"])
    else:
        ended, why = slack_message.deliver(mode, entry["to"], asked["text"] or entry["text"])
    if ended == "not":
        # A page's request may stay queued and land later: the old mark comes back, and no longer says what the page holds.
        _write(connection, entry, claim, {**entry["was"], "held": ""} if mode == "publish" and entry["was"] else entry["was"])
        raise _Stop(why)
    if ended == "unknown":
        _write(connection, entry, claim, {**claim, "state": "unknown", "why": why})
        raise _Unknown(f"in {'Notion' if mode == 'publish' else 'Slack'} before you press again: {why}")
    if mode == "publish":
        _write(connection, entry, claim, {**claim, "state": "published", "url": why})
        return "published" + (f", {new} new question{'' if new == 1 else 's'} from its comments" if new else "")
    done = "sent" if mode == "send" else "drafted"
    _write(connection, entry, claim, {**claim, "state": done})
    return done


def _give(connection, entry: dict) -> str:
    """Give one recognition. Its claim says `giving` first, and nothing presses over it: a give costs points."""
    give = entry["give"]
    try:
        service, now = recognition.service(connection), kudos.terms(connection, entry["id"])
    except recognition.Refused as why:
        raise _Stop(str(why)) from None
    if now != give:
        raise _Stop("its person, value, points or service changed after the press")
    claim = {"state": "giving", "way": "give", "at": _utc().isoformat(), "tag": give["tag"], "points": entry["points"]}
    _write(connection, entry, entry["was"], claim)
    try:
        made = recognition.give(service, give["name"], entry["points"], give["tag"], entry["text"])
    except recognition.Refused as why:
        _write(connection, entry, claim, entry["was"])
        raise (_End if isinstance(why, recognition.BadToken) else _Stop)(str(why)) from None
    except recognition.Silent as why:
        _write(connection, entry, claim, {**claim, "state": "unknown", "why": str(why)})
        raise _Unknown(f"in the service, since this page does not give it again: {why}") from None
    _write(connection, entry, claim, {**claim, "state": "given", "id": made})
    return f"given, {entry['points']} points for #{give['tag']}, {made}"


def _questions(connection, project: str) -> int:
    from . import rulings

    found = rulings.log(connection, False).get(project)
    if found is None:
        raise _Stop("the project left the team's areas after the press")
    try:
        return notion.ask(connection, project, list(dict.fromkeys(row["item"] for row in found["rows"])))
    except notion.Unread as why:
        raise _Stop(f"its comments were not read: {why}") from None


def _comment(connection, asked: dict, entry: dict) -> str:
    from sd_dashboard import issue_filing
    from sd_db import forge

    _, slug, number = forge.parse_ref(entry["to"])
    hub, was = forge.GitHub(), entry["was"]
    if was and re.fullmatch(r"[0-9a-f]{32}", str(was.get("token"))) and was.get("at"):
        # An earlier press may have posted: its token tells. An hour less, for a clock that differs from the forge's.
        since = (datetime.fromisoformat(was["at"]) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            there = hub.has_comment(slug, number, was["token"], since)
        except forge.ForgeError as error:
            raise _Stop(f"the ticket's comments were not read, so an earlier post is not known: {error}") from None
        if there:
            _write(connection, entry, was, {**was, "state": "posted"})
            return "posted by the earlier press"
    try:
        found = issue_filing.comment_findings(connection, slug, asked["text"])
    except Exception as error:  # noqa: BLE001 - a check that did not run proves nothing
        raise _Stop(f"the check of the text did not run: {type(error).__name__}") from None
    if found:
        raise _Stop(f"the text holds what no ticket may show: {', '.join(found)}")
    claim = {"state": "posting", "token": secrets.token_hex(16), "at": _utc().isoformat()}
    _write(connection, entry, was, claim)
    try:
        hub.comment(slug, number, f"{asked['text']}\n\n<!-- sd-team:{claim['token']} -->")
    except forge.ForgeError as error:
        raise _Unknown(f"on the ticket before you press again: {error}") from None
    _write(connection, entry, claim, {**claim, "state": "posted"})
    return "posted"


def status() -> dict:
    """The newest run, for the page."""
    return dict(next(reversed(RUNS.values()), None) or {"run": "", "state": "none", "lines": [], "failed": False})


def look(handle: dict):
    """The execution journal's reader of one run: None while it runs."""
    from sd_dashboard.command_journal import UNKNOWN

    record = RUNS.get(handle["run"])
    if record is None:
        return UNKNOWN, "the dashboard restarted during the run: the page says which messages are not known"
    if record["state"] == "running":
        return None
    return (1 if record["failed"] else 0), "\n".join(record["lines"])
