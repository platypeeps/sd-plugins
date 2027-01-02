#!/bin/sh
# The command `claude_text` gives `realm_sweep.ask`: claude, with the file `prompt` of its folder as stdin. The file
# goes first, so one still there says that no run started. `group` holds the run's process group, for an interruption;
# `reply` is what claude printed, there only once claude exited 0.
# launchd gives the dashboard 256 open files, and claude aborts below its need; launchd's PATH lacks ~/.local/bin.
ulimit -S -n 65536 2>/dev/null
echo $$ > group
exec < prompt && rm prompt || exit 127
"${CLAUDE_BIN:-$(command -v claude || echo "$HOME/.local/bin/claude")}" "$@" > partial
code=$?
cat partial
[ $code -ne 0 ] || mv partial reply
exit $code
