"""Home's Map reads its map services from Settings rows (audit 2026-12-25).

The module held one county's map services and the code of its coordinate system, in a public repository. They are the
rows `home_map.SERVICES` names, a map with a row unset draws on plain ground and names the rows, and no service is
called for it. No test here calls one either: `home_map._get` is patched, and every address is `example.test`.
"""

from __future__ import annotations

import json
import re
from unittest import mock

from tests.test_cutover import Plugged, lib  # first: it puts the core and its test helpers on the path
from tests.test_pages import ROOT

from sd_db import writes  # noqa: E402

NOW = "2026-01-05T12:00:00Z"
ADDRESS = "1 Example Way, Example Town"
JPEG = b"\xff\xd8\xff\xe0 synthetic"
LOCATOR = "https://gis.example.test/locator/GeocodeServer/findAddressCandidates"
AERIAL = "https://gis.example.test/aerial-2024/ImageServer/exportImage"
UNSET = ("The map has no aerial: set %s on Settings, to the address locator, the aerial and the EPSG code of the map's "
         "projected coordinate system (feet).")


class TheMapServices(Plugged):
    def setUp(self):
        super().setUp()
        self.map = lib("home", "home_map")
        self.calls = []
        self.enterContext(mock.patch.object(self.map, "_get", self.answer))
        writes.set_setting(self.connection, self.map.KEY, ADDRESS)

    def answer(self, url, *, timeout):
        self.calls.append(url)
        if url.startswith(LOCATOR):
            return json.dumps({"candidates": [{"address": "1 EXAMPLE WAY", "location": {"x": 1000.0, "y": 2000.0}}]}).encode()
        return JPEG

    def rows(self, locator=LOCATOR, aerial=AERIAL, sr="99999"):
        for key, value in zip(self.map.SERVICES, (locator, aerial, sr), strict=True):
            writes.set_setting(self.connection, key, value)

    def test_a_map_with_no_service_rows_names_them_and_calls_nothing(self):
        asset = {"kind": "tree", "name": "Oak", "geometry": {"type": "Point", "coordinates": [1, 2]}}
        self.assertEqual(self.post("/api/home/asset", asset)[0], 200)
        doc = self.map.document(self.connection, now=NOW)
        self.assertEqual((doc["state"], doc["bbox"], doc["aerial"]), ("partial", None, None))
        self.assertEqual(doc["reason"], UNSET % "dashboard.home_map_locator, dashboard.home_map_aerial and dashboard.home_map_sr")
        self.assertEqual([one["name"] for one in doc["assets"]], ["Oak"])
        self.assertEqual(self.map.aerial_route(self.connection), (404, {"error": doc["reason"]}))
        self.assertEqual(self.calls, [], "no service is called for a map that names none")

    def test_the_rows_name_the_locator_the_aerial_and_the_coordinate_system(self):
        self.rows()
        doc = self.map.document(self.connection, now=NOW)
        self.assertEqual((doc["state"], doc["reason"], doc["bbox"]), ("read", "", [800.0, 1800.0, 1800.0, 2200.0]))
        self.assertEqual(self.map.aerial_route(self.connection), (200, JPEG, "image/jpeg"))
        locator, aerial = self.calls
        self.assertTrue(locator.startswith(LOCATOR + "?") and "outSR=99999" in locator, locator)
        self.assertTrue(aerial.startswith(AERIAL + "?") and "bboxSR=99999" in aerial and "imageSR=99999" in aerial, aerial)
        self.map.document(self.connection, now=NOW)
        self.assertEqual(self.map.aerial_route(self.connection)[1], JPEG)
        self.assertEqual(len(self.calls), 2, "the place and the aerial are cached")

    def test_a_row_that_is_no_https_address_or_no_code_is_named_and_never_opened(self):
        """A row is the operator's text: `urlopen` would read a `file:` address, so only https is asked."""
        cases = ((dict(locator="http://example.test/find"), "dashboard.home_map_locator"),
                 (dict(aerial="file:///etc/hosts"), "dashboard.home_map_aerial"),
                 (dict(aerial="https://example.test/a b"), "dashboard.home_map_aerial"),
                 (dict(sr="feet"), "dashboard.home_map_sr"),
                 (dict(locator=None, sr=None), "dashboard.home_map_locator and dashboard.home_map_sr"))
        for rows, named in cases:
            with self.subTest(rows=rows):
                self.rows(**rows)
                self.assertEqual(self.map.document(self.connection, now=NOW)["reason"], UNSET % named)
                self.assertEqual(self.calls, [])

    def test_a_new_aerial_address_is_a_new_fetch(self):
        """The cache is the services' too: a row that names next year's aerial does not serve this year's picture."""
        self.rows()
        self.map.aerial_route(self.connection)
        self.rows(aerial=AERIAL.replace("2024", "2026"))
        self.assertEqual(self.map.aerial_route(self.connection)[1], JPEG)
        self.assertEqual([url.split("?")[0] for url in self.calls], [LOCATOR, AERIAL, LOCATOR, AERIAL.replace("2024", "2026")])

    def test_the_page_declares_the_rows_and_the_plugin_names_no_service(self):
        declared = {entry.key: entry for entry in self.pages["/home"].settings}
        for key, (_, pattern) in self.map.SERVICES.items():
            self.assertEqual(declared[key].pattern, pattern)
        self.assertNotRegex((ROOT / "home/pages/lib/home_map.py").read_text(encoding="utf-8"), r"https://\w")
        for path in sorted((ROOT / "home").rglob("*")):
            if path.suffix in (".py", ".js", ".html", ".css", ".json", ".md"):
                self.assertEqual(re.findall(r"EPSG:\d+", path.read_text(encoding="utf-8")), [], path)
