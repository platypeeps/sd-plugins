"""HOA's Run sweep (sd:5095), the plugin's own since sd:13691: the hoa checkout's `tools/sweep.py run`, headless.

The core's `sweep` ran three realms, `hoa` among them; its hoa realm found the checkout through the core's
`hoa_screen`, which sd:11260 deletes. This module is that realm, moved: `start` answers `POST /api/hoa/sweep` and
`status` `GET /api/hoa/sweep/status` and `/api/hoa/page`'s `sweep` part. The lock, the detached start and the judging
of a run that left no record are the core's realm-free parts (`sweep.spawn`, `state_dir`, `_judged`), unchanged:

1. The runner: the repo the table holds as `hoa` (`hoa_screen.checkout`) with `SCRIPT` in it, none a 400.
2. The realm's lock, `<state>/lock`, taken without waiting: a second start while a run holds it is a 409.
3. The runner in a session of its own, holding the lock, its output in `<state>/start.log`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from sd_dashboard.sweep import _judged, spawn, state_dir

__all__ = ["COMMAND", "REALM", "SCRIPT", "SECONDS", "request", "start", "status"]

REALM = "hoa"
SCRIPT = "tools/sweep.py"
COMMAND = f"python3 {SCRIPT} run"
#: How long `SCRIPT status --json` may take before the read names it as not read.
SECONDS = 10


def _place(connection) -> Path:
    from .hoa_screen import checkout

    _, place, problems = checkout(connection)
    if problems:
        raise ValueError(problems[0])
    if place is None:
        raise ValueError("No repo named hoa is registered, so there is no sweep to run (sd-db repo add).")
    if not (place / SCRIPT).is_file():
        raise ValueError(f"{SCRIPT} is not in the hoa checkout {place}; pull its main first.")
    return place


def start(connection):
    """Steps 1 to 3: `(202, {"started", "repo", "command"})`, or `(409, {"error"})` while a run holds the lock."""
    place = _place(connection)
    return spawn(state_dir(REALM), place, [sys.executable, str(place / SCRIPT), "run"], COMMAND, f"A {REALM} sweep")


def request(values: dict):
    """The POST's checks, before the server opens a connection; the start as `action_route` returns one."""
    if values:
        raise ValueError("Run sweep takes no fields.")
    return start


def status(place: Path | None) -> dict:
    """The sweep's state for the page: `running`, `last` (the record), `error`, `command`, `repo`, `start_log`."""
    state = state_dir(REALM)
    out = {"running": False, "last": None, "error": "", "command": COMMAND, "repo": str(place or ""),
           "start_log": str(state / "start.log")}
    if place is None:
        out["error"] = "no checkout: no repo named hoa is registered"
        return out
    script = place / SCRIPT
    if not script.is_file():
        out["error"] = f"{SCRIPT} is not in the checkout"
        return out
    try:
        done = subprocess.run([sys.executable, str(script), "status", "--json"], cwd=place, capture_output=True,
                              text=True, timeout=SECONDS, check=False)
        record = json.loads(done.stdout) if done.returncode == 0 else None
        if record is not None and not isinstance(record, dict):
            raise TypeError("the status is not an object")
    except subprocess.TimeoutExpired:
        record, out["error"] = None, f"{SCRIPT} status ran past its {SECONDS} seconds"
    except OSError as error:
        record, out["error"] = None, f"{SCRIPT} status did not start: {error}"
    except (ValueError, TypeError) as error:
        record, out["error"] = None, f"{SCRIPT} status printed no record: {error}"
    else:
        if record is None:
            out["error"] = f"{SCRIPT} status exited {done.returncode}: {(done.stderr.strip().splitlines() or [''])[0]}"
    return _judged(out, state, record)
