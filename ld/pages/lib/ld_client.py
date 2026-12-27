"""LaunchDarkly's REST interface over HTTPS (sd:15926): one call, the reads, and the reading token.

Every call goes to `HOST`, a constant, so no setting can send a token to another host, and no redirect is followed. An
error's text is the status and the service's own `code` and `message`: never a header, and never the token. The writing
token is not this module's: `ld_flip` alone reads it.

No page of the service says how the audit log pages or in which order it answers. `changes` pages by date, and an answer
that is not newest first raises, as a page read in the wrong order would lose changes and say nothing."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.parse import quote, urlencode

HOST = "https://app.launchdarkly.com"
VERSION = "20240415"
TIMEOUT = 15
SECRET_SECONDS = 8
FLAGS, ENTRIES = 50, 20
#: The most pages of one flag list: past it the read is a partial one.
PAGES = 200
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,255}")
_HELD: dict[str, str] = {}


class LdError(Exception):
    """A call with no usable answer. `status` 0 is no answer at all; `until` is when a limit resets."""

    def __init__(self, status: int, text: str, until: str = ""):
        super().__init__(text)
        self.status, self.until = status, until


def iso(ms) -> str:
    """A Unix time in milliseconds as UTC text of one width, so that text order is time order; "" for no such time."""
    if type(ms) is not int or not 0 < ms < 253402300800000:
        return ""
    return (datetime(1970, 1, 1) + timedelta(milliseconds=ms)).isoformat(timespec="milliseconds") + "Z"


def ms(moment: str) -> int:
    return round(datetime.fromisoformat(moment.replace("Z", "+00:00")).timestamp() * 1000)


def now() -> str:
    return iso(round(datetime.now(timezone.utc).timestamp() * 1000))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an error: following it would send the token to wherever it points."""

    def redirect_request(self, *args, **kwargs):
        return None


def transport(method: str, url: str, headers: dict, data: bytes | None) -> tuple[int, dict, bytes]:
    """The one way out: `(status, headers, body)`. The tests put a stand-in here."""
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        answer = urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT)  # noqa: S310 - HOST is https
    except urllib.error.HTTPError as error:
        answer = error
    with answer:
        return answer.status, dict(answer.headers), answer.read()


def call(method: str, path: str, token: str, query=(), body: dict | None = None) -> dict:
    """The JSON object a 200 holds; any other answer raises `LdError`."""
    headers = {"Authorization": token, "LD-API-Version": VERSION, "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json; domain-model=launchdarkly.semanticpatch"
    try:
        status, answered, raw = transport(method, f"{HOST}{path}{'?' + urlencode(query) if query else ''}", headers,
                                          None if body is None else json.dumps(body).encode())
    except (OSError, HTTPException, ValueError) as error:  # ValueError: a token no header can hold
        raise LdError(0, f"the service gave no answer ({type(error).__name__})") from None
    try:
        document = json.loads(raw)
    except ValueError:
        document = None
    if status == 200 and isinstance(document, dict):
        return document
    if status == 200:
        raise LdError(0, "the service's answer does not read")
    said = document if isinstance(document, dict) else {}
    text = " ".join(f"{said.get('code') or ''} {said.get('message') or ''}".split()).replace(token, "…")[:200]
    named = {name.lower(): value for name, value in answered.items()}
    raise LdError(status, f"HTTP {status}{f': {text}' if text else ''}", _reset(named) if status == 429 else "")


def _reset(headers: dict) -> str:
    """When a limit resets: the header's own time, or a minute from now, and an hour at most."""
    soon, value = ms(now()), str(headers.get("x-ratelimit-reset") or "")
    after = str(headers.get("retry-after") or "")
    at = int(value) if value.isdecimal() else soon + 1000 * int(after) if after.isdecimal() else soon + 60_000
    return iso(min(max(at, soon + 1000), soon + 3_600_000))


def reading_token(connection) -> tuple[str, str]:
    """The reading token and "", or "" and why there is none. The reason never holds a value."""
    if os.environ.get("SD_LD_READ_TOKEN"):
        return os.environ["SD_LD_READ_TOKEN"], ""
    return named_token(connection, "ld.read_secret", "SD_LD_READ_TOKEN", _HELD)


def named_token(connection, setting: str, variable: str, held: dict) -> tuple[str, str]:
    """The secret that `setting` names, kept in `held`."""
    from sd_db import config, writes

    name = str(writes.read_settings(connection, [setting]).get(setting) or "")
    if not name:
        return "", f"No token is set: name its secret in {setting} on Settings, or export {variable}."
    if name not in held:
        try:
            value = config.secret(name, variable, timeout=SECRET_SECONDS)
        except Exception as error:  # noqa: BLE001 - the reader's own first line says which secret and why
            return "", f"The token was not read: {(str(error).splitlines() or [type(error).__name__])[0]}"
        if not value:
            return "", f"The token was not read: the secret that {setting} names holds no value."
        held[name] = value
    return held[name], ""


def get(path: str, token: str, query=()) -> dict:
    """One read. A refused token is dropped, so a replaced one is read the next time."""
    try:
        return call("GET", path, token, query)
    except LdError as error:
        if error.status in (401, 403):
            _HELD.clear()
        raise


def flag(project: str, key: str, environment: str, token: str) -> dict:
    return get(f"/api/v2/flags/{quote(project, safe='')}/{quote(key, safe='')}", token, [("env", environment)])


def _items(document: dict) -> list:
    if not isinstance(document.get("items"), list):
        raise LdError(0, "the service's answer holds no list")
    return document["items"]


def flags(project: str, environments: list[str], token: str):
    """Each page of a project's flags, as `(items, totalCount or None, whether it is the last)`."""
    for page in range(PAGES):
        found = get(f"/api/v2/flags/{quote(project, safe='')}", token,
                    [*(("env", each) for each in environments), ("limit", FLAGS), ("offset", page * FLAGS)])
        items, links, total = _items(found), found.get("_links"), found.get("totalCount")
        last = not (isinstance(links, dict) and links.get("next")) or not items
        yield items, total if type(total) is int else None, last
        if last:
            return


def statuses(project: str, environment: str, token: str) -> dict[str, tuple[str, str]]:
    """Each flag's `(status, last requested)` in one environment, by flag key."""
    found = {}
    for row in _items(get(f"/api/v2/flag-statuses/{quote(project, safe='')}/{quote(environment, safe='')}", token)):
        try:
            key = row["_links"]["parent"]["href"].rsplit("/", 1)[1]
            asked = row.get("lastRequested") or ""
            found[key] = (str(row["name"]), iso(ms(asked)) if asked else "")
        except (KeyError, TypeError, AttributeError, IndexError, ValueError):
            raise LdError(0, "a flag's status does not read") from None
    return found


def changes(after: int, before: int, token: str) -> list:
    """The newest `ENTRIES` of the change history between two times, newest first."""
    items = _items(get("/api/v2/auditlog", token, [("after", after), ("before", before), ("limit", ENTRIES)]))
    dates = [row["date"] for row in items if isinstance(row, dict) and type(row.get("date")) is int]
    if dates != sorted(dates, reverse=True):
        raise LdError(0, "the change history did not come newest first")
    return items
