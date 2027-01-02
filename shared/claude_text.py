"""One bounded `claude -p` run whose prompt goes in on stdin, through the core's `realm_sweep.ask` (sd:16139), so the
plugin's budget covers it. The mail, skills and team plugins run it.

`ask` gives a run no stdin, and a prompt in argv shows in the process list. So the prompt is a file in a private folder,
and `claude_stdin.sh` opens it as stdin, removes it and runs claude.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sys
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
    with tempfile.TemporaryDirectory(prefix="sd-claude-", ignore_cleanup_errors=True) as folder:
        code, reason, printed = _ask(Path(folder), plugin, prompt, arguments, timeout)
        if code != 0:
            raise (NotStarted if Path(folder, "prompt").exists() else Failed)(reason)
    # `ask` prints the reply last, in one print: its text, then a newline. A cost it could not record is a print before.
    return printed[-2].rpartition("\n")[0]


def reply(plugin: str, prompt: str, arguments, timeout: int = TIMEOUT) -> dict:
    """The run's JSON result, its `result` a text, for a prompt that asks for no `RESULT:` line: `ask`'s verdict is then
    no answer, and claude's exit 0, which left the file `reply`, is. SIGTERM ends the run before this process."""
    import sd_lib

    with sd_lib.term_ends_group(), tempfile.TemporaryDirectory(prefix="sd-claude-", ignore_cleanup_errors=True) as folder:
        _code, reason, printed = _ask(Path(folder), plugin, prompt, arguments, timeout)
        if printed and printed[0].startswith(f"the {plugin} run's cost"):
            print(printed[0], file=sys.stderr)
        try:
            text = Path(folder, "reply").read_text(encoding="utf-8")
        except FileNotFoundError:
            raise Failed(reason) from None
    try:
        said = json.loads(text)
    except (ValueError, RecursionError):
        said = None
    # A list where the operator's settings turn `verbose` on.
    final = next((each for each in (said if isinstance(said, list) else [said])
                  if isinstance(each, dict) and each.get("type") == "result"), {})
    if final.get("is_error") or not isinstance(final.get("result"), str) or not final["result"].strip():
        raise Failed(f"claude printed no result: {text[-300:]!r}")
    return final


def _ask(folder: Path, plugin: str, prompt: str, arguments, timeout: int) -> tuple[int, str, list[str]]:
    """`ask`'s code and reason, and what it printed."""
    from sd_dashboard import realm_sweep

    printed: list[str] = []
    (folder / "prompt").write_text(prompt, encoding="utf-8")
    try:
        code, reason, _ = realm_sweep.ask([str(COMMAND), *arguments], folder, timeout,
                                          SimpleNamespace(write=printed.append), plugin=plugin)
    except ValueError as error:  # a reply that is not UTF-8: the run was made, so what it did is not known
        raise Failed(f"the reply did not read: {error}") from None
    except BaseException:  # an interruption: `ask` ends the run's group at the timeout alone
        with contextlib.suppress(OSError, ValueError):
            os.killpg(int((folder / "group").read_text()), signal.SIGKILL)
        raise
    return code, reason, printed
