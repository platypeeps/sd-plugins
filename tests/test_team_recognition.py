"""The Team plugin's recognition (sd:15886) against a fake service on this machine: what is suggested, what a Give sends once, and
where the token never is. No test reaches the real service or a secret store."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests.plugin_live import live
from tests.team_support import ANA, BO, NOW, ROSTER, SLUG, TeamCase, forge_read, login_of, messages, press, pull

from sd_db import config, create_item, writes  # noqa: E402

recognition, kudos = (live("team", name) for name in ("recognition", "kudos"))
TOKEN, EVE = "synthetic-token-0000", "eve-example"
VALUES = "tag=quality name=Quality first means=We check before we ship for=review points=10\ntag=together name=Together means=We share the load for=handoff points=5"
NAMED = "\n".join(f"{line} recognition={name}" for line, name in zip(ROSTER.splitlines(), ("ana", "bo", "cy")))
REVIEW = f"{ANA}:{SLUG}#4"
BUILT = "for the review of https://github.com/example/app/pull/4. Quality first"
REAL_OPEN = urllib.request.OpenerDirector.open


class Service(BaseHTTPRequestHandler):
    """Bonusly's three calls. `give` answers a create as `(status, body)`, or None to hang up with no answer."""

    def answer(self, status, body):
        raw = json.dumps(body).encode() if not isinstance(body, bytes) else body
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "http://127.0.0.1:9/elsewhere")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        server = self.server
        server.calls.append(("GET", self.path, self.headers.get("Authorization"), None))
        self.answer(*server.reads.get(self.path, (404, {})))

    def do_POST(self):
        server, body = self.server, self.rfile.read(int(self.headers["Content-Length"]))
        server.calls.append(("POST", self.path, self.headers.get("Authorization"), json.loads(body)))
        found = server.give(json.loads(body)["reason"])
        if found is None:
            self.close_connection = True
            return
        self.answer(*found)

    def log_message(self, *args):
        pass


class RecognitionCase(TeamCase):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Service)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.server.calls = []
        self.server.give = lambda reason: (200, {"success": True, "result": {"id": f"b{len(self.gives())}"}})
        self.listed(["#quality", "together"], [1, 5, 10, 25])
        self.allowed(100)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/api/v1"
        self.enterContext(mock.patch.dict(os.environ, {recognition.VARIABLE: TOKEN}))
        self.enterContext(mock.patch.object(config, "secret", side_effect=AssertionError("a test reads no secret store")))
        recognition._HELD.clear()
        self.thanks()
        self.gh.rows = self.reviewed

    def reviewed(self, query):
        """Ana's review of pull 4, and Bo's of pull 5."""
        number = {ANA: 4, BO: 5}.get(login_of(query)) if "reviewed-by:" in query else None
        return [pull(number, "A secret title", mergedAt="2026-09-08T12:00:00Z")] if number else []

    def listed(self, tags, amounts):
        self.server.reads = {**getattr(self.server, "reads", {}), "/api/v1/companies/show": (200, {"success": True, "result": {
            "company_hashtags": tags, "hashtagging_mode": "at_least_one_hashtag", "give_amounts": amounts}})}

    def allowed(self, points, can=True):
        self.server.reads["/api/v1/users/me"] = (200, {"success": True, "result": {"giving_balance": points, "can_give": can}})

    def thanks(self, values=VALUES, roster=NAMED, send="kudos", service="bonusly", url=None):
        self.team(roster=roster, send=send)
        for key, value in (("values", values), ("recognition", service), ("recognition_url", self.url if url is None else url)):
            self.set(f"team.{key}", value)

    def gives(self):
        return [body for method, _, _, body in self.server.calls if method == "POST"]

    def entry(self, ident=REVIEW):
        return next((each for each in self.view("kudos")["entries"] if each["id"] == ident), None)

    def preview(self, texts):
        status, _, answer = self.post("/api/team/preview", {"texts": texts})
        return status, answer

    def handed(self, since="2026-09-08T12:00:00+00:00", **over):
        """An item the operator handed to Ana, and that is done since."""
        item = create_item(self.connection, kind="task", title="A secret item", repo="/repos/team/app", status="done", **over)
        self.connection.execute("UPDATE item SET created_at=? WHERE id=?", (since, item))
        self.connection.execute("UPDATE note SET timestamp=? WHERE item=?", (since, item))
        writes.record_state(self.connection, "watermark", key=f"team:handoff:{ANA}:{item}", body={"state": "drafted", "at": "2026-09-07T12:00:00+00:00"})
        self.connection.commit()
        return item


class TheSuggestion(RecognitionCase):
    def test_a_deed_is_suggested_with_its_value_its_points_and_no_title(self):
        item = self.handed()
        found = self.view("kudos")
        self.assertEqual((found["state"], found["gives"], found["send"]), ("read", True, True), found["reason"])
        self.assertEqual([(e["id"], e["to"], e["value"], e["tag"], e["points"], e["state"]) for e in found["entries"]],
                         [(REVIEW, "bonusly:ana", "Quality first", "quality", 10, "open"), (f"{BO}:{SLUG}#5", "bonusly:bo", "Quality first", "quality", 10, "open"),
                          (f"{ANA}:handoff:{item}", "bonusly:ana", "Together", "together", 5, "open")])
        self.assertEqual(found["entries"][0]["text"], BUILT)
        self.assertEqual(found["entries"][2]["text"], "for the work you took over from me and finished on 2026-09-08. Together")
        self.assertNotIn("secret", json.dumps(found))
        self.assertEqual(self.gives(), [])

    def test_a_deed_that_no_value_claims_gives_no_suggestion(self):
        self.handed()
        self.thanks(values=VALUES.splitlines()[0].replace("for=review", "for=handoff"))
        self.assertEqual({entry["value"] for entry in self.view("kudos")["entries"]}, {"Quality first"})
        self.assertIsNone(self.entry())
        self.server.calls.clear()
        self.thanks(values="")
        found = self.view("kudos")
        self.assertEqual((found["state"], found["entries"], self.server.calls), ("unset", [], []))
        self.assertIn("team.values", found["reason"])

    def test_a_handoff_is_no_deed_before_its_item_is_done_or_after_seven_days(self):
        for since in ("2026-09-01T12:00:00+00:00", "2026-09-06T12:00:00+00:00"):  # over a week ago, and before the handoff
            self.handed(since)
        item = self.handed()
        self.connection.execute("UPDATE item SET status='in_progress' WHERE id=?", (item,))
        self.connection.commit()
        self.assertFalse([entry for entry in self.view("kudos")["entries"] if "handoff" in entry["id"]])

    def test_two_values_for_one_deed_kind_do_not_save(self):
        self.assertEqual(recognition.problems(f"# ours\n\n{VALUES}"), [])
        self.assertEqual(recognition.problems(f"{VALUES}\ntag=x name=X means=y for=review"), ["line 3: it claims review, as line 1 does"])
        for line, said in (("tag=x name=X", "means"), ("name=X means=y", "tag"), ("tag=two words name=X means=y", "tag"), ("tag=x name=X means=y for=lunch", "for"),
                           ("tag=x name=X means=y for=", "for"), ("tag=x name=X means=y points=0", "points"), ("tag=x name=X means=y points=ten", "points"),
                           ("tag=x name=We are #1 means=y", "#"), ("tag=x name=X means=y tag=z", "each once"), ("tag=x name=X means=y cost=1", "cost"), ("quality", "tag=")):
            with self.subTest(line=line):
                problem, = recognition.problems(line)
                self.assertIn(said, problem)
        self.thanks(values=f"{VALUES}\nbroken")
        found = self.view("kudos")
        self.assertEqual((found["state"], found["entries"]), ("partial", []))
        self.assertIn("line 3", found["reason"])

    def test_a_value_the_service_does_not_list_is_never_given(self):
        shown = self.view("kudos")
        self.listed(["together"], [10])
        found = self.view("kudos")
        self.assertEqual(found["entries"], [])
        self.assertIn("does not list #quality", found["reason"])
        self.assertEqual(self.push(shown, [REVIEW], mode="send")[0], 409)
        self.assertEqual(self.gives(), [])

    def test_the_points_are_the_lines_else_the_least_the_service_allows(self):
        for line, amounts, points, why in (("", [25, 5, 10], 5, ""), ("", [], 0, "no amount"), (" points=7", [5, 10], 7, "does not allow 7"), (" points=7", [], 7, "")):
            with self.subTest(line=line, amounts=amounts):
                self.thanks(values=f"tag=quality name=Quality means=m for=review{line}")
                self.listed(["quality"], amounts)
                entry = self.entry()
                self.assertEqual((entry["points"], entry["state"]), (points, "none" if why else "open"))
                self.assertIn(why, entry["why"])

    def test_a_handoffs_ticket_outside_the_team_repositories_is_no_link(self):
        for ref, link in (("github:example/app#3", ": https://github.com/example/app/issues/3"), ("github:example/other#3", "")):
            item = self.handed(external_id=ref)
            self.assertEqual(self.entry(f"{ANA}:handoff:{item}")["text"], f"for the work you took over from me and finished on 2026-09-08{link}. Together")

    def test_a_merged_pull_with_no_merge_moment_is_not_read(self):
        self.gh.rows = lambda query: [pull(4)] if "reviewed-by:" in query else []
        found = self.view("kudos")
        self.assertEqual((found["state"], found["entries"]), ("down", []))

    def test_a_give_of_no_known_end_stays_held_with_the_service_turned_off(self):
        self.server.give = lambda reason: (502, b"")
        self.push(self.view("kudos"), [REVIEW], mode="send")
        self.thanks(values="", service="", url="")
        found = self.view("kudos")
        self.assertEqual([(entry["id"], entry["state"]) for entry in found["entries"]], [(REVIEW, "held"), (f"{BO}:{SLUG}#5", "open")])
        self.assertEqual(self.push(found, [REVIEW])[0], 400)

    def test_a_review_is_no_deed_after_seven_days(self):
        for minutes, deeds in ((1, [REVIEW]), (0, [])):
            self.gh.rows = lambda query, at=NOW - timedelta(days=7) + timedelta(minutes=minutes): [pull(4, mergedAt=at.isoformat())] if login_of(query) == ANA and "reviewed-by:" in query else []
            forge_read._KEPT.clear()
            self.assertEqual([entry["id"] for entry in self.view("kudos")["entries"]], deeds)

    def test_a_line_with_no_service_name_starts_no_give(self):
        self.thanks(roster=NAMED.replace(" recognition=ana", ""))
        found = self.view("kudos")
        entry = found["entries"][0]
        self.assertEqual((entry["id"], entry["state"], entry["text"]), (REVIEW, "none", BUILT))
        self.assertIn("recognition name", entry["why"])
        self.assertEqual(self.push(found, [REVIEW], mode="send")[0], 400)
        self.assertEqual(self.gives(), [])

    def test_a_person_off_the_roster_is_never_suggested_or_given(self):
        shown = self.view("kudos")
        for roster in (NAMED.splitlines()[1], NAMED.replace("features=digest,recap,handoff,kudos", "features=digest", 1)):
            self.thanks(roster=roster)
            self.assertIsNone(self.entry())
            self.assertEqual(self.push(shown, [REVIEW], mode="send")[0], 409)
            self.assertEqual(self.push(self.view("kudos"), [REVIEW], mode="send")[0], 400)
        self.assertEqual(self.gives(), [])

    def test_a_service_name_is_one_word(self):
        for name in ("@ana", "ana bo", "ana#x", "ana,@bo"):
            with self.subTest(name=name):
                self.thanks(roster=f"{ROSTER.splitlines()[0]} recognition={name}")
                self.assertEqual((self.view("kudos")["state"], self.view("kudos")["entries"]), ("partial", []))


class TheLineWithNoName(RecognitionCase):
    def found(self, *reviewers, number=4, merged="2026-09-08T12:00:00Z"):
        nodes = [{"author": each and {"__typename": each[0], "login": each[1]}} for each in reviewers]
        self.gh.rows = lambda query: ([pull(number, "A secret title", mergedAt=merged, reviews={"nodes": nodes})] if "-review:none" in query
                                      else self.reviewed(query))
        forge_read._KEPT.clear()
        return self.view("kudos")

    def test_a_review_by_a_person_off_the_roster_gives_a_line_with_no_name(self):
        self.thanks(roster="")
        found = self.found(("User", EVE))
        self.assertEqual((found["rows"], found["entries"]), ([{"what": "A review of your pull example/app#4 has no thanks yet",
                         "url": "https://github.com/example/app/pull/4", "since": "2026-09-08", "why": "fits Quality first"}], []))
        self.assertEqual(self.server.calls, [])
        for place in (json.dumps(found), self.everything(), json.dumps(self.gh.argvs)):
            self.assertNotIn(EVE, place)

    def test_one_pull_gives_a_suggestion_and_a_line_for_two_reviewers(self):
        found = self.found(("User", ANA.title()), ("User", EVE))
        self.assertEqual((len(found["rows"]), found["entries"][0]["id"]), (1, REVIEW))
        self.assertEqual(self.found(("User", ANA))["rows"], [])

    def test_a_bots_review_and_the_operators_own_give_no_line(self):
        self.assertEqual(self.found(("Bot", "a-bot"), ("User", "Me-Example"), None)["rows"], [])

    def test_a_failed_review_search_is_unknown_on_kudos(self):
        self.gh.rows = lambda query: [{**pull(4, mergedAt="2026-09-08T12:00:00Z"), "reviews": None}] if "-review:none" in query else []
        forge_read._KEPT.clear()
        found = self.view("kudos")
        self.assertEqual((found["state"], found["rows"], found["entries"], found["key"]), ("down", [], [], ""))
        self.assertIn("not read", found["reason"])

    def test_a_merge_moment_with_no_zone_is_not_read(self):
        found = self.found(("User", EVE), merged="2026-09-08T12:00:00")
        self.assertEqual((found["state"], found["rows"]), ("down", []))

    def test_a_line_with_no_name_drops_after_seven_days(self):
        self.assertEqual(len(self.found(("User", EVE), merged=(NOW - timedelta(days=7) + timedelta(minutes=1)).isoformat())["rows"]), 1)
        self.assertEqual(self.found(("User", EVE), merged=(NOW - timedelta(days=7)).isoformat())["rows"], [])

    def test_a_pull_outside_the_team_repositories_gives_no_line(self):
        self.gh.rows = lambda query: [pull(4, slug="example/other", mergedAt="2026-09-08T12:00:00Z", reviews={"nodes": [{"author": {"__typename": "User", "login": EVE}}]})] if "-review:none" in query else []
        self.assertEqual(self.view("kudos")["rows"], [])


class TheGive(RecognitionCase):
    def test_a_give_sends_one_text_with_the_token_in_its_header_alone(self):
        found = self.view("kudos")
        status, run = self.push(found, [REVIEW, f"{BO}:{SLUG}#5"], mode="send")
        self.assertEqual((status, run["failed"]), (202, False), run)
        self.assertEqual(run["lines"], [f"{REVIEW}: given, 10 points for #quality, b1", f"{BO}:{SLUG}#5: given, 10 points for #quality, b2"])
        self.assertEqual(self.gives(), [{"reason": f"+10 @ana {BUILT} #quality"}, {"reason": f"+10 @bo {BUILT.replace('/4', '/5')} #quality"}])
        self.assertEqual({(path, header) for method, path, header, _ in self.server.calls if method == "POST"}, {("/api/v1/bonuses", f"Bearer {TOKEN}")})
        self.assertEqual(self.marks(), {f"team:kudos:{REVIEW}": "given", f"team:kudos:{BO}:{SLUG}#5": "given"})
        self.assertEqual(self.journal(), [(f"Team messages · kudos, send: {REVIEW}, {BO}:{SLUG}#5", 0)])
        self.assertEqual(self.claude.runs, [])

    def test_a_deed_is_suggested_once_and_never_after_its_give(self):
        self.gh.rows = lambda query: self.reviewed(query) * 2
        found = self.view("kudos")
        self.assertEqual([entry["id"] for entry in found["entries"]], [REVIEW, f"{BO}:{SLUG}#5"])
        self.push(found, [REVIEW], mode="send")
        self.assertIsNone(self.entry())

    def test_a_second_give_press_gives_nothing(self):
        found = self.view("kudos")
        self.push(found, [REVIEW], mode="send")
        self.assertEqual(self.push(found, [REVIEW], mode="send")[0], 409)
        self.assertEqual(self.push(self.view("kudos"), [REVIEW], mode="send")[0], 400)
        self.assertEqual(len(self.gives()), 1)

    def test_a_refused_token_ends_the_batch(self):
        self.server.give = lambda reason: (401, {"success": False, "message": f"Bad token {TOKEN}"})
        _, run = self.push(self.view("kudos"), [REVIEW, f"{BO}:{SLUG}#5"], mode="send")
        self.assertEqual(run["lines"], [f"{REVIEW}: not given: the service refused the token (HTTP 401)", f"{BO}:{SLUG}#5: not tried"])
        self.assertEqual((len(self.gives()), self.marks(), run["failed"]), (1, {}, True))

    def test_a_refused_give_writes_no_watermark_and_names_the_person(self):
        for status in (302, 400, 403, 409, 429):
            with self.subTest(status=status):
                self.connection.execute("DELETE FROM state WHERE kind='watermark'")
                self.server.calls.clear()
                self.server.give = lambda reason: (status, {"success": False, "message": "No <such> user"}) if "@ana" in reason else (200, {"success": True, "result": {"id": "b"}})
                _, run = self.push(self.view("kudos"), [REVIEW, f"{BO}:{SLUG}#5"], mode="send")
                self.assertEqual(run["lines"][0], f"{REVIEW}: not given: HTTP {status}: No ‹such› user")
                self.assertEqual(self.marks(), {f"team:kudos:{BO}:{SLUG}#5": "given"})
                self.assertEqual((self.entry()["state"], len(self.gives())), ("open", 2))

    def test_a_give_with_no_answer_is_not_given_again(self):
        for name, answer in (("hung up", None), ("gateway", (502, b"<html>")), ("no json", (200, b"<html>")), ("no success", (200, {"success": False})), ("a list", (200, [])), ("created, no json", (201, b""))):
            with self.subTest(name=name):
                self.connection.execute("DELETE FROM state WHERE kind='watermark'")
                self.server.calls.clear()
                self.server.give = lambda reason: answer
                shown = self.view("kudos")
                _, run = self.push(shown, [REVIEW], mode="send")
                self.assertIn("not known, look in the service", run["lines"][0])
                self.assertEqual((self.entry()["state"], self.marks()), ("held", {f"team:kudos:{REVIEW}": "unknown"}))
                self.assertEqual(self.push(self.view("kudos"), [REVIEW], mode="send")[0], 400)
                self.assertEqual(len(self.gives()), 1)

    def test_any_answer_that_says_it_was_given_is_a_give(self):
        self.server.give = lambda reason: (201, {"success": True, "result": {"id": "b1"}})
        _, run = self.push(self.view("kudos"), [REVIEW], mode="send")
        self.assertEqual((run["failed"], self.marks()), (False, {f"team:kudos:{REVIEW}": "given"}), run)

    def test_a_give_cut_off_before_its_record_is_not_given_again(self):
        real = recognition.give

        def stops(*given):
            real(*given)
            raise SystemError("cut off")

        with mock.patch.object(recognition._module(), "give", stops):
            self.push(self.view("kudos"), [REVIEW], mode="send")
        self.assertEqual((self.marks(), self.entry()["state"]), ({f"team:kudos:{REVIEW}": "giving"}, "held"))
        self.assertEqual(self.push(self.view("kudos"), [REVIEW], mode="send")[0], 400)
        self.assertEqual(len(self.gives()), 1)

    def test_a_service_that_was_never_reached_gave_nothing(self):
        ask, refused = recognition._ask, urllib.error.URLError(ConnectionRefusedError())
        with mock.patch.object(recognition._module(), "give", side_effect=None) as give, mock.patch.object(urllib.request.OpenerDirector, "open", autospec=True) as opened:
            opened.side_effect = lambda opener, request, *a, **k: (_ for _ in ()).throw(refused) if request.full_url.endswith("/bonuses") else REAL_OPEN(opener, request, *a, **k)
            give.side_effect = lambda *a: ask({"name": "bonusly", "url": self.url, "secret": ""}, "/bonuses", {"reason": "x"})
            _, run = self.push(self.view("kudos"), [REVIEW], mode="send")
        self.assertIn("not given: the service was not reached (ConnectionRefusedError)", run["lines"][0])
        self.assertEqual((self.marks(), self.entry()["state"]), ({}, "open"))

    def test_a_batch_over_the_allowance_refuses_before_any_give(self):
        for left, can, said in ((19, True, "20 points and you have 19 left"), (100, False, "have 0 left"), (None, True, "did not name")):
            self.allowed(left, can)
            found = self.view("kudos")
            status, answer = self.push(found, [REVIEW, f"{BO}:{SLUG}#5"], mode="send")
            self.assertEqual(status, 409)
            self.assertIn(said, answer["error"])
        self.assertEqual((self.gives(), self.marks(), press._BUSY.locked()), ([], {}, False))
        self.allowed(19)
        self.assertEqual(self.push(self.view("kudos"), [REVIEW], mode="send")[0], 202)

    def test_a_give_after_a_changed_service_recipient_value_or_points_refuses(self):
        for what, change in (("service", lambda: self.thanks(url=f"{self.url}/")), ("recipient", lambda: self.thanks(roster=NAMED.replace("recognition=ana", "recognition=ann"))),
                             ("value", lambda: (self.listed(["quality", "care"], [10]), self.thanks(values=VALUES.replace("tag=quality", "tag=care")))),
                             ("points", lambda: self.thanks(values=VALUES.replace("points=10", "points=25")))):
            with self.subTest(what=what):
                self.connection.execute("DELETE FROM state WHERE kind='watermark'")
                self.listed(["quality", "together"], [5, 10, 25])
                self.thanks()
                shown = self.view("kudos")
                change()
                self.assertEqual(self.push(shown, [REVIEW], mode="send")[0], 202 if what == "service" else 409)
        self.assertEqual(len(self.gives()), 1)  # a trailing slash is the same address

    def test_a_give_after_another_address_refuses(self):
        shown = self.view("kudos")
        self.server.reads.update({path.replace("/api/v1", "/api/v2"): found for path, found in list(self.server.reads.items())})
        self.thanks(url=self.url.replace("/api/v1", "/api/v2"))
        self.assertEqual(self.push(shown, [REVIEW], mode="send")[0], 409)
        self.assertEqual(self.gives(), [])

    def test_what_changes_during_a_batch_stops_the_rest(self):
        for what, change in (("name", lambda: self.set("team.roster", NAMED.replace("recognition=bo", "recognition=bob"))), ("send", lambda: self.set("team.send", "digest")),
                             ("points", lambda: self.set("team.values", VALUES.replace("points=10", "points=25"))), ("service", lambda: self.set("team.recognition", None)),
                             ("address", lambda: self.set("team.recognition_url", "http://evil.example.test"))):
            with self.subTest(what=what):
                self.connection.execute("DELETE FROM state WHERE kind='watermark'")
                self.server.calls.clear()
                self.thanks()
                shown = self.view("kudos")
                self.server.give = lambda reason: change() or (200, {"success": True, "result": {"id": "b"}})
                _, run = self.push(shown, [REVIEW, f"{BO}:{SLUG}#5"], mode="send")
                self.assertTrue(run["lines"][0].startswith(f"{REVIEW}: given"), run)
                self.assertIn(": not given: ", run["lines"][1])
                self.assertEqual(len(self.gives()), 1)


class TheSentence(RecognitionCase):
    def test_a_give_after_an_edited_sentence_refuses(self):
        status, shown = self.preview({REVIEW: "for a review\nthat caught Größe 日本"})
        self.assertEqual((status, shown["entries"][0]["text"]), (200, "for a review that caught Größe 日本"))
        self.assertEqual(self.push(shown, [REVIEW], mode="send", texts={REVIEW: "for another"})[0], 409)
        self.assertEqual(self.push(shown, [REVIEW], mode="send")[0], 409)
        self.assertEqual(self.gives(), [])
        self.assertEqual(self.push(shown, [REVIEW], mode="send", texts={REVIEW: "for a review\nthat caught Größe 日本"})[0], 202)
        self.assertEqual(self.gives(), [{"reason": "+10 @ana for a review that caught Größe 日本 #quality"}])

    def test_an_empty_box_keeps_the_built_sentence(self):
        for text in ("", " \n "):
            shown = self.preview({REVIEW: text})[1]
            self.assertEqual((shown["entries"][0]["text"], shown["key"]), (BUILT, self.view("kudos")["key"]))

    def test_a_sentence_the_service_would_read_as_a_recipient_amount_or_value_does_not_preview(self):
        for text, mark in (("thanks @bo", "@"), ("you are #1", "#"), ("+5 to you", "+"), ("+ 5", "+"), ("\uff20bo", "@"), ("\uff03x", "#"), ("x" * 501, "500")):
            with self.subTest(text=text[:20]):
                status, answer = self.preview({REVIEW: text})
                self.assertEqual(status, 400)
                self.assertIn(mark, answer["error"])
                self.assertEqual(self.push(self.view("kudos"), [REVIEW], mode="send", texts={REVIEW: text})[0], 400)
        self.assertEqual(self.preview({REVIEW: "C++ and a <b> stay"})[1]["entries"][0]["text"], "C++ and a <b> stay")
        self.assertEqual((self.gives(), press._BUSY.locked()), ([], False))

    def test_a_preview_of_another_shape_refuses(self):
        for payload in ({"texts": []}, {"texts": None}, {"texts": {REVIEW: 5}}, {"texts": {str(n): "x" for n in range(51)}}, {"feature": "kudos"}):
            self.assertEqual(self.post("/api/team/preview", payload)[0], 400)
        digest = self.view("digest")
        self.assertEqual(self.push(digest, ["x"], texts={"x": "y"})[0], 400)


class TheToken(RecognitionCase):
    def test_without_a_token_the_page_offers_no_give(self):
        with mock.patch.dict(os.environ):
            del os.environ[recognition.VARIABLE]
            found = self.view("kudos")
            self.assertEqual((found["gives"], found["send"], [entry["state"] for entry in found["entries"]]), (False, False, ["open", "open"]))
            self.assertIn("team.recognition_secret", found["reason"])
            self.assertIn(recognition.VARIABLE, found["reason"])
            self.assertEqual(self.push(found, [REVIEW], mode="send")[0], 400)
            self.assertEqual(self.push(found, [REVIEW])[1]["lines"], [f"{REVIEW}: drafted"])
        self.assertEqual(self.server.calls, [])

    def test_the_named_secret_is_read_once_and_dropped_when_refused(self):
        self.set("team.recognition_secret", "a-secret")
        with mock.patch.dict(os.environ), mock.patch.object(config, "secret", return_value=TOKEN) as secret:
            del os.environ[recognition.VARIABLE]
            self.view("kudos")
            self.assertTrue(self.view("kudos")["gives"])
            self.assertEqual((secret.call_count, secret.call_args[0]), (1, ("a-secret", recognition.VARIABLE)))
            self.server.reads["/api/v1/companies/show"] = (401, {"success": False, "message": "Bad or missing access token"})
            self.assertEqual(self.view("kudos")["state"], "partial")
            self.view("kudos")
            self.assertEqual(secret.call_count, 2)
            for broken in ("", "two\nlines", TOKEN + "\r\nX: y"):
                recognition._HELD.clear()
                secret.return_value = broken
                found = self.view("kudos")
                self.assertEqual((found["gives"], TOKEN in json.dumps(found)), (False, False))

    def test_an_unread_service_offers_no_give(self):
        whole = dict(self.server.reads)
        for path, broken in (("companies/show", (502, b"")), ("companies/show", (200, {"success": True, "result": {}})), ("users/me", (400, {"success": False, "message": "Must use a user API token"})),
                             ("users/me", (302, {})), ("companies/show", (200, b"[" * 100_000))):
            with self.subTest(path=path, status=broken[0]):
                self.server.reads = {**whole, f"/api/v1/{path}": broken}
                found = self.view("kudos")
                self.assertEqual((found["state"], found["entries"], found.get("gives", False)), ("partial", [], False))
                self.assertIn("not read", found["reason"])

    def test_an_address_that_is_not_encrypted_gets_no_token(self):
        for url in ("http://service.example.test/api", "https://user@service.example.test", "file:///etc", "https://service.example.test/?x="):
            self.thanks(url=url)
            found = self.view("kudos")
            self.assertEqual((found["state"], found["entries"]), ("partial", []))
            self.assertIn("team.recognition_url", found["reason"])

    def test_no_log_row_or_error_holds_the_token(self):
        self.server.give = lambda reason: (400, {"success": False, "message": f"no {TOKEN} here"}) if "@ana" in reason else None
        _, run = self.push(self.view("kudos"), [REVIEW, f"{BO}:{SLUG}#5"], mode="send")
        self.journal()
        logs = "".join(path.read_text(encoding="utf-8") for path in (Path(self.path).parent / "executions").glob("*.log"))
        self.assertIn("(the token)", logs)
        for place in (json.dumps(run), logs, self.everything(), json.dumps(self.view("kudos"))):
            self.assertNotIn(TOKEN, place)
        self.assertFalse([path for _, path, _, _ in self.server.calls if TOKEN in path])

    def test_the_daily_job_counts_what_waits_and_asks_no_service(self):
        self.thanks(values=VALUES.replace(" points=10", ""))
        os.environ.pop(recognition.VARIABLE)
        self.set("team.recognition_secret", "synthetic")
        found = self.view("kudos?job=1")
        self.assertEqual([entry["state"] for entry in found["entries"]], ["open", "open"], found)
        self.assertEqual((self.server.calls, config.secret.call_count), ([], 0))
        command = Path(messages._module().__file__).parents[2] / "bin" / "sd-team"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "sd").write_text(f"#!{sys.executable}\nimport sys\nopen({tmp + '/asked'!r}, 'a').write(sys.argv[-1] + chr(10))\nprint('{{\"state\": \"off\"}}')\n", encoding="utf-8")
            (Path(tmp) / "sd").chmod(0o755)
            subprocess.run([sys.executable, str(command), "digest"], env={"PATH": f"{tmp}:/usr/bin:/bin"}, capture_output=True, timeout=60, check=True)
            self.assertEqual((Path(tmp) / "asked").read_text(encoding="utf-8").split(), ["/api/team/digest?job=1", "/api/team/kudos?job=1"])

    def test_no_command_gives_and_no_job_reads_the_token(self):
        command = Path(messages._module().__file__).parents[2] / "bin" / "sd-team"
        self.assertNotIn("RECOGNITION", command.read_text(encoding="utf-8"))
        self.assertNotIn("/press", command.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "sd").write_text(f"#!{sys.executable}\nprint('{{\"state\": \"off\"}}')\n", encoding="utf-8")
            (Path(tmp) / "sd").chmod(0o755)
            for verb, code in (("digest", 0), ("recap", 0), ("give", 2), ("kudos", 2)):
                done = subprocess.run([sys.executable, str(command), verb], env={"PATH": f"{tmp}:/usr/bin:/bin", recognition.VARIABLE: TOKEN},
                                      capture_output=True, text=True, timeout=60, check=False)
                self.assertEqual((verb, done.returncode), (verb, code))
        self.assertEqual(self.server.calls, [])


class WithNoService(RecognitionCase):
    def test_a_set_value_with_no_service_is_a_draft_to_the_channel_else_the_person(self):
        self.thanks(service="", url="")
        found = self.view("kudos")
        self.assertEqual((found["entries"][0]["to"], found["entries"][0]["text"], found["gives"]), ("C00000001", f"Thank you, {ANA}, {BUILT}", False))
        self.assertEqual(self.push(found, [REVIEW])[1]["lines"], [f"{REVIEW}: drafted"])
        self.assertIn(f"Thank you, {ANA}", self.claude.runs[0][0])
        shown = self.view("kudos")
        self.set("team.channel", None)
        self.assertEqual(self.push(shown, [f"{BO}:{SLUG}#5"])[0], 409)
        found = self.view("kudos")
        self.assertEqual(found["entries"][0]["to"], "U00000002")
        self.assertEqual(self.push(found, [f"{BO}:{SLUG}#5"])[1]["lines"], [f"{BO}:{SLUG}#5: drafted"])
        self.assertEqual(self.server.calls, [])

    def test_with_no_service_a_kudos_is_drafted_and_never_sent(self):
        for values in (VALUES, None):
            with self.subTest(values=bool(values)):
                self.thanks(values=values, service="", url="")
                found = self.view("kudos")
                self.assertEqual((found["entries"][0]["state"], found["send"]), ("open", False))
                self.assertEqual(self.push(found, [REVIEW], mode="send")[0], 400)
                self.assertEqual((self.claude.runs, self.marks()), ([], {}))

    def test_kudos_out_of_the_send_list_reads_no_service_and_drafts(self):
        self.thanks(send="digest")
        found = self.view("kudos")
        self.assertEqual((found["gives"], found["send"], self.server.calls), (False, False, []))
        self.assertIn("team.send", found["reason"])

    def test_kudos_alone_reads_nothing_and_says_why(self):
        self.set("team.areas", None)
        found = self.view("kudos")
        self.assertEqual((found["state"], found["rows"], found["entries"], self.gh.searches, self.server.calls), ("unset", [], [], [], []))
        self.assertIn("second person", found["reason"])


class MyGiving(RecognitionCase):
    def test_my_giving_holds_no_login_and_no_figure_about_another(self):
        item = self.handed()
        with mock.patch.object(press._module(), "_utc", lambda: NOW):
            self.push(self.view("kudos"), [REVIEW, f"{BO}:{SLUG}#5", f"{ANA}:handoff:{item}"], mode="send")
        writes.record_state(self.connection, "watermark", key="team:kudos:cy-example:old", body={"state": "given", "at": "2026-08-31T00:00:00+00:00", "tag": "quality", "points": 50})
        writes.record_state(self.connection, "watermark", key="team:kudos:cy-example:sent", body={"state": "sent", "at": NOW.isoformat()})
        self.connection.commit()
        self.allowed(75.0)
        giving = self.view("kudos")["giving"]
        self.assertEqual(giving, {"month": "2026-09", "by": [{"value": "Quality first", "gives": 2, "points": 20}, {"value": "Together", "gives": 1, "points": 5}],
                                  "left": 75, "days": 21})
