"""Repos, at /github/repos (pack sd:15784): every registered repo and its settings, Management's Repos view until the
operator moved it under GitHub (2026-12-24). The reads and writes are still the core's (`/api/management`,
`/api/repos/...`); they move here with the forge work."""

from sd_dashboard.v2.pages import Area, Page

PAGE = Page(section="Repos", routes=("/github/repos",), html="repos.html", item="sd:15784",
            area=Area("folder-code", under="GitHub"))
