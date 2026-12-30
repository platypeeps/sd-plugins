"""The Team page's three views (sd:16162): this week's quilt, where a word helps, and cheers. The documents run on a stand-in
forge with invented people, the page's script under JavaScriptCore."""

from __future__ import annotations

import json
import re
import threading
import time
from types import SimpleNamespace
from unittest import mock

from tests.team_support import ALL, ANA, BO, CY, ROSTER, TeamCase, forge_read, login_of, messages, pull
from tests.test_team_engage import checks, own
from tests.test_team_page import TEAM, ScriptCase, document, entry

from sd_db import create_item
from sd_db.testing import patience

EVE = "eve-example"  # on no roster line
VIEWS = ("week", "word", "cheers")
#: What no view says of a person: when, since when, how many, or which place.
FIGURE = re.compile(r"(?i)\b(?:oldest|days|hours?|since|open for|count|total|rank|score|createdAt|mergedAt|age)\b|\d{4}-\d{2}-\d{2}")


def merged(number, at="2026-09-08", **over):
    return pull(number, f"Change {'abcdefgh'[number % 8]}", mergedAt=f"{at}T18:00:00Z", **over)


class ViewCase(TeamCase):
    def forge(self, **found):
        """`by_*` and `on_*` answer the searches by author and by request, `asked` the mentions, `rest` a repository's."""
        names = {"@me": "me", ANA: "ana", BO: "bo", CY: "cy"}

        def rows(query):
            who = names.get(login_of(query), "")
            kind = "on" if "requested:" in query else "asked" if "mentions:" in query else "by" if who else "rest"
            return found.get(f"{kind}_{who}" if kind in ("on", "by") else kind, [])
        self.gh.rows = rows

    def cards(self):
        return [(card["kind"], card["who"], card["title"]) for card in self.view("word")["cards"]]


class ThisWeek(ViewCase):
    def test_a_patch_is_one_change_of_this_week_and_names_the_joined_alone(self):
        self.team(roster=ROSTER.splitlines()[0])
        mine, hers, eves = merged(1, "2026-09-07"), merged(2), merged(3, "2026-09-09", author={"login": EVE})
        self.forge(by_me=[mine], by_ana=[hers], rest=[eves, hers, mine])
        found = self.view("week")
        self.assertEqual([(patch["day"], patch["who"]) for patch in found["patches"]], [("Monday", "me"), ("Tuesday", ANA), ("Wednesday", "a teammate")])
        self.assertEqual(set(found["patches"][0]), {"title", "url", "day", "who"})
        self.assertNotIn(EVE, json.dumps(found) + self.everything())
        self.assertTrue(all("merged:>=2026-09-07" in query for query in self.gh.searches))

    def test_the_operator_alone_sees_their_own_changes_and_no_door_to_a_teammate(self):
        self.team()
        self.set("team.areas", None)
        self.set("team.notion_page", "f" * 32)
        self.forge(by_me=[merged(1)])
        found = self.view("week")
        self.assertEqual((found["state"], found["alone"], len(found["patches"]), found["word"], found["publish"]), ("unset", True, 1, False, False))
        self.assertEqual({login_of(query) for query in self.gh.searches}, {"@me"})

    def test_a_week_that_was_not_read_holds_no_patches_and_the_reason(self):
        self.team()
        self.gh.broken = SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")
        found = self.view("week")
        self.assertEqual((found["state"], found["patches"]), ("down", None))
        self.assertIn("HTTP 502", found["reason"])

    def test_the_quest_stands_when_the_picture_was_not_read(self):
        self.team("wins,quest")
        self.gh.broken = SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")
        self.assertEqual(self.view("week")["state"], "down")  # no quest is set, so nothing was read
        item = create_item(self.connection, kind="task", title="Our goal", repo="/repos/team/app")
        self.set("team.quest", f"sd:{item}")
        found = self.view("week")
        self.assertEqual((found["state"], found["patches"], [goal["parts"][0]["what"] for goal in found["quest"]["goals"] or ()]), ("partial", None, ["Our goal"]))
        self.assertRegex(found["reason"], "^This week's picture was not read. .*HTTP 502")

    def test_a_feature_that_is_off_leaves_its_part_out(self):
        self.team("wins")
        self.assertIsNone(self.view("week")["quest"])
        item = create_item(self.connection, kind="task", title="Our goal", repo="/repos/team/app")
        self.set("team.quest", f"sd:{item}")
        self.set("team.features", "quest")
        found = self.view("week")
        self.assertEqual((found["patches"], found["quest"]["goals"][0]["parts"]), (None, [{"what": "Our goal", "url": f"/items/{item}", "state": "open"}]))

    def test_the_wall_is_published_from_here_once_a_page_is_set(self):
        self.team()
        self.assertFalse(self.view("week")["publish"])
        self.set("team.notion_page", "f" * 32)
        self.assertTrue(self.view("week")["publish"])
        self.set("team.features", ALL.replace("wall,", ""))
        self.assertFalse(self.view("week")["publish"])

    def test_the_goals_are_published_from_here_once_there_is_a_page_and_a_goal(self):
        self.team("quest")
        self.set("team.notion_page", "f" * 32)
        self.assertFalse(self.view("week")["quest"]["publish"])
        self.set("team.quest", "sd:99999")
        self.assertTrue(self.view("week")["quest"]["publish"])
        for key in ("team.areas", "team.notion_page"):
            self.set(key, None)
            self.assertFalse(self.view("week")["quest"]["publish"])
            self.set("team.areas", "work")

    def test_the_wall_alone_holds_its_button_and_no_quilt(self):
        self.team("wall")
        self.set("team.notion_page", "f" * 32)
        found = self.view("week")
        self.assertEqual((found["state"], found["patches"], found["quest"], found["publish"]), ("read", None, None, True))
        self.assertEqual(self.gh.searches, [])
        self.set("team.features", "wall,quest")
        found = self.view("week")
        self.assertEqual((found["patches"], found["publish"]), (None, True))
        self.set("team.areas", None)
        self.set("team.features", "wall")
        found = self.view("week")
        self.assertEqual((found["state"], found["publish"]), ("unset", False))
        self.assertIn("team.areas", found["reason"])


class WorthAWord(ViewCase):
    def test_a_card_stands_where_the_operators_work_meets_another_persons(self):
        self.team()
        ask, waits = pull(1, "Look at this"), pull(2, "Waits on Ana")
        own_ticket, hers = pull(3, "APP-7: my half"), pull(4, "Her half of APP-7")
        self.forge(on_me=[ask], by_bo=[ask], by_me=[waits, own_ticket], on_ana=[waits], by_ana=[hers], asked=[pull(5, "A question")], rest=[ask, waits, own_ticket, hers])
        self.assertEqual(self.cards(), [("review", BO, "Look at this"), ("answer", "a teammate", "A question"), ("ticket", ANA, "Her half of APP-7"), ("waits", ANA, "Waits on Ana")])
        self.assertEqual(self.view("word")["cards"][2]["about"], "APP-7")

    def test_a_shared_ticket_never_takes_the_place_of_a_request_for_the_same_change(self):
        self.team()
        one, two, asks, says = pull(1, "First"), pull(2, "APP-7 hers"), pull(5, "A question"), pull(6, "APP-7 too")
        self.forge(on_me=[one, two], by_me=[pull(3, "APP-7 mine")], by_ana=[one, two], asked=[asks, says], rest=[asks, says])
        self.assertEqual(self.cards(), [("review", ANA, "First"), ("answer", "a teammate", "A question"), ("review", ANA, "APP-7 hers"), ("answer", "a teammate", "APP-7 too")])

    def test_two_people_in_one_repository_are_the_last_card_and_a_standards_name_is_no_ticket(self):
        self.team()
        self.forge(by_me=[pull(1, "Read UTF-8")], by_ana=[pull(2, "Write UTF-8")])
        self.assertEqual(self.cards(), [("repository", ANA, "Write UTF-8")])
        self.assertEqual(self.view("word")["cards"][0]["about"], "example/app")

    def test_the_operators_own_work_alone_is_no_card(self):
        self.team()
        create_item(self.connection, kind="task", title="Held", repo="/repos/team/app")
        self.forge(by_me=[pull(1, "Mine"), pull(2, "Mine too")], rest=[pull(1, "Mine"), pull(2, "Mine too"), pull(3, "Of nobody here")])
        self.assertEqual(self.cards(), [])

    def test_a_person_with_no_roster_line_is_a_teammate(self):
        self.team(roster="")
        self.forge(on_me=[pull(1, "Eves", author={"login": EVE})], by_me=[pull(2, "APP-7 mine")], rest=[pull(3, "APP-7 theirs", author={"login": EVE})])
        self.assertEqual(self.cards(), [("review", "a teammate", "Eves"), ("ticket", "a teammate", "APP-7 theirs")])
        self.assertNotIn(EVE, json.dumps(self.view("word")) + self.everything())

    def test_a_person_is_named_by_the_features_they_joined_alone(self):
        self.team(roster=ROSTER.splitlines()[0].replace(ALL, "wall"))
        self.forge(on_me=[pull(1, "Asked")], by_ana=[pull(1, "Asked"), pull(3, "APP-7 hers")], by_me=[pull(2, "APP-7 mine")])
        self.assertEqual(self.cards(), [("review", "a teammate", "Asked"), ("ticket", ANA, "APP-7 hers")])

    def test_a_mention_names_its_author_by_the_digest_alone(self):
        """The digest alone reads the mentions and drafts, so a person who agreed to `load` is no name and no draft there. A review and a wait need either."""
        for joined, who in (("load", "a teammate"), ("digest", ANA)):
            with self.subTest(joined=joined):
                self.team("digest,load", roster=ROSTER.splitlines()[0].replace(ALL, joined))
                self.forge(on_me=[pull(1, "Asked")], asked=[pull(3, "A question")], by_ana=[pull(1, "Asked"), pull(3, "A question")], by_me=[pull(2, "Waits")], on_ana=[pull(2, "Waits")])
                forge_read._KEPT.clear()
                self.assertEqual([(each["kind"], each["who"], each["draft"]) for each in self.view("word")["cards"]],
                                 [("review", ANA, False), ("answer", who, False), ("waits", ANA, joined == "digest")])

    def test_a_draft_is_offered_only_where_the_digest_holds_one_to_press(self):
        self.team()
        self.forge(by_me=[pull(2, "Waits on Ana")], on_ana=[pull(2, "Waits on Ana")])
        self.assertTrue(self.view("word")["cards"][0]["draft"])
        shown = self.view("digest?job=1")
        self.assertIn(ANA, [each["id"] for each in shown["entries"]])
        self.assertEqual(self.push(shown, [ANA])[1]["lines"], [f"{ANA}: drafted"])
        self.assertFalse(self.view("word")["cards"][0]["draft"])
        self.team(roster=ROSTER.replace(" slack=U00000001", ""))
        self.assertFalse(self.view("word")["cards"][0]["draft"])

    def test_a_change_that_waits_on_two_people_is_a_card_for_each(self):
        self.team()
        both, one = pull(2, "Waits on both"), pull(3, "Waits on Bo")
        self.forge(by_me=[both, one], on_ana=[both], on_bo=[both, one])
        found = self.view("word")["cards"]
        self.assertEqual([(each["kind"], each["who"], each["title"], each["draft"]) for each in found],
                         [("waits", ANA, "Waits on both", True), ("waits", BO, "Waits on both", True), ("waits", BO, "Waits on Bo", True)])
        self.assertEqual(len({each["id"] for each in found}), 3)
        # A review that asks for something is the operator's turn: nobody is messaged about that change.
        self.forge(by_me=[{**both, "reviewDecision": "CHANGES_REQUESTED"}], on_ana=[both], on_bo=[both])
        forge_read._KEPT.clear()
        self.assertEqual(self.cards(), [("changes", "a teammate", "Waits on both")])

    def test_a_change_whose_review_asks_for_something_waits_on_nobody_else(self):
        self.team()
        one, two = (pull(n, f"Change {n}", reviewDecision="CHANGES_REQUESTED") for n in (2, 3))
        self.forge(by_me=[one, two], on_ana=[two])
        self.assertEqual([(each["kind"], each["title"], each["draft"]) for each in self.view("word")["cards"]], [("changes", "Change 2", False), ("changes", "Change 3", False)])

    def test_a_change_with_a_required_review_and_no_named_reviewer_is_one_card_that_names_nobody(self):
        """sd:16194: a wait the page hides reads as no wait. EVE, asked for it, is on no roster line, so nothing here tells of her."""
        needs = {"reviewDecision": "REVIEW_REQUIRED"}
        mine = [pull(1, "Needs a review", **needs), pull(2, "Draft", isDraft=True, **needs), pull(3, "Approved", reviewDecision="APPROVED"), pull(4, "No rule")]
        self.forge(by_me=mine, rest=mine)
        self.team("load", roster="")
        found = self.view("word")
        self.assertEqual([(each["kind"], each["who"], each["title"], each["draft"]) for each in found["cards"]], [("reviewer", "a teammate", "Needs a review", False)])
        self.assertEqual(found["state"], "read")
        # A reviewer who joined the wall alone is not named here either.
        self.team("load,wall", roster=ROSTER.splitlines()[0].replace(ALL, "wall"))
        self.forge(by_me=mine, on_ana=[mine[0]], rest=mine)
        forge_read._KEPT.clear()
        self.assertEqual(self.cards(), [("reviewer", "a teammate", "Needs a review")])

    def test_a_named_reviewers_card_stays_and_comes_before_one_that_names_nobody(self):
        self.team()
        old, one, two = (pull(n, title, reviewDecision="REVIEW_REQUIRED", createdAt=f"2026-09-0{n}T12:00:00Z") for n, title in ((1, "Of nobody"), (2, "Of Ana"), (3, "Of Bo")))
        self.forge(by_me=[old, one, two], on_ana=[one], on_bo=[two])
        self.assertEqual([(each["kind"], each["who"], each["title"], each["draft"]) for each in self.view("word")["cards"]],
                         [("waits", ANA, "Of Ana", True), ("waits", BO, "Of Bo", True), ("reviewer", "a teammate", "Of nobody", False)])

    def test_a_shared_ticket_or_repository_offers_the_change_and_no_draft(self):
        """The digest does not speak of either, even where one to that person is open."""
        self.team()
        asked = pull(1, "Another asks Ana")
        for mine, hers, kind in (("APP-7 mine", "APP-7 hers", "ticket"), ("Mine", "Hers", "repository")):
            self.forge(by_me=[pull(2, mine)], by_ana=[pull(3, hers)], on_ana=[asked])
            forge_read._KEPT.clear()
            with self.subTest(kind=kind):
                self.assertEqual([(each["kind"], each["who"], each["draft"]) for each in self.view("word")["cards"]], [(kind, ANA, False)])
                self.assertEqual({each["id"]: each["state"] for each in self.view("digest?job=1")["entries"]}[ANA], "open")

    def test_nobody_is_asked_for_when_the_operator_is_alone_or_the_roster_does_not_read(self):
        self.team()
        self.set("team.areas", None)
        self.assertEqual((self.view("word")["state"], self.view("word")["alone"]), ("unset", True))
        self.team(roster="login=nobody")
        found = self.view("word")
        self.assertEqual((found["state"], found["cards"]), ("partial", []))
        self.assertIn("line 1", found["reason"])
        self.assertEqual(self.gh.searches, [])

    def test_what_was_not_read_is_not_a_clear_road(self):
        self.team()
        self.gh.broken = SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")
        found = self.view("word")
        self.assertEqual((found["state"], found["cards"]), ("down", []))
        self.assertIn("HTTP 502", found["reason"])


class Cheers(ViewCase):
    def test_a_sticker_names_who_earned_it_and_no_number(self):
        self.team("badges")
        self.gh.deeds = lambda query: [own(1, commits=checks("SUCCESS"))] if " author:" in query else []
        found = self.view("cheers")
        self.assertEqual((found["thanks"], found["stickers"]["kinds"]), (None, [{"kind": "first-pass green", "who": ["me", ANA, BO, CY]}]))

    def test_a_part_that_was_not_read_says_so_beside_the_other(self):
        self.team("kudos,badges")
        self.gh.graph = lambda query: SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")
        found = self.view("cheers")
        self.assertEqual((found["state"], found["stickers"]["state"], found["thanks"]["state"]), ("read", "down", "read"))
        self.assertIn("HTTP 502", found["stickers"]["reason"])
        self.gh.broken = SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")
        forge_read._KEPT.clear()
        self.assertEqual(self.view("cheers")["state"], "down")

    def test_every_review_with_no_name_is_there_to_be_thanked(self):
        self.team("kudos")
        by_eve = {"reviews": {"totalCount": 1, "nodes": [{"author": {"__typename": "User", "login": EVE}}]}}
        self.forge(by_me=[merged(1, **by_eve), merged(2, **by_eve)])
        found = self.view("cheers")
        self.assertEqual([each["url"].rsplit("/", 1)[1] for each in found["thanks"]["nameless"]], ["1", "2"])
        self.assertNotIn(EVE, json.dumps(found))

    def test_a_plain_thanks_takes_the_operators_own_words(self):
        self.team("kudos")
        self.forge(by_ana=[merged(1)])
        thanks = self.view("cheers")["thanks"]
        self.assertEqual(len(thanks["entries"]), 1, thanks)
        ident = thanks["entries"][0]["id"]
        status, _, shown = self.post("/api/team/preview", {"texts": {ident: "My own words"}})
        self.assertEqual((status, shown["entries"][0]["text"]), (200, "My own words"))
        self.assertNotEqual(shown["key"], thanks["key"])
        pushed = self.push(shown, [ident], texts={ident: "My own words"})
        self.assertEqual(pushed[0], 202, pushed)
        self.assertIn("My own words", self.claude.runs[0][0])


class EveryView(ViewCase):
    def test_no_answer_holds_an_age_a_date_or_a_count_of_a_person(self):
        self.team()
        ask, waits = pull(1, "Look at this"), pull(2, "Waits on Ana")
        self.forge(on_me=[ask], by_bo=[ask, merged(4)], by_me=[waits], on_ana=[waits], by_ana=[merged(3), pull(6, "APP-7 a")], rest=[merged(3), merged(4)])
        self.gh.deeds = lambda query: [own(1, commits=checks("SUCCESS"))] if " author:" in query else []
        for view in VIEWS:
            found = self.view(view)
            self.assertEqual(found["state"], "read", found)
            for key in ("read", "url"):
                found = json.loads(re.sub(rf'"{key}": "[^"]*"', f'"{key}": ""', json.dumps(found)))
            for thanked in (found.get("thanks") or {}).get("entries", []):
                thanked["text"] = thanked["mark"] = ""
            with self.subTest(view=view):
                self.assertNotRegex(json.dumps(found), FIGURE)
                self.assertNotRegex(json.dumps({**found, "giving": None}), r": \d")

    def test_with_every_feature_off_nothing_is_read(self):
        self.team("")
        for view in VIEWS:
            self.assertEqual(self.view(view)["state"], "off")
        self.assertEqual(self.gh.searches, [])

    def test_the_views_that_went_have_no_answer_of_their_own(self):
        for gone in ("load", "wins", "badges"):
            self.assertEqual(self.request(f"/api/team/{gone}", headers={"Cookie": self.cookie})[0], 404)

    def test_an_old_answer_shows_at_once(self):
        self.team()
        self.forge(by_me=[merged(1)], on_me=[pull(2, "Asked")], rest=[merged(1)])
        for view in VIEWS:
            self.assertFalse(self.view(view)["refreshing"])
        self.enterContext(mock.patch.object(forge_read._module(), "time", SimpleNamespace(monotonic=lambda: time.monotonic() + 3600)))
        for view, part in (("week", "patches"), ("word", "cards")):
            found = self.view(view)
            self.assertEqual((found["state"], found["refreshing"], len(found[part])), ("read", True, 1))

        for thread in threading.enumerate():
            if thread.name.startswith("team forge "):
                thread.join(patience(20))


def patches(count, who="me"):
    return [{"title": f"Change <{n}>", "url": f"https://github.com/example/app/pull/{n}", "day": "Tuesday", "who": who} for n in range(count)]


def goal(parts, name="Quest", reason="", **totals):
    totals = {state: totals.get(state, 0) for state in ("done", "open", "blocked", "unknown")}
    return {"name": name, "reason": reason, "parts": parts, "totals": totals, "bar": f"{totals['done']} done of {sum(totals.values())}"}


def week(count=3, **over):
    return {"state": "read", "reason": "", "patches": patches(count, ANA), "alone": False, "publish": False, "word": False, "quest": None,
            "running": False, "refreshing": False, "read": "2026-09-09T12:00:00Z", **over}


def card(n, kind="review", who=ANA, **over):
    return {"id": f"{kind}:{n}", "kind": kind, "who": who, "title": f"Title <{n}>", "url": f"https://github.com/example/app/pull/{n}", "about": "APP-7", "draft": False, **over}


def word(*cards, **over):
    return {"state": "read", "reason": "", "alone": False, "cards": list(cards), "running": False, "refreshing": False, "read": "2026-09-09T12:00:00Z", **over}


class TheViews(ScriptCase):
    def test_the_page_has_three_views_and_four_small_ones_under_them(self):
        out = self.run_page("R.views = window.PAGE_VIEWS.map(v => [v.id, !!v.under]);", week())
        self.assertEqual(out["R"]["views"], [["week", False], ["word", False], ["cheers", False], ["decisions", True], ["recap", True], ["handoff", True], ["catalogue", True]])

    def test_an_old_link_opens_the_view_that_covers_it(self):
        for old, now in (("digest", "word"), ("load", "word"), ("wall", "week"), ("wins", "week"), ("quest", "week"), ("badges", "cheers"), ("kudos", "cheers")):
            for where in ({"hash": f"#view={old}"}, {"search": f"?view={old}"}):
                with self.subTest(old=old, where=where):
                    self.assertEqual(self.run_page("", week(), **where)["hash"], [f"#view={now}"])
        for kept in ({"hash": "#view=handoff"}, {"hash": "#view=week"}, {"hash": ""}, {"search": "?view=wall2"}, {"search": "?view=wall-e&item=5"}):
            with self.subTest(kept=kept):
                self.assertNotIn("hash", self.run_page("", week(), **kept))
        self.assertEqual(self.run_page("", week(), search="?view=wall&item=5")["hash"], ["#view=week"])
        out = self.run_page("location.hash = '#view=kudos'; WIN_LISTENERS.hashchange.forEach(f => f());", week())
        self.assertEqual(out["hash"], ["#view=cheers"])

    def test_a_picture_holds_72_patches_and_the_next_change_starts_a_new_one(self):
        for count, on, other, said in ((0, 0, 0, "A new picture starts"), (71, 71, 0, "What we made, sewn together"), (72, 72, 0, "The picture is whole"),
                                       (73, 1, 1, "What we made, sewn together"), (150, 6, 2, "What we made, sewn together")):
            with self.subTest(count=count):
                page = self.run_page("await view('week'); R.page = ELS.page.html;", week(count))["R"]["page"]
                quilt = page.split('<ul class="whole"')[0]
                self.assertEqual((quilt.count("data-patch="), quilt.count('class="patch gap"'), page.count("data-picture=")), (on, 72 - on, other))
                self.assertIn(said, page)
        page = self.run_page("await view('week'); await hit('page', { picture: '0' }); R.page = ELS.page.html;", week(73))["R"]["page"]
        self.assertEqual((page.count("data-patch="), 'data-picture="1"' in page), (72, True))
        self.assertIn("Every patch is in. The next change starts a new picture.", page)

    def test_a_week_that_was_not_read_whole_is_no_new_picture_and_not_every_patch(self):
        done = ("A new picture starts", "The first change that lands", "Every patch is in")
        for doc, said in ((week(0, state="partial", reason="HTTP 502"), "HTTP 502"), (week(72, state="partial", reason="HTTP 502"), "Pick one to see it"),
                          (week(0, state="unset", reason="No repository"), "No repository"), (week(0, state="unset", reason="x", alone=True), done[0]), (week(72), done[2])):
            with self.subTest(state=doc["state"], count=len(doc["patches"]), alone=doc["alone"]):
                page = self.run_page("await view('week'); R.page = ELS.page.html;", doc)["R"]["page"]
                self.assertEqual(page.count(said), 1)
                self.assertEqual(any(each in page for each in done), said in done)

    def test_a_picked_patch_says_what_when_and_who_and_a_star_stays_here(self):
        out = self.run_page("await view('week'); await hit('page', { patch: '1' }); R.page = ELS.page.html; await hit('page', { star: '' }); R.star = ELS.page.html; R.kept = STORE['sd.team.stars'];"
                            " await hit('page', { star: '' }); R.off = STORE['sd.team.stars'];", week())
        self.assertIn("<b>Change &lt;1&gt;</b>", out["R"]["page"])
        self.assertIn(f"Landed Tuesday, by {ANA}.", out["R"]["page"])
        self.assertIn('href="https://github.com/example/app/pull/1"', out["R"]["page"])
        self.assertIn("A star stays in this browser.", out["R"]["page"])
        self.assertIn("Take the star off", out["R"]["star"])
        self.assertEqual((json.loads(out["R"]["kept"]), json.loads(out["R"]["off"]), out["posts"]), (["https://github.com/example/app/pull/1"], [], []))

    def test_not_read_and_reading_are_no_empty_week(self):
        out = self.run_page("await view('week'); R.page = ELS.page.html;", week(state="down", reason="HTTP <502>", patches=None), "R.first = ELS.page.html;")
        self.assertIn('aria-busy="true"', out["R"]["first"])
        self.assertIn("Reading the week", out["R"]["first"])
        for said in ("The week was not read", "HTTP &lt;502&gt;", "It is not an empty week.", "data-again"):
            self.assertIn(said, out["R"]["page"])
        self.assertNotIn("A new picture starts", out["R"]["page"])

    def test_the_quest_without_its_picture_says_no_quiet_text(self):
        quest = {"goals": [goal([{"what": "One", "url": "", "state": "done"}], done=1)], "reason": ""}
        page = self.run_page("await view('week'); R.page = ELS.page.html;", week(state="partial", reason="HTTP 502", patches=None, quest=quest))["R"]["page"]
        self.assertIn("HTTP 502", page)
        self.assertIn('class="binding"', page)
        for quiet in ("A new picture starts", "The first change", "add wins", "Every patch"):
            self.assertNotIn(quiet, page)
        page = self.run_page("await view('week'); R.page = ELS.page.html;", week(state="unset", reason="Set team.quest.", patches=None, quest={"goals": None, "reason": "Set team.quest."}))["R"]["page"]
        self.assertEqual(page.count("Set team.quest."), 1)

    def test_the_wall_is_published_without_the_quilt(self):
        button = "Publish the team wall to Notion"
        for over, said in (({}, "add wins to team.features"), ({"quest": {"goals": [goal([])], "reason": ""}}, "Our quest"), ({"state": "down", "reason": "HTTP 502"}, "The week was not read")):
            with self.subTest(said=said):
                page = self.run_page("await view('week'); R.page = ELS.page.html;", week(patches=None, publish=True, **over))["R"]["page"]
                self.assertIn(button, page)
                self.assertIn(said, page)
        self.assertNotIn(button, self.run_page("await view('week'); R.page = ELS.page.html;", week(patches=None))["R"]["page"])

    def test_the_quilt_leads_to_a_card_until_it_is_put_aside(self):
        answers = "if (path === '/api/team/word') return [200, " + json.dumps(word(card(1))) + "];"
        out = self.run_page("await view('week'); await flush(); R.page = ELS.page.html; STORE['sd.team.aside'] = JSON.stringify({ 'review:1': new Date().toDateString() }); await view('week'); R.later = ELS.page.html;",
                            week(word=True), answers)
        self.assertEqual(["#view=word" in out["R"][key] for key in ("page", "later")], [True, False])
        self.assertEqual(out["gets"].count("/api/team/word"), 1)

    def test_the_quest_is_the_band_under_the_quilt(self):
        parts = [{"what": "One", "url": "", "state": "done"}, {"what": "Two <b>", "url": "/items/2", "state": "open"}, {"what": "Three", "url": "", "state": "unknown"}]
        page = self.run_page("await view('week'); R.page = ELS.page.html;", week(quest={"goals": [goal(parts, done=1, open=1, unknown=1)], "reason": ""}))["R"]["page"]
        self.assertIn('aria-label="Quest, 1 done of 3"', page)
        self.assertIn("<b>Quest</b>: 1 done of 3.", page)
        self.assertIn('Next: <a href="/items/2">Two &lt;b&gt;</a>.', page)
        self.assertIn("Not known: Three.", page)
        page = self.run_page("await view('week'); R.page = ELS.page.html;", week(quest={"goals": None, "reason": "Set team.quest."}))["R"]["page"]
        self.assertIn("Set team.quest.", page)

    def test_each_goal_has_its_band_or_says_why_not(self):
        goals = [goal([], "Big <b>", done=300, blocked=1, open=99), goal([], "Down", reason="Jira was not read: HTTP 502."), goal([], "Private")]
        page = self.run_page("await view('week'); R.page = ELS.page.html;", week(quest={"goals": goals, "reason": ""}))["R"]["page"]
        self.assertEqual([page.count(f'<span class="{state}">') for state in ("done", "blocked", "unknown", "open")], [30, 1, 0, 10])  # a small part keeps its place
        self.assertEqual(page.count('class="binding"'), 1)
        for said in ("<b>Big &lt;b&gt;</b>: 300 done of 400.", "<b>Down</b>: Jira was not read: HTTP 502.", "<b>Private</b>: No part of it is in a team area."):
            self.assertIn(said, page)

    def test_the_goals_are_published_by_their_own_button(self):
        quest = {"goals": [goal([], done=1)], "reason": "", "publish": True}
        out = self.run_page("await view('week'); R.page = ELS.page.html; await hit('page', { sheet: 'quest', of: 'quest' }); R.msgs = ELS.msgs.html; await press('publish');", week(quest=quest),
                            "if (path === '/api/team/quest?job=1') return [200, " + json.dumps(document([entry("quest")], feature="quest")) + "];"
                            " if (path === '/api/team/press') return [202, { run: 'r' }]; if (path === '/api/team/run') return [200, { state: 'done', lines: ['x'] }];")
        self.assertIn("Publish the team goals to Notion", out["R"]["page"])
        self.assertIn("The page Team goals", out["R"]["msgs"])
        self.assertEqual(out["posts"][0][:2], ["/api/team/press", {"feature": "quest", "mode": "publish", "key": "k" * 64, "ids": ["quest"]}])

    def test_the_wall_is_published_with_the_key_of_the_text_that_was_shown(self):
        out = self.run_page("await view('week'); R.page = ELS.page.html; await hit('page', { sheet: 'wall', of: 'wall' }); R.msgs = ELS.msgs.html; await press('publish');", week(publish=True),
                            "if (path === '/api/team/wall?job=1') return [200, " + json.dumps(document([entry("wall")], feature="wall")) + "];"
                            " if (path === '/api/team/press') return [202, { run: 'r' }]; if (path === '/api/team/run') return [200, { state: 'done', lines: ['wall: published'] }];")
        self.assertIn("Publish the team wall to Notion", out["R"]["page"])
        self.assertIn("Waiting &lt;b&gt;", out["R"]["msgs"])
        self.assertEqual([post[:2] for post in out["posts"]], [["/api/team/press", {"feature": "wall", "mode": "publish", "key": "k" * 64, "ids": ["wall"]}]])

    def test_at_most_three_cards_and_not_today_holds_until_tomorrow(self):
        body = "await view('word'); R.page = ELS.page.html; await hit('page', { later: 'review:1' }); R.put = ELS.page.html; R.kept = JSON.parse(STORE['sd.team.aside']);"
        out = self.run_page(body + " await view('week'); await view('word'); R.next = ELS.page.html; STORE['sd.team.aside'] = JSON.stringify({ 'review:1': 'yesterday' });"
                                   " await view('word'); R.day = ELS.page.html;", word(*(card(n) for n in range(1, 6))), "if (path === '/api/team/week') return [200, " + json.dumps(week()) + "];")
        self.assertEqual(re.findall(r'data-later="([^"]+)"', out["R"]["page"]), ["review:1", "review:2", "review:3"])
        self.assertIn("put aside until tomorrow, in this browser", out["R"]["put"])
        self.assertEqual((re.findall(r'data-later="([^"]+)"', out["R"]["put"]), list(out["R"]["kept"])), (["review:2", "review:3"], ["review:1"]))
        self.assertEqual(re.findall(r'data-later="([^"]+)"', out["R"]["next"]), ["review:2", "review:3", "review:4"])
        self.assertEqual(re.findall(r'data-later="([^"]+)"', out["R"]["day"]), ["review:1", "review:2", "review:3"])
        self.assertEqual(out["posts"], [])

    def test_no_card_is_a_clear_road_only_when_all_was_read(self):
        for doc, said in ((word(), "Clear road"), (word(alone=True, state="unset"), "No teammate is on this page yet"), (word(state="partial", reason="line 4"), "A card may be missing here"),
                          (word(state="down", reason="HTTP 502"), "HTTP 502")):
            page = self.run_page("await view('word'); R.page = ELS.page.html;", doc)["R"]["page"]
            self.assertIn(said, page)
            self.assertIn(doc["reason"], page)
            self.assertEqual("in anyone&#39;s way" in page or "in anyone's way" in page, not doc["reason"] and not doc["alone"])

    def test_a_change_that_waits_on_no_named_reviewer_says_so_and_offers_no_message(self):
        page = self.run_page("await view('word'); R.page = ELS.page.html;", word(card(1, "reviewer", "a teammate")))["R"]["page"]
        self.assertIn("Your change waits on a reviewer", page)
        self.assertIn("Open the change", page)
        for never in ("Clear road", "teammate", "data-sheet"):
            self.assertNotIn(never, page)

    def test_the_draft_for_one_person_shows_its_text_and_sends_that_one_alone(self):
        out = self.run_page("await view('word'); R.page = ELS.page.html; await hit('page', { sheet: 'digest', of: '" + ANA + "' }); R.msgs = ELS.msgs.html; R.head = ELS['out-h'].textContent; R.acts = ELS.acts.html; await press('draft');",
                            word(card(1, "waits", draft=True), card(2)),
                            "if (path === '/api/team/digest?job=1') return [200, " + json.dumps(document([entry(ANA), entry(BO)])) + "];"
                            " if (path === '/api/team/press') return [202, { run: 'r' }]; if (path === '/api/team/run') return [200, { state: 'done', lines: ['drafted'] }];")
        self.assertIn(f"Message {ANA}", out["R"]["page"])
        self.assertIn("Open the change", out["R"]["page"])
        self.assertEqual(out["R"]["page"].count("/pull/2"), 1, "a card with no draft holds its link once")
        self.assertEqual(out["R"]["head"], f"A word to {ANA}")
        self.assertEqual((out["R"]["msgs"].count("<li>"), "to the Slack member U00000001" in out["R"]["msgs"]), (1, True))
        self.assertNotIn('data-mode="send"', out["R"]["acts"])
        self.assertEqual([post[1] for post in out["posts"]], [{"feature": "digest", "mode": "draft", "key": "k" * 64, "ids": [ANA]}])

    #: Where a press can start: the view, the feature it presses, the message, the press, and where to look for a lost one.
    PLACES = (("word", "digest", ANA, "draft", "in Slack"), ("cheers", "kudos", ANA, "draft", "in Slack"), ("week", "wall", "wall", "publish", "in Notion"),
              ("recap", "recap", "channel", "draft", "in Slack"), ("decisions", "decisions", "app", "publish", "in Notion"), ("handoff", "handoff", "ticket", "send", "on the ticket"))

    def press_twice(self, view, feature, ident, first, then, body, answer="[202, { run: 'r' }]"):
        """`body` in `view`, whose message is `first` until a press was posted and `then` after it; `answer` is the first press's."""
        shown = [document([each], feature=feature, key=key * 64, gives=False, send=feature == "handoff", nameless=[], item=5, text="Built", ticket=None) for key, each in (("o", first), ("n", then))]
        page = {"word": word(card(1, "waits", draft=True)), "cheers": {**word(), "stickers": None}, "week": week(publish=True)}.get(view, {})
        reopen = f"await hit('page', {{ sheet: '{feature}', of: '{ident}' }});" if view in ("word", "week") else ""
        return self.run_page(f"const reopen = async () => {{ {reopen} }}; await view('{view}'); await reopen(); {body}", page,
                             f"const now = {json.dumps(shown)}[Math.min(OUT.posts.length, 1)]; if (path === '/api/team/press') return OUT.posts.length === 1 ? {answer} : [202, {{ run: 'r' }}];"
                             " if (path === '/api/team/run') return [200, { state: 'done', lines: ['the run ended'] }]; if (path === '/api/team/cheers') return [200, { ...DOC, thanks: now }];"
                             f" if (path.startsWith('/api/team/{feature}')) return [200, now];", search="?item=5" if view == "handoff" else "")

    def test_a_message_with_no_known_end_waits_for_a_tick_in_every_place(self):
        """The first press may have delivered it. A tick holds for that attempt alone."""
        for view, feature, ident, mode, look in self.PLACES:
            with self.subTest(view=view):
                out = self.press_twice(view, feature, ident, *(entry(ident, "unknown", was={"state": "unknown", "at": at}) for at in "12"),
                                       f"const at = () => [ELS.msgs.html.includes('checkbox'), ELS.msgs.html.includes(' checked'), ELS.acts.html.includes('data-mode=\"{mode}\" disabled'), OUT.posts.length];"
                                       f" R.said = ELS.msgs.html; R.first = at(); await press('{mode}'); R.pressed = at(); if (R.pressed[0]) tick(0, true); R.ticked = at();"
                                       f" await press('{mode}'); await reopen(); R.again = at(); await press('{mode}'); R.last = at();")
                self.assertEqual({**out["R"], "said": ""}, {"said": "", "first": [True, False, True, 0], "pressed": [True, False, True, 0], "ticked": [True, True, False, 0],
                                                            "again": [True, False, True, 1], "last": [True, False, True, 1]})
                self.assertIn(f"Look {look} before you tick it.", out["R"]["said"])

    def test_every_place_recovers_from_a_press_that_delivered_nothing(self):
        """The steps of one press in the design: refused, never started, not delivered, or no answer. The next press takes what is there now."""
        for view, feature, ident, mode, _ in self.PLACES:
            for end, answer, said in (("changed", "[409, { error: 'The messages changed' }]", "The messages changed"), ("not started", "[500, { error: 'No thread' }]", "No thread"),
                                      ("not delivered", "[202, { run: 'r' }]", "the run ended"), ("no answer", "[202, new Error('cut')]", "the run ended")):
                with self.subTest(view=view, end=end):
                    # A changed message is read again and shown where the press was: nobody opens it a second time.
                    out = self.press_twice(view, feature, ident, entry(ident), entry(ident, text="Now"), f"await press('{mode}'); R.said = ELS.said.textContent; {'' if end == 'changed' else 'await reopen();'}"
                                           f" R.free = ELS.acts.html.includes('data-mode=\"{mode}\">'); await press('{mode}');", answer)
                    kept = end == "not started" and view not in ("word", "week")  # no mark is held, so the same batch goes
                    self.assertIn(said, out["R"]["said"])
                    self.assertEqual((out["R"]["free"], [(post[1]["key"][0], post[1]["ids"]) for post in out["posts"]]), (True, [("o", [ident]), ("o" if kept else "n", [ident])]))

    def test_a_message_that_was_not_read_again_says_that_and_not_the_press_before(self):
        read = json.dumps(document([entry(ANA)]))
        for again, said in (("[502, { error: 'The forge is away' }]", "The forge is away"), ("[200, " + json.dumps(document([])) + "]", "Nothing waits there any more."),
                            (f"[200, {read}]", "The messages changed")):
            with self.subTest(said=said):
                out = self.run_page("await view('word'); await hit('page', { sheet: 'digest', of: '" + ANA + "' }); await press('draft'); R.said = ELS.said.textContent;", word(card(1, "waits", draft=True)),
                                    f"if (path === '/api/team/press') return [409, {{ error: 'The messages changed' }}]; if (path.startsWith('/api/team/digest')) return OUT.posts.length ? {again} : [200, {read}];")
                self.assertEqual(out["R"]["said"], said)

    def test_a_tick_on_a_thanks_does_not_hold_for_other_points(self):
        shown = [entry(ANA, "unknown", was={"state": "unknown", "at": "1"}, points=points) for points in (10, 50)]
        out = self.run_page("await view('cheers'); tick(0, true); R.ten = ELS.msgs.html.includes(' checked'); DOC = " + json.dumps({**word(), "stickers": None, "thanks": document(shown[1:], gives=False, nameless=[])})
                            + "; window.PAGE_AGAIN.run(); await flush(); await flush(); R.fifty = ELS.msgs.html.includes(' checked');",
                            {**word(), "stickers": None, "thanks": document(shown[:1], gives=False, nameless=[])})
        self.assertEqual(out["R"], {"ten": True, "fifty": False})

    def test_what_this_browser_kept_in_another_shape_stops_no_view(self):
        for kept in ("5", "true", '"x"', "{}", "[1]", "null", "{"):
            with self.subTest(kept=kept):
                script = "await view('week'); await hit('page', { patch: '1' }); await hit('page', { star: '' }); R.stars = STORE['sd.team.stars']; await view('word'); await hit('page', { later: 'review:1' }); R.page = ELS.page.html;"
                out = self.run_page(script, week(), f"if (path === '/api/team/word') return [200, {json.dumps(word(card(1)))}];", store={"sd.team.stars": kept, "sd.team.aside": kept})
                self.assertEqual(json.loads(out["R"]["stars"]), ["https://github.com/example/app/pull/1"])
                self.assertIn("put aside until tomorrow", out["R"]["page"])

    def test_a_sticker_says_who_on_a_press(self):
        doc = {**word(), "thanks": None, "stickers": {"state": "read", "reason": "", "kinds": [{"kind": "first-pass green", "who": ["me", ANA, BO]}, {"kind": "net lines deleted", "who": [BO]}]}}
        out = self.run_page("await view('cheers'); R.before = ELS.stickers.html; await hit('stickers', { sticker: 'first-pass green' }); R.after = ELS.stickers.html;", doc)
        self.assertEqual(out["R"]["before"].count("data-sticker="), 2)
        self.assertNotIn(ANA, out["R"]["before"])
        self.assertIn(f"Thanks to you, {ANA} and {BO}", out["R"]["after"])

    def test_one_thanks_shows_at_a_time_and_another_on_a_press(self):
        thanks = document([entry(f"{ANA}:example/app#1"), entry(f"{BO}:example/app#2")], feature="kudos", gives=False, nameless=[])
        out = self.run_page("await view('cheers'); R.one = ELS.msgs.html; R.acts = ELS.acts.html; await hit('acts', { next: '' }); R.two = ELS.msgs.html; await press('draft');",
                            {**word(), "thanks": thanks, "stickers": None}, "if (path === '/api/team/press') return [202, { run: 'r' }]; if (path === '/api/team/run') return [200, { state: 'done', lines: ['x'] }];")
        self.assertEqual((out["R"]["one"].count("<li>"), out["R"]["two"].count("<li>")), (1, 1))
        self.assertIn(f"Thank {ANA}", out["R"]["acts"])
        self.assertIn("example/app#2", out["R"]["two"].replace("&#35;", "#"))
        self.assertEqual(out["posts"][0][1]["ids"], [f"{BO}:example/app#2"])

    def test_another_goes_through_the_named_thanks_and_then_the_others(self):
        thanks = document([entry(f"{ANA}:example/app#1"), entry(f"{BO}:example/app#2")], feature="kudos", gives=False,
                          nameless=[{"what": f"A review of example/app#{n}", "url": f"https://github.com/example/app/pull/{n}"} for n in (8, 9)])
        step = "R.seen.push([ELS.msgs.html.match(/#[12]|example-app-[12]/) || ELS.msgs.html, ELS.page.html, ELS.acts.html, ELS.out.hidden]);"
        out = self.run_page("await view('cheers'); R.seen = []; " + step + "await hit('acts', { next: '' }); " + step + "await hit('acts', { next: '' }); " + step
                            + "await hit('page', { next: '' }); " + step + "await hit('page', { next: '' }); " + step, {**word(), "thanks": thanks, "stickers": None})
        seen = out["R"]["seen"]
        self.assertEqual([hidden for *_, hidden in seen], [False, False, True, True, False])
        self.assertEqual([re.findall(r"/pull/(\d)", page) for _, page, _, _ in seen], [[], [], ["8"], ["9"], []])
        # One "Show another" at a time, where the thanks is.
        self.assertEqual([(page.count("data-next"), acts.count("data-next")) for _, page, acts, _ in seen], [(0, 1), (0, 1), (1, 0), (1, 0), (0, 1)])
        self.assertNotRegex(" ".join(page for _, page, _, _ in seen), r"\d of \d")
        only = {**thanks, "entries": [], "nameless": thanks["nameless"][:1]}
        self.assertNotIn("data-next", self.run_page("await view('cheers'); R.page = ELS.page.html;", {**word(), "thanks": only, "stickers": None})["R"]["page"])

    def test_every_thanks_is_said_only_when_all_was_read(self):
        none = document([], feature="kudos", gives=False, nameless=[])
        for doc, thanks, said in (({}, none, "Every thanks is said."), ({"state": "partial", "reason": "not read again"}, none, "not read again"), ({}, {**none, "state": "down", "reason": "HTTP 502"}, "HTTP 502")):
            with self.subTest(said=said):
                page = self.run_page("await view('cheers'); R.page = ELS.page.html;", {**word(**doc), "thanks": thanks, "stickers": None})["R"]["page"]
                self.assertIn(said, page)
                self.assertEqual("Every thanks" in page, said == "Every thanks is said.")

    def test_a_small_page_that_was_not_read_whole_is_not_empty(self):
        for state, reason, said in (("partial", "not read again", "not read again"), ("read", "", "Nothing merged.")):
            rows = self.run_page("await view('recap'); R.rows = ELS.rows.html;", document([], feature="recap", state=state, reason=reason))["R"]["rows"]
            self.assertEqual((said in rows, "Nothing merged." in rows), (True, state == "read"))

    def test_stickers_that_were_not_read_whole_are_not_no_stickers(self):
        none = {"state": "read", "reason": "", "kinds": []}
        for doc, stickers, said in (({}, {**none, "state": "down", "reason": "HTTP 502"}, "HTTP 502"), ({}, {**none, "state": "partial", "reason": "line 4"}, "line 4"),
                                    ({}, {**none, "state": "unset", "reason": "No repository"}, "No repository"), ({"state": "partial", "reason": "not read again"}, none, "not read again"),
                                    ({}, none, "No sticker last week")):
            with self.subTest(said=said):
                page = self.run_page("await view('cheers'); R.page = ELS.stickers.html;", {**word(**doc), "thanks": None, "stickers": stickers})["R"]["page"]
                self.assertIn(said, page)
                self.assertEqual("No sticker" in page, said == "No sticker last week")

    def test_the_policy_of_the_page_meets_no_inline_style(self):
        for name in ("team.html", "static/team.js"):
            self.assertNotRegex((TEAM / "pages" / name).read_text(encoding="utf-8"), r"style=|innerHTML|on(?:click|input)=")
