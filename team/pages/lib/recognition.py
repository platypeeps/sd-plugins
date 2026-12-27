"""The recognition service behind the Kudos view (sd:15886): the set values, the token, and three calls to the service.

`values`, `left` and `give` are Bonusly's (docs.bonus.ly/reference: get_company, get_me, create_bonus, read 2026-12-27). It
takes one text and reads the amount, the person and the hashtag out of it, so `sentence` refuses their marks in anyone's
words. The token goes in one header to the set address: no redirect is followed, and no reason, log or row holds it."""

from __future__ import annotations

import json
import math
import os
import re
import socket
import ssl
import unicodedata
import urllib.error
import urllib.request

from . import messages, optin

VALUES = "team.values"
VARIABLE = "SD_TEAM_RECOGNITION_TOKEN"
#: Each provider and its own address. A second provider brings its own three calls.
PROVIDERS = {"bonusly": "https://bonus.ly/api/v1"}
#: Encrypted, or this machine alone: the token goes there.
ADDRESS = re.compile(r"(?:https://[A-Za-z0-9.-]+(?::[0-9]{2,5})?|http://127\.0\.0\.1:[0-9]{2,5})(?:/[A-Za-z0-9._-]+)*")
KINDS = ("review", "handoff")
TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
TIMEOUT, SECRET_SECONDS, BYTES, SENTENCE = 15, 8, 1_000_000, 500
#: A failure before the request left: nothing was given.
NOT_SENT = (ConnectionRefusedError, socket.gaierror, ssl.SSLCertVerificationError)
#: The token by its secret's name, in this process alone. A service that refuses it drops it.
_HELD: dict[str, str] = {}


class Refused(Exception):
    """The service gave nothing, and why."""


class BadToken(Refused):
    """The service refused the token: every other give would fail the same way."""


class Silent(Exception):
    """No answer that says what became of the request."""


def sentence(text: str, give: bool) -> str:
    """The operator's one line as it goes out; `ValueError` names what the service would read as something else."""
    text = " ".join("".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in text).split())
    if len(text) > SENTENCE:
        raise ValueError(f"A sentence holds at most {SENTENCE} characters.")
    found = re.search(r"[@#]|\+\s*\d", unicodedata.normalize("NFKC", text)) if give else None
    if found:
        raise ValueError(f"A sentence cannot hold {'+ before a digit' if found[0][0] == '+' else found[0]}: the service reads it as "
                         + {"@": "a person.", "#": "a value.", "+": "an amount."}[found[0][0]])
    return text


def _line(text: str) -> tuple[dict, str]:
    """One line of `team.values`, and what is wrong with it."""
    parts = optin._WORD.split(text)
    fields = {name: value.strip() for name, value in zip(parts[1::2], parts[2::2])}
    if parts[0].strip() or len(fields) != len(parts) // 2:
        return {}, "not tag=… name=… means=…, each once"
    if unknown := sorted(set(fields) - {"tag", "name", "means", "for", "points"}):
        return {}, f"unknown field {unknown[0]}"
    if not TAG.fullmatch(fields.get("tag", "").removeprefix("#")):
        return {}, "tag is not one hashtag"
    if not fields.get("name") or not fields.get("means"):
        return {}, "a value needs name and means"
    try:
        sentence(fields["name"], True)
    except ValueError as problem:
        return {}, f"name: {problem}"
    kinds = [kind.strip() for kind in fields["for"].split(",")] if "for" in fields else []
    if not set(kinds) <= set(KINDS):
        return {}, f"for is not a list of {', '.join(KINDS)}"
    if "points" in fields and not re.fullmatch(r"[1-9][0-9]{0,4}", fields["points"]):
        return {}, "points is not a number from 1 to 99999"
    return {"tag": fields["tag"].removeprefix("#"), "name": fields["name"], "for": frozenset(kinds), "points": int(fields.get("points", 0))}, ""


def parse(text: str) -> tuple[list[dict], list[str]]:
    """The values in their order, and one problem per line that does not read or claims a deed another line claims."""
    found, wrong, claimed = [], [], {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        value, problem = _line(line.strip())
        for kind in sorted(value.get("for", ())):
            if kind in claimed:
                problem = f"it claims {kind}, as line {claimed[kind]} does"
            claimed.setdefault(kind, number)
        if problem:
            wrong.append(f"line {number}: {problem}")
        else:
            found.append(value)
    return found, wrong


def problems(text: str) -> list[str]:
    return parse(text)[1]


def values_set(connection) -> tuple[list[dict], str]:
    """The operator's values, and why they did not read. One bad line leaves them all unread, as the roster's does."""
    from sd_dashboard import setting_rows

    text, _, problem = setting_rows.text(connection, VALUES)
    if problem:
        return [], f"{VALUES} was {problem}"
    found, wrong = parse(text or "")
    return ([], f"{VALUES} does not read: {wrong[0]}") if wrong else (found, "")


def service(connection) -> dict | None:
    """The set service as `{name, url, secret}`, None for none. A name or address of no known shape is a `Refused`."""
    from sd_db import writes

    keys = ["team.recognition", "team.recognition_url", "team.recognition_secret"]
    found = writes.read_settings(connection, keys)
    name, url, secret = (str(found.get(key) or "") for key in keys)
    if not name:
        return None
    url = (url or PROVIDERS.get(name, "")).rstrip("/")
    if name not in PROVIDERS or not ADDRESS.fullmatch(url):
        raise Refused("team.recognition names no known service" if name not in PROVIDERS else "team.recognition_url is no https address")
    return {"name": name, "url": url, "secret": secret}


def token(found: dict) -> tuple[str, str]:
    """The operator's token and "", or "" and why there is none. The reason never holds it."""
    held = os.environ.get(VARIABLE) or _HELD.get(found["secret"], "")
    if not held and not found["secret"]:
        return "", f"No token is set: name its secret in team.recognition_secret, or export {VARIABLE}"
    if not held:
        from sd_db import config

        try:
            held = config.secret(found["secret"], VARIABLE, timeout=SECRET_SECONDS)
        except Exception as error:  # noqa: BLE001 - the reader's own first line says which secret and why
            return "", f"The token was not read: {(str(error).splitlines() or [type(error).__name__])[0]}"
    if not re.fullmatch(r"[\x21-\x7e]{1,1000}", held or ""):  # http.client's own refusal would name the header, token and all
        return "", "The token was not read: what team.recognition_secret names holds none"
    if not os.environ.get(VARIABLE):
        _HELD[found["secret"]] = held
    return held, ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an error: following it would send the token to wherever it points."""

    def redirect_request(self, *args, **kwargs):
        return None


def _ask(found: dict, path: str, body: dict | None = None) -> dict:
    """The `result` of a success. `Refused` for a request that did nothing, `Silent` for one whose end is not known."""
    held, why = token(found)
    if not held:
        raise Refused(why)
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(found["url"] + path, data=data, headers={  # noqa: S310 - ADDRESS holds the scheme
        "Authorization": f"Bearer {held}", "Accept": "application/json", **({"Content-Type": "application/json"} if data else {})})
    code, raw = 0, b""
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT) as answer:
            code, raw = answer.status, answer.read(BYTES)
    except urllib.error.HTTPError as error:
        code = error.code
        try:
            raw = error.read(BYTES)
        except Exception:  # noqa: BLE001 - its status alone says enough
            raw = b""
        finally:
            error.close()
    except Exception as error:  # noqa: BLE001 - named by its type alone: its text may hold what was sent
        cause = error.reason if isinstance(error, urllib.error.URLError) else error
        if isinstance(cause, NOT_SENT):
            raise Refused(f"the service was not reached ({type(cause).__name__})") from None
        raise Silent(f"the service gave no answer ({type(cause).__name__})") from None
    try:
        said = json.loads(raw)
    except (ValueError, RecursionError):
        said = None
    said = said if isinstance(said, dict) else {}
    message = messages.line(str(said.get("message") or "").replace(held, "(the token)"), 200)
    if code == 401:
        _HELD.pop(found["secret"], None)
        raise BadToken("the service refused the token (HTTP 401)")
    if code >= 500:  # a gateway's answer: what the service did behind it is not known
        raise Silent(f"HTTP {code}")
    if not 200 <= code < 300:
        raise Refused(f"HTTP {code}{f': {message}' if message else ''}")
    if said.get("success") is not True or not isinstance(said.get("result"), dict):
        raise Silent("the service's answer does not read")
    return said["result"]


def values(found: dict) -> tuple[frozenset[str], list[int]]:
    """The hashtags the service lists, lower case with no `#`, and the amounts it allows."""
    company = _ask(found, "/companies/show")
    tags, amounts = company.get("company_hashtags"), company.get("give_amounts")
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags) or not isinstance(amounts, list):
        raise Silent("the service's list of values does not read")
    return (frozenset(tag.removeprefix("#").casefold() for tag in tags),
            sorted(int(each) for each in amounts if (type(each) is int or type(each) is float and each.is_integer()) and each > 0))


def left(found: dict) -> int | None:
    """The whole points the operator may still give; 0 for one who may not give, None when the service does not say."""
    me = _ask(found, "/users/me")
    if me.get("can_give") is not True:
        return 0
    points = me.get("giving_balance")
    return int(points) if type(points) is int or type(points) is float and math.isfinite(points) else None


def give(found: dict, name: str, points: int, tag: str, text: str) -> str:
    """Give, and the service's id of it."""
    made = _ask(found, "/bonuses", {"reason": f"+{points} @{name} {text} #{tag}"})
    return messages.line(made.get("id") or "with no id", 80)
