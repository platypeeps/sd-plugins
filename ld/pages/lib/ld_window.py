"""The flag changes in the minutes before an incident (sd:15926), at `/ld?at=<time>&minutes=<n>#view=incident`.

The hub reads the change history live, `ld_changes.PAGES` pages at most. Anywhere else, and after a live read that
failed, the stored changes answer, and the document says so: what was not read is never "no change"."""

from __future__ import annotations

from datetime import datetime

from . import ld_changes, ld_client, ld_store

MINUTES = 120


def asked(at: str, minutes: str, now: str) -> tuple[str, int]:
    """The window's end and length, or a `ValueError`. A time with no zone is this machine's."""
    try:
        end = ld_client.iso(round(datetime.fromisoformat((at or now).replace("Z", "+00:00")).timestamp() * 1000))
    except (ValueError, OverflowError, OSError):
        end = ""
    length = int(minutes or MINUTES) if (minutes or "1").isdecimal() and len(minutes) < 5 else 0
    if not end or not 0 < length <= 1440:
        raise ValueError("at is a time, as 2026-12-26T10:00:00Z, and minutes a number between 1 and 1440")
    return end, length


def _live(held: dict, start: str, end: str, token: str) -> tuple[list[dict], str]:
    """The window's changes, and how far a read that reached its page bound came."""
    found, edge, first = {}, ld_client.ms(end) + 1, ld_client.ms(start)
    odd = 0
    for _ in range(ld_changes.PAGES):
        entries = ld_client.changes(first - 1, edge, token)
        for entry in entries:
            rows, whole = ld_changes.parse(entry, held)
            odd += not whole
            found.update({row["id"]: row for row in rows})
        dates = [entry["date"] for entry in entries if isinstance(entry, dict) and type(entry.get("date")) is int]
        if len(entries) < ld_client.ENTRIES or not dates or min(dates) < first:
            return list(found.values()), f"{odd} entries were not understood" if odd else ""
        edge = min(dates) + 1 if min(dates) + 1 < edge else min(dates)
    return list(found.values()), f"the read stopped at {ld_client.iso(edge)}: what is older in the window is not listed"


def document(connection, held: dict, at: str, minutes: str, now: str) -> dict:
    end, length = asked(at, minutes, now)
    start = ld_store.before(end, minutes=length)
    out = {"state": "read", "reason": "", "at": end, "minutes": length, "rows": [], "live": False}
    if held["unset"]:
        return {**out, "state": "unset", "reason": held["unset"]}
    changes, why = None, "This machine is not the hub"
    if ld_store.on_hub(connection):
        token, why = ld_client.reading_token(connection)
        if token:
            try:
                changes, why = _live(held, start, end, token)
                out.update(live=True, state="partial" if why else "read", reason=why)
            except ld_client.LdError as error:
                why = f"The live read failed: {error}"
    if changes is None:
        stored = ld_store.read_state(connection, held, now, changes=True)
        changes = ld_store.rows(connection, "ld:change:").values()
        out.update(state="partial" if stored["at"] else "down",
                   reason=f"{why}. " + (f"These are the stored changes, read {stored['at']}." if stored["at"] else "No change is stored.")
                   + (f" {stored['reason']}" if stored["at"] and stored["reason"] else ""))
    rows = [{**row, "before": (ld_client.ms(end) - ld_client.ms(row["at"])) // 60000}
            for row in ld_changes.shown(connection, held, changes) if start <= row["at"] <= end]
    return {**out, "rows": sorted(rows, key=lambda row: not row["production"])}
