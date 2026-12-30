"""The Team page's three views (sd:16162): this week's quilt, where a word helps, and cheers.

A view holds the parts of the features that are on, each read through its own gate (`messages.build`, `optin.people`). A
person stands there by name, or as "a teammate" without a roster line; no count, age or rank is about a person. What a
press sends is not here: the page reads it from the feature's own document, which shows each text before it goes."""

from __future__ import annotations

from . import forge_read, messages, optin, work

WORD = ("digest", "load", "wall")


def _off(*features: str) -> dict:
    return {"state": "off", "reason": f"This view is off. Turn it on: add {' or '.join(features)} to team.features."}


def _shared(connection) -> bool:
    """Whether anybody but the operator can be read of."""
    return bool(optin.areas(connection)) and not optin.roster(connection)[1]


def week(connection) -> dict:
    landed, quest = (messages.build(connection, feature) for feature in ("wins", "quest"))
    shared, wall = _shared(connection), optin.on(connection, "wall")
    if landed["state"] == quest["state"] == "off" and not wall:
        return _off("wins", "quest", "wall")
    # The wall alone is read at its own button: here its settings say what it can hold.
    lead = next((each for each in (landed, quest) if each["state"] != "off"), None) or messages.reach(connection, optin.repositories(connection, "wall"), not shared)
    if landed["state"] == "down" and quest.get("goals"):
        # The goals are not read from the forge, so they stand without the picture.
        lead = {"state": "partial", "reason": f"This week's picture was not read. {landed['reason']}"}
    return {"state": lead["state"], "reason": lead["reason"], "patches": landed.get("patches"), "alone": not shared,
            "quest": None if quest["state"] == "off" else {"goals": quest.get("goals"), "reason": quest["reason"],
                                                              "publish": shared and bool(quest.get("goals") and optin.page(connection))},
            "publish": shared and wall and bool(optin.page(connection)),
            "word": shared and any(optin.on(connection, feature) for feature in WORD)}


def word(connection) -> dict:
    on = [feature for feature in WORD if optin.on(connection, feature)]
    if not on:
        return _off(*WORD)
    slugs, shared, now = optin.repositories(connection, on[0]), _shared(connection), messages._now()
    out = {**messages.reach(connection, slugs, not shared), "alone": not shared, "cards": []}
    if not shared or not slugs:
        forge_read.read("word", {})  # nobody is asked about, so the last answer goes
        return out

    def drafts(who):
        return bool(who["slack"]) and who["login"] in joined and messages.digest_open(connection, who, now)

    joined = {who["login"] for who in optin.people(connection, "digest")}
    try:
        return {**out, "cards": work.meetings({feature: optin.people(connection, feature) for feature in WORD}, slugs, drafts)}
    except forge_read.Unread as problem:
        return {**out, "state": "down", "reason": f"The forge was not read: {problem}. What waits is not known."}


def cheers(connection) -> dict:
    thanks, badges = (messages.build(connection, feature) for feature in ("kudos", "badges"))
    held = [each for each in (thanks, badges) if each["state"] != "off"]
    if not held:
        return _off("kudos", "badges")
    down = all(each["state"] == "down" for each in held)
    nameless = [{"what": row["what"], "url": row["url"]} for row in thanks["rows"]]
    return {"state": "down" if down else "read", "reason": held[0]["reason"] if down else "",
            "thanks": None if thanks["state"] == "off" else {**{key: value for key, value in thanks.items() if key not in ("rows", "period")}, "nameless": nameless},
            "stickers": None if badges["state"] == "off" else {"state": badges["state"], "reason": badges["reason"], "kinds": badges.get("stickers", [])}}


VIEWS = {"week": week, "word": word, "cheers": cheers}
