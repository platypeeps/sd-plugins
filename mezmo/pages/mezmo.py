"""Mezmo (sd:15772), at /mezmo: the operator's day job, the area `mezmo`, of type work (sd:16133).

Overview is that realm's, from the core's `/api/place/mezmo/overview`; its links open the core pages with the area picked. The
operator's pull requests with no ticket are GitHub's: its No ticket filter reads this plugin's `owners` and
`exempt_repos` (sd:16099).

Experiments (sd:5296, sd:5525), moved from the Research plugin: `/api/mezmo/experiments` reads the team's experiments list, the
link and the runs, its `/act` attaches, drafts and applies (`lib/experiments.py`), and `/api/mezmo/slides` imports a built deck
(`lib/slides.py`). The briefs and Build deck are the Research plugin's: experiments.js reads `/api/research/page`.

Jenkins (sd:16130): `/api/mezmo/jenkins` reads the rows `bin/sd-mezmo jenkins` wrote (`lib/jenkins.py`), and never Jenkins itself.

Readiness (sd:16524): `/api/mezmo/readiness` reads the row `bin/sd-mezmo readiness` wrote (`lib/readiness.py`), and never GitHub."""

from __future__ import annotations

from sd_dashboard.command_journal import Command, Settle, key, tail
from sd_dashboard.v2.pages import Api, Area, Page

from .lib import slides  # at load, so a copy without the shared helper is skipped and named, as HOA's is


def _experiments(read):
    from .lib import experiments

    return experiments.document(read.connection, (read.parameters.get("project") or [""])[0])


def _experiment(payload, principal):
    from .lib import experiments

    return experiments.request(dict(payload))


def _slides(payload, principal):
    return slides.request(dict(payload))


def _slides_status(read):
    return slides.status()


def _jenkins(read):
    from sd_db import writes

    from .lib import jenkins

    return jenkins.document(read.connection, writes.now())


def _readiness(read):
    from sd_db import writes

    from .lib import readiness

    return readiness.document(read.connection, writes.now())


def _experiment_look(handle):
    from sd_dashboard import sweep

    from .lib import experiments

    state = experiments.state_dir()
    run = experiments._run(state / "runs" / handle["run"], sweep.lock_held(state) or "")
    if run["state"] in ("queued", "running"):
        return None
    reason = f": {run['reason']}" if run.get("reason") else ""
    return (0 if run["state"] == "done" else 1), f"run {handle['run']} {run['state']}{reason}\n{tail(run['log'])}"


#: The journal's reader for an experiments run (sd:13737): it names its run by what the 202 answered.
EXPERIMENT = Settle(lambda answer, record: {"run": answer["run"]} if isinstance(answer.get("run"), str) else None,
                    _experiment_look)


PAGE = Page(section="Mezmo", routes=("/mezmo",), html="mezmo.html", item="sd:15772",
            api=(Api("/api/mezmo/experiments", _experiments, query=True), Api("/api/mezmo/experiments/act", write=_experiment),
                 Api("/api/mezmo/slides", write=_slides), Api("/api/mezmo/slides/status", _slides_status),
                 Api("/api/mezmo/jenkins", _jenkins), Api("/api/mezmo/readiness", _readiness)),
            commands=(Command(r"/api/mezmo/slides", "Import to Slides", key("repo")),
                      # Attach links a checkout to a page in the database; list, draft and apply start a run.
                      Command(r"/api/mezmo/experiments/act", "Experiments", key("verb", "action", "project", "run"),
                              run=EXPERIMENT, runs=lambda payload: payload.get("verb") != "attach")),
            area=Area("monitor", key="", realm="mezmo", type="work"))
