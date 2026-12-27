"""The team plugin's one forge read (sd:15871): searches under the operator's own forge login, kept in memory alone.

The query asks for no login, so none can reach a page, a log or the database: whose a pull request is comes from the
search that found it. A search that failed, that the forge cut short, or whose answer lacks a field raises `Unread`:
the caller says "not read", never "nothing waits". The answer stays ten minutes in this process and never on disk; `read_at` says how old it is."""

from __future__ import annotations

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

KEEP_SECONDS = 600
TIMEOUT = 30
PAGE = 100
#: The forge gives at most this many results of one search: more is a cut read.
MOST = 1000
QUERY = """query($q: String!, $n: Int!, $after: String) { search(query: $q, type: ISSUE, first: $n, after: $after) {
  issueCount pageInfo { hasNextPage endCursor } nodes { ... on PullRequest { url number title
    repository { nameWithOwner } reviewDecision mergeable mergeStateStatus isDraft createdAt mergedAt
    reviews(first: 1) { totalCount } commits(last: 1) { nodes { commit { statusCheckRollup { state } } } } } } } }"""
#: One entry per feature, `(searches, at, rows, moment)`: another set of searches drops what the last one held, so a person who
#: left the roster is gone from memory at the next read.
_KEPT: dict[str, tuple] = {}


class Unread(Exception):
    """A search with no whole answer, and why in one line."""


def _page(search: str, after: str | None, count: int) -> dict:
    argv = ["gh", "api", "graphql", "-f", f"query={QUERY}", "-f", f"q={search}", "-F", f"n={count}"]
    try:
        done = subprocess.run([*argv, *(["-f", f"after={after}"] if after else [])], stdin=subprocess.DEVNULL,  # noqa: S603
                              capture_output=True, text=True, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unread(f"gh gave no answer: {type(error).__name__}") from None
    if done.returncode:
        raise Unread(((done.stderr.strip() or "gh gave no reason").splitlines()[-1])[:200])
    try:
        answer = json.loads(done.stdout)
        found = answer["data"]["search"]
        whole = (not answer.get("errors") and type(found["issueCount"]) is int and isinstance(found["nodes"], list)
                 and type(found["pageInfo"]["hasNextPage"]) is bool)
    except (ValueError, KeyError, TypeError, AttributeError):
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


def search(query: str, first: bool = False) -> list[dict]:
    """Every pull request `query` finds; with `first`, the first one alone."""
    rows, after = [], None
    while True:
        found = _page(query, after, 1 if first else PAGE)
        rows += [_pull(node) for node in found["nodes"]]
        if first:
            return rows[:1]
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


def read(feature: str, searches: dict) -> dict:
    """`{name: rows}` for `searches`, `{name: (query, first)}`; `Unread` when any one has no whole answer."""
    from sd_db import writes

    asked, held = tuple(sorted(searches.items())), _KEPT.get(feature)
    if held and held[0] == asked and time.monotonic() - held[1] < KEEP_SECONDS:
        return held[2]
    _KEPT.pop(feature, None)
    moment = writes.now()
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = dict(zip(searches, pool.map(lambda each: search(*each), searches.values())))
    _KEPT[feature] = (asked, time.monotonic(), rows, moment)
    return rows


def read_at(feature: str) -> str:
    """The moment the kept answer was asked for, "" for none."""
    held = _KEPT.get(feature)
    return held[3] if held and time.monotonic() - held[1] < KEEP_SECONDS else ""
