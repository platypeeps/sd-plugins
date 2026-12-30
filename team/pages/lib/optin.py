"""The team plugin's gate (sd:15871): who may be named or messaged, and whose repositories may be read whole.

Each read, each press and each message of a press starts here, and reads the settings again. A feature that is off
answers nobody. The operator is first and needs no roster line; another person is there only with the feature on their
line, a team area set and a roster that reads. A roster that does not read, or does not parse, is everybody else out."""

from __future__ import annotations

import re
from datetime import date

#: The features whose press drafts or sends a message, those whose press publishes a Notion page (sd:15872), and all.
SENDS = ("digest", "recap", "handoff", "kudos")
PUBLISHES = ("decisions", "wall", "quest")
FEATURES = (*SENDS, *PUBLISHES, "load", "wins", "badges", "catalogue")
#: The areas that are never the team's, whatever `team.areas` says.
PRIVATE = frozenset({"home", "hoa", "personal"})
ROSTER = "team.roster"
#: The operator, as the forge's searches name them: no login of theirs is needed.
ME = "@me"
SLACK = re.compile(r"[UW][A-Z0-9]{6,20}")
#: One word: the service would read a space, a second @ or a # in it as something else.
SERVICE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
CHANNEL = re.compile(r"[CG][A-Z0-9]{6,20}")
#: A Notion page: its id, or an address that ends with it.
PAGE = re.compile(r"(?:https://\S*[/-])?([0-9a-fA-F]{8}-?(?:[0-9a-fA-F]{4}-?){3}[0-9a-fA-F]{12})(?:[?#]\S*)?")
#: A forge login. `ticket` and `channel` are what a watermark calls its other two destinations (messages.py).
LOGIN = re.compile(r"(?!(?:ticket|channel)$)[a-z0-9](?:[a-z0-9-]{0,38})")
JIRA = re.compile(r"[A-Z][A-Z0-9_]+-[1-9][0-9]{0,9}")
#: One part of a goal: an item, or a ticket by its ref (sd:15873).
PART = re.compile(rf"(?:(sd):)?([1-9][0-9]{{0,11}})|(github):([A-Za-z0-9._-]+/[A-Za-z0-9._-]+#[1-9][0-9]{{0,9}})|(jira):({JIRA.pattern})")
_WORD = re.compile(r"(?:^|\s)([a-z]+)=")


def _line(text: str) -> tuple[dict, str]:
    """One roster line's fields, and what is wrong with it ("" for nothing). `how` may hold spaces."""
    parts = _WORD.split(text)
    fields = {name: value.strip() for name, value in zip(parts[1::2], parts[2::2])}
    if parts[0].strip() or len(fields) != len(parts) // 2:
        return {}, "not login=… features=… agreed=… how=…, each once"
    if unknown := sorted(set(fields) - {"login", "features", "agreed", "how", "slack", "recognition", "hide"}):
        return {}, f"unknown field {unknown[0]}"
    fields["login"] = fields.get("login", "").lower()
    if not LOGIN.fullmatch(fields["login"]):
        return {}, "login is not a forge login"
    names = [name.strip() for name in fields.get("features", "").split(",")]
    if not set(names) <= set(FEATURES):
        return {}, f"features is not a list of {', '.join(FEATURES)}"
    try:
        date.fromisoformat(fields.get("agreed", ""))
    except ValueError:
        return {}, "agreed is not a date, as 2026-12-25"
    if not fields.get("how"):
        return {}, "how does not say how the person agreed"
    if fields.get("slack") and not SLACK.fullmatch(fields["slack"]):
        return {}, "slack is not a member id, as U0123456789"
    if fields.get("recognition") and not SERVICE_NAME.fullmatch(fields["recognition"]):
        return {}, "recognition is not the person's one name in the recognition service, without @"
    if fields.get("hide", "badges") != "badges":
        return {}, "hide takes badges alone"
    # A person who hides their badges has not joined them, whatever `features` says.
    return {"login": fields["login"], "slack": fields.get("slack", ""), "recognition": fields.get("recognition", ""),
            "features": frozenset(names) - {fields.get("hide")}}, ""


def parse(text: str) -> tuple[list[dict], list[str]]:
    """The roster's persons in login order, and one problem per line that does not read."""
    found: dict[str, dict] = {}
    problems = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        person, wrong = _line(line.strip())
        if not wrong and person["login"] in found:
            wrong = "a second line for one login"
        if wrong:
            problems.append(f"line {number}: {wrong}")
        else:
            found[person["login"]] = person
    return [found[login] for login in sorted(found)], problems


def problems(text: str) -> list[str]:
    return parse(text)[1]


def _value(connection, key: str) -> str:
    from sd_db import writes

    return str(writes.read_settings(connection, [key]).get(key) or "")


def _words(connection, key: str) -> frozenset[str]:
    return frozenset(word.strip() for word in _value(connection, key).split(",") if word.strip())


def on(connection, feature: str) -> bool:
    return feature in FEATURES and feature in _words(connection, "team.features")


def sends(connection, feature: str) -> bool:
    return feature in SENDS and on(connection, feature) and feature in _words(connection, "team.send")


def areas(connection) -> frozenset[str]:
    return _words(connection, "team.areas") - PRIVATE


def channel(connection) -> str:
    """The recap's channel id, "" for none or for a value that is no id."""
    value = _value(connection, "team.channel")
    return value if CHANNEL.fullmatch(value) else ""


def page(connection) -> str:
    """The id of the Notion page the team's pages go under, "" for none or for a value that names none."""
    found = PAGE.fullmatch(_value(connection, "team.notion_page"))
    return found[1] if found else ""


def quest(connection) -> list[tuple[str, list[tuple[str, str]]]]:
    """The goals, each its name, "Quest" without one, and its parts, each `(sd|github|jira, name)` once; none for a value
    with a goal that does not read (sd:16525)."""
    goals = []
    for goal in _value(connection, "team.quest").split(";"):
        name, named, refs = goal.rpartition("=")
        found = [PART.fullmatch(word.strip()) for word in refs.split(",")]
        if not all(found) or named and not name.strip():
            return []
        goals.append((name.strip() or "Quest", list(dict.fromkeys(
            ("sd", each[2]) if each[2] else ("github", each[4].lower()) if each[4] else ("jira", each[6]) for each in found))))
    return goals


def roster(connection) -> tuple[list[dict], str]:
    """The roster's persons, and why it did not read ("" when it did). One bad line leaves the whole roster unread:
    which person it was about is not known."""
    from sd_dashboard import setting_rows

    text, _, problem = setting_rows.text(connection, ROSTER)
    if problem:
        return [], f"the roster was {problem}"
    found, wrong = parse(text or "")
    return ([], f"the roster does not read: {wrong[0]}") if wrong else (found, "")


def people(connection, feature: str) -> list[dict]:
    """Who `feature` may name, search and message: `{login, slack, recognition}`, the operator (`ME`) first; nobody when it is off."""
    if not on(connection, feature):
        return []
    others = roster(connection)[0] if areas(connection) else []
    return [{"login": ME, "slack": "", "recognition": ""}, *({key: p[key] for key in ("login", "slack", "recognition")} for p in others if feature in p["features"])]


def placed(connection):
    """`owns(**row)`: whether `places.placer` puts a row in a team area. An unknown area is not one."""
    from sd_dashboard import places

    team, area = areas(connection), places.placer(connection)
    return lambda **row: area(**row) in team


def repositories(connection, feature: str) -> frozenset[str]:
    """The `owner/name` of each repository whose work may be read whole, lower case: every registered checkout of it is
    in a team area. None with the feature off, no team area, or a roster that does not read."""
    from sd_db import repos

    if not on(connection, feature) or not areas(connection) or roster(connection)[1]:
        return frozenset()
    owns, held = placed(connection), {}
    for row in repos.registered(connection):
        remote = repos.parse_remote(row["remote"])
        if remote.kind == "github":
            held.setdefault(f"{remote.owner}/{remote.name}".lower(), []).append(owns(repo=row["path"]))
    return frozenset(slug for slug, ours in held.items() if all(ours))
