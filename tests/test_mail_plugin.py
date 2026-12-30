"""The mail plugin carries what the core drops in sd-workflow sd:13652 (sd:15142).

It has no page: Tasks, Decide and Today stay the core's, and call these modules by name through the core's
`pack_module`, which finds `sd_mail_*` in the `lib/` of the plugin registered as `mail`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.mail_support import LIB, PLUGIN
from tests.test_pages import PACK, ROOT, core_uses

import sd_mail_realm_sweep as realm_sweep  # noqa: E402

MODULES = ("sd_mail_email_draft", "sd_mail_realm_sweep", "sd_mail_sweep", "sd_mail_today_mail")
#: The core's mail modules, which sd:13652 deletes or cuts to their realm-free parts.
CORE_MAIL = frozenset({"realm_sweep", "email_draft", "today_mail"})
#: The core's `sweep` parts no realm owns: the hoa, research and mail plugins start their runs with them.
SWEEP_KEPT = frozenset({"DASHBOARD", "lock_held", "judged", "since", "spawn", "state_dir"})
#: Each file that still calls one: sd:13652 keeps that part in the core, or this repository repoints the file first.
#: sd:15772: the experiments and the Slides import moved to the Mezmo plugin, and the Calendar page reads a realm's
#: Google account as the Slides import does (`realm_sweep.held`, `account`).
#: sd:16139: the sweep's runner starts claude with the core's `realm_sweep.ask`, which holds the plugin's budget.
DEFERRED = frozenset({"hoa/pages/lib/hoa_download.py", "research/lib/sd_research_publish_queue.py",
                      "mezmo/pages/lib/experiments.py", "mezmo/pages/lib/slides.py", "calendar/pages/calendar.py",
                      "tests/test_mezmo_experiments.py", "tests/test_mezmo_slides.py", "tests/test_calendar_page.py",
                      "mail/lib/sd_mail_realm_sweep.py", "tests/test_mail_email_draft.py", "tests/team_support.py"})


class TheLookup(unittest.TestCase):
    def test_the_core_finds_each_module_in_the_registered_plugin(self):
        code = ("import json, sys\nsys.path[:0] = sys.argv[1:3]\nfrom sd_dashboard import pack_module\n"
                "print(json.dumps([pack_module(name).__file__ for name in sys.argv[3:]]))\n")
        with tempfile.TemporaryDirectory() as tmp:
            environ = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(Path(tmp) / "config"), PYTHONDONTWRITEBYTECODE="1")
            look = [sys.executable, "-c", code, str(PACK / "lib"), str(PACK / "dashboard"), *MODULES]
            absent = subprocess.run(look, capture_output=True, text=True, env=environ, timeout=60)
            self.assertIn("ships with the mail plugin, which is not registered here", absent.stderr)
            added = subprocess.run([sys.executable, str(PACK / "bin" / "sd"), "plugin", "add", str(PLUGIN)],
                                   capture_output=True, text=True, env=environ, timeout=60)
            self.assertEqual(added.returncode, 0, added.stderr)
            found = subprocess.run(look, capture_output=True, text=True, env=environ, timeout=60)
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertEqual(json.loads(found.stdout), [str(LIB / f"{name}.py") for name in MODULES])


class TheSettings(unittest.TestCase):
    def test_the_manifest_declares_each_setting_the_sweeps_read(self):
        """sd:16442. A key the runner reads and the manifest lacks could not be set; the reverse would do nothing."""
        declared = json.loads((PLUGIN / "sd-plugin.json").read_text(encoding="utf-8")).get("config", {})
        self.assertEqual(sorted(declared), sorted(f"{realm}_{name}" for realm, names in realm_sweep.SETTINGS.items()
                                                  for name in names))

    def test_sd_config_lists_the_settings_of_the_registered_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            environ = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(Path(tmp) / "config"), PYTHONDONTWRITEBYTECODE="1")
            for verb in (["plugin", "add", str(PLUGIN)], ["config", "list", "mail", "--json"]):
                done = subprocess.run([sys.executable, str(PACK / "bin" / "sd"), *verb], capture_output=True, text=True,
                                      env=environ, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("work_followups_repo", json.loads(done.stdout))


class TheCutover(unittest.TestCase):
    def test_only_the_deferred_files_call_the_cores_mail_modules(self):
        # The text, not `core_uses`: the publish queue names the module in an `importlib` string.
        call = re.compile(rf"sd_dashboard(?:\.| import [^\n]*\b)(?:{'|'.join(sorted(CORE_MAIL))})\b")
        files = [*ROOT.glob("*/lib/*.py"), *ROOT.glob("*/pages/**/*.py"), *(ROOT / "tests").glob("*.py")]
        calls = {str(path.relative_to(ROOT)) for path in files if call.search(path.read_text(encoding="utf-8"))}
        self.assertEqual(calls, DEFERRED)

    def test_the_plugin_uses_only_the_realm_free_parts_of_the_cores_sweep(self):
        for path in sorted(LIB.glob("*.py")):
            used = {name for module, name in core_uses(path) if module == "sd_dashboard.sweep"}
            with self.subTest(file=path.name):
                self.assertLessEqual(used, SWEEP_KEPT)


if __name__ == "__main__":
    unittest.main()
