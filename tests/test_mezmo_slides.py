"""Mezmo's Import to Slides (pack sd:5525, #25693 option A; the Research plugin's until sd:15772): a row's built deck
goes to Google Slides through workspace-mcp.

workspace-mcp is Notes' `FakeWorkspace` (test_v2_notes), which records every call; no test reaches Google. The work
account is `work@example.test`, as `realm_sweep.held` would read it from the workflow database.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests.mezmo_support import Plugged, screens  # first: it puts the core on the path
from tests.research_support import screens as research  # the Research plugin builds the deck and reads the brief
from sd_dashboard import realm_sweep
from sd_db import writes
from test_v2_notes import FakeWorkspace  # type: ignore[import-not-found]
from test_workflow_actions import BrowserSession  # type: ignore[import-not-found]

from tests.test_page_research_deck import brief

IMPORTED = ("✅ Successfully imported 'alpha: status deck' as Google Slides presentation\n   Presentation ID: p-1\n"
            "   Source format: application/vnd.openxmlformats-officedocument.presentationml.presentation\n   Folder: root\n"
            "   Link: https://docs.google.com/presentation/d/p-1/edit")
UPDATED = ("✅ Successfully updated file: alpha: status deck\n   File ID: p-1\n\n   (No changes were made)\n\n"
           "View file: https://docs.google.com/presentation/d/p-1/edit?usp=drivesdk")
#: The tool a changed deck goes through: it replaces a file's content in place, keeping its id, folder and sharing.
UPDATE = "update_drive_file"
#: The read an unchanged deck's file is confirmed with before it is called reused, and Drive's answers to it.
CHECK = "get_drive_shareable_link"
HELD = ("File: alpha: status deck\nID: p-1\nType: application/vnd.google-apps.presentation\nShared: False\n\nLinks:\n"
        "  View: https://docs.google.com/presentation/d/p-1/edit")
NOT_HELD = 'API error in get_drive_shareable_link: <HttpError 404 when requesting https://example.test/files/p-1 returned "File not found: p-1.">'
WORK = {"google.accounts.work.email": "work@example.test"}


class StagingWorkspace(FakeWorkspace):
    """FakeWorkspace that also keeps the bytes at an update's `file_path` when the call arrives: the server reads them then."""

    def do_POST(self):  # noqa: N802
        size = int(self.headers["Content-Length"])
        raw = self.rfile.read(size)
        body = json.loads(raw)
        if body.get("method") == "tools/call" and body["params"]["name"] == UPDATE:
            path = Path(body["params"]["arguments"].get("file_path", ""))
            self.server.staged.append(path.read_bytes() if path.is_file() else None)
        self.rfile = io.BytesIO(raw)
        return super().do_POST()


class SlidesCase(Plugged, BrowserSession):
    #: Past the status probe's own bound: a 5 s request gave up on a refused press that the server still ran, at gate
    #: load 9-11 (sd:6648).
    http_timeout = screens.slides.PROBE_TIMEOUT + 25

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.workspace = ThreadingHTTPServer(("127.0.0.1", 0), StagingWorkspace)
        self.workspace.daemon_threads = True
        self.workspace.calls, self.workspace.closed, self.workspace.delay, self.workspace.staged = [], [], 0, []
        self.workspace.tools = {screens.slides.TOOL: (IMPORTED, False), UPDATE: (UPDATED, False), CHECK: (HELD, False)}
        self.attachments = self.root / "attachments"
        self.enterContext(mock.patch.object(screens.slides, "attachments", return_value=self.attachments))
        threading.Thread(target=self.workspace.serve_forever, daemon=True).start()
        self.addCleanup(self.workspace.server_close)
        self.addCleanup(self.workspace.shutdown)
        self.url = f"http://127.0.0.1:{self.workspace.server_address[1]}/mcp"
        self.enterContext(mock.patch.dict(os.environ, {"REPO_ROOT": str(self.root), "WORKSPACE_MCP_URL": self.url}))
        self.held = self.enterContext(mock.patch.object(realm_sweep, "held", return_value=(dict(WORK), "")))
        super().setUp()
        # The checkouts under research/ are the mezmo area's, as the operator's realm rows place them.
        writes.set_setting(self.connection, "dashboard.realms", f"realm|mezmo|Mezmo|{self.root}/research/*\n")
        self.repo = brief(self.root, "research/alpha")
        self.deck = self.repo / research.research_screen.BUILT
        self.deck.parent.mkdir(parents=True)
        self.deck.write_bytes(b"pptx one")

    def tools(self):
        return [(c["params"]["name"], c["params"]["arguments"]) for c in self.workspace.calls if c["method"] == "tools/call"]

    def press(self, key="research/alpha"):
        status, _, body = self.post("/api/mezmo/slides", {"repo": key})
        return status, body

    def ready(self):
        status, _, body = self.request("/api/mezmo/slides/status", headers={"Cookie": self.cookie})
        return status, json.loads(body)


class TheImport(SlidesCase):
    def test_the_deck_goes_as_base64_with_its_sha256_on_the_work_account_and_the_row_reads_its_link(self):
        status, body = self.press()
        self.assertEqual(status, 200, body)
        self.assertEqual((body["slides"]["id"], body["slides"]["link"], body["reused"]), ("p-1", "https://docs.google.com/presentation/d/p-1/edit", False))
        [(name, arguments)] = self.tools()
        self.assertEqual(name, "import_to_google_slides")
        self.assertEqual(arguments, {"user_google_email": "work@example.test", "file_name": "alpha: status deck", "source_format": "pptx",
                                     "base64_content": base64.b64encode(b"pptx one").decode(), "base64_sha256": hashlib.sha256(b"pptx one").hexdigest()})
        self.assertEqual(len(self.workspace.closed), 1)
        status, read = self.ready()
        self.assertEqual((status, read["ready"], read["why"]), (200, True, ""))
        self.assertEqual(read["imports"]["research/alpha"]["link"], "https://docs.google.com/presentation/d/p-1/edit")
        self.assertEqual(read["imports"]["research/alpha"]["built"], research.research_screen.experiment(self.repo)["built"])
        self.assertNotIn("account", read["imports"]["research/alpha"])

    def test_a_checkout_of_another_area_is_refused_before_its_deck_is_read(self):
        """Review of sd:15830: the write took any checkout key, so a personal checkout's deck went to the work account."""
        deck = brief(self.root, "notes/home") / research.research_screen.BUILT
        deck.parent.mkdir(parents=True)
        deck.write_bytes(b"pptx personal")
        with mock.patch.object(screens.slides, "built", wraps=screens.slides.built) as read:
            status, body = self.press("notes/home")
        self.assertEqual((status, body), (409, {"error": "notes/home is not a checkout of the mezmo area (its area is "
                                                         "personal): Import to Slides sends a deck to the work Google account. Nothing was read or sent."}))
        self.assertEqual((read.call_count, self.tools(), screens.slides.records()), (0, [], {}))
        with mock.patch("sd_dashboard.places.placer", return_value=lambda **_: None):
            status, body = self.press()
        self.assertEqual((status, body["error"].split(":")[0]), (409, "research/alpha is not a checkout of the mezmo area (its area was not read)"))

    def test_a_second_press_on_an_unchanged_deck_reuses_its_slides_file_once_drive_still_has_it(self):
        self.press()
        status, body = self.press()
        self.assertEqual((status, body["reused"], body["slides"]["id"]), (200, True, "p-1"))
        self.assertEqual(self.tools()[1:], [(CHECK, {"user_google_email": "work@example.test", "file_id": "p-1"})])

    def test_an_unchanged_deck_whose_slides_file_is_gone_from_drive_is_made_again(self):
        """Audit 2026-12-25: the record alone answered "reused", so a file deleted in Drive kept its dead link on the
        row and no press made another."""
        self.press()
        self.workspace.tools[CHECK] = (NOT_HELD, True)
        self.workspace.tools[screens.slides.TOOL] = (IMPORTED.replace("p-1", "p-2"), False)
        status, body = self.press()
        self.assertEqual((status, body.get("reused"), body["slides"]["id"], (body.get("replaces") or {}).get("id")),
                         (200, False, "p-2", "p-1"), body)
        self.assertEqual([n for n, _ in self.tools()], ["import_to_google_slides", CHECK, "import_to_google_slides"])
        self.assertEqual(screens.slides.records()["research/alpha"]["id"], "p-2")

    def test_a_reply_that_does_not_name_the_recorded_file_is_not_read_and_reuses_nothing(self):
        """Review of sd:15830: any reply that was no tool error counted as "Drive still has it", so a sign-in prompt
        or another file's lines kept a dead link as reused. The reply must name the recorded id on its `ID:` line."""
        self.press()
        for said in ("Sign in to continue: https://accounts.example.test/o/oauth2", HELD.replace("ID: p-1", "ID: p-12"),
                     "Notes on ID: p-1 in a longer line"):
            with self.subTest(said=said):
                self.workspace.tools[CHECK] = (said, False)
                status, body = self.press()
                self.assertEqual(status, 503, body)
                self.assertIn("whether Drive still has https://docs.google.com/presentation/d/p-1/edit was not read", body["error"])
        self.assertEqual([n for n, _ in self.tools()], ["import_to_google_slides", CHECK, CHECK, CHECK])
        self.assertEqual(screens.slides.records()["research/alpha"]["id"], "p-1")

    def test_a_check_that_gives_no_answer_neither_reuses_the_file_nor_makes_another(self):
        self.press()
        self.workspace.tools[CHECK] = ("API error in get_drive_shareable_link: <HttpError 500 when requesting "
                                       'https://example.test/files/p-1 returned "Internal error">', True)
        status, body = self.press()
        self.assertEqual(status, 503, body)
        self.assertIn("whether Drive still has https://docs.google.com/presentation/d/p-1/edit was not read", body["error"])
        self.assertEqual([n for n, _ in self.tools()], ["import_to_google_slides", CHECK])
        self.assertEqual(screens.slides.records()["research/alpha"]["id"], "p-1")

    def test_a_changed_deck_replaces_its_slides_file_in_place_so_its_link_and_sharing_stay(self):
        """sd:5761: each changed deck made a new owner-only file, so the brief's Deck row and Notion links went stale."""
        self.press()
        self.deck.write_bytes(b"pptx two")
        status, body = self.press()
        self.assertEqual(status, 200, body)
        [_, (name, arguments)] = self.tools()
        self.assertEqual(name, "update_drive_file")
        self.assertEqual((body["slides"]["id"], body["slides"]["link"], body["reused"], body["updated"], body.get("replaces")),
                         ("p-1", "https://docs.google.com/presentation/d/p-1/edit", False, True, None))
        self.assertEqual(set(arguments), {"user_google_email", "file_id", "file_path", "source_format"})
        self.assertEqual((arguments["user_google_email"], arguments["file_id"], arguments["source_format"]), ("work@example.test", "p-1", "pptx"))
        self.assertEqual(Path(arguments["file_path"]).parent, self.attachments)
        self.assertEqual(self.workspace.staged, [b"pptx two"])
        self.assertEqual(list(self.attachments.iterdir()), [], "the staged copy is removed after the call")
        self.assertEqual(screens.slides.records()["research/alpha"]["sha256"], hashlib.sha256(b"pptx two").hexdigest())
        status, body = self.press()
        self.assertEqual((status, body["reused"]), (200, True))
        self.assertEqual([n for n, _ in self.tools()][2:], [CHECK], "one read, no write")

    def test_another_account_makes_its_own_file_and_names_the_one_it_replaces(self):
        self.press()
        self.held.return_value = ({"google.accounts.work.email": "other@example.test"}, "")
        self.workspace.tools[screens.slides.TOOL] = (IMPORTED.replace("p-1", "p-2"), False)
        status, body = self.press()
        self.assertEqual((status, body["slides"]["id"], body["replaces"]["id"], body["updated"]), (200, "p-2", "p-1", False))
        self.assertEqual([(n, a["user_google_email"]) for n, a in self.tools()],
                         [("import_to_google_slides", "work@example.test"), ("import_to_google_slides", "other@example.test")])

    def test_a_slides_file_gone_from_drive_is_made_again(self):
        self.press()
        self.deck.write_bytes(b"pptx two")
        self.workspace.tools[UPDATE] = (
            'API error in update_drive_file: <HttpError 404 when requesting https://example.test/files/p-1 returned "File not found: p-1.">', True)
        self.workspace.tools[screens.slides.TOOL] = (IMPORTED.replace("p-1", "p-2"), False)
        status, body = self.press()
        self.assertEqual((status, body["slides"]["id"], body["replaces"]["id"]), (200, "p-2", "p-1"), body)
        self.assertEqual([n for n, _ in self.tools()], ["import_to_google_slides", "update_drive_file", "import_to_google_slides"])
        self.assertEqual(screens.slides.records()["research/alpha"]["id"], "p-2")


class TheMove(SlidesCase):
    """sd:15772: the import moved here from the Research plugin, which still builds the deck. What an earlier version
    left on disk is still found: the record of the Slides files, and the deck itself."""

    def test_the_record_stays_where_the_research_plugin_kept_it(self):
        self.assertEqual(screens.slides.store(), research.research_deck.state_dir() / "slides.json")
        # A record the Research plugin wrote before the move: this press reuses its Slides file and writes nothing.
        self.press()
        record = screens.slides.store().read_text(encoding="utf-8")
        screens.slides.store().unlink()
        self.workspace.calls.clear()
        research.research_deck.state_dir().mkdir(parents=True, exist_ok=True)
        (research.research_deck.state_dir() / "slides.json").write_text(record, encoding="utf-8")
        status, body = self.press()
        self.assertEqual((status, body["reused"], body["slides"]["id"]), (200, True, "p-1"))
        self.assertEqual([n for n, _ in self.tools()], [CHECK])

    def test_the_deck_is_the_one_the_research_plugins_build_wrote(self):
        """`built` is this plugin's own copy of the walk: it must name the file `research_deck.built` names, and none
        for a key that is no research checkout, a deck not built, or a linked file."""
        self.assertEqual(self.deck.relative_to(self.repo).as_posix(), "docs/dashboard/deck.pptx")
        (self.root / "research" / "plain").mkdir()
        other = brief(self.root, "research/beta")
        linked = brief(self.root, "research/gamma")
        (linked / "docs" / "dashboard").mkdir(parents=True)
        (linked / "docs" / "dashboard" / "deck.pptx").symlink_to(self.deck)
        for key, want in (("research/alpha", self.deck), ("research/beta", None), ("research/gamma", None),
                          ("research/plain", None), ("research/missing", None), ("../etc", None)):
            with self.subTest(key=key):
                self.assertEqual(screens.slides.built(key, self.root), want)
                self.assertEqual(research.research_deck.built(key, self.root), want)
        self.assertTrue(other.is_dir())


class TheRefusals(SlidesCase):
    def test_a_request_outwaits_the_status_probes_bound(self):
        """sd:6648: a request that waits no longer than the probe it reads gives up first under load."""
        self.assertGreater(self.http_timeout, screens.slides.PROBE_TIMEOUT)

    def test_no_built_deck_or_no_checkout_imports_nothing(self):
        self.deck.unlink()
        for key in ("research/alpha", "research/gone", "../research/alpha"):
            with self.subTest(key=key):
                status, body = self.press(key)
                self.assertEqual(status, 400)
                self.assertIn("has no built deck: press Build deck first", body["error"])
        self.assertEqual(self.workspace.calls, [])

    def test_no_work_account_turns_it_off_and_imports_nothing(self):
        self.held.return_value = ({"google.accounts.work.email": None}, "")
        status, body = self.press()
        self.assertEqual(status, 503)
        self.assertIn("needs the work Google account: the workflow database's google.accounts.work.email setting is unset", body["error"])
        status, read = self.ready()
        self.assertEqual((read["ready"], read["why"]), (False, "no work Google account: the workflow database's google.accounts.work.email setting is unset"))
        self.assertEqual(self.workspace.calls, [])

    def test_workspace_mcp_that_does_not_answer_turns_it_off_and_made_nothing(self):
        self.workspace.shutdown()
        self.workspace.server_close()
        status, read = self.ready()
        self.assertFalse(read["ready"])
        self.assertIn(f"workspace-mcp at {self.url} did not answer", read["why"])
        status, body = self.press()
        self.assertEqual(status, 503)
        self.assertTrue(body["error"].endswith("No Slides file was made."), body)

    def test_a_refused_import_made_nothing_and_an_unclear_answer_says_to_look_in_drive(self):
        self.workspace.tools[screens.slides.TOOL] = ("Unsupported source_format", True)
        status, body = self.press()
        self.assertEqual(status, 503)
        self.assertIn("workspace-mcp refused the import", body["error"])
        self.workspace.tools[screens.slides.TOOL] = ("Done.", False)
        status, body = self.press()
        self.assertEqual(status, 504)
        self.assertIn("Look in Drive before you press Import to Slides again", body["error"])
        self.assertFalse(screens.slides.store().exists())

    def test_a_refused_or_unclear_update_is_safe_to_press_again(self):
        self.press()
        self.deck.write_bytes(b"pptx two")
        self.workspace.tools[UPDATE] = ("API error in update_drive_file: <HttpError 403 returned \"forbidden\">", True)
        status, body = self.press()
        self.assertEqual(status, 503)
        self.assertIn("workspace-mcp refused the update", body["error"])
        self.assertIn("Press Import to Slides again to send this deck to the same file", body["error"])
        self.assertNotIn("still holds", body["error"], "a tool error may come after Drive took the upload")
        self.workspace.tools[UPDATE] = ("Done.", False)
        status, body = self.press()
        self.assertEqual(status, 504)
        self.assertIn("Press Import to Slides again: it updates the same file", body["error"])
        self.assertEqual(screens.slides.records()["research/alpha"]["sha256"], "", "Drive may hold either deck now")
        self.workspace.tools[UPDATE] = (UPDATED, False)
        status, body = self.press()
        self.assertEqual((status, body["slides"]["id"], body["updated"]), (200, "p-1", True))
        self.assertEqual([n for n, _ in self.tools()], ["import_to_google_slides"] + ["update_drive_file"] * 3)
        self.assertEqual(list(self.attachments.iterdir()), [])

    def test_an_import_whose_record_is_not_written_names_its_link(self):
        with mock.patch.object(screens.slides, "write_json", side_effect=OSError("disk full")):
            status, body = self.press()
        self.assertEqual(status, 503)
        self.assertIn("imported as https://docs.google.com/presentation/d/p-1/edit, but its record was not written: disk full", body["error"])

    def failing(self, data: bytes):
        """`write_json` that fails only the record naming `data`'s digest: the write after a call, not the one before it."""
        real, digest = screens.slides.write_json, hashlib.sha256(data).hexdigest()

        def write(path, value):
            if value["research/alpha"].get("sha256") == digest:
                raise OSError("disk full")
            return real(path, value)
        return mock.patch.object(screens.slides, "write_json", side_effect=write)

    def test_an_update_whose_record_is_not_written_updates_the_same_file_at_the_next_press(self):
        self.press()
        self.deck.write_bytes(b"pptx two")
        with self.failing(b"pptx two"):
            status, body = self.press()
        self.assertEqual(status, 503)
        self.assertIn("record was not written: disk full. A second press updates the same file again.", body["error"])
        status, body = self.press()
        self.assertEqual((status, body["slides"]["id"], body["updated"]), (200, "p-1", True))
        self.assertEqual([(n, a.get("file_id")) for n, a in self.tools()],
                         [("import_to_google_slides", None), ("update_drive_file", "p-1"), ("update_drive_file", "p-1")])

    def test_a_deck_restored_after_an_update_the_record_missed_is_sent_again(self):
        """Review of sd:5761: Drive took deck two, the record kept deck one's digest, and deck one rebuilt read as unchanged."""
        self.press()
        for name, unrecorded in (("record not written", lambda: self.failing(b"pptx two")),
                                 ("no clear answer", lambda: mock.patch.dict(self.workspace.tools, {UPDATE: ("Done.", False)}))):
            with self.subTest(name):
                self.deck.write_bytes(b"pptx two")
                with unrecorded():
                    status, _ = self.press()
                self.assertIn(status, (503, 504))
                self.deck.write_bytes(b"pptx one")
                calls = len(self.tools())
                status, body = self.press()
                self.assertEqual((status, body["reused"], [n for n, _ in self.tools()[calls:]]), (200, False, ["update_drive_file"]), body)

    def test_a_record_that_cannot_be_marked_before_an_update_sends_nothing(self):
        self.press()
        self.deck.write_bytes(b"pptx two")
        with mock.patch.object(screens.slides, "write_json", side_effect=OSError("disk full")):
            status, body = self.press()
        self.assertEqual(status, 503)
        self.assertIn("Nothing was sent", body["error"])
        self.assertEqual([n for n, _ in self.tools()], ["import_to_google_slides"])

    def test_a_deck_that_cannot_be_staged_sends_nothing(self):
        self.press()
        self.deck.write_bytes(b"pptx two")
        self.attachments.write_text("a file where the folder goes", encoding="utf-8")
        status, body = self.press()
        self.assertEqual(status, 503)
        self.assertIn("Nothing was imported: the deck was not staged for workspace-mcp", body["error"])
        self.assertEqual([n for n, _ in self.tools()], ["import_to_google_slides"])

    def test_an_unreadable_record_is_unknown_not_empty(self):
        screens.slides.store().parent.mkdir(parents=True, exist_ok=True)
        screens.slides.store().write_text("[]", encoding="utf-8")
        status, body = self.press()
        self.assertEqual(status, 503)
        self.assertIn("Nothing was imported", body["error"])
        self.assertEqual(self.ready()[0], 503)
        self.assertEqual(self.tools(), [])

    def test_a_request_names_one_checkout(self):
        for values in ({}, {"repo": 1}, {"repo": "research/alpha", "folder_id": "x"}):
            with self.subTest(values=values):
                status, body = self.post("/api/mezmo/slides", values)[::2]
                self.assertEqual(status, 400)
                self.assertIn("Send", body["error"])
