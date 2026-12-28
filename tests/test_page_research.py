"""The v2 Research page (sd:2122).

What this slice promises: `/research` answers under the shared policy and loads
its script before `shell.js`; `/api/research/page` is the board `collect_research`
reads (every checkout with a `research.conf.py`, one group deep), with each
checkout's stage and render freshness, read in a child under a budget;
`/api/research/<checkout>` is that checkout's source ledger and claim map, and
any other path is a 404. Nothing reads review rounds, and the document says so. A
research page built into `docs/dashboard/`, where `sd-research-kit` renders,
counts as built.

The page shows the board, the ledger and the claim map in three views, and the reasons; registers the design's
Research commands with the design's ids, labels and keys; keeps Render and
Review copy only and Start research off with a reason; and posts nothing.

`research.js` runs under JavaScriptCore (osascript) against the stand-in page
and shell `test_v2_tasks` uses. The browser half -- the look at 375 px, focus,
the Shapeshift field -- is a manual check recorded on the pull request.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import itertools
import json
import os
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.research_support import PACK, PLUGIN, Plugged, loaded, screens  # first: it puts the core on the path
from sd_dashboard import documents, server, v2
from support import NOW, ScreenCase  # type: ignore[import-not-found]
from test_v2_read import READ_SHELL  # type: ignore[import-not-found]
from test_v2_registry import api_paths  # type: ignore[import-not-found]
from test_v2_tasks import SHELL, STAND_IN  # type: ignore[import-not-found]
from test_v2_today import OSASCRIPT, Refused  # type: ignore[import-not-found]
from test_workflow_actions import BrowserSession  # type: ignore[import-not-found]


V2 = Path(v2.__file__).resolve().parent
RESEARCH_JS = (PLUGIN / "pages" / "static" / "research.js").read_text(encoding="utf-8")
RESEARCH_CSS = (PLUGIN / "pages" / "static" / "research.css").read_text(encoding="utf-8")
RESEARCH_HTML = (PLUGIN / "pages" / "research.html").read_text(encoding="utf-8")
COMMANDS_JS = (V2 / "static" / "commands.js").read_text(encoding="utf-8")
MARKUP_JS = (V2 / "static" / "markup.js").read_text(encoding="utf-8")
COLLECTORS = PACK / "dashboard" / "collectors.py"

#: The design's Research commands (design source products/system/designs/pages/research.js): id, object type, label, key, risk.
#: Start was risk undo in the design; with no run to take back it asks first (build:).
COMMANDS = [
    ["research.render", "research project", "Render", "r", "safe"],
    ["research.review", "research project", "Review", "v", "safe"],
    ["research.start", "research request", "Run", "r", "undo"],
    ["source.adversarial-review", "research source", "Adversarial review", None, "safe"],
]

REGISTRY = """# Sources

Compiled 2026-08-27 from the primary releases.
Each row is a dated read.

---

## Primary

| # | Source | Read | Weight |
|---|---|---|---|
| A | [Spec release](https://example.test/spec) — **bold** `code` | read 2026-08-26 | Primary |
| B | Vendor note <https://example.test/note> | 2026-08-27 | Secondary \\| vendor |

## Later

| ID | Title | Used for |
|---|---|---|
| S3 | ~~Old~~ claim | measurement |

Not a row | after the table
"""

#: A graded ledger and the documents that cite it (sd:5064 ruling): claims are sentences in 20-map, 30-brief and 40-docs
#: that link a ledger row's URL, matched without a fragment or a trailing slash.
GRADED = """# Sources

| Grade | Source | Used for |
|---|---|---|
| A | [Spec release](https://example.test/spec/) | the release date |
| B | [Vendor note](https://example.test/note) | the vendor view |
| C | [A summary](https://example.test/summary#top) | summary only |
| U | [Rumour](https://example.test/rumour) | not checked |
| S9 | [Ungraded](https://example.test/ungraded) | no grade |
| A | Unlinked primary | nothing to match |
"""
BRIEF = """# Brief

The release shipped in March ([spec](https://example.test/spec#s2)). A summary says it slipped
([summary](https://example.test/summary/)). A blog disagreed ([blog](https://example.test/blog)).
The vendor confirmed it ([Note. Vendor](https://example.test/note)) in May.

- Both readings stand ([note](https://example.test/note), [rumour](https://example.test/rumour)).
- Only a rumour backs this ([rumour](https://example.test/rumour)).

```text
A fenced link is not a claim ([spec](https://example.test/spec)).
```

| Row | [Spec](https://example.test/spec) | **used** |
"""
MAP = "An ungraded row backs nothing ([u](https://example.test/ungraded)). Also see <https://example.test/note>.\n"

#: A ledger with IDs and no grades, as several real ledgers keep it: documents cite its rows by ID or by a deeper link.
IDS = """| # | Source | Read |
|---|---|---|
| S1 | [Repo](https://example.test/org/repo) | a pin |
| S2 | [Org](https://example.test/org/) | the org |
| S12 | Notes kept by hand | a date |
| S3-old | Old pin | a date |
| LOG-21 | [Ticket](https://example.test/browse/LOG-21) | open |
"""
CITES = """The repo pins it ([file](https://example.test/org/repo/blob/main/x.rs#L3)). S12's notes agree. Section S1.2 is
not a citation. S120 is not an ID. The old pin S3-old stands. A sibling path falls to the org
([r](https://example.test/org/repository)). [LOG-21](https://example.test/browse/LOG-21) is open.
"""


#: A ledger's own grade legend, as the research checkouts write it above their tables (sd:5297): one line per grade, or
#: several on one line, a note on the line after, and a table cell in bold that is not a definition.
LEGEND = """# Sources

Grades: **A** = primary source, read directly (spec, source code).
**B** = secondary, read directly ([blog](https://example.test/b)). **C** = search-result summary only, full page not read.
**U** = unverified: fetch failed; lead only.
**M** = measured in this repo, reproducible from a named tool.
Graded 2026-10-18: a note on the next line, not part of M.

| Grade | Source |
|---|---|
| **A** = not a definition | [Spec](https://example.test/other) |
"""


def claimed(root: Path, key: str = "research/claims") -> Path:
    repo = checkout(root, key)
    for name, text in (("10-sources/registry.md", GRADED), ("30-brief/BRIEF.md", BRIEF), ("20-map/MAP.md", MAP)):
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    return repo


def collectors_module():
    spec = importlib.util.spec_from_file_location("test_research_collectors", COLLECTORS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def checkout(root: Path, key: str, *, conf: str = "DOCS=[dict(src='index.md', out='index', title='Index')]\n",
             dirs=(), registry=None) -> Path:
    repo = root / key
    repo.mkdir(parents=True)
    (repo / "research.conf.py").write_text(conf, encoding="utf-8")
    (repo / "index.md").write_text("A source page.\n", encoding="utf-8")
    for name, markdown in dirs:
        (repo / name).mkdir()
        if markdown:
            (repo / name / "note.md").write_text("# note\n", encoding="utf-8")
    if registry is not None:
        (repo / "SOURCES.md").write_text(registry, encoding="utf-8")
    return repo


class TheReader(unittest.TestCase):
    """The filesystem readers the page side runs in its child: ledger, stage and render."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_a_ledger_reads_its_provenance_sections_headers_and_rows(self):
        head, rows = screens.research_screen.parse_registry(REGISTRY, "SOURCES.md")
        self.assertEqual(head["prov"], "Compiled 2026-08-27 from the primary releases. Each row is a dated read.")
        self.assertEqual([(r["sec"], r["id"]) for r in rows], [("Primary", "A"), ("Primary", "B"), ("Later", "S3")])
        a, b, s3 = rows
        self.assertEqual((a["title"], a["url"], a["c3"], a["c4"]), ("Spec release — bold code", "https://example.test/spec", "read 2026-08-26", "Primary"))
        self.assertEqual(a["h"], ["#", "Source", "Read", "Weight"])
        self.assertEqual((b["url"], b["c4"]), ("https://example.test/note", "Secondary | vendor"))
        self.assertEqual((s3["title"], s3["c4"], s3["h"]), ("Old claim", "", ["ID", "Title", "Used for", ""]))

    def test_a_table_without_outer_pipes_is_read(self):
        # sd:2414: 'ID | Source' over '--- | ---' read as empty. A pipe in a prose line over a rule is still provenance.
        text = "Kept by hand | weekly.\n---\n\n## Plain\n\nID | Source | Used for\n--- | --- | ---\nS1 | A plain row | why\nS2 | [Linked](https://example.test/l) | how\n"
        head, rows = screens.research_screen.parse_registry(text, "SOURCES.md")
        self.assertEqual(head["prov"], "Kept by hand | weekly.")
        self.assertEqual([(r["sec"], r["id"], r["title"], r["c3"]) for r in rows],
                         [("Plain", "S1", "A plain row", "why"), ("Plain", "S2", "Linked", "how")])
        self.assertEqual((rows[1]["url"], rows[0]["h"]), ("https://example.test/l", ["ID", "Source", "Used for", ""]))

    def test_the_ledger_files_are_read_in_order_and_cut_at_the_row_bound_with_their_total(self):
        repo = checkout(self.root, "group/one", registry=REGISTRY)
        (repo / "10-sources").mkdir()
        long = "| # | Source |\n|---|---|\n" + "".join(f"| S{n} | Source {n} |\n" for n in range(screens.research_screen.ROWS + 5))
        (repo / "10-sources" / "registry.md").write_text(long, encoding="utf-8")
        found = screens.research_screen.registry(repo)
        self.assertEqual([f["file"] for f in found["files"]], ["SOURCES.md", "10-sources/registry.md"])
        self.assertEqual(found["total"], 3 + screens.research_screen.ROWS + 5)
        self.assertEqual(len(found["rows"]), screens.research_screen.ROWS)
        self.assertEqual(found["rows"][3]["f"], "10-sources/registry.md")

    def test_the_ledger_document_stays_under_its_print_bound(self):
        repo = checkout(self.root, "group/wide")
        # Two-byte characters at the cell bound: 60 such rows print past the bound unless the reader cuts rows.
        cell = "é" * 500
        table = "| # | Source | Read | Weight |\n|---|---|---|---|\n" + f"| S | {cell} | {cell} | {cell} |\n" * 70
        (repo / "SOURCES.md").write_text(table, encoding="utf-8")
        found = screens.research_screen.registry(repo)
        self.assertLessEqual(len(json.dumps(found, ensure_ascii=False).encode("utf-8")), screens.research_screen.PRINT_BYTES)
        self.assertEqual(found["total"], 70)
        self.assertLess(len(found["rows"]), screens.research_screen.ROWS)
        self.assertTrue(all(len(r["title"]) <= screens.research_screen.CELL for r in found["rows"]))

    def test_an_oversized_or_linked_ledger_is_not_read(self):
        repo = checkout(self.root, "group/big")
        (repo / "SOURCES.md").write_bytes(b"x" * (screens.research_screen.REGISTRY_BYTES + 1))
        outside = self.root / "outside.md"
        outside.write_text(REGISTRY, encoding="utf-8")
        (repo / "10-sources").mkdir()
        (repo / "10-sources" / "registry.md").symlink_to(outside)
        found = screens.research_screen.registry(repo)
        self.assertEqual([(f["file"], bool(f["error"])) for f in found["files"]], [("SOURCES.md", True)])
        self.assertEqual(found["rows"], [])

    def test_a_claim_is_a_sentence_that_links_a_ledger_row_and_its_grades_decide_it(self):
        # sd:5064: the claim map read nothing; the board said "no claim reader" for every project.
        found = screens.research_screen.registry(claimed(self.root))
        got = [(c["doc"], c["line"], c["s"], c["text"], c["keys"]) for c in found["claims"]]
        spec, note, summary, rumour, ungraded = (f"https://example.test/{n}" for n in ("spec", "note", "summary", "rumour", "ungraded"))
        self.assertEqual(got, [
            ("20-map/MAP.md", 1, "unverified", "An ungraded row backs nothing (u).", [ungraded]),
            ("20-map/MAP.md", 1, "supported", "Also see https://example.test/note.", [note]),
            ("30-brief/BRIEF.md", 3, "supported", "The release shipped in March (spec).", [spec]),
            ("30-brief/BRIEF.md", 3, "unverified", "A summary says it slipped (summary).", [summary]),
            ("30-brief/BRIEF.md", 5, "supported", "The vendor confirmed it (Note. Vendor) in May.", [note]),
            ("30-brief/BRIEF.md", 7, "supported", "Both readings stand (note, rumour).", [note, rumour]),
            ("30-brief/BRIEF.md", 8, "unverified", "Only a rumour backs this (rumour).", [rumour]),
            ("30-brief/BRIEF.md", 14, "supported", "Row · Spec · used", [spec]),
        ])
        self.assertEqual((found["tally"], found["claims_total"], found["docs_read"], found["unread"], found["graded"]),
                         ({"supported": 5, "unverified": 3, "ungraded": 1}, 8, 2, [], 5))
        self.assertEqual([c["grades"] for c in found["claims"]], ["", "B", "A", "C", "B", "BU", "U", "A"])
        cited = {r["title"]: (r["key"], r["cited"]) for r in found["rows"]}
        self.assertEqual(cited, {"Spec release": (spec, 2), "Vendor note": (note, 3), "A summary": (summary, 1),
                                 "Rumour": (rumour, 2), "Ungraded": (ungraded, 1), "Unlinked primary": ("", 0)})

    def test_a_ledger_names_its_own_grades_and_the_claim_types_say_how_each_is_graded(self):
        # sd:5297: the claim map gave no reason for a type; its rule sat only in the legend's copy, and the grades in none.
        repo = claimed(self.root)
        (repo / "SOURCES.md").write_text(LEGEND, encoding="utf-8")
        found = screens.research_screen.registry(repo)
        self.assertEqual(found["grades"], {
            "A": "primary source, read directly (spec, source code).", "B": "secondary, read directly (blog).",
            "C": "search-result summary only, full page not read.", "U": "unverified: fetch failed; lead only.",
            "M": "measured in this repo, reproducible from a named tool."})
        claims = screens.research_screen.sources("research/claims", now=NOW, backend=lambda *_: found)["claims"]
        self.assertEqual(claims["grades"], found["grades"])
        self.assertEqual(claims["types"], {"supported": {"rule": "cites an A, B or M source", "grades": "ABM"},
                                           "unverified": {"rule": "cites only C, U or ungraded sources", "grades": "CU"}})
        # A ledger that defines no grades sends none, and a table cell in bold is never read as a definition.
        self.assertEqual(screens.research_screen.registry(claimed(self.root, "research/bare"))["grades"], {})

    def test_a_claim_cites_a_row_by_its_id_or_a_deeper_link_and_an_ungraded_ledger_leaves_it_unverified(self):
        # sd:5064 follow-up: real ledgers cite S12 or LOG-21 by ID, and link deeper paths than their rows; none matched.
        repo = checkout(self.root, "research/ids")
        for name, text in (("10-sources/registry.md", IDS), ("30-brief/BRIEF.md", CITES)):
            (repo / name).parent.mkdir(exist_ok=True)
            (repo / name).write_text(text, encoding="utf-8")
        found = screens.research_screen.registry(repo)
        got = [(c["line"], c["text"][:22], c["keys"], c["s"], c["grades"]) for c in found["claims"]]
        self.assertEqual(got, [
            (1, "The repo pins it (file", ["https://example.test/org/repo"], "unverified", ""),
            (1, "S12's notes agree.", ["id:S12"], "unverified", ""),
            (2, "The old pin S3-old sta", ["id:S3-old"], "unverified", ""),
            (2, "A sibling path falls t", ["https://example.test/org"], "unverified", ""),
            (3, "LOG-21 is open.", ["https://example.test/browse/LOG-21"], "unverified", ""),
        ])
        self.assertEqual((found["tally"], found["graded"]), ({"supported": 0, "unverified": 5, "ungraded": 5}, 0))
        self.assertEqual({r["id"]: (r["key"], r["cited"]) for r in found["rows"]}, {
            "S1": ("https://example.test/org/repo", 1), "S2": ("https://example.test/org", 1), "S12": ("id:S12", 1),
            "S3-old": ("id:S3-old", 1), "LOG-21": ("https://example.test/browse/LOG-21", 1)})

    def test_an_id_ledger_carries_its_grade_in_a_grade_column(self):
        # sd:5064 grades: an ID ledger keeps its ID first, so the grade sits in a column headed Grade.
        repo = checkout(self.root, "research/idgrades")
        ledger = ("# Ledger\n\n## Sources\n\n| ID | Grade | Source | Scope |\n|---|---|---|---|\n"
                  "| S1 | A | [Repo](https://example.test/org/repo) | code |\n"
                  "| S2 | C | [Post](https://example.test/post) | summary |\n")
        for name, text in (("10-sources/registry.md", ledger), ("30-brief/BRIEF.md", "S1 holds it. S2 says so.\n")):
            (repo / name).parent.mkdir(exist_ok=True)
            (repo / name).write_text(text, encoding="utf-8")
        found = screens.research_screen.registry(repo)
        self.assertEqual([(c["text"], c["s"], c["grades"]) for c in found["claims"]],
                         [("S1 holds it.", "supported", "A"), ("S2 says so.", "unverified", "C")])
        self.assertEqual(found["graded"], 2)
        self.assertEqual([r.get("grade") for r in found["rows"]], ["A", "C"])  # the page tallies and colours by it

    def test_a_document_the_claim_reader_skips_is_named_never_an_empty_success(self):
        repo = claimed(self.root)
        outside = self.root / "outside.md"
        outside.write_text(BRIEF, encoding="utf-8")
        (repo / "30-brief" / "linked.md").symlink_to(outside)
        (repo / "40-docs").mkdir()
        (repo / "40-docs" / "big.md").write_text("x" * 4000, encoding="utf-8")
        with mock.patch.object(screens.research_screen, "CLAIM_BYTES", 2000):
            found = screens.research_screen.registry(repo)
        self.assertEqual(found["unread"], [
            {"doc": "30-brief/linked.md", "error": "a link, which the reader does not follow"},
            {"doc": "40-docs/big.md", "error": "larger than the 2 MB the reader reads"}])
        self.assertEqual((found["docs_read"], found["claims_total"]), (2, 8))
        with mock.patch.object(screens.research_screen, "CLAIM_FILES", 1):
            found = screens.research_screen.registry(repo)
        self.assertEqual(found["unread"], [{"doc": "3 more documents", "error": "past the 1-document bound"}])
        self.assertEqual(found["claims_total"], 2)
        with mock.patch.object(screens.research_screen, "UNREAD", 2), mock.patch.object(screens.research_screen, "CLAIM_BYTES", 10):
            found = screens.research_screen.registry(repo)
        self.assertEqual(found["unread"], [{"doc": "20-map/MAP.md", "error": "larger than the 2 MB the reader reads"},
                                           {"doc": "3 more documents", "error": "skipped as well; the list stops here"}])
        found = screens.research_screen.registry(repo, time_left=lambda: 0.0)
        self.assertEqual((found["unread"], found["claims"]),
                         ([{"doc": "4 more documents", "error": "the reading ran out of time"}], []))

    def test_the_claim_map_and_ledger_together_stay_under_the_print_bound_and_keep_cited_rows(self):
        repo = claimed(self.root)
        ledger = GRADED + "".join(f"| B | [Filler {n}](https://example.test/f{n}) | {'é' * 150} |\n" for n in range(80))
        (repo / "10-sources" / "registry.md").write_text(ledger, encoding="utf-8")
        brief = "".join(f"Claim {n} {'é' * 200} ([n](https://example.test/note)).\n\n" for n in range(300))
        (repo / "40-docs").mkdir()
        (repo / "40-docs" / "long.md").write_text(brief, encoding="utf-8")
        found = screens.research_screen.registry(repo)
        self.assertLessEqual(len(json.dumps(found, ensure_ascii=False, separators=(",", ":")).encode("utf-8")),
                             screens.research_screen.PRINT_BYTES)
        self.assertEqual((found["total"], found["claims_total"]), (86, 308))
        self.assertLess(len(found["claims"]), screens.research_screen.CLAIMS)
        self.assertTrue(found["claims"] and found["rows"])
        # Every cited row is kept ahead of the filler, in ledger order.
        self.assertEqual([r["title"] for r in found["rows"][:5]], ["Spec release", "Vendor note", "A summary", "Rumour", "Ungraded"])

    def test_the_stage_is_the_numbered_directories_that_hold_markdown(self):
        bare = checkout(self.root, "group/bare")
        self.assertIsNone(screens.research_screen.stage(bare))
        laid = checkout(self.root, "group/laid", dirs=[("00-overview", True), ("10-sources", False), ("30-brief", True)])
        self.assertEqual(screens.research_screen.stage(laid), ["00-overview", "30-brief"])
        # sd:5661: 05-architecture is a stage of its own, between the overview and the sources.
        self.assertEqual(screens.research_screen.DIRS, ("00-overview", "05-architecture", "10-sources", "20-map", "30-brief", "40-docs"))
        self.assertNotIn("05-architecture", screens.research_screen.CLAIM_DIRS)
        drawn = checkout(self.root, "group/drawn", dirs=[("05-architecture", True), ("20-map", True)])
        self.assertEqual(screens.research_screen.stage(drawn), ["05-architecture", "20-map"])
        self.assertEqual(screens.research_screen.pages([{"src": "05-architecture/ARCHITECTURE.md", "out": "architecture", "title": "Architecture",
                                                 "state": "fresh"}]),
                         {"05-architecture": {"title": "Architecture", "out": "architecture", "state": "fresh"}})

    def test_render_is_unknown_without_a_read_config_or_documents_and_counts_what_is_not_fresh(self):
        self.assertEqual(screens.research_screen.render({"error": "computed"})["s"], "unknown")
        self.assertEqual(screens.research_screen.render({"error": "", "docs": []})["txt"], "no documents declared")
        self.assertEqual(screens.research_screen.render({"error": "", "docs": [{"state": "stale"}]})["s"], "caution")
        stale = screens.research_screen.render({"error": "", "docs": [{"state": "stale"}, {"state": "not built"}, {"state": "fresh"}]})
        self.assertEqual(stale, {"s": "caution", "txt": "2 of 3 documents not fresh", "sub": "1 stale · 1 not built"})
        fresh = screens.research_screen.render({"error": "", "docs": [{"state": "fresh", "updated": "2026-09-01"}]})
        self.assertEqual(fresh, {"s": "ok", "txt": "1 of 1 fresh", "sub": "newest source 2026-09-01"})

    def test_a_key_names_only_a_research_checkout_under_the_root(self):
        checkout(self.root, "group/one")
        (self.root / "group" / "plain").mkdir()
        (self.root / "group" / "link").symlink_to(self.root / "group" / "one")
        self.assertEqual(screens.research_screen.checkout(self.root, "group/one"), self.root / "group" / "one")
        for key in ("group/plain", "group/link", "../group/one", "group/../group/one", ".hidden", "group/one/extra"):
            self.assertIsNone(screens.research_screen.checkout(self.root, key), key)

    def test_the_board_cuts_documents_then_projects_to_stay_under_its_print_bound(self):
        docs = "".join(f"dict(src='{'s' * 300}.md', out='o{i}', title='{'t' * 700}'),\n" for i in range(100))
        for n in range(3):
            checkout(self.root, f"deep/w{n}", conf=f"DOCS=[\n{docs}]\n")
        for n in range(220):
            checkout(self.root, f"many/{'m' * 90}{n:03}", conf="DOCS=[]\n")
        collectors = collectors_module()
        with mock.patch.object(collectors, "REPO_ROOT", self.root), mock.patch.object(collectors, "git_facts", return_value=None):
            found = screens.research_screen.board(collectors)
        self.assertLessEqual(len(json.dumps(found, ensure_ascii=False, separators=(",", ":")).encode("utf-8")), screens.research_screen.PRINT_BYTES)
        listed = found["projects"]
        self.assertEqual(found["cut"], 223 - len(listed))
        self.assertGreater(found["cut"], 0)
        self.assertTrue(all(p["docs_total"] == 100 for p in listed if p["key"].startswith("deep/")))
        # Documents go before projects: the three wide checkouts sort first and stay listed with their whole count.
        self.assertEqual([p["key"] for p in listed[:3]], ["deep/w0", "deep/w1", "deep/w2"])
        self.assertTrue(all(len(p["docs"]) < 100 for p in listed[:3]))

    def test_a_linked_checkout_or_group_is_never_read(self):
        # The walk followed linked groups and checkouts, so it parsed a config and ran git outside the root before the board dropped the row.
        checkout(self.root, "group/one")
        outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        checkout(outside, "group/away")
        (self.root / "group" / "linked").symlink_to(outside / "group" / "away")
        (self.root / "elsewhere").symlink_to(outside / "group")
        (self.root / "group" / "inner").symlink_to(self.root / "group" / "one")
        (self.root / "group" / "conf").mkdir()
        (self.root / "group" / "conf" / "research.conf.py").symlink_to(outside / "group" / "away" / "research.conf.py")
        collectors = collectors_module()
        with mock.patch.object(collectors, "REPO_ROOT", self.root), \
                mock.patch.object(collectors, "git_facts", return_value=None) as git, \
                mock.patch.object(collectors, "read_research_config", wraps=collectors.read_research_config) as conf:
            names = [item["name"] for item in collectors.collect_research()]
        self.assertEqual(names, ["one"])
        self.assertEqual([call.args[0] for call in conf.call_args_list], [self.root / "group" / "one" / "research.conf.py"])
        self.assertEqual([call.args[0] for call in git.call_args_list], [self.root / "group" / "one"])

    def test_a_page_built_into_docs_dashboard_counts_as_built(self):
        # sd-research-kit renders into docs/dashboard/; the collector looked only in build/, so every document was "not built".
        repo = checkout(self.root, "group/one")
        page = repo / "docs" / "dashboard" / "index.html"
        page.parent.mkdir(parents=True)
        page.write_text("<p>built</p>", encoding="utf-8")
        os.utime(repo / "index.md", (1_000_000_000, 1_000_000_000))
        old = checkout(self.root, "group/old")
        (old / "build").mkdir()
        (old / "build" / "index.html").write_text("<p>built</p>", encoding="utf-8")
        os.utime(old / "index.md", (1_000_000_000, 1_000_000_000))
        collectors = collectors_module()
        with mock.patch.object(collectors, "REPO_ROOT", self.root), mock.patch.object(collectors, "git_facts", return_value=None):
            states = {item["name"]: [d["state"] for d in item["docs"]] for item in collectors.collect_research()}
        self.assertEqual(states, {"one": ["fresh"], "old": ["fresh"]})

    def test_a_built_document_names_no_address_nothing_serves(self):
        # sd:2399: /research/<repo>/<out>.html had no route, and no view reads it; the served copy is on Documents.
        repo = checkout(self.root, "group/one")
        (repo / "docs" / "dashboard").mkdir(parents=True)
        (repo / "docs" / "dashboard" / "index.html").write_text("<p>built</p>", encoding="utf-8")
        collectors = collectors_module()
        with mock.patch.object(collectors, "REPO_ROOT", self.root), mock.patch.object(collectors, "git_facts", return_value=None):
            [item] = collectors.collect_research()
        self.assertEqual([d["state"] for d in item["docs"]], ["fresh"])
        self.assertNotIn("href", item["docs"][0])

    # A config that builds DOCS with code: the declared reader refuses it, and running it would write the marker.
    COMPUTED = ("import pathlib\npathlib.Path({marker!r}).write_text('ran')\n"
                "DOCS = [dict(src=name + '.md', out=name, title=name.title()) for name in ('index',)]\n")

    def computed(self, key="group/one", manifest=None, digest=None):
        """A checkout with a computed config and, unless `manifest` is False, the research.json a render of it wrote."""
        self.marker = self.root / "executed"
        repo = checkout(self.root, key, conf=self.COMPUTED.format(marker=str(self.marker)))
        if manifest is not False:
            source = (repo / "research.conf.py").read_bytes()
            found = manifest or {"version": 1, "project": "One", "conf_sha256": digest or hashlib.sha256(source).hexdigest(),
                                 "docs": [{"src": "index.md", "out": "index", "title": "Index", "stand": "One line.",
                                           "links": [["Spec", "https://example.test/spec"]]}]}
            (repo / "docs" / "dashboard").mkdir(parents=True)
            (repo / "docs" / "dashboard" / "research.json").write_text(json.dumps(found), encoding="utf-8")
        return repo

    def collect(self):
        collectors = collectors_module()
        with mock.patch.object(collectors, "REPO_ROOT", self.root), mock.patch.object(collectors, "git_facts", return_value=None):
            found = collectors.collect_research()
        self.assertFalse(self.marker.exists(), "the collector executed research.conf.py")
        return found

    def test_a_computed_config_is_read_from_the_manifest_its_render_wrote(self):
        # system sd:5659: five live configs build DOCS with code, so the board said "config unread" for each.
        self.computed()
        [item] = self.collect()
        self.assertEqual((item["error"], item["manifest"], item["project"]), ("", "current", "One"))
        self.assertEqual([(d["src"], d["out"], d["title"], d["stand"], d["state"]) for d in item["docs"]],
                         [("index.md", "index", "Index", "One line.", "not built")])
        self.assertEqual(item["links"], [["Spec", "https://example.test/spec"]])
        self.assertEqual(screens.research_screen.render(item)["txt"], "1 of 1 documents not fresh")

    def test_a_manifest_of_an_older_config_is_used_and_marked_for_a_render(self):
        self.computed(digest="0" * 64)
        [item] = self.collect()
        self.assertEqual((item["error"], item["manifest"], [d["out"] for d in item["docs"]]), ("", "older", ["index"]))
        self.assertEqual(screens.research_screen.render(item), {"s": "caution", "txt": "manifest from an older render",
                                                        "sub": "research.conf.py changed since; render again to refresh"})

    def test_with_no_manifest_the_refusal_names_the_render_that_writes_one(self):
        self.computed(manifest=False)
        [item] = self.collect()
        self.assertEqual(item["error"], "research.conf.py computes its data; run sd-research-kit render once to write "
                                        "docs/dashboard/research.json")
        self.assertEqual(screens.research_screen.render(item)["s"], "unknown")

    def test_a_declared_config_wins_over_any_manifest(self):
        repo = checkout(self.root, "group/one")
        (repo / "docs" / "dashboard").mkdir(parents=True)
        (repo / "docs" / "dashboard" / "research.json").write_text(json.dumps(
            {"version": 1, "project": "Other", "conf_sha256": "", "docs": [{"src": "other.md", "out": "other"}]}), encoding="utf-8")
        self.marker = self.root / "executed"
        [item] = self.collect()
        self.assertEqual((item["manifest"], [d["out"] for d in item["docs"]], item["project"]), ("", ["index"], "one"))

    def test_a_manifest_the_declared_reader_would_refuse_is_refused(self):
        # The manifest is checked as the declared reader checks a config: the same inventory, plus its own file guards.
        doc = {"src": "index.md", "out": "index"}
        cases = {
            "version 2": ({"version": 2, "docs": [doc]}, "not a version 1 manifest"),
            "version true": ({"version": True, "docs": [doc]}, "not a version 1 manifest"),
            "a list": ([doc], "not a version 1 manifest"),
            "no docs": ({"version": 1}, "inventory is invalid"),
            "101 docs": ({"version": 1, "docs": [doc] * 101}, "inventory is invalid"),
            "a string doc": ({"version": 1, "docs": ["index.md"]}, "research document 1 must be a declared dictionary"),
            "no out": ({"version": 1, "docs": [{"src": "index.md"}]}, "research document 1 requires a declared non-empty string 'out'"),
            "blank src": ({"version": 1, "docs": [{"src": " ", "out": "index"}]}, "research document 1 requires a declared non-empty string 'src'"),
        }
        for name, (manifest, reason) in cases.items():
            with self.subTest(name):
                repo = self.computed(key=f"bad/{name.replace(' ', '-')}", manifest=manifest)
                [item] = [i for i in self.collect() if i["path"] == str(repo)]
                self.assertIn(reason, item["error"])
                self.assertEqual(item["docs"], [])

    def test_a_linked_outside_oversized_or_unparsed_manifest_is_refused(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (outside / "research.json").write_text(json.dumps({"version": 1, "docs": []}), encoding="utf-8")
        linked = self.computed(key="g/linked", manifest=False)
        (linked / "docs" / "dashboard").mkdir(parents=True)
        (linked / "docs" / "dashboard" / "research.json").symlink_to(outside / "research.json")
        away = self.computed(key="g/away", manifest=False)
        (away / "docs").mkdir()
        (away / "docs" / "dashboard").symlink_to(outside)
        folder = self.computed(key="g/folder", manifest=False)
        (folder / "docs" / "dashboard" / "research.json").mkdir(parents=True)
        big = self.computed(key="g/big")
        (big / "docs" / "dashboard" / "research.json").write_text(" " * (2 * 1024 * 1024 + 1), encoding="utf-8")
        broken = self.computed(key="g/broken")
        (broken / "docs" / "dashboard" / "research.json").write_text("{", encoding="utf-8")
        errors = {item["name"]: item["error"] for item in self.collect()}
        for name in ("linked", "away", "folder"):
            self.assertIn("is linked, not a regular file, or outside its repository", errors[name], name)
        self.assertIn("exceeds the bounded read size", errors["big"])
        self.assertIn("is not JSON", errors["broken"])

    def test_a_manifest_field_that_is_not_text_is_dropped(self):
        self.computed(manifest={"version": 1, "project": 7, "conf_sha256": None, "docs": [
            {"src": "index.md", "out": "index", "title": ["x"], "eyebrow": 3, "links": [["Spec", 4], ["Ok", "https://example.test/ok"], "x"]}]})
        [item] = self.collect()
        self.assertEqual((item["project"], item["manifest"], item["docs"][0]["title"], item["docs"][0]["eyebrow"]), ("one", "older", "index", ""))
        self.assertEqual(item["links"], [["Ok", "https://example.test/ok"]])

    def test_the_child_counts_its_deadline_from_the_page_start(self):
        # sd:2501: the child counted from its own main(), so a slow interpreter start spent the margin and the page's kill won.
        argv = []

        class Budget:
            seconds = screens.research_screen.RESEARCH_SECONDS

            def __init__(self, *_, **__):
                pass

            def run(self, command, label):
                argv.append(command)
                return mock.Mock(returncode=0, stdout="{}", stderr="")

        stub = mock.Mock(Budget=Budget, OverBudget=RuntimeError)
        before = time.clock_gettime(time.CLOCK_MONOTONIC)
        with mock.patch.object(screens.research_screen, "_collectors", return_value=stub):
            screens.research_screen.collect("board")
            screens.research_screen.collect("sources", "research/alpha")
        after = time.clock_gettime(time.CLOCK_MONOTONIC)
        # The plugin's own file, isolated, with the core dashboard first on its path (`research_experiments.RUN`).
        self.assertEqual({tuple(a[1:3]) + (a[5],) for a in argv}, {("-I", "-c", str(screens.research_screen.CHILD))})
        self.assertEqual([a[6:-1] for a in argv], [["board", "4"], ["sources", "research/alpha", "0", "4"]])
        self.assertTrue(all(before <= float(a[-1]) <= after for a in argv), argv)
        deadlines = []

        class Collectors:
            REPO_ROOT = str(self.root)

            @staticmethod
            @contextlib.contextmanager
            def set_deadline(seconds, *, started):
                deadlines.append(started)
                yield

        since = time.clock_gettime(time.CLOCK_MONOTONIC) - 2.0
        with mock.patch.object(screens.research_screen, "_collectors", return_value=Collectors), \
                mock.patch.object(screens.research_screen, "board", return_value={}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(screens.research_screen.main(["board", "4", f"{since:.6f}"]), 0)
        # Two seconds spent starting come off the deadline, never on top of it.
        self.assertLessEqual(deadlines[0], time.monotonic() - 2.0)


class TheDocument(ScreenCase):
    """`research_screen.document` and `sources`, through the real child, against a temporary checkout tree."""

    def setUp(self):
        super().setUp()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict("os.environ", {"REPO_ROOT": str(self.root)}))

    def test_the_board_lists_each_checkout_with_its_key_stage_render_and_config_refusal(self):
        checkout(self.root, "research/alpha", dirs=[("00-overview", True)], registry=REGISTRY)
        checkout(self.root, "research/beta", conf="A=dict(src='x.md')\nA['out']='x'\nDOCS=[A]\n")
        doc = screens.research_screen.document(now=NOW)
        self.assertEqual(doc["error"], "")
        self.assertEqual((doc["read"], doc["cap"], doc["dirs"]), (NOW, 2, list(screens.research_screen.DIRS)))
        self.assertEqual(doc["rounds"], {"available": False, "reason": screens.research_screen.ROUNDS_REASON})
        self.assertNotIn("claims", doc)  # the claim map is per project, in the ledger document (sd:5064)
        rows = {p["key"]: p for p in doc["projects"]}
        self.assertEqual(set(rows), {"research/alpha", "research/beta"})
        alpha, beta = rows["research/alpha"], rows["research/beta"]
        self.assertEqual((alpha["label"], alpha["dirs"], alpha["render"]["s"], alpha["conf"], alpha["git"]),
                         ("alpha", ["00-overview"], "caution", None, None))
        self.assertEqual(alpha["docs"], [{"title": "Index", "src": "index.md", "state": "not built", "updated": alpha["docs"][0]["updated"]}])
        self.assertEqual((beta["render"]["s"], beta["dirs"]), ("unknown", None))
        self.assertEqual(beta["conf"], "research.conf.py computes its data; run sd-research-kit render once to write docs/dashboard/research.json")

    def test_each_project_of_the_board_carries_the_area_of_its_checkout(self):
        """sd:15772: the rail's Area pick filters the board by each project's `area`, which the page's read asks the
        core's `placer` for by the checkout's path. A board that did not read names no project and asks for none."""
        pages, _, _ = loaded()
        read = next(api.read for page in pages if page.routes[0] == "/research" for api in page.api if api.path == "/api/research/page")
        board = {"error": "", "projects": [{"key": "research/alpha", "path": "~/repos/research/alpha"},
                                           {"key": "group/gamma", "path": "~/repos/group/gamma"}, {"key": "bare"}]}
        asked = []

        def placer(connection):
            self.assertIs(connection, self.connection)
            return lambda repo=None: asked.append(repo) or ("acme" if repo and "/group/" in repo else "personal")

        with mock.patch("sd_dashboard.places.placer", placer):
            with mock.patch.object(screens.research_screen, "document", return_value=board) as document:
                doc = read(SimpleNamespace(connection=self.connection, now=NOW))
            self.assertEqual(document.call_args.kwargs, {"now": NOW})
            self.assertEqual([(p["key"], p["area"]) for p in doc["projects"]],
                             [("research/alpha", "personal"), ("group/gamma", "acme"), ("bare", "personal")])
            self.assertEqual(asked, ["~/repos/research/alpha", "~/repos/group/gamma", None])
            with mock.patch.object(screens.research_screen, "document", return_value={"error": "over budget", "projects": []}):
                self.assertEqual(read(SimpleNamespace(connection=self.connection, now=NOW)), {"error": "over budget", "projects": []})
        self.assertEqual(len(asked), 3)

    def test_a_ledger_is_served_only_for_a_research_checkout(self):
        checkout(self.root, "research/alpha", registry=REGISTRY)
        (self.root / "research" / "plain").mkdir()
        found = screens.research_screen.sources("research/alpha", now=NOW)
        self.assertEqual((found["error"], found["total"], [r["id"] for r in found["rows"]]), ("", 3, ["A", "B", "S3"]))
        for key in ("research/plain", "research/missing", "../etc", "research/alpha/x"):
            self.assertIsNone(screens.research_screen.sources(key, now=NOW), key)

    def test_the_board_lists_only_the_checkouts_a_ledger_is_served_for(self):
        # A linked checkout, or a group linked out of the root, was on the board while its ledger was a 404.
        checkout(self.root, "research/alpha", registry=REGISTRY)
        outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        checkout(outside, "group/away", registry=REGISTRY)
        (self.root / "research" / "linked").symlink_to(outside / "group" / "away")
        (self.root / "elsewhere").symlink_to(outside / "group")
        keys = [p["key"] for p in screens.research_screen.document(now=NOW)["projects"]]
        self.assertEqual(keys, ["research/alpha"])
        for key in ("research/linked", "elsewhere/away"):
            self.assertIsNone(screens.research_screen.sources(key, now=NOW), key)

    def test_a_ledger_is_never_served_through_a_linked_group_or_config(self):
        # The key path took a checkout through a linked group, or one whose research.conf.py is a link; the walk skips both.
        checkout(self.root, "research/alpha", registry=REGISTRY)
        (self.root / "alias").symlink_to(self.root / "research")
        linked = self.root / "research" / "conflink"
        linked.mkdir()
        (linked / "SOURCES.md").write_text(REGISTRY, encoding="utf-8")
        (linked / "research.conf.py").symlink_to(self.root / "research" / "alpha" / "research.conf.py")
        self.assertEqual([p["key"] for p in screens.research_screen.document(now=NOW)["projects"]], ["research/alpha"])
        self.assertEqual(screens.research_screen.sources("research/alpha", now=NOW)["total"], 3)
        for key in ("alias/alpha", "research/conflink"):
            self.assertIsNone(screens.research_screen.sources(key, now=NOW), key)
        # REPO_ROOT itself may be a link; a checkout directly under it still serves its ledger.
        checkout(self.root, "solo", registry=REGISTRY)
        link = Path(self.enterContext(tempfile.TemporaryDirectory())) / "repos"
        link.symlink_to(self.root)
        with mock.patch.dict("os.environ", {"REPO_ROOT": str(link)}):
            self.assertEqual(screens.research_screen.sources("solo", now=NOW)["total"], 3)

    def test_an_accepted_config_at_its_limits_still_fits_the_board(self):
        # 100 documents with 700-character titles printed 75,763 bytes; the 64 KiB read killed the child and the board was empty.
        docs = "".join(f"dict(src='index.md', out='o{i}', title='{'t' * 700}'),\n" for i in range(100))
        checkout(self.root, "research/wide", conf=f"DOCS=[\n{docs}]\n")
        checkout(self.root, "research/alpha")
        doc = screens.research_screen.document(now=NOW)
        self.assertEqual(doc["error"], "")
        rows = {p["key"]: p for p in doc["projects"]}
        self.assertEqual(set(rows), {"research/alpha", "research/wide"})
        wide = rows["research/wide"]
        self.assertEqual((wide["docs_total"], wide["render"]["txt"]), (100, "100 of 100 documents not fresh"))
        self.assertTrue(all(len(d["title"]) <= screens.research_screen.CELL for d in wide["docs"]))

    def test_the_ledger_document_carries_the_claim_map_through_the_child(self):
        claimed(self.root, "research/alpha")
        found = screens.research_screen.sources("research/alpha", now=NOW)
        self.assertEqual(found["error"], "")
        claims = found["claims"]
        self.assertEqual((claims["total"], claims["tally"], claims["read"], claims["unread"], claims["dirs"]),
                         (8, {"supported": 5, "unverified": 3, "ungraded": 1}, 2, [], ["20-map", "30-brief", "40-docs"]))
        self.assertEqual(claims["graded"], 5)
        self.assertEqual(claims["rows"][2]["text"], "The release shipped in March (spec).")
        self.assertEqual({r["title"]: r["cited"] for r in found["rows"]}["Vendor note"], 3)
        # A child that sends no claim map gives None, which the page reads as unknown, never as "no claims".
        bare = screens.research_screen.sources("research/alpha", now=NOW, backend=lambda *_: {"found": True, "rows": [], "total": 0})
        self.assertIsNone(bare["claims"])

    def test_each_populated_stage_links_the_page_documents_serves_for_its_first_document(self):
        # sd:5657: a stage bar opens its document. The address is the one /documents/<key>/<file> serves for this checkout,
        # never one built from the out name alone: a page under build/, or under a key two checkouts claim, gets no link.
        conf = ("DOCS=[dict(src='00-overview/README.md', out='overview', title='Overview'),\n"
                " dict(src='05-architecture/ARCHITECTURE.md', out='architecture', title='Architecture'),\n"
                " dict(src='20-map/MAP.md', out='map', title='Map'), dict(src='./20-map/extra.md', out='extra', title='Extra'),\n"
                " dict(src='30-brief/BRIEF.md', out='brief', title='Brief'), dict(src='40-docs/a/guide.md', out='guide', title='Guide')]\n")
        repo = checkout(self.root, "research/alpha", conf=conf, dirs=[(d, True) for d in screens.research_screen.DIRS])
        for src in ("00-overview/README.md", "05-architecture/ARCHITECTURE.md", "20-map/MAP.md", "20-map/extra.md", "30-brief/BRIEF.md", "40-docs/a/guide.md"):
            (repo / src).parent.mkdir(parents=True, exist_ok=True)
            (repo / src).write_text("# page\n", encoding="utf-8")
        built = repo / "docs" / "dashboard"
        built.mkdir(parents=True)
        for out in ("architecture", "map", "extra", "brief"):
            (built / f"{out}.html").write_text("<p>built</p>", encoding="utf-8")
        (repo / "build").mkdir()
        (repo / "build" / "guide.html").write_text("<p>built</p>", encoding="utf-8")  # the old layout: nothing serves it
        self.enterContext(mock.patch.object(documents, "REPO_ROOT", self.root))
        self.enterContext(mock.patch.object(documents, "CONFIG", self.root / "no-documents.conf"))
        stages = {p["key"]: p for p in screens.research_screen.document(now=NOW)["projects"]}["research/alpha"]["stages"]
        self.assertEqual({d: s["href"] for d, s in stages.items()},
                         {"00-overview": "", "05-architecture": "/documents/alpha/architecture.html", "10-sources": "",
                          "20-map": "/documents/alpha/map.html", "30-brief": "/documents/alpha/brief.html",
                          "40-docs": ""})
        self.assertEqual((stages["20-map"]["title"], stages["20-map"]["why"]), ("Map", ""))
        self.assertIn("not built", stages["00-overview"]["why"])
        self.assertIn("declares no document from 10-sources", stages["10-sources"]["why"])
        self.assertIn("not served", stages["40-docs"]["why"])
        # Another checkout named alpha contests the Documents key: neither is served, so neither stage links.
        other = checkout(self.root, "other/alpha", conf=conf, dirs=[("20-map", True)])
        (other / "docs" / "dashboard").mkdir(parents=True)
        (other / "docs" / "dashboard" / "map.html").write_text("<p>other</p>", encoding="utf-8")
        rows = {p["key"]: p for p in screens.research_screen.document(now=NOW)["projects"]}
        for key in ("research/alpha", "other/alpha"):
            self.assertEqual(rows[key]["stages"]["20-map"]["href"], "", key)
            self.assertIn("not served", rows[key]["stages"]["20-map"]["why"], key)

    def test_a_documents_read_that_fails_links_no_stage_and_says_so(self):
        checkout(self.root, "research/alpha", conf="DOCS=[dict(src='20-map/MAP.md', out='map', title='Map')]\n", dirs=[("20-map", True)])
        (self.root / "research" / "alpha" / "docs" / "dashboard").mkdir(parents=True)
        (self.root / "research" / "alpha" / "docs" / "dashboard" / "map.html").write_text("<p>built</p>", encoding="utf-8")
        (self.root / "research" / "alpha" / "20-map" / "MAP.md").write_text("# map\n", encoding="utf-8")
        with mock.patch.object(documents, "roots", side_effect=OSError("disk gone")):
            [row] = screens.research_screen.document(now=NOW)["projects"]
        self.assertEqual(row["stages"]["20-map"]["href"], "")
        self.assertIn("disk gone", row["stages"]["20-map"]["why"])

    def slow_git(self, *slow, seconds=30):
        """A `git` first on PATH that hangs in each checkout named in `slow` and answers at once in every other."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cases = "".join(f"case \"$2\" in */{name}) sleep {seconds};; esac\n" for name in slow)
        (folder / "git").write_text("#!/bin/sh\n" + cases + "case \"$3\" in rev-parse) echo main;; "
                                    "log) printf '2026-09-05T10:00:00Z\\037A commit\\037operator';; esac\n", encoding="utf-8")
        (folder / "git").chmod(0o755)
        self.enterContext(mock.patch.dict("os.environ", {"PATH": f"{folder}:{os.environ['PATH']}"}))

    def test_a_checkout_whose_git_hangs_is_not_read_and_every_other_project_stays_listed(self):
        # sd:16084: one slow git call ran into the child's deadline, the child ended there, and Research and Experiments listed nothing.
        for name in ("alpha", "slow", "zeta"):
            (checkout(self.root, f"research/{name}", dirs=[("30-brief", True)]) / ".git").mkdir()
        (self.root / "research" / "slow" / screens.research_screen.BRIEF).write_text("# Status\n", encoding="utf-8")
        self.slow_git("slow")
        doc = screens.research_screen.document(now=NOW)
        self.assertEqual(doc["error"], "")
        rows = {p["key"]: p for p in doc["projects"]}
        self.assertEqual(set(rows), {"research/alpha", "research/slow", "research/zeta"})
        self.assertEqual(rows["research/slow"]["git"], {"error": "git took longer than 1 second"})
        self.assertIsNotNone(rows["research/slow"]["experiment"])  # the brief is a file read, so Experiments still lists it
        for name in ("alpha", "zeta"):
            self.assertEqual((rows[f"research/{name}"]["git"]["branch"], rows[f"research/{name}"]["git"]["subject"]), ("main", "A commit"))

    def test_when_every_git_hangs_the_board_still_lists_each_project_within_its_budget(self):
        names = [f"p{n}" for n in range(6)]
        for name in names:
            (checkout(self.root, f"research/{name}") / ".git").mkdir()
        self.slow_git(*names)
        doc = screens.research_screen.document(now=NOW)
        self.assertEqual((doc["error"], len(doc["projects"])), ("", 6))
        self.assertTrue(all(set(p["git"]) == {"error"} for p in doc["projects"]), doc["projects"])
        self.assertIn("the reading ran out of time before git", [p["git"]["error"] for p in doc["projects"]])

    def test_a_reader_that_fails_is_named_and_lists_nothing(self):
        def broken(*_):
            raise ValueError("research reading was stopped at its budget: python ran past its budget of 4 seconds")
        doc = screens.research_screen.document(now=NOW, backend=broken)
        self.assertEqual((doc["projects"], doc["error"]), ([], "research reading was stopped at its budget: python ran past its budget of 4 seconds"))
        self.assertIn("stopped at its budget", screens.research_screen.sources("research/alpha", now=NOW, backend=broken)["error"])


class ThePage(Plugged, BrowserSession):
    def test_the_route_answers_under_the_shared_policy(self):
        status, headers, body = self.request("/research")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Security-Policy"], server.CSP)
        self.assertIn("<title>Research · system</title>", body)
        self.assertEqual(Refused(body).found, [])
        scripts = re.findall(r'<script src="/ui/([^"?]+)', body)
        self.assertEqual(scripts, ["theme.js", "markup.js", "icons.js", "sections.js", "read.js", "commands.js", "research/research.js",
                                   "shell.js"])
        for path in re.findall(r'(?:src|href)="(/ui/[^"]+)"', body):
            self.assertEqual(self.request(path)[0], 200, path)

    def test_the_rail_opens_the_new_page(self):
        self.assertEqual(v2.SECTIONS.get("Research"), "/research")

    def test_the_data_routes_need_a_session_take_no_query_and_name_an_unknown_checkout(self):
        cookie = {"Cookie": self.cookie}
        self.assertEqual(self.request("/api/research/page")[0], 403)
        self.assertEqual(self.request("/api/research/research/alpha")[0], 403)
        self.assertEqual(self.request("/api/research/page?state=caution", headers=cookie)[0], 400)
        board = {"root": "~/repos", "projects": [{"key": "research/alpha"}]}
        ledger = {"found": True, "files": [], "rows": [], "total": 0}
        answers = {("board",): board, ("sources", "research/alpha"): ledger}
        with mock.patch.object(screens.research_screen, "collect", lambda *a: answers.get(a, {"found": False})):
            status, _, body = self.request("/api/research/page", headers=cookie)
            self.assertEqual((status, json.loads(body)["projects"]), (200, board["projects"]))
            status, _, body = self.request("/api/research/research/alpha", headers=cookie)
            self.assertEqual((status, json.loads(body)["key"]), (200, "research/alpha"))
            self.assertEqual(self.request("/api/research/research/missing", headers=cookie)[0], 404)
            self.assertEqual(self.request("/api/research/..%2Fetc", headers=cookie)[0], 404)


# The stand-in additions research.js needs beyond test_v2_tasks: the shell's row, url, setContext, its view switch (the views
# shown and the counts put on them) and a record of fetched paths.
SHELL_MORE = r"""
window.shell.row = () => ROW; window.shell.setContext = () => {}; OUT.urls = []; window.shell.url = q => OUT.urls.push(q);
OUT.views = []; OUT.counts = {}; function clearTimeout() {}
window.shell.view = Object.assign({}, window.shell.view, { show: id => OUT.views.push(id), count: (id, n) => { OUT.counts[id] = n; }, current: () => null });
var ROW = null;
"""


def ledger_reads(out):
    """The page's reads less the last deck run (pack sd:5525), which `TheScript` tests on its own."""
    return [path for path in out["gets"] if path != "/api/research/deck/status"]


def project(key, label, render, *, conf=None, docs=None, dirs=None):
    return {"key": key, "label": label, "path": f"~/repos/{key}", "dirs": dirs, "render": render, "conf": conf,
            "docs": docs or [], "git": {"branch": "main", "dirty": 1, "behind": 0, "last_iso": "2026-09-05T10:00:00Z", "subject": "A commit"}}


class TheScript(ScreenCase):
    """research.js against documents shaped as `research_screen` builds them."""

    def setUp(self):
        super().setUp()
        self.doc = screens.research_screen.document(now=NOW, backend=lambda *_: {"root": "~/repos", "projects": [
            project("research/alpha", "Alpha", {"s": "ok", "txt": "1 of 1 fresh", "sub": ""}, dirs=["00-overview", "10-sources"]),
            project("research/beta", "Beta", {"s": "caution", "txt": "1 of 1 documents not fresh", "sub": "1 stale"},
                    docs=[{"title": "Brief", "src": "30-brief/BRIEF.md", "state": "stale", "updated": "2026-09-01"}]),
            project("group/gamma", "Gamma", {"s": "unknown", "txt": "config unread", "sub": ""}, conf="computed data"),
        ]})
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repo = checkout(root, "research/beta", registry=REGISTRY)
        (repo / "30-brief").mkdir()
        (repo / "30-brief" / "BRIEF.md").write_text("The spec shipped ([spec](https://example.test/spec)).\n\n"
                                                    "The note agrees ([note](https://example.test/note/)).\n", encoding="utf-8")
        self.ledger = screens.research_screen.sources("research/beta", now=NOW, backend=lambda *_: screens.research_screen.registry(repo))
        self.ledger["files"][0].update(mtime="2026-09-01T10:00Z", prov="Compiled.")

    def run_page(self, body, answer=None, search="", row="null"):
        answer = answer or (f"(path) => path === '/api/research/page' ? [200, {json.dumps(self.doc)}]"
                            f" : path === '/api/research/research/beta' ? [200, {json.dumps(self.ledger)}] : [404, {{ error: 'No research checkout at this address.' }}]")
        script = (STAND_IN + f"location.search = {json.dumps(search)};\n" + MARKUP_JS + "\nconst mk = window.markup.html;\n"
                  + SHELL + SHELL_MORE + "\n" + READ_SHELL + f"\nROW = {row};\nANSWER = {answer};\n" + COMMANDS_JS + RESEARCH_JS
                  + "\nvar R = {};\n(async () => { try {\n(DOC_LISTENERS.DOMContentLoaded || []).forEach(f => f());\nawait flush();\n"
                  + body + "\n} catch (e) { OUT.error = String(e) + ' ' + e.stack; } })();\n"
                  + "function run() { OUT.R = R; OUT.attention = OUT.attention; OUT.page = window.PAGE_ATTENTION;"
                  + " OUT.toasts = OUT.toasts.map(t => [t.msg, !!t.undo]); return JSON.stringify(OUT); }\n")
        result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script],
                                capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertIsNone(out["error"])
        return out

    def test_the_design_commands_are_registered_with_their_ids_labels_keys_and_risks(self):
        out = self.run_page("R.reg = REG.map(c => [c.id, c.on, c.label, c.key, c.risk]);")
        self.assertEqual(out["R"]["reg"], COMMANDS)

    def test_a_populated_stage_bar_opens_its_document_and_a_click_on_it_selects_no_row(self):
        # sd:5657: each populated bar with a served page is a link named for its stage and document; the rest stay inert
        # and say why. A click on a bar opens the page, not the row's Details.
        beta = next(p for p in self.doc["projects"] if p["key"] == "research/beta")
        beta["dirs"] = ["00-overview", "20-map", "30-brief"]
        beta["stages"] = {"00-overview": {"title": "Overview", "href": "", "state": "not built", "why": "Overview is not built: Render writes it"},
                          "10-sources": {"title": "", "href": "", "state": "", "why": "research.conf.py declares no document from 10-sources"},
                          "20-map": {"title": "Map <b>", "href": "/documents/beta/map.html", "state": "fresh", "why": ""},
                          "30-brief": {"title": "Brief", "href": "/documents/beta/brief.html", "state": "stale", "why": ""}}
        click = "ELS.rows.listeners.click[0]({ target: { closest: s => s === 'tr[data-id]' ? { dataset: { id: 'research/alpha' } } : %s } });"
        out = self.run_page("R.rows = ELS.rows.html; R.before = selected;"
                            + click % "(s.split(', ').includes('a') ? {} : null)" + " R.onBar = selected;"
                            + click % "null" + " R.onRow = selected;")
        row = re.search(r'<tr data-id="research/beta".*?</tr>', out["R"]["rows"], re.S).group(0)
        links = re.findall(r'<a class="pip" href="([^"]+)" aria-label="([^"]+)" title="([^"]+)">', row)
        self.assertEqual(links, [("/documents/beta/map.html", "Open 20-map: Map &lt;b&gt;", "20-map: Map &lt;b&gt;"),
                                 ("/documents/beta/brief.html", "Open 30-brief: Brief", "30-brief: Brief, stale since its source changed")])
        self.assertIn('title="00-overview: Overview is not built: Render writes it"', row)
        self.assertIn('role="group" aria-label="Populated: 00-overview, 20-map, 30-brief"', row)
        # Alpha has no served page, so its track stays one image.
        alpha = re.search(r'<tr data-id="research/alpha".*?</tr>', out["R"]["rows"], re.S).group(0)
        self.assertNotIn("<a class=\"pip\"", alpha)
        self.assertIn('role="img" aria-label="Populated: 00-overview, 10-sources"', alpha)
        self.assertEqual((out["R"]["before"], out["R"]["onBar"], out["R"]["onRow"]), ("research/beta", "research/beta", "research/alpha"))

    def test_the_track_draws_one_bar_per_stage_and_the_architecture_bar_opens_its_document(self):
        # sd:5661: six stages, 05-architecture second. A checkout without the folder keeps that bar inert.
        beta = next(p for p in self.doc["projects"] if p["key"] == "research/beta")
        beta["dirs"] = ["05-architecture", "30-brief"]
        beta["stages"] = {"05-architecture": {"title": "Architecture", "href": "/documents/beta/architecture.html", "state": "fresh", "why": ""},
                          "30-brief": {"title": "Brief", "href": "", "state": "not built", "why": "Brief is not built: Render writes it"}}
        out = self.run_page("R.rows = ELS.rows.html;")
        rows = {key: re.search(rf'<tr data-id="{key}".*?</tr>', out["R"]["rows"], re.S).group(0) for key in ("research/alpha", "research/beta", "group/gamma")}
        for key, row in rows.items():
            self.assertEqual(len(re.findall(r'class="pip"', row)), 6, key)
        self.assertEqual(re.findall(r'<a class="pip" href="([^"]+)" aria-label="([^"]+)"', rows["research/beta"]),
                         [("/documents/beta/architecture.html", "Open 05-architecture: Architecture")])
        self.assertIn('<span class="pip" title="05-architecture"><i class=""></i></span>', rows["research/alpha"])
        # The track's columns follow the stage count; none is pinned to five.
        self.assertNotRegex(RESEARCH_CSS, r"\.track[^{]*\{[^}]*repeat\(5")

    def test_details_name_the_architecture_overview_and_offer_render_when_its_page_is_not_current(self):
        # sd:5661: Details carry the architecture overview: its page, or why there is none. Render is offered where a
        # render changes that (declared, and not built or stale); never where it cannot (not declared, not served).
        beta = next(p for p in self.doc["projects"] if p["key"] == "research/beta")
        beta["dirs"] = ["05-architecture", "30-brief"]
        render = '<button class="btn quiet sm" type="button" data-cmd="research.render" data-obj="research/beta">Render</button>'
        cases = {
            "fresh": ({"title": "Architecture", "href": "/documents/beta/architecture.html", "state": "fresh", "why": ""},
                      '<dt>Architecture</dt><dd><a href="/documents/beta/architecture.html">Architecture</a></dd>'),
            "stale": ({"title": "Architecture", "href": "/documents/beta/architecture.html", "state": "stale", "why": ""},
                      '<dt>Architecture</dt><dd><a href="/documents/beta/architecture.html">Architecture</a> · stale since its source changed ' + render + '</dd>'),
            "unbuilt": ({"title": "Architecture", "href": "", "state": "not built", "why": "Architecture is not built: Render writes it"},
                        '<dt>Architecture</dt><dd>Architecture is not built: Render writes it ' + render + '</dd>'),
            "undeclared": ({"title": "", "href": "", "state": "", "why": "research.conf.py declares no document from 05-architecture"},
                           '<dt>Architecture</dt><dd>research.conf.py declares no document from 05-architecture</dd>'),
        }
        for name, (stage, want) in cases.items():
            beta["stages"] = {"05-architecture": stage}
            out = self.run_page("select('research/beta', false); R.det = ELS.details.html;")
            self.assertIn(want, out["R"]["det"], name)
        beta["dirs"], beta["stages"] = ["30-brief"], {}
        out = self.run_page("select('research/beta', false); R.det = ELS.details.html;")
        self.assertIn("<dt>Architecture</dt><dd>none yet: 05-architecture/architecture.md starts from the sd-research-repo template</dd>", out["R"]["det"])

    def test_a_header_sorts_the_board_and_the_url_keeps_it(self):
        # sd:3455: the shell's sort header. State is the default; its bands draw only in that order.
        head = "ELS['rows-head'].listeners.click[0]({ target: { closest: s => s === 'button[data-sort]' ? { dataset: { sort: 'what' } } : null } });"
        ids = r'<tr data-id="([^"]+)"'
        out = self.run_page(f"R.head = ELS['rows-head'].html; R.rows = ELS.rows.html; {head} R.up = ELS.rows.html; R.head2 = ELS['rows-head'].html;"
                            f" {head} R.down = ELS.rows.html; R.url = String(OUT.urls[OUT.urls.length - 1]);")
        self.assertEqual(re.findall(r'data-sort="(\w+)"', out["R"]["head"]), ["s", "what", "stage", "render", "last"])
        self.assertEqual(re.findall(r'aria-sort="(\w+)"[^>]*><button[^>]*data-sort="(\w+)"', out["R"]["head"]), [("ascending", "s")])
        self.assertEqual(re.findall(ids, out["R"]["rows"]), ["research/beta", "group/gamma", "research/alpha"])
        self.assertIn("band-start", out["R"]["rows"])
        self.assertEqual(re.findall(r'aria-sort="(\w+)"[^>]*><button[^>]*data-sort="(\w+)"', out["R"]["head2"]), [("ascending", "what")])
        self.assertEqual(re.findall(ids, out["R"]["up"]), ["research/alpha", "research/beta", "group/gamma"])
        self.assertNotIn("band-start", out["R"]["up"])
        self.assertEqual(re.findall(ids, out["R"]["down"]), ["group/gamma", "research/beta", "research/alpha"])
        self.assertIn("sort=what", out["R"]["url"])
        self.assertIn("dir=desc", out["R"]["url"])
        out = self.run_page("R.rows = ELS.rows.html;", search="?sort=what&dir=desc")
        self.assertEqual(re.findall(ids, out["R"]["rows"]), ["group/gamma", "research/beta", "research/alpha"])

    def test_render_and_review_run_in_the_checkout(self):
        # sd:5632: Render posts the render run. sd:5655: Review posts the review run too.
        out = self.run_page("""const beta = C.get('research/beta');
R.lines = ['research.render', 'research.review'].map(id => [cmd(id).executes, cmd(id).cli(beta), cmd(id).primary ? cmd(id).primary(beta) : null]);
['research.render', 'research.review'].forEach(id => shellRun(cmd(id), beta)); await flush();""")
        self.assertEqual(out["R"]["lines"], [[True, "cd ~/'repos/research/beta' && sd-research-kit render", True],
                                             [True, "cd ~/'repos/research/beta' && sd-research-kit review", None]])
        self.assertEqual([p[:2] for p in out["posts"]], [["/api/research/render", {"repo": "research/beta"}],
                                                         ["/api/research/review", {"repo": "research/beta"}]])

    def test_renders_tip_and_details_name_the_queued_notion_mirror(self):
        """sd:6698: Render queues the Notion mirror and never writes Notion; its tip says so, and Details after a
        render list the run's mirror lines."""
        run = {"id": "render-20260906T120000Z", "state": "done", "reason": None, "repo": "research/beta", "finished": NOW,
               "mirrors": ["mirror: queued 10-notes/notes.md -> notion:abc"]}
        answer = (f"(path) => path === '/api/research/page' ? [200, {json.dumps(self.doc)}]"
                  f" : path === '/api/research/render' ? [202, {json.dumps(run)}]"
                  f" : path === '/api/research/research/beta' ? [200, {json.dumps(self.ledger)}] : [404, {{ error: 'none' }}]")
        out = self.run_page("""R.does = cmd('research.render').does; select('research/beta', false);
shellRun(cmd('research.render'), C.get('research/beta')); await flush(); await flush(); R.det = ELS.details.html;""", answer=answer)
        self.assertEqual(out["R"]["does"], "Renders in its checkout and queues the Notion mirror; a session writes it later.")
        self.assertIn("<h3>Last render</h3>", out["R"]["det"])
        self.assertIn("<li>mirror: queued 10-notes/notes.md -&gt; notion:abc</li>", out["R"]["det"])

    def render_answer(self, polls, *, status=None):
        """The board (its second read marked), a render's 202 queued run, and its polls answered in turn from `polls`."""
        doc = self.experiment_board()
        after = json.loads(doc)
        after["projects"][0]["render"] = {"s": "ok", "txt": "read again", "sub": ""}
        run = {"id": "render-20260906T120000Z", "state": "queued", "reason": None, "repo": "research/alpha", "out": None,
               "started": NOW, "finished": None}
        return run, (f"(POLLS = {json.dumps(polls)}, STATUS = {json.dumps({'run': status})},"
                     f" (path, body) => path === '/api/research/page' ? [200, (BOARDS = (typeof BOARDS === 'number' ? BOARDS : 0) + 1) > 1 ? {json.dumps(after)} : {doc}]"
                     f" : path === '/api/research/render' ? [202, {json.dumps(run)}] : path === '/api/research/deck/status' ? [200, STATUS]"
                     f" : path === '/api/research/deck/{run['id']}' ? POLLS.shift() : [404, {{ error: 'none' }}])")

    def test_a_render_shows_on_its_rows_while_it_runs_and_a_failed_one_redraws_them_with_its_reason(self):
        """sd:7273: Render pressed in Details: the board's row and Details say the run goes; once it fails, the board is
        read again and each says why. The Experiments row left with its view (sd:15772)."""
        reason = "sd-research-kit render exited 1: dashboard: no command by hand has executed this research.conf.py"
        run, answer = self.render_answer([])
        failed = {**run, "state": "failed", "reason": reason, "finished": NOW}
        out = self.run_page(f"""window.TIMERS = []; setTimeout = f => {{ TIMERS.push(f); return TIMERS.length; }};
select('research/alpha', true); shellRun(cmd('research.render'), C.get('research/alpha')); await flush();
R.rowRun = ELS.rows.html; R.detRun = ELS.details.html;
POLLS.push([200, {json.dumps(failed)}]); TIMERS.shift()(); await flush(); await flush();
R.rows = ELS.rows.html; R.det = ELS.details.html; R.left = TIMERS.length;""", answer=answer)
        r, row = out["R"], (lambda html: re.search(r'<tr data-id="research/alpha".*?</tr>', html, re.S).group(0))
        going = f"◌</span> Rendering: run {run['id']} is queued"
        for name in ("rowRun", "detRun"):
            self.assertIn(going, row(r[name]) if name != "detRun" else r[name], name)
        self.assertEqual(out["gets"].count("/api/research/page"), 2, "a failed render reads the board again")
        self.assertIn("read again", row(r["rows"]))
        said = f"■</span> Last render failed: {reason}"
        for name in ("rows", "det"):
            html = row(r[name]) if name != "det" else r[name]
            self.assertIn(said, html, name)
            self.assertNotIn("Rendering:", html, name)
        self.assertIn([f"Render failed · Alpha: {reason}", False], out["toasts"])
        self.assertEqual(r["left"], 0, "a settled run polls no more")

    def test_a_poll_that_does_not_read_is_no_end_and_a_render_running_at_page_open_is_followed(self):
        """sd:7273: a render the page did not start, still running when it opens, is followed; a poll that fails says
        so on the row and polls again; its end reads the board again."""
        run, answer = self.render_answer([], status={"id": "render-20260906T120000Z", "state": "running", "reason": None,
                                                     "repo": "research/alpha", "out": None, "started": NOW, "finished": None})
        done = {**run, "state": "done", "finished": NOW, "mirrors": []}
        answer = answer.replace("POLLS = []", f"POLLS = [[503, {{ error: 'the state file was mid-write' }}], [200, {json.dumps(done)}]], "
                                "TIMERS = [], setTimeout = f => { TIMERS.push(f); return TIMERS.length; }", 1)
        out = self.run_page("""R.first = ELS.rows.html; TIMERS.shift()(); await flush(); R.unread = ELS.rows.html;
TIMERS.shift()(); await flush(); await flush(); R.rows = ELS.rows.html; R.left = TIMERS.length;""", answer=answer)
        r, row = out["R"], (lambda html: re.search(r'<tr data-id="research/alpha".*?</tr>', html, re.S).group(0))
        self.assertIn(f"Rendering: run {run['id']} is running</span>", row(r["first"]))
        self.assertIn("is running; its state was not read: the state file was mid-write</span>", row(r["unread"]))
        self.assertEqual(out["gets"].count(f"/api/research/deck/{run['id']}"), 2)
        self.assertEqual(out["gets"].count("/api/research/page"), 2)
        self.assertIn("read again", row(r["rows"]))
        self.assertNotIn("Rendering:", row(r["rows"]))
        self.assertIn(["Rendered · Alpha", False], out["toasts"])
        self.assertEqual(r["left"], 0)

    def test_read_again_reads_the_board_and_the_ledgers_again_and_no_experiment_link(self):
        # sd:5638: a refresh on the page reads every table behind it again. sd:15772: the experiment link is Mezmo's read.
        out = self.run_page("PAGE_LIST.select('research/beta'); await flush(); const before = OUT.gets.length;"
                            " window.PAGE_AGAIN.run(); await flush(); R.after = OUT.gets.slice(before); R.title = window.PAGE_AGAIN.title;")
        self.assertEqual(sorted(out["R"]["after"]), ["/api/research/page", "/api/research/research/beta"])
        self.assertEqual(out["R"]["title"], "Read the checkouts, the selected project's ledgers again")
        self.assertEqual([g for g in out["gets"] if "experiments" in g or "slides" in g], [])

    def test_run_files_the_research_request_and_undo_cancels_it(self):
        """sd:5887: Run files the task the line names through /api/items, as Capture does; Undo cancels it.
        sd:5958: the POST and the line name the project's checkout, so the task belongs to it, not to no repo."""
        out = self.run_page("""const was = ANSWER;
ANSWER = (p, b) => p === '/api/items' ? [201, { item: { id: 71 }, revision: 'r71' }] : /cancel-task$/.test(p) ? [200, {}] : was(p, b);
const input = ELS.shift;
input.value = 'how do vendors detect spans? repo:beta deep'; (input.listeners.input || []).forEach(f => f());
(input.listeners.input || []).forEach(f => f());
R.draft = Object.assign({}, C.get('draft:research')); R.when = cmd('research.start').when(C.get('draft:research'));
R.executes = cmd('research.start').executes; R.req = ELS.req.html;
(input.listeners.keydown || []).forEach(f => f({ key: 'Enter', preventDefault() {}, stopPropagation() {} })); await flush();
await lastToast().undo(); await flush();""")
        draft = out["R"]["draft"]
        self.assertEqual((draft["q"], draft["repo"], draft["depth"]), ("how do vendors detect spans?", "research/beta", "deep"))
        self.assertEqual(draft["cmd"], "sd task add 'Research: how do vendors detect spans?' --belongs-to ~/'repos/research/beta'"
                                       " --body 'repo=beta depth=deep skill=sd-research-repo stage=draft' --priority 3")
        # The copied line runs as it is: no bare <item>, which the shell reads as a redirect from a file named item.
        self.assertNotRegex(draft["cmd"], r"(?<![\"'])<\w")
        self.assertEqual((out["R"]["when"], out["R"]["executes"]), (True, True))
        self.assertIn('data-copy="sd task add', out["R"]["req"])
        self.assertEqual([p[:2] for p in out["posts"]],
                         [["/api/items", {"title": "Research: how do vendors detect spans?",
                                          "body": "repo=beta depth=deep skill=sd-research-repo stage=draft", "priority": 3,
                                          "repo": "~/repos/research/beta"}],
                          ["/api/items/71/cancel-task", {"reason": "withdrawn on Research right after filing", "revision": "r71"}]])
        self.assertEqual(out["toasts"][0][0], "Research filed · #71 · how do vendors detect spans?")

    def test_run_for_a_new_project_names_no_checkout(self):
        # sd:5958: a repo: that names no project has no checkout to file under, so neither the POST nor the line names one.
        out = self.run_page("""const was = ANSWER;
ANSWER = (p, b) => p === '/api/items' ? [201, { item: { id: 72 }, revision: 'r72' }] : was(p, b);
const input = ELS.shift;
input.value = 'how do vendors detect spans? repo:fresh'; (input.listeners.input || []).forEach(f => f());
(input.listeners.input || []).forEach(f => f());
R.draft = Object.assign({}, C.get('draft:research'));
(input.listeners.keydown || []).forEach(f => f({ key: 'Enter', preventDefault() {}, stopPropagation() {} })); await flush();""")
        self.assertEqual((out["R"]["draft"]["repo"], out["R"]["draft"]["path"]), ("new:fresh", ""))
        self.assertNotIn("--belongs-to", out["R"]["draft"]["cmd"])
        self.assertEqual([p[:2] for p in out["posts"]],
                         [["/api/items", {"title": "Research: how do vendors detect spans?",
                                          "body": "repo=fresh depth=standard skill=sd-research-repo stage=draft", "priority": 3}]])

    def test_start_mode_after_an_empty_filter_selects_a_shown_row_again(self):
        # Start mode cleared the filter and redrew the board but kept the selection the empty filter had cleared.
        out = self.run_page("""window.shell.reconcile = o => { const keys = visible().map(p => p.key);
  if (!keys.includes(o.current)) { if (keys.length) o.select(keys[0]); else o.clear(); } };
const input = ELS.shift; const fire = (t, e) => (input.listeners[t] || []).forEach(f => f(e));
input.value = 'zzz'; fire('input'); R.cleared = selected;
input.selectionStart = input.value.length; fire('keydown', { key: 'ArrowRight', preventDefault() {}, stopPropagation() {} }); await flush();
R.selected = selected; R.req = ELS.req.html;""")
        self.assertIsNone(out["R"]["cleared"])
        self.assertEqual(out["R"]["selected"], "research/beta")
        self.assertIn("Creates an item in beta", out["R"]["req"])

    def test_the_field_guesses_a_question_as_the_reference_did_and_in_linear_time(self):
        # The reference's guess was one regex with a nested quantifier; a run of tags after a ? backtracked exponentially.
        reference = re.compile(r"\?\s*(\S+:\S+\s*)*$|^(start|research|investigate|how|why|what|which|does|is|can)\b", re.I)
        texts = sorted({"".join(t).strip() for n in range(1, 6) for t in itertools.product("a?: x", repeat=n)}
                       | {"how do vendors detect spans? repo:beta deep", "spans? repo:beta depth:deep", "Why", "a? b:c d", "is", "isle"})
        out = self.run_page(f"""R.got = {json.dumps(texts)}.map(guess);
const t = Date.now(); R.long = guess('?' + '!:!'.repeat(18) + ' x'); R.ms = Date.now() - t;""")
        self.assertEqual(out["R"]["got"], ["start" if reference.search(t) else "filter" for t in texts])
        self.assertEqual(out["R"]["long"], "filter")
        self.assertLess(out["R"]["ms"], 500)

    def test_the_field_hint_says_what_enter_does_in_each_reading(self):
        # The hint said "Enter commits" while Start is off and Enter starts nothing.
        page = RESEARCH_HTML
        self.assertNotIn("Enter commits", page)
        out = self.run_page("""const input = ELS.shift; const fire = (t, e) => (input.listeners[t] || []).forEach(f => f(e));
input.value = 'zzz'; fire('input'); R.filter = ELS['shift-hint'].html;
input.selectionStart = input.value.length; fire('keydown', { key: 'ArrowRight', preventDefault() {}, stopPropagation() {} }); await flush();
R.start = ELS['shift-hint'].html;""")
        self.assertIn("Enter keeps the filter", out["R"]["filter"])
        self.assertIn("Enter starts nothing: Start is off", out["R"]["start"])

    def test_the_board_ranks_the_rows_and_shows_rounds_as_not_recorded_with_the_reason(self):
        out = self.run_page("R.rows = ELS.rows.html; R.tally = ELS.tally.html; R.sum = ELS.sum.html;")
        rows = out["R"]["rows"]
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', rows), ["research/beta", "group/gamma", "research/alpha"])
        self.assertEqual(rows.count("not recorded"), 3)
        self.assertIn(f'title="{screens.research_screen.ROUNDS_REASON}"', rows)
        self.assertIn("~/repos/group/gamma", rows)
        self.assertIn("1 render-stale", out["R"]["tally"])
        self.assertIn("3 projects", out["R"]["sum"])
        self.assertEqual(out["attention"][-1], {"state": "caution", "n": 1, "what": "render-stale projects"})
        self.assertEqual(out["states"][0]["kind"], "loading")
        last = out["states"][-1]
        # system sd:5659: the banner said rounds are not read on every load; the rows and the Details' Rounds line say it.
        self.assertEqual(last, {"kind": "partial", "text": "1 project with a config or page that could not be read.",
                                "source": "/api/research/page"})

    def test_a_checkout_whose_git_was_not_read_says_so_with_the_reason_in_its_row_and_details(self):
        # sd:16084: a slow checkout is listed; its branch and commit are unknown, never "?" or "not a git checkout".
        next(p for p in self.doc["projects"] if p["key"] == "research/beta")["git"] = {"error": "git took longer than 1 second"}
        out = self.run_page("R.rows = ELS.rows.html; R.det = ELS.details.html;")
        row = re.search(r'<tr data-id="research/beta".*?</tr>', out["R"]["rows"], re.S).group(0)
        self.assertIn('not read<span class="sub">git took longer than 1 second</span>', row)
        self.assertEqual(out["R"]["det"].count("not read: git took longer than 1 second"), 2)
        self.assertNotIn("not a git checkout", row + out["R"]["det"])
        self.assertEqual(len(re.findall(r'<tr data-id="', out["R"]["rows"])), 3)

    def test_a_board_read_whole_shows_no_banner(self):
        self.doc["projects"] = [p for p in self.doc["projects"] if p["key"] != "group/gamma"]
        out = self.run_page("R.det = ELS.details.html;")
        self.assertIsNone(out["states"][-1])
        self.assertIn(screens.research_screen.ROUNDS_REASON, out["R"]["det"])

    def test_the_first_row_is_selected_and_its_ledger_is_read_and_drawn(self):
        out = self.run_page("R.reader = ELS.reader.html; R.claims = ELS.claims.html; R.det = ELS.details.html; R.tally = ELS['reader-tally'].html;")
        self.assertEqual(ledger_reads(out), ["/api/research/page", "/api/research/research/beta"])
        reader = out["R"]["reader"]
        self.assertIn("SOURCES.md", reader)
        self.assertIn("Spec release — bold code", reader)
        self.assertIn('href="https://example.test/spec"', reader)
        self.assertEqual(re.findall(r'<li class="grp label">([^<]+)</li>', reader), ["Primary", "Later"])
        self.assertIn("A 1", out["R"]["tally"])
        self.assertEqual(re.findall(r'<li class="claim" data-c="(\d+)"', out["R"]["claims"]), ["0", "1"])
        self.assertIn("The spec shipped (spec).", out["R"]["claims"])
        self.assertIn('data-cites="0"', out["R"]["reader"])
        self.assertIn("Beta", out["R"]["det"])
        self.assertIn("Brief · stale · 30-brief/BRIEF.md", out["R"]["det"])

    def test_a_source_row_with_a_link_or_a_file_opens_it_in_a_new_window(self):
        # sd:11630: a URL row and a file row each carry an icon that opens the source in a new tab; a row with neither
        # carries none. A file opens through `/research/source/<key>`, which serves it from the checkout or bulk root.
        assert self.ledger is not None
        rows = self.ledger["rows"]
        self.assertEqual(rows[0]["url"], "https://example.test/spec")
        rows[1].update(url="", file="10-sources/files/note x&y.pdf")
        rows[2].update(url="", file="/bulk/beta/sources/big.pdf")
        rows.append(dict(rows[2], id="S4", title="Plain", file=""))
        out = self.run_page("R.reader = ELS.reader.html;")
        icons = re.findall(r'<a class="icon-btn" href="([^"]+)" target="_blank" rel="noopener" aria-label="Open source: ([^"]+)"',
                           out["R"]["reader"])
        self.assertEqual(icons, [("https://example.test/spec", "Spec release — bold code"),
                                 ("/research/source/research/beta?file=10-sources%2Ffiles%2Fnote%20x%26y.pdf", "Vendor note https://example.test/note"),
                                 ("/research/source/research/beta?file=%2Fbulk%2Fbeta%2Fsources%2Fbig.pdf", "Old claim")])

    def test_the_row_in_the_address_wins_and_a_missing_ledger_says_why(self):
        out = self.run_page("R.reader = ELS.reader.html; R.det = ELS.details.html;", row="'group/gamma'")
        self.assertEqual(ledger_reads(out), ["/api/research/page", "/api/research/group/gamma"])
        self.assertIn("The ledger was not read: No research checkout at this address.", out["R"]["reader"])
        self.assertIn("could not read research.conf.py: “computed data”", out["R"]["det"])

    def test_a_checkout_named_like_an_object_property_reads_its_own_ledger(self):
        # The ledger cache was a plain object: "constructor" looked cached, so its ledger was never read.
        doc = screens.research_screen.document(now=NOW, backend=lambda *_: {"root": "~/repos", "projects": [
            project("constructor", "Constructor", {"s": "ok", "txt": "1 of 1 fresh", "sub": ""})]})
        ledger = dict(self.ledger, key="constructor")
        answer = (f"(path) => path === '/api/research/page' ? [200, {json.dumps(doc)}]"
                  f" : path === '/api/research/constructor' ? [200, {json.dumps(ledger)}] : [404, {{ error: 'none' }}]")
        out = self.run_page("R.reader = ELS.reader.html; R.tally = ELS['reader-tally'].html;", answer=answer)
        self.assertEqual(ledger_reads(out), ["/api/research/page", "/api/research/constructor"])
        self.assertIn("Spec release — bold code", out["R"]["reader"])
        self.assertIn("A 1", out["R"]["tally"])

    def test_a_state_named_like_an_object_property_filters_nothing(self):
        # ?state=constructor passed the plain-object check, so the board showed no row.
        out = self.run_page("R.rows = ELS.rows.html;", search="?state=constructor")
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), ["research/beta", "group/gamma", "research/alpha"])

    def test_a_late_ledger_answer_never_draws_over_the_newer_selection(self):
        # Alpha's read is still out when beta is selected again; alpha's answer must not take the reader or the details.
        out = self.run_page("""PAGE_LIST.select('group/gamma'); PAGE_LIST.select('research/beta'); await flush();
R.reader = ELS.reader.html; R.tally = ELS['reader-tally'].html; R.det = ELS.details.html; R.selected = selected;""")
        self.assertEqual(ledger_reads(out), ["/api/research/page", "/api/research/research/beta", "/api/research/group/gamma"])
        self.assertEqual(out["R"]["selected"], "research/beta")
        self.assertIn("Spec release — bold code", out["R"]["reader"])
        self.assertNotIn("not read", out["R"]["reader"] + out["R"]["tally"])
        self.assertIn("Beta", out["R"]["det"])

    def test_a_cut_board_says_what_it_did_not_list(self):
        # Past its print bound the board lists fewer documents and projects; the page says so instead of showing a short list as whole.
        board = {"root": self.doc["root"], "projects": self.doc["projects"], "cut": 2}
        self.doc = screens.research_screen.document(now=NOW, backend=lambda *_: board)
        self.assertEqual(self.doc["cut"], 2)
        beta = next(p for p in self.doc["projects"] if p["key"] == "research/beta")
        beta["docs_total"] = 40
        out = self.run_page("R.det = ELS.details.html; R.sum = ELS.sum.html;")
        self.assertIn("40 documents in research.conf.py · 1 listed: the board passed its print bound", out["R"]["det"])
        self.assertIn("2 projects not listed", out["R"]["sum"])
        self.assertIn("2 projects not listed: the board passed its print bound", out["states"][-1]["text"])

    def test_a_source_opens_its_details_with_the_claims_that_cite_it(self):
        out = self.run_page("""const tap = i => (ELS.reader.listeners.click || []).forEach(f => f({ target: { closest: s => s === '.src' ? { dataset: { i } } : null } }));
tap('1'); R.det = ELS.details.html; tap('2'); R.unlinked = ELS.details.html;""")
        det = out["R"]["det"]
        self.assertIn("Vendor note", det)
        self.assertIn("Secondary | vendor", det)
        self.assertIn("The note agrees (note). · 30-brief/BRIEF.md:3", det)
        self.assertIn("No sentence in 20-map, 30-brief, 40-docs cites this source.", out["R"]["unlinked"])

    def reviewed(self):
        """Beta's ledger with two reviews of its Vendor note, newest first, as `adversarial.source_reviews` reads them."""
        self.ledger["reviews"] = {"https://example.test/note": [
            {"item": 91, "stem": "2026-10-18 - Adversarial review · source beta-note · 120000Z", "filed": "2026-10-18T12:00:00Z",
             "verdict": "Do the claims hold? NO. The vendor view is read as the spec."},
            {"item": 90, "stem": "2026-10-11 - Adversarial review · source beta-note · 090000Z", "filed": "2026-10-11T09:00:00Z",
             "verdict": "Do the claims hold? YES."}]}
        self.ledger["reviews_error"] = ""

    def test_a_reviewed_source_shows_its_latest_brief_and_details_list_the_older_ones(self):
        """sd:5101: the row shows the latest review's date, verdict and link; Details lists every review."""
        self.reviewed()
        out = self.run_page("""PAGE_LIST.select('research/beta'); await flush(); R.reader = ELS.reader.html;
const tap = i => (ELS.reader.listeners.click || []).forEach(f => f({ target: { closest: s => s === '.src' ? { dataset: { i } } : null } }));
tap('1'); R.det = ELS.details.html; tap('0'); R.none = ELS.details.html;""")
        self.assertIn('<p class="rev">Reviewed 2026-10-18 · Do the claims hold? NO. The vendor view is read as the spec. · '
                      '<a href="/items/91">brief sd:91</a> · 1 older in Details</p>', out["R"]["reader"])
        self.assertEqual(out["R"]["reader"].count('class="rev"'), 1)
        self.assertIn("<h3>Adversarial reviews</h3>", out["R"]["det"])
        self.assertIn('2026-10-11 · Do the claims hold? YES. · <a href="/items/90">brief sd:90</a>', out["R"]["det"])
        self.assertIn("None yet. Adversarial review files one; a re-run adds a brief and keeps the last.", out["R"]["none"])

    def test_adversarial_review_on_a_source_posts_its_checkout_and_key(self):
        self.reviewed()
        answer = (f"(path, body) => path === '/api/research/page' ? [200, {json.dumps(self.doc)}]"
                  f" : path === '/api/research/research/beta' ? [200, {json.dumps(self.ledger)}]"
                  " : path === '/api/adversarial' ? [202, { id: 's1', state: 'queued', item: null, filed: null }]"
                  " : path === '/api/adversarial/s1' ? [200, { id: 's1', state: 'done', item: null, filed: 'written', brief_item: 92 }]"
                  " : [404, { error: 'no' }]")
        # The stand-in's setTimeout runs at once, so the first poll answers settled; the queued draw is caught as it lands.
        out = self.run_page("""PAGE_LIST.select('research/beta'); await flush();
const tap = i => (ELS.reader.listeners.click || []).forEach(f => f({ target: { closest: s => s === '.src' ? { dataset: { i } } : null } }));
tap('1'); const o = C.get('source:research/beta https://example.test/note'); R.on = cmd('source.adversarial-review').when(o);
document.addEventListener('adversarial:run', e => { if (e.detail.run.state === 'queued') R.det = ELS.details.html; });
shellRun(cmd('source.adversarial-review'), o); await flush(); await flush(); R.end = ELS.details.html;""", answer=answer)
        self.assertEqual(out["R"]["on"], True)
        self.assertEqual(out["posts"], [["/api/adversarial", {"kind": "source", "target": "research/beta",
                                                              "source": "https://example.test/note"}, 64]])
        self.assertIn("Run s1 is queued", out["R"]["det"])
        # A filed review reads the ledger again, so the new brief lists beside the older ones.
        self.assertEqual(out["gets"].count("/api/research/research/beta"), 2)
        self.assertIn('<a href="/items/92">brief sd:92</a>', out["R"]["end"])

    def test_add_source_lists_what_add_writes_and_posts_pasted_urls_to_reading_by_default(self):
        # sd:5112: no project picked, so the target is research/reading; a bad line keeps Add off and says why.
        answer = (f"(path, body) => path === '/api/research/page' ? [200, {json.dumps(self.doc)}]"
                  " : path === '/api/research/intake' ? [200, { item: 77, branch: 'source-intake/20261018T210000Z',"
                  " added: [{ kind: 'url', title: 'A', key: 'https://example.test/a' }], enqueued: true }] : [404, { error: 'no' }]")
        out = self.run_page("""const urls = ELS['intake-urls'], typed = v => { urls.value = v; urls.listeners.input.forEach(f => f()); };
typed('https://example.test/a\\nnot-a-url'); R.bad = ELS['intake-list'].html; R.off = ELS['intake-add'].disabled;
R.to = ELS['intake-to'].value; R.targets = ELS['intake-to'].html;
typed('https://example.test/a'); R.on = ELS['intake-add'].disabled; R.label = ELS['intake-add'].textContent;
ELS.intake.listeners.submit.forEach(f => f({ preventDefault() {} })); await flush(); await flush();
R.said = ELS['intake-said'].html; R.left = urls.value;""", answer=answer)
        self.assertIn("not an http or https address", out["R"]["bad"])
        self.assertIn("a U row; its title is read on Add", out["R"]["bad"])
        self.assertTrue(out["R"]["off"])
        self.assertEqual(out["R"]["to"], "research/reading")
        self.assertIn('<option value="research/reading" selected>reading · no topic repo</option>', out["R"]["targets"])
        self.assertIn('<option value="research/beta">', out["R"]["targets"])
        self.assertEqual((out["R"]["on"], out["R"]["label"]), (False, "Add 1 source"))
        self.assertEqual(out["posts"], [["/api/research/intake", {"target": "research/reading",
                                                                  "urls": ["https://example.test/a"], "files": []}, 64]])
        self.assertIn('Queued: 1 row on source-intake/20261018T210000Z as <a href="/items/77">sd:77</a>.', out["R"]["said"])
        self.assertIn("once the lane merges it", out["R"]["said"])
        self.assertEqual(out["R"]["left"], "")

    def test_picking_a_project_in_the_sources_head_makes_it_the_add_source_target(self):
        """Operator 2026-11-01: the Sources picker is the viewer's choice, so To follows it, as opening a project does."""
        out = self.run_page("""PAGE_LIST.select('research/alpha'); await flush(); R.auto = ELS['intake-to'].value;
ELS['reader-pick'].value = 'research/beta'; ELS['reader-pick'].listeners.change.forEach(f => f({ target: ELS['reader-pick'] })); await flush();
R.to = ELS['intake-to'].value;""")
        self.assertEqual((out["R"]["auto"], out["R"]["to"]), ("research/reading", "research/beta"))

    def test_a_file_dropped_on_the_sources_panel_is_listed_with_where_it_goes(self):
        # sd:5112: the board's own first-row select leaves the target on reading; the viewer picks beta in the box.
        out = self.run_page("""PAGE_LIST.select('research/beta'); await flush(); R.auto = ELS['intake-to'].value;
ELS['intake-to'].value = 'research/beta'; ELS['intake-to'].listeners.change.forEach(f => f());
const files = [{ name: 'note.pdf', size: 2048 }, { name: 'scan.pdf', size: 6 * 1024 * 1024 }, { name: 'tool.exe', size: 10 }];
ELS['view-sources'].listeners.drop.forEach(f => f({ preventDefault() {}, dataTransfer: { files, getData: () => '' } }));
R.list = ELS['intake-list'].html; R.off = ELS['intake-add'].disabled; R.to = ELS['intake-to'].value;
ELS['intake-list'].listeners.click.forEach(f => f({ target: { closest: s => s === '[data-unfile]' ? { dataset: { unfile: '2' } } : null } }));
R.on = ELS['intake-add'].disabled; R.label = ELS['intake-add'].textContent;""")
        self.assertIn("note.pdf · 2 KB</span><span class=\"w\">committed in 10-sources/files", out["R"]["list"])
        self.assertIn("scan.pdf · 6.0 MB</span><span class=\"w\">over 5 MB: kept under the bulk storage root, linked", out["R"]["list"])
        self.assertIn("not added: PDF, Markdown, HTML or text only", out["R"]["list"])
        self.assertTrue(out["R"]["off"])
        self.assertEqual((out["R"]["auto"], out["R"]["to"]), ("research/reading", "research/beta"))
        self.assertEqual((out["R"]["on"], out["R"]["label"]), (False, "Add 2 sources"))

    def test_adversarial_review_on_a_source_is_off_when_its_briefs_cannot_be_read(self):
        self.ledger["reviews"], self.ledger["reviews_error"] = None, "~/repos/research/beta is not a registered repository"
        out = self.run_page("""PAGE_LIST.select('research/beta'); await flush();
const tap = i => (ELS.reader.listeners.click || []).forEach(f => f({ target: { closest: s => s === '.src' ? { dataset: { i } } : null } }));
tap('1'); R.why = cmd('source.adversarial-review').when(C.get('source:research/beta https://example.test/note')); R.det = ELS.details.html;""")
        self.assertEqual(out["R"]["why"], "briefs not read: ~/repos/research/beta is not a registered repository")
        self.assertIn("Not known: the reviews were not read (~/repos/research/beta is not a registered repository).", out["R"]["det"])

    def test_a_claim_lights_its_sources_and_a_source_count_lights_its_claims(self):
        # sd:5064: the claim map showed "no claim reader" for every project; the ledger carried no cited mark.
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repo = claimed(root, "research/beta")
        (repo / "40-docs").mkdir()
        (repo / "40-docs" / "linked.md").symlink_to(repo / "20-map" / "MAP.md")
        self.ledger = screens.research_screen.sources("research/beta", now=NOW, backend=lambda *_: screens.research_screen.registry(repo))
        out = self.run_page("""R.claims = ELS.claims.html; R.for = ELS['claims-for'].textContent;
const claimTap = c => (ELS.claims.listeners.click || []).forEach(f => f({ target: { closest: s => s === '.claim[data-c]' ? { dataset: { c } } : s === 'button' ? {} : null } }));
claimTap('5'); R.lit = ELS.reader.html; R.det = ELS.details.html;
(ELS.reader.listeners.click || []).forEach(f => f({ target: { closest: s => s === '.src' ? { dataset: { i: '5' } } : null } })); R.unkeyed = ELS.details.html;
(ELS.reader.listeners.click || []).forEach(f => f({ target: { closest: s => s === '[data-cites]' ? { dataset: { cites: '1' } } : null } }));
R.litClaims = ELS.claims.html;
const pick = verdict => (ELS.claims.listeners.click || []).forEach(f => f({ target: { closest: s => s === '[data-verdict]' ? { dataset: { verdict } } : null } }));
pick('unverified'); R.filtered = ELS.claims.html; pick(''); R.all = ELS.claims.html;""")
        claims = out["R"]["claims"]
        self.assertIn("● 5 supported", claims)
        self.assertIn("▨ 3 unverified", claims)
        self.assertNotRegex(claims, r"inferred|corrected")
        self.assertIn("30-brief/BRIEF.md:7", claims)
        self.assertIn("40-docs/linked.md not read: a link, which the reader does not follow.", claims)
        self.assertIn("8 claims", out["R"]["for"])
        # Claim 5 cites the B note and the U rumour: both rows are lit, nothing else.
        lit = re.findall(r'<li class="src" data-i="(\d+)"[^>]*data-lit', out["R"]["lit"])
        self.assertEqual(lit, ["1", "3"])
        self.assertIn("Claim · supported", out["R"]["det"])
        self.assertIn("cites an A, B or M source (grades BU)", out["R"]["det"])
        self.assertIn("1 of the unverified cite only ungraded sources", claims)
        self.assertIn("No link or ID in this ledger row, so no claim can cite it.", out["R"]["unkeyed"])
        # The note's count lights the three claims that cite it.
        self.assertEqual(re.findall(r'<li class="claim" data-c="(\d+)"[^>]*data-lit', out["R"]["litClaims"]), ["1", "4", "5"])
        self.assertEqual(re.findall(r'<li class="claim" data-c="(\d+)"[^>]*hidden', out["R"]["filtered"]), ["1", "2", "4", "5", "7"])
        # The filter reads as a control: All is offered, and All clears a verdict pick.
        self.assertIn('data-verdict="" aria-pressed="true">All 8</button>', claims)
        self.assertNotIn(' hidden', out["R"]["all"].split('class="claims"')[1])

    def test_show_more_reads_the_claims_past_the_print_bound(self):
        # Operator request: "150 of 193 claims shown" had no way to see the rest. A later read skips the claims held.
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repo = claimed(root, "research/beta")
        with mock.patch.object(screens.research_screen, "CLAIMS", 3):
            self.ledger = screens.research_screen.sources("research/beta", now=NOW, backend=lambda *_: screens.research_screen.registry(repo))
            later = screens.research_screen.sources("research/beta", now=NOW, start=3,
                                            backend=lambda *_, start=0: screens.research_screen.registry(repo, start=start))
        self.assertEqual((len(self.ledger["claims"]["rows"]), later["claims"]["from"], later["rows"]), (3, 3, []))
        self.assertEqual(later["claims"]["rows"], screens.research_screen.registry(repo)["claims"][3:6])
        answer = (f"(path) => path === '/api/research/page' ? [200, {json.dumps(self.doc)}]"
                  f" : path === '/api/research/research/beta?from=3' ? [200, {json.dumps(later)}]"
                  f" : path === '/api/research/research/beta' ? [200, {json.dumps(self.ledger)}] : [404, {{ error: 'No such' }}]")
        out = self.run_page("""PAGE_LIST.select('research/beta'); await flush(); R.before = ELS.claims.html;
(ELS.claims.listeners.click || []).forEach(f => f({ target: { closest: s => s === '[data-more-claims]' ? {} : null } })); await flush();
R.after = ELS.claims.html;""", answer=answer)
        self.assertIn("3 of 8 claims shown.", out["R"]["before"])
        self.assertIn("data-more-claims>Show more</button>", out["R"]["before"])
        self.assertIn("6 of 8 claims shown.", out["R"]["after"])
        self.assertEqual(len(re.findall(r'<li class="claim"', out["R"]["after"])), 6)

    #: What the evidence map's tests drive: a pick in a View dropdown, and an event on a drawn source.
    MAP = """const show = (id, value) => ELS[id].listeners.change[0]({ target: { value } });
const lit = () => { const made = [['0'], ['1'], ['0 1']].map(([src]) => ({ dataset: { src }, on: null, toggleAttribute(_, v) { this.on = v; } }));
  const svg = { on: null, toggleAttribute(_, v) { this.on = v; }, querySelectorAll: () => made };
  return { svg, made, g: { dataset: { k: '1', i: '1' }, closest: s => s === 'svg' ? svg : s === '.esrc[data-i]' ? made.g : null } }; };
const on = (el, type, g, more) => (el.listeners[type] || []).forEach(f => f({ target: { closest: s => s === '.esrc[data-i]' ? g : null }, ...more }));
"""

    def mapped(self, rows=None, claims=None):
        """The claimed fixture's ledger, or a synthetic one of `rows` sources and `claims` claims, 216 citations at most."""
        repo = claimed(Path(self.enterContext(tempfile.TemporaryDirectory())), "research/beta")
        self.ledger = screens.research_screen.sources("research/beta", now=NOW, backend=lambda *_: screens.research_screen.registry(repo))
        if rows:
            cites = [[f"k{(i * i) % (rows - 9)}", *([f"k{i % 7}"] if i % 2 and i % 7 != (i * i) % (rows - 9) else [])] for i in range(claims)]
            count = {f"k{i}": sum(f"k{i}" in keys for keys in cites) for i in range(rows)}
            self.ledger["rows"] = [{"f": "SOURCES.md", "sec": "", "id": "ABCUM"[i % 5] if i % 3 else f"S{i}", "title": f"Source <{i}>", "url": "",
                                    "c3": "", "c4": "", "h": ["", "", "", ""], "key": f"k{i}", "cited": count[f"k{i}"]} for i in range(rows)]
            self.ledger["total"] = rows
            self.ledger["claims"].update(total=claims, rows=[{"doc": f"20-map/{i // 30}.md", "line": i, "text": f"Claim {i}", "keys": keys,
                                                              "s": "unverified" if i % 3 else "supported", "grades": ""} for i, keys in enumerate(cites)])

    def test_the_view_dropdown_in_both_heads_is_one_choice_and_the_address_keeps_it(self):
        # sd:16088: List or Evidence map, in the heads of Sources and Claim map; List is the default and writes nothing.
        for name in ("reader", "claims"):
            self.assertRegex(RESEARCH_HTML, rf'(?s)<label class="label" for="{name}-show">View</label>\s*<select class="fsel" id="{name}-show">'
                                            r'<option value="list">List</option><option value="map">Evidence map</option></select>')
        self.mapped()
        out = self.run_page(self.MAP + """R.first = [ELS['reader-show'].value, ELS['claims-show'].value, ELS.reader.html.includes('<svg class="evmap"'), OUT.urls.join('|')];
show('reader-show', 'map'); R.map = [ELS['reader-show'].value, ELS['claims-show'].value]; R.maps = [ELS.reader.html, ELS.claims.html]; R.url = OUT.urls[OUT.urls.length - 1].toString();
show('claims-show', 'list'); R.list = [ELS['reader-show'].value, ELS.reader.html.includes('class="srcs"'), ELS.claims.html.includes('class="vbar"')]; R.after = OUT.urls[OUT.urls.length - 1].toString();""")
        r = out["R"]
        self.assertEqual(r["first"][:3], ["list", "list", False])
        self.assertNotIn("show=", r["first"][3])
        self.assertEqual(r["map"], ["map", "map"])
        for drawn in r["maps"]:
            self.assertIn('<svg class="evmap"', drawn)
            self.assertNotIn('class="srcs"', drawn)
        self.assertIn("show=map", r["url"])
        self.assertEqual(r["list"], ["list", True, True])
        self.assertNotIn("show=", r["after"])
        linked = self.run_page("R.map = ELS.claims.html; R.pick = ELS['claims-show'].value; R.url = OUT.urls[OUT.urls.length - 1].toString();",
                               search="?show=map&state=caution")
        self.assertIn('<svg class="evmap"', linked["R"]["map"])
        self.assertEqual(linked["R"]["pick"], "map")
        self.assertIn("state=caution", linked["R"]["url"])
        self.assertIn("show=map", linked["R"]["url"])
        self.assertIn('class="srcs"', self.run_page("R.r = ELS.reader.html;", search="?show=constructor")["R"]["r"])

    def test_the_evidence_map_draws_one_curve_per_citation_and_states_its_facts(self):
        self.mapped()
        out = self.run_page("R.map = ELS.reader.html;", search="?show=map")
        drawn, claims = out["R"]["map"], self.ledger["claims"]["rows"]
        links = [(x["s"], key) for x in claims for key in x["keys"]]
        curves = re.findall(r'<path class="ev ev-(\w+)" data-src="(\d+)" d="M0 [\d.]+C50 [\d.]+ 50 [\d.]+ 100 [\d.]+"/>', drawn)
        self.assertEqual(len(curves), len(links))
        self.assertEqual(sorted(state for state, _ in curves), sorted(state for state, _ in links))
        self.assertNotRegex(drawn, r"NaN|undefined|Infinity")
        # Most cited first; a source no claim cites is drawn hollow, last, and the grade is text, never colour alone.
        blocks = re.findall(r'<g class="esrc"( data-idle)? data-k="(\d+)" data-i="(\d+)" role="button" tabindex="0" aria-label="([^"]+)"', drawn)
        self.assertEqual([b[3] for b in blocks], ["Vendor note, grade B, cited by 3 claims", "Spec release, grade A, cited by 2 claims", "Rumour, grade U, cited by 2 claims",
                                                  "A summary, grade C, cited by 1 claim", "S9 Ungraded, no grade, cited by 1 claim", "Unlinked primary, grade A, cited by 0 claims"])
        self.assertEqual([bool(b[0]) for b in blocks], [False] * 5 + [True])
        heights = [float(h) for h in re.findall(r'<rect x="[\d.]+%" y="[\d.]+" width="[\d.]+%" height="([\d.]+)"', drawn)]
        self.assertEqual(heights, sorted(heights, reverse=True))
        self.assertGreater(heights[0], heights[-1])
        self.assertIn("20-map/MAP.md", drawn)
        for fact in ("8 of 8 claims drawn", "Top 3 sources: 78% of 9 drawn citations", "On one source alone: 7 drawn claims", "Cited by no claim: 1 source"):
            self.assertIn(f"<span>{fact}</span>", drawn)
        self.assertNotIn("data-more-claims", drawn)
        for state in ("supported", "unverified"):
            self.assertIn(f"{state}: {self.ledger['claims']['types'][state]['rule']}", drawn)

    def test_the_evidence_map_holds_sixty_sources_and_its_labels_never_overlap(self):
        self.mapped(60, 144)
        drawn = self.run_page("R.map = ELS.claims.html;", search="?show=map")["R"]["map"]
        self.assertEqual(drawn.count('<path class="ev '), sum(len(x["keys"]) for x in self.ledger["claims"]["rows"]))
        self.assertEqual(drawn.count('<g class="esrc"'), 60)
        self.assertIn("Source &lt;0&gt;", drawn)
        height = float(re.search(r'<svg class="evmap" width="100%" height="([\d.]+)"', drawn).group(1))
        for kind in (r'<rect x="[\d.]+%" y="([\d.]+)" width="[\d.]+%" height="([\d.]+)"', r'<foreignObject class="edoc" x="0" y="([\d.]+)" width="[\d.]+%" height="([\d.]+)"'):
            spans = [(float(y), float(y) + float(h)) for y, h in re.findall(kind, drawn)]
            self.assertGreater(len(spans), 4)
            self.assertTrue(all(a[1] <= b[0] for a, b in itertools.pairwise(spans)), kind)
            self.assertLessEqual(spans[-1][1], height)
        # A claim's bar never sits under a document's name.
        bars = [float(y) for y in re.findall(r'<line class="ev ev-\w+" data-src="[\d ]+" x1="0" x2="[\d.]+%" y1="([\d.]+)"', drawn)]
        self.assertEqual((len(bars), bars), (144, sorted(bars)))
        self.assertFalse([y for y in bars for a, b in [(float(y0), float(y0) + float(h)) for y0, h in re.findall(kind, drawn)] if a <= y <= b])

    def test_a_source_of_the_map_lights_its_claims_and_a_press_opens_its_details(self):
        self.mapped()
        out = self.run_page(self.MAP + """const seen = x => [x.svg.on, ...x.made.map(m => m.on)];
for (const [name, el] of [['reader', ELS.reader], ['claims', ELS.claims]]) {
  const x = lit(); x.made.g = x.g; R[name] = {};
  on(el, 'pointerover', x.g); R[name].hover = seen(x); on(el, 'pointerout', x.g); R[name].out = seen(x);
  on(el, 'focusin', x.g); R[name].focus = seen(x);
  document.activeElement = x.g; on(el, 'pointerout', x.g); R[name].held = seen(x); document.activeElement = null; on(el, 'focusout', x.g); R[name].blur = seen(x);
  curSource = null; on(el, 'click', x.g); R[name].click = [curSource, ELS.details.html.includes('<h2>Vendor note</h2>')];
  for (const key of ['Enter', ' ', 'x']) { let kept = true; curSource = null; on(el, 'keydown', x.g, { key, preventDefault: () => { kept = false; } }); R[name][key] = [curSource, kept]; }
}""", search="?show=map")
        for name in ("reader", "claims"):
            r = out["R"][name]
            for state in ("hover", "focus", "held"):
                self.assertEqual(r[state], [True, False, True, True], (name, state))
            for state in ("out", "blur"):
                self.assertEqual(r[state], [False, False, False, False], (name, state))
            self.assertEqual((r["click"], r["Enter"], r[" "], r["x"]), ([1, True], [1, False], [1, False], [None, True]))

    def test_the_map_of_a_project_with_no_claims_says_so_and_draws_nothing(self):
        self.mapped()
        self.ledger["claims"].update(rows=[], total=0, tally={"supported": 0, "unverified": 0, "ungraded": 0})
        body = "R.r = ELS.reader.html; R.c = ELS.claims.html;"
        out = self.run_page(body, search="?show=map")
        for pane in ("r", "c"):
            self.assertIn("No claims: no sentence in 20-map, 30-brief, 40-docs", out["R"][pane])
            self.assertNotIn("<svg class=\"evmap\"", out["R"][pane])
        self.ledger["claims"] = None
        out = self.run_page(body, search="?show=map")
        for pane in ("r", "c"):
            self.assertIn("Claims not read for Beta: the reader sent no claim map.", out["R"][pane])

    def test_a_cut_reading_says_what_the_map_draws_and_shows_more_from_either_view(self):
        # A claim may cite a row past the ledger's cut: its curve still ends at a block, which opens nothing.
        self.mapped()
        full = self.ledger["claims"]["rows"]
        self.ledger["claims"]["rows"], self.ledger["rows"], self.ledger["total"] = full[:6], self.ledger["rows"][:3], 6
        later = {**self.ledger, "rows": [], "claims": {**self.ledger["claims"], "rows": full[6:]}}
        answer = (f"(path) => path === '/api/research/page' ? [200, {json.dumps(self.doc)}]"
                  f" : path === '/api/research/research/beta?from=6' ? [200, {json.dumps(later)}]"
                  f" : path === '/api/research/research/beta' ? [200, {json.dumps(self.ledger)}] : [404, {{ error: 'No such' }}]")
        out = self.run_page("""R.before = ELS.reader.html;
ELS.reader.listeners.click.forEach(f => f({ target: { closest: s => s === '[data-more-claims]' ? {} : null } })); await flush(); R.after = ELS.reader.html;""",
                            answer=answer, search="?show=map")
        before, after = out["R"]["before"], out["R"]["after"]
        self.assertIn("<span>6 of 8 claims drawn</span>", before)
        self.assertIn("data-more-claims>Show more</button>", before)
        self.assertIn("in the 3 of 6 rows shown", before)
        self.assertEqual(before.count('<path class="ev '), sum(len(x["keys"]) for x in full[:6]))
        self.assertRegex(before, r'<g class="esrc" data-past data-k="3">')
        self.assertIn("past the rows shown", before)
        self.assertIn("<span>8 of 8 claims drawn</span>", after)
        self.assertEqual(after.count('<path class="ev '), sum(len(x["keys"]) for x in full))
        self.assertNotIn("data-more-claims", after)

    def test_the_page_has_three_views_and_the_selected_project_carries_across_them(self):
        # sd:5064 operator request: Projects | Sources | Claim map tabs, through the shell's view switch.
        page = RESEARCH_HTML
        self.assertEqual(re.findall(r'<section id="view-([a-z]+)"', page), ["projects", "sources", "claims"])
        out = self.run_page("""R.declared = window.PAGE_VIEWS.map(v => [v.id, v.label]);
R.start = OUT.views.slice(); PAGE_LIST.select('research/alpha'); PAGE_LIST.select('research/beta'); await flush();
R.selecting = OUT.views.slice(); R.counts = Object.assign({}, OUT.counts); R.for = [ELS['reader-for'].textContent, ELS['claims-for'].textContent];
(ELS.claims.listeners.click || []).forEach(f => f({ target: { closest: s => s === '.claim[data-c]' ? { dataset: { c: '1' } } : s === 'button' ? {} : null } }));
R.afterClaim = OUT.views.slice(); R.lit = ELS.reader.html;
(ELS.reader.listeners.click || []).forEach(f => f({ target: { closest: s => s === '[data-cites]' ? { dataset: { cites: '0' } } : null } }));
R.afterSource = OUT.views.slice(); R.litClaims = ELS.claims.html;""")
        r = out["R"]
        # sd:15772: Experiments is a view of the Mezmo page.
        self.assertEqual(r["declared"], [["projects", "Projects"], ["sources", "Sources"], ["claims", "Claim map"]])
        # Selecting a project stays on Projects; the panels name it.
        self.assertEqual((r["start"], r["selecting"]), ([], []))
        self.assertEqual(r["for"], ["", "· 2 claims"])  # the project is named by each head's picker (sd:5747)
        self.assertEqual(r["counts"], {"sources": 3, "claims": 2})
        self.assertEqual(r["afterClaim"], ["sources"])
        self.assertEqual(re.findall(r'<li class="src" data-i="(\d+)"[^>]*data-lit', r["lit"]), ["1"])
        self.assertEqual(r["afterSource"], ["sources", "claims"])
        self.assertEqual(re.findall(r'<li class="claim" data-c="(\d+)"[^>]*data-lit', r["litClaims"]), ["0"])

    def test_the_area_pick_narrows_the_board_and_both_project_pickers_and_counts_each_area(self):
        """sd:15772: the page takes the rail's Area pick (`PAGE_AREAS`). The board and the Sources and Claim map pickers
        list the projects `shell.view.inArea` keeps; each area's count goes beside its name, whatever the pick; and a
        pick made later redraws all three and moves the selection off a row it hid."""
        for row, area in zip(self.doc["projects"], ("acme", "personal", "acme")):
            row["area"] = area
        self.assertEqual([p["key"] for p in self.doc["projects"]], ["research/alpha", "research/beta", "group/gamma"])
        ids, options = r'<tr data-id="([^"]+)"', r'<option value="([^"]*)"'
        out = self.run_page("""window.shell.reconcile = o => { const keys = visible().map(p => p.key);
  if (!keys.includes(o.current)) { if (keys.length) o.select(keys[0]); else o.clear(); } };
window.SHELL_AREAS = [{ id: 'personal', label: 'Personal' }, { id: 'acme', label: 'Acme' }];
R.page = window.PAGE_AREAS; R.all = ELS.rows.html; R.allPick = ELS['reader-pick'].html; R.counts = OUT.areaCounts.projects; R.before = selected;
shell.view.areaSet('acme'); await flush();
R.rows = ELS.rows.html; R.reader = ELS['reader-pick'].html; R.claims = ELS['claims-pick'].html; R.after = selected;
R.again = OUT.areaCounts.projects; R.picked = OUT.picked;""")
        r = out["R"]
        self.assertIs(r["page"], True)
        self.assertEqual(re.findall(ids, r["all"]), ["research/beta", "group/gamma", "research/alpha"])
        self.assertEqual(re.findall(options, r["allPick"]), ["research/alpha", "research/beta", "group/gamma"])
        self.assertEqual(r["counts"], {"all": 3, "acme": 2, "personal": 1})
        self.assertEqual(r["picked"], ["acme"])
        self.assertEqual(re.findall(ids, r["rows"]), ["group/gamma", "research/alpha"])
        for name in ("reader", "claims"):
            self.assertEqual(re.findall(options, r[name]), ["research/alpha", "group/gamma"], name)
        self.assertEqual((r["before"], r["after"]), ("research/beta", "group/gamma"))
        self.assertEqual(r["again"], {"all": 3, "acme": 2, "personal": 1}, "the counts are of every project, not of the pick")
        # The pick the page kept opens the board on it.
        out = self.run_page("R.rows = ELS.rows.html;", row="null; var KEPT_AREA = 'personal'")
        self.assertEqual(re.findall(ids, out["R"]["rows"]), ["research/beta"])

    def test_a_project_with_a_status_brief_links_its_experiment_on_mezmo(self):
        """sd:15772: the experiment, its deck and its Slides import are the Mezmo page's; Details link that row there,
        and draw no Deck or Experiment section of their own."""
        doc = self.experiment_board()
        answer = f"(path) => path === '/api/research/page' ? [200, {doc}] : [404, {{ error: 'none' }}]"
        out = self.run_page("select('research/alpha', false); R.det = ELS.details.html; select('group/gamma', false); R.none = ELS.details.html;",
                            answer=answer)
        self.assertIn('<p class="why"><a href="/mezmo?row=research%2Falpha#view=experiments">Its experiment, deck and Slides</a> are on Mezmo.</p>',
                      out["R"]["det"])
        self.assertNotIn("/mezmo", out["R"]["none"])
        # sd:15919: the Mezmo page lists the checkouts of `mezmo` alone, so a link for any other one, or for one whose
        # area was not read, opened another experiment or none.
        for area in ("personal", None):
            with self.subTest(area=area):
                self.doc["projects"][0]["area"] = area
                answer = f"(path) => path === '/api/research/page' ? [200, {json.dumps(self.doc)}] : [404, {{ error: 'none' }}]"
                other = self.run_page("select('research/alpha', false); R.det = ELS.details.html;", answer=answer)["R"]["det"]
                self.assertIn("<h2>Alpha</h2>", other)
                self.assertNotIn("/mezmo", other)
        for gone in ("<h3>Deck</h3>", "<h3>Experiment</h3>"):
            self.assertNotIn(gone, out["R"]["det"])
        for gone in ("view-experiments", "xp-rows", "refresh-exp", "draft-exp"):
            self.assertNotIn(f'id="{gone}"', RESEARCH_HTML)
        self.assertNotRegex(RESEARCH_JS, r"/api/research/(experiments|slides)")

    def experiment_board(self):
        """Alpha keeps a stale brief with three asks and a deck.json, beta an unread one; gamma keeps none."""
        rows = self.doc["projects"]
        rows[0]["experiment"] = {"state": "Waiting on review", "tone": "caution", "updated": "2026-08-20", "stale": True,
                                 "line": "11 pull requests are open.", "error": "", "deck": True, "deck_url": "https://example.test/deck",
                                 "links": [{"text": "Alpha: execution", "url": "https://example.test/exp/2"}], "built": "",
                                 "asks": [{"who": "Owners", "what": "Review #1"}, {"who": "Docs", "what": "Review #2"}, {"who": "QA", "what": "Run it"}],
                                 "asks_total": 3}
        rows[1]["experiment"] = {"error": "30-brief/BRIEF-status.md exceeds the bounded read size.", "deck": False, "built": ""}
        for row in rows:
            row["area"] = "mezmo"  # as `research._board` places each checkout
        return json.dumps(self.doc)

    def test_sources_and_claim_map_pick_their_project_in_their_heads(self):
        # sd:5747: both views name their project in a picker; changing it selects that project without leaving the view.
        out = self.run_page("""select('research/alpha', false); R.a = ELS['reader-pick'].html; R.c = ELS['claims-pick'].html;
ELS['reader-pick'].value = 'research/beta'; ELS['reader-pick'].listeners.change[0]({ target: ELS['reader-pick'] });
R.sel = selected; R.after = ELS['claims-pick'].html;""")
        r = out["R"]
        for html in (r["a"], r["c"]):
            self.assertIn('<option value="research/alpha" selected>Alpha</option>', html)
            self.assertNotIn("Pick a project", html)
        self.assertEqual(r["sel"], "research/beta")
        self.assertIn('<option value="research/beta" selected>Beta</option>', r["after"])

    def test_sources_and_claim_map_send_the_viewer_to_projects_when_none_is_selected(self):
        out = self.run_page("""ANSWER = () => [500, { error: 'boom' }]; await load(); await flush();
R.reader = ELS.reader.html; R.claims = ELS.claims.html; R.counts = Object.assign({}, OUT.counts);
(ELS.claims.listeners.click || []).forEach(f => f({ target: { closest: s => s === '[data-view]' ? { dataset: { view: 'projects' } } : null } }));
R.views = OUT.views.slice();""")
        for panel in ("reader", "claims"):
            self.assertIn('No project is selected. <button class="linkbtn" type="button" data-view="projects">Pick one in Projects</button>.', out["R"][panel])
        self.assertEqual(out["R"]["counts"], {"sources": None, "claims": None})
        self.assertEqual(out["R"]["views"], ["projects"])

    def test_a_dead_page_session_says_reload_not_reselect(self):
        # sd:5664: after a restart a read answered 403 and the page said "Reselect the project to retry", which reads
        # again with the same dead session. The server's refusal says to reload; the page adds nothing.
        gone = "Reload the page to read Research: its session ended, as it does after an hour or when the dashboard restarts."
        answer = (f"(path) => path === '/api/research/page' ? [200, {json.dumps(self.doc)}]"
                  f" : path === '/api/research/research/beta' ? [403, {{ error: {json.dumps(gone)} }}] : [404, {{ error: 'No such' }}]")
        out = self.run_page("PAGE_LIST.select('research/beta'); await flush(); R.reader = ELS.reader.html; R.claims = ELS.claims.html;",
                            answer=answer)
        for pane in ("reader", "claims"):
            self.assertIn("Reload the page to read Research", out["R"][pane])
            self.assertNotIn("Reselect the project", out["R"][pane])

    def test_each_claim_type_and_claim_carries_hover_text_from_the_document_and_the_ledgers_grades(self):
        # sd:5297: the legend and the claims named a type with no hover text saying what it means or how it is graded.
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repo = claimed(root, "research/beta")
        (repo / "SOURCES.md").write_text(LEGEND, encoding="utf-8")
        self.ledger = screens.research_screen.sources("research/beta", now=NOW, backend=lambda *_: screens.research_screen.registry(repo))
        # The page reads the rule from the document, so a rule worded there differently shows that wording.
        self.ledger["claims"]["types"]["supported"]["rule"] = "cites a strong source"
        out = self.run_page("R.claims = ELS.claims.html;")
        claims = out["R"]["claims"]
        supported = ("Supported: cites a strong source. A = primary source, read directly (spec, source code). "
                     "B = secondary, read directly (blog). M = measured in this repo, reproducible from a named tool.")
        unverified = ("Unverified: cites only C, U or ungraded sources. C = search-result summary only, full page not read. "
                      "U = unverified: fetch failed; lead only.")
        self.assertIn(f'<span class="sr" id="claim-type-supported">{supported}</span>', claims)
        self.assertIn(f'<span class="sr" id="claim-type-unverified">{unverified}</span>', claims)
        # The legend's help button names every grade the ledger defines, for a hover or a tap.
        self.assertIn('aria-label="Help: source grades" data-help="&lt;b&gt;Source grades.&lt;/b&gt; &lt;b&gt;A&lt;/b&gt; = primary source', claims)
        self.assertIn(f'<span title="{supported}" aria-describedby="claim-type-supported">● supported: cites a strong source</span>', claims)
        self.assertRegex(claims, r'<button type="button" class="v-unverified" data-verdict="unverified" aria-pressed="false"'
                                 r' title="Unverified: [^"]+" aria-describedby="claim-type-unverified">')
        # Each claim's mark says its type and the grades it cites; its button, which a keyboard reaches, points at the
        # type's full text.
        self.assertIn('<span class="g g-ok" title="Supported: cites a strong source. This claim cites B and U.">', claims)
        self.assertIn('<span class="g g-unknown" title="Unverified: cites only C, U or ungraded sources. This claim cites only'
                      ' ungraded sources.">', claims)
        self.assertIn('<button type="button" aria-describedby="claim-type-supported">Both readings stand (note, rumour).</button>',
                      claims)

    def test_a_ledger_without_a_grade_legend_says_so_in_the_hover_text(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ledger = screens.research_screen.sources("research/beta", now=NOW,
                                              backend=lambda *_: screens.research_screen.registry(claimed(root, "research/beta")))
        claims = self.run_page("R.claims = ELS.claims.html;")["R"]["claims"]
        self.assertIn('<span class="sr" id="claim-type-supported">Supported: cites an A, B or M source. This ledger does not'
                      ' define its grades.</span>', claims)

    def test_an_ungraded_ledger_says_why_every_claim_is_unverified(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repo = checkout(root, "research/beta")
        for name, text in (("10-sources/registry.md", IDS), ("30-brief/BRIEF.md", CITES)):
            (repo / name).parent.mkdir(exist_ok=True)
            (repo / name).write_text(text, encoding="utf-8")
        self.ledger = screens.research_screen.sources("research/beta", now=NOW, backend=lambda *_: screens.research_screen.registry(repo))
        out = self.run_page("""R.claims = ELS.claims.html;
(ELS.claims.listeners.click || []).forEach(f => f({ target: { closest: s => s === '.claim[data-c]' ? { dataset: { c: '1' } } : s === 'button' ? {} : null } }));
R.det = ELS.details.html; R.lit = ELS.reader.html;""")
        self.assertIn("▨ 5 unverified", out["R"]["claims"])
        self.assertIn("The ledger has no grades, so all 5 claims are unverified", out["R"]["claims"])
        self.assertIn("cites only ungraded sources", out["R"]["det"])
        self.assertEqual(re.findall(r'<li class="src" data-i="(\d+)"[^>]*data-lit', out["R"]["lit"]), ["2"])

    def test_a_ledger_without_a_claim_map_says_claims_were_not_read(self):
        self.ledger["claims"] = None
        out = self.run_page("R.claims = ELS.claims.html;")
        self.assertIn("Claims not read for Beta: the reader sent no claim map.", out["R"]["claims"])

    def test_a_failed_read_and_an_empty_board_each_say_so(self):
        out = self.run_page("", answer="() => [500, { error: 'boom' }]")
        self.assertEqual(out["states"][-1]["kind"], "error")
        self.assertIn("boom", out["states"][-1]["text"])
        failed = screens.research_screen.document(now=NOW, backend=lambda *_: (_ for _ in ()).throw(ValueError("over budget")))
        out = self.run_page("R.rows = ELS.rows.html;", answer=f"() => [200, {json.dumps(failed)}]")
        self.assertEqual((out["states"][-1]["kind"], out["R"]["rows"]), ("error", ""))
        self.assertIn("over budget", out["states"][-1]["text"])
        empty = screens.research_screen.document(now=NOW, backend=lambda *_: {"root": "~/repos", "projects": []})
        out = self.run_page("", answer=f"() => [200, {json.dumps(empty)}]")
        self.assertEqual((out["states"][-1]["kind"], out["states"][-1]["title"]), ("empty", "No research checkouts"))
        # sd:11306: the empty state says what makes a research project.
        self.assertIn("research.conf.py", out["states"][-1]["text"])
        self.assertEqual(ledger_reads(out), ["/api/research/page"])

    def test_the_page_reads_its_board_through_the_shared_reader(self):
        # read.js holds the generation, retirement and failure rules (sd:2491); the ledger keeps its own per-project cache.
        self.assertIn("shell.read(", RESEARCH_JS)
        self.assertNotIn("getJSON('/api/research/page')", RESEARCH_JS)
        out = self.run_page("")
        self.assertEqual(out["states"][0]["text"], "Reading the research checkouts. Rows appear when the read finishes.")

    def test_the_badge_rule_counts_render_stale_projects_and_an_unread_board_is_unknown(self):
        # sd:3446: the read's rule, which every page's rail shows; Gamma's unread config is unknown and counts nothing.
        self.assertEqual(self.doc["attention"], {"state": "caution", "n": 1, "what": "render-stale projects"})
        def broken(*_):
            raise OSError("the collector timed out")
        self.assertEqual(screens.research_screen.document(now=NOW, backend=broken)["attention"],
                         {"state": "unknown", "n": 0, "what": "research not read"})

    def test_a_project_the_next_read_drops_runs_no_command_and_loses_the_selection(self):
        out = self.run_page("""const first = ANSWER('/api/research/page')[1], A = ANSWER;
ANSWER = path => path === '/api/research/page' ? [200, { ...first, projects: first.projects.filter(p => p.key !== 'research/beta'),
  attention: { state: 'ok', n: 0, what: 'render-stale projects' } }] : A(path);
await load(); await flush();
R.type = C.get('research/beta').type; R.rows = ELS.rows.html; R.selected = selected; R.det = ELS.details.html;""")
        self.assertEqual(out["R"]["type"], "not listed")
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), ["group/gamma", "research/alpha"])
        self.assertEqual(out["R"]["selected"], "group/gamma")
        self.assertIn("Gamma", out["R"]["det"])
        self.assertEqual(out["attention"][-1], {"state": "ok", "n": 0, "what": "render-stale projects"})

    def test_an_older_read_that_answers_last_changes_nothing(self):
        out = self.run_page("""const first = ANSWER('/api/research/page')[1], A = ANSWER, held = [];
ANSWER = path => path === '/api/research/page' ? new Promise(ok => held.push(ok)) : A(path);
const older = load(), newer = load();
held[1]([200, { ...first, projects: first.projects.filter(p => p.key === 'research/alpha') }]); await newer;
held[0]([200, first]); await older; await flush();
R.rows = ELS.rows.html; R.type = C.get('research/beta').type;""")
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), ["research/alpha"])
        self.assertEqual(out["R"]["type"], "not listed")

    def test_a_failed_read_after_a_good_one_clears_the_board_the_ledger_and_the_rail(self):
        out = self.run_page("""ANSWER = () => [500, { error: 'boom' }]; await load(); await flush();
R.rows = ELS.rows.html; R.type = C.get('research/beta').type; R.reader = ELS.reader.html; R.det = ELS.details.html;""")
        self.assertEqual(re.findall(r'<tr data-id="([^"]+)"', out["R"]["rows"]), [])
        self.assertEqual(out["R"]["type"], "not listed")
        self.assertIn("No project is selected", out["R"]["reader"])
        self.assertIn("were not read", out["R"]["det"])
        self.assertEqual(out["attention"][-1]["state"], "unknown")
        self.assertEqual(out["states"][-1]["kind"], "error")
        self.assertIn("boom", out["states"][-1]["text"])

    def test_a_ledger_error_that_ends_its_sentence_gets_no_second_period(self):
        # sd:2429: 'No research checkout at this address..'
        out = self.run_page("R.reader = ELS.reader.html;", row="'group/gamma'")
        self.assertIn("No research checkout at this address. Reselect", out["R"]["reader"])
        self.assertNotIn("..", out["R"]["reader"])

    def test_the_script_adds_no_sink_no_inline_style_no_sample_data_and_no_own_list_keys(self):
        self.assertNotIn("innerHTML", RESEARCH_JS)
        self.assertNotIn("setAttribute('style'", RESEARCH_JS)
        self.assertNotRegex(RESEARCH_JS, r"style=\\?\"")
        self.assertNotIn("history.replaceState", RESEARCH_JS)
        self.assertNotRegex(RESEARCH_JS, r"e\.key !?== '[jk]'")
        self.assertIn("window.PAGE_LIST", RESEARCH_JS)
        # The design's sample checkouts and ledgers name the operator's repositories; none ships, and no path is written in.
        self.assertNotRegex(RESEARCH_JS, r"RESEARCH_SOURCES|PROJECTS = \[\s*\{|~/repos/")


class TheRegistration(unittest.TestCase):
    """The plugin's page registers the section, address and API paths the core's page had (sd:15111)."""

    #: The experiments and Slides routes are the Mezmo plugin's since sd:15772 (tests/test_mezmo.py).
    section, route, api = "Research", "/research", ("/api/research/page", "/api/research/deck", "/api/research/render", "/api/research/review",
                                                    "/api/research/deck/status", "/api/research/deck/deck-20261020T120000Z", "/api/research/example")

    def test_the_page_registers_itself(self):
        pages, _, _ = loaded()
        found = next(page for page in pages if page.routes[0] == self.route)
        self.assertEqual((found.section, found.routes[0], tuple(api_paths(found))), (self.section, self.route, self.api))


if __name__ == "__main__":
    unittest.main()
