"""What landed, the badges and the quest of the Team plugin (sd:15873), on a stand-in forge and invented people."""

from __future__ import annotations

import json
import re
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.team_support import ALL, ANA, BO, CY, ROSTER, TeamCase, forge_read, live, optin, pull
from tests.test_pages import ROOT

from sd_db import create_item, shadow_sync, upsert_shadow, writes  # noqa: E402
from sd_db.errors import SdDbError  # noqa: E402
from sd_db.testing import patience  # noqa: E402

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

    def kinds(self):
        """`{kind: who}` of the stickers."""
        found = self.view("cheers")["stickers"]
        self.assertEqual(found["state"], "read", found["reason"])
        return {each["kind"]: each["who"] for each in found["kinds"]}

    def quest(self):
        return self.view("week")["quest"]

    def goals(self):
        """`{name: bar}`, the reason in place of the bar for a goal that was not read."""
        return {goal["name"]: goal["reason"] or goal["bar"] for goal in self.quest()["goals"]}


class TheWins(EngageCase):
    def test_no_view_shows_a_remainder_for_people_off_the_roster(self):
        self.team(roster=ROSTER.splitlines()[0])
        self.own, self.merged = {ANA: [own(2)]}, [own(2), own(5), own(6)]
        for view in ("week", "recap"):
            found = json.dumps(self.view(view))
            self.assertNotRegex(found, r"(?i)\bother|remain|not on the roster|\b2 (?:more|pull)|\b1 (?:more|pull)")

    def test_one_contributor_has_every_view_and_nobody_else_is_asked_for(self):
        item = create_item(self.connection, kind="task", title="My goal", repo="/repos/own/site")
        self.set("team.features", SOLO)
        self.set("team.quest", f"sd:{item}")
        self.own = {"@me": [{**own(1, "example/site", commits=checks("SUCCESS")), "mergedAt": "2026-09-08T18:00:00Z"}]}
        week = self.view("week")
        self.assertEqual((week["alone"], len(week["patches"]), len(week["quest"]["goals"][0]["parts"])), (True, 1, 1))
        self.assertEqual(self.view("cheers")["stickers"]["kinds"], [{"kind": "first-pass green", "who": ["me"]}])
        self.assertEqual(len(self.view("recap")["rows"]), 1)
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
        self.assertEqual(self.kinds(), {"first-pass green": ["me"], "a fix with its failing test": [ANA], "net lines deleted": [BO], "a review answered within the hour": [CY]})
        self.assertNotIn(EVE, json.dumps(self.view("cheers")) + self.everything())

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
        self.assertEqual(self.kinds(), {"a review answered within the hour": ["me"]})

    def test_no_view_ranks_or_counts_a_person(self):
        self.team()
        self.own = {ANA: [own(1, commits=checks("SUCCESS"))], BO: [own(n, commits=checks("SUCCESS")) for n in range(2, 9)]}
        self.assertEqual(self.kinds(), {"first-pass green": [ANA, BO]})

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
        self.assertEqual(self.kinds(), {"first-pass green": [BO]})
        text = self.view("recap")["entries"][0]["text"]
        self.assertIn(f"Badges: {BO}: first-pass green.", text)
        self.assertNotIn(f"{ANA}: first-pass", text)
        self.assertIn(f"by {ANA}", text)
        self.assertEqual(len(optin.problems(f"{first} hide=wins")), 1)

    def test_a_person_without_the_recap_has_no_badge_in_it(self):
        self.team(roster=ROSTER.splitlines()[0].replace("recap,", ""))
        self.own, self.merged = {ANA: [own(1, commits=checks("SUCCESS"))]}, [own(1)]
        self.assertEqual(self.kinds(), {"first-pass green": [ANA]})
        self.assertNotIn(ANA, json.dumps(self.view("recap")))

    def test_a_badge_read_that_failed_builds_no_recap(self):
        self.team()
        self.gh.rows = lambda query: [own(1)] if "is:merged" in query and " author:" not in query else []  # the badges' own read alone fails
        whole = own(1)
        for name, node in (("no body", {**whole, "body": None}), ("no lines", {**whole, "deletions": "3"}), ("no commits", {**whole, "commits": None}),
                           ("a commit gone", {**whole, "commits": {"totalCount": 1, "nodes": [None]}}), ("no node", None)):
            with self.subTest(name=name):
                forge_read._KEPT.clear()
                self.own = {ANA: [node]}
                recap = self.view("recap")
                self.assertEqual([self.view("cheers")["stickers"]["state"], recap["state"]], ["down", "partial"])
                # What merged was read, so it stands. The text for the channel is not built from a part.
                self.assertEqual((len(recap["rows"]), recap["entries"][0]["state"], recap["entries"][0]["text"]), (1, "none", ""))
                self.assertIn("badges were not read", recap["reason"])
        self.own = {}
        for name, node in (("no reviews", {**reviewed(1, [], [], ANA), "reviews": None}), ("no moment", reviewed(1, [("11:00", ANA)], ["x"], ANA))):
            with self.subTest(name=name):
                forge_read._KEPT.clear()
                self.reviews = {ANA: [node]}
                self.assertEqual(self.view("cheers")["stickers"]["state"], "down")
        self.reviews = {}
        for answer in ({}, {"viewer": None}, SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")):
            forge_read._KEPT.clear()
            self.gh.graph = lambda query, answer=answer: answer
            self.assertEqual(self.view("cheers")["stickers"]["state"], "down")

    def test_a_first_recap_starts_its_two_forge_reads_at_once(self):
        """sd:16426: one after the other they took 38 seconds. Each stand-in read holds until the other has started."""
        self.team()
        lists, badges, alone = threading.Event(), threading.Event(), []

        def holds(mine, other, rows):
            def answer(query):
                mine.set()
                if not other.wait(patience(2)):
                    alone.append(query)
                return rows(query)
            return answer
        self.own, self.merged = {ANA: [own(1, commits=checks("SUCCESS"))]}, [own(1)]
        self.gh.rows, self.gh.deeds = holds(lists, badges, self.gh.rows), holds(badges, lists, self.gh.deeds)
        found = self.view("recap")
        self.assertEqual(alone, [])
        self.assertEqual((found["state"], len(found["rows"])), ("read", 1))
        self.assertIn(f"Badges: {ANA}: first-pass green.", found["entries"][0]["text"])

    def test_a_badge_read_that_fails_first_keeps_what_merged_and_builds_no_message(self):
        self.team()
        failed = threading.Event()

        def deeds(query):
            failed.set()
            return [None]

        def rows(query):
            self.assertTrue(failed.wait(patience(5)))
            return [own(1)] if "is:merged" in query else []
        self.gh.rows, self.gh.deeds = rows, deeds
        found = self.view("recap")
        self.assertEqual((found["state"], len(found["rows"])), ("partial", 1))
        self.assertEqual((found["entries"][0]["state"], found["entries"][0]["text"]), ("none", ""))
        self.assertIn("badges were not read", found["reason"])


class TheQuest(EngageCase):
    def ticket(self, number, state="open", **over):
        upsert_shadow(self.connection, **{"tracker": "github", "url": f"https://github.com/example/app/issues/{number}", "repo": "example/app",
                                          "number": number, "kind": "issue", "state": state, "title": "t", **over})

    def test_a_quest_ticket_with_no_row_is_not_known_and_not_done(self):
        self.team()
        self.ticket(1, "closed")
        self.set("team.quest", "github:Example/app#1, github:example/app#2,github:example/app#1")
        self.assertEqual([(part["what"], part["state"]) for part in self.quest()["goals"][0]["parts"]], [("example/app#1", "done"), ("example/app#2", "unknown")])

    def test_a_pull_request_a_shared_ref_or_an_odd_state_is_not_known(self):
        self.team()
        self.ticket(1, "merged", kind="pull")
        self.ticket(2, "closed")
        self.ticket(2, "closed", url="https://github.com/example/app/issues/2?x")
        self.ticket(3, "transferred")
        self.ticket(4)
        self.set("team.quest", "github:example/app#1,github:example/app#2,github:example/app#3,github:example/app#4,sd:99999")
        self.assertEqual([part["state"] for part in self.quest()["goals"][0]["parts"]], ["unknown"] * 3 + ["open", "unknown"])

    def test_an_item_counts_when_it_is_done_and_a_private_one_is_neither_named_nor_counted(self):
        self.team()
        done, blocked = (create_item(self.connection, kind="task", title=title, repo="/repos/team/app") for title in ("Ship it", "Then this"))
        private = create_item(self.connection, kind="task", title="Private goal", repo="/repos/own/site")
        writes.transition(self.connection, done, "done", who="test", reason="shipped")
        self.set("team.quest", f"sd:{done}, {blocked},sd:{private}")
        self.assertEqual(self.quest()["goals"][0]["parts"], [{"what": "Ship it", "url": f"/items/{done}", "state": "done"}, {"what": "Then this", "url": f"/items/{blocked}", "state": "open"}])
        self.assertNotIn(str(private), json.dumps(self.quest()))

    def test_the_recap_holds_the_bar_and_no_name(self):
        self.team()
        self.ticket(1, "closed", assignee=EVE)
        self.set("team.quest", "github:example/app#1,github:example/app#2")
        self.merged = [own(1)]
        found = json.dumps(self.view("recap"))
        self.assertIn("Quest: 1 of 2 done, 0 open, 0 blocked, 1 not known.", found)
        self.assertNotIn(EVE, found + json.dumps(self.quest()))
        self.set("team.features", "recap")
        self.assertNotIn("Quest", json.dumps(self.view("recap")))

    def test_no_quest_says_which_key_to_set(self):
        self.team()
        for value in (None, "soon", "A = sd:1; B = soon", " = sd:1", "A = "):
            self.set("team.quest", value)
            self.assertIsNone(self.quest()["goals"])
            self.assertIn("team.quest", self.quest()["reason"])

    def test_the_key_takes_items_and_tickets_alone(self):
        pattern = json.loads((ROOT / "team" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]["quest"]["pattern"]
        for value in ("sd:5", "5", "sd:5, github:example/app#12,jira:APP-7", "Größe 1 = sd:5", "A=jira:APP-7,sd:5 ;B = 5; sd:6"):
            self.assertTrue(re.fullmatch(pattern, value), value)
        for value in ("", "sd:0", "github:example#1", "milestone 3", "sd:5,", "jira:app-7", "github:example/app#1 or", "A =", "= sd:5", "A = sd:5;", "A = B = sd:5", "A\n= sd:5", "A" * 61 + " = sd:5"):
            self.assertFalse(re.fullmatch(pattern, value), value)


class TheGoals(EngageCase):
    """Each goal's total (sd:16525): its Jira tickets are read under the operator's login, on a stand-in site."""

    def setUp(self):
        super().setUp()
        self.team()
        self.set("team.quest", "jira:APP-1")
        self.jira.add("APP-1", level=1)

    def later(self):
        """Every kept answer is old."""
        for held in forge_read._KEPT.values():
            held.at -= 3600

    def test_an_epic_stands_for_its_tickets_and_one_above_it_for_all_below(self):
        self.jira.add("APP-2", "Shipped", "Done", parent="APP-1")
        self.jira.add("APP-3", parent="APP-1")
        self.jira.add("APP-4", level=-1, parent="APP-3")
        self.jira.add("APP-5", level=1)  # an epic with no ticket yet counts as itself
        self.jira.add("APP-6", parent="APP-9")
        self.jira.add("BIG-1", level=2)
        for epic in ("APP-1", "APP-5"):
            self.jira.held[epic]["fields"]["parent"] = {"key": "BIG-1"}
        self.set("team.quest", "One = jira:APP-1; Größe = jira:BIG-1, jira:APP-3, jira:APP-1; Task = jira:APP-3")
        self.assertEqual(self.goals(), {"One": "1 of 2 done, 1 open, 0 blocked", "Größe": "1 of 3 done, 2 open, 0 blocked", "Task": "0 of 1 done, 1 open, 0 blocked"})
        self.assertEqual(self.quest()["goals"][0]["parts"], [{"what": "APP-1", "url": "https://jira.example.test/browse/APP-1", "state": "open"}])

    def test_a_goal_that_names_a_sub_task_says_so_and_gives_no_figure(self):
        self.jira.add("APP-2", parent="APP-1")
        self.jira.add("APP-3", "Shipped", "Done", level=-1, parent="APP-2")
        for value in ("jira:APP-3", "jira:APP-1, jira:APP-3"):
            with self.subTest(value=value):
                self.set("team.quest", value)
                found = self.quest()
                self.assertEqual((found["goals"][0]["bar"], found["goals"][0]["totals"], self.view("quest")["entries"]), ("", {}, []))
                self.assertIn("APP-3 is a sub-task", found["goals"][0]["reason"])

    def test_each_of_the_three_signs_blocks_a_ticket_that_is_not_done(self):
        """Ruling #166090."""
        link, flag = self.jira.link, [{"value": "Impediment"}]
        for said, blocked in (({"status": "blocked"}, 1), ({"flag": flag}, 1), ({"links": [link("inward")]}, 1), ({"links": [link("inward", "Done"), link("inward")]}, 1),
                              ({"links": [link("outward", inward="blocks", outward="Is blocked by")]}, 1),
                              ({}, 0), ({"status": "Not Blocked"}, 0), ({"status": "Unblocked"}, 0), ({"flag": []}, 0), ({"links": [link("inward", "Done")]}, 0),
                              ({"links": [link("outward")]}, 0), ({"links": [link("inward", inward="is blocked by review of")]}, 0)):
            with self.subTest(said=said):
                forge_read._KEPT.clear()
                self.jira.add("APP-2", parent="APP-1", **said)
                self.assertEqual(self.goals(), {"Quest": f"0 of 1 done, {1 - blocked} open, {blocked} blocked"})
        forge_read._KEPT.clear()
        self.jira.add("APP-2", "Blocked", "Done", parent="APP-1", flag=flag, links=[link("inward")])
        self.assertEqual(self.goals(), {"Quest": "1 of 1 done, 0 open, 0 blocked"})

    def test_an_item_is_blocked_by_its_status_or_by_an_item_that_is_not_done(self):
        first, second, third = (create_item(self.connection, kind="task", title=title, repo="/repos/team/app") for title in ("One", "Two", "Three"))
        for item, fields in ((second, {"blocked_by": [first]}), (third, {"blocked_by": "x"})):
            self.connection.execute("UPDATE item SET fields=? WHERE id=?", (json.dumps(fields), item))
        self.connection.commit()
        self.set("team.quest", f"Named = sd:{first}, sd:{second}, sd:{third}, sd:{first}")
        self.assertEqual(self.goals(), {"Named": "0 of 3 done, 1 open, 1 blocked, 1 not known"})
        writes.transition(self.connection, first, "done", who="test", reason="shipped")
        self.assertEqual(self.goals(), {"Named": "1 of 3 done, 1 open, 0 blocked, 1 not known"})
        self.connection.execute("UPDATE item SET status='blocked' WHERE id=?", (second,))
        self.connection.commit()
        self.assertEqual(self.goals(), {"Named": "1 of 3 done, 0 open, 1 blocked, 1 not known"})

    def test_a_long_epic_is_read_page_by_page(self):
        for n in range(2, 7):
            self.jira.add(f"APP-{n}", *(("Shipped", "Done") if n < 5 else ()), parent="APP-1")
        self.jira.size = 2
        self.assertEqual(self.goals(), {"Quest": "3 of 5 done, 2 open, 0 blocked"})

    def test_a_read_that_is_not_whole_is_not_read_and_gives_no_figure(self):
        self.jira.add("APP-2", parent="APP-1")
        self.set("team.quest", "Epic = jira:APP-1; Mine = sd:99999")
        search, ticket = "/rest/api/3/search/jql", self.jira.held["APP-2"]

        def below(issues):
            return lambda path, body: ({"issues": issues, "isLast": True}, "") if body and body["jql"].startswith("parent") else None

        def with_(**over):
            return below([{**ticket, "fields": {**ticket["fields"], **over}}])

        def on(at, *answer):
            return lambda path, body: answer if path == at else None
        for name, broken, said in (
                ("failed", on(search, None, "Jira returned 502 Bad Gateway"), "502"), ("no login", on("/rest/api/3/myself", None, "Jira rejected the credentials"), "credentials"),
                ("no fields", on("/rest/api/3/field", {"x": 1}, ""), "does not read"), ("not visible", on(search, {"issues": [], "isLast": True}, ""), "APP-1"),
                ("a list", on(search, [], ""), "does not read"), ("no end named", on(search, {"issues": []}, ""), "does not read"), ("a false text", on(search, {"issues": [], "isLast": "true"}, ""), "does not read"),
                ("no next page", on(search, {"issues": [], "isLast": False}, ""), "does not read"), ("cut", on(search, {"issues": [], "isLast": False, "nextPageToken": "1"}, ""), "cut"),
                ("a null", on(search, {"issues": [None], "isLast": True}, ""), "does not read"), ("no status", with_(status=None), "does not read"),
                ("no category", with_(status={"name": "x", "statusCategory": {}}), "does not read"), ("no level", with_(issuetype={}), "does not read"),
                ("another parent", with_(parent={"key": "APP-9"}), "does not read"), ("a level above", with_(issuetype={"hierarchyLevel": 1}), "does not read"),
                ("links of a kind", with_(issuelinks=[{"type": None, "inwardIssue": {}}]), "does not read"),
                ("tickets in no list", below({}), "does not read"), ("fields in no list", on("/rest/api/3/field", {}, ""), "does not read"),
                ("links in no list", with_(issuelinks={}), "does not read"), ("a link to no ticket", with_(issuelinks=[{}]), "does not read"),
                ("a flag in no list", with_(**{self.jira.FLAG: {}}), "does not read")):
            with self.subTest(name=name):
                forge_read._KEPT.clear()
                self.jira.broken = broken
                found = self.quest()
                epic, mine = found["goals"]
                self.assertEqual((epic["bar"], epic["totals"], epic["parts"], mine["bar"]), ("", {}, [], "0 of 1 done, 0 open, 0 blocked, 1 not known"))
                self.assertRegex(epic["reason"], f"^Jira was not read: .*{said}")
                recap = self.view("recap")
                self.assertEqual((recap["state"], recap["entries"][0]["text"], recap["entries"][0]["why"]), ("partial", "", "the goals were not read"))
                self.assertIn("The goals were not read: Epic: Jira was not read", recap["reason"])

    def test_jira_off_or_not_set_up_is_said_and_nothing_is_asked(self):
        for name, over, said in (("off", mock.patch.object(shadow_sync, "trackers", lambda: ("github",)), "off on this machine"),
                                 ("no token", mock.patch.dict("os.environ", {"JIRA_API_TOKEN": ""}), "JIRA_API_TOKEN"),
                                 ("plain http", mock.patch.dict("os.environ", {"JIRA_BASE_URL": "http://jira.example.test"}), "https"),
                                 ("no config", mock.patch.object(shadow_sync, "trackers", side_effect=SdDbError("does not read")), "does not read")):
            with self.subTest(name=name), over:
                self.assertIn(said, self.goals()["Quest"])
        self.assertEqual(self.jira.calls, [])

    def test_no_epic_is_read_with_no_team_area_or_with_the_quest_off(self):
        self.set("team.features", ALL.replace("quest,", ""))
        for view in ("week", "recap", "quest"):
            self.view(view)
        self.set("team.features", ALL)
        self.set("team.areas", None)
        upsert_shadow(self.connection, tracker="jira", url="https://jira.example.test/browse/APP-1", repo="APP", number=1, state="Closed", title="t")
        self.assertEqual(self.goals(), {"Quest": "1 of 1 done, 0 open, 0 blocked"})
        self.assertIn("team.areas", self.view("week")["reason"])
        self.assertEqual((self.view("quest")["entries"], self.jira.calls), ([], []))

    def test_no_name_and_no_title_of_a_ticket_is_asked_for_or_shown(self):
        self.jira.add("APP-2", parent="APP-1")
        self.merged = [own(1)]
        found = json.dumps([self.view("week"), self.view("recap"), self.view("quest")]) + self.everything()
        for private in ("Eve", "Title of"):
            self.assertNotIn(private, found)
        self.assertFalse({"summary", "assignee", "*all"} & {field for _, body in self.jira.calls if body for field in body["fields"]})
        self.assertEqual(self.connection.execute("SELECT count(*) FROM shadow").fetchone()[0], 0)

    def test_the_recap_holds_one_line_for_each_goal(self):
        self.jira.add("APP-2", "Blocked", parent="APP-1")
        self.merged = [own(1)]
        self.set("team.quest", "Checkout <!here> = jira:APP-1; sd:99999")
        text = self.view("recap")["entries"][0]["text"]
        self.assertIn("\nCheckout ‹!here›: 0 of 1 done, 0 open, 1 blocked.\nQuest: 0 of 1 done, 0 open, 0 blocked, 1 not known.", text)

    def test_an_old_total_shows_while_jira_fails_and_a_press_does_not_take_it(self):
        self.goals()
        self.later()
        self.jira.broken = lambda path, body: (None, "Jira returned 502 Bad Gateway")
        self.view("week")
        found = self.view("week")
        self.assertEqual((found["state"], found["quest"]["goals"][0]["bar"]), ("partial", "0 of 1 done, 1 open, 0 blocked"))
        self.assertIn("Jira was not read again: Jira returned 502", found["reason"])
        self.assertNotIn("forge", found["reason"])
        self.assertIn("502", self.view("quest?job=1")["goals"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
