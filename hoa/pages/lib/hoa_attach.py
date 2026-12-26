"""HOA map attachments (sd:6690): an asset's documents and pictures, held in the HOA's Drive folders.

No new store: an asset's attachments are its Drive folder's listing. The design is
`docs/work/archive/2026-10/2026-10-30-hoa-attachments/design.md`; its failure table names each step's recovery.

- **Where.** The `hoa.water_system_folder` setting holds the Water System folder id, `hoa.light_system_folder` the
  Light System folder id, and `hoa.google_account` the account workspace-mcp reads them as. Subfolders are found by
  name (`place`): a valve or hydrant is `Main/<asset id>`, made on its first attachment; `WELL-A1` and `WELL-A2` are
  `Well A1` and `Well A2`; the tank is `Cistern`; the booster station is `Submarine`; the irrigation system, point or
  line, is `Irrigation` (sd:7667). A street light `LGT-n` is `LGT-n` under Light System, a folder the operator made;
  while `hoa.light_system_folder` is unset, a light lists no folder and an upload names the setting.
- **List**, `GET /api/hoa/attachments?asset=<id>`: the folder's items. A `.url` file is a Reference; its target is read
  from its text. A missing asset folder is an empty list, and nothing is made.
- **Picture**, `GET /api/hoa/attachments/picture?id=<file id>`: one picture's bytes, through workspace-mcp's download
  URL on its own host, so the page's thumbnails need no third-party image source.
- **Upload**, `POST /api/hoa/attach {"asset", "sha256", "name"}`: a file the page first staged at
  `POST /api/hoa/attach/file` (`source_intake.stage`), written into the folder. Only on the operator's press (hoa sd:6692).
- **Reference**, `POST /api/hoa/attach {"asset", "link", "name"?}`: a small `<name>.url` file naming a Drive link
  (operator ruling, note #36048): workspace-mcp cannot make a Drive shortcut.

The reads and writes are `shared/drive_attach.py`'s, the one engine the home plugin's `home_attach` runs too; this
module is the HOA site alone: its settings, where an asset files and how one is found.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

__all__ = ["ACCOUNT_KEY", "FOLDER_KEY", "HOA", "LIGHT_KEY", "SUFFIXES", "UPLOAD_BYTES", "Site",
           "listing", "picture", "place", "request"]


def _shared(name: str):
    """The repository's `shared/<name>.py`, one module for every plugin that loads it: the file sits outside each
    plugin's package, so it is loaded by path under one name."""
    known = f"sd_plugins_shared_{name}"
    if known not in sys.modules:
        spec = importlib.util.spec_from_file_location(known, Path(__file__).resolve().parents[3] / "shared" / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[known] = module  # its dataclass looks its module up by name
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[known]
            raise
    return sys.modules[known]


drive_attach = _shared("drive_attach")
Site, SUFFIXES, UPLOAD_BYTES = drive_attach.Site, drive_attach.SUFFIXES, drive_attach.UPLOAD_BYTES

FOLDER_KEY = "hoa.water_system_folder"
#: sd:7667: the street lights' folders sit under their own Light System folder, not under Water System.
LIGHT_KEY = "hoa.light_system_folder"
ROOTS = {FOLDER_KEY: "Water System", LIGHT_KEY: "Light System"}
ACCOUNT_KEY = "hoa.google_account"


def place(asset: dict) -> tuple[str, str, str | None]:
    """`(root setting, subfolder, asset folder or None)`; `ValueError` for an asset with no place."""
    kind = asset.get("type")
    if kind in ("valve", "hydrant"):
        return FOLDER_KEY, "Main", asset["id"]
    if asset.get("id") in ("WELL-A1", "WELL-A2"):
        return FOLDER_KEY, f"Well {asset['id'][-2:]}", None
    if kind == "tank":
        return FOLDER_KEY, "Cistern", None
    if kind == "booster":
        return FOLDER_KEY, "Submarine", None
    if kind in ("irrigation", "irrline"):
        return FOLDER_KEY, "Irrigation", None
    if kind == "light":
        return LIGHT_KEY, asset["id"], None
    raise ValueError(f"{asset.get('id')} ({kind}) has no attachment folder.")


def _asset(connection, ident: object) -> dict:
    if not isinstance(ident, str) or not ident:
        raise ValueError("Name the asset by its id.")
    from . import hoa_screen

    found = hoa_screen._geojson(hoa_screen._paths(hoa_screen.checkout(connection)[1])["assets"], hoa_screen.ASSET_KEYS,
                                "assets")
    if found.get("error"):
        raise LookupError(f"The asset map was not read: {found['error']}")
    for asset in found["features"]:
        if asset["id"] == ident:
            return asset
    raise ValueError(f"No asset {ident} on the map.")


def _hoa_place(asset: dict) -> tuple[str, list, list]:
    key, sub, own = place(asset)
    return key, [sub], [own] if own else []


HOA = Site(roots=ROOTS, account=ACCOUNT_KEY, place=_hoa_place, asset=_asset, ident=str, optional=frozenset({LIGHT_KEY}))


def listing(connection, parameters: dict, site: Site | None = None):
    """`GET /api/hoa/attachments?asset=<id>`: `{"asset", "folder", "files"}`, or `(status, {"error"})`."""
    return drive_attach.listing(connection, parameters, site or HOA)


def picture(connection, parameters: dict, site: Site | None = None):
    """`GET /api/hoa/attachments/picture?id=<file id>`: `(200, bytes, mime)` for a picture, else `(status, {"error"})`."""
    return drive_attach.picture(connection, parameters, site or HOA)


def request(values: dict, site: Site | None = None):
    """`POST /api/hoa/attach`'s checks; the write runs on the operator's press only."""
    return drive_attach.request(values, site or HOA)
