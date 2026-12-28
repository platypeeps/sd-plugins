"""Mezmo (sd:15772), at /mezmo: the operator's day job, the area `mezmo`, of type work (sd:16133).

Overview, Tasks, Briefs and Reports are that realm's, from the core's `/api/place/mezmo/<view>`. Untracked PRs is what the
page keeps of the former Work report (sd:14727): the operator's pull requests with no ticket, which `lib/work_report.py`
reads from the shadow table. Who the operator is and where their work sits come from the plugin's config
(`sd config set mezmo.<key>`); that view names a required key that is unset.

Experiments (sd:5296, sd:5525), moved from the Research plugin: `/api/mezmo/experiments` reads the team's experiments list, the
link and the runs, its `/act` attaches, drafts and applies (`lib/experiments.py`), and `/api/mezmo/slides` imports a built deck
(`lib/slides.py`). The briefs and Build deck are the Research plugin's: experiments.js reads `/api/research/page`."""

from __future__ import annotations

from sd_dashboard.command_journal import Command, Settle, key, tail
from sd_dashboard.v2.pages import Api, Area, Page


def _read(read):
    from .lib import work_report

    return work_report.document(read.connection, now=read.now)


def _experiments(read):
    from .lib import experiments

    return experiments.document(read.connection, (read.parameters.get("project") or [""])[0])


def _experiment(payload, principal):
    from .lib import experiments

    return experiments.request(dict(payload))


def _slides(payload, principal):
    from .lib import slides

    return slides.request(dict(payload))


def _slides_status(read):
    from .lib import slides

    return slides.status()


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
            api=(Api("/api/mezmo/report", _read), Api("/api/mezmo/experiments", _experiments, query=True),
                 Api("/api/mezmo/experiments/act", write=_experiment), Api("/api/mezmo/slides", write=_slides),
                 Api("/api/mezmo/slides/status", _slides_status)),
            commands=(Command(r"/api/mezmo/slides", "Import to Slides", key("repo")),
                      # Attach links a checkout to a page in the database; list, draft and apply start a run.
                      Command(r"/api/mezmo/experiments/act", "Experiments", key("verb", "action", "project", "run"),
                              run=EXPERIMENT, runs=lambda payload: payload.get("verb") != "attach")),
            area=Area("monitor", key="", realm="mezmo", type="work"))
