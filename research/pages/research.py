"""Research (sd:2122): the board, and one checkout's source registry, from collect_research in a child. The classic
Resources table stays as Operations' Resources view (pack sd:7266): it also holds Toolbox, Vault and Queues, which have
no page yet. A project's experiment in the work Notion (sd:5296) is `/api/research/experiments`: GET reads the link, the list and the runs; POST
`/api/research/experiments/act` attaches, drafts and applies (`research_experiments`). Build deck (pack sd:5525) posts
`/api/research/deck` and reads `/api/research/deck/status` (the last run) and `/api/research/deck/<id>` (`research_deck`);
the built deck downloads from `/research/deck/<key>` (`server`). Import to Slides posts `/api/research/slides` and reads
`/api/research/slides/status` (`research_slides`). Each is listed before the checkout pattern, which would
match it.

The research plugin's page since sd:15111, moved from the core dashboard. Its screens are `lib/`; the engine they run
(`sd_research_*`, `sd-research-kit`) is the plugin's `lib/` and `bin/`; the core's shared code imports as
`sd_dashboard`. The journal reads a deck or experiment run with the plugin's own readers (`DECK`, `EXPERIMENT`).
The board moved from `/api/research` to `/api/research/page`, as a plugin's reads sit under `/api/research/`; only
research.js reads it. Listed before the checkout pattern, it answers for a checkout keyed `page` too."""

from __future__ import annotations

from sd_dashboard.command_journal import UNKNOWN, Command, Settle, _key, _tail
from sd_dashboard.source_intake import STAGE_BYTES, SUFFIXES
from sd_dashboard.v2.pages import Api, Page, Upload


def _board(read):
    from .lib import research_screen

    return research_screen.document(now=read.now)


def _experiments(read):
    from .lib import research_experiments

    return research_experiments.document(read.connection, (read.parameters.get("project") or [""])[0])


def _experiment(payload, principal):
    from .lib import research_experiments

    return research_experiments.request(dict(payload))


def _deck(payload, principal):
    from .lib import research_deck

    return research_deck.request(dict(payload))


def _render(payload, principal):
    from .lib import research_deck

    return research_deck.request(dict(payload), verb="render")


def _review(payload, principal):
    from .lib import research_deck

    return research_deck.request(dict(payload), verb="review")


def _deck_last(read):
    from .lib import research_deck

    return research_deck.latest()


def _deck_run(read):
    from .lib import research_deck

    return research_deck.status(read.path.rsplit("/", 1)[1])


def _slides(payload, principal):
    from .lib import research_slides

    return research_slides.request(dict(payload))


def _slides_status(read):
    from .lib import research_slides

    return research_slides.status()


def _sources(read):
    from .lib import research_screen

    start = (read.parameters.get("from") or ["0"])[0]
    if not start.isdigit():
        return 400, {"error": "from is a count of claims to skip."}
    found = research_screen.sources(read.path[len("/api/research/"):], now=read.now, connection=read.connection, start=int(start))
    if found is None:
        return 404, {"error": "No research checkout at this address."}
    return found


def _deck_look(handle):
    """A deck, render or review run, read by its id from this plugin's `research_deck` (the core's `_by_id` shape)."""
    from .lib import research_deck

    status, document = research_deck.status(handle["id"])
    if status == 404:
        return UNKNOWN, f"run {handle['id']}: its state file is gone, so how it ended is not known"
    if status != 200:
        raise OSError(document.get("error") or f"run {handle['id']} read {status}")
    if document["state"] in ("queued", "running"):
        return None
    log = _tail(research_deck.state_dir() / "runs" / f"{handle['id']}.log")
    reason = f": {document.get('reason')}" if document.get("reason") else ""
    return (0 if document["state"] == "done" else 1), f"run {handle['id']} {document['state']}{reason}\n{log}"


def _experiment_look(handle):
    from sd_dashboard import sweep

    from .lib import research_experiments

    state = research_experiments.state_dir()
    run = research_experiments._run(state / "runs" / handle["run"], sweep._held(state) or "")
    if run["state"] in ("queued", "running"):
        return None
    reason = f": {run['reason']}" if run.get("reason") else ""
    return (0 if run["state"] == "done" else 1), f"run {handle['run']} {run['state']}{reason}\n{_tail(run['log'])}"


#: The journal's readers for this page's detached runs (sd:13737): each names its run by what the 202 answered.
DECK = Settle(lambda answer, record: {"id": answer["id"]} if isinstance(answer.get("id"), str) else None, _deck_look)
EXPERIMENT = Settle(lambda answer, record: {"run": answer["run"]} if isinstance(answer.get("run"), str) else None,
                    _experiment_look)


PAGE = Page(
    section="Research",
    routes=("/research",),
    html="research.html",
    item="sd:2122",
    api=(Api("/api/research/page", _board), Api("/api/research/experiments", _experiments, query=True),
         Api("/api/research/experiments/act", write=_experiment), Api("/api/research/deck", write=_deck), Api("/api/research/render", write=_render), Api("/api/research/review", write=_review),
         Api("/api/research/deck/status", _deck_last), Api("/api/research/slides", write=_slides),
         Api("/api/research/slides/status", _slides_status),
         Api(pattern=r"/api/research/deck/(deck|render|review)-[0-9TZ]+", example="/api/research/deck/deck-20261020T120000Z", read=_deck_run),
         Api(pattern=r"/api/research/.*", example="/api/research/example", read=_sources, query=True)),
    count="/api/research/page",
    # What the core does for the page beyond its routes (pack sd:13737): the journal and the upload staging.
    commands=(Command(r"/api/research/deck", "Build deck", _key("repo"), run=DECK),
              Command(r"/api/research/render", "Render", _key("repo"), run=DECK),
              Command(r"/api/research/review", "Review", _key("repo"), run=DECK),
              Command(r"/api/research/slides", "Import to Slides", _key("repo")),
              # Attach links a checkout to a page in the database; list, draft and apply start a run.
              Command(r"/api/research/experiments/act", "Experiments", _key("verb", "action", "project", "run"),
                      run=EXPERIMENT, runs=lambda payload: payload.get("verb") != "attach")),
    uploads=(Upload("/api/research/intake/file", SUFFIXES, STAGE_BYTES),),
)
