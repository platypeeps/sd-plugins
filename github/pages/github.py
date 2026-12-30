"""GitHub, at /github (pack sd:15772): the GitHub dashboard as a plugin: its page, its rail entry and its settings view.

Stage 1 (operator 2026-12-24): the reads and writes the page shows are still the core's routes
(`sd_dashboard.v2.github_routes`, hosted by Settings). They move here with the forge work, when the core talks to one
forge interface and GitHub is its first provider. The rail badge is the contributions that want the operator."""

from sd_dashboard.v2 import github_routes
from sd_dashboard.v2.pages import Api, Area, Page

PAGE = Page(section="GitHub", routes=("/github",), html="github.html", item="sd:15772",
            api=(Api("/api/github/attention", github_routes.read_contributions),), count="/api/github/attention", live=True,
            area=Area("git-branch", key="b", group="Work"))
