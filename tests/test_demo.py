"""The demo plugin (sd:15419): one page and one config key, to try Settings > Plugins on (sd-workflow sd:15418).

Every name here is synthetic: the repository is public.
"""

from __future__ import annotations

import importlib
import json
import re
import tempfile
import unittest
from pathlib import Path

from tests.test_cutover import Plugged
from tests.test_pages import ROOT, core_without_ours, entries

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402
from sd_dashboard.v2.pages import Read  # noqa: E402
from sd_db import connect  # noqa: E402
from sd_db.migrate import initialise  # noqa: E402
from sd_db.writes import set_setting  # noqa: E402

MANIFEST = json.loads((ROOT / "demo" / "sd-plugin.json").read_text(encoding="utf-8"))


def page():
    plugins.load([e for e in entries() if e["prefix"] == "demo"], core_without_ours(), v2.TYPES, {})
    return importlib.import_module("sd_plugin_pages_demo.demo")


class TheRead(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "sd.db"
        initialise(path)
        self.db = connect(path)
        self.addCleanup(self.db.close)
        self.page = page()

    def read(self):
        return self.page.PAGE.api[0].read(Read(connection=self.db))

    def test_an_unset_greeting_reads_as_unset(self):
        self.assertEqual(self.read(), {"greeting": None, "change": self.page.CHANGE})

    def test_the_set_greeting_reads_back_as_data(self):
        for value in ("Hello, operator", "Grüße <b>x</b> & 'y'"):
            with self.subTest(value=value):
                set_setting(self.db, "demo.greeting", value)
                self.assertEqual(self.read()["greeting"], value)


class TheIssuesHook(unittest.TestCase):
    """Pack sd:15772: a plugin adds the issues of its own tracker to Tickets through its page's `issues`."""

    def test_the_page_adds_one_synthetic_issue_in_the_shape_tickets_draws(self):
        rows = page().PAGE.issues(Read(connection=None))
        self.assertEqual(rows, [{"key": "demo:1", "tracker": "Demo", "ref": "#1", "title": "An issue the demo plugin adds",
                                 "state": "open", "reason": "filed"}])


class TheManifest(unittest.TestCase):
    def test_it_declares_one_page_folder_and_one_key(self):
        self.assertEqual(MANIFEST["prefix"], "demo")
        self.assertEqual(MANIFEST["dashboard"], {"pages": "pages"})
        self.assertEqual(list(MANIFEST["config"]), ["greeting"])

    def test_the_key_takes_one_short_line(self):
        pattern = MANIFEST["config"]["greeting"]["pattern"]
        for value in ("Hello", "Grüße, operator", "x" * 80):
            with self.subTest(value=value):
                self.assertIsNotNone(re.fullmatch(pattern, value))
        for value in ("", "a\nb", "a\rb", "x" * 81):
            with self.subTest(value=value):
                self.assertIsNone(re.fullmatch(pattern, value))


class Served(Plugged):
    def test_the_read_answers(self):
        status, _, body = self.get("/api/demo/page")
        self.assertEqual(status, 200, body)
        self.assertIn("greeting", json.loads(body))


if __name__ == "__main__":
    unittest.main()
