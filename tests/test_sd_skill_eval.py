"""`sd skill review --eval` (sd:15100), on recorded answers: no test here asks a model."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.skills_support import PACK, SD, clean_environment, ours, sd, setUpModule, stand_in  # noqa: F401

import sd_db
from sd_dashboard import plugin_budget
from sd_db import writes

sd_skill = ours("sd_skill")
sd_skill_eval = ours("sd_skill_eval")
EvalError = sd_skill_eval.EvalError
#: The pack's eval of its own skill, so it stays there: each recorded answer is keyed by that skill's text.
SHIPPED = PACK / "tests" / "fixtures" / "skill_evals" / "sd-humanizer.json"
TOKENS = {"input_tokens": 1, "output_tokens": 2}


class SkillEval(unittest.TestCase):
    def setUp(self) -> None:
        self.root = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        folder = self.root / "skills" / "sd-example"
        (folder / "references").mkdir(parents=True)
        (folder / "SKILL.md").write_text("say good\n", encoding="utf-8")
        (folder / "references" / "more.md").write_text("and why\n", encoding="utf-8")
        self.path = self.root / "example.json"
        self.asked: list[tuple[str, bool]] = []
        self.write([{"prompt": f"question {n}", "must": ["good"], "must_not": ["bad"]} for n in range(5)])

    def write(self, prompts: object, model: object = "a-model") -> None:
        self.path.write_text(json.dumps({"model": model, "prompts": prompts}), encoding="utf-8")

    def runner(self, bare: dict[str, str] | None = None):
        """A runner that answers "good" with the skill, and `bare`'s answer, or "bad", without it."""
        def ask(_model: str, prompt: str, text: str) -> dict:
            self.asked.append((prompt, bool(text)))
            return {"answer": "good" if text else (bare or {}).get(prompt, "bad"), "tokens": TOKENS}
        return ask

    def evaluate(self, max_runs: int = 10, **bare: str) -> dict:
        return sd_skill_eval.eval_skill(self.path, "sd-example", self.root, max_runs,
                                      self.runner({key.replace("_", " "): value for key, value in bare.items()}))

    def test_a_skill_better_on_all_five_prompts_beats_the_bare_model(self) -> None:
        report = self.evaluate()
        self.assertEqual((report["wins"], report["p"], report["beats_bare"]), (5, 1 / 32, True))
        self.assertEqual(report["tokens"]["bare"], {"input_tokens": 5, "output_tokens": 10})

    def test_a_tie_counts_against_the_skill(self) -> None:
        report = self.evaluate(question_3="good")
        self.assertEqual([row["result"] for row in report["rows"]], ["better", "better", "better", "tie", "better"])
        self.assertEqual((report["wins"], report["beats_bare"]), (4, False))
        self.assertIn("not shown to beat", sd_skill_eval.eval_report(report))

    def test_a_prompt_that_names_the_skill_is_refused(self) -> None:
        for named in ("use sd-example here", "the SD Example way", "sd_example", "/sd-example"):
            with self.subTest(named=named):
                self.write([{"prompt": f"question {n}", "must": ["good"]} for n in range(5)]
                           + [{"prompt": named, "must": ["good"]}])
                with self.assertRaisesRegex(EvalError, "prompt 6 names sd-example"):
                    self.evaluate()
        self.assertEqual(self.asked, [])

    def test_a_prompt_that_holds_the_name_inside_a_word_is_taken(self) -> None:
        def prompts(last: str) -> None:
            self.write([{"prompt": text, "must": ["good"]} for text in ("a", "b", "c", "d", last)])
        prompts("list the USD shipments")
        self.assertEqual(len(sd_skill_eval.load_eval(self.path, "sd-ship")["prompts"]), 5)
        for named in ("run sd ship now", "_sd-ship_"):
            with self.subTest(named=named):
                prompts(named)
                with self.assertRaisesRegex(EvalError, "prompt 5 names sd-ship"):
                    sd_skill_eval.load_eval(self.path, "sd-ship")

    def test_fewer_than_five_distinct_prompts_is_refused(self) -> None:
        same = [{"prompt": text, "must": ["good"]} for text in ("a", "b", "c", "d", " A ")]
        for prompts in (same[:4], same, [*same, {"prompt": "e", "must": ["good"]}]):
            with self.subTest(count=len(prompts)):
                self.write(prompts)
                with self.assertRaisesRegex(EvalError, "distinct prompts"):
                    self.evaluate()
        self.assertEqual(self.asked, [])

    def test_an_eval_of_another_shape_is_refused(self) -> None:
        good = {"prompt": "q", "must": ["good"]}
        for prompts, model in ((None, "m"), ([good], ""), ([good], 3), (["q"], "m"), ([{"must": ["x"]}], "m"),
                               ([{"prompt": "q"}], "m"), ([{"prompt": "q", "must": "x"}], "m"),
                               ([{"prompt": "q", "must": ["("]}], "m"), ([{"prompt": "q", "must": [""]}], "m")):
            with self.subTest(prompts=prompts, model=model):
                self.write(prompts, model)
                with self.assertRaises(EvalError):
                    self.evaluate()
        self.path.write_text("{", encoding="utf-8")
        self.assertRaisesRegex(EvalError, "does not read", self.evaluate)

    def test_no_run_is_paid_for_unasked_or_twice(self) -> None:
        with self.assertRaisesRegex(EvalError, "10 of 10 answers are not recorded"):
            self.evaluate(max_runs=9)
        self.assertEqual(self.asked, [])
        self.evaluate()
        self.assertEqual(len(self.asked), 10)
        self.assertEqual(self.evaluate(max_runs=0)["runs"], 0)
        (self.root / "skills" / "sd-example" / "references" / "more.md").write_text("changed\n", encoding="utf-8")
        self.assertRaisesRegex(EvalError, "5 of 10 answers", self.evaluate, 0)
        self.assertEqual(len(self.asked), 10)

    def test_a_blank_recorded_answer_is_asked_for_again(self) -> None:
        self.evaluate()
        kept = self.path.with_suffix(".answers.json")
        answers = json.loads(kept.read_text(encoding="utf-8"))
        next(iter(answers.values()))["answer"] = " \n"
        kept.write_text(json.dumps(answers), encoding="utf-8")
        self.assertRaisesRegex(EvalError, "1 of 10 answers are not recorded", self.evaluate, 0)
        self.assertEqual(self.evaluate(max_runs=1)["runs"], 1)

    def test_a_run_that_fails_halfway_keeps_the_answers_before_it(self) -> None:
        answer, calls = self.runner(), []

        def stops(*asked: str) -> dict:
            calls.append(asked)
            if len(calls) == 4:
                raise EvalError("stopped")
            return answer(*asked)
        with self.assertRaisesRegex(EvalError, "stopped"):
            sd_skill_eval.eval_skill(self.path, "sd-example", self.root, 10, stops)
        self.assertEqual(self.evaluate(max_runs=7)["runs"], 7)

    def test_recording_an_answer_keeps_a_file_it_did_not_make(self) -> None:
        theirs = self.path.with_suffix(".answers.tmp")
        theirs.write_text("not the eval's\n", encoding="utf-8")
        before = sorted(self.path.parent.iterdir())
        self.evaluate()
        self.assertEqual(theirs.read_text(encoding="utf-8"), "not the eval's\n")
        self.assertEqual(sorted(self.path.parent.iterdir()), sorted([*before, self.path.with_suffix(".answers.json")]))

    def test_recording_an_answer_writes_through_no_link(self) -> None:
        kept, theirs = self.path.with_suffix(".answers.json"), self.path.with_name("theirs.json")
        theirs.write_text("{}\n", encoding="utf-8")
        kept.symlink_to(theirs)
        self.assertEqual(self.evaluate()["runs"], 10)
        self.assertEqual((theirs.read_text(encoding="utf-8"), kept.is_symlink()), ("{}\n", False))
        self.assertEqual(self.evaluate(max_runs=0)["runs"], 0)

    def test_a_record_of_another_shape_is_neither_read_nor_replaced(self) -> None:
        kept = self.path.with_suffix(".answers.json")
        for text in ("[]", '{"k": 3}', '{"k": {"answer": 1, "tokens": {}}}', '{"k": {"answer": "a", "tokens": {"n": "1"}}}', "{"):
            with self.subTest(text=text):
                kept.write_text(text, encoding="utf-8")
                self.assertRaises(EvalError, self.evaluate)
                self.assertEqual(kept.read_text(encoding="utf-8"), text)
        self.assertEqual(self.asked, [])

    def test_a_skill_file_outside_the_skill_is_never_sent(self) -> None:
        """Review of build/sd-4818: a link in the skill put a private file into the model's prompt."""
        private = self.root / "private.md"
        private.write_text("a secret\n", encoding="utf-8")
        (self.root / "skills" / "sd-example" / "notes.md").symlink_to(private)
        with self.assertRaisesRegex(EvalError, "notes.md is a link out of the skill"):
            self.evaluate()
        self.assertEqual(self.asked, [])

    def test_a_pattern_too_large_to_compile_is_refused(self) -> None:
        self.write([{"prompt": f"question {n}", "must": ["a{99999999999}"]} for n in range(5)])
        self.assertRaisesRegex(EvalError, "does not compile", self.evaluate)

    def test_an_unknown_skill_is_refused(self) -> None:
        for name in ("sd-none", "../skills/sd-example", ""):
            with self.subTest(name=name), self.assertRaisesRegex(EvalError, "has no skill"):
                sd_skill_eval.eval_skill(self.path, name, self.root)

    def test_the_verb_scores_the_shipped_eval_from_its_record(self) -> None:
        """The committed answers score with no model run, so the printed result is one a reader can repeat."""
        parser = argparse.ArgumentParser()
        sd_skill.register_extra(parser.add_subparsers())
        out = io.StringIO()
        args = parser.parse_args(["review", "sd-humanizer", "--eval", str(SHIPPED)])
        with mock.patch.object(sd_skill_eval, "ask_model", side_effect=AssertionError("a model run")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(args.handler(args), 0)
        self.assertIn("sd-humanizer against bare claude-opus-5-6: better on ", out.getvalue())
        self.assertIn("model runs now: 0", out.getvalue())
        with self.assertRaisesRegex(sd_skill.SkillRefusal, "goes with --eval"):
            lone = parser.parse_args(["review", "sd-humanizer", "--max-runs", "3"])
            lone.handler(lone)


class TheModelRun(unittest.TestCase):
    """`ask_model` and the verb through the core's own `ask`, with a stand-in for claude (sd:16879)."""

    USAGE = dict.fromkeys(("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"), 1)
    GOOD = {"type": "result", "result": "text", "usage": USAGE, "is_error": False, "total_cost_usd": 0.25}

    def setUp(self) -> None:
        self.home = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        sd_db.initialise(home=self.home)
        database = sd_db.default_path(self.home)
        self.connection = sd_db.connect(database)
        self.addCleanup(self.connection.close)
        self.claude = stand_in(self, database, json.dumps(self.GOOD))
        self.eval = self.home / "example.json"
        self.eval.write_text(json.dumps({"model": "m", "prompts": [
            {"prompt": f"question {n}", "must": ["text"]} for n in range(5)]}))
        self.argv = ["skill", "review", "sd-humanizer", "--eval", str(self.eval), "--max-runs", "10"]

    def costs(self) -> list[tuple]:
        return [tuple(row) for row in self.connection.execute("SELECT plugin, usd FROM cost")]

    def environment(self) -> dict[str, str]:
        return clean_environment(HOME=str(self.home), CLAUDE_BIN=str(self.claude / "claude"))

    def test_a_model_reply_is_checked_before_it_is_recorded(self) -> None:
        self.assertEqual(sd_skill_eval.ask_model("m", "héllo", "skill"), {"answer": "text", "tokens": self.USAGE})
        argv = (self.claude / "argv").read_text()
        self.assertTrue(argv.endswith("--append-system-prompt\nskill\n"), argv)
        self.assertEqual((self.claude / "stdin").read_text(encoding="utf-8"), "héllo")
        self.assertNotIn("héllo", argv)
        sd_skill_eval.ask_model("m", "p", "")
        self.assertNotIn("--append-system-prompt", (self.claude / "argv").read_text())
        good = self.GOOD
        (self.claude / "reply").write_text(json.dumps([{"type": "system"}, good]))  # as `verbose` in the settings prints it
        self.assertEqual(sd_skill_eval.ask_model("m", "p", "")["answer"], "text")
        for stdout, code in (("not json", 0), ("[]", 0), (json.dumps({**good, "is_error": True}), 0),
                             (json.dumps({**good, "result": " "}), 0), (json.dumps({**good, "usage": {}}), 0),
                             (json.dumps({**good, "usage": {**self.USAGE, "output_tokens": None}}), 0),
                             (json.dumps(good), 1)):
            (self.claude / "reply").write_text(stdout)
            (self.claude / "code").write_text(str(code))
            with self.subTest(stdout=stdout, code=code), self.assertRaisesRegex(EvalError, "no answer"):
                sd_skill_eval.ask_model("m", "p", "")

    def test_a_run_past_its_time_is_stopped_and_charged_as_unknown(self) -> None:
        (self.claude / "claude").write_text("#!/bin/sh\nsleep 60\n")
        with mock.patch.object(sd_skill_eval, "RUN_SECONDS", 1), self.assertRaisesRegex(EvalError, "passed 1s and was stopped"):
            sd_skill_eval.ask_model("m", "p", "")
        self.assertEqual(self.costs(), [("skills", None)])

    def test_a_cost_that_was_not_recorded_is_said(self) -> None:
        from sd_db import build_run

        err = io.StringIO()
        with mock.patch.object(build_run, "record_claude", side_effect=OSError("disk full")), contextlib.redirect_stderr(err):
            self.assertEqual(sd_skill_eval.ask_model("m", "p", "")["answer"], "text")
        self.assertIn("the skills run's cost, 0.25 dollars, was not recorded: OSError: disk full", err.getvalue())

    def test_the_verb_charges_each_run_to_the_skills_plugin(self) -> None:
        done = sd(*self.argv, env=self.environment())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("model runs now: 10", done.stdout)
        self.assertEqual(self.costs(), [("skills", 0.25)] * 10)

    def test_a_spent_budget_asks_nothing_and_says_so(self) -> None:
        writes.set_setting(self.connection, plugin_budget.KEY, "skills 0")
        done = sd(*self.argv, env=self.environment())
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("the skills plugin spent $0.00 of its $0.00 budget", done.stderr)
        self.assertFalse((self.claude / "argv").exists())
        self.assertFalse(self.eval.with_suffix(".answers.json").exists())

    def test_an_interrupted_verb_ends_its_model_run(self) -> None:
        for number in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(number=number):
                started = self.claude / "pid"
                started.unlink(missing_ok=True)
                (self.claude / "claude").write_text(f'#!/bin/sh\necho $$ > "{started}.new"; mv "{started}.new" "{started}"\nexec sleep 60\n')
                verb = subprocess.Popen([sys.executable, "-c", SD, *self.argv], env=self.environment(),
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.addCleanup(verb.kill)
                self.until(started.exists)
                verb.send_signal(number)
                self.assertNotEqual(verb.wait(timeout=30), 0)
                self.until(lambda: self.gone(int(started.read_text())))

    def until(self, done) -> None:
        end = time.monotonic() + 30
        while not done():
            self.assertLess(time.monotonic(), end, "waited 30 s")
            time.sleep(0.05)

    @staticmethod
    def gone(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False


if __name__ == "__main__":
    unittest.main()
