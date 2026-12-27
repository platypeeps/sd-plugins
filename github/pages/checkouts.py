"""Checkouts, at /github/checkouts (pack sd:15784): the worktrees, merged branches and missing checkouts of this machine,
under Machines, the page about them (pack sd:15977). This plugin feeds it; the reads and the cleanup are still the
core's (`/api/health/checkouts`, `/api/health/cleanup`); they move here with the forge work."""

from sd_dashboard.v2.pages import Area, Page

PAGE = Page(section="Checkouts", routes=("/github/checkouts",), html="checkouts.html", item="sd:15784",
            area=Area("git-compare", under="Machines"))
