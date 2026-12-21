"""What the research plugin's tests share (sd:15111): the core they run against, and the plugin's engine first.

The core still carries its own `sd_research_*` copies until sd-workflow sd:13594 drops them. The plugin's `lib/` goes
first on the path, before the core's `lib/sd_pack/` (where `sd_lib` sits), so `import sd_research_publish` is the
plugin's; `ours` refuses a module that came from anywhere else. `SD_PACK` names the core for `sd-research-kit` and
every child the tests start, as the dashboard's deck runner names it.

Each `plugins.load` imports the page's package anew, so a module a test bound at import goes stale under the next
load. `screens.<name>` is the screen module of the load `loaded()` keeps, and `Plugged` serves that same load.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

from unittest import mock

from tests.test_pages import PACK, ROOT, core_without_ours

PLUGIN = ROOT / "research"
LIB = PLUGIN / "lib"
KIT = PLUGIN / "bin" / "sd-research-kit"

os.environ["SD_PACK"] = str(PACK)
for folder in map(str, (LIB, PACK / "lib" / "sd_pack")):
    while folder in sys.path:
        sys.path.remove(folder)
sys.path[:0] = [str(LIB), str(PACK / "lib" / "sd_pack")]
# The core dashboard's test helpers the page tests build on (`BrowserSession`, `ScreenCase`), as test_cutover.py does.
if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))


def core_test(name: str):
    """The core's `tests/<name>.py`, by path: this repository's `tests` package is not the core's. One of them puts the
    core's `tests/` first on `sys.path`, where its `sd_db/` would hide the library's, so the path is put back."""
    spec = importlib.util.spec_from_file_location(f"sd_core_tests_{name}", PACK / "tests" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "path", [*sys.path]):
        spec.loader.exec_module(module)
    return module


clean_environment = core_test("clean_env").clean_environment


def ours(module):
    """`module`, when its file is the plugin's; an `AssertionError` naming where it came from otherwise."""
    where = Path(module.__file__).resolve()
    if PLUGIN not in where.parents:
        raise AssertionError(f"{module.__name__} came from {where}, not the research plugin")
    return module


def foreign() -> list[str]:
    """Each `sd_research_*` module this process loaded from outside the plugin: the core's copy answered."""
    return sorted(name for name, module in list(sys.modules.items())
                  if name.startswith("sd_research") and getattr(module, "__file__", None)
                  and PLUGIN not in Path(module.__file__).resolve().parents)


from sd_dashboard import v2  # noqa: E402 - on the path once tests.test_pages ran
from sd_dashboard.v2 import plugins  # noqa: E402

#: `sd plugin list --json`'s entry for the research plugin.
ENTRY = {"prefix": "research", "root": str(PLUGIN), "readable": True, "pages": str(PLUGIN / "pages")}
PACKAGE = "sd_plugin_pages_research"
_LOADED: dict = {}


def loaded():
    """`plugins.load`'s pages, assets and HTML for this plugin, beside the core without its own Research page; loaded
    again only when another load replaced the package."""
    package = sys.modules.get(PACKAGE)
    if package is None or _LOADED.get("package") is not package:
        core_assets = {name: kind for name, kind in v2.ASSETS.items() if name not in v2.PLUGIN_ASSETS}
        pages, assets, html, _, skipped = plugins.load([ENTRY], core_without_ours(), v2.TYPES, core_assets)
        if skipped:
            raise AssertionError(f"the research page did not load: {skipped}")
        _LOADED.update(package=sys.modules[PACKAGE], parts=(pages, assets, html))
    return _LOADED["parts"]


class _Screens:
    """The page's `lib/` modules, from the load `loaded()` keeps: `screens.research_screen`."""

    def __getattr__(self, name):
        loaded()
        return importlib.import_module(f"{PACKAGE}.lib.{name}")


screens = _Screens()


class Plugged:
    """Put before the core's `BrowserSession`: its server without the core's Research page, with the plugin's, as
    tests/test_cutover.py serves HOA and Home."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(v2, "CORE", core_without_ours()))
        self.addCleanup(plugins.install, [])
        v2.extend(*loaded())
