"""The Team plugin's wall and review load (sd:15870): whose work shows, who is named on it, and who could review."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

from tests.team_support import ANA, BO, ROSTER, TeamCase, forge_read, pull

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
            "Hers (example/app#1)": f"by {ANA}, waits on me, {BO}", "His (example/app#2)": f"by {BO}, draft",
            "Eves (example/app#3)": "by a teammate, waits on a reviewer", "Mine (example/app#4)": "by me, changes requested"})

    def test_work_of_a_person_off_the_roster_shows_with_no_login_anywhere(self):
        self.team(roster="")
        self.gh.rows = lambda query: [{**pull(3, "Eves", **WAITS), "author": {"login": EVE}}] if "repo:" in query else []
        for view in ("wall", "load"):
            found = self.view(view)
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


class TheReviewLoad(TeamCase):
    def rows_of(self, **found):
        """`mine` waits on nobody asked, `me` and `ana` are the two queues, `rest` what else waits in the repositories."""
        self.gh.rows = lambda query: found.get("mine" if "author:@me" in query else "me" if "requested:@me" in query else
                                               "ana" if f"requested:{ANA}" in query else "none" if "requested:" in query else "rest", [])

    def knows(self, *counts, paths=("src/a.py", 'odd "path"\n.py')):
        """The two queries of a suggestion: each person's id and the changed paths, then the commits per person and path."""
        asked = []

        def graph(query):
            asked.append(query)
            if "files(" in query:
                return {**{f"u{n}": {"id": f"ID{n}"} for n in range(3)}, "p0": {"pullRequest": {"files": {"nodes": [{"path": path} for path in paths]}}}}
            return {"p0": {"defaultBranchRef": {"target": {f"u{n}_{at}": {"totalCount": each} for n, row in enumerate(counts) for at, each in enumerate(row)}}}}
        self.gh.graph = graph
        return asked

    def test_each_queue_stands_beside_its_person_the_operators_first(self):
        self.team()
        self.rows_of(me=[pull(5, "For me", createdAt="2026-09-05T12:00:00Z")], ana=[pull(1, "For Ana", createdAt="2026-08-01T12:00:00Z")],
                     rest=[pull(1, "For Ana", createdAt="2026-08-01T12:00:00Z"), pull(3, "For anyone"), pull(9, "Private", "example/site")])
        found = self.view("load")
        self.assertEqual([(row["what"].split(" (")[0], row["why"]) for row in found["rows"]],
                         [("For me", "waits on me"), ("For Ana", f"waits on {ANA}"), ("For anyone", "waits on a reviewer")])
        self.assertEqual(found["period"], "the oldest since 2026-08-01")

    def test_the_suggested_reviewer_has_the_most_commits_on_the_changed_paths(self):
        self.team()
        self.rows_of(mine=[pull(7, "Mine", **WAITS)], rest=[pull(7, "Mine", **WAITS)])
        asked = self.knows((1, 0), (2, 3), (4, 0))
        found = self.view("load")
        self.assertEqual(said(found), {"Mine (example/app#7)": f"by me, waits on a reviewer, suggested: {BO}"})
        self.assertNotRegex(json.dumps(found), r"totalCount|\b5\b")
        self.assertIn('path: "odd \\"path\\"\\n.py"', asked[1])
        self.assertIn('author: {id: "ID1"}', asked[1])
        self.view("load")
        self.assertEqual(len(asked), 2)

    def test_nobody_is_suggested_without_a_commit_a_line_or_a_need(self):
        self.team()
        self.rows_of(mine=[pull(7, "Mine", **WAITS)])
        self.knows((0, 0), (0, 0), (0, 0))
        self.assertEqual(said(self.view("load"))["Mine (example/app#7)"], "by me, waits on a reviewer")
        forge_read._KEPT.clear()
        asked = self.knows((9, 9))
        self.team(roster="")
        self.assertEqual(said(self.view("load"))["Mine (example/app#7)"], "by me, waits on a reviewer")
        self.team()
        self.rows_of(mine=[pull(7, "Mine", **WAITS)], ana=[pull(7, "Mine", **WAITS)], rest=[pull(8, "Of another", **WAITS)])
        self.assertEqual(said(self.view("load")), {"Mine (example/app#7)": f"by me, waits on {ANA}", "Of another (example/app#8)": "waits on a reviewer"})
        self.assertEqual(asked, [])

    def test_a_suggestion_that_was_not_read_says_so_and_keeps_the_queue(self):
        self.team()
        self.rows_of(me=[pull(5, "For me")], mine=[pull(7, "Mine", **WAITS)])
        for name, answer in (("failed", SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")), ("no person", {"u0": None}),
                             ("a list", SimpleNamespace(returncode=0, stdout="[]", stderr="")), ("no files", {f"u{n}": {"id": "x"} for n in range(3)})):
            with self.subTest(name=name):
                forge_read._KEPT.clear()
                self.gh.graph = lambda query, answer=answer: answer
                found = said(self.view("load"))
                self.assertEqual(found["For me (example/app#5)"], "waits on me")
                self.assertIn("by me, waits on a reviewer, the suggested reviewer was not read: ", found["Mine (example/app#7)"])

    def test_no_view_requests_assigns_or_messages_a_reviewer(self):
        self.team(send="digest,recap,handoff,kudos")
        self.rows_of(mine=[pull(7, "Mine", **WAITS)])
        self.knows((1, 1))
        for view in ("wall", "load"):
            found = self.view(view)
            self.assertEqual(([entry["id"] for entry in found["entries"]], found["send"]), (["wall"] if view == "wall" else [], False))
            self.assertEqual(self.push(found, [BO])[0], 400)
        self.assertFalse([argv for argv in self.gh.argvs if any("mutation" in each for each in argv)])
        self.assertEqual((self.claude.runs, self.tickets.posts), ([], []))
