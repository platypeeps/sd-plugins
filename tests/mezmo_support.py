"""What the Mezmo plugin's tests share (sd:15772): the plugin loaded beside the core, as tests/research_support.py loads
the research plugin, whose experiments and Import to Slides it took over.

Each `plugins.load` imports the page's package anew, so a module a test bound at import goes stale under the next
load. `screens.<name>` is the `lib/` module of the load `loaded()` keeps, `page()` is `mezmo.py` of that load, and
`Plugged` serves that same load.
"""

from __future__ import annotations

import importlib
import sys
from unittest import mock

from tests.research_support import PACK  # noqa: F401 - first: it puts the core and its test helpers on the path
from tests.test_pages import ROOT, core_without_ours

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402

PLUGIN = ROOT / "mezmo"
#: `sd plugin list --json`'s entry for the Mezmo plugin.
ENTRY = {"prefix": "mezmo", "root": str(PLUGIN), "readable": True, "pages": str(PLUGIN / "pages")}
PACKAGE = "sd_plugin_pages_mezmo"
_LOADED: dict = {}


def loaded():
    """`plugins.load`'s pages, assets and HTML for this plugin, beside the core; loaded again only when another load
    replaced the package."""
    package = sys.modules.get(PACKAGE)
    if package is None or _LOADED.get("package") is not package:
        core_assets = {name: kind for name, kind in v2.ASSETS.items() if name not in v2.PLUGIN_ASSETS}
        pages, assets, html, _, skipped = plugins.load([ENTRY], core_without_ours(), v2.TYPES, core_assets)
        if skipped:
            raise AssertionError(f"the Mezmo page did not load: {skipped}")
        _LOADED.update(package=sys.modules[PACKAGE], parts=(pages, assets, html))
    return _LOADED["parts"]


def page():
    """`mezmo/pages/mezmo.py` of the load `loaded()` keeps."""
    loaded()
    return importlib.import_module(f"{PACKAGE}.mezmo")


class _Screens:
    """The page's `lib/` modules, from the load `loaded()` keeps: `screens.experiments`."""

    def __getattr__(self, name):
        loaded()
        return importlib.import_module(f"{PACKAGE}.lib.{name}")


screens = _Screens()


class Plugged:
    """Put before the core's `BrowserSession`: its server with the Mezmo plugin's page."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(v2, "CORE", core_without_ours()))
        self.addCleanup(plugins.install, [])
        v2.extend(*loaded())
