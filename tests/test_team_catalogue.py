"""The Team plugin's catalogue (sd:15874): what the plugin repositories hold, each skill with its recorded score. No test asks a
model: an eval with no recorded answer is not scored."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.plugin_live import live
from tests.skills_support import ours
from tests.team_support import PACK, TeamCase, optin

import sd_dashboard  # noqa: E402
from sd_dashboard import settings_screen  # noqa: E402
from sd_db import paths, upsert_repo  # noqa: E402

sd_skill_eval = ours("sd_skill_eval")
catalogue = live("team", "catalogue")
PROMPTS = [f"Say word {n}" for n in range(5)]


class TheCatalogue(TeamCase):
    def setUp(self):
        super().setUp()
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.object(settings_screen, "clones", lambda: []))

    def repository(self, name="tools", remote="https://github.com/example/tools", manifest=True):
        top = self.top / name
        (top / "one" / "skills" / "say-good").mkdir(parents=True)
        (top / "one" / "skills" / "say-good" / "SKILL.md").write_text("Say good.", encoding="utf-8")
        if manifest:
            (top / "one" / "sd-plugin.json").write_text(json.dumps({"prefix": "one", "interface": 2, "name": "One", "description": "x"}), encoding="utf-8")
        upsert_repo(self.connection, str(top), remote=remote)
        return top

    def evaluate(self, top, skill="say-good", good="good", missing=False):
        """An eval beside its recorded answers: the skill's answer holds `good`, and the bare one does not."""
        path = top / "tests" / "fixtures" / "skill_evals" / f"{skill}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": "a-model", "prompts": [{"prompt": each, "must": ["good"]} for each in PROMPTS]}), encoding="utf-8")
        text = sd_skill_eval.whole_skill(top / "one", skill)
        answers = {sd_skill_eval.eval_key("a-model", each, arm): {"answer": good if arm else "bad", "tokens": {}} for each in PROMPTS for arm in (text, "")}
        path.with_suffix(".answers.json").write_text(json.dumps({} if missing else answers), encoding="utf-8")
        return path

    def rows(self):
        self.set("team.features", "catalogue")
        found = self.view("catalogue")
        return found, {row["what"]: row for row in found["rows"]}

    def test_off_it_reads_no_checkout(self):
        self.repository()
        with mock.patch.object(settings_screen, "available", side_effect=AssertionError("read")):
            found = self.view("catalogue")
        self.assertEqual((found["state"], found["rows"]), ("off", []))

    def test_each_plugin_and_skill_shows_its_repository_score_and_installs(self):
        self.evaluate(self.repository())
        found, rows = self.rows()
        self.assertEqual((found["state"], found["entries"], found["send"], found["key"]), ("read", [], False, ""))
        self.assertEqual(rows["say-good (skill, example/tools)"], {
            "what": "say-good (skill, example/tools)", "url": "https://github.com/example/tools/tree/HEAD/one/skills/say-good",
            "why": "better on 5 of 5 prompts than bare a-model: beats it", "since": "not known"})
        plugin = rows["one (plugin, example/tools)"]
        self.assertEqual((plugin["url"], plugin["why"], plugin["since"]), ("https://github.com/example/tools/tree/HEAD/one", "only a skill has a score", "not known"))
        self.assertEqual((len(rows), self.gh.argvs, self.claude.runs), (2, [], []))

    def test_the_score_is_the_skills_plugins_not_the_cores(self):
        """Pack sd:16812 drops the core's `sd_skill_eval`: the score must not need it."""
        self.evaluate(self.repository())
        pack = self.top / "pack"
        pack.mkdir()
        for path in (PACK / "lib" / "sd_pack").resolve().glob("*.py"):
            if not path.name.startswith("sd_skill"):
                (pack / path.name).symlink_to(path)
        with mock.patch.object(sd_dashboard, "pack_folders", lambda: (pack, pack)):
            self.assertIn("better on 5 of 5 prompts", self.rows()[1]["say-good (skill, example/tools)"]["why"])

    def test_a_score_that_beats_nothing_says_so(self):
        self.evaluate(self.repository(), good="bad")
        self.assertEqual(self.rows()[1]["say-good (skill, example/tools)"]["why"], "better on 0 of 5 prompts than bare a-model: not shown to beat it")

    def test_a_skill_with_no_eval_or_no_whole_eval_has_no_number(self):
        top = self.repository()
        self.assertEqual(self.rows()[1]["say-good (skill, example/tools)"]["why"], "not measured")
        path = self.evaluate(top, missing=True)
        self.assertIn("not scored: 10 of 10 answers are not recorded", self.rows()[1]["say-good (skill, example/tools)"]["why"])
        path.write_text("[]", encoding="utf-8")
        said = self.rows()[1]["say-good (skill, example/tools)"]["why"]
        self.assertTrue(said.startswith("not scored: tests/fixtures/skill_evals/say-good.json needs"), said)

    def test_a_scorer_that_hangs_dies_or_says_nothing_is_not_scored(self):
        self.evaluate(self.repository())
        for name, broken in (("slow", subprocess.TimeoutExpired("python", 1)), ("absent", FileNotFoundError("python")),
                             ("died", SimpleNamespace(returncode=1, stdout="", stderr="Traceback")), ("a list", SimpleNamespace(returncode=0, stdout="[]", stderr="")),
                             ("no number", SimpleNamespace(returncode=0, stdout='{"wins": "5", "of": 5, "model": "m", "beats": true}', stderr=""))):
            with self.subTest(name=name), mock.patch.object(catalogue._module(), "subprocess", mock.Mock(
                    run=mock.Mock(side_effect=[broken]), DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired)):
                self.assertTrue(self.rows()[1]["say-good (skill, example/tools)"]["why"].startswith("not scored: "))

    def test_a_link_out_of_its_checkout_is_not_read(self):
        top, out = self.repository(), self.top / "private"
        out.mkdir()
        (out / "SKILL.md").write_text("Private.", encoding="utf-8")
        (top / "one" / "skills" / "leak").symlink_to(out)
        path = self.evaluate(top)
        (out / "eval.json").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        path.unlink()
        path.symlink_to(out / "eval.json")
        rows = self.rows()[1]
        self.assertEqual(rows["say-good (skill, example/tools)"]["why"], "not scored: its eval is a link out of the repository")
        self.assertNotIn("leak", json.dumps(rows))

    def test_a_repository_with_no_plugin_lists_its_skills_only_when_it_measures_them(self):
        top = self.repository(manifest=False)
        self.assertEqual(self.rows()[1], {})
        self.evaluate(top)
        self.assertEqual(self.rows()[1], {})  # its skills are in a folder that is no plugin
        (top / "contrib" / "own").mkdir(parents=True)
        (top / "contrib" / "own" / "SKILL.md").write_text("Own.", encoding="utf-8")
        self.assertEqual(list(self.rows()[1]), ["own (skill, example/tools)"])

    def test_two_checkouts_of_one_repository_are_one(self):
        self.repository()
        self.repository("again", "git@github.com:Example/tools.git")
        self.assertEqual(len(self.rows()[1]), 2)

    def test_a_checkout_that_did_not_read_is_named_and_is_no_empty_list(self):
        top = self.repository()
        read = [{"root": str(top), "prefix": None, "repo": str(top), "why": "Not installable: its checkout did not answer within 5s"}]
        with mock.patch.object(settings_screen, "available", return_value=read):
            found, rows = self.rows()
        self.assertEqual((found["state"], rows), ("partial", {}))
        self.assertIn("example/tools was not read", found["reason"])

    def test_a_manifest_that_does_not_read_says_so(self):
        top = self.repository()
        (top / "one" / "sd-plugin.json").write_text("{", encoding="utf-8")
        row = self.rows()[1]["one (plugin, example/tools)"]
        self.assertTrue(row["why"].startswith("Not installable: its sd-plugin.json does not read"), row)
        (top / "one" / "sd-plugin.json").write_text('{"prefix": "NOT ONE", "interface": 2}', encoding="utf-8")
        self.assertIn("names no prefix", self.rows()[1]["NOT ONE (plugin, example/tools)"]["why"])

    def test_a_manifest_that_names_no_interface_says_so(self):
        """sd:16703: the pack serves interface 2, and a manifest with none reads as 1."""
        top = self.repository()
        (top / "one" / "sd-plugin.json").write_text('{"prefix": "one", "name": "One", "description": "x"}', encoding="utf-8")
        why = self.rows()[1]["one (plugin, example/tools)"]["why"]
        self.assertTrue(why.startswith("Not installable: ") and "names no `interface`" in why, why)

    def test_a_name_from_a_checkout_stays_text_and_its_link_stays_in_the_repository(self):
        top = self.repository()
        (top / "one" / "skills" / "<b> ? #x é").mkdir()
        (top / "one" / "skills" / "<b> ? #x é" / "SKILL.md").write_text("x", encoding="utf-8")
        row = self.rows()[1]["‹b› ? #x é (skill, example/tools)"]
        self.assertEqual(row["url"], "https://github.com/example/tools/tree/HEAD/one/skills/%3Cb%3E%20%3F%20%23x%20%C3%A9")

    def test_a_repository_on_no_forge_has_no_link_and_no_address(self):
        self.repository(remote="https://user:secret@git.example.test/tools.git")
        found, rows = self.rows()
        self.assertEqual(rows["say-good (skill, tools)"]["url"], "")
        self.assertNotIn("secret", json.dumps(found))

    def test_the_catalogue_is_no_message(self):
        self.repository()
        self.set("team.features", "catalogue")
        status, _, answer = self.post("/api/team/press", {"feature": "catalogue", "mode": "draft", "key": "0" * 64, "ids": ["x"]})
        self.assertEqual((status, optin.sends(self.connection, "catalogue")), (400, False), answer)

    def test_the_packs_own_skills_are_scored_by_its_own_module(self):
        """The shipped eval: a changed shape of the pack's module must fail here, not on the page."""
        upsert_repo(self.connection, paths.key(PACK), remote="https://github.com/example/pack")
        said = self.rows()[1]["sd-humanizer (skill, example/pack)"]["why"]
        self.assertRegex(said, r"^better on \d+ of \d+ prompts than bare \S+: ")
