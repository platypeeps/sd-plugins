"""One bounded `claude -p` run whose prompt goes in on stdin, through the core's `realm_sweep.ask` (sd:16139), so the
plugin's budget covers it. The mail and team plugins run it.

`ask` gives a run no stdin, and a prompt in argv shows in the process list. So the prompt is a file in a private folder,
and `claude_stdin.sh` opens it as stdin, removes it and becomes claude.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace

COMMAND = Path(__file__).resolve().with_name("claude_stdin.sh")
TIMEOUT = 120


class Failed(RuntimeError):
    """The run gave no `RESULT: ok`: its own `RESULT: failed, <why>`, or why there is none."""


class NotStarted(Failed):
    """No model read the prompt: the plugin's budget is spent or did not read, or the command did not start."""


def run(plugin: str, prompt: str, arguments, timeout: int = TIMEOUT) -> str:
    """The reply before its last line, `RESULT: ok`, which the prompt asks for."""
    from sd_dashboard import realm_sweep

    printed: list[str] = []
    out = SimpleNamespace(write=printed.append)
    with tempfile.TemporaryDirectory(prefix="sd-claude-", ignore_cleanup_errors=True) as folder:
        asked = Path(folder, "prompt")
        asked.write_text(prompt, encoding="utf-8")
        try:
            code, reason, _ = realm_sweep.ask([str(COMMAND), *arguments], Path(folder), timeout, out, plugin=plugin)
        except ValueError as error:  # a reply that is not UTF-8: the run was made, so what it did is not known
            raise Failed(f"the reply did not read: {error}") from None
        if code != realm_sweep.EXIT_OK:
            raise (NotStarted if asked.exists() else Failed)(reason)
    # `ask` prints the reply last, in one print: its text, then a newline. A cost it could not record is a print before.
    return printed[-2].rpartition("\n")[0]
