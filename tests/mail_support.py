"""What the mail plugin's tests share (sd:15142): its `lib/` on the path, as the core's `pack_module` puts it there."""

from __future__ import annotations

import sys

from tests.test_pages import PACK, ROOT

PLUGIN = ROOT / "mail"
LIB = PLUGIN / "lib"

# The core dashboard's test helpers the ported tests build on (`ScreenCase`), as tests/research_support.py does.
for folder in map(str, (LIB, PACK / "dashboard" / "tests")):
    if folder not in sys.path:
        sys.path.append(folder)
