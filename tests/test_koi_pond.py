"""The pond on the Koi page (pack visuals design, slice 5): koi.js under JavaScriptCore, against the stand-in page and
shell the core's page tests use. One test per state of the drawing (tested, stale, unknown water, no pond, not read)
and one per press. Every fish, date and value here is invented; the dates count back from the machine's own day, as
the page does and as the server records a water test.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from tests.test_pages import PACK, ROOT  # first: it puts the core on the path

if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))

from sd_dashboard import v2  # noqa: E402
from test_v2_tasks import SHELL, STAND_IN  # type: ignore[import-not-found]  # noqa: E402
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]  # noqa: E402

MARKUP_JS = (Path(v2.__file__).resolve().parent / "static" / "markup.js").read_text(encoding="utf-8")
STATIC = ROOT / "koi" / "pages" / "static"
NEEDS = "Koi needs the Home plugin: its assets hold the pond and the fish. Install it, then read again."
TESTS = ["ammonia", "nitrite", "nitrate", "ph", "kh", "temp"]
MOCHI = {"id": 3, "name": "Mochi", "fields": {"variety": "Kohaku", "log": [{"date": "2026-01-01", "size_in": 24, "weight_lb": 9}]}}
JUNIPER = {"id": 5, "name": "Juniper", "fields": {"variety": "Ogon"}}


def day(ago: int) -> str:
    return (date.today() - timedelta(days=ago)).isoformat()


def doc(tested: int | None = 5, fish=(MOCHI, JUNIPER), **over) -> dict:
    """A read pond whose last water test is `tested` days old (None: never tested), three days after a 25 % change."""
    tests = [] if tested is None else [
        {"date": day(tested + 9), "ph": 7.1},
        {"date": day(tested), "ammonia": 0, "nitrite": 0, "nitrate": 20, "ph": 7.6, "kh": 6, "temp": 58}]
    care = {"items": [{"id": 41, "title": "Filter clean", "due": day(-9)}, {"id": 40, "title": "Water test", "due": day(-2)}], "overdue": False}
    return {"state": "read", "reason": "", "pond_reason": "", "fish": list(fish), "tests": TESTS, "care": [],
            "pond": {"id": 1, "name": "Pond", "fields": {"tests": tests}, "care": care},
            "water": {"log": [{"at": f"{day(3)}T10:00:00+00:00", "percent": 25, "entity": "script.pond_water_25_change"}],
                      "unlogged": 0, "sync_due": False, "incomplete_since": {}, "days_since": 3, "week_percent": 50,
                      "average_week_percent": 30, "week_gallons": None}, **over}


def drawn(document, status=200, body="", zone=None) -> dict:
    """The page after its first read answered `document`: the pond's band, its summary line, the note and the Fish table.
    `zone` is the time zone the page runs in, the machine's own without one."""
    script = (STAND_IN + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL
              + "\nwindow.homeAttach = { show() {}, send() {} };\n"
              + f"var STATUS = {status}; ANSWER = path => [STATUS, {json.dumps(document)}];\n"
              + (STATIC / "koi.js").read_text(encoding="utf-8")
              + "\nvar R = {};\nconst press = id => (DOC_LISTENERS.click || []).forEach(f => f({ target: { closest: s => s === '[data-fish]' ? { dataset: { fish: String(id) } } : null } }));\n"
              + "(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\nawait flush();\n" + body
              + "\nconst shown = id => (ELS[id] || {}).html ?? null;\nR.pond = shown('koi-pond'); R.sum = shown('koi-pond-sum');"
              + " R.note = shown('koi-note'); R.fish = shown('koi-fish');"
              + " R.water = shown('koi-water'); R.care = shown('koi-care'); R.form = shown('koi-form');\n"
              + "} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
              + "function run() { OUT.R = R; OUT.toasts = []; return JSON.stringify(OUT); }\n")
    result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False,
                            env={**os.environ, **({"TZ": zone} if zone else {})})
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["error"] is None, out["error"]
    return {**out["R"], "posts": out["posts"], "gets": out["gets"]}


def marks(pond: str) -> dict[str, str]:
    """Each fish mark's id and where it sits."""
    return dict(re.findall(r'<a href="#koi-fish-h" data-fish="(\d+)"[^>]*>.*?<g transform="(translate\([^"]+)"', pond, re.S))


class ThePond(unittest.TestCase):
    def test_a_tested_pond_draws_a_plain_basin_a_mark_per_fish_and_its_facts(self):
        out = drawn(doc(5))
        pond = out["pond"]
        self.assertEqual(out["gets"], ["/api/koi/pond"], "the drawing adds no read")
        self.assertIn('<path class="basin" d="', pond)
        self.assertNotIn('class="veil"', pond, "a pond tested in the last 14 days has plain water")
        self.assertEqual(sorted(marks(pond)), ["3", "5"], pond)
        self.assertIn('aria-label="Mochi, Kohaku, 24 in"', pond)
        self.assertIn('aria-label="Juniper, Ogon, no size recorded"', pond)
        self.assertEqual((pond.count('<path class="fish"'), pond.count('<path class="fish nosize"')), (1, 1), "no size is an outline")
        self.assertIn(f'<dt>Last test</dt><dd><time datetime="{day(5)}">{day(5)}</time>: ammonia 0, nitrite 0, nitrate 20, ph 7.6, kh 6, temp 58</dd>', pond)
        self.assertIn("<dt>Last change</dt><dd>3 d ago, 25 %</dd>", pond)
        self.assertIn("<dt>Replaced, 7 days</dt><dd>50 %</dd>", pond)
        self.assertIn(f'<dt>Next care</dt><dd><a href="/items/40">Water test</a>, due <time datetime="{day(-2)}">{day(-2)}</time></dd>', pond)
        self.assertIn("<dt>Water</dt><dd>Plain: tested in the last 14 days.</dd>", pond)
        self.assertEqual(out["sum"], "Tested 5 d ago, 2 fish")
        self.assertNotIn("<text", pond, "no text in the drawing: it would shrink under 12 px on a narrow page")

    def test_a_test_older_than_14_days_is_a_dashed_half_hatched_basin(self):
        pond = drawn(doc(19))["pond"]
        self.assertIn('<path class="basin stale" d="', pond)
        self.assertEqual(pond.count('class="veil" clip-path="url(#pond-half)"'), 1)
        self.assertIn(f'Last test 19 d ago. Stale since <time datetime="{day(5)}">{day(5)}</time>.', pond)
        self.assertIn("<dt>Water</dt><dd>Half hatched: the last test is older than 14 days.</dd>", pond)
        for age, basin in ((14, "basin"), (15, "basin stale"), (35, "basin stale"), (36, "basin unknown")):
            with self.subTest(age=age):
                self.assertIn(f'<path class="{basin}" d="', drawn(doc(age))["pond"])

    def test_no_test_is_unknown_water(self):
        out = drawn(doc(None))
        pond = out["pond"]
        self.assertIn('<path class="basin unknown" d="', pond)
        self.assertNotIn('class="veil"', pond, "the whole basin is hatched, not half of it")
        self.assertIn("No water test yet. Log one under Pond care.", pond)
        self.assertIn("<dt>Last test</dt><dd>None yet</dd>", pond)
        self.assertEqual(out["sum"], "No water test yet, 2 fish")
        self.assertEqual(sorted(marks(pond)), ["3", "5"], "the fish are read: they stay drawn")
        old = drawn(doc(40))
        self.assertIn('<path class="basin unknown" d="', old["pond"])
        self.assertIn("Last test 40 d ago: older than 35 days, so the water is unknown. Log one under Pond care.", old["pond"])
        self.assertNotIn("No water test yet", old["pond"], "a pond tested once is not a pond never tested")
        # A test row with no date has no age: it is not the last test, and it never draws plain water.
        undated = doc(None)
        undated["pond"]["fields"]["tests"] = [{"ph": 7.2}]
        self.assertIn('<path class="basin unknown" d="', drawn(undated)["pond"])

    def test_the_last_tests_age_counts_from_the_machines_own_day(self):
        """Closing review of sd:15830, second reviewer: the page took today's date in UTC while the server records a
        test under the machine's own date, so in the evening west of UTC a test logged today read "1 d ago"."""
        ahead = datetime.now(timezone.utc).hour >= 12  # a zone whose day is not UTC's now: 14 h ahead, or 12 h behind
        zone, here = ("Etc/GMT-14", timezone(timedelta(hours=14))) if ahead else ("Etc/GMT+12", timezone(timedelta(hours=-12)))
        today = datetime.now(here).date()
        self.assertNotEqual(today, datetime.now(timezone.utc).date(), "the fixture: this zone's day differs from UTC's")
        for ago, said, basin in ((0, "Tested 0 d ago, 2 fish", "basin"), (14, "Tested 14 d ago, 2 fish", "basin"), (15, "Tested 15 d ago, 2 fish", "basin stale")):
            with self.subTest(ago=ago):
                document = doc(5)
                document["pond"]["fields"]["tests"] = [{"date": (today - timedelta(days=ago)).isoformat(), "ph": 7.4}]
                out = drawn(document, zone=zone)
                self.assertEqual(out["sum"], said)
                self.assertIn(f'<path class="{basin}" d="', out["pond"])
        due = doc(5)
        due["pond"]["care"] = {"items": [{"id": 40, "title": "Water test", "due": today.isoformat()}], "overdue": True}
        self.assertNotIn('class="st warning"', drawn(due, zone=zone)["care"], "a task due today is not overdue yet")
        due["pond"]["care"]["items"][0]["due"] = (today - timedelta(days=1)).isoformat()
        self.assertIn('<p class="st warning"><a href="/items/40">Water test</a>', drawn(due, zone=zone)["care"])

    def test_a_date_that_does_not_read_is_no_test_and_an_empty_row_draws(self):
        """A date that does not parse gave an age of NaN, which is neither stale nor unknown: plain water and "Tested
        NaN d ago". A null row threw, and the page drew nothing."""
        odd = doc(None)
        odd["pond"]["fields"]["tests"] = [None, {"date": "2026-13-41", "ph": 7.2}, {"date": "?", "ph": 7.3}]
        out = drawn(odd)
        self.assertIn('<path class="basin unknown" d="', out["pond"])
        self.assertEqual(out["sum"], "No water test yet, 2 fish")
        self.assertNotIn("NaN", out["pond"])
        self.assertIn("<td>?</td>", out["care"], "the row stays in the table of tests, as it was recorded")
        odd["pond"]["fields"]["tests"].insert(0, {"date": day(20), "ph": 7.0})
        self.assertIn('<path class="basin stale" d="', drawn(odd)["pond"], "the last test with a date is the one that counts")

    def test_no_pond_is_said_in_words_with_no_basin(self):
        out = drawn(doc(None, fish=(), pond=None, pond_reason="No pond yet: add a pond on the Map, then its fish here."))
        self.assertEqual(out["pond"], '<p class="pond-empty"><b>No pond yet.</b> Add a pond on the Map, then its fish here.</p>')
        self.assertEqual(out["sum"], "")
        empty = drawn(doc(5, fish=()))
        self.assertIn('<path class="basin" d="', empty["pond"])
        self.assertIn('<p class="note">No fish yet. Add one under Fish.</p>', empty["pond"], "an empty basin says it is empty")

    def test_no_home_plugin_draws_no_basin(self):
        out = drawn({"error": NEEDS}, status=503)
        self.assertEqual(out["pond"], f'<p class="pond-unknown"><span class="said"><span class="g-unknown" aria-hidden="true">▨</span> <b>Not read.</b> {NEEDS}</span></p>')
        self.assertNotIn("<svg", out["pond"])
        self.assertEqual(out["sum"], "")
        # A read that fails after one that answered takes the basin away: yesterday's pond is not today's.
        later = drawn(doc(5), body="STATUS = 503; await window.koi.load(); await flush();")
        self.assertIn("<b>Not read.</b>", later["pond"])
        self.assertNotIn("<svg", later["pond"])
        self.assertEqual(later["sum"], "")

    def test_a_pick_after_a_failed_refresh_keeps_not_read_until_a_read_succeeds(self):
        """Closing review of sd:15830: the failed refresh left the old document in place, so picking a fish that was
        still listed redrew the old pond and took the "Not read" away."""
        failed = "STATUS = 503; await window.koi.load(); await flush(); press(5);"
        out = drawn(doc(5), body=failed)
        self.assertIn("<b>Not read.</b>", out["pond"])
        self.assertNotIn("<svg", out["pond"], "yesterday's basin does not come back with a pick")
        self.assertEqual((out["sum"], out["note"]), ("", ""))
        again = drawn(doc(5), body=failed + " STATUS = 200; await window.koi.load(); await flush();")
        self.assertIn('<path class="basin" d="', again["pond"], "a read that succeeds draws the pond again")
        self.assertNotIn("pond-pick", again["pond"], "a pick made while nothing was read picks nothing")
        self.assertEqual(again["sum"], "Tested 5 d ago, 2 fish")

    def test_a_failed_refresh_takes_the_old_tables_and_the_selection_with_the_pond(self):
        """Closing review of sd:15830, second reviewer: the failed refresh cleared the pond's band alone, so the water
        figures, the fish, a fish's open form and the care list of the earlier read stayed on screen under "Not read"."""
        seen = drawn(doc(5), body="press(5);")
        self.assertIn("Juniper", seen["form"], "the fixture: a picked fish has its form open")
        out = drawn(doc(5), body="press(5); STATUS = 503; await window.koi.load(); await flush();")
        self.assertIn("<b>Not read.</b>", out["pond"])
        self.assertEqual({key: out[key] for key in ("water", "fish", "form", "care", "note", "sum")},
                         dict.fromkeys(("water", "fish", "form", "care", "note", "sum"), ""))
        again = drawn(doc(5), body="press(5); STATUS = 503; await window.koi.load(); await flush(); STATUS = 200; await window.koi.load(); await flush();")
        self.assertNotIn("pond-pick", again["pond"], "the selection went with the document it picked from")
        self.assertEqual(again["form"], "")
        self.assertIn('<tr data-fish="5" tabindex="0" aria-selected="false">', again["fish"])

    def test_water_changes_that_were_not_read_are_not_drawn_as_none(self):
        water = {**doc()["water"], "log": [], "days_since": None, "week_percent": 0}
        pond = drawn(doc(5, state="partial", reason="Water changes not read from Home Assistant: timed out", water=water))["pond"]
        self.assertIn("<dt>Last change</dt><dd>Not read</dd>", pond)
        self.assertIn("<dt>Replaced, 7 days</dt><dd>Not read</dd>", pond)
        none = drawn(doc(5, water=water))["pond"]
        self.assertIn("<dt>Last change</dt><dd>None logged</dd>", none)
        self.assertIn("<dt>Replaced, 7 days</dt><dd>0 %</dd>", none)

    def test_a_read_with_a_reason_says_not_read_for_every_water_figure(self):
        """Closing review of sd:15830, second reviewer: with one older change logged, a failed read drew the stored
        "Last change" and "Replaced" as if read; with none logged, Water changes drew "0 %" twice under "Not read"."""
        why = "Water changes not read from Home Assistant: timed out"
        out = drawn(doc(5, state="partial", reason=why))  # the fixture holds one change, three days old
        self.assertIn("<dt>Last change</dt><dd>Not read</dd>", out["pond"])
        self.assertIn("<dt>Replaced, 7 days</dt><dd>Not read</dd>", out["pond"])
        self.assertEqual(re.findall(r"<dd>(.*?)</dd>", out["water"]), ["Not read", "Not read", "Not read"])
        self.assertIn("script.pond_water_25_change", out["water"], "a change the log holds is a record: it stays listed")
        none = drawn(doc(5, state="partial", reason=why, water={**doc()["water"], "log": [], "days_since": None, "week_percent": 0}))
        self.assertEqual(re.findall(r"<dd>(.*?)</dd>", none["water"]), ["Not read", "Not read", "Not read"])
        self.assertIn('<tr class="empty"><td colspan="3">The water changes were not read.</td></tr>', none["water"])
        self.assertNotIn("0 %", none["water"])
        read = drawn(doc(5))
        self.assertEqual(re.findall(r"<dd>(.*?)</dd>", read["water"]), ["3 d", "50 %", "30 %"], "a read that answered keeps its figures")

    def test_a_fish_mark_picks_its_row_in_the_fish_table(self):
        out = drawn(doc(5), body="press(5);")
        self.assertIn('<tr data-fish="5" tabindex="0" aria-selected="true">', out["fish"])
        self.assertIn('<a href="#koi-fish-h" data-fish="5" class="picked" aria-current="true" aria-label="Juniper, Ogon, no size recorded">', out["pond"])
        self.assertIn('<a href="#koi-fish-h" data-fish="3" aria-label="Mochi, Kohaku, 24 in">', out["pond"])
        self.assertIn('<p class="note pond-pick">Picked: Juniper, Ogon, no size recorded</p>', out["pond"])
        self.assertEqual(out["posts"], [], "a pick writes nothing")

    def test_a_fish_keeps_its_place_and_its_length_follows_its_size(self):
        small = {"id": 15, "name": "Pebble", "fields": {"log": [{"size_in": 12}]}}  # 15 lands on the slot of 3: it takes the next
        alone, both = marks(drawn(doc(5, fish=(MOCHI,)))["pond"]), marks(drawn(doc(5, fish=(MOCHI, JUNIPER, small)))["pond"])
        self.assertEqual(alone["3"], both["3"], "a fish stays put when others join")
        self.assertEqual(len(set(both.values())), 3, both)
        pond = drawn(doc(5, fish=(MOCHI, small)))["pond"]
        hit = dict(re.findall(r'data-fish="(\d+)"[^>]*>.*?<rect class="hit" x="-[\d.]+" y="-20" width="([\d.]+)" height="40"', pond, re.S))
        self.assertEqual((hit["3"], hit["15"]), ("57.6", "40"), "2.4 px an inch, and a pointer target of 40 units at least")

    def test_more_fish_than_the_basin_holds_are_said_in_words(self):
        many = [{"id": n, "name": f"Fish {n}", "fields": {}} for n in range(1, 15)]
        out = drawn(doc(5, fish=many))
        self.assertEqual(len(marks(out["pond"])), 12)
        self.assertEqual(len(set(marks(out["pond"]).values())), 12, "no two fish share a place")
        self.assertIn('<p class="note">The basin draws 12 fish: 2 more are in the Fish table.</p>', out["pond"])
        self.assertEqual(out["sum"], "Tested 5 d ago, 14 fish")


class ThePageAndItsStyle(unittest.TestCase):
    def test_the_pond_sits_above_water_changes(self):
        page = (ROOT / "koi" / "pages" / "koi.html").read_text(encoding="utf-8")
        order = [page.index(mark) for mark in ('id="koi-note"', 'id="koi-pond-h"', 'id="koi-pond-sum"', 'id="koi-pond"', 'id="koi-water-h"')]
        self.assertEqual(order, sorted(order))

    def test_the_drawing_is_still_tokened_and_shows_focus(self):
        css = (STATIC / "koi.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"transition|animation|@keyframes", "the fish do not move: nothing to reduce")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(|oklch\(", "every colour is a token")
        self.assertIn(".pond a:focus-visible .hit", css)
        self.assertIn("@media (pointer: coarse)", css)
        self.assertIn("@media (max-width: 40rem)", css, "under 640 px the drawing stacks above its list")
        self.assertIn("@media (forced-colors: active)", css)


if __name__ == "__main__":
    unittest.main()
