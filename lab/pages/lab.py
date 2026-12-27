"""Gen-AI lab, at /lab: each trace project of this machine's local Phoenix, with its newest span (pack sd:15772).

Phoenix files spans by `openinference.project.name`, so a project is one experiment source. The page reads Phoenix's own
REST API on the loopback address, `/v1/projects` and one span of each; the port is `GENAI_TRACES_UI_PORT`, 6016 unset, the
name the telemetry wrapper reads. The browser cannot read Phoenix itself (the dashboard's content policy), so the server
does. Nothing here writes."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from sd_dashboard.v2.pages import Api, Area, Page

TIMEOUT = 5
#: A Phoenix node id, as its API hands it out; anything else is no part of an address.
NODE = re.compile(r"[A-Za-z0-9=_-]{1,80}")


def _base() -> str:
    port = os.environ.get("GENAI_TRACES_UI_PORT", "6016")
    return f"http://127.0.0.1:{port if port.isdigit() else '6016'}"


def _get(path: str):
    with urllib.request.urlopen(_base() + path, timeout=TIMEOUT) as answer:  # noqa: S310 - the loopback address alone
        return json.load(answer)


def _newest(project: dict) -> dict:
    """One project's row: its newest span's name, start and status; a failed read says so on the row."""
    row = {"id": project["id"], "name": str(project.get("name") or ""), "span": "", "at": "", "status": "", "why": ""}
    try:
        answer = _get(f"/v1/projects/{project['id']}/spans?limit=1")
    except Exception as error:  # noqa: BLE001 - the row says its spans were not read; the others still list
        return {**row, "why": f"{type(error).__name__}: {error}"}
    spans = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(spans, list):  # the shape before the count: an answer in another shape is no "no span yet"
        return {**row, "why": "its answer holds no list of spans"}
    if spans and not isinstance(spans[0], dict):  # an entry that is no span was not read: only an empty list says none
        return {**row, "why": "its newest span is not an object"}
    if spans:
        row.update(span=str(spans[0].get("name") or ""), at=str(spans[0].get("start_time") or ""),
                   status=str(spans[0].get("status_code") or ""))
    return row


def _read(read):
    base = _base()
    down = {"read": read.now, "state": "down", "base": base, "rows": []}  # the core's read state, which the reader draws
    try:
        answer = _get("/v1/projects")
    except Exception as error:  # noqa: BLE001 - Phoenix down is the page's one state, not an error page
        return {**down, "reason": f"Phoenix did not answer at {base}: {type(error).__name__}: {error}. The telemetry wrapper's `start` runs it."}
    # The shape before the count: an answer with no list, or a list with no project in it, was not read. Neither is
    # "no project yet", which only a list that is there and empty says.
    listed = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(listed, list):
        return {**down, "reason": f"Phoenix answered at {base} without its list of projects: they were not read."}
    found = [p for p in listed if isinstance(p, dict) and NODE.fullmatch(str(p.get("id") or ""))]
    if listed and not found:
        return {**down, "reason": f"Phoenix listed {len(listed)} projects at {base} and none of them read: no row is a project with a node id."}
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(_newest, found))
    rows.sort(key=lambda row: row["at"], reverse=True)
    lost = len(listed) - len(found)
    return {"read": read.now, "state": "partial" if lost else "read", "base": base, "rows": rows,
            "reason": f"Not every project was read: {lost} of {len(listed)} entries did not read." if lost else ""}


SIGNALS = ("traces", "metrics", "logs")
#: A file's signal: the whole first word of its name, so `logstash.json` is no log (sd:15842).
SIGNAL = re.compile(rf"({'|'.join(SIGNALS)})(?![A-Za-z0-9])")
#: The days the chart shows; the totals count every file.
DAYS = 30
RAW = "~/.local/share/system/telemetry/raw"


def folder(path: str) -> dict:
    """What one folder of collected files holds, from names, sizes and times alone: no file is opened. A file's signal
    is the word its name starts with; its day is the local day it was last written."""
    out = {"path": path, "state": "read", "reason": "", "files": 0, "bytes": 0, "newest": "", "days": []}
    try:
        entries = [(entry.name, entry.stat()) for entry in os.scandir(path) if entry.is_file() and not entry.name.startswith(".")]
    except OSError as error:
        return {**out, "state": "unknown", "reason": f"{type(error).__name__}: {error.strerror or error}"}
    newest, days = 0.0, {}
    for name, stat in entries:
        found = SIGNAL.match(name)
        signal = found[1] if found else "other"
        day = time.strftime("%Y-%m-%d", time.localtime(stat.st_mtime))
        row = days.setdefault(day, {"day": day, "files": 0, **{s: 0 for s in (*SIGNALS, "other")}})
        row[signal] += stat.st_size
        row["files"] += 1
        out["files"] += 1
        out["bytes"] += stat.st_size
        newest = max(newest, stat.st_mtime)
    out["newest"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(newest)) if newest else ""
    out["days"] = [days[day] for day in sorted(days)[-DAYS:]]
    return out


def _collected(read):
    """The Collected view: the live folder and the archive, each folder's files by day and signal."""
    from sd_db import writes

    held = writes.read_settings(read.connection, ["lab.raw", "lab.archive"])
    live = folder(os.path.expanduser(str(held.get("lab.raw") or RAW)))
    kept = str(held.get("lab.archive") or "")
    archive = folder(kept) if kept else {"path": "", "state": "unset", "files": 0, "bytes": 0, "newest": "", "days": [],
                                               "reason": "The archive folder is not set: Settings, Plugins, Gen-AI lab, lab.archive."}
    return {"read": read.now, "signals": [*SIGNALS, "other"], "live": live, "archive": archive}


PAGE = Page(section="Gen-AI lab", routes=("/lab",), html="lab.html", item="sd:15772",
            api=(Api("/api/lab/projects", _read), Api("/api/lab/collected", _collected)), area=Area("brain-circuit"))
