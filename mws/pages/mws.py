"""World Simulator, at /mws: the simulator studio's runs, jobs and experiments, read from its own API (pack sd:15772).

The studio is a web app of its own on this machine's loopback address, so another device cannot open it and the
dashboard's content policy frames no other origin. This page reads the studio's API on the server instead:
`/api/runs`, `/api/jobs` and `/api/experiments`, each bounded, and draws them here. Start and Stop are the buttons of
the studio's Overview tile (`place-tiles.conf`), run by the core's `/api/place/tiles`: this page names the tile and
adds no command of its own. It reads only: firing a run and starting a job stay the studio's.

`?studio=<name>` reads a studio on another machine (sd:16078), one `mws.remotes` names by its `tailscale serve` address.
Its Start, Stop and Status are those of a tile of its own, `<mws.tile>-<name>` (sd:16129), whose line names that machine
as its host: a press writes a request, and that machine runs its own act line. This machine's tile is never offered for it."""

from __future__ import annotations

import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from sd_dashboard.v2.pages import Api, Area, Page
from sd_db import writes

TIMEOUT = 4
ROWS = 200
STUDIO, TILE = "http://127.0.0.1:8740", "mezmo/simulator"
#: The studio's address: this machine's loopback alone, so a setting cannot point the read anywhere else.
LOOPBACK = re.compile(r"http://(?:127\.0\.0\.1|localhost):[0-9]{2,5}")
#: Another machine's studio, as `<name>=<address>`: a tailnet name over https alone, which only the tailnet's devices reach.
REMOTE = re.compile(r"([a-z0-9][a-z0-9-]{0,30})=(https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net(?::[0-9]{2,5})?)")
PLACE = re.compile(r"[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9-]*")


def _settings(connection) -> tuple[str, str]:
    held = writes.read_settings(connection, ["mws.studio", "mws.tile"])
    base, tile = str(held.get("mws.studio") or STUDIO), str(held.get("mws.tile") or TILE)
    return (base if LOOPBACK.fullmatch(base) else STUDIO), (tile if PLACE.fullmatch(tile) else TILE)


def _remotes(value) -> dict[str, str]:
    return dict(found.groups() for part in str(value or "").split(",") if (found := REMOTE.fullmatch(part.strip())))


def _get(base: str, path: str):
    with urllib.request.urlopen(base + path, timeout=TIMEOUT) as answer:  # noqa: S310 - LOOPBACK or REMOTE alone
        return json.load(answer)


def _text(value, limit: int = 300) -> str:
    return "" if value is None else str(value)[:limit]


def _read(read):
    base, tile = _settings(read.connection)
    remotes = _remotes(writes.read_settings(read.connection, ["mws.remotes"]).get("mws.remotes"))
    name = (read.parameters.get("studio") or [""])[0]
    if name:
        base = remotes.get(name, "")
        tile = f"{tile}-{name}" if base else ""
    out = {"read": read.now, "studio": name, "studios": list(remotes), "base": base, "tile": tile, "state": "read", "reason": "", "unread": [], "short": [], "runs": [], "jobs": [],
           "experiments": []}

    if not base:  # never another studio's lists under this name
        return {**out, "state": "down", "reason": f"No studio named {_text(name, 40)} is in this plugin's settings (mws.remotes)."}

    def part(path: str):
        try:
            return _get(base, path), ""
        except Exception as error:  # noqa: BLE001 - one list that did not read is named; the others still show
            return None, f"{path}: {type(error).__name__}"

    with ThreadPoolExecutor(max_workers=3) as pool:
        (runs, why_runs), (jobs, why_jobs), (found, why_found) = pool.map(part, ("/api/runs", "/api/jobs", "/api/experiments"))
    # The runs are one list like the others: the studio is down only when no list answered. One that failed is named
    # below, and the others still show.
    if why_runs and why_jobs and why_found:
        why = f"does not answer at {base} ({why_runs.rsplit(': ', 1)[1]})."
        return {**out, "state": "down", "reason": f"The studio on {name} {why}" if name else f"The studio {why} Start it below."}
    profiles = found.get("profiles") if isinstance(found, dict) else None
    # A list that failed, or answered another shape, is named in `unread`: the page says "not read", never "none yet".
    lists = (("runs", "/api/runs", runs, why_runs), ("jobs", "/api/jobs", jobs, why_jobs), ("experiments", "/api/experiments", profiles, why_found))
    problems = {name: why or f"{path}: no list of {'profiles' if name == 'experiments' else name}"
                for name, path, got, why in lists if why or not isinstance(got, list)}
    # The shape before the count: an entry that is no record did not read. A list with no record in it was not read,
    # and is no "none yet"; a list with some keeps its rows, the reason counts the entries left out, and `short` names
    # the list: the page draws its rows and no count of them. A list longer than the page's limit is cut below, and is
    # short the same way: its rows are a part, so no count of them and no "none live" is a fact.
    notes, short = [], []
    for name, path, got, _ in lists:
        if name in problems:
            continue
        lost = sum(not isinstance(entry, dict) for entry in got)
        if lost == len(got) and lost:
            problems[name] = f"{path}: none of its {lost} entries is a record"
            continue
        if lost:
            notes.append(f"{path}: {lost} of {len(got)} entries did not read")
        if len(got) - lost > ROWS:
            notes.append(f"{path}: only {ROWS} of its {len(got) - lost} records are listed")
        if lost or len(got) - lost > ROWS:
            short.append(name)
    if problems or notes:  # the core's read state (docs/plugins.md, "Read state"), which the reader draws
        lead = "Not every list was read" if problems else "Not everything was read"
        out.update(state="partial", reason=f"{lead}: {'; '.join([*problems.values(), *notes])}.", unread=list(problems), short=short)
    out["runs"] = [{"id": _text(r.get("run_id")), "live": bool(r.get("live")), "endpoint": _text(r.get("endpoint")),
                    "host": _text(r.get("host")), "problem": _text(r.get("problem"))}
                   for r in (runs if isinstance(runs, list) else []) if isinstance(r, dict)][:ROWS]
    listed = sorted((j for j in (jobs if isinstance(jobs, list) else []) if isinstance(j, dict)),
                    key=lambda j: _text(j.get("created")), reverse=True)[:ROWS]
    out["jobs"] = [{"id": _text(j.get("id")), "kind": _text(j.get("kind")), "run": _text(j.get("run_id")),
                    "state": _text(j.get("state")), "exit": j.get("exit_code") if isinstance(j.get("exit_code"), int) else None,
                    "created": _text(j.get("created")), "result": _text(j.get("result_dir")),
                    "problem": _text(j.get("problem") or j.get("reason"))} for j in listed]
    out["experiments"] = [{"id": _text(p.get("id")), "title": _text(p.get("title")), "kind": _text(p.get("kind")),
                           "steps": len(p.get("steps") or []) if isinstance(p.get("steps"), list) else 0}
                          for p in (profiles if isinstance(profiles, list) else []) if isinstance(p, dict)][:ROWS]
    return out


PAGE = Page(section="World Simulator", routes=("/mws",), html="mws.html", item="sd:15772",
            api=(Api("/api/mws/studio", _read, query=True),), area=Area("rocket"))
