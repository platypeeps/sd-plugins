"""What the skills plugin's tests share (sd:16811): the core they run against, and the plugins' commands before the core's.

The core still carries its own `sd_skill*`, `sd_votes` and `skills_catalog` until pack sd:16812 drops them. `skills/lib` goes
first on the path, so `import sd_skill` is the plugin's; `ours` refuses a module that came from anywhere else. `sd` runs the
core's own parser on the plugins' modules, as sd:16812 wires it, with the core's library copies out of reach.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_pages import PACK, ROOT

PLUGIN = ROOT / "skills"
LIB = PLUGIN / "lib"
HOA_LIB = ROOT / "hoa" / "lib"

for folder in map(str, (PACK / "lib" / "sd_pack", LIB)):
    while folder in sys.path:
        sys.path.remove(folder)
    sys.path.insert(0, folder)
# The core dashboard's test helpers the page tests build on (`BrowserSession`, `ScreenCase`), as tests/mail_support.py does.
if str(PACK / "dashboard" / "tests") not in sys.path:
    sys.path.append(str(PACK / "dashboard" / "tests"))

from sd_dashboard import pack_module  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402
from tests.research_support import core_test  # noqa: E402

#: The core's plugin commands.
HOST = pack_module("sd_main_plugin")

clean_env = core_test("clean_env")
GIT_ISOLATION, clean_environment = clean_env.GIT_ISOLATION, clean_env.clean_environment


def setUpModule() -> None:
    """Imported by each ported module: a scratch home and no git config, as the core's `tests/__init__.py` gives them, so a
    default path reads no live database. Both config folders a test runs on, this process's and `clean_environment`'s, name
    the two plugins: the core looks up their modules there (sd:16848)."""
    home = unittest.enterModuleContext(tempfile.TemporaryDirectory())
    unittest.enterModuleContext(mock.patch.dict(os.environ, {
        **GIT_ISOLATION, "HOME": home, "XDG_CONFIG_HOME": f"{home}/.config", "XDG_DATA_HOME": f"{home}/.local/share",
        "XDG_STATE_HOME": f"{home}/.local/state"}))
    for folder in (f"{home}/.config", clean_env.home()):
        config = Path(folder, "sd-ai-command-pack", "config.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"plugins": [str(PLUGIN), str(HOA_LIB.parent)]}))
        unittest.addModuleCleanup(config.unlink, missing_ok=True)


#: `bin/sd` once sd:16812 lands: the plugins' modules answer, and the core's `skills_catalog` and `votes` are gone.
SD = f"""import sys
sys.path[:1] = {[str(LIB), str(HOA_LIB), str(PACK / 'bin'), str(PACK / 'lib' / 'sd_pack')]!r}
sys.modules["sd_db.skills_catalog"] = sys.modules["sd_db.votes"] = None
import sd_python
from sd_main import piped_main
code = piped_main()
stray = [name for name, module in sys.modules.items() if name.startswith(("sd_skill", "sd_votes"))
         and not module.__file__.startswith({str(ROOT)!r})]
sys.exit(f"the core's copy answered: {{stray}}" if stray else code)
"""


def sd(*args: str, core: bool = False, **options) -> subprocess.CompletedProcess:
    """`sd <args>` on the plugins' modules, or with `core` the core's own `bin/sd`, in a clean environment."""
    options.setdefault("env", clean_environment())
    return subprocess.run([sys.executable, *([str(PACK / "bin" / "sd")] if core else ["-c", SD]), *args],
                          capture_output=True, text=True, check=False, timeout=120, **options)


def stand_in(case: unittest.TestCase, database: Path, reply: str) -> Path:
    """A folder with a `claude` that prints the file `reply` and exits with `code`, for the core's own `ask` on `database`;
    it keeps each run's argv and stdin there."""
    import sd_db

    folder, real = Path(case.enterContext(tempfile.TemporaryDirectory())), sd_db.connect
    (folder / "reply").write_text(reply, encoding="utf-8")
    (folder / "code").write_text("0")
    claude = folder / "claude"
    claude.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{folder}/argv"\ncat > "{folder}/stdin"\ncat "{folder}/reply"\n'
                      f'exit "$(cat "{folder}/code")"\n')
    claude.chmod(0o755)
    case.enterContext(mock.patch.dict(os.environ, {"CLAUDE_BIN": str(claude)}))
    case.enterContext(mock.patch.object(sd_db, "connect", lambda path=None, **options: real(path or database, **options)))
    return folder


def skills_off(*more: Path) -> None:
    """The dashboard with the pack's other built-in plugins and no Skills page, and the plugins of the folders `more`."""
    plugins.install([HOST.describe(root) for root in (*(root for prefix, root in HOST.shipped().items() if prefix != "skills"), *more)])


def with_skills(case: unittest.TestCase) -> None:
    """The same with this plugin registered, its entry as `sd plugin list` gives it."""
    case.addCleanup(plugins.install, [])
    skills_off(PLUGIN)
    case.assertEqual(plugins.SKIPPED, [])


def ours(name: str):
    """The module `name`, when its file is the plugin's; an `AssertionError` naming where it came from otherwise."""
    if sys.path[0] != str(LIB):  # a support module imported later put the core's folder before it
        sys.path.insert(0, str(LIB))
    module = importlib.import_module(name)
    if PLUGIN not in Path(module.__file__).resolve().parents:
        raise AssertionError(f"{name} came from {module.__file__}, not the skills plugin")
    return module
