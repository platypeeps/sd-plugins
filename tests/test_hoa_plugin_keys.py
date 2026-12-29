"""The hoa plugin is one folder: its pages and every setting they read (sd:15432).

Until sd:15432 the settings sat in a second manifest under the same prefix in
the hoa repository, so only one of the two could be registered and /hoa had no
pages. Every name here is synthetic: the repository is public.
"""

from __future__ import annotations

import json
import re
import unittest

from tests.test_pages import ROOT

MANIFEST = json.loads((ROOT / "hoa" / "sd-plugin.json").read_text(encoding="utf-8"))
SETTINGS = ("google_account", "mission_export_dir", "core_bill_dir", "water_system_folder",
            "light_system_folder", "repos")


class OnePluginTest(unittest.TestCase):
    def test_the_manifest_holds_the_pages_and_every_setting(self):
        self.assertEqual("hoa", MANIFEST["prefix"])
        self.assertEqual("pages", MANIFEST["dashboard"]["pages"])
        self.assertEqual(sorted(SETTINGS), sorted(MANIFEST.get("config", {})))
        for key in SETTINGS:
            self.assertTrue(MANIFEST["config"][key]["description"], key)

    def test_the_drive_folders_take_an_id_not_a_path(self):
        # The map's attachments read hoa.water_system_folder (pack sd:6690) and
        # the street lights hoa.light_system_folder (pack sd:7667).
        for key in ("water_system_folder", "light_system_folder"):
            pattern = MANIFEST["config"][key]["pattern"]
            self.assertRegex("1AbC_d-EfGhIjKlMnOp", pattern, key)
            self.assertIsNone(re.match(pattern, "/Users/example/Drive"), key)


if __name__ == "__main__":
    unittest.main()
