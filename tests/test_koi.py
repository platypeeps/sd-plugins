"""The Koi plugin (pack sd:8054), a plugin of its own since sd:15772: its page at /koi, listed under Home, and its
routes under /api/koi/. The pond and the fish are the Home plugin's assets, so every route says so when that plugin is
not installed, in place of a traceback.

Every test runs on a temporary database with no Home Assistant settings (`setUpModule`), so none reaches a real one.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.test_cutover import Plugged  # first: it puts the core and its test helpers on the path
from tests.test_pages import ROOT, core_without_ours, entries

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402

NOW = "2026-01-05T12:00:00Z"
NEEDS = "Koi needs the Home plugin: its assets hold the pond and the fish. Install it, then read again."


def setUpModule():
    """No test here reads this machine's Home Assistant settings: an empty config folder and no HA_* variables."""
    global _CONFIG, _ENV
    _CONFIG = tempfile.TemporaryDirectory()
    _ENV = mock.patch.dict("os.environ", {"SYSTEM_TOOLS_CONFIG": _CONFIG.name})
    _ENV.start()
    for name in ("HA_TOKEN", "HA_MCP_URL"):
        os.environ.pop(name, None)


def tearDownModule():
    _ENV.stop()
    _CONFIG.cleanup()


class WithoutHome(unittest.TestCase):
    """The Koi plugin installed alone: it loads, and each route gives its reason."""

    def setUp(self):
        pages, _, _, _, skipped = plugins.load(entries(["koi"]), core_without_ours(), v2.TYPES, dict(v2.ASSETS))
        self.assertEqual(skipped, [], "the page loads without the Home plugin")
        (self.page,) = [page for page in pages if page.routes == ("/koi",)]
        # An earlier test may have left the Home plugin's package loaded: its modules answer as on a machine without it.
        pond = importlib.import_module("sd_plugin_pages_koi.lib.koi_pond")
        self.home = self.enterContext(mock.patch.object(
            pond, "_home", side_effect=ModuleNotFoundError("No module named 'sd_plugin_pages_home'")))

    def api(self, path):
        return next(api for api in self.page.api if api.path == path)

    def test_the_read_answers_503_with_the_plugin_it_needs(self):
        self.assertEqual(self.api("/api/koi/pond").read(SimpleNamespace(connection=None, now=NOW)), (503, {"error": NEEDS}))
        self.home.assert_called()

    def test_a_write_is_refused_with_the_same_reason_and_writes_nothing(self):
        for path in ("/api/koi/water", "/api/koi/test"):
            with self.subTest(path=path), self.assertRaises(ValueError) as refused:
                self.api(path).write({"ph": 7.4}, None)
            self.assertEqual(str(refused.exception), NEEDS)

    def test_the_water_setting_names_the_reason_as_its_problem(self):
        (setting,) = self.page.settings
        self.assertEqual((setting.key, setting.lines), ("dashboard.koi_water", True))
        self.assertEqual(setting.problems("script.pond_water_25_change|25"), [NEEDS])


class WithHome(Plugged):
    """Both plugins on the core's server: the Koi page reads and writes the pond that Home's Map holds."""

    POINT = {"type": "Point", "coordinates": [1, 2]}

    def pond(self, **fields):
        status, _, body = self.post("/api/home/asset", {"kind": "pond", "name": "Pond", "geometry": self.POINT, "fields": fields})
        self.assertEqual(status, 200, body)
        return body["id"]

    def test_the_map_keeps_a_pond_that_holds_the_koi_pages_records(self):
        """Audit 2026-12-25: Delete removed the pond's row and, with it, the water log and every water test. The row
        is their only copy, and Home Assistant gives back ten days of changes at most."""
        pond = self.pond()
        for reading in ({"ph": 7.4}, {"ph": 7.6, "kh": 5}):
            self.assertEqual(self.post("/api/koi/test", reading)[0], 200)
        status, _, body = self.post("/api/home/asset/delete", {"id": pond})
        self.assertEqual((status, body), (409, {"error": "Pond holds 2 water tests, and no other place keeps them. "
                                                         "Nothing was deleted."}))
        (fields,) = self.connection.execute("SELECT fields FROM home_asset WHERE id = ?", (pond,)).fetchone()
        self.assertEqual([row["ph"] for row in json.loads(fields)["tests"]], [7.4, 7.6])

    def test_a_pond_that_holds_records_keeps_its_kind_so_delete_still_refuses(self):
        """Review of sd:15830: save stored the kind it was sent, and delete asks the stored kind which records to
        guard. A pond saved as a tree held "nothing", and the next delete removed its water tests."""
        pond = self.pond()
        self.assertEqual(self.post("/api/koi/test", {"ph": 7.4})[0], 200)
        status, _, body = self.post("/api/home/asset", {"id": pond, "kind": "tree", "name": "Pond", "geometry": self.POINT})
        self.assertEqual((status, body), (409, {"error": "Pond holds 1 water test, and no other place keeps them: its "
                                                         "kind stays pond. Nothing was saved."}))
        kind, fields = self.connection.execute("SELECT kind, fields FROM home_asset WHERE id = ?", (pond,)).fetchone()
        self.assertEqual((kind, [row["ph"] for row in json.loads(fields)["tests"]]), ("pond", [7.4]))
        self.assertEqual(self.post("/api/home/asset/delete", {"id": pond})[0], 409)
        # The same kind saves as before, and a pond that holds nothing may become another kind.
        self.assertEqual(self.post("/api/home/asset", {"id": pond, "kind": "pond", "name": "Koi pond", "geometry": self.POINT})[0], 200)
        empty = self.pond()
        self.assertEqual(self.post("/api/home/asset", {"id": empty, "kind": "tree", "name": "Oak", "geometry": self.POINT})[0], 200)

    def test_records_under_another_kind_are_kept_as_a_ponds_are(self):
        """Closing review of sd:15830: both guards asked the row's stored kind which fields to guard. A pond saved as a
        tree before the kind guard existed held "nothing" as a tree, so a delete removed its water tests, and a save
        of the tree's form replaced them."""
        pond = self.pond()
        self.assertEqual(self.post("/api/koi/test", {"ph": 7.4})[0], 200)
        self.connection.execute("UPDATE home_asset SET kind = 'tree' WHERE id = ?", (pond,))  # the row an older save left
        self.connection.commit()

        def stored():
            kind, fields = self.connection.execute("SELECT kind, fields FROM home_asset WHERE id = ?", (pond,)).fetchone()
            return kind, json.loads(fields)

        status, _, body = self.post("/api/home/asset/delete", {"id": pond})
        self.assertEqual((status, body), (409, {"error": "Pond holds 1 water test, and no other place keeps them. "
                                                         "Nothing was deleted."}))
        self.assertEqual([row["ph"] for row in stored()[1]["tests"]], [7.4], "the record is still there")
        # The tree's own form saves, and the record stays under it.
        tree = {"id": pond, "kind": "tree", "name": "Pond", "geometry": self.POINT, "fields": {"notes": "by the fence"}}
        self.assertEqual(self.post("/api/home/asset", tree)[0], 200)
        kind, fields = stored()
        self.assertEqual((kind, fields["notes"], [row["ph"] for row in fields["tests"]]), ("tree", "by the fence", [7.4]))
        # Another kind that keeps no water tests is refused; the kind that keeps them takes the row back.
        status, _, body = self.post("/api/home/asset", {**tree, "kind": "plant"})
        self.assertEqual((status, body), (409, {"error": "Pond holds 1 water test, and no other place keeps them: its "
                                                         "kind stays tree. Nothing was saved."}))
        self.assertEqual(self.post("/api/home/asset", {**tree, "kind": "pond"})[0], 200)
        kind, fields = stored()
        self.assertEqual((kind, [row["ph"] for row in fields["tests"]]), ("pond", [7.4]))
        self.assertEqual(self.post("/api/home/asset/delete", {"id": pond})[0], 409)

    def test_the_refusal_names_each_record_the_pond_holds(self):
        change = {"at": "2026-01-01T10:00:00+00:00", "entity": "script.pond_water_25_change", "percent": 25}
        synced = {"since": "2025-12-26T12:00:00+00:00", "to": "2026-01-05T12:00:00+00:00"}
        gap = {"from": "2025-12-01T00:00:00+00:00", "to": "2025-12-05T00:00:00+00:00"}
        cases = (({"water_log": [change]}, "1 water change"),
                 ({"water_log": [change, {**change, "at": "2026-01-03T10:00:00+00:00"}], "tests": [{"date": "2026-01-02", "ph": 7}],
                   "water_synced": synced, "water_gaps": [gap]},
                  "2 water changes, 1 water test, the days its water log covers and 1 gap in them"),
                 ({"water_synced": synced}, "the days its water log covers"))
        for fields, holds in cases:
            with self.subTest(holds=holds):
                pond = self.pond(**fields)
                status, _, body = self.post("/api/home/asset/delete", {"id": pond})
                self.assertEqual((status, body["error"]), (409, f"Pond holds {holds}, and no other place keeps them. Nothing was deleted."))
                self.connection.execute("DELETE FROM home_asset WHERE id = ?", (pond,))

    def test_a_pond_with_no_record_and_a_fish_are_deleted_as_before(self):
        """Only a server-written record keeps an asset: an empty one, a list left empty, and a fish's own log go."""
        empty = self.pond(volume_gal=4000, water_log=[], tests=[], water_gaps=[])
        status, _, fish = self.post("/api/home/asset", {"kind": "koi", "name": "Kohaku", "geometry": None,
                                                        "fields": {"log": [{"date": "2026-01-02", "size_in": 12, "weight_lb": None}]}})
        self.assertEqual(status, 200, fish)
        for asset in (empty, fish["id"]):
            with self.subTest(asset=asset):
                self.assertEqual(self.post("/api/home/asset/delete", {"id": asset})[0], 200)
        self.assertEqual(self.connection.execute("SELECT count(*) FROM home_asset").fetchone()[0], 0)
        self.assertEqual(self.post("/api/home/asset/delete", {"id": empty})[0], 404)

    def test_a_pond_with_no_water_scripts_asks_for_no_sync(self):
        """Audit 2026-12-25: with a pond and no `dashboard.koi_water` row the read said a sync was due, so each load of
        the page posted `/api/koi/water`, got its 409 and showed the reason the page already shows. A sync is due only
        when a script is named; once one is, a pond never synced is due."""
        from sd_db import writes

        self.pond()
        doc = json.loads(self.get("/api/koi/pond")[2])
        self.assertEqual(doc["reason"], "No water-change scripts: set dashboard.koi_water on Settings, one <entity_id>|<percent> line each.")
        self.assertEqual((doc["water"]["sync_due"], doc["water"]["unlogged"]), (False, 0))
        self.assertEqual(self.post("/api/koi/water", {})[0], 409, "the write still refuses, for a caller that asks")
        writes.set_setting(self.connection, "dashboard.koi_water", "script.pond_water_25_change|25\n")
        # Review of sd:15830: Home Assistant does not answer here, and the read still said a sync was due, so the page
        # posted a second read that fails the same way. No sync is due after a read that failed.
        doc = json.loads(self.get("/api/koi/pond")[2])
        self.assertIn("Water changes not read from Home Assistant: ", doc["reason"])
        self.assertIs(doc["water"]["sync_due"], False)
        pond = importlib.import_module("sd_plugin_pages_koi.lib.koi_pond")
        with mock.patch.object(pond, "_history", return_value=[]):
            doc = json.loads(self.get("/api/koi/pond")[2])
        self.assertEqual((doc["reason"], doc["water"]["sync_due"]), ("", True), "a pond never synced, with a read that answered")

    def test_the_read_counts_its_days_from_the_machines_own_day(self):
        """Second pass over the closing review of sd:15830: the read took the UTC day for a care task's overdue mark
        and for the days since the last water change, while a water test is recorded under the machine's own day. At
        03:00 UTC on 2026-01-06 it is still 2026-01-05 six hours west of UTC: a task due on the 5th is not overdue,
        and a change made at 14:00 on the 4th is one day old."""
        import time

        pond = importlib.import_module("sd_plugin_pages_koi.lib.koi_pond")
        asset = self.pond()
        change = {"at": "2026-01-04T20:00:00+00:00", "percent": 25, "entity": "script.pond_water_25_change"}
        evening = {**change, "at": "2026-01-06T02:00:00+00:00"}  # 20:00 on the 5th there: today's change, not tomorrow's
        self.assertEqual(self.post("/api/home/care", {"asset": asset, "title": "Water test", "due": "2026-01-05", "recurrence": "FREQ=WEEKLY"})[0], 200)
        with mock.patch.dict(os.environ, {"TZ": "Etc/GMT+6"}):
            time.tzset()
            self.addCleanup(time.tzset)
            for log, days, week in (([change], 1, 25), ([change, evening], 0, 50)):
                with self.subTest(changes=len(log)):
                    self.connection.execute("UPDATE home_asset SET fields = ? WHERE id = ?", (json.dumps({"water_log": log}), asset))
                    self.connection.commit()
                    doc = pond.document(self.connection, now="2026-01-06T03:00:00+00:00")
                    self.assertEqual((doc["pond"]["care"]["overdue"], [item["due"] for item in doc["pond"]["care"]["items"]]), (False, ["2026-01-05"]))
                    self.assertEqual((doc["water"]["days_since"], doc["water"]["week_percent"]), (days, week))
            late = pond.document(self.connection, now="2026-01-06T07:00:00+00:00")  # 01:00 on the 6th there
        self.assertIs(late["pond"]["care"]["overdue"], True, "the day after its due day the task is overdue")
        self.assertEqual(late["water"]["days_since"], 1)

    def test_the_page_and_its_read_answer_and_the_old_home_addresses_are_gone(self):
        status, _, body = self.get("/koi")
        self.assertEqual(status, 200, body[:300])
        self.assertIn("<title>Koi · system</title>", body)
        status, _, body = self.get("/api/koi/pond")
        self.assertEqual(status, 200, body[:300])
        doc = json.loads(body)
        # A fresh database names no water-change script, so the read is partial and says which setting to set.
        self.assertEqual((doc["state"], doc["pond"], doc["fish"], doc["pond_reason"]),
                         ("partial", None, [], "No pond yet: add a pond on the Map, then its fish here."))
        self.assertEqual(doc["reason"], "No water-change scripts: set dashboard.koi_water on Settings, one <entity_id>|<percent> line each.")
        self.assertEqual((doc["water"]["log"], doc["water"]["unlogged"], doc["water"]["sync_due"]), ([], 0, False))
        self.assertEqual(doc["tests"], ["ammonia", "nitrite", "nitrate", "ph", "kh", "temp"])
        self.assertEqual(len(doc["care"]), 4)
        # No redirect from the addresses Home held (operator ruling): they are not found.
        for old in ("/api/home/koi", "/home/koi"):
            with self.subTest(old=old):
                self.assertEqual(self.get(old)[0], 404)

    def test_home_keeps_no_koi_view_and_the_koi_page_loads_homes_attachments_before_its_own_script(self):
        home = (ROOT / "home" / "pages" / "home.html").read_text(encoding="utf-8")
        for gone in ('id="view-koi"', "home-koi.js", 'data-place-view="koi"'):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, home)
        self.assertFalse((ROOT / "home" / "pages" / "lib" / "home_koi.py").exists())
        koi = (ROOT / "koi" / "pages" / "koi.html").read_text(encoding="utf-8")
        order = [koi.index(f'src="/ui/{name}"') for name in ("home/home-attach.js", "koi/koi.js", "shell.js")]
        self.assertEqual(order, sorted(order))
        for there in ('id="koi-note"', 'id="koi-water"', 'id="koi-fish"', 'id="koi-form"', 'id="koi-care"'):
            with self.subTest(there=there):
                self.assertIn(there, koi)
        script = (ROOT / "koi" / "pages" / "static" / "koi.js").read_text(encoding="utf-8")
        self.assertEqual(sorted(set(re.findall(r"'(/api/[a-z/]+)'", script))),
                         ["/api/home/asset", "/api/home/asset/delete", "/api/home/care", "/api/koi/pond", "/api/koi/test", "/api/koi/water"])

    def test_the_water_setting_checks_each_line_with_homes_entity_rule(self):
        module = importlib.import_module("sd_plugin_pages_koi.koi")
        self.assertEqual(module._water("script.pond_water_25_change|25\n# a comment\n"), [])
        self.assertEqual(len(module._water("no bar here")), 1)
        self.assertNotEqual(module._water("no bar here"), [NEEDS])


if __name__ == "__main__":
    unittest.main()
