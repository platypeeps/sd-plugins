"""The Mezmo plugin's page (sd:15772; the Work plugin before): its config keys and its views. Untracked PRs left it for
the No ticket filter of GitHub's Pull requests (sd:16099).

Every name here is synthetic: the repository is public. The Experiments view and the
Slides import have their own files (tests/test_mezmo_experiments.py, tests/test_mezmo_slides.py).
"""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path

from tests.test_cutover import Plugged
from tests.test_pages import ROOT

from sd_dashboard import v2  # noqa: E402
from test_v2_today import OSASCRIPT  # type: ignore[import-not-found]  # noqa: E402


class TheConfig(unittest.TestCase):
    def test_the_manifest_declares_each_key(self):
        """The core reads every key: `owners` and `exempt_repos` for GitHub's No ticket filter (`today_github`), `repos` and
        `watchers` for the area. sd:16099: the login and the Jira name went with the view that read them."""
        declared = json.loads((ROOT / "mezmo" / "sd-plugin.json").read_text(encoding="utf-8"))["config"]
        self.assertEqual(set(declared), {"owners", "exempt_repos", "repos", "watchers"})
        for key, good, bad in (("owners", "example-org, Other-Org", " ,"), ("exempt_repos", "exempt-repo, other.repo", "a b"),
                               ("repos", "~/repos/example-org/*, /srv/example", " ,"), ("watchers", "work-mail, work-slack", "Work Mail")):
            with self.subTest(key=key):
                self.assertTrue(declared[key]["description"])
                self.assertIsNotNone(re.fullmatch(declared[key]["pattern"], good))
                self.assertIsNone(re.fullmatch(declared[key]["pattern"], bad))


EXPERIMENTS_JS = (ROOT / "mezmo" / "pages" / "static" / "experiments.js").read_text(encoding="utf-8")
MEZMO_HTML = (ROOT / "mezmo" / "pages" / "mezmo.html").read_text(encoding="utf-8")


class Served(Plugged):
    """The core's own server answers the page, with the Mezmo plugin installed."""

    def test_the_page_answers_and_the_report_is_gone(self):
        self.assertEqual(self.get("/api/mezmo/report")[0], 404)
        status, _, body = self.get("/mezmo")
        self.assertEqual(status, 200)
        self.assertIn("<title>Mezmo · system</title>", body)
        # The page left its old address with the rename; an old address gets no redirect (operator ruling).
        self.assertEqual(self.get("/work/report")[0], 404)
        self.assertEqual(self.get("/api/work/report")[0], 404)

    def test_the_page_stands_for_the_mezmo_realm_of_type_work_and_the_area_goes_by_its_name(self):
        """sd:15772: the page is the realm `mezmo`'s, of type work (sd:16133). The rail lists it and not the realm's built-in place, every page
        that lists realms names the realm as the page, and each dashboard's Area pick offers it after Personal."""
        self.assertEqual(v2.SECTIONS.get("Mezmo"), "/mezmo")
        self.assertNotIn("Work report", v2.SECTIONS)
        realm = {"id": "mezmo", "label": "Day job", "place": "briefcase"}
        shell = dict(re.findall(r"^window\.(\w+) = (.*);$", v2.sections(realms=[realm]).decode(), re.M))
        self.assertEqual(json.loads(shell["SHELL_REALMS"]), [{**realm, "label": "Mezmo"}])
        areas = json.loads(shell["SHELL_AREAS"])
        self.assertEqual(areas[0], {"id": "personal", "label": "Personal", "type": "personal"})
        self.assertIn({"id": "mezmo", "label": "Mezmo", "type": "work"}, areas)


class Panels(HTMLParser):
    """The `h2` ids inside each `view-<id>` element, and those outside every view."""

    def __init__(self):
        super().__init__()
        self.headings: dict[str, list[str]] = {}
        self.outside: list[str] = []
        self.open: list[str | None] = []

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        found = dict(attrs).get("id") or ""
        self.open.append(found if found.startswith("view-") else None)
        if found.startswith("view-"):
            self.headings[found] = []
        if tag == "h2":
            view = next((name for name in reversed(self.open) if name), None)
            (self.headings[view] if view else self.outside).append(found)

    def handle_endtag(self, tag):
        if tag not in VOID and self.open:
            self.open.pop()


VOID = {"meta", "link", "br", "img", "input", "hr"}


class TheViews(unittest.TestCase):
    """sd:15772: Mezmo is the area `mezmo`'s page. Its views are the place views places.js lists from the document, the
    realm's four, with Jenkins (sd:16130) after Overview, then Experiments; the ticket, issue and pull request tables left the page (sd:16099)."""

    def test_the_views_are_the_realms_four_with_jenkins_beside_overview_then_experiments(self):
        views = re.findall(r'<(?:section|div)[^>]*\bid="view-([\w-]+)" data-place-view="([\w-]+)"[^>]*data-label="([^"]+)"', MEZMO_HTML)
        self.assertEqual(views, [("overview", "overview", "Overview"), ("jenkins", "jenkins", "Jenkins"), ("tasks", "tasks", "Tasks"), ("briefs", "briefs", "Briefs"),
                                 ("reports", "reports", "Reports"), ("experiments", "experiments", "Experiments")])
        # The realm's own views read the core's place routes for `mezmo`; Jenkins and Experiments read their own.
        self.assertEqual(re.findall(r'data-api="([^"]+)"', MEZMO_HTML), [f"/api/place/mezmo/{view}" for view in ("overview", "tasks", "briefs", "reports")])
        self.assertIn('<body data-page="Mezmo" data-scope="realm" data-scope-note="dashboard.realms" data-place="mezmo">', MEZMO_HTML)
        panels = Panels()
        panels.feed(MEZMO_HTML)
        self.assertEqual(panels.headings, {"view-overview": ["overview-h"], "view-jenkins": ["jenkins-h"], "view-tasks": ["tasks-h"], "view-briefs": ["briefs-h"],
                                           "view-reports": ["reports-h"], "view-experiments": ["xp-h"]})
        self.assertEqual(panels.outside, [], "every section sits in a view")
        # places.js lists the views from the document, so the script declares none of its own.
        self.assertNotIn("PAGE_VIEWS", EXPERIMENTS_JS)

    def test_the_subhead_names_the_views_the_page_draws(self):
        """Second reviewer: the subhead still named tickets, a table that left the page, and not Experiments."""
        subhead = re.search(r'<p id="subhead">(.*?)</p>', MEZMO_HTML)[1]
        labels = re.findall(r'data-place-view="[\w-]+"[^>]*data-label="([^"]+)"', MEZMO_HTML)
        self.assertEqual(len(labels), 6)
        self.assertEqual([label for label in labels if label.lower() not in subhead.lower()], [])
        self.assertNotIn("tickets", subhead)

    def test_the_ticket_issue_and_pull_request_tables_left_the_page(self):
        """Tickets is the core's page (the former Issues); GitHub's Pull requests filters the ones with no ticket."""
        for gone in ('id="view-tickets"', 'id="tickets"', 'id="issues"', "tickets-h", "issues-h", "untracked", 'id="missing"', "mezmo.js"):
            self.assertNotIn(gone, MEZMO_HTML)

    def test_read_again_reads_the_shown_place_view_and_the_experiments(self):
        (line,) = re.findall(r"^window\.PAGE_AGAIN = .*$", EXPERIMENTS_JS, re.M)
        script = ("var window = globalThis, AGAIN = []; window.places = { again: () => AGAIN.push('places') };"
                  " const load = () => AGAIN.push('experiments');\n" + line + "\nwindow.PAGE_AGAIN.run();"
                  " JSON.stringify([window.PAGE_AGAIN.title, AGAIN]);")
        result = subprocess.run([OSASCRIPT, "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ["Read the shown view again", ["places", "experiments"]])


if __name__ == "__main__":
    unittest.main()
