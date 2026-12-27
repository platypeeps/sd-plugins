"""The flip (sd:15926): each row of the failure table in `ld_flip.py`, through the dashboard's own POST, and who can reach the
writing token. The service is a stand-in that counts every PATCH."""

from __future__ import annotations

import ast
import json
import os
import re
import unittest
from unittest import mock

from tests.ld_support import DAY, FLAG, MINUTE, NOW, ONE, PROD, READ, T0, TWO, WRITE, LdCase, client, entry, flag, flip, store
from tests.test_pages import ROOT

SUBJECT = {"project": "proj-alpha", "flag": FLAG, "env": PROD, "to": "on"}


class FlipCase(LdCase):
    def setUp(self):
        super().setUp()
        self.set("ld.flip", "on")
        os.environ["SD_LD_WRITE_TOKEN"] = WRITE  # the case's own copy of the environment: setUp's patch puts it back
        self.sync()

    def shown(self, status=200, **over):
        subject = {**SUBJECT, **over}
        return self.view("flip/preview?" + "&".join(f"{name}={value}" for name, value in subject.items()), status)

    def confirm(self, shown, **over):
        body = {**{name: shown.get(name, "") for name in (*SUBJECT, "key", "nonce")}, "typed": shown["flag"], **over}
        status, _, answer = self.post("/api/ld/flip", body)
        return status, answer

    def state(self, name=PROD):
        return self.service.flags["proj-alpha"][0]["environments"][name]

    def press_row(self):
        return next(iter(self.rows("ld:flip:").values()))


class ThePress(FlipCase):
    def test_a_confirmed_flip_sends_one_patch_and_is_a_command_of_the_journal(self):
        shown = self.shown()
        self.assertEqual((shown["from"], shown["to"], shown["production"], shown["can"]), ("off", "on", True, True))
        self.assertEqual(self.service.sent(), [], "a dialog changes nothing")
        status, answer = self.confirm(shown)
        self.assertEqual((status, answer["outcome"]), (200, "done"), answer)
        self.assertEqual(answer["said"], f"{FLAG} in {PROD}: off to on, version 1 to 2.")
        (method, path, _, headers, body), = self.service.sent()
        self.assertEqual((method, path), ("PATCH", f"/api/v2/flags/proj-alpha/{FLAG}"))
        self.assertEqual(headers["Content-Type"], "application/json; domain-model=launchdarkly.semanticpatch")
        self.assertEqual(headers["Authorization"], WRITE)
        self.assertEqual(body, {"environmentKey": PROD, "instructions": [{"kind": "turnFlagOn"}], "comment": f"sd dashboard flip {shown['nonce']}"})
        (command, code), = self.journalled()
        self.assertEqual(code, 0)
        for part in (FLAG, PROD, "on"):
            self.assertIn(part, command)
        self.assertEqual(self.press_row()["state"], "done")
        self.assertTrue(self.view("flags")["rows"][0]["env"][PROD]["on"], "the page shows it before the next read")

    def test_no_preview_no_confirm(self):
        for over in ({"key": ""}, {"nonce": ""}, {"key": "x" * 64}, {"key": None}, {"nonce": "é" * 32}):
            with self.subTest(over=over):
                self.assertEqual(self.confirm(self.shown(), **over)[0], 400)
        self.assertEqual((self.service.sent(), self.rows("ld:flip:")), ([], {}))

    def test_a_flip_refused_before_intent_calls_nothing(self):
        shown, calls = self.shown(), None
        calls = len(self.service.requests)
        for over in ({"flag": "../x"}, {"flag": 7}, {"env": "env-four"}, {"project": "proj-beta"}, {"to": "toggle"}, {"to": True}, {"typed": ""}, {"typed": "yes"}):
            with self.subTest(over=over):
                self.assertEqual(self.confirm(shown, **over)[0], 400)
        self.set("ld.flip", "off")
        self.assertEqual(self.confirm(shown)[0], 400)
        self.assertEqual((len(self.service.requests), self.rows("ld:flip:"), self.journalled()), (calls, {}, []))

    def test_only_production_asks_for_the_typed_key(self):
        self.assertEqual(self.confirm(self.shown(env=ONE), typed="")[0], 200)
        self.set("ld.production", "")
        self.assertEqual(self.confirm(self.shown(env=TWO), typed="")[0], 400, "unset, every environment is production")

    def test_a_key_of_another_subject_refuses(self):
        shown = self.shown(env=ONE)
        status, answer = self.confirm(shown, env=PROD)
        self.assertEqual(status, 409)
        self.assertIn("another flag, environment or direction", answer["error"])
        self.assertEqual(self.confirm(shown, to="off")[0], 409)
        self.assertEqual(self.service.sent(), [])

    def test_a_flip_on_a_changed_flag_refuses_and_rereads(self):
        shown = self.shown()
        self.state().update(version=2, on=True)
        status, answer = self.confirm(shown)
        self.assertEqual((status, self.service.sent()), (409, []))
        self.assertIn("changed since you read it. It is on now", answer["error"])
        self.assertTrue(self.view("flags")["rows"][0]["env"][PROD]["on"])

    def test_a_flip_to_the_present_state_sends_nothing(self):
        status, answer = self.confirm(self.shown(to="off"))
        self.assertEqual((status, self.service.sent()), (200, []))
        self.assertIn("is already off", answer["said"])

    def test_without_a_writing_token_the_flip_is_a_draft(self):
        shown = self.shown()
        os.environ.pop("SD_LD_WRITE_TOKEN")
        draft = self.shown()
        self.assertEqual((draft["can"], "key" in draft, "nonce" in draft), (False, False, False))
        self.assertIn("No writing token is set", draft["why"])
        self.assertIn(f"Please turn on the flag {FLAG} in {PROD} (production). It is off now. https://app.launchdarkly.com/", draft["chat"])
        self.assertEqual(self.confirm(shown)[0], 400)
        self.assertEqual(self.service.sent(), [])

    def test_a_named_token_that_does_not_read_sends_nothing(self):
        shown = self.shown()
        os.environ.pop("SD_LD_WRITE_TOKEN")
        self.set("ld.write_secret", "a-secret")
        with mock.patch("sd_db.config.secret", side_effect=RuntimeError("SD_LD_WRITE_TOKEN: no such item")):
            status, answer = self.confirm(shown)
        self.assertEqual((status, self.service.sent()), (409, []))
        self.assertIn("no such item", answer["error"])

    def test_off_the_hub_the_flip_is_a_draft_from_the_stored_flag(self):
        calls = len(self.service.requests)
        self.off_the_hub()
        draft = self.shown()
        self.assertEqual((draft["can"], draft["from"], len(self.service.requests)), (False, "off", calls))
        self.assertIn("Only the hub", draft["why"])

    def test_a_refused_flip_records_the_services_answer(self):
        shown = self.shown()
        self.service.fail["PATCH"] = (400, {"code": "invalid_request", "message": "no such instruction"}, {})
        status, answer = self.confirm(shown)
        self.assertEqual(status, 502)
        self.assertEqual(answer["error"], "Nothing changed: HTTP 400: invalid_request no such instruction.")
        self.assertEqual((self.press_row()["state"], self.press_row()["said"]), ("refused", answer["error"]))
        self.assertEqual([code for _, code in self.journalled()], [1])

    def test_a_405_says_approval_is_required(self):
        shown = self.shown()
        self.service.fail["PATCH"] = (405, {}, {})
        self.assertIn("requires an approval", self.confirm(shown)[1]["error"])

    def test_a_timeout_is_unknown_not_done_and_not_failed(self):
        shown = self.shown()
        self.service.fail["PATCH"] = TimeoutError("timed out")
        status, answer = self.confirm(shown)
        self.assertEqual((status, answer["outcome"], self.press_row()["state"]), (504, "unknown", "unknown"))
        self.assertIn("The flag is still off", answer["error"])
        self.assertEqual([code for _, code in self.journalled()], [-1])
        self.assertEqual(self.confirm(shown)[0], 409, "the same dialog never sends twice")
        self.assertEqual(len(self.service.sent()), 1)
        self.assertEqual(len(self.view("flags")["unknown"]), 1)

    def test_a_server_error_and_a_200_with_another_state_are_unknown(self):
        for name, change in (("a 500", lambda: self.service.fail.update({"PATCH": (500, {}, {})})),
                             ("another state", lambda: setattr(self.service, "on_patch", lambda state: None)),
                             ("no object", lambda: self.service.fail.update({"PATCH": (200, b"<html>", {})}))):
            with self.subTest(name):
                self.service.fail.clear()
                self.service.on_patch = None
                shown = self.shown()
                change()
                status, answer = self.confirm(shown)
                self.assertEqual((status, answer["outcome"]), (504, "unknown"))

    def test_a_flip_stopped_after_the_intent_reads_as_unknown(self):
        self.service.fail["PATCH"] = KeyboardInterrupt()
        shown = self.shown()
        with self.assertRaises(KeyboardInterrupt):
            flip.flip({**SUBJECT, "typed": FLAG, "key": shown["key"], "nonce": shown["nonce"]}, "operator")(self.connection)
        self.assertEqual(self.press_row()["state"], "sending")
        self.assertEqual(self.view("flags")["unknown"], [], "it may still run")
        self.moment = client.iso(T0 + 2 * MINUTE)
        self.assertIn("stopped before it recorded an answer", self.view("flags")["unknown"][0]["said"])

    def test_a_flip_stopped_before_its_record_is_settled_by_its_audit_entry(self):
        nonce = "a" * 32
        for number, (to, flag_key, settled) in enumerate((("off", FLAG, False), ("on", "flag-b", False), ("on", FLAG, True))):
            with self.subTest(to=to, flag=flag_key):
                store.put(self.connection, f"ld:flip:{nonce}", {**SUBJECT, "state": "sending", "said": "", "at": NOW, "who": "operator"})
                self.moment = client.iso(T0 + (3 + number) * MINUTE)
                self.service.entries.append(entry(f"e{number}", -1 - number, key=flag_key, verb=f"turned {to} the flag", comment=f"sd dashboard flip {nonce}"))
                self.sync()
                self.assertEqual(self.press_row()["state"], "done" if settled else "sending")
        self.assertTrue(self.view("changes")["rows"][0]["here"])

    def test_a_record_that_fails_does_not_hide_a_made_change(self):
        shown, real = self.shown(), store.put

        def put(connection, key, body):
            if body.get("state") == "done":
                raise OSError("disk")
            return real(connection, key, body)

        with mock.patch.object(store._module(), "put", put):
            status, answer = self.confirm(shown)
        self.assertEqual((status, answer["outcome"]), (200, "done"))
        self.assertIn("not recorded: OSError", answer["said"])

    def test_a_second_press_of_one_dialog_sends_once(self):
        shown = self.shown()
        self.assertEqual([self.confirm(shown)[0], self.confirm(shown)[0]], [200, 409])
        self.assertEqual(len(self.service.sent()), 1)

    def test_a_press_during_a_flight_refuses(self):
        first, second = self.shown(), self.shown()
        nested = []

        def change(state):
            nested.append(self.confirm(second))
            state.update(on=True, version=2)

        self.service.on_patch = change
        self.assertEqual(self.confirm(first)[0], 200)
        (status, answer), = nested
        self.assertEqual(status, 409)
        self.assertIn("still running", answer["error"])
        self.assertEqual(len(self.service.sent()), 1)

    def test_an_old_press_is_pruned(self):
        self.confirm(self.shown())
        self.moment = client.iso(T0 + 31 * DAY)
        self.sync()
        self.assertEqual(self.rows("ld:flip:"), {})


class TheToken(FlipCase):
    def test_no_row_log_document_or_error_holds_a_token(self):
        self.service.fail["PATCH"] = (403, {"message": f"denied {WRITE}"}, {})
        said = [self.sync()]
        for path in ("flags", "changes", "health", "trains", "window"):
            said.append(json.dumps(self.view(path)))
        said.append(json.dumps(self.confirm(self.shown()), ensure_ascii=False))
        said.append("\n".join(self.connection.iterdump()))
        self.assertIn("denied …", said[-2])
        for text in said:
            self.assertNotIn(READ, text)
            self.assertNotIn(WRITE, text)

    def test_every_read_uses_the_reading_token_alone(self):
        self.sync()
        for path in ("flags", "changes", "health", "trains", "window"):
            self.view(path)
        shown = self.shown()
        self.assertEqual({row[3]["Authorization"] for row in self.service.requests}, {READ})
        self.confirm(shown)
        self.assertEqual([row[0] for row in self.service.requests if row[3]["Authorization"] == WRITE], ["PATCH"])

    def test_only_the_flip_action_can_reach_the_writing_token(self):
        named, calls = {}, {}
        for path in (*sorted((ROOT / "ld").rglob("*.py")), ROOT / "ld" / "bin" / "sd-ld"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and node.value in ("SD_LD_WRITE_TOKEN", "ld.write_secret"):
                    named.setdefault(node.value, set()).add(path.name)
            for function in (node for node in tree.body if isinstance(node, ast.FunctionDef)):
                for node in ast.walk(function):
                    name = getattr(node, "id", "") or getattr(node, "attr", "")
                    if name in ("_writing_token", "_send"):
                        calls.setdefault(name, set()).add((path.name, function.name))
        self.assertEqual(named, {"SD_LD_WRITE_TOKEN": {"ld_flip.py", "sd-ld"}, "ld.write_secret": {"ld_flip.py"}})
        self.assertEqual(calls, {"_writing_token": {("ld_flip.py", "_send")}, "_send": {("ld_flip.py", "flip")}})

    def test_the_manifest_and_the_settings_never_hold_a_token(self):
        manifest = json.loads((ROOT / "ld" / "sd-plugin.json").read_text(encoding="utf-8"))
        for name in ("read_secret", "write_secret"):
            self.assertIn("Never the token itself", manifest["config"][name]["description"])
        for bad in ("a b", "x/y", "$(x)", "-x", "é", "a\n"):
            self.assertIsNone(re.fullmatch(manifest["config"]["write_secret"]["pattern"], bad), bad)

    def test_a_refused_reading_token_is_read_again_from_its_secret(self):
        os.environ.pop("SD_LD_READ_TOKEN")
        self.set("ld.read_secret", "a-secret")
        with mock.patch("sd_db.config.secret", side_effect=["OLD", "NEW"]) as secret:
            self.sync()
            self.service.fail["GET"] = (401, {}, {})
            self.sync(1)
            self.service.fail.clear()
            self.sync()
        self.assertEqual(secret.call_count, 2)
        self.assertEqual(self.service.requests[-1][3]["Authorization"], "NEW")


if __name__ == "__main__":
    unittest.main()
