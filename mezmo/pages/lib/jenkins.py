"""Mezmo's Jenkins view (sd:16130): the newest build of each open pull request of the operator's, and its failing lines.

Jenkins answers only through StrongDM, and the machine that serves the dashboard is normally logged out of it. So `run`,
which `bin/sd-mezmo jenkins` calls on the work machine, writes one database row per pull request, and `document` reads
those rows alone. The Jenkins client is the operator's own `jenkins.sh`, whose path the command line names:
`jenkins.sh wait <owner/repo#N> --timeout 0` prints `job: <address>`, then `build N: RESULT` and the failing lines.

A pull request is the operator's as the core's Pull requests page has it (`today_github._mine`), under an owner in
`mezmo.owners`. A run holds no database session while it calls Jenkins, and writes all its rows in one transaction.

| What fails | What the rows then say | What puts it right |
| --- | --- | --- |
| Jenkins is not reached: no `job:` line | each keeps its result and its time, with the reason; no other call is made | the next run |
| the same, as StrongDM is not connected (`DOWN`) | as above, and the page says for how long; exit 0 until `GRACE` | the operator's login, then the next run |
| one answer is no build state, or takes too long | that row keeps its result and its time, with the reason | the next run |
| the run is out of time | a row not reached keeps its result, with the reason | the next run, which reads it first |
| the run is stopped, or its write fails | as they were: nothing is written in part | the next run |
| the hub runs another `sd_db` build | as they were: a note, and exit 0 unless a read failed, which exits as it does without this | the next run, once this machine follows the hub |
| no run at all for `OLD` | a passed build no longer reads as passed, and the page says why | the job |
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
from contextlib import closing, suppress
from datetime import datetime, time as clock, timedelta

from sd_dashboard import issue_filing
from sd_dashboard.active_sessions import elapsed
from sd_db import writes
from sd_db.database import transaction
from sd_db.plugin_state import drop_plugin_rows, plugin_rows
from sd_db.remote import BuildMismatch

#: Each key ends in `:`, as `drop_plugin_rows` takes the start of a key: `…#1` alone would take `…#12` too.
ROWS, RUN = "jenkins:", "jenkins-run"
#: `jenkins.sh` bounds its own requests at 80 s in all; the job runs every 10 minutes.
CALL_SECONDS, RUN_SECONDS = 90, 480
LINES, CHARS = 10, 300
OLD = timedelta(minutes=30)
#: What `jenkins.sh` says of a StrongDM logout, and the working hours one may last before a run exits 1, which opens an alert (sd:16407).
DOWN = re.compile(r"jenkins\.sh: \S+ does not answer, and sdm status lists no answering port for it; is the SDM client connected\?")
GRACE = timedelta(hours=4)
BLANK = {"state": "", "build": None, "result": "", "lines": [], "job": "", "read": "", "tried": "", "problem": ""}
NO_OWNERS = "mezmo.owners is not set, so no pull request was read"


def clean(text: str) -> str:
    """One line of untrusted console text, redacted by the core's own rules, then cut. The colour codes go first, as one
    against a token hides it from the rule; the cut comes last, as a token cut short matches no rule."""
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = "".join(letter for letter in " ".join(text.split()) if letter.isprintable())
    if not text:
        return ""  # the core blocks an empty text
    found = issue_filing.sanitize("line", text, {})
    return (issue_filing.REMOVED if found["blocked"] else found["body"])[:CHARS]


def read(command: str, spec: str, seconds: float) -> tuple[dict, bool]:
    """What Jenkins says of one pull request, and whether Jenkins was reached. An answer that is no build state is a `problem`."""
    try:
        process = subprocess.Popen([command, "wait", spec, "--timeout", "0"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, encoding="utf-8", errors="replace", start_new_session=True)
    except OSError as error:
        return {"problem": f"the Jenkins command did not start: {error.strerror}"}, False
    try:
        out, err = process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        with suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)  # its own group, and not waited for yet, so the id is still its own
        with suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=5)
        return {"problem": f"no answer in {seconds:.0f} s"}, True
    lines, said = out.splitlines(), err.strip()
    problem = {"problem": clean(said) or f"the Jenkins command named no build and gave no reason (exit {process.returncode})"}
    if not lines or not lines[0].startswith("job: "):
        return problem, False
    found = {**BLANK, "job": lines[0].removeprefix("job: ")}
    build = re.fullmatch(r"build ([0-9]{1,9}): ([A-Z_]{1,40})", lines[1]) if len(lines) > 1 else None
    if build and process.returncode == int(build[2] != "SUCCESS"):
        failing = [] if build[2] == "SUCCESS" else [line for line in map(clean, lines[2:]) if line][:LINES]
        return {**found, "state": "done", "build": int(build[1]), "result": build[2], "lines": failing}, True
    waits = re.fullmatch(rf".*: timed out after 0 minutes waiting for {re.escape(spec)}: (?:build ([0-9]{{1,9}}) is still running|no build yet)",
                         said.splitlines()[-1] if said else "")
    if not waits or build or process.returncode != 1:
        return problem, True
    return {**found, "state": "running" if waits[1] else "none", "build": int(waits[1]) if waits[1] else None}, True


def _pulls(connection) -> dict[str, dict] | None:
    """The operator's open pull requests under `mezmo.owners`, by `owner/repo#N`; None while that setting is unset."""
    owners = {name.strip().casefold() for name in (writes.read_settings(connection, ["mezmo.owners"]).get("mezmo.owners") or "").split(",")} - {""}
    if not owners:
        return None
    rows = connection.execute("SELECT repo, number FROM shadow WHERE tracker = 'github' AND kind = 'pull' AND state = 'open' AND number > 0 "
                              "AND CASE WHEN filed IS NULL THEN reason = 'filed' ELSE filed = 1 END")
    return {f"{row['repo']}#{row['number']}": {"repo": row["repo"], "number": row["number"]} for row in rows
            if re.fullmatch(r"[\w.-]+/[\w.-]+", row["repo"] or "", re.ASCII) and row["repo"].split("/")[0].casefold() in owners}


def _held(connection) -> dict[str, dict]:
    start = len(f"mezmo:{ROWS}")
    return {row["key"][start:-1]: {**BLANK, **json.loads(row["body"])} for row in plugin_rows(connection, "mezmo", ROWS)}


def _last(connection) -> dict:
    ran = plugin_rows(connection, "mezmo", RUN)
    return json.loads(ran[-1]["body"]) if ran else {"reason": ""}


def _worked(since: datetime, until: datetime) -> timedelta:
    """The part of that time from Monday to Friday, 09:00 to 17:00 in this machine's zone."""
    first, last = since.astimezone().date(), until.astimezone().date()
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    spans = [min(until, datetime.combine(day, clock(17)).astimezone()) - max(since, datetime.combine(day, clock(9)).astimezone())
             for day in days if day.weekday() < 5]
    return sum((max(span, timedelta()) for span in spans), timedelta())


def run(opened, command: str, say) -> int:
    """One pass over the open pull requests, the one tried longest ago first. `opened` opens a database session. Exit 1: one was not read,
    and for more than a StrongDM logout shorter than `GRACE`. A hub of another build raises `BuildMismatch`, unless a read failed first."""
    with closing(opened()) as connection:
        pulls, held, last = _pulls(connection), _held(connection), _last(connection)
    found, down, end = {}, NO_OWNERS if pulls is None else "", time.monotonic() + RUN_SECONDS
    for spec in sorted(held if pulls is None else pulls, key=lambda spec: (held.get(spec, BLANK)["tried"], spec)):
        left = end - time.monotonic()
        if down or left <= 0:
            found[spec] = {"problem": down or f"the run ran out of its {RUN_SECONDS} s before this pull request"}
            continue
        got, reached = read(command, spec, min(CALL_SECONDS, left))
        found[spec] = {**got, "tried": writes.now()}
        if not reached:
            down = got["problem"]
        elif not got.get("problem"):
            found[spec]["read"] = found[spec]["tried"]
    problems = [got["problem"] for got in found.values() if got.get("problem")]
    count = f"{len(found)} pull request{'' if len(found) == 1 else 's'}"
    reason = NO_OWNERS if pulls is None else f"{len(problems)} of {count} not read: {problems[0]}" if problems else ""
    logout, unwritten = set(problems) == {down} and DOWN.fullmatch(down), ""

    def began(last, at):
        # From the first run of an unbroken row of logouts. After any other failure it stays unset: exit 0 would close that one's alert.
        return (last.get("down", "") if last["reason"] else at) if logout else ""

    try:
        with closing(opened()) as connection, transaction(connection):
            # Read again: one that closed while Jenkins answered gets no row.
            pulls, held = _pulls(connection), _held(connection)
            listed = held if pulls is None else pulls
            for spec in held:
                if spec not in listed:
                    drop_plugin_rows(connection, "mezmo", f"{ROWS}{spec}:")
            for spec, got in found.items():
                if spec in listed:
                    writes.record_state(connection, "watermark", key=f"mezmo:{ROWS}{spec}:", body={**BLANK, **listed[spec], **held.get(spec, {}), **got})
            at = writes.now()
            since = began(_last(connection), at)
            writes.record_state(connection, "watermark", key=f"mezmo:{RUN}", body={"at": at, "reason": reason, "down": since})
    except BuildMismatch as error:
        if not reason:
            raise
        # The hub took its new build while Jenkins answered: what the reads say still decides the exit.
        at, unwritten = writes.now(), f" Nothing was written: {error}."
        since = began(last, at)
    waits = since and _worked(datetime.fromisoformat(since), datetime.fromisoformat(at)) < GRACE
    say(f"{reason or f'{count} read'}{' No alert before 4 working hours of this.' if waits else ''}{unwritten}")
    return int(bool(reason) and not waits)


def _row(held: dict, now: datetime) -> dict:
    old = not held["read"] or now - datetime.fromisoformat(held["read"]) > OLD
    if held["state"] == "done" and held["result"] != "SUCCESS":
        tone = "warning"
    elif held["problem"] or old:
        tone = "unknown"
    else:
        tone = "ok" if held["state"] == "done" else "queued"
    job = held["job"] if re.fullmatch(r"https?://[^\s/\"'<>\\@]+/[^\s\"'<>\\]*", held["job"]) else ""
    return {**{key: held[key] for key in ("repo", "number", "state", "build", "result", "lines", "read", "problem")}, "tone": tone,
            "url": f"https://github.com/{held['repo']}/pull/{held['number']}",
            "jenkins": f"{job.rstrip('/')}/{held['build']}/" if job and held["build"] else job}


def document(connection, now: str) -> dict:
    """The view's rows: failed first, then those with no finished build or none known, then passed."""
    ran = plugin_rows(connection, "mezmo", RUN)
    if not ran:
        return {"state": "unset", "rows": [],
                "reason": "The collector has not run yet. A job on the work machine runs `sd-mezmo jenkins` every 10 minutes."}
    at, last = datetime.fromisoformat(now), json.loads(ran[-1]["body"])
    rows = [_row(held, at) for held in _held(connection).values()]
    rows.sort(key=lambda row: ({"warning": 0, "ok": 2}.get(row["tone"], 1), row["repo"].casefold(), row["number"]))
    late = at - datetime.fromisoformat(last["at"]) > OLD
    # Up to the last run: what came after it is not known.
    down = last.get("down") and datetime.fromisoformat(last["at"]) - datetime.fromisoformat(last["down"])
    failed = f"Not connected for {elapsed(int(down.total_seconds()))}: {last['reason']}" if down else last["reason"]
    reason = " ".join(filter(None, (late and "The collector has not run for more than 30 minutes.", failed)))
    return {"state": "partial" if reason else "read", "reason": reason, "rows": rows}
