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
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.research_support import KIT, LIB, PACK, PACKAGE, PLUGIN, clean_environment, foreign, loaded, ours, screens
from tests.test_pages import ROOT, core_uses

#: What the plugin ships for the core and the kit, each an engine module in `lib/`.
ENGINE = ("sd_research_checklinks", "sd_research_deck", "sd_research_fonts", "sd_research_fonts_build",
          "sd_research_highlight", "sd_research_pins", "sd_research_publish", "sd_research_publish_base",
          "sd_research_publish_delivery", "sd_research_publish_hook", "sd_research_publish_images",
          "sd_research_publish_queue", "sd_research_publish_requests", "sd_research_publish_targets",
          "sd_research_publish_text", "sd_research_render", "sd_research_review", "sd_research_tokens")
#: The core's Research screens, which sd:13594 deletes: no plugin file or test may call one.
CORE_RESEARCH = frozenset({"research_screen", "research_deck", "research_slides", "research_experiments"})
#: Each use left until its own item lands: the HOA and Home attachments call workspace-mcp through the core's
#: `research_slides._call`, which sd:13594 must keep in the core (as a general workspace-mcp call) before it deletes
#: the rest; this repository then repoints both.
DEFERRED = {(f"{prefix}/pages/lib/{prefix}_attach.py", module, name): "sd:13594"
            for prefix in ("hoa", "home")
            for module, name in (("sd_dashboard", "research_slides"), ("sd_dashboard.research_slides", "_call"),
                                 ("sd_dashboard.research_slides", "SLIDES_TIMEOUT"))}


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
    """The core ran its own files (`-m sd_dashboard.research_experiments`, `research_deck.py`); the plugin runs its."""

    def test_the_experiments_runner_is_the_plugins_file_and_imports_as_a_runner(self):
        runner = screens.research_experiments.RUNNER
        self.assertEqual(runner[-1], str(Path(screens.research_experiments.__file__).resolve()))
        done = subprocess.run([*runner, "help"], capture_output=True, text=True, timeout=60, check=False,
                              env={**os.environ, "PYTHONPATH": str(PACK / "lib")})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.strip(), "the runner printed its help")

    def test_the_deck_runner_imports_as_a_runner(self):
        """Its usage line, not an ImportError: the file ran as `__main__` with `sd_dashboard` on the path."""
        from sd_dashboard.sweep import DASHBOARD

        deck = Path(screens.research_deck.__file__).resolve()
        done = subprocess.run([sys.executable, "-c", screens.research_experiments.RUN, str(DASHBOARD), str(deck)],
                              capture_output=True, text=True, timeout=60, check=False,
                              env={**os.environ, "PYTHONPATH": str(PACK / "lib")})
        self.assertEqual((done.returncode, done.stderr.strip()),
                         (1, "usage: research_deck.py run <state file> <lock descriptor>"))

    def test_the_deck_runner_starts_the_plugins_kit(self):
        self.assertEqual(screens.research_deck.KIT, KIT)
        self.assertTrue(os.access(KIT, os.X_OK))


class TheJournalReaders(unittest.TestCase):
    """The page's own `Settle` readers (`DECK`, `EXPERIMENT`): the core's `COMMANDS` answer these routes first until
    sd:13594 drops them, so nothing else runs these readers before the cutover."""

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

    def test_an_experiment_run_reads_running_done_and_failed(self):
        state = screens.research_experiments.state_dir()
        self.assertEqual(self.page.EXPERIMENT.handle({"run": "r1"}, {}), {"run": "r1"})
        self.assertIsNone(self.page.EXPERIMENT.handle({"run": 7}, {}))
        for name, record, code in (("done", {"state": "done"}, 0), ("failed", {"state": "failed", "reason": "no model"}, 1),
                                   ("running", {"state": "running", "pid": os.getpid()}, None)):
            folder = state / "runs" / name
            folder.mkdir(parents=True)
            (folder / "request.json").write_text(json.dumps({"verb": "list"}))
            (folder / "record.json").write_text(json.dumps(record))
            found = self.page.EXPERIMENT.look({"run": name})
            if code is None:
                self.assertIsNone(found)
            else:
                self.assertEqual((found[0], found[1].splitlines()[0]),
                                 (code, f"run {name} {record['state']}" + (": no model" if code else "")))


class TheManifest(unittest.TestCase):
    def test_sd_plugin_list_names_the_skills_agents_and_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            environ = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(Path(tmp) / "config"))
            sd = [sys.executable, str(PACK / "bin" / "sd"), "plugin"]
            added = subprocess.run([*sd, "add", str(PLUGIN)], capture_output=True, text=True, env=environ, timeout=60)
            self.assertEqual(added.returncode, 0, added.stderr)
            listed = subprocess.run([*sd, "list", "--json"], capture_output=True, text=True, env=environ, timeout=60)
            self.assertEqual(listed.returncode, 0, listed.stderr)
        (entry,) = json.loads(listed.stdout)
        self.assertEqual((entry["skills"], entry["agents"], entry["bin"]),
                         (["sd-research", "sd-research-repo"], ["sd-source-reader", "sd-claim-verifier"],
                          ["sd-research-kit"]))


class TheCutover(unittest.TestCase):
    def test_no_plugin_file_or_test_calls_the_cores_research_screens(self):
        files = sorted([*ROOT.glob("*/pages/**/*.py"), *(ROOT / "tests").glob("*.py")])
        for path in files:
            for module, name in sorted(core_uses(path)):
                if (str(path.relative_to(ROOT)), module, name) in DEFERRED:
                    continue
                with self.subTest(use=f"{path.relative_to(ROOT)}: {module}.{name}"):
                    self.assertFalse(module.removeprefix("sd_dashboard.") in CORE_RESEARCH
                                     or (module == "sd_dashboard" and name in CORE_RESEARCH))


if __name__ == "__main__":
    unittest.main()
