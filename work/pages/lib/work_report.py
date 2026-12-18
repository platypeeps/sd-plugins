"""The operator's Mezmo work, read from the workflow database's `shadow` table alone (sd:14727): no tracker call.

Three sections:

- `tickets`: open Jira issues the operator holds (reason `assigned`, or `assignee` is the operator's Jira name), each
  with the GitHub pull requests that name it, open or merged.
- `untracked`: the operator's GitHub pull requests in a repo of the configured owners, open or merged in the last
  `WINDOW_DAYS`, that name no ticket; the repos the Mezmo ticket rule exempts (`work.exempt_repos`) are left out.
- `issues`: open GitHub issues in those owners' repos assigned to or filed by the operator.

A pull request names a ticket when its `linked_issues` hold the ticket's url or key, or its title or branch names the
key: GitHub's closing references hold GitHub issues only, and Mezmo branches and titles carry the Jira key, as the
core's Contributions reads them. A key is a whole token (`KEY`): `LOG-1a`, `PRE-LOG-1`, `LOG-1.5` or a repo named
`LOG-1` in a linked url names no `LOG-1`. A key counts only when a Jira row holds it, so a title's `UTF-8` is no
ticket. A pull request has no ticket when its `linked_issues` are empty and it names no such key. Every
name is matched whole, never by substring.

Who the operator is, and which owners and repos are their work, come from the plugin's config (`KEYS`, `OPTIONAL`),
never from this file: the repository is public.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

#: The plugin's config keys, as `sd config set` writes them, and what each one is.
KEYS = {
    "work.github_login": "the operator's GitHub login, the author of the pull requests listed",
    "work.jira_account": "the operator's Jira name, as the shadow rows' assignee holds it",
    "work.owners": "the GitHub owners whose repos are the operator's work, comma-separated",
}
#: Config keys the report reads when set: a repo named here needs no ticket.
OPTIONAL = {"work.exempt_repos": "the repo names whose pull requests need no ticket, comma-separated"}
#: A Jira key named in a title or branch: a whole token, not part of a longer word, number or key. A `-` may follow
#: (`LOG-1-fix`), but not a letter, `_` or a decimal (`LOG-1a`, `LOG-1_2`, `LOG-1.5`); none of `.`, `_` or `-` may lead.
KEY = re.compile(r"(?<![A-Za-z0-9_.-])[A-Z][A-Z0-9]+-[0-9]+(?![A-Za-z0-9_]|\.[0-9])")
#: How far back a merged pull request with no ticket is listed.
WINDOW_DAYS = 30


def _moment(value) -> datetime | None:
    """An ISO time as an aware datetime (a naive one is UTC), or None when it does not read."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _link(url) -> str:
    """The url when it is http(s), else "": a row's link is never a script."""
    return url if isinstance(url, str) and url.lower().startswith(("https://", "http://")) else ""


def _owner_repo(repo) -> tuple[str, str]:
    """`(owner, name)` of `owner/name`, lower case; `("", "")` for anything else."""
    parts = repo.lower().split("/") if isinstance(repo, str) else []
    return (parts[0], parts[1]) if len(parts) == 2 and all(parts) else ("", "")


def _linked(value) -> list[str]:
    """A row's `linked_issues` as a list of strings; a value that does not read is none."""
    try:
        found = json.loads(value) if isinstance(value, str) else None
    except ValueError:
        return []
    return [entry for entry in found if isinstance(entry, str) and entry.strip()] if isinstance(found, list) else []


def _canonical(url: str) -> str:
    return url.strip().rstrip("/").lower()


def _keys(row) -> set[str]:
    """Every Jira key a pull request names: a linked issue that is a key or a Jira url, and its title and branch."""
    linked = {_ticket_key(entry) or (entry.strip() if KEY.fullmatch(entry.strip()) else "")
              for entry in _linked(row["linked_issues"])}
    named = {key for text in (row["title"], row["branch"]) if isinstance(text, str) for key in KEY.findall(text)}
    return (linked | named) - {""}


def _ticket_key(url: str) -> str:
    """The key of a Jira issue url, `<base>/browse/<KEY>`; "" when the url ends in none."""
    tail = url.strip().rstrip("/").rsplit("/browse/", 1)
    return tail[1] if len(tail) == 2 and KEY.fullmatch(tail[1]) else ""


def _pull(row) -> dict:
    merged = row["state"] == "merged" or bool(row["merged_at"])
    return {"repo": row["repo"] or "", "number": row["number"], "title": row["title"] or "",
            "url": _link(row["url"]), "state": "merged" if merged else "open", "merged_at": row["merged_at"] or ""}


def _names(value: str) -> frozenset[str]:
    """A comma-separated list as its lower-case names, each stripped; empty names dropped."""
    return frozenset(name for name in (part.strip().lower() for part in value.split(",")) if name)


def missing(connection) -> tuple[dict, list[dict]]:
    """`(held values by key, each required key unset as {key, text})`."""
    from sd_db import writes

    held = writes.read_settings(connection, sorted({*KEYS, *OPTIONAL}))
    values = {key: (held.get(key) or "").strip() for key in {*KEYS, *OPTIONAL}}
    # A value of commas and spaces names no one: unset.
    return values, [{"key": key, "text": KEYS[key]} for key in sorted(KEYS) if not _names(values[key])]


def document(connection, *, now: str) -> dict:
    """The report: `missing` settings, or the three sections, each a list of rows."""
    values, unset = missing(connection)
    if unset:
        return {"missing": unset, "tickets": [], "untracked": [], "issues": []}
    login, jira = values["work.github_login"].lower(), values["work.jira_account"]
    owners, exempt = _names(values["work.owners"]), _names(values["work.exempt_repos"])
    clock = _moment(now) or datetime.now(UTC)
    since = clock - timedelta(days=WINDOW_DAYS)

    jira_rows = connection.execute(
        "SELECT url, title, status, updated_at, reason, assignee, state FROM shadow "
        "WHERE tracker = 'jira' ORDER BY updated_at DESC, id DESC").fetchall()
    known = {key for key in (_ticket_key(row["url"] or "") for row in jira_rows) if key}
    pulls = connection.execute(
        "SELECT url, repo, number, title, state, author, merged_at, branch, linked_issues FROM shadow "
        "WHERE tracker = 'github' AND kind = 'pull' AND (state IN ('open', 'merged') OR merged_at IS NOT NULL) "
        "ORDER BY coalesce(merged_at, updated_at, last_seen) DESC, id DESC").fetchall()
    # Each pull request's named keys and linked urls, read once for every ticket.
    named = [(pull, _keys(pull), {_canonical(u) for u in _linked(pull["linked_issues"])}) for pull in pulls]

    tickets = []
    for row in jira_rows:
        if row["state"] != "open" or (row["reason"] != "assigned" and row["assignee"] != jira):
            continue
        key = _ticket_key(row["url"] or "")
        url = _canonical(row["url"] or "")
        prs = [_pull(pull) for pull, keys, urls in named if (key and key in keys) or url in urls]
        tickets.append({"key": key, "title": row["title"] or "", "status": row["status"] or "",
                        "updated": row["updated_at"] or "", "url": _link(row["url"]), "pulls": prs})

    untracked = []
    for row, keys, urls in named:
        owner, name = _owner_repo(row["repo"])
        if (row["author"] or "").lower() != login or owner not in owners or name in exempt:
            continue
        if urls or keys & known:
            continue
        if row["state"] != "open":
            merged = _moment(row["merged_at"])
            # A merge time that does not read is shown, not hidden: it may sit inside the window.
            if merged is not None and merged < since:
                continue
        untracked.append(_pull(row))

    issues = []
    for row in connection.execute(
            "SELECT url, repo, number, title, reason, updated_at FROM shadow WHERE tracker = 'github' "
            "AND kind = 'issue' AND state = 'open' AND reason IN ('assigned', 'filed') "
            "ORDER BY updated_at DESC, id DESC").fetchall():
        if _owner_repo(row["repo"])[0] in owners:
            issues.append({"repo": row["repo"], "number": row["number"], "title": row["title"] or "",
                           "reason": row["reason"], "updated": row["updated_at"] or "", "url": _link(row["url"])})

    return {"missing": [], "tickets": tickets, "untracked": untracked, "issues": issues}
