"""The Team plugin's gate and forge read (sd:15871): who is in, whose repositories are read, and an answer that is not whole."""

from __future__ import annotations

import json
import re
import subprocess
import time
from types import SimpleNamespace
from unittest import mock

from tests.team_support import ALL, ANA, BO, CY, ROSTER, SLUG, TeamCase, forge_read, login_of, messages, optin, pull
from tests.test_pages import ROOT

from sd_db import create_item, upsert_repo

VIEWS = tuple(ALL.split(","))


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
        for view in ("digest", "recap", "kudos", "wall", "load", "wins", "badges"):
            found = self.view(view)
            self.assertEqual((found["state"], found["entries"]), ("unset", []))
            self.assertIn("team.areas", found["reason"])
        self.assertEqual({login_of(query) for query in self.gh.searches}, {"@me"})
        self.assertFalse([query for query in self.gh.searches if "user:" in query or "repo:" in query])
        self.assertEqual(self.view("digest")["rows"][0]["what"], "Mine (someone/else#1)")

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

    def test_an_unreadable_roster_is_everybody_else_out(self):
        self.team(roster=ROSTER + "\nlogin=dee-example features=digest")
        found = self.view("digest")
        self.assertEqual((found["state"], found["entries"]), ("partial", []))
        self.assertIn("line 4", found["reason"])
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
        for item, repo in ((create_item(self.connection, kind="task", title="Private item", repo="/repos/own/site"), "private"),
                           (create_item(self.connection, kind="task", title="Team item", repo="/repos/team/app"), "team")):
            self.ask(item, f"A {repo} question?")
        found = json.dumps(self.view("digest"))
        self.assertIn("Team work", found)
        self.assertIn("A team question?", found)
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
            for view in ("digest", "recap", "kudos", "wall", "load", "wins", "badges"):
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
        # sd:16135: the forge gives up after 10 seconds, and 100 pull requests with their merge state took longer.
        self.assertEqual([("n=25" in argv) for argv in self.gh.argvs], [True, True])

    def test_a_kept_answer_says_when_it_was_read(self):
        self.team()
        first = self.view("digest")["read"]
        time.sleep(1.1)  # the clock counts whole seconds
        self.assertEqual(self.view("digest")["read"], first)
        self.assertGreater(self.view("handoff")["read"], first)

    def test_a_fault_of_the_code_is_no_state_of_the_settings(self):
        self.team()
        self.gh.rows = lambda query: [pull(1)]
        with mock.patch.object(messages._module(), "name", side_effect=KeyError("title")):
            status, _, body = self.request("/api/team/digest", headers={"Cookie": self.cookie})
        self.assertEqual(status, 500, body)

    def test_no_query_asks_the_forge_for_a_login(self):
        self.assertNotRegex(forge_read.QUERY, r"login|author|requestedReviewer")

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
