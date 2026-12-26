"""Research (sd:2122): the board, and one checkout's source registry, from collect_research in a child. The classic
Resources table stays as Operations' Resources view (pack sd:7266): it also holds Toolbox, Vault and Queues, which have
no page yet. Render, Review and Build deck (pack sd:5525) post `/api/research/<verb>` and read `/api/research/deck/status`
(the last run) and `/api/research/deck/<id>` (`research_deck`); the built deck downloads from `/research/deck/<key>`
(`server`). Each is listed before the checkout pattern, which would match it. The team's experiments (sd:5296) and Import to
Slides are the Mezmo plugin's since sd:15772; its Experiments page reads this page's board and posts Build deck here.

The research plugin's page since sd:15111, moved from the core dashboard. Its screens are `lib/`; the engine they run
(`sd_research_*`, `sd-research-kit`) is the plugin's `lib/` and `bin/`; the core's shared code imports as
`sd_dashboard`. The journal reads a deck run with the plugin's own reader (`DECK`).
The board moved from `/api/research` to `/api/research/page`, as a plugin's reads sit under `/api/research/`.
Listed before the checkout pattern, it answers for a checkout keyed `page` too."""

from __future__ import annotations

from sd_dashboard.command_journal import UNKNOWN, Command, Settle, key, tail
from sd_dashboard.source_intake import STAGE_BYTES, SUFFIXES
from sd_dashboard.v2.pages import Api, Page, Upload


def _board(read):
    from sd_dashboard.places import placer

    from .lib import research_screen

    doc, area = research_screen.document(now=read.now), placer(read.connection)
    for project in doc.get("projects") or []:
        project["area"] = area(repo=project.get("path"))  # the rail's Area pick (sd:15772)
    return doc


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
    log = tail(research_deck.state_dir() / "runs" / f"{handle['id']}.log")
    reason = f": {document.get('reason')}" if document.get("reason") else ""
    return (0 if document["state"] == "done" else 1), f"run {handle['id']} {document['state']}{reason}\n{log}"


#: The journal's reader for this page's detached runs (sd:13737): it names its run by what the 202 answered.
DECK = Settle(lambda answer, record: {"id": answer["id"]} if isinstance(answer.get("id"), str) else None, _deck_look)


PAGE = Page(
    section="Research",
    routes=("/research",),
    html="research.html",
    item="sd:2122",
    api=(Api("/api/research/page", _board),
         Api("/api/research/deck", write=_deck), Api("/api/research/render", write=_render), Api("/api/research/review", write=_review),
         Api("/api/research/deck/status", _deck_last),
         Api(pattern=r"/api/research/deck/(deck|render|review)-[0-9TZ]+", example="/api/research/deck/deck-20261020T120000Z", read=_deck_run),
         Api(pattern=r"/api/research/.*", example="/api/research/example", read=_sources, query=True)),
    count="/api/research/page",
    # What the core does for the page beyond its routes (pack sd:13737): the journal and the upload staging.
    commands=(Command(r"/api/research/deck", "Build deck", key("repo"), run=DECK),
              Command(r"/api/research/render", "Render", key("repo"), run=DECK),
              Command(r"/api/research/review", "Review", key("repo"), run=DECK)),
    uploads=(Upload("/api/research/intake/file", SUFFIXES, STAGE_BYTES),),
)
