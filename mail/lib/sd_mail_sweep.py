"""Run sweep for the Work and Personal realms (sd:5096, sd:5097): start a realm's run, headless, and read it back.

The core's `sweep` ran three realms; these are the two that read mail, moved into the mail plugin (sd:15142), as the hoa
plugin's `hoa_sweep` is the third. The lock, the detached start and the judging of a run that left no record are the
core's realm-free parts (`sweep.spawn`, `state_dir`, `_judged`), unchanged. `start` answers 202 at once:

1. The realm's lock, `<state>/lock`, taken without waiting: a second start of that realm while a run holds it is a 409
   naming when it started. Each realm has its own state folder, so the two sweeps may run together.
2. The runner (`sd_mail_realm_sweep.RUNNER`) in a session of its own, holding the lock's descriptor, so the lock is
   released only when the run exits. Its output goes to `<state>/start.log`: a run that dies before it writes its
   record leaves its reason there.

`status` reads the run's record in process, and whether the lock is held. A start newer than the record's own, with the
lock free, reads `failed`, naming `start.log`, never the older run's outcome.
"""

from __future__ import annotations

import shlex

import sd_mail_realm_sweep as realm_sweep
from sd_dashboard.sweep import DASHBOARD, _judged, spawn, state_dir

__all__ = ["REALMS", "command", "request", "start", "status"]

REALMS = realm_sweep.REALMS


def command(realm: str) -> str:
    """The run as the page shows it, for a shell."""
    return f"PYTHONPATH={shlex.quote(str(DASHBOARD))} python3 {shlex.quote(realm_sweep.__file__)} run {realm}"


def start(connection, realm: str):
    """Steps 1 and 2: `(202, {"started", "repo", "command"})`, or `(409, {"error"})` while a run holds the lock."""
    return spawn(state_dir(realm), DASHBOARD, [*realm_sweep.RUNNER, "run", realm], command(realm), f"A {realm} sweep")


def request(values: dict):
    """The POST's checks, before the server opens a connection: one field, `realm`, work or personal."""
    realm = values.get("realm")
    if set(values) != {"realm"} or realm not in REALMS:
        raise ValueError("Run sweep takes one field, realm: work or personal.")
    return lambda connection: start(connection, realm)


def status(realm: str) -> dict:
    """The sweep's state for the page: `running`, `last` (the record), `error`, `command`, `repo`, `start_log`."""
    state = state_dir(realm)
    out = {"running": False, "last": None, "error": "", "command": command(realm), "repo": str(DASHBOARD),
           "start_log": str(state / "start.log")}
    try:
        record = realm_sweep.status(realm)
    except (OSError, ValueError) as error:
        record, out["error"] = None, f"{state / 'last.json'} did not read: {error}"
    return _judged(out, state, record)
