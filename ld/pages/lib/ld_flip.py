"""Turn one flag on or off in one environment (sd:15926): the operator's own press, confirmed, on the hub alone.

The one module that names the writing token. `_writing_token` reads it, `_send` alone calls that, and `flip`, the write
of `POST /api/ld/flip`, alone calls `_send`. The token is read for one request and is not kept.

    step      state moved                     a refusal or stop there               what recovers it
    check     nothing                         400 or 409, and no call               the page reads again
    intent    `ld:flip:<nonce>`: `sending`    the dashboard stops                   it reads as `unknown` after `FLIGHT`
    reread    the row: `refused` or `done`    the flag changed: 409, nothing sent   a new press opens a new dialog
    token     the row: `refused`              no writing token: 409                 the page shows the text and the link
    call      the service's flag              it refuses: nothing changed           the row and the journal hold its answer
    call      not known                       no answer, or a 5xx: `unknown`        one reread; the audit entry settles it
    record    the row: `done`                 the dashboard stops before it         as above: the comment names the nonce

A press names the end state, never "the other one", so a call that lands twice changes nothing the second time."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from urllib.parse import quote

from . import ld_client, ld_store, ld_sync

#: Longer than one press can take: a secret's lookup and three calls. An older `sending` row is a press that was cut off.
FLIGHT = 90
#: What the service answers when it changed nothing: a semantic patch applies whole or not at all.
REFUSED = {400: "", 401: "the token was refused", 403: "the token was refused", 404: "", 405: "this environment requires an approval",
           409: "another change is in progress", 429: "the service's limit is reached"}
SUBJECT = ("project", "flag", "env", "to")


def _digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:32]


def _key(subject: dict, on: bool, version: int) -> str:
    """What a confirmation holds good for: the subject, then the state it was read in."""
    return _digest(*(subject[name] for name in SUBJECT)) + _digest(*(subject[name] for name in SUBJECT), on, version)


def _subject(held: dict, given: dict) -> dict:
    subject = {name: given.get(name) for name in SUBJECT}
    if not all(isinstance(value, str) for value in subject.values()) or not ld_client.KEY.fullmatch(subject["flag"]):
        raise ValueError("Name one project, flag and environment, and on or off.")
    if held["unset"] or subject["project"] not in held["projects"] or subject["env"] not in held["environments"]:
        raise ValueError("The project or the environment is not one that ld.projects and ld.environments name.")
    if subject["to"] not in ("on", "off"):
        raise ValueError("A flip is to on or to off.")
    return subject


def _why_not(connection, held: dict) -> str:
    """Why this dashboard only drafts a flip, "" when it can send one. Whether a token is named, never what it is."""
    from sd_db import writes

    if not ld_store.on_hub(connection):
        return "Only the hub's dashboard can send a flip."
    if held["flip"] != "on":
        return "ld.flip is not on."
    if not os.environ.get("SD_LD_WRITE_TOKEN") and not writes.read_settings(connection, ["ld.write_secret"]).get("ld.write_secret"):
        return "No writing token is set: name its secret in ld.write_secret on Settings, or export SD_LD_WRITE_TOKEN."
    return ""


def _live(subject: dict, token: str) -> dict:
    """The flag's environment as the service holds it now; `LdError` when it does not read."""
    found = ld_client.flag(subject["project"], subject["flag"], subject["env"], token)
    given = found.get("environments")
    read = ld_sync.environment(given.get(subject["env"]) if isinstance(given, dict) else None)
    if read is None:
        raise ld_client.LdError(0, "the flag's state does not read")
    return read


def preview(connection, given: dict, now: str) -> dict:
    """What a press would change, in words, with the key to confirm it where this dashboard can send it. It writes nothing."""
    held = ld_store.settings(connection)
    subject = _subject(held, given)
    stored = ld_store.row(connection, f"ld:flag:{subject['project']}:{subject['flag']}") or {"name": subject["flag"], "env": {}}
    env, read, why = stored["env"].get(subject["env"]), ld_store.read_state(connection, held, now)["at"], _why_not(connection, held)
    live = False
    if ld_store.on_hub(connection):
        token, problem = ld_client.reading_token(connection)
        try:
            env, read, live = (_live(subject, token), now, True) if token else (env, read, False)
        except ld_client.LdError as error:
            problem = str(error)
        why = why if live else f"The flag was not read live: {problem}"
    if env is None:
        return {**subject, "state": "down", "reason": f"The flag's state is not known. {why}", "can": False}
    last = next((row for row in sorted(ld_store.rows(connection, "ld:change:").values(), key=lambda row: row["at"], reverse=True)
                 if (row["project"], row["flag"]) == (subject["project"], subject["flag"]) and {subject["env"], "*"} & set(row["environments"])), None)
    url, was = env["url"] or f"{ld_client.HOST}/", "on" if env["on"] else "off"
    production = subject["env"] in held["production"]
    out = {**subject, "state": "read", "reason": "", "name": stored["name"], "production": production, "from": was, "changed": env["changed"],
           "who": last["who"] if last and last["at"][:19] == env["changed"][:19] else "", "read": read, "url": url, "can": not why, "why": why,
           "chat": f"Please turn {subject['to']} the flag {subject['flag']} in {subject['env']}{' (production)' if production else ''}. "
                   f"It is {was} now. {url}"}
    return {**out, "key": _key(subject, env["on"], env["version"]), "nonce": secrets.token_hex(16)} if not why else out


def _writing_token(connection) -> tuple[str, str]:
    """The writing token, for one request, and why there is none. Nothing keeps it."""
    if os.environ.get("SD_LD_WRITE_TOKEN"):
        return os.environ["SD_LD_WRITE_TOKEN"], ""
    return ld_client.named_token(connection, "ld.write_secret", "SD_LD_WRITE_TOKEN", {})


def _send(connection, subject: dict, nonce: str) -> tuple[str, dict | str]:
    """The one PATCH: `("done", environment)`, or `(notoken|refused|unknown, why)`. One attempt."""
    token, why = _writing_token(connection)
    if not token:
        return "notoken", why
    body = {"environmentKey": subject["env"], "instructions": [{"kind": "turnFlagOn" if subject["to"] == "on" else "turnFlagOff"}],
            "comment": f"sd dashboard flip {nonce}"}
    try:
        found = ld_client.call("PATCH", f"/api/v2/flags/{quote(subject['project'], safe='')}/{quote(subject['flag'], safe='')}", token, body=body)
    except ld_client.LdError as error:
        if error.status not in REFUSED:
            return "unknown", str(error)
        said = ": ".join(filter(None, (REFUSED[error.status], str(error))))
        return "refused", f"{said}, until {error.until}" if error.until else said
    given = found.get("environments")
    env = ld_sync.environment(given.get(subject["env"]) if isinstance(given, dict) else None)
    if env is None or env["on"] != (subject["to"] == "on"):
        return "unknown", "the service answered 200 with another state"
    return "done", env


def _ended(connection, key: str, row: dict, state: str, said: str) -> str:
    """Record how a press ended. A record that fails changes no outcome: the row then reads as not known."""
    try:
        ld_store.put(connection, key, {**row, "state": state, "said": said})
    except Exception as error:  # noqa: BLE001 - the flag's change is made or refused by now, whatever this write does
        return f"{said} This was not recorded: {type(error).__name__}."
    return said


def _stored(connection, subject: dict, env: dict) -> None:
    """Put a live answer in the stored flag, so the page's next read shows it."""
    key = f"ld:flag:{subject['project']}:{subject['flag']}"
    row = ld_store.row(connection, key)
    if row:
        old = row["env"].get(subject["env"]) or {}
        ld_store.put(connection, key, {**row, "env": {**row["env"], subject["env"]: {**env, "status": old.get("status", ""), "requested": old.get("requested", "")}}})


def state_of(row: dict, now: str) -> str:
    return "unknown" if row["state"] == "sending" and row["at"] < ld_store.before(now, seconds=FLIGHT) else row["state"]


def flip(payload: dict, principal: str):
    """`POST /api/ld/flip`: `{project, flag, env, to, key, nonce, typed}`. `typed` is the flag's key, which a production
    environment asks for."""
    nonce, given = payload.get("nonce"), payload.get("key")
    if not isinstance(nonce, str) or not re.fullmatch(r"[0-9a-f]{32}", nonce) or not isinstance(given, str) or not re.fullmatch(r"[0-9a-f]{64}", given):
        raise ValueError("The press holds no key of a shown dialog.")

    def press(connection):
        from sd_db.database import transaction

        held, now = ld_store.settings(connection), ld_client.now()
        subject = _subject(held, payload)
        if why := _why_not(connection, held):
            raise ValueError(why)
        if subject["env"] in held["production"] and payload.get("typed") != subject["flag"]:
            raise ValueError("A production flip needs the flag's key, typed.")
        if given[:32] != _digest(*(subject[name] for name in SUBJECT)):
            return 409, {"error": "The confirmation was for another flag, environment or direction. Nothing was sent."}
        token, why = ld_client.reading_token(connection)
        if not token:
            raise ValueError(why)
        key, about = f"ld:flip:{nonce}", f"{subject['flag']} in {subject['env']}"
        row = {**subject, "state": "sending", "said": "", "at": now, "who": principal}
        with transaction(connection):
            for other, body in ld_store.rows(connection, "ld:flip:").items():
                state = state_of(body, now)
                if other == key:
                    return 409, {"error": f"This dialog was already sent: {body['said'] or 'its outcome is not known.' if state != 'sending' else 'it is still running.'}",
                                 "outcome": state}
                if state == "sending" and all(body[name] == subject[name] for name in SUBJECT[:3]):
                    return 409, {"error": f"Another flip of {about} is still running. Nothing was sent."}
            ld_store.put(connection, key, row)
        try:
            env = _live(subject, token)
        except ld_client.LdError as error:
            return 409, {"error": _ended(connection, key, row, "refused", f"Nothing was sent: the flag was not read again ({error}).")}
        if _key(subject, env["on"], env["version"]) != given:
            _stored(connection, subject, env)
            return 409, {"error": _ended(connection, key, row, "refused", f"Nothing was sent: {about} changed since you read it. "
                                         f"It is {'on' if env['on'] else 'off'} now.")}
        if env["on"] == (subject["to"] == "on"):
            return {"outcome": "done", "said": _ended(connection, key, row, "done", f"{about} is already {subject['to']}. Nothing was sent.")}
        outcome, found = _send(connection, subject, nonce)
        if outcome == "done":
            said = _ended(connection, key, row, "done", f"{about}: {'on' if env['on'] else 'off'} to {subject['to']}, "
                                                        f"version {env['version']} to {found['version']}.")
            try:
                _stored(connection, subject, found)
            except Exception as error:  # noqa: BLE001 - the flag is changed: a stored copy that is late is no failure of it
                said += f" The page shows it after the next read ({type(error).__name__})."
            return {"outcome": "done", "said": said}
        if outcome == "unknown":
            said = _ended(connection, key, row, "unknown", f"Not known: {found}. {_after(subject, token)}")
            return 504, {"error": said, "outcome": "unknown"}
        said = _ended(connection, key, row, "refused", f"Nothing changed: {found}." if outcome == "refused" else f"Nothing was sent. {found}")
        return (502 if outcome == "refused" else 409), {"error": said, "outcome": "refused"}

    return press


def _after(subject: dict, token: str) -> str:
    """One reread after an outcome that is not known, in words. It proves the flag's state, never who made it."""
    try:
        on = _live(subject, token)["on"]
    except ld_client.LdError:
        return "Read the flag again before you press."
    if on == (subject["to"] == "on"):
        return f"The flag is {subject['to']} now; whether this press did it is not known."
    return f"The flag is still {'on' if on else 'off'}. Read it again before you press: the call may land late."


def recent(connection, held: dict, now: str) -> list[dict]:
    """The presses of the last day whose outcome is not known, for the Flags view."""
    edge = ld_store.before(now, days=1)
    return [{"id": key, "at": row["at"], "said": f"{row['flag']} in {row['env']}, to {row['to']}: "
             + (row["said"] or "the dashboard stopped before it recorded an answer.")}
            for key, row in ld_store.rows(connection, "ld:flip:").items()
            if row["at"] >= edge and row["project"] in held["projects"] and state_of(row, now) == "unknown"]
