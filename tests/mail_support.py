"""What the mail plugin's tests share (sd:15142): its `lib/` on the path, as the core's `pack_module` puts it there."""

from __future__ import annotations

import sys

from contextlib import contextmanager
from unittest import mock

from tests.test_pages import PACK, ROOT

from sd_dashboard import places
from sd_dashboard.v2 import plugins

PLUGIN = ROOT / "mail"
LIB = PLUGIN / "lib"

# The core dashboard's test helpers the ported tests build on (`ScreenCase`), as tests/research_support.py does.
for folder in map(str, (LIB, PACK / "dashboard" / "tests")):
    if folder not in sys.path:
        sys.path.append(folder)


@contextmanager
def areas(**types: str):
    """The areas the loaded plugins have, id to type (sd:16133), as `places.area_types` gives them; the dict, to change."""
    with mock.patch.object(plugins, "LOADED", [{"prefix": "example"}]), mock.patch.object(plugins, "SKIPPED", []), \
            mock.patch.object(places, "area_types", lambda: types):
        yield types
