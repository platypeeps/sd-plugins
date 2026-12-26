"""Home Map attachments (pack sd:8112), the home plugin's own since sd:13691: the Home site of
`shared/drive_attach.py`, the one engine the hoa plugin's `hoa_attach` runs too.

**Home** is that engine's `Site` `HOME`: `home.drive_folder` holds the root folder id
and `home.google_account` the account; an asset's folder is `<kind group>/<asset name> #<id>` (a koi's is under its
pond's, `Other/<pond> #<id>/<koi> #<id>`), each folder made on the first attachment and found by its ` #<id>`.
Unset, an asset lists no folder and an upload names the setting. Its routes are `/api/home/attachments`, `/api/home/attachments/picture` and `/api/home/attach`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

__all__ = ["HOME", "SUFFIXES", "UPLOAD_BYTES", "Site",
           "listing", "picture", "request"]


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

HOME_FOLDER_KEY = "home.drive_folder"
HOME_ACCOUNT_KEY = "home.google_account"
#: Both keys are Settings rows (settings_screen._scalars): no sd config prefix declares home.*.
HOME_SETTINGS = {
    HOME_FOLDER_KEY: ("The Drive folder id that holds Home Map asset folders (pack sd:8112). Unset, the Map and Koi "
                      "list no folder and Upload refuses.", r"[\w-]{10,200}"),
    HOME_ACCOUNT_KEY: ("The Google account workspace-mcp reads Home Map attachments as (pack sd:8112).",
                       r"[^@\s]+@[^@\s]+\.[^@\s]+"),
}
#: The Map's kind groups (sd:8085, home-map.js GROUPS); a kind in none is Other's.
HOME_GROUPS = {"Gas": ("gas-line", "gas-shutoff"), "Water": ("water-line", "water-shutoff"),
               "Sewer": ("sewer-line", "sewer-shutoff"), "Electric": ("electric-line", "electric-shutoff"),
               "Comms": ("comms-line", "comms-shutoff"),
               "Irrigation": ("irrigation-line", "irrigation-valve", "irrigation-zone", "backflow"),
               "Energy": ("solar", "powerwall", "inverter", "ev-charger", "hvac"), "Plants": ("tree", "plant")}


def _own(asset: dict) -> tuple[str, str]:
    """`(name, " #<id>")`: names repeat and change, so the folder is found by its id suffix (decision #49151); a
    renamed asset keeps its old folder name."""
    return asset["name"].strip(), f" #{asset['id']}"


def _home_place(asset: dict) -> tuple[str, list, list]:
    """`Other/<pond> #<id>/<koi> #<id>` for a fish, else `<kind group>/<name> #<id>`; every folder is made on the
    first attachment."""
    if asset["kind"] == "koi":
        return HOME_FOLDER_KEY, [], ["Other", _own(asset["pond"]), _own(asset)]
    group = next((word for word, kinds in HOME_GROUPS.items() if asset["kind"] in kinds), "Other")
    return HOME_FOLDER_KEY, [], [group, _own(asset)]


def _home_asset(connection, ident: object) -> dict:
    from . import home_assets as assets

    if isinstance(ident, str) and ident.isdigit():
        ident = int(ident)
    if type(ident) is not int:
        raise ValueError("Name the asset by its id.")
    try:
        asset = assets.get_asset(connection, ident)
    except assets.AssetRefused as refused:
        raise ValueError(f"No asset {ident} on the map: {refused}.") from None
    if asset["kind"] == "koi":
        # ponytail: the Koi view's one pond (home_koi._pond); a fish names no pond of its own.
        ponds = assets.list_assets(connection, ("pond",))
        if not ponds:
            raise ValueError("A koi files under its pond's folder: add the pond first.")
        asset = {**asset, "pond": ponds[0]}
    return asset


HOME = Site(roots={HOME_FOLDER_KEY: "Home Map"}, account=HOME_ACCOUNT_KEY, place=_home_place, asset=_home_asset, ident=int,
            optional=frozenset({HOME_FOLDER_KEY, HOME_ACCOUNT_KEY}),
            remedy="set {key} in Settings, Dashboard section")


def listing(connection, parameters: dict, site: Site | None = None):
    """`GET /api/home/attachments?asset=<id>`: `{"asset", "folder", "files"}`, or `(status, {"error"})`."""
    return drive_attach.listing(connection, parameters, site or HOME)


def picture(connection, parameters: dict, site: Site | None = None):
    """`GET /api/home/attachments/picture?id=<file id>`: `(200, bytes, mime)` for a picture, else `(status, {"error"})`."""
    return drive_attach.picture(connection, parameters, site or HOME)


def request(values: dict, site: Site | None = None):
    """`POST /api/home/attach`'s checks; the write runs on the operator's press only."""
    return drive_attach.request(values, site or HOME)
