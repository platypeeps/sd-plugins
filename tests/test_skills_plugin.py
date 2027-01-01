"""The skills commands and board votes answer from the plugins as they do from the core (sd:16811)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.skills_support import HOA_LIB, LIB, PACK, PLUGIN, ROOT, clean_environment, sd

import sd_db  # noqa: E402 - on the path once tests.skills_support ran

#: How sd:16812 reaches each module from the core: through the registered plugin, by its prefix.
LOOKUP = """import sys
sys.path[:0] = [{dashboard!r}, {lib!r}, {pack!r}]
import sd_dashboard, sd_main_plugin
try:
    print(({call}).__file__)
except ImportError as error:
    print(error)
"""
CALLS = {"sd_dashboard.pack_module('sd_skills_catalog')": ("skills", LIB / "sd_skills_catalog.py"),
         "sd_main_plugin.module('skills', 'sd_skill')": ("skills", LIB / "sd_skill.py"),
         "sd_main_plugin.module('skills', 'sd_skill_adopt_cli')": ("skills", LIB / "sd_skill_adopt_cli.py"),
         "sd_main_plugin.module('hoa', 'sd_votes')": ("hoa", HOA_LIB / "sd_votes.py")}


class Scratch(unittest.TestCase):
    """A scratch home with a database, a registered `hoa` checkout, and the built-in Skills page off."""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.env = clean_environment(HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / "config"))
        sd_db.initialise(home=self.home)
        self.checkout = self.home / "repos" / "hoa"
        self.checkout.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.checkout)], check=True, capture_output=True, env=self.env)
        with sd_db.connect(sd_db.default_path(self.home), write=True) as connection:
            sd_db.upsert_repo(connection, "~/repos/hoa")
            sd_db.record_skill_use(connection, "sd-check", surface="claude")
        connection.close()

    def run_sd(self, *args, core=False):
        return sd(*args, core=core, env=self.env, cwd=self.checkout)

    def register(self, *prefixes):
        self.run_sd("plugin", "remove", "skills", core=True)  # the pack's built-in holds the prefix until sd:16812
        for prefix in prefixes:
            added = self.run_sd("plugin", "add", str(ROOT / prefix), core=True)
            self.assertEqual(added.returncode, 0, added.stderr)


class TheCommands(Scratch):
    def test_each_verb_answers_as_the_cores_does(self):
        self.register("skills", "hoa")
        vote = ("votes", "add", "CI-1", "--votes", "Ada Yes; Ben No", "--outcome", "adopted")
        self.assertEqual(self.run_sd(*vote).returncode, 0)
        for args in (("skill", "list"), ("skill", "list", "--usage"), ("skill", "list", "--json"), ("skill", "--help"),
                     ("skill", "intake", "--help"), ("skill", "review", "--help"), ("skill", "intake", "--tracked"),
                     ("skill-adopt", "--help"), ("votes", "--help"), ("votes", "list"), ("votes", "show", "CI-1", "--json")):
            with self.subTest(args=args):
                mine, core = self.run_sd(*args), self.run_sd(*args, core=True)
                self.assertEqual((mine.returncode, mine.stderr), (0, ""))
                if "--json" in args and args[0] == "skill":
                    mine, core = (json.loads(each.stdout) for each in (mine, core))
                    self.assertEqual(mine.pop("observed_at")[:10], core.pop("observed_at")[:10])
                    self.assertEqual(mine, core)
                    self.assertGreater(len(mine["skills"]), 8)
                else:
                    self.assertEqual(mine.stdout, core.stdout)
                    self.assertTrue(mine.stdout)


class TheLookup(Scratch):
    def ask(self, call):
        code = LOOKUP.format(call=call, dashboard=str(PACK / "dashboard"), lib=str(PACK / "lib"), pack=str(PACK / "lib" / "sd_pack"))
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_the_core_finds_each_module_by_its_plugins_prefix(self):
        self.register("skills", "hoa")
        for call, (prefix, path) in CALLS.items():
            with self.subTest(call=call):
                self.assertTrue(path.is_file(), path)
                # The core's own copy answers a name it still holds, as its folder is first on the path (until sd:16812).
                self.assertIn(self.ask(call), (str(path), str(PACK.resolve() / "lib" / "sd_pack" / path.name)))

    def test_without_the_plugin_the_lookup_names_it(self):
        self.run_sd("plugin", "remove", "skills", core=True)
        for call, (prefix, path) in CALLS.items():
            with self.subTest(call=call):
                self.assertIn(f"{path.stem} ships with the {prefix} plugin, which is not registered here", self.ask(call))


class TheManifest(Scratch):
    def test_the_prefix_is_free_once_the_built_in_page_is_off(self):
        """The clash the README names: the pack's built-in Skills page holds the prefix while it is on."""
        if (PACK / "plugins" / "skills" / "sd-plugin.json").is_file():
            refused = self.run_sd("plugin", "add", str(PLUGIN), core=True)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("skills", refused.stderr)
        self.register("skills")
        listed = json.loads(self.run_sd("plugin", "list", "--json", core=True).stdout)
        self.assertEqual([row["root"] for row in listed if row["prefix"] == "skills"], [str(PLUGIN)])


class TheSource(unittest.TestCase):
    def test_no_plugin_file_reads_a_module_the_core_drops(self):
        """sd:16812 deletes these: a name left behind would answer today and fail then."""
        gone = ("from sd_db import skills_catalog", "from sd_db import votes", "sd_db.skills_catalog", "sd_db.votes import",
                "from sd_dashboard import skills_screen", "from sd_dashboard import skill_intake")
        files = [path for folder in ("skills", "hoa", "team") for path in (ROOT / folder).rglob("*.py")]
        self.assertIn(LIB / "sd_skill.py", files)
        for path in files:
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=os.path.relpath(path, ROOT)):
                self.assertEqual([name for name in gone if name in text], [])


if __name__ == "__main__":
    unittest.main()
