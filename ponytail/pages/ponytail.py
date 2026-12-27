"""Ponytail (sd:15772), at /ponytail: the board the Ponytail coding plugin writes, listed under Today (pack sd:15977).

The page reads nothing of its own: the core serves the board as a pinned document of the root `ponytail` in the
dashboard's documents.conf, sandboxed (sd:14637), and Today leaves a pin of that root to this page."""

from __future__ import annotations

from sd_dashboard.v2.pages import Area, Page

PAGE = Page(section="Ponytail Board", routes=("/ponytail",), html="ponytail.html", item="sd:15772", area=Area("list-checks", under="Today"))
