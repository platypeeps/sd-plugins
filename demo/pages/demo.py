"""Demo (sd:15419): one page and one config key, to try Settings > Plugins' Install, Update and Remove on
(sd-workflow sd:15418).

The page shows `demo.greeting` (`sd config set demo.greeting <line>`) and `CHANGE`. To try an Update, edit
`CHANGE`, press Update and Restart, and the page shows the new number. It writes nothing."""

from __future__ import annotations

from sd_dashboard.v2.pages import Api, Page
from sd_db import writes

#: Edit this number to try a code change: the page shows it once the dashboard restarts.
CHANGE = 1


def _read(read):
    return {"greeting": writes.read_settings(read.connection, ["demo.greeting"]).get("demo.greeting"),
            "change": CHANGE}


def _issues(read):
    """One row on Issues' Your issues, to show the hook (pack sd:15772): a plugin adds the issues of its own tracker."""
    return [{"key": "demo:1", "tracker": "Demo", "ref": "#1", "title": "An issue the demo plugin adds", "state": "open", "reason": "filed"}]


PAGE = Page(section="Demo", routes=("/demo",), html="demo.html", item="sd:15419", api=(Api("/api/demo/page", _read),), issues=_issues)
