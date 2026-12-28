"""The Calendar page's readers of a `get_events` answer (pack sd:15772): the event lines, and the operator's own answers.

Synthetic text in the server's wording; no test reaches a calendar."""

from __future__ import annotations

import datetime
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_pages import PACK, ROOT  # first: it puts the core on the path

if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))

from sd_dashboard import realm_sweep, v2  # noqa: E402
from test_v2_read import READ_SHELL  # type: ignore[import-not-found]  # noqa: E402
from test_v2_tasks import SHELL, STAND_IN  # type: ignore[import-not-found]  # noqa: E402
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]  # noqa: E402

_spec = importlib.util.spec_from_file_location("calendar_page_under_test", ROOT / "calendar" / "pages" / "calendar.py")
page = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(page)

ME = "me@example.test"
DETAILED = """Successfully retrieved 3 events from calendar 'primary' for me@example.test:
- "Planning" (Starts: 2026-01-05T10:00:00-07:00 [America/Denver], Ends: 2026-01-05T10:30:00-07:00 [America/Denver])
  Description: No Description
  Organizer: <boss@example.test>
  Meeting Link: https://meet.example.test/abc
  Attendees: me@example.test, boss@example.test
  Attendee Details: boss@example.test: accepted (organizer)
    me@example.test: declined
  ID: ev1 | Link: https://www.google.com/calendar/event?eid=one
- "Forum" (Starts: 2026-01-05T13:00:00-07:00 [America/Denver], Ends: 2026-01-05T14:00:00-07:00 [America/Denver])
  Description: Agenda
me@example.test: declined
- an agenda line
  Attendees: me@example.test
  Attendee Details: me@example.test: tentative
  ID: ev2 | Link: https://www.google.com/calendar/event?eid=two
- "Home" (Starts: 2026-01-06, Ends: 2026-01-07)
  Attendees: None
  Attendee Details: None
  ID: ev3 | Link: https://www.google.com/calendar/event?eid=three
"""


class AnswersCase(unittest.TestCase):
    def test_each_event_carries_the_operators_own_answer(self):
        self.assertEqual(page.answers(DETAILED, ME), {"ev1": "declined", "ev2": "tentative", "ev3": ""})

    def test_a_description_line_is_no_answer_and_another_account_has_none(self):
        # ev2's description holds an unindented "me: declined" line; the attendee line below it is the answer.
        self.assertEqual(page.answers(DETAILED, ME)["ev2"], "tentative")
        self.assertEqual(page.answers(DETAILED, "other@example.test"), {"ev1": "", "ev2": "", "ev3": ""})
        self.assertEqual(page.answers(DETAILED, ""), {})

    def test_only_the_attendee_block_holds_an_answer(self):
        """Review of sd:15830: any indented `<account>: <word>` line counted, so an inviter's description that held one
        marked the event declined. Only the `Attendee Details:` line and the deeper lines right after it count."""
        said = DETAILED.replace("  Description: Agenda\n", "  Description: Agenda\n    me@example.test: declined\n"
                                "  Attendee Details: me@example.test: declined\n  note\n    me@example.test: declined\n")
        said = said.replace('- "Home" (Starts: 2026-01-06, Ends: 2026-01-07)\n',
                            '- "Home" (Starts: 2026-01-06, Ends: 2026-01-07)\n  Description: Bring\n   me@example.test: declined\n')
        self.assertEqual(page.answers(said, ME), {"ev1": "declined", "ev2": "tentative", "ev3": ""})

    def test_a_later_events_description_changes_no_other_events_answer(self):
        """Closing review of sd:15830, second reviewer: every `ID:` line set its id's answer, so a later event whose
        description held an attendee line and an earlier event's `ID:` line rewrote that event's answer; the `ID:`
        line alone cleared it. An event's own `ID:` line is its last, and the block above that one line answers."""
        home = '- "Home" (Starts: 2026-01-06, Ends: 2026-01-07)\n'
        real = {"ev1": "declined", "ev2": "tentative", "ev3": ""}
        both = home + "  Description: Bring\n  Attendee Details: me@example.test: accepted\n  ID: ev1 | Link: https://x.example.test/a\n"
        self.assertEqual(page.answers(DETAILED.replace(home, both), ME), real)
        alone = home + "  Description: Bring\n  ID: ev1 | Link: https://x.example.test/a\n"
        self.assertEqual(page.answers(DETAILED.replace(home, alone), ME), real)
        # A description that draws a whole event of its own, head line and all, names an id twice: neither answer is
        # taken, so the reader counts that event as not read; no other event changes.
        whole = home + ('  Description: Bring\n- "Planning" (Starts: 2026-01-05, Ends: 2026-01-06)\n  Attendee Details: me@example.test: accepted\n'
                        '  ID: ev1 | Link: https://x.example.test/a\n- "Home" (Starts: 2026-01-06, Ends: 2026-01-07)\n')
        self.assertEqual(page.answers(DETAILED.replace(home, whole), ME), {"ev2": "tentative", "ev3": ""})

    def test_the_event_lines_still_parse(self):
        line = '- "Planning" (Starts: 2026-01-05T10:00:00-07:00 [x], Ends: 2026-01-05T10:30:00-07:00 [x]) Meeting: https://meet.example.test/abc ID: ev1 | Link: https://www.google.com/calendar/event?eid=one'
        self.assertEqual([(e["id"], e["title"], e["all_day"]) for e in page.parse(line)], [("ev1", "Planning", False)])


class TheAgenda(unittest.TestCase):
    """`/api/calendar/agenda`: both realms' events as one list in time order, each with its area."""

    READ = SimpleNamespace(connection=None, now="2026-01-05T15:00:00Z", parameters={})

    def test_the_events_of_both_accounts_are_one_list_in_time_order_with_each_accounts_problem(self):
        events = {"personal": ([{"id": "personal:b", "start": "2026-01-06T09:00:00-07:00", "area": "personal"},
                                {"id": "personal:day", "start": "2026-01-06", "area": "personal"}], ""),
                  "work": ([{"id": "work:a", "start": "2026-01-05T08:00:00+00:00", "area": "work"},
                            {"id": "work:odd", "start": "soon", "area": "work"}], "work: your answers were not read: Stub: no")}
        with mock.patch.object(page, "_events", side_effect=lambda realm, start, days: events[realm]) as read:
            doc = page._read(self.READ)
        self.assertEqual([call.args[0] for call in read.call_args_list], ["personal", "work"])
        # A whole-day event starts at its day's local midnight, so it leads its day; a start that is no time goes last.
        # The times hold in every zone: 08:00Z is before any zone's midnight of the 6th, and 16:00Z on the 6th after.
        self.assertEqual([row["id"] for row in doc["rows"]], ["work:a", "personal:day", "personal:b", "work:odd"])
        self.assertEqual((doc["read"], doc["days"]), (self.READ.now, 7))
        # Both calendars read, one's answers not: partial, and no realm is named as not read.
        self.assertEqual((doc["state"], doc["unread"], doc["reason"]),
                         ("partial", [], "Not everything was read: work: your answers were not read: Stub: no."))
        start = read.call_args_list[0].args[1]
        self.assertEqual((start.hour, start.minute, start.second, start.utcoffset() is not None), (0, 0, 0, True))

    def test_the_work_accounts_events_are_in_the_one_area_of_type_work(self):
        """sd:16133. The realm names the account; the Area pick, `unread` and `short` name the area. With none of type
        work, or more than one, no area has the events, and they keep the account's word."""
        for types, area in (({"mezmo": "work", "home": "personal"}, "mezmo"), ({}, "work"), ({"mezmo": "work", "acme": "work"}, "work")):
            with self.subTest(types=types), mock.patch("sd_dashboard.places.area_types", return_value=types):
                self.assertEqual((page._area("work"), page._area("personal")), (area, "personal"))
                doc = self.agenda(([], "personal: your answers were not read"), (None, "work: no Google account is set"))
                self.assertEqual((doc["short"], doc["unread"]), (["personal"], [area]))

    def test_the_range_the_address_names_is_the_days_read_and_any_other_value_is_seven(self):
        """Operator 2026-12-26 (sd:15969): "give me a 1 day, 7 days and 30 days filter for the calendar view"."""
        for asked, days in ({}, 7), ({"range": ["24h"]}, 1), ({"range": ["7d"]}, 7), ({"range": ["30d"]}, 30), \
                ({"range": ["soon"]}, 7), ({"range": [""]}, 7), ({"range": ["365"]}, 7):
            with self.subTest(asked=asked), mock.patch.object(page, "_events", return_value=([], "")) as read:
                doc = page._read(SimpleNamespace(connection=None, now="2026-01-05T15:00:00Z", parameters=asked))
                self.assertEqual((doc["state"], doc["days"], [call.args[2] for call in read.call_args_list]), ("read", days, [days, days]))
        self.assertTrue(page.PAGE.api[0].query, "the core refuses a query on a route that does not take one")

    def test_a_realm_with_no_account_is_a_named_problem_and_no_server_is_asked(self):
        asked = mock.Mock(side_effect=AssertionError("no server may be asked"))
        with mock.patch.object(realm_sweep, "held", return_value=([], "the settings were not read")), \
                mock.patch("sd_dashboard.notes_screen.workspace", asked):
            self.assertEqual(page._events("work", None), (None, "work: the settings were not read"))
        with mock.patch.object(realm_sweep, "held", return_value=([], "")), mock.patch.object(realm_sweep, "account", return_value=("", "")), \
                mock.patch("sd_dashboard.notes_screen.workspace", asked):
            self.assertEqual(page._events("personal", None), (None, "personal: no Google account is set"))
        asked.assert_not_called()

    def agenda(self, personal, work):
        events = {"personal": personal, "work": work}
        with mock.patch.object(page, "_events", side_effect=lambda realm, start, days: events[realm]):
            return page._read(self.READ)

    def test_no_realm_read_is_down_and_one_realm_not_read_is_partial_and_named(self):
        """sd:15830: with every realm's read failed the agenda is empty because nothing was read, and says so. Review
        of it: one realm read made the document `read`, so the other's empty list read as a free week. The document
        names each realm that was not read, and its state and reason are the core's (docs/plugins.md, Read state)."""
        down = (None, "personal: the calendar was not read: Stub: down"), (None, "work: no Google account is set")
        doc = self.agenda(*down)
        self.assertEqual((doc["state"], doc["rows"], doc["unread"]), ("down", [], ["personal", "work"]))
        self.assertEqual(doc["reason"], f"No calendar was read: {down[0][1]}; {down[1][1]}.")
        self.assertNotIn("problems", doc)
        mixed = self.agenda(down[0], ([], ""))
        self.assertEqual((mixed["state"], mixed["unread"], mixed["reason"]),
                         ("partial", ["personal"], f"Not every calendar was read: {down[0][1]}."))
        free = self.agenda(([], "personal: your answers were not read: Stub: no"), down[1])
        self.assertEqual((free["state"], free["rows"], free["unread"]), ("partial", [], ["work"]))
        self.assertEqual(self.agenda(([], ""), ([], "")), {"read": self.READ.now, "state": "read", "reason": "", "unread": [], "short": [], "days": 7, "rows": []})

    def test_a_missing_client_module_is_each_realms_problem_line_and_no_exception(self):
        """sd:15830: a machine without the checkout that holds the workspace client gets a problem, not a server error."""
        closed = mock.Mock()
        with mock.patch.object(realm_sweep, "held", return_value=([], "")), \
                mock.patch.object(realm_sweep, "account", return_value=(ME, "")), \
                mock.patch("sd_dashboard.notes_screen.workspace", return_value=("http://127.0.0.1:9/mcp", None, None)), \
                mock.patch("sd_dashboard.notes_screen.mail_intake", side_effect=FileNotFoundError("no mail_intake.py")), \
                mock.patch("sd_dashboard.notes_screen.close_session", closed):
            doc = page._read(self.READ)
        self.assertEqual((doc["state"], doc["rows"], doc["unread"]), ("down", [], list(page.REALMS)))
        self.assertEqual(doc["reason"], "No calendar was read: " + "; ".join(
            f"{realm}: the calendar was not read: FileNotFoundError: no mail_intake.py" for realm in page.REALMS) + ".")
        closed.assert_not_called()  # no client was made, so there is no session to close


#: The plain `get_events` answer for the three events of `DETAILED`: the rows come from this read alone.
PLAIN = """Successfully retrieved 3 events from calendar 'primary' for me@example.test:
- "Planning" (Starts: 2026-01-05T10:00:00-07:00 [America/Denver], Ends: 2026-01-05T10:30:00-07:00 [America/Denver]) Meeting: https://meet.example.test/abc ID: ev1 | Link: https://www.google.com/calendar/event?eid=one
- "Forum" (Starts: 2026-01-05T13:00:00-07:00 [America/Denver], Ends: 2026-01-05T14:00:00-07:00 [America/Denver]) ID: ev2 | Link: https://www.google.com/calendar/event?eid=two
- "Home" (Starts: 2026-01-06, Ends: 2026-01-07) ID: ev3 | Link: https://www.google.com/calendar/event?eid=three
"""


#: The server's own answer for a window that holds no event (workspace-mcp's `get_events`).
NONE = "No events found in calendar 'primary' for me@example.test for the specified time range."


class Server:
    """A stand-in for the workspace server's client: it answers `get_events` from text and records each call."""

    def __init__(self, detailed=DETAILED, plain=PLAIN):
        self.detailed, self.plain, self.calls, self.closed = detailed, plain, [], []

    def Mcp(self, url, timeout):  # noqa: N802 - the mail-intake client's own name
        self.calls.append(("open", url))
        return self

    def connect(self):
        self.calls.append(("connect",))

    def call(self, tool, arguments):
        self.calls.append((tool, arguments.get("user_google_email"), bool(arguments.get("detailed"))))
        if arguments.get("detailed"):
            if isinstance(self.detailed, Exception):
                raise self.detailed
            return self.detailed
        return self.plain


class TheOperatorsAnswer(unittest.TestCase):
    """Operator, 2026-12-24: "mark calendar entries I have declined as such in the calendar view". The reader keeps
    the operator's own answer on each event; the page marks it (`TheScript`). No calendar is asked: `Server` answers."""

    START = datetime.datetime(2026, 1, 5, tzinfo=datetime.timezone.utc)

    def events(self, server, realm="work", start=START, days=7):
        with mock.patch.object(realm_sweep, "held", return_value=([], "")), \
                mock.patch.object(realm_sweep, "account", return_value=(ME, "")), \
                mock.patch("sd_dashboard.notes_screen.workspace", return_value=("http://127.0.0.1:9/mcp", None, None)), \
                mock.patch("sd_dashboard.notes_screen.mail_intake", return_value=server), \
                mock.patch("sd_dashboard.notes_screen.close_session", side_effect=lambda url, client: server.closed.append(url)):
            return page._events(realm, start, days)

    def test_each_row_carries_the_operators_own_answer_its_realm_and_a_realm_wide_id(self):
        server = Server()
        rows, why = self.events(server)
        self.assertEqual(why, "")
        self.assertEqual([(row["id"], row["title"], row["response"], row["area"]) for row in rows],
                         [("work:ev1", "Planning", "declined", "work"), ("work:ev2", "Forum", "tentative", "work"),
                          ("work:ev3", "Home", "", "work")])
        # One plain read gives the rows and one detailed read the answers, both of the realm's own account.
        self.assertEqual(server.calls, [("open", "http://127.0.0.1:9/mcp"), ("connect",), ("get_events", ME, False), ("get_events", ME, True)])
        self.assertEqual(server.closed, ["http://127.0.0.1:9/mcp"])

    def test_the_answer_is_the_accounts_own_and_never_an_organizers_or_a_descriptions(self):
        # ev1's organizer accepted and ev2's description says "declined": neither is the operator's answer.
        rows, _ = self.events(Server(DETAILED.replace("    me@example.test: declined", "    me@example.test: accepted")))
        self.assertEqual([row["response"] for row in rows], ["accepted", "tentative", ""])

    def test_the_rows_come_from_the_plain_read_so_a_detailed_answers_text_is_no_row_and_no_link(self):
        forged = DETAILED + '- "Forged" (Starts: 2026-01-07T09:00:00-07:00, Ends: 2026-01-07T10:00:00-07:00) ID: ev9 | Link: https://evil.example.test/x\n'
        rows, _ = self.events(Server(forged), realm="personal")
        self.assertEqual([row["id"] for row in rows], ["personal:ev1", "personal:ev2", "personal:ev3"])
        self.assertNotIn("evil.example.test", json.dumps(rows))

    def test_an_answer_that_is_no_calendar_answer_is_a_failed_read_and_never_a_free_week(self):
        """Review of sd:15830: `parse` leaves out every line it does not know, so a sign-in prompt, an error the server
        words as text, or an event line in a new shape read as a week with no event."""
        self.assertEqual(self.events(Server(plain=NONE)), ([], ""), "the server's own wording for no event is a read")
        for said, first in (("Sign in to continue: https://accounts.example.test/o/oauth2\nthen try again", "Sign in to continue: https://accounts.example.test/o/oauth2"),
                            ("", "an empty answer"), ('Successfully retrieved 1 events:\n* "Planning" at 10:00', "Successfully retrieved 1 events:"),
                            ("x" * 500, "x" * 160)):
            with self.subTest(said=said[:30]):
                server = Server(plain=said)
                self.assertEqual(self.events(server), (None, f"work: the calendar was not read: its answer names no event: {first}"))
                self.assertEqual([call[0] for call in server.calls], ["open", "connect", "get_events"], "no second read of an account that gave no answer")
                self.assertEqual(server.closed, ["http://127.0.0.1:9/mcp"])

    def test_a_window_with_no_event_asks_for_no_answers(self):
        """Closing review of sd:15830, second reviewer: an empty week still made the detailed read, whose answer nothing
        used, and its failure turned the empty week into a partial read."""
        server = Server(RuntimeError("the detailed read timed out"), plain=NONE)
        self.assertEqual(self.events(server), ([], ""))
        self.assertEqual([call[0] for call in server.calls], ["open", "connect", "get_events"], "one read: no event has an answer to ask for")
        self.assertEqual(server.closed, ["http://127.0.0.1:9/mcp"])

    def test_an_event_that_does_not_parse_is_counted_and_never_dropped_in_silence(self):
        """Closing review of sd:15830: one event that parsed made the read whole, so an event line in a shape `parse`
        does not know was left out with no word. The rows that read are drawn, and the reason counts the rest."""
        changed = PLAIN.replace('- "Forum" (Starts: ', '- "Forum" (Begins: ')
        rows, why = self.events(Server(plain=changed))
        self.assertEqual([row["id"] for row in rows], ["work:ev1", "work:ev3"])
        self.assertEqual(why, "work: 1 of 3 events did not read")
        # A line that is gone altogether is counted from the answer's own first line.
        rows, why = self.events(Server(plain="\n".join(line for line in PLAIN.splitlines() if "Forum" not in line)))
        self.assertEqual(([row["id"] for row in rows], why), (["work:ev1", "work:ev3"], "work: 1 of 3 events did not read"))
        with mock.patch.object(page, "_events", side_effect=lambda realm, start, days: (rows, why) if realm == "work" else ([], "")):
            doc = page._read(SimpleNamespace(connection=None, now="2026-01-05T15:00:00Z", parameters={}))
        self.assertEqual((doc["state"], doc["reason"], doc["unread"], len(doc["rows"])),
                         ("partial", "Not everything was read: work: 1 of 3 events did not read.", [], 2))

    def test_an_answer_that_fills_the_limit_is_a_part_of_the_week_and_says_so(self):
        """The branch review: the read asked for 50 events, so a week of 51 answered 50 and read as a whole week."""
        def answer(count, detailed=False):
            more = "\n  Attendee Details: me@example.test: accepted\n " if detailed else ""
            return f"Successfully retrieved {count} events from calendar 'primary' for me@example.test:\n" + "".join(
                f'- "Event {n}" (Starts: 2026-01-05T10:00:00-07:00 [America/Denver], Ends: 2026-01-05T10:30:00-07:00 '
                f"[America/Denver]){more} ID: ev{n} | Link: https://www.google.com/calendar/event?eid={n}\n" for n in range(count))

        server = Server(detailed=answer(page.EVENTS, True), plain=answer(page.EVENTS))
        rows, why = self.events(server)
        self.assertEqual((len(rows), why), (page.EVENTS, "work: only the first 250 events were read"))
        with mock.patch.object(page, "_events", side_effect=lambda realm, start, days: (rows, why) if realm == "work" else ([], "")):
            doc = page._read(SimpleNamespace(connection=None, now="2026-01-05T15:00:00Z", parameters={}))
        self.assertEqual((doc["state"], doc["reason"], doc["unread"], doc["short"], len(doc["rows"])),
                         ("partial", "Not everything was read: work: only the first 250 events were read.", [], ["work"], page.EVENTS))
        # One event under the limit is a whole read.
        rows, why = self.events(Server(detailed=answer(page.EVENTS - 1, True), plain=answer(page.EVENTS - 1)))
        self.assertEqual((len(rows), why), (page.EVENTS - 1, ""))

    def test_the_server_is_asked_for_the_range_s_days_up_to_a_midnight_here(self):
        """sd:15969: 30 days cross a clock change more often than 7. 30 times 24 hours ended an hour into the next day."""
        with mock.patch.dict(os.environ, {"TZ": "America/Denver"}):
            time.tzset()
            self.addCleanup(time.tzset)  # after the patch gives the zone back
            for days, end in (1, "2026-02-21T00:00:00-07:00"), (7, "2026-02-27T00:00:00-07:00"), (30, "2026-03-22T00:00:00-06:00"):
                server = Server()
                server.call = mock.Mock(wraps=server.call)
                self.events(server, start=datetime.datetime(2026, 2, 20).astimezone(), days=days)
                # The detailed read and the plain one: a read that asked nothing would pass the loop below unseen.
                self.assertEqual(server.call.call_count, 2)
                # The detailed read and the plain one: a read that asked nothing would pass the loop below unseen.
                self.assertEqual(server.call.call_count, 2)
                for call in server.call.call_args_list:
                    asked = call.args[1]
                    self.assertEqual((asked["time_min"], asked["time_max"], asked["max_results"]), ("2026-02-20T00:00:00-07:00", end, page.EVENTS))

    def test_a_detailed_answer_that_holds_no_event_says_the_answers_were_not_read(self):
        """The same review: an error the server words as text gave no answer for any event, and each row's answer was
        cleared with no reason. An event the detailed answer does not hold is said to be unread."""
        said = "Error calling tool 'get_events': the daily limit is reached"
        rows, why = self.events(Server(said))
        self.assertEqual([row["response"] for row in rows], ["", "", ""])
        self.assertEqual(why, f"work: your answers were not read for 3 of 3 events: {said}")
        one = DETAILED.replace("  ID: ev2 | Link: https://www.google.com/calendar/event?eid=two\n", "")
        rows, why = self.events(Server(one))
        self.assertEqual(why, "work: your answers were not read for 1 of 3 events: Successfully retrieved 3 events from calendar 'primary' for me@example.test:")
        self.assertEqual([row["response"] for row in rows][0], "declined", "an answer that was read is kept")
        # Both at once are one line for the realm.
        rows, why = self.events(Server(said, PLAIN.replace('- "Forum" (Starts: ', '- "Forum" (Begins: ')))
        self.assertEqual(why, f"work: 1 of 3 events did not read; your answers were not read for 2 of 2 events: {said}")

    def test_answers_that_do_not_read_leave_the_agenda_listed_unmarked_and_say_so(self):
        rows, why = self.events(Server(RuntimeError("the detailed read timed out")))
        self.assertEqual([(row["id"], row["response"]) for row in rows], [("work:ev1", ""), ("work:ev2", ""), ("work:ev3", "")])
        self.assertEqual(why, "work: your answers were not read: RuntimeError: the detailed read timed out")


V2 = Path(v2.__file__).resolve().parent
MARKUP_JS = (V2 / "static" / "markup.js").read_text(encoding="utf-8")
CALENDAR_JS = (ROOT / "calendar" / "pages" / "static" / "calendar.js").read_text(encoding="utf-8")
#: Four events over two days: Work's declined one, Personal's maybe, a whole day, and one with a meeting link.
ROWS = [
    {"id": "work:ev1", "title": "Planning", "start": "2099-01-05T10:00:00", "end": "2099-01-05T10:30:00", "all_day": False,
     "meet": "https://meet.example.test/abc", "link": "https://calendar.example.test/one", "response": "declined", "area": "work"},
    {"id": "personal:ev2", "title": "Dentist <b>", "start": "2099-01-05T14:00:00", "end": "2099-01-05T15:00:00", "all_day": False,
     "meet": "", "link": "", "response": "tentative", "area": "personal"},
    {"id": "personal:ev3", "title": "Holiday", "start": "2099-01-06", "end": "2099-01-07", "all_day": True,
     "meet": "", "link": "", "response": "", "area": "personal"},
    {"id": "work:ev4", "title": "Review", "start": "2099-01-06T09:00:00", "end": "2099-01-06T09:30:00", "all_day": False,
     "meet": "", "link": "https://calendar.example.test/four", "response": "accepted", "area": "work"},
]


class TheScript(unittest.TestCase):
    """calendar.js under JavaScriptCore, against the stand-in page and shell the core's page tests use."""

    def run_page(self, body, doc=None, status=200, search="", pre=""):
        doc = {"read": "2026-01-05T15:00:00Z", "state": "read", "reason": "", "unread": [], "days": 7, "rows": ROWS} if doc is None else doc
        script = (STAND_IN + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL
                  + "\nglobalThis.SHELL_AREAS = [{ id: 'personal', label: 'Personal' }, { id: 'work', label: 'Mezmo' }];\n"
                  + "window.shell.row = () => null; window.shell.setContext = () => {};\n" + READ_SHELL
                  + f"\nlocation.search = {json.dumps(search)}; window.shell.url = p => {{ OUT.url = String(p); }};"
                  + f"\nANSWER = path => [{status}, {json.dumps(doc)}];\n" + pre + CALENDAR_JS
                  + "\nvar R = {};\n(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\nawait flush();\n"
                  + body + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.toasts = []; return JSON.stringify(OUT); }\n")
        result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIsNone(out["error"])
        return out

    def test_the_agenda_lists_each_event_under_its_day_with_its_area_and_its_links(self):
        out = self.run_page("R.rows = ELS.rows.html; R.tally = ELS.tally.html; R.sub = ELS.sub.textContent; R.hidden = OUT.states.at(-1) === null;"
                            " R.areas = window.PAGE_AREAS; R.again = window.PAGE_AGAIN.title;")
        rows = out["R"]["rows"]
        self.assertEqual(out["gets"], ["/api/calendar/agenda"])
        self.assertEqual(rows.count('<tr class="day">'), 2, rows)
        self.assertEqual([rows.index(f'data-id="{row["id"]}"') for row in ROWS], sorted(rows.index(f'data-id="{row["id"]}"') for row in ROWS))
        self.assertIn('<td class="when">all day</td>', rows)
        self.assertIn('<span class="title">Dentist &lt;b&gt;</span>', rows)
        self.assertEqual((rows.count('<td class="repo">Mezmo</td>'), rows.count('<td class="repo">Personal</td>')), (2, 2))
        self.assertIn('<a class="ext" href="https://meet.example.test/abc" target="_blank" rel="noopener noreferrer">Join</a>', rows)
        self.assertEqual((rows.count(">Join</a>"), rows.count(">Open</a>")), (1, 2))
        self.assertEqual((out["R"]["tally"], out["R"]["sub"], out["R"]["hidden"]),
                         ("4 events in 7 days, 1 declined", "The next 7 days of your Google calendars.", True))
        self.assertEqual((out["R"]["areas"], out["R"]["again"]), (True, "Read the calendars again"))

    #: One pick on the Range dropdown, as the page's own listener hears it; the redraw's focus lands in R.focus.
    PICK = """const pick = async v => { ELS.range.listeners.change.forEach(f => f({ target: { type: 'select-one', dataset: { pick: 'range' }, value: v }, currentTarget: { querySelectorAll: () =>
  [...ELS.range.html.matchAll(/<select [^>]*data-pick="(\\w+)"/g)].map(m => ({ dataset: { pick: m[1] }, focus() { R.focus = m[1]; } })) } })); await flush(); };
"""
    #: A core older than sd-workflow sd:15980: no shared range.
    OLDER = "delete window.shell.list.range;\n"

    #: One press on the older core's Range segment for a value, as the page's own listener hears it.
    PRESS = """const press = async v => { ELS.range.listeners.click.forEach(f => f({ target: { closest: s => s === '[data-f="range"]' ? { dataset: { f: 'range', v } } : null } })); await flush(); };
"""

    def pressed(self, html):
        return dict(re.findall(r'data-f="range" data-v="([^"]+)" aria-pressed="([^"]+)"', html))

    def picked(self, html):
        return re.findall(r'<option value="([^"]+)" selected>', html)

    def test_the_range_dropdown_reads_one_seven_or_thirty_days_and_the_address_holds_it(self):
        """sd-workflow sd:15980: the core's one range dropdown, in the core's words; the address keeps the words it had."""
        out = self.run_page(self.PICK + "R.first = ELS.range.html; await pick('30d'); R.month = [ELS.range.html, OUT.url]; await pick('24h');"
                            " R.day = [ELS.range.html, OUT.url]; await pick('7d'); R.week = [ELS.range.html, OUT.url];", search="?row=x")
        r, agenda = out["R"], "/api/calendar/agenda"
        self.assertIn('<label class="label" for="f-range">Range</label><select id="f-range" class="fsel" data-pick="range"><option value="24h">1 day</option>'
                      '<option value="7d" selected>7 days</option><option value="30d">30 days</option></select>', r["first"])
        self.assertEqual((self.picked(r["month"][0]), r["month"][1]), (["30d"], "row=x&range=30d"))
        self.assertEqual((self.picked(r["day"][0]), r["day"][1]), (["24h"], "row=x&range=24h"))
        self.assertEqual((self.picked(r["week"][0]), r["week"][1]), (["7d"], "row=x"), "the default is no key")
        self.assertEqual(out["gets"], [agenda, agenda + "?range=30d", agenda + "?range=24h", agenda])
        self.assertEqual(r["focus"], "range", "the redraw replaced the select, so the pick lost the keyboard")

    def test_an_older_core_keeps_the_range_segment(self):
        """Operator 2026-12-26 (sd:15969): "give me a 1 day, 7 days and 30 days filter for the calendar view"."""
        out = self.run_page(self.PRESS + "R.first = ELS.range.html; await press('7d'); R.same = OUT.gets.length;"
                            " await press('30d'); R.month = [ELS.range.html, OUT.url]; await press('24h'); R.day = [ELS.range.html, OUT.url];"
                            " window.PAGE_AGAIN.run(); await flush(); await press('7d'); R.week = [ELS.range.html, OUT.url];", search="?row=x", pre=self.OLDER)
        r = out["R"]
        self.assertIn('<div class="fseg" role="group" aria-label="Range">', r["first"])
        self.assertEqual(re.findall(r">([^<]+)</button>", r["first"]), ["1 day", "7 days", "30 days"])
        on = lambda v: {k: str(k == v).lower() for k in ("24h", "7d", "30d")}  # noqa: E731
        self.assertEqual((self.pressed(r["first"]), r["same"]), (on("7d"), 1), "a press on the range that is on reads nothing")
        self.assertEqual((self.pressed(r["month"][0]), r["month"][1]), (on("30d"), "row=x&range=30d"))
        self.assertEqual((self.pressed(r["day"][0]), r["day"][1]), (on("24h"), "row=x&range=24h"))
        self.assertEqual((self.pressed(r["week"][0]), r["week"][1]), (on("7d"), "row=x"), "the default is no key")
        agenda = "/api/calendar/agenda"
        self.assertEqual(out["gets"], [agenda, agenda + "?range=30d", agenda + "?range=24h", agenda + "?range=24h", agenda])

    def test_a_link_s_range_is_read_and_a_value_the_page_does_not_know_is_seven_days(self):
        for search, v, source in ("?range=30d", "30d", "?range=30d"), ("?range=24h", "24h", "?range=24h"), ("?range=soon", "7d", ""), ("?range=constructor", "7d", ""):
            with self.subTest(search=search):
                out = self.run_page("R.range = ELS.range.html;", search=search)
                self.assertEqual(self.picked(out["R"]["range"]), [v])
                self.assertEqual(out["gets"], ["/api/calendar/agenda" + source])

    def test_one_day_is_today_in_the_page_s_words(self):
        doc = {"read": "2026-01-05T15:00:00Z", "state": "read", "reason": "", "unread": [], "days": 1, "rows": ROWS[:1]}
        body = "R.said = [ELS.tally.html, ELS.sub.textContent, ELS.rows.html];"
        said = self.run_page(body, doc, search="?range=24h")["R"]["said"]
        self.assertEqual(said[:2], ["1 event in 1 day, 1 declined", "Today in your Google calendars."])
        self.assertIn("No event today.", self.run_page(body, {**doc, "rows": []}, search="?range=24h")["R"]["said"][2])
        self.assertIn("No event in these days.", self.run_page(body, {**doc, "days": 30, "rows": []})["R"]["said"][2])

    def test_the_range_has_a_place_under_the_agenda_s_title(self):
        html = (ROOT / "calendar" / "pages" / "calendar.html").read_text(encoding="utf-8")
        self.assertRegex(html, r'id="tally"></p></div>\s*<div class="filters toolbar-2" id="range"></div>\s*<table class="ledger agenda"')

    def test_a_row_whose_time_does_not_read_is_drawn_with_its_title_and_the_others_as_before(self):
        """Review of sd:15830: one start that is no date threw a RangeError in the formatter and blanked the agenda."""
        odd = [{**ROWS[0], "id": "work:ev8", "title": "No end", "end": "soon"},
               {**ROWS[1], "id": "personal:ev9", "title": "No start", "start": "not-a-time", "end": "2099-01-05T15:00:00"}]
        doc = {"read": "2026-01-05T15:00:00Z", "state": "read", "reason": "", "unread": [], "days": 7, "rows": ROWS + odd}
        out = self.run_page("R.rows = ELS.rows.html; R.tally = ELS.tally.html;", doc)["R"]
        before = self.run_page("R.rows = ELS.rows.html;")["R"]["rows"]
        self.assertTrue(out["rows"].startswith(before), "the rows with a time draw as before")
        rows = dict(re.findall(r'<tr data-id="([^"]+)"[^>]*>\s*<td class="when">([^<]*)</td>', out["rows"]))
        self.assertEqual((rows["work:ev8"], rows["personal:ev9"], len(rows)), ("time not read", "time not read", 6))
        self.assertEqual(re.findall(r'<tr class="day"><td colspan="4">([^<]*)</td>', out["rows"])[-1], "Day not read")
        self.assertIn('<span class="title">No start</span>', out["rows"])
        self.assertEqual(out["tally"], "6 events in 7 days, 2 declined")

    def test_a_declined_event_says_declined_and_is_struck_and_a_maybe_says_maybe(self):
        """Operator, 2026-12-24: an event you declined stays on the agenda, marked, not left out."""
        rows = self.run_page("R.rows = ELS.rows.html;")["R"]["rows"]
        self.assertRegex(rows, r'<tr data-id="work:ev1" class="declined">(?s:.*?)<span class="title">Planning</span> <span class="answer">Declined</span>')
        self.assertRegex(rows, r'<tr data-id="personal:ev2">(?s:.*?)<span class="answer">Maybe</span>')
        self.assertEqual(rows.count('class="answer"'), 2, "an accepted or unanswered event carries no answer")
        self.assertNotIn('class="past', rows)
        # Not colour alone: the row's own text says Declined, in the cell a reader of the title reaches, and no
        # aria-hidden or title attribute carries it in the word's place. The style only strikes and mutes the title.
        cell = re.search(r'<tr data-id="work:ev1"[^>]*>.*?<td class="what">(.*?)</td>', rows, re.S).group(1)
        self.assertEqual(re.sub(r"<[^>]+>", "", cell), "Planning Declined")
        self.assertNotIn("aria-hidden", cell)
        css = (ROOT / "calendar" / "pages" / "static" / "calendar.css").read_text(encoding="utf-8")
        self.assertIn(".agenda tr.declined .title { color: var(--color-muted); text-decoration: line-through; }", css)
        self.assertNotRegex(css, r"\.answer[^{]*\{[^}]*(display:\s*none|visibility:\s*hidden|font-size:\s*0)")

    def test_the_area_pick_narrows_the_agenda_and_each_area_carries_its_count(self):
        out = self.run_page("R.all = OUT.areaCounts['']; window.shell.view.areaSet('work'); await flush();"
                            " R.work = [ELS.rows.html, ELS.tally.html];"
                            " window.shell.view.areaSet('personal'); await flush(); R.personal = [ELS.rows.html, ELS.tally.html];")
        self.assertEqual(out["R"]["all"], {"all": 4, "personal": 2, "work": 2})
        work, personal = out["R"]["work"], out["R"]["personal"]
        self.assertEqual(([row["id"] for row in ROWS if f'data-id="{row["id"]}"' in work[0]], work[1]),
                         (["work:ev1", "work:ev4"], "2 events in 7 days, 1 declined"))
        self.assertEqual(([row["id"] for row in ROWS if f'data-id="{row["id"]}"' in personal[0]], personal[1]),
                         (["personal:ev2", "personal:ev3"], "2 events in 7 days"))
        self.assertEqual(out["gets"], ["/api/calendar/agenda"], "the pick narrows what was read; it reads nothing")

    def test_an_area_whose_calendar_was_not_read_carries_no_count(self):
        """Closing review of sd:15830: the pick said "· 0" beside a calendar that was not read. A null is the shell's
        "no count": it draws the area's name alone."""
        partial = {"read": "2026-01-05T15:00:00Z", "state": "partial", "days": 7, "unread": ["work"],
                   "rows": [row for row in ROWS if row["area"] == "personal"],
                   "reason": "Not every calendar was read: work: the calendar was not read: Stub: down."}
        # All areas carries none either while a calendar is unread: with the read one empty it said "· 0", a free week.
        self.assertEqual(self.run_page("R.n = OUT.areaCounts[''];", partial)["R"]["n"], {"all": None, "personal": 2, "work": None})
        self.assertEqual(self.run_page("R.n = OUT.areaCounts[''];", {**partial, "rows": []})["R"]["n"], {"all": None, "work": None})
        down = {"read": "2026-01-05T15:00:00Z", "state": "down", "days": 7, "unread": ["personal", "work"], "rows": [],
                "reason": "No calendar was read."}
        # A document with no state is one that was not read, as the agenda itself says of it.
        for doc in (down, {"read": "2026-01-05T15:00:00Z", "days": 7, "rows": []}):
            self.assertEqual(self.run_page("R.n = OUT.areaCounts[''];", doc)["R"]["n"], {"all": None, "personal": None, "work": None})

    def test_the_bar_s_text_narrows_by_title_and_a_calendar_that_was_not_read_is_named(self):
        doc = {"read": "2026-01-05T15:00:00Z", "state": "partial", "days": 7, "rows": [row for row in ROWS if row["area"] == "personal"],
               "unread": ["work"], "reason": "Not every calendar was read: work: the calendar was not read: Stub: down."}
        out = self.run_page("R.said = OUT.states.at(-1); R.all = [ELS.rows.html, ELS.tally.html];"
                            " window.shell.view.areaSet('work'); await flush(); R.work = [ELS.rows.html, ELS.tally.html];"
                            " window.shell.view.areaSet('personal'); await flush(); R.personal = ELS.tally.html; window.shell.view.areaSet('');"
                            " document.dispatchEvent(new CustomEvent('shell:filter', { detail: { q: 'DENT' } })); await flush();"
                            " R.one = [ELS.rows.html, ELS.tally.html];"
                            " document.dispatchEvent(new CustomEvent('shell:filter', { detail: { q: 'nothing' } })); await flush(); R.none = ELS.rows.html;", doc)
        # The reader draws the document's own state (the core's Read state), so the page keeps no line of its own.
        self.assertEqual((out["R"]["said"]["kind"], out["R"]["said"]["title"], out["R"]["said"]["text"]),
                         ("partial", "Partly read", "Not every calendar was read: work: the calendar was not read: Stub: down."))
        # Review of sd:15830: with Work picked the page said "No event in these days." and "0 events" for a calendar
        # that was not read. All areas lists what was read and its tally names what is missing.
        self.assertEqual((out["R"]["all"][0].count("data-id="), out["R"]["all"][1]), (2, "2 events in 7 days; Mezmo not read"))
        self.assertEqual(out["R"]["work"], ['<tr class="empty"><td colspan="4">The Mezmo calendar was not read.</td></tr>', ""])
        self.assertEqual(out["R"]["personal"], "2 events in 7 days")
        self.assertEqual((out["R"]["one"][0].count("data-id="), out["R"]["one"][1]), (1, "1 event in 7 days; Mezmo not read"))
        self.assertIn('<tr class="empty"><td colspan="4">No event in the calendars that were read.</td></tr>', out["R"]["none"])

    def test_a_cut_week_draws_its_rows_and_the_readers_line_names_the_cut(self):
        """What the page draws for the partial read of a week that filled the limit: the rows, and the reader's line."""
        reason = "Not everything was read: work: only the first 250 events were read."
        out = self.run_page("R.rows = ELS.rows.html; R.said = OUT.states.at(-1);",
                            {"read": "2026-01-05T15:00:00Z", "state": "partial", "reason": reason, "unread": [], "days": 7, "rows": ROWS})
        self.assertEqual(len(re.findall(r"<tr data-id=", out["R"]["rows"])), len(ROWS))
        self.assertEqual(out["R"]["said"] and (out["R"]["said"]["kind"], out["R"]["said"]["title"], out["R"]["said"]["text"]),
                         ("partial", "Partly read", reason))

    def test_a_calendar_read_in_part_shows_its_rows_and_no_count(self):
        """sd:15920: a week cut at the limit still said "50 events in 7 days" and counted its area, as a whole week."""
        doc = {"read": "2026-01-05T15:00:00Z", "state": "partial", "unread": [], "short": ["work"], "days": 7, "rows": ROWS,
               "reason": "Not everything was read: work: only the first 250 events were read."}
        out = self.run_page("R.n = OUT.areaCounts['']; R.all = [ELS.rows.html, ELS.tally.html];"
                            " window.shell.view.areaSet('work'); await flush(); R.work = [ELS.rows.html, ELS.tally.html];"
                            " window.shell.view.areaSet('personal'); await flush(); R.personal = ELS.tally.html;", doc)["R"]
        self.assertEqual(out["n"], {"all": None, "personal": 2, "work": None})
        self.assertEqual([(html.count("<tr data-id="), tally) for html, tally in (out["all"], out["work"])], [(4, ""), (2, "")])
        self.assertEqual(out["personal"], "2 events in 7 days", "a calendar that was read whole keeps its count")

    def test_calendars_that_were_not_read_say_so_and_show_no_free_week_and_no_tally(self):
        """sd:15830: an empty agenda is "No event" only when a calendar was read; a document without that state is not one."""
        reason = "No calendar was read: personal: the calendar was not read: Stub: down; work: the calendar was not read: Stub: down."
        for state in ({"state": "down", "reason": reason, "unread": ["personal", "work"]}, {}):
            with self.subTest(state=state):
                out = self.run_page("R.rows = ELS.rows.html; R.tally = ELS.tally.html; R.said = OUT.states.at(-1);",
                                    {"read": "2026-01-05T15:00:00Z", **state, "days": 7, "rows": []})
                self.assertEqual(out["R"]["rows"], '<tr class="empty"><td colspan="4">The calendars were not read.</td></tr>')
                self.assertEqual(out["R"]["tally"], "")
                self.assertNotIn("No event", out["R"]["rows"])
                # Audit 2026-12-25: the line said "Not every calendar was read" when none was.
                self.assertEqual(out["R"]["said"] and (out["R"]["said"]["kind"], out["R"]["said"]["title"], out["R"]["said"]["text"]),
                                 ("error", "Not reachable", reason) if state else None)


if __name__ == "__main__":
    unittest.main()
