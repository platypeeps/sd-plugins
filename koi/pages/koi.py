"""Koi (pack sd:8054), a plugin of its own since sd:15772: the pond's fish, care, water tests and water changes, at /koi,
listed under Home in the rail. The pond and the fish are the Home plugin's assets, so this plugin needs that one:
the page posts fish and care through Home's /api/home/asset, /api/home/asset/delete and /api/home/care, and a fish's
Drive folder shows through Home's attachments. Its own routes: /api/koi/pond is the document, /api/koi/water logs
Home Assistant's water changes on the pond, /api/koi/test a water test."""

from __future__ import annotations

from sd_dashboard.v2.pages import Api, Area, Page, Setting

#: Said when the Home plugin is not installed.
NEEDS = "Koi needs the Home plugin: its assets hold the pond and the fish. Install it, then read again."


def _pond(read):
    from .lib import koi_pond

    try:
        return koi_pond.document(read.connection, now=read.now)
    except ModuleNotFoundError:
        return 503, {"error": NEEDS}


def _write(name):
    def run(payload, principal):
        from sd_db.writes import now

        from .lib import koi_pond

        try:
            return getattr(koi_pond, name)(payload, now=now())
        except ModuleNotFoundError:
            raise ValueError(NEEDS) from None
    return run


def _water(text):
    from .lib import koi_pond

    try:
        return koi_pond.parse(text)[1]
    except ModuleNotFoundError:
        return [NEEDS]


PAGE = Page(
    section="Koi",
    routes=("/koi",),
    area=Area("waves", under="Home"),
    html="koi.html",
    item="sd:8054",
    api=(Api("/api/koi/pond", _pond), Api("/api/koi/water", write=_write("log_water")),
         Api("/api/koi/test", write=_write("log_test"))),
    settings=(Setting("dashboard.koi_water", "The Home Assistant scripts that change the koi pond's water: one "
                      "<entity_id>|<percent> line each, the percent of the pond one run replaces.", lines=True,
                      problems=_water),),
)
