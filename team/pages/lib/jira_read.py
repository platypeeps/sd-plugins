"""The tickets of a goal's Jira refs (sd:16525), read under the operator's own Jira login and kept in memory alone.

A ref that stands above a story, as an epic does, stands for the tickets below it, level by level; one with nothing below
counts as itself. No sub-task counts, so a goal that names one has no figure. Of a ticket the read
asks its state, its level, its parent and its links: no title and no person. An answer that failed, was cut short or does
not read raises `Unread`: a goal has no figure then, never 0."""

from __future__ import annotations

from . import forge_read, optin
from .forge_read import Unread
from .messages import line

#: The tickets one answer holds, and the most answers to one search: more is a cut read.
PAGE, PAGES = 100, 10
FIELDS = ("status", "issuetype", "issuelinks", "parent")
#: What raises where an answer has another shape.
SHAPE = (KeyError, TypeError, AttributeError)


def _config() -> dict:
    from sd_db import shadow_jira, shadow_sync
    from sd_db.errors import SdDbError

    try:
        on = "jira" in shadow_sync.trackers()
    except SdDbError as error:
        raise Unread(line(error, 300)) from None
    if not on:
        raise Unread("the Jira plugin is off on this machine")
    config = shadow_jira.settings()
    if config["refused"]:
        raise Unread(config["refused"])
    if unset := shadow_jira.missing(config):
        raise Unread(f"{', '.join(unset)} is not set")
    return config


def _ask(config: dict, path: str, body: dict | None = None):
    from sd_db import shadow_jira

    answer, error = shadow_jira._request(config["base"] + path, config, body)
    if error:
        raise Unread(line(error, 300))
    return answer


def _rows(value) -> list:
    """An empty value of another type reads as no rows, so only a list is one."""
    if not isinstance(value, list):
        raise TypeError("no list")
    return value


def _flags(config: dict) -> list[str]:
    """The ids of the site's Flagged field: a custom field, so each site has its own."""
    # shortcut: found by its English name, ask for the field's type when a site has renamed it.
    try:
        return [each["id"] for each in _rows(_ask(config, "/rest/api/3/field")) if each["name"] == "Flagged"]
    except SHAPE:
        raise Unread("Jira's list of fields does not read") from None


def _done(fields: dict) -> bool:
    from sd_db import shadow_jira

    if not isinstance(fields["status"]["statusCategory"]["name"], str):
        raise TypeError("a category of another type")
    return shadow_jira.state_of(fields) == "closed"


def _state(fields: dict, flags: list[str]) -> str:
    """Blocked is any of three signs on a ticket that is not done (ruling #166090): a status named Blocked, the Flagged
    mark, or an "is blocked by" link to a ticket that is not done."""
    if _done(fields):
        return "done"
    # Jira leaves out a field that is off on the site, and gives null for one with no value.
    for name in ("issuelinks", *flags):
        if fields.get(name) is not None:
            _rows(fields[name])
    links = fields.get("issuelinks") or ()
    if any(link.get("inwardIssue") is None and link.get("outwardIssue") is None for link in links):
        raise TypeError("a link to no ticket")
    waits = [link for link in links for side in ("inward", "outward")
             if link.get(f"{side}Issue") is not None and link["type"][side].strip().lower() == "is blocked by" and not _done(link[f"{side}Issue"]["fields"])]
    return "blocked" if waits or fields["status"]["name"].strip().lower() == "blocked" or any(fields.get(flag) for flag in flags) else "open"


def _search(config: dict, field: str, keys, flags: list[str]) -> dict[str, dict]:
    """`{key: {state, level, parent}}` of every ticket whose `field` is one of `keys`."""
    quoted, found, after = ", ".join(f'"{key}"' for key in keys), {}, {}
    for _ in range(PAGES):
        answer = _ask(config, "/rest/api/3/search/jql", {"jql": f"{field} in ({quoted})", "maxResults": PAGE, "fields": [*FIELDS, *flags], **after})
        try:
            for each in _rows(answer["issues"]):
                fields = each["fields"]
                level, parent = fields["issuetype"]["hierarchyLevel"], (fields.get("parent") or {}).get("key")
                # A key goes into the next search, so it is one.
                if type(level) is not int or not optin.JIRA.fullmatch(each["key"]):
                    raise TypeError("a field of another type")
                found[each["key"]] = {"state": _state(fields, flags), "level": level, "parent": parent}
            if answer["isLast"] is True:
                return found
            if answer["isLast"] is not False or not isinstance(answer["nextPageToken"], str):
                raise TypeError("no next page where one is named")
            after = {"nextPageToken": answer["nextPageToken"]}
        except SHAPE:
            raise Unread("Jira's answer does not read") from None
    raise Unread(f"Jira's answer was cut at {PAGE * PAGES} tickets")


def tickets(keys: list[str]) -> dict[str, tuple[str, dict[str, str]]]:
    """`{ref: (address, {ticket: done|open|blocked})}`. With no ref Jira is not asked, and the last answer is dropped."""
    if not keys:
        forge_read._KEPT.pop("quest", None)
        return {}

    def found():
        from sd_db import shadow_jira

        config = _config()
        # A search with a wrong login finds nothing and gives no error.
        if error := shadow_jira.account_id(config)[1]:
            raise Unread(line(error, 300))
        flags = _flags(config)
        held = asked = _search(config, "key", keys, flags)
        if gone := [key for key in keys if key not in held]:
            raise Unread(f"Jira shows you no ticket {gone[0]}")
        if small := [key for key in keys if held[key]["level"] < 0]:
            raise Unread(f"{small[0]} is a sub-task, and none counts in a goal: name the ticket above it")
        below: dict[str, list[str]] = {}
        while above := [key for key, ticket in asked.items() if ticket["level"] > 0]:
            new = _search(config, "parent", above, flags)
            for key, ticket in new.items():
                # Each level is under the one above, so the walk ends.
                if ticket["parent"] not in above or ticket["level"] >= held[ticket["parent"]]["level"]:
                    raise Unread("Jira's answer does not read: a ticket is not below its parent")
                below.setdefault(ticket["parent"], []).append(key)
            asked = {key: ticket for key, ticket in new.items() if key not in held}
            held = {**held, **new}

        def under(key):
            return {name: state for each in below[key] for name, state in under(each).items()} if key in below else {key: held[key]["state"]}

        return {key: (f"{config['base']}/browse/{key}", under(key)) for key in keys}

    return forge_read._kept("quest", tuple(keys), found)
