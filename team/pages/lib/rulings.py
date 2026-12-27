"""The decision log (sd:15872): the rulings of the team's areas, one Notion page per project, each with its question.

A ruling is what Decide lists, a `decision` note, and Decide's 7 days do not bound it: the database keeps each note, so the
log is a read and holds no copy of its own. A project is a repository's folder name; two of one name share a page."""

from __future__ import annotations

import json
import re

from . import optin
from .messages import capped, day, line, page_entry

#: The newest rulings of one repository that a page holds, those the view lists, and the characters of one page.
MOST, ROWS, PAGE = 200, 300, 30000
_SQL = """WITH ranked AS (SELECT note.id, ROW_NUMBER() OVER (PARTITION BY item.repo ORDER BY note.timestamp DESC, note.id DESC) AS place
  FROM note JOIN item ON item.id = note.item WHERE note.kind = 'decision' AND note.item IN (SELECT value FROM json_each(?)))
SELECT note.id, note.item, note.timestamp, note.body, item.title, item.repo, ranked.place, asked.body AS question
  FROM ranked JOIN note ON note.id = ranked.id JOIN item ON item.id = note.item
  LEFT JOIN note AS asked ON note.body LIKE 'Ruling on note #%' AND asked.item = note.item AND asked.kind = 'question'
    AND asked.id = CAST(substr(note.body, 17, instr(note.body, ':') - 17) AS INTEGER)
  WHERE ranked.place <= ? ORDER BY note.timestamp DESC, note.id DESC"""
_COMMENT = re.compile(r'<outside-text source="Notion comment">\n(.*)\n</outside-text>', re.S)


def _asked(body: str | None) -> str:
    """The question a ruling answered, "" for none. Of a comment that came back it is the comment alone."""
    from sd_db.writes import parse

    question = parse(body)[0] if body else ""
    comment = _COMMENT.search(question)
    return f"Asked in a comment: {comment[1].strip().strip(chr(34))}" if comment else f"Asked: {question}" if question else ""


def log(connection, alone: bool) -> dict[str, dict]:
    """`{project: {rows, cut}}`, newest ruling first; `cut` says that older ones were left out."""
    from sd_dashboard.decisions import REVERSAL, RULING

    owns = optin.placed(connection)
    items = [row["id"] for row in connection.execute("SELECT * FROM item WHERE id IN (SELECT item FROM note WHERE kind='decision')")
             if alone or owns(item=row)]
    notes = connection.execute(_SQL, (json.dumps(items), MOST + 1)).fetchall()
    reversed_ = {int(found[1]) for found in (REVERSAL.match(note["body"]) for note in notes) if found}
    found: dict[str, dict] = {}
    for note in notes:
        name = re.sub(r"[^a-z0-9._-]+", "-", (note["repo"] or "").rstrip("/").rsplit("/", 1)[-1].lower()).strip("-.") or "no-project"
        project = found.setdefault(name, {"rows": [], "cut": False})
        if note["place"] > MOST:
            project["cut"] = True
        elif not REVERSAL.match(note["body"]):
            ruled = RULING.match(note["body"])
            project["rows"].append({"item": note["item"], "title": note["title"], "at": note["timestamp"], "asked": _asked(note["question"]),
                                    "ruling": ruled[2] if ruled else note["body"], "reversed": note["id"] in reversed_})
    return {name: project for name, project in found.items() if project["rows"]}


def _page(project: dict) -> str:
    rows = [f"- {day(row['at'])}, sd:{row['item']} {line(row['title'])}\n" + (f"  - {line(row['asked'], 600)}\n" if row["asked"] else "")
            + f"  - Ruled{', then reversed' if row['reversed'] else ''}: {line(row['ruling'], 1200)}" for row in project["rows"]]
    head = "Rulings of this project, the newest first. A comment on this page goes to the person who publishes it, as a question.\n"
    if project["cut"]:
        head += f"\nThe newest {len(rows)} rulings. Older ones are not on this page.\n"
    return capped(head, rows, PAGE)


def decisions(connection, now, people, slugs, alone) -> dict:
    projects = log(connection, alone)
    rows = sorted(((row["at"], name, row) for name, project in projects.items() for row in project["rows"]), key=lambda each: each[0], reverse=True)
    entries = [] if alone else [page_entry(connection, "decisions", name, _page(projects[name])) for name in sorted(projects)]
    return {"period": f"the newest {ROWS} of {len(rows)}" if len(rows) > ROWS else "", "entries": entries, "rows": [
        {"what": line(row["ruling"]), "url": f"/items/{row['item']}", "since": day(at),
         "why": f"{name}{', reversed' if row['reversed'] else ''}: {line(row['asked'].removeprefix('Asked: ') or row['title'])}"} for at, name, row in rows[:ROWS]]}
