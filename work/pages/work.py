"""Work report (sd:14727): the operator's Mezmo work, from the workflow database's shadow table, at /work/report.

Open Jira tickets with their pull requests, GitHub issues and pull requests with no ticket; `lib/work_report.py`
reads them. Who the operator is and where their work sits come from the plugin's config (`sd config set work.<key>`);
the page names a required key that is unset. The page writes nothing and calls no tracker."""

from __future__ import annotations

from sd_dashboard.v2.pages import Api, Page


def _read(read):
    from .lib import work_report

    return work_report.document(read.connection, now=read.now)


PAGE = Page(section="Work report", routes=("/work/report",), html="work.html", item="sd:14727",
            api=(Api("/api/work/report", _read),))
