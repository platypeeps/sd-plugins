"""Checkouts, at /github/checkouts (pack sd:15784): the worktrees, merged branches and missing checkouts of this machine,
Health's Checkouts view until the operator moved it under GitHub (2026-12-24). The reads and the cleanup are still the
core's (`/api/health/checkouts`, `/api/health/cleanup`); they move here with the forge work."""

from sd_dashboard.v2.pages import Area, Page

PAGE = Page(section="Checkouts", routes=("/github/checkouts",), html="checkouts.html", item="sd:15784",
            area=Area("git-compare", under="GitHub"))
