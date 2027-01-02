"""One model run of a skills command, inside the skills plugin's monthly budget (sd:16879)."""

from __future__ import annotations

import importlib.util
import pathlib
import sys
from typing import Any

import sd_lib

_spec = importlib.util.spec_from_file_location("sd_plugins_shared_claude_text",
                                               pathlib.Path(__file__).resolve().parents[2] / "shared" / "claude_text.py")
claude_text = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(claude_text)


def ask(prompt: str, arguments: list[str], timeout: int) -> dict[str, Any]:
    """The run's JSON result, its `result` a text; `claude_text.Failed` or an `OSError` says why there is none."""
    dashboard = str(sd_lib.BIN_ROOT.parent / "dashboard")
    if dashboard not in sys.path:  # `sd` has the core's commands on its path, not the dashboard, which holds `ask`
        sys.path.append(dashboard)
    return claude_text.reply("skills", prompt, arguments, timeout)
