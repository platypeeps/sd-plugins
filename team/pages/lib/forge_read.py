"""The team plugin's forge read (sd:15871): searches under the operator's own forge login, kept in memory alone.

The query of a list asks for no login, so none can reach a page, a log or the database: whose a pull request is comes from the
search that found it. A search that failed, that the forge cut short, or whose answer lacks a field raises `Unread`:
the caller says "not read", never "nothing waits". The last answer stays in this process and never on disk. After ten minutes
it is old: a page shows it at once while one thread asks again, and a press or a job waits for the new one (sd:16136).
With no answer kept, as after each restart, the first caller asks and every other one waits for that answer (sd:16195)."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime

KEEP_SECONDS = 600
#: After a refresh that failed, a page starts no other for this long: it reads often, and the forge is asked once.
RETRY_SECONDS = 60
TIMEOUT = 30
#: The forge works out each pull request's merge state as it answers, and gives up with a 502 after 10 seconds: a page of
#: 100 failed, 50 took 6 seconds, 25 under 4 (sd:16135). A list without that state gave 100 in under 5
#: seconds, and what a badge reads of a person's own work gave 50 in 6 (sd:16195).
PAGE, OWN_PAGE, LIGHT = 25, 50, 100
#: The forge gives at most this many results of one search: more is a cut read.
MOST = 1000
#: What every list reads of a pull request, and what one feature reads besides: each field more costs the forge time.
QUERY = """query($q: String!, $n: Int!, $after: String) { search(query: $q, type: ISSUE, first: $n, after: $after) {
  issueCount pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { url number title
    repository { nameWithOwner } createdAt mergedAt %s } } } }"""
MORE = {"word": ("reviewDecision", "isDraft"),
        "wall": ("reviewDecision", "isDraft", "mergeable", "commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }")}
#: What stands for a field that was not asked, where the core's check of a pull request looks for every one.
UNASKED = {"reviewDecision": None, "isDraft": False, "mergeable": "", "mergeStateStatus": "", "reviews": {"totalCount": 0},
           "commits": {"nodes": [{"commit": {"statusCheckRollup": None}}]}}
#: The operator's merged pulls with who reviewed each (sd:15886). `reviewed` keeps the logins of persons alone, for the
#: caller to leave out the ones a thanks names: a login that is on no roster goes no further than that caller.
REVIEWERS = """query($q: String!, $n: Int!, $after: String) { search(query: $q, type: ISSUE, first: $n, after: $after) {
  issueCount pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { url number mergedAt author { login }
    repository { nameWithOwner } reviews(first: 100) { nodes { author { __typename login } } } } } } }"""
#: What a badge reads of a person's own pull request, and of one they reviewed (sd:15873). The second one names whom each
#: request asked: a login that is not the person's own ends in `_reviewed`, and no caller sees it.
_DEED = """query($q: String!, $n: Int!, $after: String%s) { search(query: $q, type: ISSUE, first: $n, after: $after) {
  issueCount pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { url repository { nameWithOwner } %s } } } }"""
OWN = _DEED % ("", "title body additions deletions commits(last: 100) { totalCount nodes { commit { statusCheckRollup { state } } } }")
REVIEWED = _DEED % (", $who: String!", """reviews(first: 100, author: $who) { nodes { submittedAt } }
    timelineItems(last: 100, itemTypes: [REVIEW_REQUESTED_EVENT]) { nodes { ... on ReviewRequestedEvent {
      createdAt requestedReviewer { ... on User { login } } } } }""")


@dataclass(eq=False)
class _Answer:
    """What the forge said to `asked`, and the refresh that is to replace it: its thread, or its failure and when.
    Until the first read ends `moment` is "", and the caller that asks holds `first`."""

    asked: tuple
    rows: object = None
    moment: str = ""
    at: float = 0.0
    first: threading.Lock = field(default_factory=threading.Lock)
    refresh: threading.Thread | None = None
    failure: Exception | None = None
    failed: float = 0.0


#: One answer per feature: another set of searches drops what the last one held, so a person who left the roster is gone
#: from memory at the next read.
_KEPT: dict[str, _Answer] = {}
_LOCK = threading.Lock()
#: Whether the caller takes an old answer, and `(moment, refreshing, failure, feature)` of each it was given. Unset, it takes none.
_READER: ContextVar[tuple[bool, list] | None] = ContextVar("reader", default=None)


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


def _pull(node, more: tuple) -> dict:
    """A list's node, with each field that was asked: `more` besides the ones of every list."""
    from sd_db import pr_attention

    asked = {each.split("(")[0] for each in more}
    whole = {**{key: value for key, value in UNASKED.items() if key not in asked}, **node} if isinstance(node, dict) else {}
    merged = whole.get("mergedAt", 0)
    if not (pr_attention._well_formed(whole) and node["url"].startswith("https://")
            and (merged is None or isinstance(merged, str) and pr_attention._moment(merged))):
        raise Unread("the forge's answer lacks a field")
    return node


def search(query: str, shape: str, make, size: int = PAGE, who: str = "") -> list[dict]:
    """Every pull request `query` finds, each as `make` reads its node, and once: one that moved may be on two pages."""
    rows, count, after = {}, 0, None
    while True:
        found = _page(query, after, shape, size, who)
        for node in found["nodes"]:
            row = make(node)
            if not isinstance(node.get("url"), str):
                raise Unread("the forge's answer lacks a field")
            rows[node["url"]] = row
        count += len(found["nodes"])  # with the repeats, so pages that repeat without end stop here
        if max(found["issueCount"], count) > MOST:
            raise Unread(f"the forge cut the answer short: {found['issueCount']} pull requests")
        after = found["pageInfo"].get("endCursor")
        if not found["pageInfo"]["hasNextPage"]:
            # Fewer rows than the count is a page that was lost, or a pull request that moved while the pages were read.
            if len(rows) < found["issueCount"]:
                raise Unread(f"the forge gave {len(rows)} of {found['issueCount']} pull requests")
            return list(rows.values())
        if not found["nodes"] or not isinstance(after, str):
            raise Unread("the forge's answer has no next page where it names one")


def _answer(asked: tuple, make) -> _Answer:
    from sd_db import writes

    moment = writes.now()
    return _Answer(asked, make(), moment, time.monotonic())


def _refresh(feature: str, held: _Answer, make) -> None:
    """Ask again for an old answer. One that was dropped meanwhile, or replaced, stays so."""
    try:
        new = _answer(held.asked, make)
    except Exception as error:  # noqa: BLE001 - the page shows it with the old answer, and a press or a job raises it
        held.failure, held.failed = error, time.monotonic()
        return
    with _LOCK:
        if _KEPT.get(feature) is held:
            _KEPT[feature] = new


def _renewed(feature: str, held: _Answer, make, last: bool) -> tuple[_Answer, bool]:
    """The answer in place of an old one, and whether a refresh of it runs. A caller that takes the last answer gets it at
    once when its call starts the refresh. Any other call waits for the refresh that runs, so the page's second read has the new one."""
    with _LOCK:
        now = _KEPT.get(feature)
        if now is held and not (held.refresh and held.refresh.is_alive()) \
                and not (last and held.failure and time.monotonic() - held.failed < RETRY_SECONDS):
            held.failure = None
            thread = threading.Thread(target=_refresh, args=(feature, held, make), name=f"team forge {feature}", daemon=True)
            thread.start()
            held.refresh = thread
            if last:
                return held, True
    if held.refresh:
        held.refresh.join()
    now = _KEPT.get(feature)
    if now and now is not held and now.asked == held.asked and now.moment:
        return now, False
    if not last:
        raise held.failure or Unread("the question changed while the forge was asked")
    return held, False


def _begin(feature: str, held: _Answer, make) -> None:
    """Fill `held` in place, so one that was dropped meanwhile serves its own callers and does not come back. The first
    caller asks, and the others wait here. A failure is each one's who waited; the next call asks again."""
    with held.first:
        if held.failure:
            raise held.failure
        if held.moment:
            return
        try:
            new = _answer(held.asked, make)
        except Exception as error:
            held.failure = error
            with _LOCK:
                if _KEPT.get(feature) is held:
                    del _KEPT[feature]
            raise
        held.rows, held.at, held.moment = new.rows, new.at, new.moment  # the moment last: it says that the rest is there


def _kept(feature: str, asked: tuple, make):
    """`make()`, or its kept answer to the same question."""
    last, given = _READER.get() or (False, [])
    refreshing = False
    with _LOCK:
        held = _KEPT.get(feature)
        if not held or held.asked != asked:
            held = _KEPT[feature] = _Answer(asked)
    if not held.moment:
        _begin(feature, held, make)
    elif time.monotonic() - held.at >= KEEP_SECONDS:
        held, refreshing = _renewed(feature, held, make, last)
    given.append((held.moment, refreshing, held.failure, feature))
    return held.rows


@contextmanager
def answers(last: bool):
    """The reads inside take the last answer, however old, when `last` is true. Yields what each one was given, for `said`."""
    given: list[tuple[str, bool, Exception | None, str]] = []
    token = _READER.set((last, given))
    try:
        yield given
    finally:
        _READER.reset(token)


def said(given: list) -> dict:
    """The oldest answer's moment as `read`, "" for none; whether a refresh runs; and why one failed, as `unread`, with
    who gave no answer and the moment of the one that stands."""
    at, _, failure, feature = next((each for each in given if each[2]), ("", False, None, ""))
    return {"read": min((each[0] for each in given), default=""), "refreshing": any(each[1] for each in given),
            "unread": "" if failure is None else str(failure) if isinstance(failure, Unread) else type(failure).__name__,
            "who": "Jira" if feature == "quest" else "The forge", "at": at}


def read(feature: str, searches: dict) -> dict:
    """The lists of `feature`, with the fields it reads."""
    more = MORE.get(feature, ())
    return _read(feature, searches, QUERY % " ".join(more), lambda node: _pull(node, more), PAGE if "mergeable" in more else LIGHT)


def _read(feature: str, searches: dict, shape: str, make, size: int = PAGE) -> dict:
    """`{name: rows}` for `searches`, `{name: query}`; `Unread` when any one has no whole answer. With no search the forge is
    not asked, and the last answer is dropped: the last person of it may have left the roster."""
    if not searches:
        _KEPT.pop(feature, None)
        return {}

    def found():
        with ThreadPoolExecutor(max_workers=4) as pool:
            return dict(zip(searches, pool.map(lambda query: search(query, shape, make, size), searches.values())))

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
            return (dict(zip(own, pool.map(lambda login: search(own[login], OWN, _own, OWN_PAGE), own))), dict(zip(reviewed, pool.map(reviews, reviewed))))

    return _kept("badges", (tuple(own.items()), tuple(reviewed.items())), make)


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
    return _read("reviewed", searches, REVIEWERS, _reviewers)
