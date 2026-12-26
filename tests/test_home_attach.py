"""Home map attachments (pack sd:8112): an asset's Drive folder, `<kind group>/<name> #<id>` under `home.drive_folder`,
through the home plugin's `home_attach`, the Home site of the one engine, `shared/drive_attach.py`. workspace-mcp is
the HOA tests' `Drive` stand-in behind `drive_attach._call`. Ported from the core's test_home_attach.py, which left
with the core's copy (pack 2f128e693)."""

from __future__ import annotations

import io
import unittest
from pathlib import Path
from unittest import mock

from tests.plugin_live import live
from tests.test_hoa_attach import FOLDER, Drive, drive_attach  # first: it puts the core's test helpers on the path
from tests.test_pages import ROOT

from sd_dashboard import source_intake
from sd_db import writes
from support import ScreenCase  # type: ignore[import-not-found]

hoa_attach, assets = live("home", "home_attach"), live("home", "home_assets")
HOME = hoa_attach.HOME


class TheHomeFolders(unittest.TestCase):
    def test_each_kind_files_under_its_group_and_koi_under_the_pond(self):
        key = "home.drive_folder"
        self.assertEqual(HOME.place({"id": 1, "kind": "gas-shutoff", "name": "Meter valve"}),
                         (key, [], ["Gas", ("Meter valve", " #1")]))
        self.assertEqual(HOME.place({"id": 2, "kind": "backflow", "name": "BF 1"}), (key, [], ["Irrigation", ("BF 1", " #2")]))
        self.assertEqual(HOME.place({"id": 3, "kind": "tree", "name": "Oak"}), (key, [], ["Plants", ("Oak", " #3")]))
        self.assertEqual(HOME.place({"id": 4, "kind": "pond", "name": "Pond"}), (key, [], ["Other", ("Pond", " #4")]))
        self.assertEqual(HOME.place({"id": 5, "kind": "koi", "name": "Kohaku", "pond": {"id": 4, "name": "Pond"}}),
                         (key, [], ["Other", ("Pond", " #4"), ("Kohaku", " #5")]))
        self.assertEqual(HOME.account, "home.google_account")


class TheOneEngine(unittest.TestCase):
    def test_both_plugins_run_one_engine_and_hold_no_copy_of_it(self):
        """The two modules were some 250 equal lines (audit 2026-12-25): a fix in one copy missed the other."""
        hoa = live("hoa", "hoa_attach")
        self.assertIs(hoa.drive_attach, hoa_attach.drive_attach)
        self.assertEqual(Path(drive_attach.__file__), ROOT / "shared" / "drive_attach.py")
        for module in (hoa, hoa_attach):
            for name in ("_children", "_folder", "_upload", "_reference", "_write", "_call", "ATTACHING"):
                with self.subTest(module=module.__name__, name=name):
                    self.assertFalse(hasattr(module, name), "the engine's, not a copy")
            self.assertEqual((module.SUFFIXES, module.UPLOAD_BYTES), (drive_attach.SUFFIXES, drive_attach.UPLOAD_BYTES))
        # Each module's routes still default to its own site.
        self.assertEqual((hoa.HOA.account, hoa_attach.HOME.account), ("hoa.google_account", "home.google_account"))


class Case(ScreenCase):
    def setUp(self):
        super().setUp()
        self.drive = Drive()
        self.drive.items = {"HROOT": []}
        for target, name, value in ((drive_attach, "_call", self.drive),
                                    (drive_attach.notes_screen, "workspace", lambda: ("http://localhost:8083/mcp", "", "")),
                                    (source_intake, "state_dir", lambda: Path(self.tmp.name) / "intake")):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        writes.set_setting(self.connection, "home.drive_folder", "HROOT")
        writes.set_setting(self.connection, "home.google_account", "x@example.invalid")
        self.oak = assets.save_asset(self.connection, kind="tree", name="Oak")

    def upload(self, asset):
        data = b"\xff\xd8 a picture"
        status, staged = source_intake.stage("Oak.jpg", str(len(data)), io.BytesIO(data), suffixes=hoa_attach.SUFFIXES,
                                             limit=hoa_attach.UPLOAD_BYTES)
        self.assertEqual(status, 200, staged)
        return hoa_attach.request({"asset": asset, "sha256": staged["sha256"], "name": "Oak.jpg"}, site=HOME)(self.connection)


class TheHomeAttachments(Case):
    def test_a_first_upload_makes_the_group_and_asset_folders_and_writes_into_them(self):
        listed = hoa_attach.listing(self.connection, {"asset": [str(self.oak["id"])]}, site=HOME)
        self.assertEqual((listed["folder"], listed["files"]), ("", []))
        self.assertEqual(self.drive.writes(), [], "a read makes no folder")
        status, body = self.upload(self.oak["id"])
        self.assertEqual(status, 200, body)
        made = [(tool, args.get("folder_name") or args.get("file_name"), args.get("parent_folder_id") or args.get("folder_id"))
                for tool, args in self.drive.writes()]
        self.assertEqual(made, [("create_drive_folder", "Plants", "HROOT"),
                                ("create_drive_folder", f"Oak #{self.oak['id']}", "NEW1"),
                                ("create_drive_file", "Oak.jpg", "NEW2")])
        listed = hoa_attach.listing(self.connection, {"asset": [str(self.oak["id"])]}, site=HOME)
        self.assertEqual(listed["folder"], "https://drive.google.com/drive/folders/NEW2")
        self.assertEqual([(f["name"], f["kind"]) for f in listed["files"]], [("Oak.jpg", "picture")])
        # A second upload finds both folders: none is made twice.
        self.upload(self.oak["id"])
        self.assertEqual([tool for tool, _ in self.drive.writes()].count("create_drive_folder"), 2)

    def test_a_koi_files_under_the_ponds_folder(self):
        pond = assets.save_asset(self.connection, kind="pond", name="Pond")
        fish = assets.save_asset(self.connection, kind="koi", name="Kohaku")
        self.drive.items["HROOT"] = [("Other", "OTH", FOLDER)]
        self.drive.items["OTH"] = [(f"Pond #{pond['id']}", "PND", FOLDER)]
        self.drive.items["PND"] = [(f"Kohaku #{fish['id']}", "KOH", FOLDER)]
        self.drive.items["KOH"] = []
        self.assertEqual(hoa_attach.listing(self.connection, {"asset": [str(fish["id"])]}, site=HOME)["folder"],
                         "https://drive.google.com/drive/folders/KOH")

    def folders(self):
        return [args["folder_name"] for tool, args in self.drive.writes() if tool == "create_drive_folder"]

    def files(self, asset):
        return [f["name"] for f in hoa_attach.listing(self.connection, {"asset": [str(asset)]}, site=HOME)["files"]]

    def test_same_named_assets_get_separate_folders(self):
        """Decision #49151: names repeat, so two trees named Oak keep their own files."""
        other = assets.save_asset(self.connection, kind="tree", name="Oak")
        self.upload(self.oak["id"])
        self.assertEqual(self.files(other["id"]), [], "the second Oak lists none of the first's files")
        self.upload(other["id"])
        self.assertEqual(self.folders(), ["Plants", f"Oak #{self.oak['id']}", f"Oak #{other['id']}"])

    def test_a_renamed_asset_still_lists_its_files_and_adds_no_folder(self):
        self.upload(self.oak["id"])
        assets.save_asset(self.connection, kind="tree", name="Red oak", asset=self.oak["id"])
        self.assertEqual(self.files(self.oak["id"]), ["Oak.jpg"])
        self.upload(self.oak["id"])
        self.assertEqual(self.folders(), ["Plants", f"Oak #{self.oak['id']}"], "the old folder, not renamed")

    def test_a_renamed_fish_and_a_renamed_pond_keep_the_fishs_files(self):
        pond = assets.save_asset(self.connection, kind="pond", name="Pond")
        fish = assets.save_asset(self.connection, kind="koi", name="Kohaku")
        self.upload(fish["id"])
        assets.save_asset(self.connection, kind="koi", name="Big Kohaku", asset=fish["id"])
        self.assertEqual(self.files(fish["id"]), ["Oak.jpg"])
        assets.save_asset(self.connection, kind="pond", name="Koi pond", asset=pond["id"])
        self.assertEqual(self.files(fish["id"]), ["Oak.jpg"])
        self.assertEqual(self.folders(), ["Other", f"Pond #{pond['id']}", f"Kohaku #{fish['id']}"])

    def test_an_unset_root_lists_no_folder_and_an_upload_names_the_setting(self):
        writes.set_setting(self.connection, "home.drive_folder", None)
        listed = hoa_attach.listing(self.connection, {"asset": [str(self.oak["id"])]}, site=HOME)
        self.assertEqual((listed["folder"], listed["files"]), ("", []))
        status, body = self.upload(self.oak["id"])
        self.assertEqual(status, 503)
        self.assertIn("Nothing was written: home.drive_folder is not set", body["error"])
        # Review of sd:8112: sd config refuses a home.* key, so the remedy names Settings, where the key is set.
        self.assertIn("Settings", body["error"])
        self.assertNotIn("sd config set", body["error"])
        self.assertEqual(self.drive.calls, [], "Drive is not asked")

    def test_settings_never_held_list_no_folder_and_an_upload_names_them(self):
        """Review of sd:8112: on a fresh install neither key has a row; read_settings omits both, not None."""
        self.connection.execute("DELETE FROM state WHERE kind = 'setting' AND key IN (?, ?)",
                                ("home.drive_folder", "home.google_account"))
        self.connection.commit()
        listed = hoa_attach.listing(self.connection, {"asset": [str(self.oak["id"])]}, site=HOME)
        self.assertEqual((listed["folder"], listed["files"]), ("", []))
        status, body = self.upload(self.oak["id"])
        self.assertEqual(status, 503)
        self.assertIn("is not set", body["error"])
        self.assertEqual(self.drive.calls, [], "Drive is not asked")

    def test_an_unknown_asset_is_named(self):
        with self.assertRaisesRegex(ValueError, "Name the asset"):
            hoa_attach.request({"asset": "Oak", "link": "https://drive.google.com/x"}, site=HOME)
        got = hoa_attach.listing(self.connection, {"asset": ["999"]}, site=HOME)
        self.assertEqual(got[0], 400)


if __name__ == "__main__":
    unittest.main()
