"""A plugin's module as the dashboard holds it now, for the tests ported from the core (sd:15830).

The core's tests named `sd_dashboard.hoa_screen` once, at import. A plugin's module is `sd_plugin_pages_<prefix>.lib.<name>`,
and `plugins.install` drops and imports it again for every `Plugged` test, so a name bound at import would be an older
copy than the one a route runs. `live` gives a stand-in that looks the module up on each use: a read, a call and a
`mock.patch.object` all reach the copy the routes hold.
"""

from __future__ import annotations

import importlib
import sys

from tests.test_pages import core_without_ours, entries  # first: it puts the core on the path

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402


class Live:
    def __init__(self, prefix: str, name: str):
        object.__setattr__(self, "_where", (prefix, name))

    def _module(self):
        prefix, name = self._where
        if f"sd_plugin_pages_{prefix}" not in sys.modules:  # no test installed the plugin yet: its package alone
            plugins.load(entries([prefix]), core_without_ours(), v2.TYPES, {})
        return importlib.import_module(f"sd_plugin_pages_{prefix}.{name}")

    def __getattr__(self, attribute):
        return getattr(self._module(), attribute)

    def __setattr__(self, attribute, value):
        setattr(self._module(), attribute, value)

    def __delattr__(self, attribute):
        delattr(self._module(), attribute)


def live(prefix: str, name: str) -> Live:
    """`<prefix>/pages/lib/<name>.py` as it is loaded now."""
    return Live(prefix, f"lib.{name}")
