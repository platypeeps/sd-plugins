"""The rules the research skills and agents state, whose core tests left with the engine (sd:15173).

sd-workflow sd:13594 drops the core's copies of these pages and the tests that read them. The helpers stay in the
core's tests, for the core's own pages: the skill router, the verdict parser and the command parser come from there,
so one rule reads both sides. The core's skills are read from the core too: a route is right only among all of them.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest

from tests.research_support import PACK, PLUGIN, clean_environment, core_test

agents = core_test("test_sd_agents")
prompts = core_test("test_operator_prompt_references")
triggers = core_test("test_skill_triggers")

SKILL = PLUGIN / "skills" / "sd-research-repo"
VERIFIER = PLUGIN / "agents" / "sd-claim-verifier.md"
TRIGGER = "review my research repos"


def read(path) -> str:
    return path.read_text(encoding="utf-8")


def ours() -> dict[str, str]:
    """Each skill this plugin ships, by name, and its description."""
    return {path.parent.name: re.search(r"(?m)^description: (.*)$", read(path)).group(1)
            for path in sorted(PLUGIN.glob("skills/*/SKILL.md"))}


class TheFleetReview(unittest.TestCase):
    """`references/fleet-review.md`: what the operator types, what the run may write, and each command it names."""

    #: The arguments each command needs, once a `<placeholder>` reads PLACEHOLDER.
    REQUIRED = {("sd", "builds", "build"): r"build N$",
                ("sd", "task", "status"): r"status N ready --if-revision PLACEHOLDER$",
                ("sd", "store", "items"): r"--belongs-to PLACEHOLDER$"}

    def setUp(self):
        self.text = read(SKILL / "references" / "fleet-review.md")

    def step(self, number: int) -> str:
        return self.text.split(f"\n## {number}. ", 1)[1].split("\n## ", 1)[0]

    def test_the_skill_cites_it_beside_its_trigger(self):
        self.assertTrue(self.text.startswith("# "))
        (cited,) = [line for line in read(SKILL / "SKILL.md").splitlines() if "references/fleet-review.md`" in line]
        self.assertIn(f'"{TRIGGER}"', cited)
        self.assertIn(f'"{TRIGGER}"', ours()["sd-research-repo"])

    def test_it_names_no_home_path(self):
        """The repository is public."""
        self.assertNotRegex(self.text, r"~/|/(Users|Volumes)/")

    def test_it_asks_and_records_by_the_shared_block(self):
        """Only a SKILL.md citation copies the core's shared file into the installed skill."""
        self.assertIn("references/decide-ask-record.md`", read(SKILL / "SKILL.md"))
        self.assertIn("references/decide-ask-record.md`", self.text)
        self.assertIn("`--ref research-review:<date>:<slug>`", self.text)
        self.assertRegex(self.text, r"(?m)^End with .*`RESULT: filed <n>, built <n>, asked <n>`")
        self.assertRegex(self.text, r"(?i)budget: about \d+ minutes")
        for own in ("--answers", "AskUserQuestion", prompts.ROUTINE):
            with self.subTest(own=own):
                self.assertNotIn(own, self.text)
        self.assertIn("dashboard's Review page", self.text)

    def test_it_reads_and_asks_on_the_reviewed_repos_only(self):
        """`sd today --here` is one checkout; its Decisions rows reach other repos."""
        self.assertNotIn("sd today --here", self.text)
        self.assertIn("`sd today --only <name>`", self.text)
        self.assertIn("items of the reviewed repos only", self.step(6))

    def test_an_open_question_holds_every_press_in_its_repository(self):
        """The press picks the bundle, so a run that names one, or skips one item, misses a questioned sibling."""
        hold = self.step(0)
        for phrase in ("The press, not this run, picks what a build queues", "planning, ready, blocked or parked",
                       "holds every press in that repository"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, hold)
        for guess in (r"build_run", r"(?i)newest (one|assignment)", r"(?i)every member of the item's bundle",
                      r"Skip an item with an open question note", r"(?i)answer unblocks an item, set it ready"):
            with self.subTest(guess=guess):
                self.assertNotRegex(self.text, guess)
        # A ready item is picked without a press, so a held repository sets none ready.
        (ready,) = [line for line in self.step(3).splitlines() if "unblock it and set it ready" in line]
        self.assertIn("and its repository has no open question (step 0 holds it)", ready)
        # The read before the asking is older than the answers.
        self.assertIn("read its open question notes again", self.step(6))

    def test_no_earlier_read_stands_in_for_the_press(self):
        self.assertIn("the press refuses", self.step(5))
        self.assertNotRegex(self.text, r"(with no|unless a build is already) queued or running")
        self.assertNotRegex(self.text, r":\*`", "`sd store items --ref` takes one exact reference")

    def test_each_command_is_one_the_cli_takes(self):
        named = set()
        with tempfile.TemporaryDirectory() as home:
            for command in sorted(set(prompts.prescribed_commands(self.text))):
                tool, verbs, flags = prompts.parse(command)
                named.add((tool, *verbs))
                with self.subTest(command=command):
                    self.assertRegex(re.sub(r"<[^>]*>", "PLACEHOLDER", command),
                                     self.REQUIRED.get((tool, *verbs), r"\Asd "))
                    done = subprocess.run([sys.executable, str(PACK / "bin" / tool), *verbs, "--help"],
                                          capture_output=True, text=True, timeout=60, check=False,
                                          env=clean_environment(HOME=home))
                    self.assertEqual(done.returncode, 0, done.stderr[-300:])
                    if verbs[0] == "db":  # its help prints each verb, on stderr, and no verb's flags
                        self.assertRegex(done.stderr, rf"(?<![\w-]){re.escape(verbs[1])}(?![\w-])")
                        continue
                    self.assertIn(" ".join([tool, *verbs]), " ".join(done.stdout.split("\n\n")[0].split()))
                    for flag in flags:
                        self.assertRegex(done.stdout, rf"(?<![\w-]){re.escape(flag)}(?![\w-])")
        self.assertLessEqual(set(self.REQUIRED), named, "the page no longer names one of these")


class TheMirrorDrain(unittest.TestCase):
    def test_the_id_is_written_back_before_the_request_is_acknowledged(self):
        """`delivered` removes the request: run first, a cut-short drain leaves a page no later one can find."""
        text = " ".join(read(SKILL / "references" / "mirror-drain.md").split())
        records, acknowledges = text.find("`page=`"), text.find("Run `sd-research-kit delivered` only after both")
        self.assertNotEqual(records, -1, "the page states no write-back")
        self.assertNotEqual(acknowledges, -1, "the page does not order the delivered verb last")
        self.assertLess(records, acknowledges)
        self.assertIn("Never delete the request by hand", text)
        self.assertNotIn("delete the request only after", text.lower())

    def test_a_held_request_is_never_drained(self):
        """sd:15891: the mark holds only while the drain's own page names it, and before anything is mirrored."""
        text = " ".join(read(SKILL / "references" / "mirror-drain.md").split())
        self.assertIn("A request with a `hold` field is not drained", text)
        self.assertLess(text.find("`hold` field"), text.find("mirror the request's `content`"))
        self.assertIn("A file that does not read, or that is not one JSON object, is not drained either: name it, and publish "
                      "none of its text.", text)
        self.assertLess(text.find("is not drained either"), text.find("mirror the request's `content`"))


class TheAgents(unittest.TestCase):
    def test_the_verifier_returns_the_five_verdicts_of_sd_fact_check(self):
        """Names and meanings, so one ledger holds both: the skill is the core's, the agent this plugin's."""
        skill = agents.skill_verdicts()
        self.assertEqual(len(skill), 5, sorted(skill))
        agent = agents.verdicts(VERIFIER, "Exactly one verdict for this claim", "defines the same five")
        self.assertEqual(agent, skill)

    def test_the_verifier_spells_each_meaning_out(self):
        """An installed copy cannot open a path relative to a checkout."""
        listed = read(VERIFIER).split("Exactly one verdict for this claim", 1)[1].split("defines the same five", 1)[0]
        listed = listed.rsplit("\n\n", 1)[0]
        self.assertIn("**outdated**", listed)
        self.assertNotIn("skills/", listed)

    def test_a_read_only_agent_holds_no_write_tool(self):
        read_only = set()
        for path in sorted(PLUGIN.glob("agents/*.md")):
            with self.subTest(agent=path.stem):
                fields, tools = agents.frontmatter(read(path))
                self.assertEqual(fields["name"], path.stem)
                self.assertTrue(tools, "an agent that declares no tools is handed every one")
                if "read-only" in fields["description"].lower():
                    read_only.add(path.stem)
                    self.assertEqual(sorted(agents.WRITE_TOOLS & set(tools)), [])
        self.assertLessEqual({"sd-claim-verifier", "sd-source-reader"}, read_only)


class TheRoutes(unittest.TestCase):
    #: A prompt, and the one skill it routes to: this plugin's own, and the core's nearest to them.
    ROUTES = {
        "deep multi-source research on a question, as a written brief": "sd-research",
        TRIGGER: "sd-research-repo",
        "render the provenance blocks of a research repo document": "sd-research-repo",
        "fact-check the claims in my draft": "sd-fact-check",
        "review the current diff with local providers": "sd-review",
    }

    def test_each_prompt_routes_to_its_skill_among_the_cores(self):
        found = triggers.descriptions() | ours()
        self.assertLessEqual(set(ours()), set(self.ROUTES.values()), "a skill has no route")
        for prompt, expected in self.ROUTES.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(triggers.route(prompt, found), expected)

    def test_no_skill_claims_anothers_phrase(self):
        core = {phrase for skill, text in triggers.descriptions().items() if skill not in ours()
                for phrase in triggers.claimed(text)}
        claimed = [phrase for text in ours().values() for phrase in triggers.claimed(text)]
        self.assertEqual(len(claimed), len(set(claimed)))
        self.assertEqual(sorted(set(claimed) & (core | triggers.TAKEN)), [])
        for skill, text in ours().items():
            with self.subTest(skill=skill):
                self.assertRegex(text, r"\bNot for\b")


if __name__ == "__main__":
    unittest.main()
