"""What `publish` queues: briefs, pieces, rows and the channel settings (pack sd:11310)."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sd_lib import import_sd_db
from sd_research_publish_base import (
    DASHBOARD_DIR,
    automatic_render,
    project_label,
    publish_refusal,
    register_root,
    repo_home,
    repo_key,
)
from sd_research_publish_requests import NOT_WRITTEN, TEAM_REFUSED, enqueue
from sd_research_publish_targets import existing_database, ignore_dashboard

_spec = importlib.util.spec_from_file_location("sd_plugins_shared_area_type",
                                               Path(__file__).resolve().parents[2] / "shared" / "area_type.py")
area_type = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(area_type)


def brief_docs(
    connection: Any, items: set[int] | None = None
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Each repository's DOCS entries for the routine briefs their items
    designate, and what was wrong (sd:5102).

    A brief is a row (`sd_db.routine_briefs`), so its item's `fields.publish`
    holds the designation, with the `notion` and `drive` keys a
    research.conf.py entry takes. The entry carries the row's text as
    `content` and its item; `mirror_request` names the item as the source.

    Nothing here pins a copy: `enqueue` carries the URL drain step 6 left
    on the receipt, and only into the container it went to (`delivered_url`).
    Fields that are not an object, or a `publish` that is not one, are
    reported and not queued.
    """
    docs: dict[str, list[dict[str, Any]]] = {}
    problems: list[str] = []
    rows = connection.execute(
        "SELECT id, repo, title, body, fields FROM item "
        "WHERE source = 'brief' AND kind = 'report' ORDER BY id")
    for row in rows:
        if items is not None and row["id"] not in items:
            continue
        try:
            fields = json.loads(row["fields"] or "{}")
        except ValueError:
            fields = None
        designation = fields.get("publish") if isinstance(fields, dict) else None
        if designation is None and isinstance(fields, dict):
            continue
        if not isinstance(designation, dict) or not row["repo"]:
            problems.append("mirror: sd:%s: its fields.publish is not an object on "
                            "a brief with a repository; not queued" % row["id"])
            continue
        try:
            text = json.loads(row["body"] or "{}").get("text")
        except (ValueError, AttributeError):
            text = None
        if not isinstance(text, str):
            problems.append("mirror: sd:%s: the brief stores no text; not queued"
                            % row["id"])
            continue
        entry: dict[str, Any] = {"out": row["title"], "title": row["title"],
                                 "item": row["id"], "content": text}
        entry.update({destination: dict(designation[destination]) for destination in ("notion", "drive")
                      if isinstance(designation.get(destination), dict)})
        docs.setdefault(row["repo"], []).append(entry)
    return docs, problems


def enqueue_briefs(connection: Any, items: set[int] | None = None) -> list[str]:
    """Queue every designated routine brief (`brief_docs`) through `enqueue`,
    with its repository's channels setting.

    The same request, fingerprint and receipt as a document's, so an
    unchanged brief is not queued again. A setting that cannot be read holds
    that repository's briefs, as it holds a render's queue.
    """
    return enqueue_rows(connection, *brief_docs(connection, items), "brief")


#: A writing piece's Drive folder by its stage, the same two in each account
#: (pack sd:7243, note #40909). A stage not here mirrors nothing.
PIECE_FOLDERS = {"review": "Writing/Drafts", "ready": "Writing/Drafts", "published": "Writing/Published"}


def piece_accounts(connection: Any) -> Callable[[str], tuple[str, str]]:
    """A function from a piece's repo to its Drive account, `(address, "")`,
    or `("", why not)` (pack sd:7243).

    The realm is the dashboard's `places.realm_of`, the rule the Writing page
    and Tasks use; the address is `realm_sweep.account` of the realm's type,
    `work` or `personal`, which its plugin declares (`area_type`, sd:16133).
    All are read once, here. A realm list that did not read whole, unset, a
    type that is not known, or a setting that did not read is unknown: the
    piece is held, never sent to the personal Drive by default.
    """
    import importlib  # noqa: PLC0415
    import sd_lib  # noqa: PLC0415

    # The core dashboard beside the sd_lib this process loaded: the research plugin ships none (sd:15111).
    dashboard = str(sd_lib.BIN_ROOT.parent / "dashboard")
    if dashboard not in sys.path:
        sys.path.insert(0, dashboard)
    # By name, as `sd_controls` loads the dashboard: it is not on bin/'s lint path.
    places = importlib.import_module("sd_dashboard.places")
    sweep = importlib.import_module("sd_dashboard.realm_sweep")
    import_sd_db()
    from sd_db import writes  # noqa: PLC0415 - the checkout's `lib/`

    # Before the realm list: it takes each loaded plugin's own repositories.
    try:
        known, untyped = area_type.types(), ""
    except ValueError as problem:
        known, untyped = {}, str(problem)
    found = places.realms(connection)
    # Only a list read whole picks an account: a skipped line may be the one
    # that defines a work area, and `realm_of` would send its repos to personal
    # (lead review). No list set is unknown too: which realm is work is the
    # operator's to say.
    rules = found["list"] if found["state"] == "read" else None
    unread = "" if rules is not None else "no realm list is set (dashboard.realms)" \
        if found["state"] == "missing" else "the realm list read in part (%s)" % (
            "; ".join(found["problems"])) if found["state"] == "partial" \
        else "the realm list did not read (%s)" % ("; ".join(found["problems"]) or found["state"])
    try:
        rows = writes.read_settings(connection, [sweep.ACCOUNT.format(realm=realm)
                                                 for realm in ("work", "personal")])
    except Exception as problem:  # unknown, never unset
        rows, unread = {}, unread or "the account settings did not read: %s" % (problem or type(problem).__name__)

    def account(repo: str) -> tuple[str, str]:
        realm = places.realm_of(repo, "idea", rules)
        if realm is None or unread or untyped:
            return "", unread or untyped or "its realm is unknown"
        try:
            return sweep.account(area_type.type_of(realm, known, rules), rows)
        except ValueError as problem:
            return "", str(problem)

    return account


def piece_docs(
    connection: Any, items: set[int] | None = None
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Each repository's DOCS entries for the files of its writing pieces at
    review or later, and what was wrong (pack sd:7243).

    No one designates a piece (note #40909): one that is not parked, at a
    stage `PIECE_FOLDERS` names, mirrors each file `writing.MIRRORED` names
    that is there, to that stage's Drive folder, in the account its realm
    picks (`piece_accounts`). An entry carries the file's text as `content`,
    so it takes the brief's route through `mirror_request`, and
    `sd:<item>/<file>` as its `source`, which tells drain step 5 that no
    research.conf.py records the copy. `moves` lets `enqueue` carry the
    file id from Drafts to Published, so the drain moves the copy.
    """
    import_sd_db()  # the caller holds a connection, so this is the one it has
    from sd_db import writing  # noqa: PLC0415 - the checkout's `lib/`

    docs: dict[str, list[dict[str, Any]]] = {}
    problems: list[str] = []
    rows = [row for row in connection.execute(
        "SELECT * FROM item WHERE kind = 'idea' AND piece IS NOT NULL "
        "AND repo IS NOT NULL ORDER BY id")
            if (items is None or row["id"] in items) and row["stage"] in PIECE_FOLDERS
            and not writing.piece_parked(row)]
    if not rows:  # no realm or account read for nothing to queue
        return docs, problems
    from sd_db import paths  # noqa: PLC0415 - the checkout's `lib/`

    account = piece_accounts(connection)
    for row in rows:
        address, why = account(row["repo"])
        if not address:
            problems.append("mirror: sd:%s: no Drive account: %s; not queued" % (row["id"], why))
            continue
        try:
            texts, unread = writing.mirror_texts(row)
        except Exception as problem:  # a piece not read is named, never empty
            problems.append("mirror: sd:%s: %s; not queued" % (row["id"], problem or type(problem).__name__))
            continue
        problems += ["mirror: sd:%s: %s; not queued" % (row["id"], why) for why in unread]
        # The queue file's key, as `enqueue` names it, bounds the name with it (pack sd:7565).
        key = repo_key(paths.expand(row["repo"]))
        for part, (name, text) in texts.items():
            docs.setdefault(row["repo"], []).append({
                "out": writing.piece_out(row["piece"], part, key=key), "title": "%s · %s" % (row["title"], part),
                "item": row["id"], "content": text, "source": "sd:%s/%s" % (row["id"], name),
                "moves": True, "drive": {"folder": PIECE_FOLDERS[row["stage"]], "account": address}})
    return docs, problems


def enqueue_pieces(connection: Any, items: set[int] | None = None) -> list[str]:
    """Queue the files of every writing piece at review or later (`piece_docs`), as
    `enqueue_briefs` queues briefs: only a file whose text changed is queued
    again (pack sd:7243)."""
    return enqueue_rows(connection, *piece_docs(connection, items), "piece")


def enqueue_rows(connection: Any, docs: dict[str, list[dict[str, Any]]], reports: list[str],
                 what: str) -> list[str]:
    """Queue each repository's `docs` through `enqueue` with its channels
    setting; a setting that cannot be read holds that repository's `what`s."""
    import_sd_db()  # the caller holds a connection, so this is the one it has
    from sd_db import channels, paths, repos  # noqa: PLC0415 - the checkout's `lib/`

    for repo, entries in docs.items():
        try:
            setting = channels.outbound(repos.repo_channels(connection, repo))
        except Exception as problem:  # unknown is not "no setting": none queued
            reports.append("%s: %s: %s; no %s of it queued"
                           % (HELD, repo, problem or type(problem).__name__, what))
            continue
        try:
            reports += enqueue(paths.expand(repo), entries, setting)
        except Exception as problem:  # one repository's failure holds it, not the next (pack sd:7243 review)
            reports.append("%s: %s: %s; no %s of it queued"
                           % (HELD, repo, problem or type(problem).__name__, what))
    return reports


def read_channels(repo: Path) -> tuple[dict[str, dict[str, str]] | None, str]:
    """The repo's `channels` setting (sd:3462): `(setting, "")`, `(None, "")`
    for no setting, or `(None, cause)` when it cannot be read.

    No setting is a NULL value, no row, or a machine with no workflow
    database (no database file and no `hub.json`): each publishes as it did
    before the setting existed. Anything else is unknown, and unknown is not
    "no setting": a hub that does not answer, a build mismatch, a database
    older than the column, a stored value the validator refuses, and an
    unresolved restore, whose row may be older than the operator's last
    edit. Falling back to the defaults would publish into folders the
    operator moved away from.
    """
    connection, problem = existing_database()
    if connection is None:
        return None, problem
    try:
        from sd_db import channels, repos  # noqa: PLC0415 - the checkout's `lib/`
        # The inbound feed is not a publish channel (sd:3980).
        return channels.outbound(repos.repo_channels(connection, repo_home(repo))), ""
    except Exception as problem:  # refused or failed: the setting is unknown
        return None, str(problem) or type(problem).__name__
    finally:
        connection.close()


#: The first words of the line a render prints when it cannot read the
#: setting. `exit_status` reads them, so a render by hand exits 1.
HELD = "channels: held"


def exit_status(reports: list[str]) -> int:
    """1 for a render run by hand that was held, that refused a team page or
    that did not write a document's request, as when its diagram was not drawn,
    else 0.

    The git hook's render exits 0: the commit is made, and the hook reports
    a failed render as a stale dashboard, which this is not.
    """
    held = any(line.startswith(HELD) or TEAM_REFUSED in line or NOT_WRITTEN in line for line in reports)
    return 1 if held and automatic_render() is None else 0


def publish(repo: Path, project: str | None, docs: list[dict[str, Any]]) -> list[str]:
    """Every job, in the order the contract states them.

    Local copies first, outward queue last. The order is the contract's: the
    copies that cannot leak are written before the ones that can, so a run that
    stops halfway has published locally and disclosed nothing.

    The repo's `channels` setting is read once, here (sd:3462). A linked
    worktree publishes nothing, so it reads none. A setting that cannot be
    read holds the queue and the item records for this
    render: requests queued earlier stay, the legacy queue is not moved
    (the next render moves it), and the dashboard copy is written.
    """
    channels, unknown = (None, "") if publish_refusal(repo, "mirror") else read_channels(repo)
    if unknown:
        return [
            "%s: cannot read this repo's channels setting (%s); "
            "nothing queued, and requests queued earlier stay. Fix it, then render again"
            % (HELD, unknown),
            ignore_dashboard(repo),
            register_root(repo, project_label(repo, project), repo / DASHBOARD_DIR),
        ]
    reports = [ignore_dashboard(repo)]
    reports.append(register_root(
        repo, project_label(repo, project), repo / DASHBOARD_DIR))
    reports += enqueue(repo, docs, channels)
    return reports
