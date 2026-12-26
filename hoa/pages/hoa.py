"""HOA (sd:2116): the water system's map, Mission export trends, open followups and alarm events, from the checkout
the repo table holds as `hoa`. The page has no classic screen to keep: v1 had no HOA view. Acknowledge posts
/api/hoa/alarm (sd:4967), the view state Designs' Hide writes; Acknowledge all posts /api/hoa/alarms (sd:5621), the same
write for many keys. Run sweep posts /api/hoa/sweep (sd:5095), which starts the
checkout's tools/sweep.py in the background; GET /api/hoa/sweep/status reads its last run. Download posts
/api/hoa/download (sd:5626), which opens the source's portal in a Claude Chrome session, waits for the operator's login,
then runs the checkout's download; /api/hoa's `downloads` part reads each source's last run. While a job, the sweep
or a download runs, the page polls GET /api/hoa/status (sd:10610), not the whole document. An asset's attachments
(sd:6690) are its Drive folder's listing, GET /api/hoa/attachments; its pictures come through
/api/hoa/attachments/picture; Upload and Reference post /api/hoa/attach (`hoa_attach`). The
Votes view reads /api/hoa/votes; its Add and Edit post /api/hoa/vote (`hoa_votes`, pack sd:8058, sd:13736). The Phone line view (sd:9763) reads
/api/hoa/phone and /api/hoa/phone/calls; Edit posts /api/hoa/phone/roster, and Redeploy posts /api/hoa/phone/plan, then
/api/hoa/phone/redeploy on the operator's confirm (`hoa_phone`).

The hoa plugin's page since sd:13691, moved from the core dashboard; its document is /api/hoa/page,
as a plugin's routes sit under /api/hoa/. Its screens are `lib/`; the core's shared code imports as
`sd_dashboard`."""

from __future__ import annotations

from sd_dashboard.command_journal import UNKNOWN, Command, Settle, key, moment, tail
from sd_dashboard.v2.pages import Api, Area, Page, Setting, Upload, place_views

from .lib.hoa_attach import SUFFIXES, UPLOAD_BYTES


def _read(read):
    from .lib import hoa_screen

    return hoa_screen.document(read.connection, now=read.now, jobs=read.jobs)


def _status(read):
    from .lib import hoa_screen

    return hoa_screen.status(read.connection, now=read.now, jobs=read.jobs)


def _sweep(read):
    from .lib import hoa_screen, hoa_sweep

    return hoa_sweep.status(hoa_screen.checkout(read.connection)[1])


def _run_sweep(payload, principal):
    from .lib import hoa_sweep

    return hoa_sweep.request(dict(payload))


def _download(payload, principal):
    from .lib import hoa_download

    return hoa_download.request(dict(payload))


def _attachments(read):
    from .lib import hoa_attach

    return hoa_attach.listing(read.connection, read.parameters)


def _picture(read):
    from .lib import hoa_attach

    return hoa_attach.picture(read.connection, read.parameters)


def _attach(payload, principal):
    from .lib import hoa_attach

    return hoa_attach.request(dict(payload))


def _votes(read):
    from .lib import hoa_votes

    return hoa_votes.document(read.connection, now=read.now)


def _vote(payload, principal):
    from .lib import hoa_votes

    return hoa_votes.write(payload)


def _phone(read):
    from .lib import hoa_phone

    return hoa_phone.document(read.connection)


def _calls(read):
    from .lib import hoa_phone

    return hoa_phone.calls(read)


def _roster(payload, principal):
    from .lib import hoa_phone

    return hoa_phone.write_roster(dict(payload))


def _plan(payload, principal):
    from .lib import hoa_phone

    return hoa_phone.plan(dict(payload))


def _redeploy(payload, principal):
    from .lib import hoa_phone

    return hoa_phone.redeploy(dict(payload))


def _ack(payload, principal):
    from .lib import hoa_screen

    return hoa_screen.acknowledge(payload)


def _ack_many(payload, principal):
    from .lib import hoa_screen

    return hoa_screen.acknowledge_many(payload)


def _download_end(handle):
    """A portal download (sd:5626): its record's end once its lock is free; a record of another start is unknown."""
    from .lib import hoa_download

    if handle.get("source") not in hoa_download.SOURCES:
        return UNKNOWN, f"the download record names no known source: {str(handle.get('source'))[:80]!r}"
    out = hoa_download.status(handle["source"])
    if out["error"]:
        raise OSError(out["error"])
    if out["running"]:
        return None
    if moment(out["started"]) != moment(handle["started"]):
        return UNKNOWN, (f"the {handle['source']} download's last record is not the run started at "
                         f"{handle['started']}\n" + tail(out["log"]))
    reason = f": {out['reason']}" if out["reason"] else ""
    code = {"done": 0, "unavailable": 3}.get(out["state"], 1)
    return code, f"{handle['source']} download {out['state']}{reason}\n" + tail(out["log"])


def _sweep_end(handle):
    """A sweep (sd:5095): its record's end once its lock is free; one a later sweep followed is unknown (sd:15164)."""
    from pathlib import Path

    from sd_dashboard.sweep import lock_held, state_dir

    from .lib import hoa_sweep

    state = state_dir(hoa_sweep.REALM)
    if (state / "lock").read_text(encoding="utf-8").strip() != handle["started"]:
        return UNKNOWN, f"another hoa sweep has started since the run started at {handle['started']}, so how it ended is not known"
    if lock_held(state):  # looked at before the record, so the record read below is a finished run's
        return None
    out = hoa_sweep.status(Path(handle["repo"]))
    if out["error"]:
        raise OSError(out["error"])
    if out["running"]:
        return None
    last = out["last"]
    reason = f": {last['reason']}" if last.get("reason") else ""
    code = 0 if last.get("state") == "done" else last["exit"] if type(last.get("exit")) is int and last["exit"] else 1
    return code, f"hoa sweep {last.get('state')}{reason}\n" + tail(out["start_log"])


SWEEP = Settle(lambda answer, record: {"started": answer["started"], "repo": answer["repo"]}
               if isinstance(answer.get("started"), str) and isinstance(answer.get("repo"), str) else None, _sweep_end)
DOWNLOAD = Settle(lambda answer, record: {"started": answer["started"], "source": record.get("target")}
                  if isinstance(answer.get("started"), str) and record.get("target") else None, _download_end)


def _thresholds(text):
    from .lib import hoa_screen

    return hoa_screen.parse_thresholds(text)


PAGE = Page(
    section="HOA",
    routes=("/hoa",),
    area=Area("droplets", key="h", realm="hoa"),
    html="hoa.html",
    item="sd:2116",
    # HOA's Tasks view is /api/hoa's items (hoa.js draws it), so it has no read of its own.
    api=(Api("/api/hoa/page", _read), Api("/api/hoa/status", _status), Api("/api/hoa/alarm", write=_ack), Api("/api/hoa/alarms", write=_ack_many),
         Api("/api/hoa/sweep", write=_run_sweep),
         Api("/api/hoa/sweep/status", _sweep), Api("/api/hoa/download", write=_download),
         Api("/api/hoa/attachments", _attachments, query=True), Api("/api/hoa/attachments/picture", _picture, query=True),
         Api("/api/hoa/attach", write=_attach), Api("/api/hoa/votes", _votes), Api("/api/hoa/vote", write=_vote),
         Api("/api/hoa/phone", _phone), Api("/api/hoa/phone/calls", _calls), Api("/api/hoa/phone/roster", write=_roster),
         Api("/api/hoa/phone/plan", write=_plan), Api("/api/hoa/phone/redeploy", write=_redeploy),
         *place_views("hoa", ("briefs", "reports"))),
    count="/api/hoa/page",
    # What the core does for the page beyond its routes (pack sd:13737): the journal, the upload staging, Settings.
    commands=(Command(r"/api/hoa/sweep", "Run sweep", lambda match, payload: "hoa", run=SWEEP),
              Command(r"/api/hoa/download", "Download", key("source"), run=DOWNLOAD),
              Command(r"/api/hoa/phone/plan", "Plan phone line redeploy"),
              Command(r"/api/hoa/phone/redeploy", "Redeploy phone line"),
              Command(r"/api/hoa/attach", "Attach", key("asset", "name"))),
    uploads=(Upload("/api/hoa/attach/file", SUFFIXES, UPLOAD_BYTES),),
    settings=(Setting("dashboard.hoa_thresholds", "The problem lines on HOA's trend charts. One "
                      "<series>|below|<number> or <series>|above|<number> line each; series is tank, runtime "
                      "or aquifer.", lines=True, problems=_thresholds),),
)
