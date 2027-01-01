"""Every model run a plugin starts goes through `realm_sweep.ask` with the plugin's own prefix, so the plugin's monthly
budget stops it and each run leaves a cost row (sd:16139). The source is read here; each plugin's own tests run its call.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path
from unittest import mock

from tests.mail_support import ROOT  # first: it puts the core and its test helpers on the path
from tests.plugin_live import live

import sd_db
from sd_dashboard import plugin_budget
from sd_db import writes
from support import ScreenCase

#: How a line names the claude command.
CLAUDE = re.compile(r"CLAUDE_BIN|command -v claude|bin/claude|^claude$")
#: The one script that names it; `ask` starts it, for `shared/claude_text.py`.
STDIN = "shared/claude_stdin.sh"
#: The runs of `sd skill review --eval` and `sd skill intake --review-watched`, copied from the core as they were (sd:16811).
#: No page starts one: `--max-runs` bounds the first, and the second is one run for each watched repository that changed.
VERBS = {f"skills/lib/{name}.py": ["names the claude command"] for name in ("sd_skill_eval", "sd_skill_intake")}


def sources():
    """`(path from the root, text)` of each Python file and shell script the plugins and `shared/` hold."""
    for folder in sorted({path.parent for path in ROOT.glob("*/sd-plugin.json")} | {ROOT / "shared"}):
        for path in sorted(folder.rglob("*")):
            if path.is_file() and (path.suffix in (".py", ".sh") or path.parent.name == "bin"):
                yield str(path.relative_to(ROOT)), path.read_text(encoding="utf-8")


def bare(name: str, text: str) -> list[str]:
    """How a source starts claude outside `ask`, or asks without its own prefix."""
    if name.endswith(".sh"):
        lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
        return ["names the claude command"] if name != STDIN and any(map(CLAUDE.search, lines)) else []
    tree, prefix, said, asks, binary = ast.parse(text), name.split("/")[0], [], 0, False
    docs = {id(node.body[0].value) for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef))
            and ast.get_docstring(node, clean=False) is not None}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and ("claude_env" in (node.module or "") or any(a.name == "claude_env" for a in node.names)):
            said.append("imports claude_env, which starts claude itself")
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and CLAUDE.search(node.value):
            said.append("names the claude command")
        if not isinstance(node, ast.Call):
            continue
        called = ast.unparse(node.func)
        binary |= called.split(".")[-1] == "claude_binary"
        if called == "realm_sweep.ask" or called == "ask" and re.search(r"from sd_dashboard\.realm_sweep import .*\bask\b", text):
            asks += 1
            given = next((ast.unparse(key.value) for key in node.keywords if key.arg == "plugin"), "nothing")
            if given != ("plugin" if prefix == "shared" else repr(prefix)):
                said.append(f"asks with plugin={given}")
        if called == "claude_text.run" and ast.unparse(node.args[0]) != repr(prefix):
            said.append(f"runs claude_text for {ast.unparse(node.args[0])}")
    return said + (["builds a claude command and never asks"] if binary and not asks else [])


class TheSource(unittest.TestCase):
    def test_no_plugin_starts_claude_outside_ask_and_each_names_its_own_prefix(self):
        found = {name: said for name, text in sources() if (said := bare(name, text))}
        self.assertEqual(found, VERBS)

    def test_the_check_sees_each_way_around(self):
        for text in ("from sd_dashboard import claude_env", "from sd_dashboard.claude_env import SHELL_ENV",
                     "run(['claude', '-p'])", "x = '${CLAUDE_BIN:-y}'", "Popen([claude_binary(), '-p'])",
                     "realm_sweep.ask(a, b, 1, c)", "realm_sweep.ask(a, b, 1, c, plugin='hoa')", "claude_text.run('hoa', p, a)"):
            with self.subTest(text=text):
                self.assertTrue(bare("mail/lib/x.py", text))
        self.assertTrue(bare("mail/lib/x.sh", "exec $CLAUDE_BIN"))


class ASlackRun(ScreenCase):
    """`slack_message.deliver` through the core's own `ask`, with a stand-in for claude."""

    def setUp(self):
        super().setUp()
        self.dir, real = Path(self.tmp.name), sd_db.connect
        self.enterContext(mock.patch.object(sd_db, "connect", lambda **options: real(self.path, **options)))
        (self.dir / "reply").write_text('{"type": "result", "result": "Called it.\\nRESULT: ok", "total_cost_usd": 0.25}')
        claude = self.dir / "claude"
        claude.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{self.dir}/argv"\ncat > "{self.dir}/stdin"\ncat "{self.dir}/reply"\n')
        claude.chmod(0o755)
        self.enterContext(mock.patch.dict("os.environ", {"HOME": str(self.dir), "CLAUDE_BIN": str(claude)}))

    def deliver(self):
        return live("team", "slack_message").deliver("draft", "U00000001", "Héllo, one message")

    def test_the_text_goes_on_stdin_alone_and_the_run_is_charged_to_team(self):
        self.assertEqual(self.deliver(), ("done", ""))
        self.assertIn("Héllo, one message", (self.dir / "stdin").read_text(encoding="utf-8"))
        self.assertNotIn("one message", (self.dir / "argv").read_text(encoding="utf-8"))
        self.assertEqual([tuple(row) for row in self.connection.execute("SELECT plugin, usd FROM cost")], [("team", 0.25)])

    def test_a_reply_that_does_not_read_may_have_sent_it(self):
        (self.dir / "reply").write_bytes(b"\xff\n")
        ended, why = self.deliver()
        self.assertEqual(ended, "unknown")
        self.assertIn("the reply did not read", why)

    def test_a_spent_budget_sends_nothing_and_says_so(self):
        writes.set_setting(self.connection, plugin_budget.KEY, "team 0")
        ended, why = self.deliver()
        self.assertEqual(ended, "not")
        self.assertIn("the team plugin spent $0.00 of its $0.00 budget", why)
        self.assertFalse((self.dir / "argv").exists())


if __name__ == "__main__":
    unittest.main()
