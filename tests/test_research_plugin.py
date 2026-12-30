"""The research plugin carries what the core drops in sd-workflow sd:13594 (sd:15111).

The core keeps its own copies until then, so each check here proves the plugin's copy is the one that runs: the
engine modules import from the plugin's `lib/`, `sd-research-kit` loads them and reads the plugin's standard, each
runner the page starts is the plugin's file, and no plugin file or test calls the core's research screens. The
core's `pack_module` finds a plugin module by its `sd_research_*` name in the plugin's `lib/`, so every one the core
lists has its file there.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.research_support import KIT, LIB, PACK, PACKAGE, PLUGIN, clean_environment, foreign, loaded, ours, plugins, screens, v2
from tests.test_pages import ROOT, core_uses, core_without_ours

#: What the plugin ships for the core and the kit, each an engine module in `lib/`.
ENGINE = ("sd_research_checklinks", "sd_research_deck", "sd_research_fonts", "sd_research_fonts_build",
          "sd_research_highlight", "sd_research_pins", "sd_research_publish", "sd_research_publish_base",
          "sd_research_publish_delivery", "sd_research_publish_hook", "sd_research_publish_images",
          "sd_research_publish_queue", "sd_research_publish_requests", "sd_research_publish_targets",
          "sd_research_publish_text", "sd_research_render", "sd_research_review", "sd_research_slides",
          "sd_research_tokens")
#: The core's Research screens, which sd:13594 deletes: no plugin file or test may call one.
CORE_RESEARCH = frozenset({"research_screen", "research_deck", "research_slides", "research_experiments"})

class TheEngine(unittest.TestCase):
    def test_every_module_the_core_lists_ships_in_the_plugins_lib(self):
        """`pack_module` looks for `lib/<name>.py` in the plugin registered under the name's prefix."""
        from sd_dashboard import PACK_MODULES, PLUGIN_MODULE

        listed = {name for name in PACK_MODULES if name.startswith("sd_research")}
        on_disk = {path.stem for path in (PACK / "lib" / "sd_pack").glob("sd_research_*.py")}
        self.assertLessEqual(listed | on_disk, set(ENGINE), "the core has a research module the plugin lacks")
        for name in ENGINE:
            with self.subTest(name=name):
                self.assertTrue((LIB / f"{name}.py").is_file())
                self.assertEqual(PLUGIN_MODULE.fullmatch(name).group(1), "research")

    def test_each_engine_module_imports_from_the_plugin(self):
        """Found without running it: `sd_research_render` needs python-markdown, which the kit fetches."""
        for name in ENGINE:
            with self.subTest(name=name):
                self.assertEqual(Path(importlib.util.find_spec(name).origin), LIB / f"{name}.py")
        ours(importlib.import_module("sd_research_publish"))
        self.assertEqual(foreign(), [])

    def test_the_kit_reads_the_plugins_standard_and_loads_its_engine(self):
        done = subprocess.run([sys.executable, str(KIT), "conventions"], capture_output=True, text=True, timeout=60,
                              env=clean_environment(), cwd=str(ROOT), check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), str(PLUGIN / "skills" / "sd-research-repo" / "references" / "conventions.md"))
        # What the kit's own `load` resolves each verb's module to.
        code = ("import importlib.machinery, importlib.util, json, sys\n"
                "loader = importlib.machinery.SourceFileLoader('kit', sys.argv[1])\n"
                "spec = importlib.util.spec_from_loader('kit', loader)\n"
                "kit = importlib.util.module_from_spec(spec); loader.exec_module(kit)\n"
                "print(json.dumps([kit.load(name).__file__ for name in sys.argv[2:]]))\n")
        done = subprocess.run([sys.executable, "-c", code, str(KIT), "sd_research_review", "sd_research_publish"],
                              capture_output=True, text=True, timeout=60, env=clean_environment(), check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [str(LIB / "sd_research_review.py"), str(LIB / "sd_research_publish.py")])

    def test_the_kit_without_a_core_says_how_to_name_one(self):
        environ = {key: value for key, value in clean_environment().items() if key != "SD_PACK"}
        with tempfile.TemporaryDirectory() as empty:
            environ["PATH"] = empty  # no sd here
            done = subprocess.run([sys.executable, str(KIT), "conventions"], capture_output=True, text=True,
                                  timeout=60, env=environ, check=False)
        self.assertEqual((done.returncode, done.stderr.strip()),
                         (1, "sd-research-kit: set SD_PACK to the sd-workflow checkout: no sd on PATH"))

    def test_a_core_that_holds_no_sd_lib_is_named(self):
        with tempfile.TemporaryDirectory() as empty:
            done = subprocess.run([sys.executable, str(KIT), "conventions"], capture_output=True, text=True,
                                  timeout=60, env=clean_environment(SD_PACK=empty), check=False)
        self.assertEqual((done.returncode, done.stderr.strip()),
                         (1, f"sd-research-kit: {Path(empty).resolve()} is not an sd-workflow checkout: it has no "
                             "lib/sd_pack/sd_lib.py"))


class TheRunners(unittest.TestCase):
    """The core ran its own file (`research_deck.py`); the plugin runs its. The experiments runner is the Mezmo plugin's
    since sd:15772 (tests/test_mezmo_experiments.py)."""

    def test_the_deck_runner_imports_as_a_runner(self):
        """Its usage line, not an ImportError: the file ran as `__main__` with `sd_dashboard` on the path."""
        from sd_dashboard.sweep import DASHBOARD

        deck = Path(screens.research_deck.__file__).resolve()
        done = subprocess.run([sys.executable, "-c", screens.research_screen.RUN, str(DASHBOARD), str(deck)],
                              capture_output=True, text=True, timeout=60, check=False,
                              env={**os.environ, "PYTHONPATH": str(PACK / "lib")})
        self.assertEqual((done.returncode, done.stderr.strip()),
                         (1, "usage: research_deck.py run <state file> <lock descriptor>"))

    def test_the_deck_runner_starts_the_plugins_kit(self):
        self.assertEqual(screens.research_deck.KIT, KIT)
        self.assertTrue(os.access(KIT, os.X_OK))


class TheJournalReaders(unittest.TestCase):
    """The page's own `Settle` reader (`DECK`): the core's `COMMANDS` answer these routes first until sd:13594 drops
    them, so nothing else runs this reader before the cutover. `EXPERIMENT` is the Mezmo page's since sd:15772."""

    def setUp(self):
        state = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}))
        loaded()
        self.page = importlib.import_module(f"{PACKAGE}.research")

    def test_a_deck_run_reads_running_done_failed_and_gone(self):
        deck = screens.research_deck
        self.assertEqual(self.page.DECK.handle({"id": "deck-20261020T120000Z"}, {}), {"id": "deck-20261020T120000Z"})
        self.assertIsNone(self.page.DECK.handle({"error": "busy"}, {}))
        runs = deck.state_dir() / "runs"
        runs.mkdir(parents=True)
        for state, code in (("done", 0), ("failed", 1)):
            run = f"deck-2026102{code}T120000Z"
            (runs / f"{run}.json").write_text(json.dumps({"id": run, "state": state, "reason": "kit exited 2" if code else None}))
            (runs / f"{run}.log").write_text("built\n")
            ended, text = self.page.DECK.look({"id": run})
            self.assertEqual((ended, text.splitlines()[0]), (code, f"run {run} {state}" + (": kit exited 2" if code else "")))
            self.assertIn("built", text)
        (runs / "deck-20261022T120000Z.json").write_text(json.dumps({"id": "x", "state": "running", "pid": os.getpid()}))
        self.assertIsNone(self.page.DECK.look({"id": "deck-20261022T120000Z"}))
        from sd_dashboard.command_journal import UNKNOWN

        ended, text = self.page.DECK.look({"id": "deck-20261023T120000Z"})
        self.assertEqual((ended, "state file is gone" in text), (UNKNOWN, True))


class TheSlidesHelper(unittest.TestCase):
    """The workspace-mcp call (sd:16443), as the attachment engine HOA and Home share makes it. Mezmo's Import to Slides
    makes it over HTTP (tests/test_mezmo_slides.py)."""

    def test_mezmo_and_the_attachments_run_the_research_plugins_one_helper(self):
        from tests.mezmo_support import screens as mezmo
        from tests.test_hoa_attach import drive_attach

        for user in (drive_attach, mezmo.slides):
            with self.subTest(user=user.__name__):
                self.assertEqual(Path(user.sd_research_slides.__file__).resolve(), LIB / "sd_research_slides.py")

    def test_a_copy_of_one_plugin_folder_is_skipped_at_load_naming_the_missing_helper(self):
        """Not at the first press: a page that loads without the helper offers an action that cannot run."""
        core_assets = {name: kind for name, kind in v2.ASSETS.items() if name not in v2.PLUGIN_ASSETS}
        with tempfile.TemporaryDirectory() as alone:
            root = Path(alone) / "mezmo"
            shutil.copytree(ROOT / "mezmo", root)
            entry = {"prefix": "mezmo", "root": str(root), "readable": True, "pages": str(root / "pages")}
            with mock.patch.dict(sys.modules):
                *_, skipped = plugins.load([entry], core_without_ours(), v2.TYPES, core_assets)
        self.assertIn("research/lib/sd_research_slides.py", str(skipped))

    def test_an_attachment_call_tells_did_nothing_from_not_known_and_ends_its_session(self):
        from tests.test_hoa_attach import drive_attach

        class Refused(Exception):
            """`local-mail-intake`'s `McpError`."""

        client = mock.Mock()
        intake = mock.Mock(McpError=Refused, Mcp=mock.Mock(return_value=client))
        core = drive_attach.sd_research_slides.notes_screen
        self.enterContext(mock.patch.object(core, "workspace", lambda: ("http://127.0.0.1:9/mcp", "", "")))
        self.enterContext(mock.patch.object(core, "mail_intake", lambda: intake))
        closed = self.enterContext(mock.patch.object(core, "close_session"))
        for connect, call, want in ((None, ["listed"], "listed"),
                                    (OSError("refused"), ["listed"], ConnectionError),
                                    (None, Refused("list: no such folder"), ConnectionError),
                                    (None, Refused("list: unparseable answer"), LookupError),
                                    (None, Refused("HTTP 502"), LookupError),
                                    (None, TimeoutError("timed out"), LookupError)):
            with self.subTest(connect=connect, call=call):
                closed.reset_mock()
                client.connect.side_effect, client.call.side_effect = connect, call
                if want == "listed":
                    self.assertEqual(drive_attach._call("list", {}, "the listing"), want)
                else:
                    with self.assertRaises(want):
                        drive_attach._call("list", {}, "the listing")
                closed.assert_called_once_with("http://127.0.0.1:9/mcp", client)


class TheManifest(unittest.TestCase):
    def test_sd_plugin_list_names_the_skills_agents_and_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            environ = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(Path(tmp) / "config"))
            sd = [sys.executable, str(PACK / "bin" / "sd"), "plugin"]
            added = subprocess.run([*sd, "add", str(PLUGIN)], capture_output=True, text=True, env=environ, timeout=60)
            self.assertEqual(added.returncode, 0, added.stderr)
            listed = subprocess.run([*sd, "list", "--json"], capture_output=True, text=True, env=environ, timeout=60)
            self.assertEqual(listed.returncode, 0, listed.stderr)
        # The core lists its built-in plugins too.
        (entry,) = [row for row in json.loads(listed.stdout) if row["prefix"] == "research"]
        self.assertEqual((entry["skills"], entry["agents"], entry["bin"]),
                         (["sd-research", "sd-research-repo"], ["sd-source-reader", "sd-claim-verifier"],
                          ["sd-research-kit"]))


class TheCutover(unittest.TestCase):
    #: Every plugin's pages and `lib/` code, the code the plugins share and the tests: `shared/` is where two plugins'
    #: calls now live.
    FILES = sorted([*ROOT.glob("*/pages/**/*.py"), *ROOT.glob("*/lib/**/*.py"), *(ROOT / "shared").glob("**/*.py"),
                    *(ROOT / "tests").glob("*.py")])

    def test_no_plugin_file_or_test_calls_the_cores_research_screens(self):
        for read in ("shared/drive_attach.py", "research/lib/sd_research_publish_queue.py", "mail/lib/sd_mail_email_draft.py"):
            self.assertIn(ROOT / read, self.FILES)
        for path in self.FILES:
            for module, name in sorted(core_uses(path)):
                with self.subTest(use=f"{path.relative_to(ROOT)}: {module}.{name}"):
                    self.assertFalse(module.removeprefix("sd_dashboard.") in CORE_RESEARCH
                                     or (module == "sd_dashboard" and name in CORE_RESEARCH))


if __name__ == "__main__":
    unittest.main()
