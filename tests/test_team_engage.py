"""Wins, badges and the quest of the Team plugin (sd:15873), on a stand-in forge and invented people."""

from __future__ import annotations

import json
import re
import unittest
from types import SimpleNamespace

from tests.team_support import ANA, BO, CY, ROSTER, TeamCase, forge_read, live, optin, pull
from tests.test_pages import ROOT

from sd_db import create_item, upsert_shadow, writes  # noqa: E402

engage = live("team", "engage")
ME, EVE = "op-example", "eve-example"
AT = {"mergedAt": "2026-09-02T18:00:00Z"}
SOLO = "wins,recap,badges,quest"
PLAN = "Why\n\n## Summary\nx\n\n## Test plan\n- `FAIL: test_x`, then OK\n"


def checks(*states, total=None):
    return {"totalCount": len(states) if total is None else total,
            "nodes": [{"commit": {"statusCheckRollup": state and {"state": state}}} for state in states]}


def own(number, slug="example/app", title="feat: a change", body="", added=10, gone=2, commits=None):
    return {**pull(number, title, slug, **AT), "body": body, "additions": added, "deletions": gone, "commits": commits or checks("FAILURE", "SUCCESS")}


def reviewed(number, asked, answered, who, slug="example/app"):
    """A pull request `who` was asked to review at `asked`, with the reviews `who` gave at `answered`."""
    return {**pull(number, "Theirs", slug, **AT), "reviews": {"nodes": [{"submittedAt": f"2026-09-02T{at}:00Z"} for at in answered]},
            "timelineItems": {"totalCount": len(asked), "nodes": [
                {"createdAt": f"2026-09-02T{at}:00Z", "requestedReviewer": {"login": login} if login else {}} for at, login in asked]}}


class EngageCase(TeamCase):
    def setUp(self):
        super().setUp()
        self.own, self.reviews, self.merged = {}, {}, []

        def rows(query):
            for prefix, held in ((" reviewed-by:", self.reviews), (" author:", self.own)):
                if found := re.search(rf"{prefix}(\S+)", query):
                    return held.get(found[1], [])
            return self.merged if "is:merged" in query else []
        self.gh.rows = self.gh.deeds = rows

    def kinds(self, view="badges"):
        found = self.view(view)
        self.assertEqual(found["state"], "read", found["reason"])
        return {row["what"]: row["why"] for row in found["rows"]}


class TheWins(EngageCase):
    def test_what_landed_is_listed_by_person_in_login_order_with_no_number_of_theirs(self):
        self.team(roster="\n".join(reversed(ROSTER.splitlines()[:2])))
        self.own = {"@me": [own(1)], ANA: [own(2), own(3)], BO: [own(4)]}
        self.merged = [*self.own[BO], *self.own[ANA], *self.own["@me"], {**own(5), "author": {"login": EVE}}]
        found = self.view("wins")
        self.assertEqual([row["why"] for row in found["rows"]], ["by me", f"by {ANA}", f"by {ANA}", f"by {BO}", "by a teammate"])
        self.assertEqual(set(found["rows"][0]), {"what", "url", "since", "why"})
        self.assertEqual((found["period"], found["entries"]), ("since 2026-09-02", []))
        self.assertNotIn(EVE, json.dumps(found) + self.everything())

    def test_no_view_shows_a_remainder_for_people_off_the_roster(self):
        self.team(roster=ROSTER.splitlines()[0])
        self.own, self.merged = {ANA: [own(2)]}, [own(2), own(5), own(6)]
        for view in ("wins", "recap"):
            found = json.dumps(self.view(view))
            self.assertNotRegex(found, r"(?i)\bother|remain|not on the roster|\b2 (?:more|pull)|\b1 (?:more|pull)")

    def test_one_contributor_has_four_views_and_nobody_else_is_asked_for(self):
        item = create_item(self.connection, kind="task", title="My goal", repo="/repos/own/site")
        self.set("team.features", SOLO)
        self.set("team.quest", f"sd:{item}")
        self.own = {"@me": [own(1, "example/site", commits=checks("SUCCESS"))]}
        for view in SOLO.split(","):
            found = self.view(view)
            self.assertEqual((found["state"], len(found["rows"]), found["entries"]), ("unset", 1, []), view)
        self.assertFalse([query for query in self.gh.searches if "@me" not in query or "reviewed-by" in query])

    def test_the_manifest_starts_with_the_use_of_one_contributor(self):
        manifest = json.loads((ROOT / "team" / "sd-plugin.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest["description"].startswith("Wins, badges, a quest and a weekly recap for one contributor"))
        self.assertLessEqual(len(manifest["description"]), 300)


class TheBadges(EngageCase):
    def test_each_kind_is_earned_by_its_own_deed(self):
        self.team()
        self.own = {"@me": [own(1, commits=checks(None, "PENDING", "SUCCESS"))], ANA: [own(2, title="fix(app): a crash", body=PLAN)], BO: [own(3, added=2, gone=10)]}
        self.reviews = {CY: [reviewed(4, [("10:00", EVE), ("11:00", CY)], ["11:59"], CY)]}
        found = self.view("badges")
        self.assertEqual([(row["what"], row["why"], row["url"], row["since"]) for row in found["rows"]], [
            ("me", "first-pass green", "", ""), (ANA, "a fix with its failing test", "", ""), (BO, "net lines deleted", "", ""),
            (CY, "a review answered within the hour", "", "")])
        self.assertEqual(found["period"], "2026-W36")
        self.assertNotIn(EVE, json.dumps(found) + self.everything())

    def test_a_deed_that_is_not_whole_earns_nothing(self):
        self.team()
        self.own = {"@me": [own(1, commits=checks("FAILURE", "SUCCESS")), own(2, commits=checks("SUCCESS", "PENDING")), own(3, commits=checks("SUCCESS", None)),
                            own(4, commits=checks("SUCCESS", total=101)), own(5, commits=checks("ERROR", "SUCCESS")), own(6, added=5, gone=5),
                            own(7, title="feat: x", body=PLAN), own(8, title="fix: x", body="FAIL\n## Test plan\nran it\n## Notes\nFAIL"),
                            own(9, title="fixture: x", body=PLAN), own(10, title="fix: x")]}
        self.reviews = {ANA: [reviewed(11, [("11:00", ANA)], ["12:01"], ANA), reviewed(12, [("11:00", ANA)], ["10:30"], ANA), reviewed(13, [], ["10:30"], ANA),
                              reviewed(14, [("11:00", EVE), ("11:00", "")], ["11:01"], ANA), reviewed(15, [("11:00", ANA)], [], ANA)]}
        self.assertEqual(self.kinds(), {})

    def test_a_second_request_answered_in_time_counts_and_the_operator_is_known_by_login(self):
        self.team()
        self.reviews = {"@me": [reviewed(1, [("08:00", ME), ("11:00", ME.upper())], ["11:30"], ME)]}
        self.assertEqual(self.kinds(), {"me": "a review answered within the hour"})

    def test_no_view_ranks_or_counts_a_person(self):
        self.team()
        self.own = {ANA: [own(1, commits=checks("SUCCESS"))], BO: [own(n, commits=checks("SUCCESS")) for n in range(2, 9)]}
        found = self.view("badges")
        self.assertEqual([(row["what"], row["why"]) for row in found["rows"]], [(ANA, "first-pass green"), (BO, "first-pass green")])
        self.assertNotRegex(json.dumps(found["rows"]), r"\d")

    def test_a_pull_request_outside_the_team_repositories_earns_nothing(self):
        self.team()
        self.own = {"@me": [own(1, "example/site", commits=checks("SUCCESS"))]}
        self.reviews = {ANA: [reviewed(2, [("11:00", ANA)], ["11:01"], ANA, "example/site")]}
        self.assertEqual(self.kinds(), {})

    def test_a_hidden_person_has_no_badge_in_any_document(self):
        first, *others = ROSTER.splitlines()
        self.team(roster="\n".join([f"{first} hide=badges", *others]))
        self.own = {who: [own(n, commits=checks("SUCCESS"))] for n, who in enumerate((ANA, BO), 1)}
        self.merged = [own(1), own(2)]
        self.assertEqual(self.kinds(), {BO: "first-pass green"})
        text = self.view("recap")["entries"][0]["text"]
        self.assertIn(f"Badges: {BO}: first-pass green.", text)
        self.assertNotIn(f"{ANA}: first-pass", text)
        self.assertIn(f"by {ANA}", text)
        self.assertEqual(len(optin.problems(f"{first} hide=wins")), 1)

    def test_a_person_without_the_recap_has_no_badge_in_it(self):
        self.team(roster=ROSTER.splitlines()[0].replace("recap,", ""))
        self.own, self.merged = {ANA: [own(1, commits=checks("SUCCESS"))]}, [own(1)]
        self.assertEqual(self.kinds(), {ANA: "first-pass green"})
        self.assertNotIn(ANA, json.dumps(self.view("recap")))

    def test_a_badge_read_that_failed_builds_no_recap(self):
        self.team()
        self.merged = [own(1)]
        whole = own(1)
        for name, node in (("no body", {**whole, "body": None}), ("no lines", {**whole, "deletions": "3"}), ("no commits", {**whole, "commits": None}),
                           ("a commit gone", {**whole, "commits": {"totalCount": 1, "nodes": [None]}}), ("no node", None)):
            with self.subTest(name=name):
                forge_read._KEPT.clear()
                self.own = {ANA: [node]}
                self.assertEqual([self.view(view)["state"] for view in ("badges", "recap")], ["down", "down"])
        self.own = {}
        for name, node in (("no reviews", {**reviewed(1, [], [], ANA), "reviews": None}), ("no moment", reviewed(1, [("11:00", ANA)], ["x"], ANA))):
            with self.subTest(name=name):
                forge_read._KEPT.clear()
                self.reviews = {ANA: [node]}
                self.assertEqual(self.view("badges")["state"], "down")
        self.reviews = {}
        for answer in ({}, {"viewer": None}, SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")):
            forge_read._KEPT.clear()
            self.gh.graph = lambda query, answer=answer: answer
            self.assertEqual(self.view("badges")["state"], "down")


class TheQuest(EngageCase):
    def ticket(self, number, state="open", **over):
        upsert_shadow(self.connection, **{"tracker": "github", "url": f"https://github.com/example/app/issues/{number}", "repo": "example/app",
                                          "number": number, "kind": "issue", "state": state, "title": "t", **over})

    def test_a_quest_ticket_with_no_row_is_not_known_and_not_done(self):
        self.team()
        self.ticket(1, "closed")
        self.set("team.quest", "github:Example/app#1, github:example/app#2,github:example/app#1")
        found = self.view("quest")
        self.assertEqual((found["period"], found["bar"]), ("1 of 2 done, 1 not known", {"done": 1, "total": 2}))
        self.assertEqual([(row["what"], row["why"]) for row in found["rows"]], [("example/app#1", "done"), ("example/app#2", "not known: no row of it was read here")])

    def test_a_pull_request_a_shared_ref_or_an_odd_state_is_not_known(self):
        self.team()
        self.ticket(1, "merged", kind="pull")
        self.ticket(2, "closed")
        self.ticket(2, "closed", url="https://github.com/example/app/issues/2?x")
        self.ticket(3, "transferred")
        self.ticket(4)
        upsert_shadow(self.connection, tracker="jira", url="https://jira.example.test/browse/APP-7", repo="APP", number=7, state="Closed", title="t")
        self.set("team.quest", "github:example/app#1,github:example/app#2,github:example/app#3,github:example/app#4,jira:APP-7,jira:APP-77,sd:99999")
        found = self.view("quest")
        self.assertEqual(found["period"], "1 of 7 done, 5 not known")
        self.assertEqual([row["why"].split(":")[0] for row in found["rows"]], ["not known"] * 3 + ["open", "done"] + ["not known"] * 2)

    def test_an_item_counts_when_it_is_done_and_a_private_one_is_neither_named_nor_counted(self):
        self.team()
        done, blocked = (create_item(self.connection, kind="task", title=title, repo="/repos/team/app") for title in ("Ship it", "Then this"))
        private = create_item(self.connection, kind="task", title="Private goal", repo="/repos/own/site")
        writes.transition(self.connection, done, "done", who="test", reason="shipped")
        self.set("team.quest", f"sd:{done}, {blocked},sd:{private}")
        found = self.view("quest")
        self.assertEqual((found["period"], len(found["rows"])), ("1 of 2 done", 3))
        self.assertEqual((found["rows"][0]["what"], found["rows"][0]["url"], found["rows"][0]["why"]), (f"Ship it (sd:{done})", f"/items/{done}", "done"))
        self.assertEqual(found["rows"][2]["what"], f"sd:{private}")
        self.assertNotIn("Private goal", json.dumps(found))

    def test_the_recap_holds_the_bar_and_no_name(self):
        self.team()
        self.ticket(1, "closed", assignee=EVE)
        self.set("team.quest", "github:example/app#1,github:example/app#2")
        self.merged = [own(1)]
        found = json.dumps(self.view("recap"))
        self.assertIn("Quest: 1 of 2 done, 1 not known.", found)
        self.assertNotIn(EVE, found + json.dumps(self.view("quest")))
        self.set("team.features", "recap")
        self.assertNotIn("Quest", json.dumps(self.view("recap")))

    def test_no_quest_says_which_key_to_set(self):
        self.team()
        for value in (None, "soon"):
            self.set("team.quest", value)
            found = self.view("quest")
            self.assertEqual((found["state"], found["rows"]), ("unset", []))
            self.assertIn("team.quest", found["reason"])

    def test_the_key_takes_items_and_tickets_alone(self):
        pattern = json.loads((ROOT / "team" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]["quest"]["pattern"]
        for value in ("sd:5", "5", "sd:5, github:example/app#12,jira:APP-7"):
            self.assertTrue(re.fullmatch(pattern, value), value)
        for value in ("", "sd:0", "github:example#1", "milestone 3", "sd:5,", "jira:app-7", "github:example/app#1 or"):
            self.assertFalse(re.fullmatch(pattern, value), value)


if __name__ == "__main__":
    unittest.main()
