"""Draft email (sd:3463): one click on a task saves a Gmail draft about it, written by claude. It never sends.

The core's `email_draft`, moved into the mail plugin (sd:15142).

The operator ruled on 2026-10-13 (a note on sd:3463): Claude drafts the text from the item's title and notes, and the
action saves it as a Gmail draft through the workspace tool. Tasks posts `/api/items/<id>/draft-email` with the item
revision it read; `request` checks the body before the server opens a writer, and `start` runs in four steps:

1. The item as it is now. Its revision must be the one the page read (`StaleItem`, a 409), so a second click from the
   same page, after the first one's note landed, drafts nothing. Its kind must be one of `KINDS`, and the Gmail account
   must be set: `EMAIL_FROM`, the account `local-notify` sends from and Notes reads (`notes_screen.workspace`), for a
   Personal, HOA or Home item, and one of any other area of type personal; an item of an area of type work, and any item
   a realm sweep filed (`<realm>-sweep:` ref), drafts in `google.accounts.<realm>.email` or is refused. So is one of an
   area whose type is not known (sd:16133).
2. `claude -p` writes the draft: the fixed `PROMPT` and the item's title, description and notes, all on stdin, never in
   argv or a shell line. It runs with no tools and no MCP servers, through `shared/claude_text.py`, so the mail plugin's
   budget covers it, and is bounded by `MODEL_TIMEOUT`. The reply must be a `Subject:` line, a blank line, a body and
   `RESULT: ok`; anything else saves nothing.
3. workspace-mcp's `draft_gmail_message` saves it, with no recipient, through `local-mail-intake`'s client. No other
   Gmail tool is called; `tests/test_mail_email_draft.py` fails a send. A call refused by the server saved nothing; a call with no
   answer may have saved a draft, and the note says so.
4. A comment note on the item names the subject, the draft id and a Gmail Drafts link, never the body. A failure in
   step 2 or 3 writes a note too, saying whether a draft exists. A note that cannot be written after a saved draft
   answers 503 naming the draft, so the operator knows it exists without its record.

`DRAFTING` holds one draft at a time, so two clicks that cross pass step 1 one after the other: the second then reads
the first one's note in the revision and is refused.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
import sqlite3
import threading
from pathlib import Path
from urllib.parse import quote

from sd_db import workflow
from sd_db.errors import SdDbError
from sd_db.progress import CANCELLABLE_TASK_KINDS
from sd_db.untrusted import wrap

import sd_mail_realm_sweep as realm_sweep
from sd_dashboard import notes_screen

_spec = importlib.util.spec_from_file_location("sd_plugins_shared_claude_text",
                                               Path(__file__).resolve().parents[2] / "shared" / "claude_text.py")
claude_text = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(claude_text)
area_type = realm_sweep.area_type

__all__ = ["KINDS", "MODEL_TIMEOUT", "GMAIL_TIMEOUT", "TOOL", "prompt", "reply", "request", "start"]

#: The kinds a task's email fits: `sd task` items, as Close's `progress.task_guard` admits them; Tasks' `CLOSES` too.
KINDS = CANCELLABLE_TASK_KINDS
MODEL_TIMEOUT = 120
GMAIL_TIMEOUT = 30
#: The one Gmail tool this action calls: a draft, never a send.
TOOL = "draft_gmail_message"
#: The item text the model sees, newest notes kept when it is longer.
TEXT_MAX = 12000
DRAFTING = threading.Lock()

PROMPT = ("Write a short plain-text email about the work item below, in the first person, from the person who owns "
          "it. Name no recipient and invent no fact, name, address or date the item does not state. Reply with "
          "exactly this and nothing else: one line `Subject: <subject>`, one blank line, the body, then one last line: "
          "`RESULT: ok`. When you cannot write it, that last line is `RESULT: failed, <why, in one short sentence>`.")
ARGUMENTS = ("-p", "--model", "sonnet", "--restricted", "--strict-mcp-config", "--tools", "", "--no-session-persistence")
NOTE = 'Draft email: saved Gmail draft "{subject}" (draft {draft}); it is not sent. Open it in Drafts: {link}'
FAILED = "Draft email failed: {why}"


def _text(body) -> str:
    """An item body is `{"text": ...}` JSON; an older one is plain text."""
    try:
        value = json.loads(body or "")
    except ValueError:
        return body or ""
    return value.get("text") or "" if isinstance(value, dict) else body or ""


def prompt(state: dict) -> str:
    """What the model reads on stdin: `PROMPT`, then the item. Status changes are left out; they say nothing to write."""
    row = state["item"]
    notes = [f"- {note['kind']} {note['timestamp']}: {note['body']}" for note in state["notes"]
             if note["kind"] != "status_change" and note["body"]]
    head = f"Item sd:{row['id']}\nTitle: {row['title']}\nStatus: {row['status']}\nDescription: {_text(row['body']) or '(none)'}\n"
    while notes and len(head) + sum(len(line) + 1 for line in notes) > TEXT_MAX:
        notes.pop(0)
    # sd:12599: an item's title and notes can hold mail, alert titles and review text: outside text, marked as data.
    return f"{PROMPT}\n\n---\n" + wrap("work item", f"{head}Notes, oldest first:\n" + ("\n".join(notes) or "(none)")) + "\n"


def reply(text: str) -> tuple[str, str]:
    """`(subject, body)` from the model's reply, or `ValueError` saying what was wrong with it."""
    lines = text.strip().splitlines()
    found = re.fullmatch(r"Subject:\s*(.+)", lines[0].strip()) if lines else None
    if not found or len(found[1]) > 200:
        raise ValueError("the reply did not start with a Subject line")
    body = "\n".join(lines[1:]).strip()
    if not body:
        raise ValueError("the reply had no body")
    return found[1].strip(), body


def _save(url: str, account: str, subject: str, body: str) -> str:
    """The draft id; `ConnectionError` when nothing was saved, `LookupError` when whether a draft exists is not known."""
    mi = notes_screen.mail_intake()
    client = mi.Mcp(url, timeout=GMAIL_TIMEOUT)
    try:
        try:
            client.connect()
        except Exception as error:  # noqa: BLE001 - no draft call was sent, whatever broke
            raise ConnectionError(f"workspace-mcp at {url}: {error}") from None
        try:
            said = client.call(TOOL, {"user_google_email": account, "subject": subject, "body": body})
        except mi.McpError as error:
            if str(error).startswith(f"{TOOL}: ") and "unparseable" not in str(error):
                raise ConnectionError(f"workspace-mcp refused the draft: {error}") from None
            raise LookupError(str(error)) from None
        except Exception as error:  # noqa: BLE001 - the call left; its answer did not come back
            raise LookupError(f"{error.__class__.__name__}: {error}") from None
    finally:
        notes_screen.close_session(url, client)
    found = re.search(r"Draft ID:\s*(\S+)", said)
    if not found:
        raise LookupError(f"workspace-mcp answered without a draft id: {said[:200]}")
    return found[1]


def _failed(connection, item: int, who: str, status: int, why: str):
    """`(status, {"error"})` with the failure recorded on the item, or named as unrecorded when the note fails."""
    body = FAILED.format(why=why)
    try:
        workflow.add_item_note(connection, item, kind="comment", who=who, body=body)
    except (SdDbError, sqlite3.Error) as problem:
        return status, {"error": f"{body} The failure was not recorded on the item: {problem}."}
    return status, {"error": body}


def start(connection, item: int, *, expected_revision: str, who: str):
    """Steps 1 to 4 above: the item's state with the note, and `draft`; or `(status, {"error"})` naming what is left."""
    with DRAFTING:
        state = workflow.item_state(connection, item)
        if state["revision"] != expected_revision:
            raise workflow.StaleItem(f"item {item} changed; reload it before applying this change")
        row = state["item"]
        if row["kind"] not in KINDS:
            raise workflow.WorkflowError(f"item {item} is a {row['kind']}; Draft email writes about a task or followup")
        url, account, why = notes_screen.workspace()
        realm, mine, none = _realm_account(connection, row)
        if realm is not None:
            if not mine:
                return 409, {"error": f"#{item} is a {realm} item, and Draft email saves it only in that realm's "
                                      f"account: {none}. Nothing was drafted."}
            account = mine
        elif not account:
            return 503, {"error": f"Draft email needs the Gmail account. {why}"}
        try:
            subject, body = reply(claude_text.run("mail", prompt(state), ARGUMENTS, MODEL_TIMEOUT))
        except (OSError, RuntimeError, ValueError) as error:
            return _failed(connection, item, who, 503, f"{error}. No Gmail draft was saved.")
        try:
            draft = _save(url, account, subject, body)
        except ConnectionError as error:
            return _failed(connection, item, who, 503, f"{error}. No Gmail draft was saved.")
        except LookupError as error:
            return _failed(connection, item, who, 504, f"workspace-mcp gave no clear answer ({error}), so whether a "
                                                       f'Gmail draft "{subject}" was saved is not known. Look in Gmail '
                                                       "Drafts before you press Draft email again.")
        link = f"https://mail.google.com/mail/?authuser={quote(account)}#drafts"
        note = NOTE.format(subject=subject, draft=draft, link=link)
        try:
            state = workflow.add_item_note(connection, item, kind="comment", who=who, body=note)
        except (SdDbError, sqlite3.Error) as problem:
            return 503, {"error": f'Gmail draft "{subject}" (draft {draft}) was saved, but the note was not recorded: '
                                  f"{problem}. Record it with: sd task note {item} {shlex.quote(note)}"}
        state["draft"] = {"subject": subject, "id": draft, "link": link}
        return state


#: The areas whose items draft in the notify account (`notes_screen.workspace`), as before the review of
#: build/sd-3311: Personal, HOA and the built-in Home area. Any other area's type picks the account (`area_type`).
NOTIFY_REALMS = ("personal", "hoa", "home")


def _realm_account(connection, row) -> tuple[str | None, str, str]:
    """`(None, "", "")` for an item that drafts in the notify account, else `(realm, address, why none)` (review of
    build/sd-3311, sd:11218). The realm is the item's own area, else its repository's (`places.realm_of`), as Tasks
    places it; a followup others owe is placed by its own area alone. An area of type work has the address
    `google.accounts.work.email` (`realm_sweep.account`), whatever its id; one whose type is not known has none, so a
    draft about it is refused before the model reads it: work correspondence must not land in the personal account."""
    from sd_db import writes

    from sd_dashboard.places import checkout, realm_of, realms

    swept = _swept_by(row)
    if swept:
        # Lane review of build/sd-3311: a sweep-filed item's thread is in the account that sweep read, whatever its
        # area says; Personal's notify account may be another address.
        key = realm_sweep.ACCOUNT.format(realm=swept)
        return (swept, *realm_sweep.account(swept, writes.read_settings(connection, [key])))
    realm, rules = workflow.item_area(row), None
    if not realm and _others_owe(row):
        # Round 3: a followup others owe is correspondence, and a repository no realm glob matches reads Personal
        # (`places.realm_of`), so an inferred realm could still put a work one in the personal account.
        return "followup others owe", "", "it has no area of its own; set Area on its page"
    if not realm:
        found = realms(connection)
        rules = found["list"] if found["state"] in ("read", "partial") else None
        realm = realm_of(row["repo"], row["kind"], rules, checkout(connection)[0])
    placed = realm == "personal" and rules is not None and row["repo"]  # Personal by no line, not by its own word
    if realm in NOTIFY_REALMS and not placed:
        return None, "", ""
    if realm is None:
        return "unplaced", "", "its realm is not known, as the dashboard.realms row did not read"
    try:
        kind = area_type.type_of(realm, area_type.types(), rules)
    except ValueError as why:
        return realm, "", str(why)
    if kind != "work":
        return None, "", ""
    key = realm_sweep.ACCOUNT.format(realm=kind)
    return (realm, *realm_sweep.account(kind, writes.read_settings(connection, [key])))


def _swept_by(row) -> str | None:
    """The realm sweep that filed the item, by its ref's source part exactly (`<realm>-sweep:...`), or None."""
    ref = row["external_id"] if row["source"] == "task-ref" and isinstance(row["external_id"], str) else ""
    source = ref.split(":", 1)[0]
    return next((realm for realm in realm_sweep.REALMS if source == f"{realm}-sweep"), None)


def _others_owe(row) -> bool:
    from sd_dashboard.tasks_screen import owed_by

    return owed_by(row) is not None


def request(number: int, values: dict, revision: str):
    """The POST's checks, before the server opens a writer; the write as `action_route` returns one."""
    if values:
        raise ValueError("Draft email takes only the item revision.")
    return lambda connection: start(connection, number, expected_revision=revision, who="dashboard")
