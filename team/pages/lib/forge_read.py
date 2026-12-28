"""The team plugin's forge read (sd:15871): searches under the operator's own forge login, kept in memory alone.

The query of a list asks for no login, so none can reach a page, a log or the database: whose a pull request is comes from the
search that found it. A search that failed, that the forge cut short, or whose answer lacks a field raises `Unread`:
the caller says "not read", never "nothing waits". The answer stays ten minutes in this process and never on disk; `read_at` says how old it is."""

from __future__ import annotations

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

KEEP_SECONDS = 600
TIMEOUT = 30
#: The forge works out each pull request's merge state as it answers, and gives up with a 502 after 10 seconds: a page of
#: 100 failed, 50 took 6 seconds, 25 under 4 (sd:16135).
PAGE = 25
#: The forge gives at most this many results of one search: more is a cut read.
MOST = 1000
#: The most pull requests one suggestion read takes, and the paths of each.
PULLS, PATHS = 10, 10
QUERY = """query($q: String!, $n: Int!, $after: String) { search(query: $q, type: ISSUE, first: $n, after: $after) {
  issueCount pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { url number title
    repository { nameWithOwner } reviewDecision mergeable mergeStateStatus isDraft createdAt mergedAt
    reviews(first: 1) { totalCount } commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } } } }"""
#: The operator's merged pulls with who reviewed each (sd:15886). `reviewed` keeps the logins of persons alone, for the
#: caller to leave out the ones a thanks names: a login that is on no roster goes no further than that caller.
REVIEWERS = """query($q: String!, $n: Int!, $after: String) { search(query: $q, type: ISSUE, first: $n, after: $after) {
  issueCount pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { url number mergedAt author { login }
    repository { nameWithOwner } reviews(first: 100) { nodes { author { __typename login } } } } } } }"""
#: What a badge reads of a person's own pull request, and of one they reviewed (sd:15873). The second one names whom each
#: request asked: a login that is not the person's own ends in `_reviewed`, and no caller sees it.
_DEED = """query($q: String!, $n: Int!, $after: String%s) { search(query: $q, type: ISSUE, first: $n, after: $after) {
  issueCount pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { repository { nameWithOwner } %s } } } }"""
OWN = _DEED % ("", "title body additions deletions commits(last: 100) { totalCount nodes { commit { statusCheckRollup { state } } } }")
REVIEWED = _DEED % (", $who: String!", """reviews(first: 100, author: $who) { nodes { submittedAt } }
    timelineItems(last: 100, itemTypes: [REVIEW_REQUESTED_EVENT]) { nodes { ... on ReviewRequestedEvent {
      createdAt requestedReviewer { ... on User { login } } } } }""")
#: One entry per feature, `(searches, at, rows, moment)`: another set of searches drops what the last one held, so a person who
#: left the roster is gone from memory at the next read.
_KEPT: dict[str, tuple] = {}


class Unread(Exception):
    """A search with no whole answer, and why in one line."""


def _ask(*fields: str) -> dict:
    """The forge's answer to one query, its `data` an object and no error in it."""
    try:
        done = subprocess.run(["gh", "api", "graphql", *fields], stdin=subprocess.DEVNULL,  # noqa: S603
                              capture_output=True, text=True, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unread(f"gh gave no answer: {type(error).__name__}") from None
    if done.returncode:
        raise Unread(((done.stderr.strip() or "gh gave no reason").splitlines()[-1])[:200])
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or answer.get("errors") or not isinstance(answer.get("data"), dict):
        raise Unread("the forge's answer does not read")
    return answer["data"]


def _page(search: str, after: str | None, shape: str, size: int, who: str) -> dict:
    data = _ask("-f", f"query={shape}", "-f", f"q={search}", "-F", f"n={size}", *(["-f", f"after={after}"] if after else []), *(["-f", f"who={who}"] if who else []))
    try:
        found = data["search"]
        whole = (type(found["issueCount"]) is int and isinstance(found["nodes"], list)
                 and type(found["pageInfo"]["hasNextPage"]) is bool)
    except (KeyError, TypeError):
        whole = False
    if not whole:
        raise Unread("the forge's answer does not read")
    return found


def _pull(node) -> dict:
    from sd_db import pr_attention

    merged = node.get("mergedAt") if isinstance(node, dict) else 0
    if not (pr_attention._well_formed(node) and node["url"].startswith("https://")
            and (merged is None or isinstance(merged, str) and pr_attention._moment(merged))):
        raise Unread("the forge's answer lacks a field")
    return node


def search(query: str, shape: str = QUERY, make=_pull, size: int = PAGE, who: str = "") -> list[dict]:
    """Every pull request `query` finds, each as `make` reads its node."""
    rows, after = [], None
    while True:
        found = _page(query, after, shape, size, who)
        rows += [make(node) for node in found["nodes"]]
        if max(found["issueCount"], len(rows)) > MOST:
            raise Unread(f"the forge cut the answer short: {found['issueCount']} pull requests")
        after = found["pageInfo"].get("endCursor")
        if not found["pageInfo"]["hasNextPage"]:
            # Fewer rows than the count is a page that was lost, or a pull request that moved while the pages were read.
            if len(rows) < found["issueCount"]:
                raise Unread(f"the forge gave {len(rows)} of {found['issueCount']} pull requests")
            return rows
        if not found["nodes"] or not isinstance(after, str):
            raise Unread("the forge's answer has no next page where it names one")


def _kept(feature: str, asked: tuple, make):
    """`make()`, or its answer to the same question of less than ten minutes ago."""
    from sd_db import writes

    held = _KEPT.get(feature)
    if held and held[0] == asked and time.monotonic() - held[1] < KEEP_SECONDS:
        return held[2]
    _KEPT.pop(feature, None)
    moment = writes.now()
    found = make()
    _KEPT[feature] = (asked, time.monotonic(), found, moment)
    return found


def read(feature: str, searches: dict, shape: str = QUERY, make=_pull) -> dict:
    """`{name: rows}` for `searches`, `{name: query}`; `Unread` when any one has no whole answer."""
    def found():
        with ThreadPoolExecutor(max_workers=4) as pool:
            return dict(zip(searches, pool.map(lambda query: search(query, shape, make), searches.values())))

    return _kept(feature, tuple(sorted(searches.items())), found)


def _own(node) -> dict:
    try:
        states = [(each["commit"]["statusCheckRollup"] or {}).get("state") for each in node["commits"]["nodes"]]
        if not (all(isinstance(each, str) for each in (node["title"], node["body"], node["repository"]["nameWithOwner"]))
                and all(type(each) is int for each in (node["additions"], node["deletions"], node["commits"]["totalCount"]))
                and all(each is None or isinstance(each, str) for each in states)):
            raise TypeError("a field of another type")
    except (KeyError, TypeError, AttributeError):
        raise Unread("the forge's answer lacks a field") from None
    return node


def _reviewed(node, who: str) -> dict:
    """The moments `who` was asked for a review and gave one; every other person's request ends here."""
    from sd_db import pr_attention

    try:
        asked = [each["createdAt"] for each in node["timelineItems"]["nodes"] if ((each["requestedReviewer"] or {}).get("login") or "").lower() == who.lower()]
        given = [each["submittedAt"] for each in node["reviews"]["nodes"]]
        if not all(pr_attention._moment(each) for each in asked + given) or not isinstance(node["repository"]["nameWithOwner"], str):
            raise TypeError("a moment that does not read")
    except (KeyError, TypeError, AttributeError, ValueError):
        raise Unread("the forge's answer lacks a field") from None
    return {"repository": node["repository"], **{key: [datetime.fromisoformat(each) for each in some] for key, some in (("asked", asked), ("given", given))}}


def deeds(own: dict, reviewed: dict) -> tuple[dict, dict]:
    """`{login: pull requests}` of what each person merged, and of what they reviewed with the moments of it."""
    def make():
        me = ""
        if reviewed:
            try:
                me = _ask("-f", "query=query { viewer { login } }")["viewer"]["login"]
            except (KeyError, TypeError):
                raise Unread("the forge did not say who you are") from None

        def reviews(login):
            who = me if login == "@me" else login
            return search(reviewed[login], REVIEWED, lambda node: _reviewed(node, who), PAGE, who)

        with ThreadPoolExecutor(max_workers=4) as pool:
            return (dict(zip(own, pool.map(lambda login: search(own[login], OWN, _own), own))), dict(zip(reviewed, pool.map(reviews, reviewed))))

    return _kept("badges", (tuple(own.items()), tuple(reviewed.items())), make)


def knows(pulls: list[dict], logins: list[str]) -> dict[str, str]:
    """`{url: login}`: which of `logins` wrote the most commits on the paths each pull request changes, "" for none of
    them. The counts stay here: no view shows a figure about a person."""
    # shortcut: the first PULLS pull requests and PATHS paths of each, page through them when a suggestion misleads.
    pulls = pulls[:PULLS]
    return _kept("knows", (tuple(pull["url"] for pull in pulls), tuple(logins)), lambda: _knows(pulls, logins))


def _knows(pulls: list[dict], logins: list[str]) -> dict[str, str]:
    def text(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    def repository(at: int, inside: str) -> str:
        owner, _, title = pulls[at]["repository"]["nameWithOwner"].partition("/")
        return f"p{at}: repository(owner: {text(owner)}, name: {text(title)}) {{ {inside} }}"

    data = _ask("-f", "query=query { " + " ".join(
        [f"u{n}: user(login: {text(login)}) {{ id }}" for n, login in enumerate(logins)]
        + [repository(at, f"pullRequest(number: {pull['number']}) {{ files(first: {PATHS}) {{ nodes {{ path }} }} }}")
           for at, pull in enumerate(pulls)]) + " }")
    try:
        ids = [data[f"u{n}"]["id"] for n in range(len(logins))]
        paths = [[node["path"] for node in data[f"p{at}"]["pullRequest"]["files"]["nodes"]] for at in range(len(pulls))]
        if not all(isinstance(each, str) for each in [*ids, *(path for some in paths for path in some)]):
            raise TypeError("a path or an id is no text")
        if not any(paths):
            return {}
        data = _ask("-f", "query=query { " + " ".join(
            repository(at, "defaultBranchRef { target { ... on Commit { " + " ".join(
                f"u{n}_{each}: history(path: {text(path)}, author: {{id: {text(ids[n])}}}) {{ totalCount }}"
                for n in range(len(ids)) for each, path in enumerate(some)) + " } } }")
            for at, some in enumerate(paths) if some) + " }")
        found = {}
        for at, some in enumerate(paths):
            tip = data[f"p{at}"]["defaultBranchRef"]["target"] if some else {}
            counts = [sum(tip[f"u{n}_{each}"]["totalCount"] for each in range(len(some))) for n in range(len(ids))]
            found[pulls[at]["url"]] = logins[counts.index(max(counts))] if max(counts) else ""
        return found
    except (KeyError, TypeError):
        raise Unread("the forge's answer lacks a field") from None


def _reviewers(node) -> dict:
    """One merged pull and the logins of the persons who reviewed it, without its author and bots."""
    # shortcut: the first 100 reviews of a pull, page through them when a later reviewer has no line.
    try:
        authors = [each["author"] for each in node["reviews"]["nodes"] if each["author"]]  # a deleted account has none
        found = {each["login"].lower() for each in authors if each["__typename"] == "User"} - {node["author"]["login"].lower()}
        if not node["url"].startswith("https://") or type(node["number"]) is not int or not isinstance(node["repository"]["nameWithOwner"], str):
            raise TypeError("a field of another type")
        if datetime.fromisoformat(node["mergedAt"].replace("Z", "+00:00")).tzinfo is None:
            raise ValueError("a moment with no zone")
    except (KeyError, TypeError, AttributeError, ValueError):
        raise Unread("the forge's answer lacks a field") from None
    return {**{key: node[key] for key in ("url", "number", "mergedAt", "repository")}, "reviewers": found}


def reviewed(searches: dict) -> dict:
    return read("reviewed", searches, REVIEWERS, _reviewers)


def read_at(feature: str) -> str:
    """The moment the kept answer was asked for, "" for none."""
    held = _KEPT.get(feature)
    return held[3] if held and time.monotonic() - held[1] < KEEP_SECONDS else ""
