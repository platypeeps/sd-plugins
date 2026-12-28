"""The Team plugin's wall (sd:15870), which goes to Notion: whose work shows, and who is named on it."""

from __future__ import annotations

import json
import re

from tests.team_support import ANA, BO, ROSTER, TeamCase, pull

from sd_db import create_item, transition, writes

EVE = "eve-example"  # on no roster line
WAITS = {"reviewDecision": "REVIEW_REQUIRED"}


def said(found):
    return {row["what"]: row["why"] for row in found["rows"]}


class TheWall(TeamCase):
    def item(self, title, status="in_progress", repo="/repos/team/app", **fields):
        item = create_item(self.connection, kind="task", title=title, repo=repo)
        for step in ("ready", status) if status in ("in_progress", "blocked") else (status,) if status != "planning" else ():
            transition(self.connection, item, step, who="test")
        if fields:
            writes.set_item_fields(self.connection, item, fields=fields)
        return item

    def lane(self, item, **over):
        body = {"id": f"e{item}", "item": item, "closes": [], "status": "running", "step": "gate", "position": 1, **over}
        self.connection.execute("INSERT INTO state(kind, key, timestamp, body) VALUES ('checkpoint', ?, ?, ?)",
                                (f"lane:v1:example/app:e{item}", "2026-09-09T12:00:00+00:00", json.dumps(body)))

    def test_the_wall_says_what_is_worked_on_landing_and_blocked_and_on_what(self):
        self.team()
        first, plan, over = self.item("First"), self.item("Only planned", "planning"), self.item("Finished", "planning")
        transition(self.connection, over, "done", who="test")
        held = self.item("Held", "blocked", blocked_by=[first, over])
        lands, ended = self.item("Lands", "ready"), self.item("Ended", "ready")
        self.lane(lands)
        self.lane(ended, status="failed")
        self.item("Unread waits", blocked_by="x")
        found = said(self.view("wall"))
        self.assertEqual(found, {f"First (sd:{first})": "me, in progress", f"Held (sd:{held})": f"me, blocked, waits on sd:{first}",
                                 f"Lands (sd:{lands})": "me, landing: gate", f"Unread waits (sd:{ended + 1})": "me, in progress, what it waits on was not read"})
        self.assertNotIn(plan, found)

    def test_a_pull_request_names_the_joined_alone_and_says_what_it_waits_on(self):
        self.team(roster="\n".join(ROSTER.splitlines()[:2]))
        hers, his, eves, mine = pull(1, "Hers", **WAITS), pull(2, "His", isDraft=True, **WAITS), pull(3, "Eves", **WAITS), pull(4, "Mine", reviewDecision="CHANGES_REQUESTED")
        found = {f"author:{ANA}": [hers], f"author:{BO}": [his], "author:@me": [mine], f"user-review-requested:{BO}": [hers], "user-review-requested:@me": [hers]}
        self.gh.rows = lambda query: next((rows for name, rows in found.items() if f" {name}" in query), [] if "requested:" in query else [hers, his, eves, mine, pull(9, "Private", "example/site")])
        self.assertEqual(said(self.view("wall")), {
            "Hers (example/app#1)": f"by {ANA}, waits on a reviewer", "His (example/app#2)": f"by {BO}, draft",
            "Eves (example/app#3)": "by a teammate, waits on a reviewer", "Mine (example/app#4)": "by me, changes requested"})

    def test_the_copy_says_no_age_and_no_name_of_who_a_change_waits_on(self):
        """sd:16180: a reader learns what is open, and not how long, nor on whom it waits."""
        self.team()
        item = self.item("Own work")
        new, old = pull(1, "New", createdAt="2026-09-08T12:00:00Z"), pull(2, "Old", createdAt="2026-08-02T12:00:00Z", **WAITS)
        self.gh.rows = lambda query: [new] if f"user-review-requested:{BO}" in query else [] if "requested:" in query or "author:" in query else [old, new]
        found = self.view("wall")
        self.assertEqual(found["entries"][0]["text"], "Open work. \"me\" is the person who publishes this page.\n\n"
                         f"- Own work (sd:{item}): me, in progress\n"
                         "- New (example/app#1): by a teammate, waits on a reviewer https://github.com/example/app/pull/1\n"
                         "- Old (example/app#2): by a teammate, waits on a reviewer https://github.com/example/app/pull/2")
        self.assertNotRegex(json.dumps(found["rows"]), rf"{BO}|\d{{4}}-\d\d|since")

    def test_work_of_a_person_off_the_roster_shows_with_no_login_anywhere(self):
        self.team(roster="")
        self.gh.rows = lambda query: [{**pull(3, "Eves", **WAITS), "author": {"login": EVE}}] if "repo:" in query else []
        found = self.view("wall")
        self.assertEqual(found["state"], "read")
        self.assertIn("Eves", json.dumps(found))
        self.assertNotIn(EVE, json.dumps(found))
        self.assertNotIn(EVE, self.everything())

    def test_the_wall_of_the_operator_alone_asks_for_nobody_else(self):
        self.team()
        self.set("team.areas", None)
        self.item("Own work", repo="/repos/own/site")
        self.gh.rows = lambda query: [pull(1, "Mine", "someone/else")] if "author:@me" in query else [pull(2, "Not mine", "someone/else")]
        self.assertEqual([row["what"].split(" (")[0] for row in self.view("wall")["rows"]], ["Own work", "Mine"])
        self.assertEqual({who for query in self.gh.searches for who in re.findall(r"(?:author|requested):(\S+)", query)}, {"@me"})

    def test_an_item_of_another_area_is_not_on_the_wall(self):
        self.team()
        self.item("Private work", repo="/repos/own/site")
        self.assertEqual(self.view("wall")["rows"], [])

    def test_no_press_requests_assigns_or_messages_a_reviewer(self):
        self.team(send="digest,recap,handoff,kudos")
        self.gh.rows = lambda query: [pull(7, "Mine", **WAITS)] if "author:@me" in query else []
        found = self.view("wall")
        self.assertEqual(([entry["id"] for entry in found["entries"]], found["send"]), (["wall"], False))
        self.assertEqual(self.push(found, [BO])[0], 400)
        self.assertFalse([argv for argv in self.gh.argvs if any("mutation" in each for each in argv)])
        self.assertEqual((self.claude.runs, self.tickets.posts), ([], []))
