#!/bin/sh
# The command `hoa_download.login` gives `realm_sweep.ask`, which reads a reply only at its end. The session's events go
# to the file `events` as they come, for the login wait; its errors to `errors`; its exit code to `code`, which a
# stopped run does not write. The last event, the result, goes to `ask`, which reads the run's cost there.
# No CLAUDE_CODE_OAUTH_TOKEN: the setup token's user:inference scope disables Claude in Chrome, so claude signs in from
# the keychain (pack sd:7750).
unset CLAUDE_CODE_OAUTH_TOKEN
[ "$1" = --output-format ] && shift 2  # what `ask` adds; the session names its own
{ "$@" 2>errors; echo $? >code; } | tee events | tail -n 1
exit "$(cat code)"
