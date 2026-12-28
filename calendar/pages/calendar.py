"""Calendar, at /calendar: the operator's Google calendars as one agenda (pack sd:15772), for today, the next 7 days or
the next 30 (`?range=24h|7d|30d`, pack sd:15969). A range starts at today's midnight; with none, or one it does not
know, the agenda is 7 days, which is what Today's day chart reads.

One read per account through workspace-mcp's `get_events`, as Import to Slides reaches that server (`notes_screen.workspace`
and the mail-intake client). The accounts are the realms' own, `google.accounts.<realm>.email`, which the mail sweeps read
too: Personal's and Work's. Each event carries its area, so the page's Area pick narrows the agenda. A second, detailed
read per account gives the operator's own answer to each event (`answers`), so the page marks a declined one. The rows
come from the plain read alone: a detailed answer holds each inviter's description, which must not become a row or a link.
Nothing here writes."""

from __future__ import annotations

import datetime
import re

from sd_dashboard.v2.pages import Api, Area, Page

#: How many days the agenda reads, by the pack's own words for a range (Activity, Briefs), and with no range it knows.
RANGES = {"24h": 1, "7d": 7, "30d": 30}
DAYS = RANGES["7d"]
#: The most events it takes from one account: one page of Google's own default size, so a busy 30 days fit.
EVENTS = 250
TIMEOUT = 20
#: The realms whose Google account the agenda reads; `_area` names the area of its events.
REALMS = ("personal", "work")
#: One event of a `get_events` answer: `- "<title>" (Starts: <when> [...], Ends: <when> [...]) [Meeting: <url>] ID: <id> | Link: <url>`.
LINE = re.compile(r'- "(?P<title>.*)" \(Starts: (?P<start>\S+)(?: \[[^\]]*\])?, Ends: (?P<end>\S+)(?: \[[^\]]*\])?\)'
                  r"(?: Meeting: (?P<meet>\S+))? ID: (?P<id>\S+) \| Link: (?P<link>\S+)")

#: How the server words a window with no event; any other answer that holds no event line was not read (sd:15830).
NONE = re.compile(r"No events found\b")
#: How many events an answer says it holds, on its first line. Each event's own line starts `- "`.
COUNT = re.compile(r"Successfully retrieved (\d+) events?\b")
WHY = 160  # the most of an answer's first line that a reason quotes

#: An event's last line in a detailed answer, and what Google records as an attendee's answer.
TAIL = re.compile(r"\s+ID: (?P<id>\S+) \| Link: \S+")
ANSWERS = ("accepted", "declined", "tentative", "needsAction")


def _link(url) -> str:
    """The url when it is https, else "": a link the page draws is never a script."""
    return url if isinstance(url, str) and url.startswith("https://") else ""


def parse(text: str) -> list[dict]:
    """The events of one `get_events` answer, as it words them; a line that is no event is left out."""
    found = []
    for line in text.splitlines():
        match = LINE.fullmatch(line.strip())
        if match:
            found.append({"id": match["id"], "title": match["title"], "start": match["start"], "end": match["end"],
                          "all_day": "T" not in match["start"], "meet": _link(match["meet"]), "link": _link(match["link"])})
    return found


def answers(text: str, account: str) -> dict[str, str]:
    """Each event id's own answer in a detailed `get_events` answer: `account`'s line in the event's attendee block, ""
    when it is no attendee. An event is the lines from its `- "` line to the next one, and its own `ID:` line is its last
    one, the server's: an `ID:` line above it is a description's and names no event. The block is the last
    `Attendee Details:` line above that `ID:` line and the deeper lines right after it; a description's line that names
    the account is outside text and no answer, indented or not. An id two events claim has no answer here: one of them
    is a description's, and which one the text does not say."""
    if not account:
        return {}
    head, mine = "  Attendee Details: ", re.compile(rf"{re.escape(account)}: (\w+)")
    found, twice, event = {}, set(), []
    for line in [*text.splitlines(), '- "']:
        if not line.startswith('- "'):
            event.append(line)
            continue
        last = max((at for at, held in enumerate(event) if TAIL.fullmatch(held)), default=None)
        if last is not None:
            own, block = "", False
            for held in event[:last]:
                if held.startswith(head):
                    own, block = "", True  # this block alone answers: whatever a description held above it is dropped
                elif block and not held.startswith("    "):
                    block = False
                hit = mine.match(held.removeprefix(head).strip()) if block else None
                if hit:
                    own = hit[1]
            ident = TAIL.fullmatch(event[last])["id"]
            twice.update({ident} & found.keys())
            found[ident] = own if own in ANSWERS else ""
        event = []
    return {ident: own for ident, own in found.items() if ident not in twice}


def _when(value: str) -> datetime.datetime:
    """An event's start as an aware time, for the order: a whole-day event starts at its day's midnight here."""
    try:
        moment = datetime.datetime.fromisoformat(value)
    except ValueError:
        return datetime.datetime.max.replace(tzinfo=datetime.timezone.utc)
    return moment if moment.tzinfo else moment.astimezone()


def _area(realm: str) -> str:
    """The area of a realm's events (sd:16133): Work's are the one area of type work, whatever its id. With none, or more
    than one, no area has them: they keep the realm's word and show under All areas alone."""
    from sd_dashboard.places import area_types

    found = [area for area, kind in area_types().items() if kind == "work"]
    return found[0] if realm == "work" and len(found) == 1 else realm


def _events(realm: str, start: datetime.datetime, days: int = DAYS) -> tuple[list[dict] | None, str]:
    """One realm's events from its Google account, or None and why they were not read."""
    from sd_dashboard import notes_screen, realm_sweep

    rows, why = realm_sweep.held(realm)
    account, why = ("", why) if why else realm_sweep.account(realm, rows)
    if why or not account:
        return None, f"{realm}: {why or 'no Google account is set'}"
    # The last day ends at its own midnight here: across a clock change that is not a whole number of 24 hours away.
    end = (start.replace(tzinfo=None) + datetime.timedelta(days=days)).astimezone()
    window = {"user_google_email": account, "time_min": start.isoformat(),
              "time_max": end.isoformat(), "max_results": EVENTS}
    own, notes, url, client = {}, [], "", None
    try:
        url, _, _ = notes_screen.workspace()
        client = notes_screen.mail_intake().Mcp(url, timeout=TIMEOUT)  # raises on a machine without the system checkout
        client.connect()
        said = client.call("get_events", window)
        events = parse(said)
        if not events and not NONE.match(said.strip()):
            first = (said.strip().splitlines() or ["an empty answer"])[0][:WHY]
            return None, f"{realm}: the calendar was not read: its answer names no event: {first}"
        if not events:
            return [], ""  # the server's own words for an empty window: no event has an answer to ask for
        # An event `parse` does not know is counted, never left out in silence: the answer's own count, or its event lines.
        head = COUNT.match(said.strip())
        held = max(int(head[1]) if head else 0, sum(line.strip().startswith('- "') for line in said.splitlines()))
        if held > len(events):
            notes.append(f"{held - len(events)} of {held} events did not read")
        if held >= EVENTS:  # the answer fills the limit the read asked with: what follows was cut, so this is no whole range
            notes.append(f"only the first {EVENTS} events were read")
        try:
            detailed = client.call("get_events", {**window, "detailed": True})
            own = answers(detailed, account)
            # An event the detailed answer does not hold has no answer read: "" would say the account is no attendee.
            missing = sum(event["id"] not in own for event in events)
            if missing:
                first = (detailed.strip().splitlines() or ["an empty answer"])[0][:WHY]
                notes.append(f"your answers were not read for {missing} of {len(events)} events: {first}")
        except Exception as error:  # noqa: BLE001 - the agenda still lists; only the answers are missing
            notes.append(f"your answers were not read: {type(error).__name__}: {error}")
    except Exception as error:  # noqa: BLE001 - one account's failure is its own line, the other still lists
        return None, f"{realm}: the calendar was not read: {type(error).__name__}: {error}"
    finally:
        if client is not None:
            notes_screen.close_session(url, client)
    return ([{**event, "response": own.get(event["id"], ""), "id": f"{realm}:{event['id']}", "area": _area(realm)} for event in events],
            f"{realm}: {'; '.join(notes)}" if notes else "")


def _read(read):
    days = RANGES.get((read.parameters.get("range") or [""])[0], DAYS)
    now = datetime.datetime.fromisoformat(read.now.replace("Z", "+00:00")).astimezone()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    rows, problems, unread, short = [], [], [], []
    for realm in REALMS:
        found, why = _events(realm, start, days)
        if found is None:
            unread.append(_area(realm))
        else:
            rows += found
            if why:
                short.append(_area(realm))
        if why:
            problems.append(why)
    rows.sort(key=lambda row: _when(row["start"]))
    # The core's read state (its docs/plugins.md, Read state), which the page's reader draws. `unread` names each realm
    # with no rows here because it was not read: an empty agenda is a free week only for a calendar that was (sd:15830).
    # `short` names each realm read in part, its week cut, an event line lost or its answers not read: its rows are drawn
    # with no count, which would name the declined ones too (sd:15920).
    none = len(unread) == len(REALMS)
    lead = "No calendar was read" if none else "Not every calendar was read" if unread else "Not everything was read"
    return {"read": read.now, "state": "down" if none else "partial" if problems else "read",
            "reason": f"{lead}: {'; '.join(problems)}." if problems else "", "unread": unread, "short": short, "days": days, "rows": rows}


PAGE = Page(section="Calendar", routes=("/calendar",), html="calendar.html", item="sd:15772",
            api=(Api("/api/calendar/agenda", _read, query=True),), area=Area("calendar", under="Today"))
