"""Mezmo's Readiness view (sd:16524): `sd-mezmo readiness` reads each registered team repository's rules from GitHub into
one row of the workflow database, and the page reads that row alone.

A fake `gh` answers from a file, in the form GitHub's GraphQL gives. Every name is synthetic, as the repository is public.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from tests.mezmo_support import PACK, PLUGIN, screens  # first: it puts the core on the path
from tests.test_cutover import Plugged
from sd_db import connect, initialise, writes
from sd_db.database import BUSY_TIMEOUT, local_path
from support import NOW, ScreenCase  # type: ignore[import-not-found]
from test_v2_read import READ_SHELL  # type: ignore[import-not-found]
from test_v2_tasks import MARKUP_JS, SHELL, STAND_IN  # type: ignore[import-not-found]
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]

#: `repos.json` holds each repository's node, found in any case as GitHub does; `<file>.raw` replaces the answer of the batch that holds `<file>`.
FAKE = f"""#!{sys.executable}
import json, re, sys
from pathlib import Path
here = Path(__file__).parent
query = next(word for word in sys.argv if word.startswith("query="))
asked = re.findall(r'(r[0-9]+): repository\\(owner: "([^"]+)", name: "([^"]+)", followRenames: false\\)', query)
with (here / "calls").open("a") as calls:
    calls.write(json.dumps([f"{{owner}}/{{name}}" for _, owner, name in asked]) + "\\n")
for _, _, name in asked:
    raw = here / f"{{name}}.raw"
    if raw.exists():
        said = json.loads(raw.read_text())
        print(said["out"])
        print(said["err"], file=sys.stderr)
        sys.exit(said["exit"])
known, data, errors = {{name.lower(): node for name, node in json.loads((here / "repos.json").read_text()).items()}}, {{}}, []
for alias, owner, name in asked:
    node = dict(known.get(f"{{owner}}/{{name}}".lower()) or {{}})
    errors += [{{"path": [alias, *path], "message": message}} for path, message in node.pop("errors", [])]
    data[alias] = node or None
    if not node:
        errors.append({{"type": "NOT_FOUND", "path": [alias], "message": f"Could not resolve to a Repository with the name '{{owner}}/{{name}}'."}})
print(json.dumps({{"data": data, **({{"errors": errors}} if errors else {{}})}}))
if errors:
    print(f"gh: {{errors[0]['message']}}", file=sys.stderr)
sys.exit(bool(errors))
"""
LINT = "node {\n  commitLint()\n}\n"


def later(**over) -> str:
    return (datetime.fromisoformat(NOW.replace("Z", "+00:00")) + timedelta(**over)).isoformat()


def classic(count=1, checks=("build",), owners=False):
    return {"requiredApprovingReviewCount": count, "requiredStatusCheckContexts": list(checks), "requiresCodeOwnerReviews": owners}


def ruleset(count=1, checks=("build",), owners=False):
    return [{"type": "DELETION", "parameters": None}, {"type": "COPILOT_CODE_REVIEW", "parameters": {}},
            {"type": "PULL_REQUEST", "parameters": {"requiredApprovingReviewCount": count, "requireCodeOwnerReview": owners}},
            {"type": "REQUIRED_STATUS_CHECKS", "parameters": {"requiredStatusChecks": [{"context": name} for name in checks]}}]


def node(update=None, rules=(), jenkinsfile=LINT, *, more=False, **over):
    return {"isArchived": False, "defaultBranchRef": {"refUpdateRule": update, "rules": {"pageInfo": {"hasNextPage": more}, "nodes": list(rules)}},
            "object": None if jenkinsfile is None else {"text": jenkinsfile, "isTruncated": False}, **over}


class Case(ScreenCase):
    def setUp(self):
        super().setUp()
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(FAKE)
        (self.bin / "gh").chmod(0o755)
        self.nodes = {}
        self.enterContext(mock.patch.dict(os.environ, {"PATH": f"{self.bin}:/usr/bin:/bin"}))
        # The screens' own fixture registers repositories of its own; none is under this owner.
        writes.set_setting(self.connection, "mezmo.owners", "Example-Org, second-org")
        self.at = NOW
        self.enterContext(mock.patch.object(writes, "now", lambda: self.at))

    def repo(self, name, answer=None, *, owner="example-org", path=None, managed=0, policy=None):
        path = path or f"/srv/{owner}/{name}"
        writes.upsert_repo(self.connection, path, remote=f"git@github.com:{owner}/{name}.git", managed=managed)
        if policy:
            self.connection.execute("UPDATE repo SET declarations = ? WHERE path = ?", (json.dumps({"policy": policy}), path))
            self.connection.commit()
        if answer:
            self.nodes[f"{owner}/{name}"] = answer

    def raw(self, name, out="", err="", code=1):
        (self.bin / f"{name}.raw").write_text(json.dumps({"out": out, "err": err, "exit": code}))

    def run_it(self, code=0):
        (self.bin / "repos.json").write_text(json.dumps(self.nodes))
        said = []
        self.assertEqual(screens.readiness.run(lambda: connect(self.path), said.append), code, said)
        return " ".join(said)

    def document(self):
        return screens.readiness.document(self.connection, self.at)

    def rows(self):
        return {row["repo"]: row for row in self.document()["rows"]}

    def row(self, name="tool"):
        return self.rows()[f"example-org/{name}"]

    def tones(self, name="tool"):
        row = self.row(name)
        return row["tone"], row["approval"]["tone"], row["checks"]["tone"], row["ticket"]["tone"]

    def held(self):
        return [tuple(row) for row in self.connection.execute("SELECT key, body FROM state WHERE key LIKE 'mezmo:%'")]

    def calls(self):
        path = self.bin / "calls"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


class TheRules(Case):
    def test_a_ruleset_alone_reads_as_classic_protection_does(self):
        self.repo("ruled", node(None, ruleset(2, ("build", "lint"), owners=True)))
        self.repo("classic", node(classic(2, ("lint", "build"), owners=True)))
        self.run_it()
        for name in ("ruled", "classic"):
            with self.subTest(name=name):
                row = self.row(name)
                self.assertEqual(self.tones(name), ("ok",) * 4)
                self.assertEqual((row["approval"]["text"], row["checks"]["text"]), ("2 approvals, code owners", "build, lint"))

    def test_with_both_the_higher_count_and_every_check_name_stand(self):
        self.repo("tool", node(classic(1, ("build", "scan")), [*ruleset(2, ("build",)), *ruleset(0, ("lint",))]))
        self.run_it()
        self.assertEqual((self.row()["approval"]["text"], self.row()["checks"]["text"]), ("2 approvals", "build, lint, scan"))

    def test_with_neither_both_are_gaps(self):
        self.repo("bare", node())
        self.repo("empty", node(classic(None, ()), ruleset(0, ())))
        self.run_it()
        for name in ("bare", "empty"):
            self.assertEqual(self.tones(name), ("warning", "warning", "warning", "ok"))

    def test_a_partial_answer_never_reads_as_a_gap(self):
        whole = node(classic(), ruleset())
        for name, answer, expected in (
                ("rules", {**node(), "errors": [(["defaultBranchRef", "rules"], "Something went wrong")]}, ("unknown", "unknown", "unknown", "ok")),
                ("file", {**whole, "object": None, "errors": [(["object"], "Something went wrong")]}, ("unknown", "ok", "ok", "unknown")),
                ("other", {**node(), "errors": [(["isArchived"], "Something went wrong")]}, ("unknown",) * 4),
                ("more", node(more=True), ("unknown", "unknown", "unknown", "ok")),
                ("no-branch", {**whole, "defaultBranchRef": None}, ("unknown", "unknown", "unknown", "ok")),
                ("no-parameters", node(None, [{"type": "PULL_REQUEST", "parameters": None}]), ("warning", "unknown", "warning", "ok")),
                ("null-rule", node(None, [None]), ("unknown", "unknown", "unknown", "ok")),
                ("odd-count", node(classic("2")), ("unknown", "unknown", "ok", "ok"))):
            with self.subTest(name=name):
                self.repo(name, answer)
                self.run_it(int(any("errors" in held for held in self.nodes.values())))
                self.assertEqual(self.tones(name), expected)


class TheTicket(Case):
    def test_a_commit_lint_in_any_form_is_met_and_one_in_a_comment_line_is_a_gap(self):
        for text, tone in ((LINT, "ok"), ("sh 'npx commitlint --format=x'", "ok"), ("sh 'npm run commitlint' // lint", "ok"),
                           ("node {\n   // commitlint()\n}", "warning"), ("//commitlint", "warning"), ("", "warning")):
            with self.subTest(text=text):
                self.repo("tool", node(classic(), jenkinsfile=text))
                self.run_it()
                self.assertEqual(self.row()["ticket"]["tone"], tone)

    def test_a_lint_the_jenkinsfile_only_names_is_never_met(self):
        """Review of sd:16524: the word alone read as a lint that runs. In a comment it is a gap; in code no call explains, not known."""
        for text, tone in (("node { sh \"npm test\" } // commitlint disabled", "warning"), ("/* commitlint()\n sh 'npx commitlint' */ node {}", "warning"),
                           ("sh 'npm test' /* commitlint()", "warning"), ("def skipCommitlint = true", "unknown"), ("def commitlint() { }", "unknown"),
                           ("stage('CommitLint') { sh 'npm test' }", "unknown"), ("echo 'commitlint() is off'", "unknown"),
                           ("sh 'echo commitlint'", "unknown"), ("sh 'npm install commitlint'", "unknown"), ("sh '# npx commitlint'", "unknown"),
                           ("sh(label: 'npx commitlint', script: 'npm test')", "unknown"), ("fileExists('.commitlint/report.json')", "unknown"),
                           # Second review: a message the shell only prints, and a step that is only defined.
                           ("sh 'echo \"disabled; npx commitlint --last\"'", "unknown"), ("sh \"echo 'off; npx commitlint'\"", "unknown"),
                           ("sh 'echo \\'off; npx commitlint\\''", "unknown"), ("sh '''\necho \"skipped:\nnpx commitlint\"\n'''", "unknown"),
                           ("sh '''\ncat <<EOF\nnpx commitlint\nEOF\n'''", "unknown"), ("sh '''echo off \\\nnpx commitlint'''", "unknown"),
                           ("sh 'echo \"off\" # ; npx commitlint'", "unknown"), ("sh 'echo \\\\\"off; npx commitlint\\\\\"'", "unknown"),
                           ("boolean commitlint() { false }", "unknown"), ("private static commitlint(x) { }", "unknown"),
                           # Third review: only one plain command is read, so any other shell text is not known.
                           ("sh 'echo off;# disabled; npx commitlint --last'", "unknown"), ("sh 'npm run commitlint-report'", "unknown"),
                           ("sh 'npm run commitlint:help'", "unknown"), ("sh 'npx commitlint-config-'", "unknown"),
                           ("sh 'npm run commitlint' + '-report'", "unknown"), ("sh('npm run commitlint' // off\n + '-report')", "unknown"),
                           ("sh '''\n  set -e\n  npx commitlint\n'''", "unknown"), ("sh '''\nnpx commitlint\n--last\n'''", "unknown"),
                           ("sh 'npm ci && ./node_modules/.bin/commitlint --last'", "unknown"), ("sh 'npx commitlint || true'", "unknown"),
                           ("sh 'echo \"linting\"; npx commitlint --last'", "unknown"), ("sh 'git log -1 | npx commitlint'", "unknown"),
                           ("sh \"npx commitlint --from '${base}'\"", "unknown"), ("sh 'npx commitlint # off'", "unknown"),
                           ("sh 'make commitlint'", "unknown"), ("sh 'yarn commitlint'", "unknown"), ("sh 'CI=1 npx commitlint'", "unknown"),
                           # Fourth review: `--help` and its like check no message, so only the one argument in use is read.
                           *((f"sh '{lint} {argument}'", "unknown") for lint in ("npx commitlint", "npm run commitlint", "npm run commitlint --")
                             for argument in ("--help", "--version", "--print-config", "--from main", "--format=x --help", "--format=", "--format x")),
                           ("sh 'npx commitlint -- --format=x'", "unknown"), ("sh 'npm run commitlint --'", "unknown"),
                           # sd:16722: a definition over two lines, a typed or generic one, and a command in a case no shell runs.
                           ("def\ncommitlint() { }", "unknown"), ("def\n\n  commitlint()\n{\n}", "unknown"), ("def // the lint\ncommitlint(x = foo()) { }", "unknown"),
                           ("def\ncommitlint()", "unknown"), ("private\r\nstatic\r\nvoid\r\ncommitlint()", "unknown"),
                           ("boolean\ncommitlint() throws Exception { false }", "unknown"), ("List<String> commitlint() { [] }", "unknown"),
                           ("String[]\ncommitlint(a) { }", "unknown"), ("commitlint(", "unknown"),
                           ("sh 'NPM RUN COMMITLINT'", "unknown"), ("sh 'NPX commitlint'", "unknown"), ("sh 'npm run COMMITLINT'", "unknown"),
                           ("sh 'npx commitlint --FORMAT=x'", "unknown")):
            with self.subTest(text=text):
                self.repo("tool", node(classic(), jenkinsfile=text))
                self.run_it()
                self.assertEqual((self.row()["ticket"]["tone"], self.row()["tone"]), (tone, tone))

    def test_each_way_to_start_the_lint_is_met(self):
        for text in ("commitlint()", "lib.commitLint (from: 'main')", "echo 'http://example.test' ; commitlint()", "sh 'npm run commitlint -- --format=x'",
                     "sh 'npm run commitlint --format=x'",
                     "sh 'npx @example-org/commitlint-config-example'", "sh 'npx @example-org/commitlint --format=x'",
                     "sh(returnStatus: true, script: \"npx commitlint\")", "sh(label: 'lint', script: 'npm run commitlint')",
                     "sh(script: 'npx commitlint', returnStatus: true)", "sh '''\n  npx commitlint-config-example\n'''", "sh 'npx commitlint'\nsh 'npm test'",
                     "steps {\n  checkout scm\n  commitlint()\n}", "if (ok) return commitlint()",
                     "def commitlint() { }\ncommitlint()", "def ok = commitlint(from: base())", "commitlint(\n  from: 'main'\n)\nnode { }"):
            with self.subTest(text=text):
                self.repo("tool", node(classic(), jenkinsfile=text))
                self.run_it()
                self.assertEqual(self.row()["ticket"]["tone"], "ok")

    def test_no_jenkinsfile_or_one_that_came_back_cut_is_not_known(self):
        for held in (None, {"text": LINT, "isTruncated": True}, {"text": None, "isTruncated": False}, {}):
            with self.subTest(held=held):
                self.repo("tool", {**node(classic()), "object": held})
                self.run_it()
                self.assertEqual(self.tones(), ("unknown", "ok", "ok", "unknown"))

    def test_an_exempt_repository_shows_does_not_apply_and_can_still_be_ready(self):
        writes.set_setting(self.connection, "mezmo.exempt_repos", "other, TOOL")
        self.repo("tool", node(classic(), jenkinsfile="node {}"))
        self.repo("tool-two", node(classic(), jenkinsfile="node {}"))
        self.run_it()
        self.assertEqual((self.row()["tone"], self.row()["ticket"]["text"]), ("ok", "Does not apply"))
        self.assertEqual(self.tones("tool-two"), ("warning", "ok", "ok", "warning"))


class TheCollector(Case):
    def test_with_no_owner_set_nothing_is_called(self):
        self.repo("tool", node(classic()))
        writes.set_setting(self.connection, "mezmo.owners", None)
        self.assertIn("mezmo.owners", self.run_it(1))
        self.assertEqual((self.calls(), self.held()), ([], []))
        self.assertEqual((self.document()["state"], self.document()["rows"]), ("unset", []))
        self.assertIn("mezmo.owners", self.document()["reason"])

    def test_one_row_for_each_remote_of_a_named_owner_and_none_for_an_archived_one(self):
        self.repo("tool", node(classic()))
        self.repo("Tool", path="/srv/second-checkout")
        self.repo("old", node(classic(), isArchived=True))
        self.repo("other", node(classic()), owner="SECOND-ORG")
        self.repo("tool", node(classic()), owner="example-org-two")
        writes.upsert_repo(self.connection, "/srv/elsewhere", remote="git@gitlab.example.test:example-org/elsewhere.git")
        self.run_it()
        self.assertEqual(sorted((name.lower(), row["tone"]) for name, row in self.rows().items()), [("example-org/tool", "ok"), ("second-org/other", "ok")])
        self.assertEqual([len(call) for call in self.calls()], [3])
        # An archived one whose next read fails stays out.
        self.raw("old", err="gh: HTTP 502")
        self.run_it(1)
        self.assertEqual(len(self.rows()), 2)

    def test_it_asks_for_25_repositories_at_a_time(self):
        for n in range(26):
            self.repo(f"tool-{n}", node(classic()))
        self.run_it()
        self.assertEqual([len(call) for call in self.calls()], [25, 1])
        self.assertEqual({row["tone"] for row in self.rows().values()}, {"ok"})
        self.assertEqual(len(self.held()), 1)

    def test_a_failed_batch_keeps_its_last_facts_and_says_when(self):
        self.repo("first", node(classic()))
        self.repo("second", node(classic()))
        self.enterContext(mock.patch.object(screens.readiness, "BATCH", 1))
        self.run_it()
        whole = json.dumps({"data": {"r0": node()}})
        for number, (out, err, code, reason) in enumerate((
                ("", "gh: HTTP 502", 1, "HTTP 502"), ("<html>", "", 0, "form"), ("null", "", 0, "form"), ('{"data": null}', "", 0, "form"),
                (json.dumps({"data": {"r0": node()}, "errors": [{"message": "rate limited"}]}), "gh: rate limited", 1, "rate limited"),
                (json.dumps({"data": {"r0": node()}, "errors": [{"path": ["query"], "message": "too long"}]}), "gh: too long", 1, "too long"),
                ('{"data": {}}', "", 0, "form"), (whole, "gh: broken off", 1, "broken off")), 1):
            with self.subTest(out=out, err=err):
                self.raw("first", out, err, code)
                self.at = later(minutes=number)
                self.assertIn("1 of 2 repositories not read", self.run_it(1))
                first, second = self.row("first"), self.row("second")
                self.assertEqual((first["tone"], first["read"], first["approval"]["text"]), ("ok", NOW, "1 approval"))
                self.assertIn(reason, first["problem"])
                self.assertEqual((second["read"], second["problem"]), (self.at, ""))
                self.assertEqual(self.document()["state"], "partial")
                self.assertIn(reason, self.document()["reason"])

    def test_a_call_that_hangs_or_does_not_start_is_a_failed_batch(self):
        self.repo("tool", node(classic()))
        (self.bin / "gh").write_text("#!/bin/sh\nexec sleep 30\n")
        with mock.patch.object(screens.readiness, "CALL_SECONDS", 1):
            self.assertIn("no answer in 1 s", self.run_it(1))
        (self.bin / "gh").unlink()
        with mock.patch.dict(os.environ, {"PATH": str(self.bin)}):
            self.assertIn("gh did not start", self.run_it(1))
        self.assertEqual((self.row()["tone"], self.row()["read"]), ("unknown", ""))

    def test_a_repository_with_no_answer_is_not_known_and_no_gap(self):
        """Review of sd:16524: the run exited 0 and put blank facts, read now, over the last ones."""
        self.repo("bare", node())
        self.repo("gone", node(classic(2)))
        self.repo("tool", node(classic()))
        self.run_it()
        del self.nodes["example-org/gone"], self.nodes["example-org/bare"]
        self.repo("new")
        self.at = later(minutes=5)
        self.assertIn("3 of 4 repositories not read in full: Could not resolve", self.run_it(1))
        # The mark is not known and never a gap; the cells keep the last answer, with the time of that read.
        self.assertEqual((self.tones("gone"), self.row("gone")["read"], self.row("gone")["approval"]["text"]), (("unknown", "ok", "ok", "ok"), NOW, "2 approvals"))
        self.assertEqual((self.tones("bare"), self.row("bare")["read"]), (("unknown", "warning", "warning", "ok"), NOW))
        self.assertEqual((self.tones("new"), self.row("new")["read"]), (("unknown",) * 4, ""))
        self.assertIn("Could not resolve", self.row("gone")["problem"])
        self.assertEqual((self.tones(), self.row()["read"], self.row()["problem"]), (("ok",) * 4, self.at, ""))
        self.assertEqual(self.document()["state"], "partial")
        # A batch that fails next says nothing new of it, and an answer puts it right.
        self.raw("gone", err="gh: HTTP 502")
        self.run_it(1)
        self.assertEqual(self.row("bare")["tone"], "unknown")
        (self.bin / "gone.raw").unlink()
        for name in ("gone", "bare", "new"):
            self.repo(name, node())
        self.run_it()
        self.assertEqual((self.row("gone")["tone"], self.row("gone")["read"], self.row("gone")["problem"]), ("warning", self.at, ""))

    def test_an_error_beside_a_repositorys_data_fails_the_run_and_names_it(self):
        self.repo("tool", {**node(classic()), "errors": [(["object"], "Something went wrong")]})
        self.assertIn("1 of 1 repository not read in full: Something went wrong", self.run_it(1))
        self.assertEqual((self.tones(), self.row()["problem"]), (("unknown", "ok", "ok", "unknown"), "Something went wrong"))
        self.nodes["example-org/tool"] = {**node(classic()), "errors": [(["object"], "")]}
        self.assertIn("an error with no message", self.run_it(1))

    def test_a_row_an_earlier_build_wrote_still_reads_and_a_failed_batch_keeps_it(self):
        """Review of sd:16524: a row written before `silent` existed raised KeyError in the view, and a failed batch wrote it back as it was."""
        self.repo("tool", node(classic()))
        self.run_it()
        body = json.loads(self.connection.execute("SELECT body FROM state WHERE key = 'mezmo:readiness'").fetchone()[0])
        body["repos"] = {spec: {"approval": facts["approval"], "read": facts["read"]} for spec, facts in body["repos"].items()}
        writes.record_state(self.connection, "watermark", key="mezmo:readiness", body=body)
        self.assertEqual(self.tones(), ("unknown", "ok", "unknown", "unknown"))
        self.raw("tool", err="gh: HTTP 502")
        self.run_it(1)
        self.assertEqual((self.tones(), self.row()["read"], self.row()["problem"]), (("unknown", "ok", "unknown", "unknown"), NOW, "HTTP 502"))

    def test_a_run_stopped_at_the_write_leaves_the_old_row(self):
        self.repo("tool", node(classic()))
        self.run_it()
        before, real = self.held(), writes.record_state
        self.repo("tool", node())

        def stops(*args, **kwargs):
            real(*args, **kwargs)
            raise KeyboardInterrupt
        with mock.patch.object(writes, "record_state", stops), self.assertRaises(KeyboardInterrupt):
            self.run_it()
        self.assertEqual(self.held(), before)
        self.run_it()
        self.assertEqual((len(self.held()), self.row()["tone"]), (1, "warning"))


class TheDocument(Case):
    def test_no_run_yet_says_the_collector_has_not_run(self):
        self.repo("tool")
        self.assertEqual((self.document()["state"], self.document()["rows"]), ("unset", []))
        self.assertIn("The collector has not run", self.document()["reason"])

    def test_an_old_read_no_longer_says_ready(self):
        self.repo("tool", node(classic()))
        self.repo("bare", node())
        self.run_it()
        self.at = later(days=2)
        self.assertEqual((self.row()["tone"], self.document()["state"], self.document()["reason"]), ("ok", "read", ""))
        self.at = later(days=3, hours=1)
        self.assertEqual((self.row()["tone"], self.row("bare")["tone"]), ("unknown", "warning"))
        self.assertEqual(self.document()["state"], "partial")
        self.assertIn("2 repositories were last read more than 2 days ago, the oldest 3d 1h ago", self.document()["reason"])

    def test_gaps_come_first_then_not_known_then_by_name(self):
        self.repo("b", node(classic()))
        self.repo("A", node(classic()))
        self.repo("c", node(classic(), jenkinsfile=None))
        self.repo("d", node(jenkinsfile=None))
        self.run_it()
        self.assertEqual([row["repo"].split("/")[1] for row in self.document()["rows"]], ["d", "c", "A", "b"])

    def test_who_merges_is_the_managed_repositorys_policy_and_never_a_gap(self):
        self.repo("lane", node(classic()), managed=1, policy={"mode": "managed", "merge": "auto"})
        self.repo("manual", node(classic()), managed=1, policy={"mode": "managed", "merge": "manual"})
        self.repo("unmanaged", node(classic()), policy={"merge": "auto"})
        self.run_it()
        self.assertEqual({name.split("/")[1]: (row["merges"], row["managed"], row["tone"]) for name, row in self.rows().items()},
                         {"lane": ("The lane", True, "ok"), "manual": ("A person", True, "ok"), "unmanaged": ("A person", False, "ok")})

    def test_a_repository_registered_since_the_run_is_not_known_and_one_unregistered_is_gone(self):
        self.repo("tool", node(classic()))
        self.run_it()
        self.repo("new")
        self.connection.execute("DELETE FROM repo WHERE path = '/srv/example-org/tool'")
        self.connection.commit()
        self.assertEqual(list(self.rows()), ["example-org/new"])
        self.assertEqual(self.tones("new"), ("unknown",) * 4)
        self.assertIn("since the last run", self.row("new")["problem"])


class TheCommand(unittest.TestCase):
    """`bin/sd-mezmo readiness` in its own process, with a home of its own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        path = local_path(home)
        path.parent.mkdir(parents=True, exist_ok=True)
        initialise(path)
        self.connection = connection = connect(path)
        self.addCleanup(connection.close)
        writes.set_setting(connection, "mezmo.owners", "example-org")
        writes.upsert_repo(connection, "/srv/tool", remote="https://github.com/example-org/tool")
        (home / "gh").write_text(FAKE)
        (home / "gh").chmod(0o755)
        (home / "repos.json").write_text(json.dumps({"example-org/tool": node(classic())}))
        self.home = home

    def start(self, *args):
        process = subprocess.Popen([sys.executable, str(PLUGIN / "bin" / "sd-mezmo"), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   env={"PATH": f"{self.home}:/usr/bin:/bin", "HOME": str(self.home), "SD_PACK": str(PACK)})
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        return process

    def wrote(self, process):
        out, err = process.communicate(timeout=60)
        self.assertEqual((process.returncode, out), (0, "sd-mezmo: 1 repository read\n"), err)
        body = json.loads(self.connection.execute("SELECT body FROM state WHERE key = 'mezmo:readiness'").fetchone()[0])
        self.assertEqual(body["repos"]["example-org/tool"]["checks"], {"tone": "ok", "text": "build"})

    def test_it_reads_one_repository_from_the_registry_to_the_row(self):
        self.wrote(self.start("readiness"))
        process = self.start("readiness", "x")
        self.assertIn("sd-mezmo readiness", process.communicate(timeout=60)[1])
        self.assertEqual(process.returncode, 2)

    def test_it_waits_out_a_database_locked_past_the_busy_timeout(self):
        """sd:16599: the daily run read GitHub, then failed at its write, as other jobs held the lock for more than 5 s."""
        self.connection.execute("BEGIN IMMEDIATE")
        process = self.start("readiness")
        end = time.monotonic() + 30
        while not (self.home / "calls").exists() and process.poll() is None and time.monotonic() < end:
            time.sleep(0.05)
        self.assertTrue((self.home / "calls").exists(), "the run never asked GitHub")
        time.sleep(BUSY_TIMEOUT / 1000 + 2)
        self.connection.execute("COMMIT")
        self.wrote(process)
        self.assertEqual(len((self.home / "calls").read_text().splitlines()), 1)


class Served(Plugged):
    def test_the_route_answers_from_the_database(self):
        status, _, body = self.get("/api/mezmo/readiness")
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["state"], "unset")


def cell(tone="ok", text="1 approval"):
    return {"tone": tone, "text": text}


def row(name="tool", **over):
    return {"repo": f"example-org/{name}", "url": f"https://github.com/example-org/{name}", "tone": "ok", "approval": cell(), "checks": cell(text="build"),
            "ticket": cell(text="Commit lint runs"), "merges": "A person", "managed": False, "read": NOW, "problem": "", **over}


class TheScript(unittest.TestCase):
    """readiness.js in the shell's stand-in page, with the core's own reader."""

    def show(self, *rows, answer=None, body="", **over):
        document = {"state": "read", "reason": "", "rows": list(rows), **over}
        script = (STAND_IN + MARKUP_JS + "\nconst mk = window.markup.html;\n" + SHELL + "window.shell.row = () => null; var VIEW = 'overview', AGAIN = 0;\n"
                  "window.shell.view = Object.assign({}, window.shell.view, { current: () => VIEW });\n" + READ_SHELL
                  + "\nwindow.PAGE_AGAIN = { title: 'Again', run: () => { AGAIN++; } };"
                  + f"\nANSWER = () => {json.dumps(answer or [200, document])};\n" + (PLUGIN / "pages" / "static" / "readiness.js").read_text(encoding="utf-8")
                  + "\nvar R = {};\nconst view = async id => { VIEW = id; document.dispatchEvent(new CustomEvent('shell:view', { detail: { id } })); await flush(); };"
                  + "\n(async () => { try {\n" + (body or "await view('readiness');")
                  + "\nR.rows = ELS['readiness-rows']?.html; R.tally = ELS['readiness-tally']?.html;"
                  + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.again = AGAIN; OUT.toasts = []; return JSON.stringify(OUT); }\n")
        done = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertIsNone(out["error"])
        return out

    def test_a_row_shows_each_cell_escaped_with_its_link_and_the_time_of_its_read(self):
        rows = self.show(row(tone="warning", approval=cell("warning", "None required"), checks=cell(text="<b>build</b>"),
                             ticket=cell("unknown", "No Jenkinsfile"), problem="HTTP 502"))["R"]["rows"]
        for words in ('href="https://github.com/example-org/tool"', "None required", "&lt;b&gt;build&lt;/b&gt;", "Not known: No Jenkinsfile", "A person",
                      "HTTP 502", f'<time class="rel" datetime="{NOW}">', "g-warning", "g-unknown"):
            self.assertIn(words, rows)
        self.assertNotIn("<b>build", rows)

    def test_a_cell_with_no_reason_and_a_row_never_read_say_so(self):
        rows = self.show(row(tone="unknown", approval=cell("unknown", ""), ticket=cell("na", "Does not apply"), read=""))["R"]["rows"]
        self.assertIn("Not known", rows)
        self.assertNotIn("Not known:", rows)
        self.assertIn("Does not apply", rows)
        self.assertNotIn("<time", rows)

    def test_the_tally_counts_repositories_and_managed_narrows_both(self):
        rows = [row("a", tone="warning"), row("b", tone="unknown", managed=True), row("c"), row("d", managed=True)]
        out = self.show(*rows, body="await view('readiness'); R.all = ELS['readiness-tally'].html; R.bar = ELS['readiness-filters'].html;"
                                    " ELS['readiness-filters'].listeners.change[0]({ target: { value: 'managed', dataset: { pick: 'repos' } } });")
        self.assertIn("4 registered: 2 ready, 1 with a gap, 1 not known", out["R"]["all"])
        self.assertIn("Managed · 2", out["R"]["bar"])
        self.assertIn("2 registered: 1 ready, 0 with a gap, 1 not known", out["R"]["tally"])
        self.assertEqual(re.findall(r"example-org/(\w) ", out["R"]["rows"]), ["b", "d"])
        self.assertEqual(out["counts"], {"readiness": 4})

    def test_a_document_that_is_not_whole_says_why_and_an_unset_one_counts_nothing(self):
        out = self.show(row(), state="partial", reason="1 of 2 repositories not read.")
        self.assertEqual((out["states"][-1]["kind"], out["states"][-1]["text"]), ("partial", "1 of 2 repositories not read."))
        out = self.show(state="unset", reason="The collector has not run yet.")
        self.assertEqual((out["states"][-1]["kind"], out["states"][-1]["text"]), ("empty", "The collector has not run yet."))
        self.assertEqual((out["R"]["rows"], out["R"]["tally"], out["counts"]), ("", "", {"readiness": None}))
        self.assertIn("No registered repository", self.show()["R"]["rows"])

    def test_a_read_that_fails_leaves_no_row(self):
        out = self.show(answer=[500, {"error": "no database"}])
        self.assertEqual((out["states"][-1]["kind"], out["R"]["rows"]), ("error", ""))

    def test_it_reads_only_while_it_shows_and_again_with_the_page(self):
        out = self.show(row(), body="await view('overview'); R.before = OUT.gets.length; await window.PAGE_AGAIN.run(); R.hidden = OUT.gets.length;"
                                    " await view('readiness'); await window.PAGE_AGAIN.run(); await flush();")
        self.assertEqual((out["R"]["before"], out["R"]["hidden"], out["gets"]), (0, 0, ["/api/mezmo/readiness"] * 2))
        self.assertEqual(out["again"], 2)


class TheMarkup(unittest.TestCase):
    def test_the_page_holds_every_element_the_script_draws_and_says_what_is_not_read(self):
        page = (PLUGIN / "pages" / "mezmo.html").read_text(encoding="utf-8")
        script = (PLUGIN / "pages" / "static" / "readiness.js").read_text(encoding="utf-8")
        for name in {*re.findall(r"getElementById\('([^']+)'\)", script), *re.findall(r"slot: '([^']+)'", script)}:
            self.assertIn(f'id="{name}"', page)
        self.assertLess(page.index("/ui/mezmo/experiments.js"), page.index("/ui/mezmo/readiness.js"))
        for words in ("Secret scanning is not read", "a person without admin rights"):
            self.assertIn(words, page)


if __name__ == "__main__":
    unittest.main()
