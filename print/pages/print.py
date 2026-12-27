"""3D-Printing, at /print: the printer's state and current job, and the model library's catalogue (pack sd:15772).

The printer is read over its own PrusaLink interface on the local network (`print.printer`): `/api/v1/status`,
`/api/v1/job` and `/api/v1/info`, each bounded. The status decides the state; a job or info read that fails leaves
its part empty, listed in `unread` and named in the reason. Its key is the `PRUSALINK_API_KEY` variable, else the
secret that `print.key_secret` names, read by the pack's one secret reader. The key goes into one request header to
that host alone: no redirect is followed, and no answer or reason here carries it. The catalogue is the library's
`CATALOGUE.md` (`print.library`): one `## Category` per table of `Model | Path | Formats | Notes` rows. Nothing writes.

Open in PrusaSlicer is the Run action `print.slice`: `open -a PrusaSlicer <files>` on the machine that runs the
dashboard, for a model the catalogue lists and files inside the library alone."""

from __future__ import annotations

import json
import os
import re
import shlex
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from sd_dashboard.v2.pages import Action, Api, Area, Page
from sd_db import writes

TIMEOUT = 5
SECRET_SECONDS = 8
CATALOGUE, CATALOGUE_BYTES = "CATALOGUE.md", 1_000_000
ADDRESS = re.compile(r"https?://[A-Za-z0-9.-]+(?::[0-9]{2,5})?")
KEYS = ("print.printer", "print.key_secret", "print.library")
#: What each read keeps of the printer's answer: nothing else leaves this module.
PRINTER = ("state", "temp_nozzle", "target_nozzle", "temp_bed", "target_bed", "speed", "flow", "axis_z")
JOB = ("id", "state", "progress", "time_remaining", "time_printing")
INFO = ("nozzle_diameter", "mmu")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an error: following it would send the key to wherever it points."""

    def redirect_request(self, *args, **kwargs):
        return None


#: The key by its secret's name, held in this process alone: the secret store takes seconds, and the page reads every
#: 30 s while a job prints. A printer that refuses the key drops it, so a replaced key is read on the next visit.
_HELD: dict[str, str] = {}


def _key(name: str) -> tuple[str, str]:
    """The printer's key and "", or "" and why it was not read. The reason never holds the key."""
    if os.environ.get("PRUSALINK_API_KEY"):
        return os.environ["PRUSALINK_API_KEY"], ""
    if not name:
        return "", "No key is set: name its secret in print.key_secret on Settings, or export PRUSALINK_API_KEY."
    if name not in _HELD:
        from sd_db import config

        try:
            value = config.secret(name, "PRUSALINK_API_KEY", timeout=SECRET_SECONDS)
        except Exception as error:  # noqa: BLE001 - the reader's own first line says which secret and why
            return "", f"The key was not read: {(str(error).splitlines() or [type(error).__name__])[0]}"
        if not value:  # never kept: a secret filled later is read on the next load, with no restart
            return "", "The key was not read: the secret that print.key_secret names holds no value."
        _HELD[name] = value
    return _HELD[name], ""


def _ask(base: str, path: str, key: str) -> tuple[int, object]:
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(base + path, headers={"X-Api-Key": key, "Accept": "application/json"})
    try:
        with opener.open(request, timeout=TIMEOUT) as answer:  # noqa: S310 - the address the operator set
            return answer.status, (json.load(answer) if answer.status == 200 else None)
    except urllib.error.HTTPError as error:
        error.close()  # it holds the refused answer's socket
        return error.code, None


def _kept(row, names) -> dict:
    return {name: row[name] for name in names if isinstance(row, dict) and isinstance(row.get(name), (int, float, str, bool))}


def _side(base: str, path: str, key: str, failed: dict[str, str]):
    """A read beside the status: its answer, or None with the address and why in `failed`. HTTP 204 is the printer's
    "no job", an answer: only a read that failed is one the page may not draw as "none". An HTTP 200 whose body is no
    object is such a read: it says nothing of a job."""
    try:
        code, body = _ask(base, path, key)
    except Exception as error:  # noqa: BLE001 - the status was read: this part alone stays empty, and the page says so
        failed[path] = type(error).__name__
        return None
    if code not in (200, 204):
        failed[path] = f"HTTP {code}"
    elif code == 200 and not isinstance(body, dict):
        failed[path] = "its answer is no object"
        return None
    return body


def _printer(read):
    held = writes.read_settings(read.connection, list(KEYS))
    base = str(held.get("print.printer") or "")
    out = {"read": read.now, "state": "read", "reason": "", "base": base if ADDRESS.fullmatch(base) else "",
           "printer": {}, "job": {}, "file": "", "info": {}, "unread": []}
    if not out["base"]:
        return {**out, "state": "unset", "reason": "No printer is set: put its PrusaLink address in print.printer on Settings."}
    key, why = _key(str(held.get("print.key_secret") or ""))
    if not key:
        return {**out, "state": "nokey", "reason": why}
    try:
        code, status = _ask(base, "/api/v1/status", key)
        if code in (401, 403):
            _HELD.clear()
            return {**out, "state": "refused", "reason": f"The printer refused the key (HTTP {code}). Its key is on the printer under "
                    "Settings, Network, PrusaLink: store that one."}
        if code != 200 or not isinstance(status, dict):
            return {**out, "state": "down", "reason": f"The printer answered HTTP {code} at {base}."}
    except Exception as error:  # noqa: BLE001 - a printer that is off or away is the page's state, with its reason
        return {**out, "state": "down", "reason": f"The printer does not answer at {base} ({type(error).__name__})."}
    failed: dict[str, str] = {}
    job, info = (_side(base, path, key, failed) for path in ("/api/v1/job", "/api/v1/info"))
    job = job if isinstance(job, dict) else status.get("job") if isinstance(status.get("job"), dict) else {}
    file = job.get("file") if isinstance(job.get("file"), dict) else {}
    out.update(printer=_kept(status.get("printer"), PRINTER), job=_kept(job, JOB), info=_kept(info, INFO),
               file=str(file.get("display_name") or file.get("name") or "")[:200],
               unread=[path.rsplit("/", 1)[1] for path in failed],  # "job", "info": the parts that are empty unread
               reason=f"Not read from the printer: {', '.join(f'{path} ({why})' for path, why in failed.items())}." if failed else "")
    return out


def _cells(line: str) -> list[str]:
    """A table row's cells, without the Markdown code ticks a path or a file name carries."""
    return [cell.replace("`", "").strip() for cell in line.strip().strip("|").split("|")]


def _models(read):
    held = writes.read_settings(read.connection, ["print.library"])
    folder = str(held.get("print.library") or "")
    out = {"read": read.now, "state": "read", "reason": "", "updated": "", "rows": [], "categories": []}
    if not folder.startswith("/"):
        return {**out, "state": "unknown", "reason": "No library is set: put its folder in print.library on Settings."}
    path = Path(folder) / CATALOGUE
    try:
        with path.open("rb") as handle:
            text = handle.read(CATALOGUE_BYTES + 1)
    except OSError as error:
        return {**out, "state": "unknown", "reason": f"{CATALOGUE} was not read in the library folder: {type(error).__name__}. "
                "A library on a drive that is not attached reads again once the drive is back."}
    if len(text) > CATALOGUE_BYTES:
        return {**out, "state": "unknown", "reason": f"{CATALOGUE} is larger than {CATALOGUE_BYTES} bytes."}
    category, rows = "", []
    for line in text.decode("utf-8", "replace").splitlines():
        if line.startswith("## "):
            category = line[3:].strip()
        elif line.startswith("Last updated:"):
            out["updated"] = line.split(":", 1)[1].strip()[:20]
        elif line.startswith("|") and category:
            cells = _cells(line)
            if len(cells) >= 3 and cells[0] != "Model" and not set(cells[0]) <= set("-: "):
                # The path whole: `_slice` opens it, and a cut one can name another model's folder (sd:15838).
                rows.append({"id": f"model:{len(rows)}", "category": category, "name": cells[0][:200],
                             "path": cells[1], "formats": cells[2][:80], "notes": (cells[3] if len(cells) > 3 else "")[:300]})
    out.update(rows=rows, categories=sorted({row["category"] for row in rows}))
    return out


#: What PrusaSlicer loads as a model: a 3MF project, else a mesh or a CAD body. Sliced G-code is no model.
PROJECTS, MESHES = (".3mf",), (".stl", ".obj", ".step", ".stp", ".amf")
#: A press opens this many files at most: more is a folder to pick from, not one plate.
MAX_FILES = 40


def _slice(connection, values, jobs):
    """The Run action `print.slice`: a catalogued model's files, opened in PrusaSlicer on this machine.

    `model` is a catalogue row's path, as the page read it; any other path is refused, and so is one that leaves the
    library. Its 3MF projects open, else its meshes, by name; a file whose link leaves the library is skipped."""
    from sd_dashboard.run_actions import Step

    model = values.get("model")
    if set(values) != {"action", "model"} or not isinstance(model, str):
        raise ValueError("Expected {model}: the model's path in the catalogue; nothing ran.")
    doc = _models(SimpleNamespace(connection=connection, now=""))
    if doc["state"] != "read":
        raise ValueError(f"{doc['reason']} Nothing ran.")
    if model not in {row["path"] for row in doc["rows"]}:
        raise ValueError(f"{model!r} is not a model the catalogue lists; nothing ran.")
    root = Path(str(writes.read_settings(connection, ["print.library"]).get("print.library") or "")).resolve()
    target = (root / model).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"{model!r} is outside the library; nothing ran.")
    if not target.exists():
        raise ValueError(f"{model!r} is not in the library: the catalogue names a folder that is gone; nothing ran.")
    found = sorted(path for path in ([target] if target.is_file() else target.rglob("*"))
                   if path.is_file() and not path.name.startswith(".") and path.suffix.lower() in PROJECTS + MESHES
                   and path.resolve().is_relative_to(root))
    files = [path for path in found if path.suffix.lower() in PROJECTS] or found
    if not files:
        raise ValueError(f"{model!r} holds no file PrusaSlicer loads (3mf, stl, obj, step); extract its archives first. Nothing ran.")
    if len(files) > MAX_FILES:
        raise ValueError(f"{model!r} holds {len(files)} files; more than {MAX_FILES} are not opened at once. "
                         "Open the library and pick the ones to print. Nothing ran.")
    return Step(line=shlex.join(["open", "-a", "PrusaSlicer", *(str(path.relative_to(root)) for path in files)]),
                argv=("/usr/bin/open", "-a", "PrusaSlicer", *map(str, files)), cwd=str(root), seconds=20)


PAGE = Page(section="3D-Printing", routes=("/print",), html="print.html", item="sd:15772",
            api=(Api("/api/print/printer", _printer), Api("/api/print/models", _models)), area=Area("layers"),
            actions=(Action("print.slice", "Open in PrusaSlicer", _slice),))
