"""The Team plugin's gate and forge read (sd:15871): who is in, whose repositories are read, and an answer that is not whole."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
import traceback
from types import SimpleNamespace
from unittest import mock

from tests.team_support import ALL, ANA, BO, CY, ROSTER, SLUG, TeamCase, forge_read, login_of, messages, optin, pull
from tests.test_pages import ROOT

from sd_db import upsert_repo
from sd_db.testing import patience

#: The features with a document of their own: the others feed a view (tests/test_team_views.py).
VIEWS = ("digest", "recap", "handoff", "kudos", "decisions", "wall", "quest", "catalogue")


class TheGate(TeamCase):
    def test_with_every_key_unset_nothing_is_read_or_sent(self):
        self.set("team.roster", ROSTER)
        self.set("team.areas", "work")
        for view in VIEWS:
            found = self.view(view)
            self.assertEqual((found["state"], found["rows"], found["entries"], found["key"]), ("off", [], [], ""))
        self.assertEqual((self.gh.searches, self.claude.runs, self.tickets.posts, self.marks()), ([], [], [], {}))

    def test_a_feature_with_no_team_area_reads_the_operator_alone(self):
        self.team()
        self.set("team.areas", None)
        self.gh.rows = lambda query: [pull(1, "Mine", "someone/else")]
        for view in ("digest", "recap", "kudos", "wall"):
            found = self.view(view)
            self.assertEqual((found["state"], found["entries"]), ("unset", []))
            self.assertIn("team.areas", found["reason"])
        self.assertEqual({login_of(query) for query in self.gh.searches}, {"@me"})
        self.assertFalse([query for query in self.gh.searches if "user:" in query or "repo:" in query])
        self.assertEqual(self.view("wall")["rows"][0]["what"], "Mine (someone/else#1)")

    def test_a_person_without_the_feature_is_absent_from_its_view(self):
        self.team(roster=f"login={ANA} features=recap agreed=2026-09-01 how=yes slack=U00000001")
        self.assertEqual(self.view("digest")["entries"], [])
        self.assertNotIn(ANA, " ".join(self.gh.searches))
        self.assertEqual([who["login"] for who in optin.people(self.connection, "recap")], ["@me", ANA])

    def test_a_deleted_roster_line_removes_the_person_from_the_next_read(self):
        self.team()
        self.gh.rows = lambda query: [pull(1, "Hers")] if login_of(query) == ANA else []
        self.assertIn(ANA, json.dumps(self.view("digest")))
        self.set("team.roster", "\n".join(ROSTER.splitlines()[1:]))
        self.assertNotIn(ANA, json.dumps(self.view("digest")))
        self.assertNotIn(ANA, repr(forge_read._KEPT))

    def test_the_last_person_who_leaves_is_gone_from_memory_in_every_view(self):
        hers = pull(1, "Hers", mergedAt="2026-09-08T12:00:00Z")
        hers["reviews"] = {"totalCount": 1, "nodes": [{"author": {"__typename": "User", "login": ANA}}]}
        for left, key, value in (("no line", "team.roster", ""), ("no roster that reads", "team.roster", "login=nobody"), ("no area", "team.areas", "")):
            for view in ("digest", "kudos", "recap", "wall", "week", "cheers", "word"):
                with self.subTest(left=left, view=view):
                    self.team(roster=ROSTER.splitlines()[0])
                    forge_read._KEPT.clear()
                    self.gh.rows = lambda query: [hers]
                    self.view(view)
                    self.assertIn(ANA, repr(forge_read._KEPT))
                    self.set(key, value)
                    self.gh.rows = lambda query: []
                    self.assertNotIn(ANA, json.dumps(self.view(view)))
                    # Left out: who reviewed the operator's own changes, on the roster or not, and the badges a recap read, which Cheers reads again.
                    out = {"kudos": "reviewed", "cheers": "reviewed", "recap": "badges"}.get(view) if left == "no line" or view == "recap" else None
                    self.assertNotIn(ANA, repr({name: held for name, held in forge_read._KEPT.items() if name != out}))

    def test_an_unreadable_roster_is_everybody_else_out(self):
        self.team(roster=ROSTER + "\nlogin=dee-example features=digest")
        found = self.view("digest")
        self.assertEqual((found["state"], found["entries"]), ("partial", []))
        self.assertIn("line 4", found["reason"])
        self.view("wall")
        self.assertEqual({login_of(query) for query in self.gh.searches}, {"@me"})
        self.assertEqual(optin.repositories(self.connection, "digest"), frozenset())

    def test_a_roster_line_without_agreement_does_not_save(self):
        good = ROSTER.splitlines()[0]
        self.assertEqual(optin.problems(f"# who agreed\n\n{good}"), [])
        for line, said in ((f"login={ANA} features=digest how=yes", "agreed"), (f"login={ANA} features=digest agreed=2026-02-30 how=yes", "agreed"),
                           (f"login={ANA} features=digest agreed=2026-09-01", "how"), (f"login={ANA} features=walls agreed=2026-09-01 how=yes", "features"),
                           (f"login={ANA} features= agreed=2026-09-01 how=yes", "features"), (f"{good} slack=general", "each once"),
                           (f"login={ANA} features=digest agreed=2026-09-01 how=yes slack=general", "slack"),
                           (f"login={ANA} features=digest agreed=2026-09-01 how=yes team=x", "team"), ("ana said yes", "login="),
                           ("login=ticket features=digest agreed=2026-09-01 how=yes", "login"), (f"{good}\n{good}", "line 2")):
            with self.subTest(line=line):
                problems = optin.problems(line)
                self.assertEqual(len(problems), 1)
                self.assertIn(said, problems[0])

    def test_the_team_areas_refuse_home_hoa_and_personal(self):
        pattern = json.loads((ROOT / "team" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]["areas"]["pattern"]
        for value in ("work", "work, homelab", "hoa-tools"):
            self.assertTrue(re.fullmatch(pattern, value), value)
        for value in ("home", "work,hoa", "personal , work", "work, personal", "", "work,"):
            self.assertFalse(re.fullmatch(pattern, value), value)
        self.team()
        self.set("team.areas", "personal,home,hoa")
        self.assertEqual(optin.areas(self.connection), frozenset())
        self.assertEqual(self.view("digest")["state"], "unset")

    def test_a_row_of_an_area_off_the_list_or_unknown_never_leaves(self):
        self.team()
        self.gh.rows = lambda query: [pull(1, "Team work", "Example/app"), pull(2, "Private work", "example/site"), pull(3, "Unknown work", "example/other")]
        for view in ("digest", "wall"):  # an item of another area: tests/test_team_work.py
            found = json.dumps(self.view(view))
            self.assertIn("Team work", found)
            for private in ("Private", "private", "Unknown"):
                self.assertNotIn(private, found)

    def test_a_repository_with_one_checkout_outside_the_areas_is_not_the_teams(self):
        self.team()
        self.assertEqual(optin.repositories(self.connection, "digest"), {SLUG})
        upsert_repo(self.connection, "/repos/own/app", remote="https://github.com/example/app")
        self.assertEqual(optin.repositories(self.connection, "digest"), frozenset())


class TheForgeRead(TeamCase):
    def test_a_failed_forge_read_is_unknown_and_builds_no_digest(self):
        self.team()
        whole = {"issueCount": 1, "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [pull(1)]}

        def answer(**over):
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"data": {"search": {**whole, **over}}}))

        for name, broken in (("failed", SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")), ("absent", FileNotFoundError("gh")),
                             ("slow", subprocess.TimeoutExpired("gh", 30)), ("no json", SimpleNamespace(returncode=0, stdout="<html>", stderr="")),
                             ("a list", SimpleNamespace(returncode=0, stdout="[]", stderr="")), ("a null", answer(nodes=[None])),
                             ("a field gone", answer(nodes=[{**pull(1), "title": None}])), ("another link", answer(nodes=[{**pull(1), "url": "javascript:x"}])),
                             ("cut", answer(issueCount=1001)), ("short", answer(issueCount=2)),
                             ("no cursor", answer(pageInfo={"hasNextPage": True, "endCursor": None})),
                             ("errors", SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"errors": [{}], "data": {"search": whole}})))):
            for view in ("digest", "recap", "kudos", "wall"):
                with self.subTest(name=name, view=view):
                    self.gh.broken = broken
                    found = self.view(view)
                    self.assertEqual((found["state"], found["rows"], found["entries"], found["key"]), ("down", [], [], ""))
                    self.assertIn("not read", found["reason"])
        self.assertEqual(self.marks(), {})

    def test_an_answer_is_read_page_by_page_and_kept_for_ten_minutes(self):
        pages = [{"issueCount": 2, "pageInfo": {"hasNextPage": True, "endCursor": "next"}, "nodes": [pull(1)]},
                 {"issueCount": 2, "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [pull(2)]}]
        self.gh.run = lambda argv, **_: self.gh.argvs.append(argv) or SimpleNamespace(
            returncode=0, stderr="", stdout=json.dumps({"data": {"search": pages[len(self.gh.argvs) - 1]}}))
        for _ in range(2):
            self.assertEqual([row["number"] for row in forge_read.read("digest", {"x": "is:pr"})["x"]], [1, 2])
        self.assertEqual([("after=next" in argv) for argv in self.gh.argvs], [False, True])
        self.assertEqual([("n=100" in argv) for argv in self.gh.argvs], [True, True])

    def test_a_pull_request_on_two_pages_never_hides_one_that_is_missing(self):
        """sd:16711: A then A counted as the two the forge named. Each query asks the address that tells them apart."""
        who = "ana-example"
        reads = {"list": lambda: forge_read.read("digest", {"x": "is:pr"})["x"], "reviewers": lambda: forge_read.reviewed({"x": "is:pr"})["x"],
                 "own": lambda: forge_read.deeds({who: "is:pr"}, {})[0][who], "reviews": lambda: forge_read.deeds({}, {who: "is:pr"})[1][who]}
        for name, read in reads.items():
            for numbers, said in (((1, 1), "the forge gave 1 of 2 pull requests"), ((1, 2), 2), ((1, 2, 1), 2)):
                with self.subTest(name=name, numbers=numbers):
                    forge_read._KEPT.clear()
                    left = list(numbers)

                    def run(argv, **_):
                        if not any(each.startswith("q=") for each in argv):
                            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"data": {"viewer": {"login": who}}}))
                        self.assertRegex(next(each for each in argv if each.startswith("query=")), r"\burl\b")
                        node = pull(left.pop(0), mergedAt="2026-09-02T12:00:00Z", body="", additions=1, deletions=1, timelineItems={"nodes": []},
                                    commits={"totalCount": 1, "nodes": [{"commit": {"statusCheckRollup": None}}]})
                        found = {"issueCount": 2, "pageInfo": {"hasNextPage": bool(left), "endCursor": "next"}, "nodes": [node]}
                        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"data": {"search": found}}))

                    self.gh.run = run
                    if isinstance(said, int):
                        self.assertEqual(len(read()), said)
                    else:
                        with self.assertRaisesRegex(forge_read.Unread, said):
                            read()

    def test_a_search_that_repeats_one_page_without_end_stops_at_the_bound(self):
        page = {"issueCount": 2, "pageInfo": {"hasNextPage": True, "endCursor": "next"}, "nodes": [pull(1)] * 100}
        self.gh.run = lambda argv, **_: self.gh.argvs.append(argv) or SimpleNamespace(
            returncode=0, stderr="", stdout=json.dumps({"data": {"search": page}}))
        with self.assertRaisesRegex(forge_read.Unread, "cut the answer short"):
            forge_read.read("digest", {"x": "is:pr"})
        self.assertEqual(len(self.gh.argvs), 11)

    def test_a_list_asks_only_the_fields_its_feature_reads(self):
        self.team()
        slow = {"mergeable", "mergeStateStatus", "commits", "reviews", "reviewDecision", "isDraft"}
        for view, more in (("digest", set()), ("recap", set()), ("week", set()), ("kudos", set()), ("word", {"reviewDecision", "isDraft"}),
                           ("wall", {"reviewDecision", "isDraft", "mergeable", "commits"})):
            with self.subTest(view=view):
                self.gh.argvs.clear()
                self.assertEqual(self.view(view)["state"], "read")
                lists = [" ".join(argv) for argv in self.gh.argvs if re.search(r"\btitle\b", " ".join(argv)) and "deletions" not in " ".join(argv)]
                self.assertTrue(lists)
                for argv in lists:
                    self.assertEqual({field for field in slow if re.search(rf"\b{field}\b", argv)}, more)
                    # sd:16135: the forge gives up after 10 seconds, and 100 pull requests with their merge state took longer.
                    self.assertIn("n=25" if view == "wall" else "n=100", argv)

    def test_a_badge_reads_a_persons_own_work_in_pages_of_fifty(self):
        self.team()
        self.assertEqual(self.view("cheers")["state"], "read")
        sizes = {each for argv in self.gh.argvs if "deletions" in " ".join(argv) for each in argv if each.startswith("n=")}
        self.assertEqual(sizes, {"n=50"})

    def test_a_field_that_was_asked_and_is_gone_is_no_answer(self):
        self.team()
        for view, field in (("kudos", "mergedAt"), ("word", "isDraft"), ("word", "reviewDecision"), ("wall", "mergeable"), ("wall", "commits")):
            with self.subTest(view=view, field=field):
                forge_read._KEPT.clear()
                self.gh.rows = lambda query, gone=field: [{key: value for key, value in pull(1).items() if key != gone}]
                self.assertEqual(self.view(view)["state"], "down")

    def first_reads(self, *questions):
        """A first read of each question, each in a thread of its own and begun once the one before it waits: `(outcomes, end)`."""
        outcomes, threads = [None] * len(questions), []

        def reads(thread):
            """Whether the thread is in the first read, as the one that asks or one that waits."""
            return any(frame.f_code.co_name == "_begin" for frame, _ in traceback.walk_stack(sys._current_frames().get(thread.ident)))

        def read(at, searches):
            try:
                outcomes[at] = forge_read.read("digest", searches)
            except Exception as error:  # noqa: BLE001 - the test looks at it
                outcomes[at] = error

        def end():
            for thread in threads:
                thread.join(patience(20))
            return outcomes
        for at, searches in enumerate(questions):
            threads.append(threading.Thread(target=read, args=(at, searches), daemon=True))
            threads[-1].start()
            deadline = time.monotonic() + patience(1)
            while threads[-1].is_alive() and not reads(threads[-1]) and time.monotonic() < deadline:
                time.sleep(0.01)
        return end

    def test_two_first_reads_at_once_ask_the_forge_once(self):
        forge = self.held([pull(1)])
        end = self.first_reads({"x": "is:pr"}, {"x": "is:pr"})
        forge.go()
        self.assertEqual([[row["number"] for row in found["x"]] for found in end()], [[1], [1]])
        self.assertEqual(self.gh.searches, ["is:pr"])

    def test_a_first_read_that_fails_fails_for_each_that_waits_and_the_next_asks_again(self):
        go = threading.Event()
        with mock.patch.object(forge_read._module(), "_ask", side_effect=lambda *_: go.wait(patience(5)) and (_ for _ in ()).throw(forge_read.Unread("gh: HTTP 502"))) as ask:
            end = self.first_reads({"x": "is:pr"}, {"x": "is:pr"})
            go.set()
            self.assertEqual([str(each) for each in end()], ["gh: HTTP 502"] * 2)
            self.assertEqual(ask.call_count, 1)
        self.gh.rows = lambda query: [pull(1)]
        self.assertEqual([row["number"] for row in forge_read.read("digest", {"x": "is:pr"})["x"]], [1])

    def test_a_first_read_of_an_old_question_does_not_bring_back_a_person_who_left(self):
        go = threading.Event()
        self.gh.rows = lambda query: (go.wait(patience(5)) if ANA in query else True) and [pull(1)]
        end = self.first_reads({ANA: f"author:{ANA}"}, {BO: f"author:{BO}"})
        go.set()
        self.assertEqual([list(found) for found in end()], [[ANA], [BO]])
        self.assertNotIn(ANA, repr(forge_read._KEPT))

    def test_a_kept_answer_says_when_it_was_read(self):
        self.team()
        first = self.view("digest")["read"]
        time.sleep(1.1)  # the clock counts whole seconds
        self.assertEqual(self.view("digest")["read"], first)
        self.assertGreater(self.view("handoff")["read"], first)

    def later(self, seconds):
        """The plugin's clock, `seconds` ahead of the real one."""
        self.enterContext(mock.patch.object(forge_read._module(), "time", SimpleNamespace(monotonic=lambda: time.monotonic() + seconds)))

    def held(self, rows):
        """The forge answers `rows` once the event is set. Every refresh ends before the stand-ins go."""
        go = threading.Event()
        self.gh.rows = lambda query: go.wait(patience(5)) and rows or rows

        def ended():
            go.set()
            for thread in threading.enumerate():
                if thread.name.startswith("team forge "):
                    thread.join(patience(20))
        self.addCleanup(ended)
        return SimpleNamespace(go=go.set, ended=ended)

    def test_an_old_answer_shows_at_once_and_one_refresh_replaces_it(self):
        self.team()
        self.gh.rows = lambda query: [pull(1, "Old")]
        for view in ("wall", "digest", "recap"):
            with self.subTest(view=view):
                first = self.view(view)
                self.assertFalse(first["refreshing"])
        self.later(3600)
        asked, forge = len(self.gh.searches), self.held([pull(1, "New")])
        old = self.view("wall")
        self.assertIn("Old", json.dumps(old["rows"]))
        self.assertEqual((old["state"], old["refreshing"]), ("read", True))
        forge.go()
        new = self.view("wall")  # it waits for the refresh that runs
        self.assertIn("New", json.dumps(new["rows"]))
        self.assertNotIn("Old", json.dumps(new["rows"]))
        self.assertEqual((new["state"], new["refreshing"]), ("read", False))
        self.assertGreaterEqual(new["read"], old["read"])
        again = self.gh.searches[asked:]
        self.assertEqual(len(again), len(set(again)))

    def test_a_refresh_that_failed_keeps_the_answer_and_says_why(self):
        self.team()
        self.gh.rows = lambda query: [pull(1, "Old")]
        self.view("wall")
        self.later(3600)
        self.gh.broken = SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")
        self.view("wall")
        found, asked = self.view("wall"), len(self.gh.searches)
        self.assertIn("Old", json.dumps(found["rows"]))
        self.assertEqual((found["state"], found["refreshing"]), ("partial", False))
        self.assertIn("not read again: gh: HTTP 502", found["reason"])
        self.assertFalse(self.view("wall")["refreshing"])
        self.assertEqual(len(self.gh.searches), asked)  # a forge that fails is not asked at each look
        self.gh.broken = None
        self.later(7200)
        self.assertTrue(self.view("wall")["refreshing"])
        self.assertEqual(self.view("wall")["state"], "read")

    def test_a_press_and_a_job_never_take_an_old_answer(self):
        self.team()
        self.gh.rows = lambda query: [pull(1, "Old")]
        self.view("digest")
        self.later(3600)
        self.gh.broken = SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502")
        shown = self.view("digest")
        status, answer = self.push(shown, [ANA])
        self.assertEqual(status, 409, answer)
        self.assertIn("HTTP 502", json.dumps(answer))
        self.assertEqual(self.view("digest?job=1")["state"], "down")
        self.gh.broken, self.gh.rows = None, lambda query: [pull(1, "New")]
        self.assertIn("New", json.dumps(self.view("digest?job=1")["entries"]))
        self.assertEqual(self.push(shown, [ANA])[0], 409)
        self.assertEqual((self.claude.runs, self.marks()), ([], {}))

    def test_a_refresh_does_not_bring_back_a_person_who_left(self):
        self.team()
        self.gh.rows = lambda query: [pull(1)]
        self.view("digest")
        self.later(3600)
        forge = self.held([pull(1)])
        self.assertTrue(self.view("digest")["refreshing"])
        self.set("team.roster", "\n".join(ROSTER.splitlines()[1:]))
        forge.go()
        self.assertNotIn(ANA, json.dumps(self.view("digest")))
        forge.ended()
        self.assertNotIn(ANA, repr(forge_read._KEPT))

    def test_a_fault_of_the_code_is_no_state_of_the_settings(self):
        self.team()
        self.gh.rows = lambda query: [pull(1)]
        with mock.patch.object(messages._module(), "name", side_effect=KeyError("title")):
            status, _, body = self.request("/api/team/digest", headers={"Cookie": self.cookie})
        self.assertEqual(status, 500, body)

    def test_no_query_asks_the_forge_for_a_login(self):
        self.assertNotRegex(f"{forge_read.QUERY} {forge_read.MORE}", r"login|author|requestedReviewer")

    def test_a_title_stays_text(self):
        for title, said in (("<!channel> look", "‹!channel› look"), ("[x](https://evil.example.test)", "[x] (https://evil.example.test)"),
                            ("two\nlines\x00\u202e", "two lines"), ("ping @ana-example", "ping @\u200bana-example"), ("x" * 400, "x" * 159 + "…"),
                            ("Größe 日本", "Größe 日本"), ("", "")):
            self.assertEqual(messages.line(title), said)

    def test_the_features_named_in_the_manifest_are_the_gates(self):
        config = json.loads((ROOT / "team" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]
        for key, names in (("features", optin.FEATURES), ("send", optin.SENDS)):
            self.assertTrue(re.fullmatch(config[key]["pattern"], ", ".join(names)))
            self.assertFalse(re.fullmatch(config[key]["pattern"], "digests"))
        self.assertFalse(re.fullmatch(config["send"]["pattern"], "catalogue"))
        self.assertFalse(re.fullmatch(config["send"]["pattern"], "wall"))
        self.assertEqual(set(ALL.split(",")), set(optin.FEATURES))
        self.assertEqual((BO, CY), tuple(who["login"] for who in optin.parse(ROSTER)[0][1:]))
