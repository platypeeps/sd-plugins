"""The skills catalog reads files and usage, and files reviewed work; it changes no source checkout.

Ported from the core's `tests/sd_db/test_controls.py` and `test_teammate.py` with the module (sd:16811).
"""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.skills_support import ours, setUpModule  # noqa: F401

from sd_db import registry, runner, teammate, workflow
from sd_db.database import connect
from sd_db.migrate import initialise
from sd_db.writes import add_note, create_item, record_skill_use, upsert_repo

skills_catalog = ours("sd_skills_catalog")

REGISTRY = """bills:
  a: {cost: subscription}
  b: {cost: subscription}
  c: {cost: plan}
providers:
  claude: {start: "claude -p", vendor: anthropic, bill: a, roles: [author, reviewer], reader: claude-json}
  codex: {start: "codex exec", vendor: openai, bill: b, roles: [author, reviewer], reader: codex-json}
  minimax: {url: "https://example.invalid/v1", model: fixture, vendor: minimax, bill: c, roles: [reviewer]}
roles:
  author: [claude, codex]
  reviewer: [codex, claude, minimax]
"""


class TheCatalog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.path = self.root / "sd.db"; initialise(self.path)
        self.db = connect(self.path); self.addCleanup(self.db.close)
        self.providers = self.root / "providers.yaml"; self.providers.write_text(REGISTRY)
        original = registry.read
        self.registry_patch = patch.object(registry, "read", side_effect=lambda path=None, **kw: original(path or self.providers, **kw))
        self.registry_patch.start(); self.addCleanup(self.registry_patch.stop)
        self.repo = self.root / "pack"; self.repo.mkdir()
        self.git("init", "-b", "main"); self.git("config", "user.name", "Fixture"); self.git("config", "user.email", "fixture@example.invalid")
        (self.repo / "skills").mkdir(); (self.repo / "contrib/sd-test").mkdir(parents=True)
        self.skill = self.repo / "contrib/sd-test/SKILL.md"
        self.skill.write_text("---\nname: sd-test\ndescription: Use when testing a workflow.\n---\n## When to use\nFor a bounded fixture.\n")
        (self.repo / "skills/paths.json").write_text(json.dumps({"paths": {"build": {"skills": []}}}))
        self.git("add", "."); self.git("commit", "-m", "Fixture\n\nAuthored-with: codex/openai")
        self.remote = self.root / "remote.git"
        subprocess.run(["git", "clone", "--bare", str(self.repo), str(self.remote)], capture_output=True, check=True)
        upsert_repo(self.db, str(self.repo), remote=str(self.remote))

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True).stdout.strip()

    def snapshot(self):
        return tuple(self.db.iterdump())

    def catalog(self):
        return skills_catalog.catalog(self.db, root=self.repo, home=self.root)

    def test_use_rows_come_back_oldest_first_with_their_time_skill_and_surface(self):
        record_skill_use(self.db, "sd-later", surface="codex", mode="direct", timestamp="2026-09-22T10:00:00Z")
        record_skill_use(self.db, "sd-earlier", surface="claude", mode="direct", timestamp="2026-09-01T10:00:00Z")
        rows = skills_catalog.use_rows(self.db)
        self.assertEqual([(row["skill"], row["surface"]) for row in rows], [("sd-earlier", "claude"), ("sd-later", "codex")])
        self.assertEqual(sorted(rows[0]), ["skill", "surface", "timestamp"])

    def test_catalog_reads_files_and_usage_without_mutation(self):
        record_skill_use(self.db, "sd-test", surface="codex", mode="direct")
        before = self.snapshot()
        skill = self.catalog()["skills"][0]
        self.assertEqual(skill["status"], "contrib"); self.assertIn("bounded fixture", skill["when"])
        self.assertEqual(skill["uses"], [{"surface": "codex", "mode": "direct", "count": 1}])
        self.assertEqual(before, self.snapshot())
        self.assertNotIn("trial", skill); self.assertTrue(self.skill.exists())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_catalog_reads_block_descriptions_without_consuming_other_metadata(self):
        lines = [
            "Remove signs of AI-generated writing from text. Use when editing or reviewing",
            "text to make it sound more natural and human-written.",
            "",
            "Detects and fixes filler phrases.",
        ]
        for style, expected in (
            ("|", "\n".join(lines)),
            ("|-", "\n".join(lines)),
            ("|2-", "\n".join(lines)),
            (">", " ".join(lines[:2]) + "\n" + lines[3]),
            (">+", " ".join(lines[:2]) + "\n" + lines[3]),
            (">-2 # Wrapped description", " ".join(lines[:2]) + "\n" + lines[3]),
        ):
            with self.subTest(style=style):
                self.skill.write_text(
                    "---\nname: sd-test\ndescription: " + style + "\n"
                    + "\n".join("  " + line for line in lines)
                    + "\nlicense: MIT\nmetadata:\n  version: \"2.9.1\"\n---\n# Skill\n"
                )
                before = self.snapshot()
                skill = self.catalog()["skills"][0]
                self.assertEqual(skill["description"], expected)
                self.assertEqual(skill["when"], " ".join(expected.split()))
                self.assertEqual(before, self.snapshot())

    def test_catalog_empty_description_does_not_read_the_next_field(self):
        for description in ("description:\n", "description: |\n", ""):
            with self.subTest(description=description):
                self.skill.write_text(
                    "---\nname: sd-test\n" + description
                    + "license: MIT\n---\n# Skill\n"
                )
                skill = self.catalog()["skills"][0]
                self.assertEqual(skill["description"], "No description declared.")

    def test_catalog_folded_description_preserves_indented_examples(self):
        self.skill.write_text(
            "---\nname: sd-test\ndescription: >-\n"
            "  Run the example:\n    sd status\n  Then inspect the result.\n"
            "license: MIT\n---\n# Skill\n"
        )
        skill = self.catalog()["skills"][0]
        self.assertEqual(skill["description"], "Run the example:\n  sd status\nThen inspect the result.")

    def test_review_accept_many_queues_one_and_preserves_dirty_checkout(self):
        (self.repo / "unrelated.txt").write_text("Operator work")
        before_git = self.git("status", "--porcelain")
        state = skills_catalog.request(self.db, "sd-test", "review", root=self.repo, home=self.root, who="operator")
        item = state["item"]["id"]
        # A review request files its item and queues nothing (system sd:5477); the runner's half is queued here.
        self.assertNotIn("builds", state)
        self.assertEqual(self.db.execute("SELECT count(*) FROM build").fetchone()[0], 0)
        build = runner.enqueue(self.db, [item], role="reviewer", scope="skill-review", who="test")[0]["id"]
        registry.seed(self.db, registry.read(connection=self.db))
        self.db.execute("UPDATE build SET status='running',provider='claude' WHERE id=?", (build,))
        source = json.loads(state["item"]["fields"])["skill_review"]
        document = {"version": 1, "item": item, "source_sha256": source["source_sha256"], "proposals": [
            {"path": "contrib/sd-test/SKILL.md", "line_start": 5, "line_end": 6, "body": "Clarify entry condition"},
            {"path": "contrib/sd-test/SKILL.md", "line_start": 6, "line_end": 6, "body": "Give a bounded example"}]}
        before = self.snapshot()
        bad = {**document, "proposals": [document["proposals"][0], {**document["proposals"][1], "line_end": 900}]}
        with self.assertRaises(workflow.WorkflowError):
            skills_catalog.record_review_proposals(self.db, item, build, "claude", bad)
        self.assertEqual(self.snapshot(), before)
        state = skills_catalog.record_review_proposals(self.db, item, build, "claude", document)
        notes = [note["id"] for note in state["notes"] if note["kind"] == "proposal"]
        with self.assertRaisesRegex(workflow.WorkflowError, "wait"):
            skills_catalog.apply_proposals(self.db, item, notes, expected_revision=state["revision"], who="operator")
        self.db.execute("UPDATE build SET status='done' WHERE id=?", (build,))
        forged = add_note(self.db, item, "proposal", json.dumps(document["proposals"][0]))
        state = workflow.item_state(self.db, item)
        with self.assertRaises(workflow.WorkflowError):
            skills_catalog.apply_proposals(self.db, item, [forged], expected_revision=state["revision"], who="operator")
        result = skills_catalog.apply_proposals(self.db, item, notes, expected_revision=state["revision"], who="operator")
        self.assertEqual(len(result["builds"]), 1)
        self.assertEqual(result["builds"][0]["scope"], "skill-apply")
        self.assertEqual(self.db.execute("SELECT count(*) FROM build").fetchone()[0], 2)
        self.assertEqual(self.git("status", "--porcelain"), before_git)
        with self.assertRaises(workflow.StaleItem):
            skills_catalog.apply_proposals(self.db, item, notes, expected_revision=state["revision"], who="operator")

    def test_unknown_authorship_and_changed_skill_refuse_before_queue(self):
        self.skill.write_text(self.skill.read_text() + "Changed\n")
        before = self.snapshot()
        with self.assertRaisesRegex(workflow.WorkflowError, "commit"):
            skills_catalog.request(self.db, "sd-test", "promote", path_name="build", root=self.repo, home=self.root, who="operator")
        self.assertEqual(before, self.snapshot())
        self.git("add", "."); self.git("commit", "-m", "Unattributed")
        with self.assertRaisesRegex(workflow.WorkflowError, "Authored-with"):
            skills_catalog.request(self.db, "sd-test", "review", root=self.repo, home=self.root, who="operator")
        self.assertEqual(before, self.snapshot())

    def test_multi_author_review_excludes_every_vendor(self):
        self.skill.write_text(self.skill.read_text() + "Example\n")
        self.git("add", "."); self.git("commit", "-m", "Several authors\n\nAuthored-with: codex/openai\nAuthored-with: claude/anthropic")
        state = skills_catalog.request(self.db, "sd-test", "review", root=self.repo, home=self.root, who="operator")
        source = json.loads(state["item"]["fields"])["skill_review"]
        self.assertEqual(source["latest_author_vendors"], ["anthropic", "openai"])
        self.assertIsNone(source["latest_author_vendor"])

    def test_a_skill_review_a_teammate_holds_takes_no_proposals(self):
        lead = create_item(self.db, kind="task", title="Teammate builds me", repo=str(self.repo), status="ready")
        review = create_item(self.db, kind="task", title="Review a skill", repo=str(self.repo), status="ready",
                             source="skill-request", fields={"skill_review": {"action": "review", "review_result": "x"}})
        # A member: the lead's item has the run's row.
        teammate.start(self.db, [lead, review], worktree="/w/pack-1", branch="feat/x", budget_minutes=90, owner="lead")
        revision = workflow.item_state(self.db, review)["revision"]
        with self.assertRaisesRegex(workflow.WorkflowError, "wait for the reviewer"):
            skills_catalog.apply_proposals(self.db, review, [1], expected_revision=revision, who="operator")


if __name__ == "__main__":
    unittest.main()
