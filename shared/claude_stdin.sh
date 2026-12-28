#!/bin/sh
# The command `claude_text.run` gives `realm_sweep.ask`: claude, with the file `prompt` of its folder as stdin. The file
# goes first, so one still there says that no run started.
# launchd gives the dashboard 256 open files, and claude aborts below its need; launchd's PATH lacks ~/.local/bin.
ulimit -S -n 65536 2>/dev/null
exec < prompt && rm prompt || exit 127
exec "${CLAUDE_BIN:-$(command -v claude || echo "$HOME/.local/bin/claude")}" "$@"
