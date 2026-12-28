---
title: LaunchDarkly plugin: feature flags in the dashboard, read-only first, one pressed flip last
created: 2026-12-26
item: sd:15926
---

# Design: launchdarkly-plugin

On 2026-12-26 the operator asked for a LaunchDarkly plugin that fits the framework's own pages: on-call, the dark landings, Today, Activity, Tickets, the health views and Messages.
This page is the plan. It holds no code.
A path that starts with "pack" is in the sd-workflow repository, read at its commit c3656f60d. Other paths are this repository's, at commit f74cfc1.
The service's facts come from its public pages, read on 2026-12-26. Each fact names its page by a label of the Sources table.
No call went to the service, and no token was read.

Two rulings of the operator bind this page (sd:15926, 2026-12-26):

1. **Read and write.** The dashboard can change a flag after the operator's press, one press per action.
   Every view is read-only by default. No job, builder, model run or schedule flips a flag.
   A production flip shows the flag, the environment, from and to, and asks before it sends.
   Every flip is a journal command with who, when and the service's answer.
2. **The hub holds the tokens and makes the calls.** With it, the lead's ruling: two tokens.
   A read-only one serves every read and scheduled job. A writing one serves the flip action alone.
   A machine with no writing token shows a flip as drafted text with a link.
   No token value sits in a setting row, a file, a log or a command line.

## Problem

The operator's team keeps feature flags in LaunchDarkly. The dashboard knows nothing about them.

- During an incident the operator opens the service's own page to ask "which flag changed just before this".
- A train that lands dark in a team repository has a flag as its switch. Its state is a hand-written note on the train's item (the pack's preview-mode design record, pack sd:15925, A hosted flag service).
- A flag that is on for everyone for months is code to delete. No page lists it beside the operator's other debt.
- Turning one flag off in an incident takes a second tool, a search and a login.

How often each happens is not measured.

## Approach

One plugin, `ld/`, prefix `ld`, named Flags, with one page at `/ld` and five views: Flags, Changes, Health, Trains and Incident.
It is made as the other plugins are: a manifest with `config` keys, one page module that defines `PAGE`, and its code in `pages/lib/`
(pack `docs/plugins.md`; `calendar/pages/calendar.py`; `README.md`, Layout).

One command, `ld/bin/sd-ld`, has one verb, `sync` (manifest `bin`, as `research/sd-plugin.json`).
A `local-cron-jobs` job file in the hub's config folder runs it every 10 minutes. It reads; it has no verb that writes to the service.

Options weighed, the recommended first:

1. **A stored copy, read by one job; live reads only where minutes matter.** Every view reads rows of the workflow database, so it works on every machine and costs no call per page read. The Incident view and the flip read live, on the hub.
2. **Every view reads live.** No rows to keep. Cost: each page read spends calls of a limit the whole account shares [S1], a satellite shows nothing, and no event exists for Today or Activity.
3. **A webhook from the service.** Changes arrive at once. Cost: an address the service can reach, which the hub does not have and should not get.

The plugin reads a flag's settings. It never evaluates a flag for a user, and it holds no SDK key: an SDK key cannot call the REST API [S1].

### The service's interface

Every fact below is from the page its label names. "Not verified" marks what no page said.

| Need | Call | Facts | Page |
| --- | --- | --- | --- |
| The flags of a project | `GET /api/v2/flags/{projectKey}` | `env` adds one environment's settings and may repeat. `limit` and `offset` page; `_links` holds `first`, `prev`, `next` and `last`, each absent when its page is. `summary` true, the default, leaves out rules and targets. `filter` takes `state:live`, `type:temporary` and more. Answers 200, 400, 401, 403, 404 or 429. The answer holds `items` and `totalCount`. | S2 |
| One flag's state per environment | `GET /api/v2/flags/{projectKey}/{featureFlagKey}` | All environments by default; `env` narrows. Each entry of `environments` holds `on`, `version`, `lastModified` and `archived`. | S3 |
| Whether code still asks for a flag | `GET /api/v2/flag-statuses/{projectKey}/{environmentKey}` | Each flag has a `name` of `new`, `active`, `inactive` or `launched`, and `lastRequested`. `inactive`: created more than seven days ago and not requested for seven days. `launched`: requested, on, one variation served, no change for seven days. | S4 |
| Flag changes in a time window | `GET /api/v2/auditlog` | `after` and `before` are Unix times in milliseconds. `limit` is 1 to 20, default 10. `spec` filters by a resource specifier; `q` searches text. An entry holds `date`, `kind`, `name`, `title`, `titleVerb`, `shortDescription`, `comment`, `accesses` (each an `action` and a `resource`), and `member`, `token` or `app` for who. Answers 200, 400, 401, 403 or 429. | S6, S12 |
| Turn a flag on or off in one environment | `PATCH /api/v2/flags/{projectKey}/{featureFlagKey}` | A semantic patch. The header is `Content-Type: application/json; domain-model=launchdarkly.semanticpatch`; without it the body reads as a JSON patch and answers 400. The body is `{"environmentKey": "<key>", "instructions": [{"kind": "turnFlagOff"}], "comment": "<text>"}`, or `turnFlagOn`. All instructions apply or none. A flag already in the asked state is left unchanged, and the call succeeds. Answers 200, 400, 401, 404, 405, 409 or 429. | S1, S5 |

More facts the design rests on:

- **Authentication.** The `Authorization` header holds the access token itself [S1]. The API speaks HTTPS, TLS 1.2 or later [S1].
- **Version.** `LD-API-Version: 20240415` on a request pins the version [S1]. The client sends it on every call.
  Not verified: that 20240415 is the newest version. It is the newest that the overview page names.
- **Approvals.** A change in an environment that requires approvals fails with a 405 [S5].
- **Conflicts.** A change that would make a pending scheduled change or approval request fail answers 400, unless `ignoreConflicts=true` [S5]. The plugin never sends that parameter. A 409 means a concurrent request [S1].
- **Dry run.** `dryRun=true` validates a patch and does not persist it [S5]. The plugin does not use it: the reread before the call does that work.
- **Errors.** An error is `{"code", "message", "id"}` [S1].
- **Rate limits.** A limited call answers 429. Three limits exist: one per account, one per route and one per token, each over ten seconds.
  The headers are `X-Ratelimit-Global-Remaining`, `X-Ratelimit-Route-Remaining`, `X-Ratelimit-Auth-Token-Remaining` and `X-Ratelimit-Reset`, in epoch milliseconds.
  A header shows only when its limit was applied. Some routes also limit by address and answer with `Retry-After` [S1].
  Not verified: any number. The pages name none.
- **Tokens.** A token is personal or a service token. A personal token never does more than its member, and it shrinks when the member's role does.
  A service token's permissions are fixed at its creation, never exceed its creator's, and service tokens are on select plans only.
  A token's role is Reader, Writer, Admin or Owner, a custom role, or an inline policy for that token alone; the last two need a subscription with custom roles [S7].
  The service shows a token's whole value at creation or reset only, and its last four characters after [S12].
- **Scopes.** A policy denies what it does not allow [S10]. A flag is `proj/<project>:env/<environment>:flag/<flag>`, and a specifier without `:env/` does not parse [S8, S9].
  The action `updateOn` is "Toggle a flag's targeting on or off" [S8]. A new role sees nothing until it allows `viewProject` [S8].
- **History.** The change history is the audit log of the API. On some plans it holds 30 days [S11].

Not verified, and what the design does about each:

- The largest `limit` of the flag list. The parameter table says the default is 20; the page's text says the call returns all flags by default [S2]. The reader sends `limit=50`, follows `next` until it is absent, and compares the rows read with `totalCount`. A count that differs is a partial read.
- How the audit log pages. Its answer has `_links`, and no page names a `next` there [S6]. The reader pages by `before`: the oldest `date` of the last page.
- Whether `spec` takes a wildcard such as `proj/<project>:env/*:flag/*` in the audit log's filter [S6, S9]. If not, the reader filters each entry's `accesses` itself.
- Which action lets a token read the audit log and the flag statuses. Slice 2 reads the role pages again before it names the reader role.
- What the base roles Reader and Writer may do. The token page names them and does not list their actions [S7].
- What an entry holds when a token made the change: `token` has a `name` and no member [S12]. Whether `member` is then absent is not said.

### The tokens

Two tokens, each named and never held:

| Token | Used by | Role asked of the account's admin |
| --- | --- | --- |
| Reading | The job, every view's live read, the reread before a flip | A custom role or inline policy that allows `viewProject` on the named projects and no action that changes anything. Without custom roles in the plan: the base role Reader. |
| Writing | The flip action alone | A custom role or inline policy that allows `updateOn` on `proj/<project>:env/<environment>:flag/*` for the named projects and environments, plus `viewProject`. Without custom roles in the plan: no writing token, and every flip is a draft. |

Ruled (ruling 3): this table is the ask. Asking the account's admin is the operator's own step, and the plugin runs read-only until the answer.
The base role Writer is not asked for: it could change rules and targets, and delete a flag.

Two environment variables name them: `SD_LD_READ_TOKEN` and `SD_LD_WRITE_TOKEN`. The names are fixed, so the job can drop the second one before it reads any setting.
A process that has the variable uses it.

The installed dashboard has neither variable. Its launchd environment passes a fixed list of eight variables (pack `dashboard/sd_dashboard/runtime.py`, `PASSED_THROUGH`), and a launchd file that held a token would be a file with its value.
So where the variable is absent, the pack's secret reader reads the secret that `ld.read_secret` or `ld.write_secret` names, as the printer's key is read (`source:print/pages/print.py::_key`).
A setting holds a secret's name, never its value. The job resolves the reading token the same way. Ruled so (ruling 1).

- The reading token may stay in the dashboard's memory, as the printer's key does. A 401 drops it.
- The writing token is read at one place, for one request, and is not kept: `pages/lib/ld_flip.py`, function `_writing_token`, called by that module's `_send` alone.
- `sd-ld` removes `SD_LD_WRITE_TOKEN` from its own environment in its first statement, before it imports plugin code. A shell profile that exports it by mistake then gives the job nothing.
- The writing variable is exported in no shell profile. A session's shell on the hub would hold it otherwise.
- The request goes from the dashboard's own process, so no argument list holds a token. The client builds an error's text from the status and the service's `code` and `message`, never from a header.

**No code path other than the pressed flip action can reach the writing token.** The enumerating test of the test plan holds that line.

### Settings

Settings, Plugins, Flags lists these. None is a token's value.

| Key | Holds | Unset |
| --- | --- | --- |
| `ld.projects` | The project keys to read, comma-separated | The plugin is off: no call, no row |
| `ld.environments` | The environment keys to read, comma-separated, in display order | The plugin is off |
| `ld.production` | The environment keys that are production | Every environment counts as production |
| `ld.read_secret`, `ld.write_secret` | The names of the two vault secrets, for a process with no variable. Each key's description names its variable, `SD_LD_READ_TOKEN` or `SD_LD_WRITE_TOKEN`, so Settings shows both names. | That process has no token |
| `ld.flip` | `on` allows the Flip control on the hub | No Flip control anywhere; a flip is a draft |
| `ld.area` | The id of the area that owns the account | The page lists under Plugins, and its rows are Personal |
| `ld.stale_days`, `ld.debt_days` | The N of the two health rules and of cleanup debt | 30 and 30 |
| `ld.notify` | The environment keys whose on and off changes go to the operator's channels | None go |
| `ld.ticket_pattern` | A regex for a ticket key in a flag's key, name, tags or description | No ticket link |
| `ld.switches`, a `Setting` row with `lines` | The repository-to-flag map, one train per line: `repo=<owner/name> item=<id> project=<key> flag=<key>` | No train has a flag |

A value must match its key's `pattern`. A line of `ld.switches` without all four fields does not save (`problems`, pack `dashboard/sd_dashboard/v2/pages/__init__.py`, `Setting`).
No key holds the service's address. It is the constant `https://app.launchdarkly.com`, so no setting can send a token to another host. A test passes its own transport.

### Off, and the three levels of on

1. **Install.** The plugin loads after `sd plugin add <checkout>/ld` and a restart. Nothing installs it by default.
2. **Read.** With `ld.projects` and `ld.environments` set and a reading token on the hub, the job reads and the views fill.
3. **Flip.** With `ld.flip` on, a writing secret named, and the dashboard on the hub, the Flip control shows. Else the same press opens a draft.

With the plugin off, every read answers `unset` with the key to set (pack `docs/plugins.md`, Read state), the job exits 0 with no call, and no shared page gains a row.

### Where it fits

Each part names what the operator sees, what is read, how often, and what is skipped when the plugin is off.
Four parts need a change outside this repository. "What needs the pack" lists them once.

**On-call.**
The Incident view takes a time: `/ld?at=<ISO time>&minutes=<n>#view=incident`. It lists the flag changes in the window before that time, per environment, newest first, production first.
Each row holds the flag, the environment, what changed, who and when, and the minutes before the incident began. A change of `on` is marked: it is the likely cause.
The view reads live on the hub: one audit log read for the window, 20 entries a page, 10 pages at most, with the reading token. Past 10 pages it says "partly read" and the time it reached.
Off the hub it reads the stored changes and says how old they are. The window is 120 minutes unless the address says otherwise; the view offers 30 minutes, 2 hours and 24 hours.
Each row has one action, "Turn off". It opens the same dialog as every flip. With no writing token it is a draft: the change in words, the link to the flag in the service, and one chat line to copy.
Code builds both texts. No model runs, and the plugin sends no chat message.

The on-call plugin is in a private repository that this design did not open. What the public code shows of it: its page is a sub-entry of Today (pack `dashboard/sd_dashboard/v2/pages/__init__.py`, `Area`), and it drafts a chat message with one bounded model run (`docs/work/2026-12-25-team-plugin/design.md`, The ways out).
No hook or item kind for an incident is public. So this plugin offers the address above and one read, `GET /api/ld/window?at=&minutes=`, and the on-call page links an incident's start time to it.
That link is one line in the on-call plugin, filed as an item of its own repository. Ruled (ruling 6): the link is how the two meet, and they share no data.
Skipped when off: the link opens a page that says "Not set up"; the on-call page is unchanged.

**Dark landings.**
In a team repository the switch of a train is the team's own flag, and only where the operator names it (the preview-mode design record, pack sd:15925, Team and upstream repositories).
`ld.switches` is that naming: one line ties a repository and a train's item to one flag.
The Trains view lists each line with the flag's state per environment, its last change, and a link to the item. It replaces the hand-written note on the item.
The plugin is the reader of that switch. It reads the stored rows, so it costs no call.
The local setting row stays the default: `preview_on` reads `sd.preview` and `SD_PREVIEW` for every pack reader, and this plugin does not change it.
Pack code never asks the service whether a train is on: product code evaluates its own flag, and a failed read there must stay unknown.
"Turn on for everyone" of such a train is the flip of its flag in a production environment, with the dialog of every flip.
Skipped when off: the item's page shows what it shows today.

**Today and Activity.**
A flag change is an event with who and when: `{id, k: "flag", at, s, what, detail, who, url}`. A change in a production environment is `caution`; others are `ok`.
Activity draws five kinds today, from the pack's own records (pack `dashboard/sd_dashboard/activity_screen.py`, `KINDS`). No plugin can add one.
Today's Timeline reads the same route with `?range=7d` (pack `dashboard/sd_dashboard/v2/pages/activity.py`). So one hook serves both pages.
Until the pack has it, two things already work: the plugin's own Changes view, and the flip itself, which is a journal command and so a `command` event with its principal.
Read: the stored change rows. How often: the job's 10 minutes. Skipped when off: no event.

**Tickets and Tasks.**
`Page(issues=fn)` adds rows to "Your tickets" (pack `docs/plugins.md`, Where a page appears). The plugin adds one row per flag that is cleanup debt:

- `launched` in every production environment, by the service's own status, with no change for `ld.debt_days` days; or
- off in every read environment with no change for `ld.debt_days` days.

A row is `{key, title, tracker: "launchdarkly", ref, url, state, reason, updated_at}`. `reason` says which rule and since when. Only flags marked temporary count; a permanent flag is a setting, not debt.
A flag links to its item or ticket in the Flags view: a line of `ld.switches` gives the item, and `ld.ticket_pattern` finds a ticket key in the flag's key, name, tags or description.
The plugin files no item by itself (ruling 9).
Read: the stored flag rows. Skipped when off: no row.

**Machines and Jobs, the Fleet group's health views.**
What already works there, with no hook: the job is a launchd job, so Jobs lists its runs, and a failed run is a job alert.
The two findings show in the plugin's Health view, and in the page's rail badge (`Page.count`, `attention`):

- **Stale.** A flag whose status is `inactive` in every read environment, and whose `lastRequested` is older than `ld.stale_days` days or absent.
- **Differs.** A flag whose `on` differs between two read environments for more than `ld.stale_days` days. The list call's `compare` is gone in the pinned version [S2], so the plugin compares the rows itself.

The pack's Health page has no hook for a plugin's rows (pack `dashboard/sd_dashboard/health_screen.py`, `_plugin_rows`, lists only a plugin that failed to load). Ruled (ruling 8): none is asked for, and health stays in the plugin's view and badge.
Read: the stored rows. Skipped when off: no badge.

**Messages.**
Opt-in by `ld.notify`. For each new on or off change in a listed environment, the job runs `sd notify <title> <body> --key ld:change:<entry id>:<project>:<flag>` once.
It goes through the operator's channels, and Activity lists it as a `notify` event (pack `lib/sd_pack/sd_notify.py`, `notify_operator`). The key sends it once.
The title is "A flag changed in <environment>". The body is a link to the Changes view. It holds no flag key and no name (ruling 5).
A row on the Messages page is not offered: a message's source is `slack` alone (pack `lib/sd_db/messages.py`, `SOURCES`).
Skipped when off or unset: no message.

**The per-plugin filter and the page's place.**
The Area pick of each shared page is the filter: "all areas, your own items or one plugin's" (pack `dashboard/sd_dashboard/v2/static/shell.js`).
A plugin's rows are in the area of the entry its page sits under (pack `dashboard/sd_dashboard/places.py`, `owner_areas`).
Every plugin here names that entry in code, as `Area("waves", under="Home")`. This one must not: a public repository names no employer's area.
So `ld.area` holds the area's id, and the pack reads a plugin's `area` key as it reads `repos` and `watchers` (pack `docs/plugins.md`, Config keys).
With no value, the page lists under Plugins and its rows are Personal. Ruled so (ruling 7).

**Settings, Plugins.** The table above: the names of the two variables and of the two secrets, the project and environment keys, and the map.
The view also says of each token whether it resolves, as "set" or "not set". A token's value appears nowhere.

### What needs the pack

Each is one item of the pack, filed by the lead. None blocks slices 1 to 4.

| Need | Today | Asked |
| --- | --- | --- |
| Rows of a store | `record_state` writes a `watermark` row per key (pack `lib/sd_db/writes.py`). It is not in the table of names a plugin may import (pack `docs/plugins.md`). | `record_state`, a read by key prefix and a delete by key prefix join that table |
| The page's place by a setting | `Area(under=...)` is a literal in code | The pack reads a plugin's `area` key |
| Events on Activity and Today | Five fixed kinds | One field, `Page(events=fn)`, as `issues` is for Tickets |
| A train's flag on the item's page | The Preview panel is slice 6 of the preview train, not built | A `switch` field on the `preview` declaration, which that design names and does not declare |

### The flip

One route, `POST /api/ld/flip`, and one read before it, `GET /api/ld/flip/preview`. The route is in `Page.commands`, so the execution journal records each press (pack `dashboard/sd_dashboard/command_journal.py`, `Command`).
The plugin sends `turnFlagOn` or `turnFlagOff`, never "toggle": each names the end state, so a call that lands twice changes nothing the second time [S1].

The sequence, from press to answer:

1. **Press.** The operator presses Turn off or Turn on in a row of Flags, Trains or Incident. The row shows the state as last read, and when.
2. **Preview.** The page asks `GET /api/ld/flip/preview?project=&flag=&env=&to=`. On the hub the server reads the flag live, with the reading token.
   It answers the confirmation and one key: a hash of the project, the flag, the environment, from, to and the environment's `version`.
3. **Confirmation.** A dialog shows the flag's key and name, the environment's key and name, **from** and **to**, the time and author of the last change, and the time of this read.
   A production environment is one that `ld.production` names. Its dialog says "production", and Confirm stays off until the operator types the flag's key.
   Any other environment asks with the same dialog and one Confirm (ruling 10).
   With no writing token, `ld.flip` off, or off the hub, the dialog is the draft: the same four facts, the link to the flag in the service, the chat line, and no Confirm.
4. **Send.** Confirm posts `{project, flag, env, to, key, nonce, typed}`. The server makes the nonce, new for each dialog. `typed` is the flag's key as the operator typed it, which production needs.
5. **Refusals before any state.** The server refuses with a 400 or 409 and calls nothing when: the machine is not the hub; `ld.flip` is not `on`; the project or environment is not in the settings; `to` is not `on` or `off`;
   the environment is production and the typed key is missing; or a flip of the same flag and environment is in flight.
6. **Intent.** One row, `ld:flip:<nonce>`, state `sending`, with the subject, the time and who pressed. It is written before any call.
   A row with this nonce already there answers with that row's outcome: a second press of one dialog sends nothing.
7. **Reread.** The server reads the flag again with the reading token.
   If the environment's `version` or `on` differs from the confirmed ones, the flip refuses with a 409: "changed since you read it". The row ends `refused`, and the page shows the new state.
   If `on` already equals `to`, nothing is sent and the row ends `done`: "already off".
8. **Token.** `_writing_token` reads the writing token. With none, the row ends `refused`, and the answer names the variable and the key.
9. **Call.** One PATCH, with the semantic patch header, `environmentKey`, one instruction, and the comment "sd dashboard flip <nonce>". No `ignoreConflicts`. One attempt, 15 seconds, no retry.
10. **Answer.** A 200 whose `environments.<env>.on` equals `to` ends the row `done`, with the new `version`, and updates the stored flag row.
    The journal row ends with exit 0 and "<flag> in <environment>: on to off, version 41 to 42".
11. **Later.** The next job run finds the audit entry with that comment and marks the change as this page's, and settles a press whose end was not recorded.

What the journal records: the principal, the start and end times, the label "Flip flag" with the flag, the environment and `to`, the exit code, and the service's answer as status, `code` and `message`. It records no header and no token.

The other ways a flip ends:

| Case | What happens |
| --- | --- |
| Stale read | Step 7 refuses. Nothing is sent. The page rereads and shows the new state; a new press opens a new dialog with a new key. |
| The service refuses: 400, 401, 403, 404, 405, 409 or 429 | Nothing changed: a semantic patch applies whole or not at all [S1]. The row ends `refused` and the journal row exit 1, with the status and the service's message. A 405 says "this environment requires an approval" and links the flag. A 429 says when the limit resets. A 401 or 403 says that the token was refused. |
| A timeout, a dropped connection, or a 5xx | The outcome is unknown. The row ends `unknown`, and the journal row ends with `UNKNOWN`, not a pass or a fail. The server then rereads once. If `on` equals `to`, the page says "the flag is now off; whether this press did it is not known". If not, it says "not known; read again before you press". |
| A second press of the same dialog | The same nonce: step 6 answers with the first press's outcome. One call at most. |
| A second press while the first is in flight | Step 5 refuses with a 409. |
| A press after an unknown outcome | A new dialog, so a new preview and a live read. If the flag is already in the asked state, nothing is sent. Else the operator confirms again; the instruction names the end state, so an earlier call that lands late does no harm. |
| The dashboard stops between the intent and the answer | The row stays `sending`. A read that finds one older than 90 seconds shows it as `unknown`, and the path above applies. |
| A 200 whose body shows another state | The row ends `unknown`, never `done`. |

## Data kept

All rows are `state` rows of kind `watermark` in the workflow database, one row per key (pack `lib/sd_db/writes.py`, `record_state`). No table is added.

| Key | Body | Written by | Kept |
| --- | --- | --- | --- |
| `ld:flag:<project>:<flag>` | Name, kind, temporary, archived, tags, creation date, the link; per read environment `on`, `version`, `lastModified`, the status name and `lastRequested` | The job; the flip's step 10 | Until a complete read no longer lists the flag |
| `ld:change:<entry id>:<project>:<flag>` | The entry's date, project, environments, flag, actions, short description, comment, who, and the nonce of an own flip | The job | 30 days |
| `ld:changes` | The windows of time still to read, since when each project and environment is read, and the last read's end, state and reason. The history is the account's, so one row serves every project | The job | One row |
| `ld:limit` | When the service's limit resets | The job | One row |
| `ld:read:<project>` | When the last read ended, its state (`read`, `partial`, `down`, `unset`) and reason | The job | One row per project |
| `ld:flip:<nonce>` | The subject, to, when, who pressed, the state and what was said | The flip | 30 days |

"Who" is the member's name as the service gives it, or the token's name. The member's mail address is never stored. The operator ruled it so (ruling 2).
The job deletes a flag's row only after a read whose count matched `totalCount`. A partial read deletes nothing.
The rows hold project, environment and flag keys. They are in the workflow database, never in this repository.

A removal, `sd plugin remove ld`, offers to delete the `ld.*` keys, as it does for the keys of a plugin that was renamed (`README.md`). The rows need one more step.
`sd-ld sync --forget` deletes every `ld:` row and calls nothing; the README says to run it before the removal.
Journal rows of past flips stay: they are the record of what was done.
The two tokens are the service's to revoke. The README says so.

## Non-goals

- No percentage rollout, targeting rule, individual target, prerequisite or variation change. Each needs the flag's rule ids and a diff to confirm; on and off needs neither.
- No experiment, metric, segment or guarded rollout.
- No flag is created, archived, deprecated or deleted. Cleanup debt is a row to act on in the service.
- No approval request is created and none is bypassed. A 405 is shown as a refusal, with the link.
- No scheduled change, and no `ignoreConflicts`: a conflict with someone's pending change is theirs to see first.
- No flip of several flags by one press, and no flip by a job, a schedule, a model run, a session or a rule such as "off when an incident opens".
- No flag is evaluated for a user, and no SDK key is held.
- No webhook from the service, no federal or European instance, and no second flag service behind a provider layer.
- No chat message is sent and no model runs. The chat line is text to copy.
- No change to `preview_on`: pack readers keep the setting row.
- No row on the Messages page, and none on the pack's Health page (ruling 8).

## Failure table

Tests are written by the slice that builds each step. None exists yet.

| Step | State moved | Failure | Recovery | Test |
| --- | --- | --- | --- | --- |
| Any read | none | The plugin is off, or a key is unset | The document says `unset` and the key; no call | `test_with_no_project_set_nothing_is_called_or_stored` |
| Job | none | `ld.projects` and `ld.environments` are set, and another setting stops every read | Nothing is called, the run names the setting and exits 1 | `test_a_ticket_pattern_that_does_not_read_is_named_and_nothing_is_called` |
| Any read | none | No reading token resolves | `unset`, naming the variable and the setting; the reason never holds a value | `test_a_missing_reading_token_names_the_variable_and_no_value` |
| Job: read the flags | `ld:flag:` rows | A page fails, or the count differs from `totalCount` | The rows read are written, none is deleted, `ld:read:` says `partial` and why; the views say "partly read"; the run exits 1 | `test_a_partial_flag_read_deletes_no_row` |
| Job: read the flags | `ld:flag:` rows | The use of an environment's flags does not read, or a flag does not read in full | As above: `partial`, and exit 1 | `test_a_flag_read_that_failed_fails_the_run_whatever_comes_after_it` |
| Job: read the flags | `ld:flag:` rows | The job stops between two pages | Each row is whole; the next run reads again from the first page | `test_a_run_stopped_between_pages_leaves_whole_rows` |
| Job: read the flags | `ld:flag:` rows | A 401 or 403 | No row changes; `ld:read:` says `down` and "the token was refused"; never "no flags" | `test_a_refused_reading_token_is_down_not_empty` |
| Job: read the flags | none | A 429 | The run stops at once, records the reset time, and exits 1 with `partial`. A run before the reset reads nothing and exits 1; the next one after it reads | `test_a_limit_at_any_read_fails_the_run`, `test_a_rate_limit_stops_the_run_and_is_not_retried_in_it` |
| Job: read the changes | `ld:change:` rows, the newest date in `ld:read:` | The job stops after some rows and before the date moves | The next run reads from the old date; a row's key is the entry's id, so nothing doubles | `test_a_run_stopped_before_the_cursor_moves_doubles_no_change` |
| Job: read the changes | `ld:change:` rows | More entries than one run's page bound | The date moves to the oldest gap's edge, the state is `partial`, and the next run goes on from there | `test_a_window_past_the_page_bound_continues_next_run` |
| Job: read the changes | the window in `ld:changes`; stored `ld:change:` rows | A project or an environment is new in the settings, so earlier runs left its changes out | The view says they are not read yet. The next run puts all 30 days back to read and sends no message for them | `test_an_environment_or_a_project_named_later_brings_its_earlier_changes` |
| Job: read the changes | `ld:change:` rows | A row of before the key held the project, which a read would store a second time | Each is moved to its new key in one transaction before the read, what was told with it; a row doubled already becomes one | `test_rows_of_before_the_key_held_the_project_are_moved_and_none_doubles` |
| Job: read the changes | `ld:change:` rows | An entry of another project or of a resource that is no flag | Left out; it names no flag of a read project | `test_an_entry_of_another_project_is_never_stored` |
| Job: read the changes | none | An entry with fields the reader does not know | The entry is stored with what read, and counted in the reason; never dropped in silence | `test_an_entry_that_does_not_parse_is_counted` |
| Job: prune | `ld:change:` and `ld:flip:` rows | The job stops mid-prune | Rows older than 30 days remain until the next run | `test_a_prune_stopped_midway_is_finished_next_run` |
| Job: notify | a `pushed:` watermark of the pack | The job stops after the send and before its own record | The pack's key sends a message once; the next run's send is a no-op | `test_a_change_is_sent_once_by_its_key` |
| Job | none | The job's environment holds the writing variable | `sd-ld` removes it before any import; no request holds it | `test_the_job_drops_the_writing_variable_first` |
| Job | none | The job runs on a satellite | It refuses as hub-only and calls nothing | `test_the_job_refuses_off_the_hub` |
| Incident view | none | The live read fails | The view shows the stored changes, their age, and "the live read failed"; never "no change" | `test_a_failed_window_read_is_never_no_change` |
| Incident view | none | Evidence from another subject: a change of another environment or outside the window | Not listed | `test_the_window_lists_only_its_environment_and_its_minutes` |
| Tickets rows | none | The stored read is `partial` or older than a day | The rows carry `state` and `reason`: debt is not claimed from a read that was not whole | `test_debt_from_a_partial_read_says_so` |
| Flip: preview | none | The live read fails | No key is made, so no Confirm | `test_no_preview_no_confirm` |
| Flip: refusals | none | Off the hub, `ld.flip` off, an unknown project or environment, a missing typed key in production | 400 or 409; the fake service records 0 calls and no row is written | `test_a_flip_refused_before_intent_calls_nothing` |
| Flip: intent | `ld:flip:` row `sending` | The dashboard stops right after the write | A read finds the row older than 90 seconds and shows `unknown`; a new press needs a new preview | `test_a_flip_stopped_after_the_intent_reads_as_unknown` |
| Flip: reread | the row ends `refused` | The flag changed since the page read it | 409, 0 PATCH calls; the page shows the new state | `test_a_flip_on_a_changed_flag_refuses_and_rereads` |
| Flip: reread | the row ends `done` | The flag is already in the asked state | 0 PATCH calls; "already off" | `test_a_flip_to_the_present_state_sends_nothing` |
| Flip: key | none | The key is of another flag, environment or direction | 409, 0 calls: the confirmation was for another subject | `test_a_key_of_another_subject_refuses` |
| Flip: token | the row ends `refused` | No writing token resolves | 409 with the variable's name; the page offers the draft | `test_without_a_writing_token_the_flip_is_a_draft` |
| Flip: call | the service's flag; the row | The service refuses | Row `refused`, journal exit 1 with status and message; nothing changed | `test_a_refused_flip_records_the_services_answer` |
| Flip: call | the service's flag; the row | A 405 | The same, and the text says that an approval is required | `test_a_405_says_approval_is_required` |
| Flip: call | unknown | A timeout, a dropped connection or a 5xx | Row `unknown`, journal `UNKNOWN`; one reread; never `done` without a 200 | `test_a_timeout_is_unknown_not_done_and_not_failed` |
| Flip: call | the service's flag | The dashboard stops between the call and the row's end | The row stays `sending`, then reads as `unknown`; the next job run's audit entry with the comment settles it as `done` | `test_a_flip_stopped_before_its_record_is_settled_by_its_audit_entry` |
| Flip: answer | the row, the stored flag row | A 200 whose body shows another state | Row `unknown` | `test_a_200_with_another_state_is_unknown` |
| Flip: second press | none | The same nonce again | The first outcome; 1 PATCH in all | `test_a_second_press_of_one_dialog_sends_once` |
| Flip: second press | none | Another press while one is in flight | 409, 0 calls | `test_a_press_during_a_flight_refuses` |
| Flip: roll back the pin | `ld:flip:` rows | Older plugin code has no flip | It ignores the rows; they age out in 30 days | `test_the_previous_slice_reads_a_database_with_flip_rows` |
| Remove | `ld:` rows | `--forget` stops midway | The next `--forget` deletes the rest; it calls no service | `test_forget_deletes_every_ld_row_and_calls_nothing` |

## Test plan

- Tests are Python `unittest` files, `tests/test_ld_*.py`, which `make check` runs.
- No test makes a real call. The client takes its transport as an argument. `tests/ld_support.py` holds a fake that records each request's method, path, query, headers and body, and answers from `tests/fixtures/ld/*.json`.
  A guard in that support module replaces the socket's connect with a failure, so a missed injection fails the test.
- Fixtures are invented: the host `flags.example.test`, the projects `proj-alpha` and `proj-beta`, the environments `env-one`, `env-two` and `env-prod`, flags such as `flag-new-checkout`, members named `Member One`. No real key, name or address.
- The two tokens in tests are the sentinels `READ-SENTINEL` and `WRITE-SENTINEL`.
  `test_no_row_log_document_or_error_holds_a_token` runs every route, the job and each failure of the table, then searches every row, journal log, document and exception text for both.
- **The enumerating test**, `test_only_the_flip_action_can_reach_the_writing_token`, as the pack's credential tests enumerate:
  1. It walks every Python file under `ld/` by its syntax tree. The strings `SD_LD_WRITE_TOKEN` and `ld.write_secret` occur in two files: `pages/lib/ld_flip.py`, and `bin/sd-ld`, whose one use is the removal in its first statement.
  2. `_writing_token` is defined there and called by `_send` alone. `_send` is called by the flip's write alone. That write is named by one `Api`, and its route is in `Page.commands`.
  3. A new module that names one of the two strings fails the test until the test's own list names it. So a reviewer sees each widening.
  4. By behaviour: with both sentinels resolvable, the test runs every GET route, every view's read, the preview and `sd-ld sync`. The fake records `WRITE-SENTINEL` in 0 requests.
     Then one confirmed flip records it in exactly 1 request: a PATCH of the asked flag.
- A DOM test per control that a slice adds: the dialog shows the four facts; Confirm is off in production until the key is typed; with no writing token the dialog has no Confirm.
- Each slice captures its views, dark and light, at desktop and phone width, with the fixtures' data.

## Slices

Each lands alone and leaves every machine working. Read-only slices come first. Sizes are rough, as code plus tests.
No slice needs a token or a seat in the service: each is built and tested on the invented answers, and lands with the plugin reading `unset` on every machine.

1. **This page.** `docs/work/2026-12-26-launchdarkly-plugin/design.md`. No behaviour.
2. **Base: the flags, read-only.** Files: `ld/sd-plugin.json`, `pages/ld.py`, `ld.html`, `static/ld.js`, `static/ld.css`, `pages/lib/ld_client.py` (GET alone), `pages/lib/ld_store.py`, `bin/sd-ld` with `sync` and `--forget`, `tests/test_ld_client.py`, `test_ld_sync.py`, `test_ld_page.py`, `tests/ld_support.py`, fixtures, and the `ld/` entry of `README.md`.
   Fail-first: the off, token, partial, refused, rate-limit and hub-only rows of the table; the sentinel test; a first form of the enumerating test, in which no module at all may name the writing strings.
   Shows: `/ld` with Flags, each flag's state per environment and the read's age; "Not set up" with the key to set. About 700 and 600 lines.
3. **Changes.** Files: the audit log read in `ld_client.py`, `pages/lib/ld_changes.py`, the Changes view, the prune. Fail-first: the four "read the changes" rows and the prune row.
   Shows: Changes, with who and when, filtered by environment. About 350 and 400 lines.
4. **Health and debt.** Files: `pages/lib/ld_health.py`, the Health view, `Page.count`, `Page.issues`, the item and ticket links. Fail-first: the debt row; stale and differs at N minus one day and at N days.
   Shows: Health with two lists, the rail badge, and debt rows on Tickets. About 300 and 350 lines.
5. **Incident window and the draft.** Files: `pages/lib/ld_window.py`, the Incident view, the draft dialog. Fail-first: the two Incident rows; the draft's texts hold the flag, the environment and the link, and the fake records no PATCH.
   Shows: `/ld?at=...#view=incident` with the changes before a time, and a draft per row. About 300 and 300 lines.
6. **Trains.** Files: the `ld.switches` row with its `problems`, the Trains view. Fail-first: a line without four fields does not save; a line whose flag was not read says so.
   Shows: Trains, each named train with its flag per environment. About 200 and 250 lines.
7. **Shared pages.** Files: the `events` function and `ld.notify` in the job; `ld.area`. It needs the pack's fields; each part lands when its field exists.
   Fail-first: the notify row; an event carries its area; with `ld.notify` unset the fake `sd notify` records 0 runs.
   Shows: flag changes on Activity and Today's Timeline, the page under its area, and the Area pick narrowing them. About 200 and 250 lines.
8. **The flip.** Files: `pages/lib/ld_flip.py`, the preview and flip routes, the `Command`, the dialog's Confirm, `ld.flip`, `ld.write_secret`.
   Fail-first: every "Flip" row of the table; the final form of the enumerating test; the DOM tests.
   Shows: Turn on and Turn off on the hub; the same press is a draft elsewhere. About 350 and 700 lines.

**The first live read** is a step of its own, and no slice waits for it. It needs three things that code does not give: the operator's seat, a reading token from the account's admin, and its vault entry.
The operator then sets `ld.projects`, `ld.environments` and `ld.read_secret`, and runs `sd-ld sync` once by hand on the hub.
That run settles the paging facts marked "Not verified". What it corrects lands as one fix to the fixtures and the reader.
The writing token and its vault entry come later still: after slice 8, and after the account's admin answers (ruling 3).

## As built, 2026-12-27

Slices 2 to 6 and 8 are built as above, and of slice 7 `ld.notify`. What differs, and why:

- The folder is `ld/`, as every plugin's folder has its prefix's name.
- The journal's record is written after the answer, so its note id is not known at the call. The comment holds the dialog's nonce instead.
- The service's refusal answers 502, so the journal records it with exit 1: a 4xx of the dashboard writes no journal row.
- The audit log is read with no `spec` filter. A wildcard is not verified there, and a silent empty answer would read as "no change". Each entry's `accesses` is filtered here.
- An answer of the audit log that is not newest first is a failed read, as the pages name no order.
- Events on Activity and Today, and a flag on an item's page, wait for the pack (pack sd:15994). `ld.area` is a key since sd:16125: the pack reads it (pack sd:16137).
- The remaining-calls headers are not read: the job stops at the first 429 until its reset, an hour at most.
- Settings does not say whether a token resolves. The page does: a read with no token is `unset` and names the variable and the key.
- `test_the_previous_slice_reads_a_database_with_flip_rows` is not written: all slices land together, so no older slice exists.
- Fixtures are built in `tests/ld_support.py`, not in JSON files.

## Acceptance criteria

- [ ] `make check` exits 0 at each slice's head, with each `tests/test_ld_*.py` run.
- [ ] After `sd plugin add <checkout>/ld` and a restart, `/ld` answers 200 and `sd plugin api /api/ld/flags` prints `"state": "unset"`.
- [ ] With every key unset, each route and `sd-ld sync` leave the fake service with 0 requests and the database with 0 `ld:` rows.
- [ ] Slice 2, on the fixtures: `sd-ld sync` writes one `ld:flag:` row per fixture flag, and every recorded request is a GET that holds `READ-SENTINEL`.
- [ ] A fixture whose second page answers 500 leaves `"state": "partial"` and deletes no row.
- [ ] Slice 3: a second `sd-ld sync` over the same fixture window adds 0 `ld:change:` rows.
- [ ] Slice 5: the window read for a fixture incident lists the 3 fixture changes inside its 120 minutes and neither of the 2 outside.
- [ ] Slice 8: a confirmed flip of a fixture flag records exactly one PATCH, whose body holds `environmentKey` and one instruction, and whose `Content-Type` holds `domain-model=launchdarkly.semanticpatch`.
- [ ] A flip posted with a key of another environment answers 409, and the fake records 0 PATCH requests.
- [ ] A flip whose fixture times out ends its journal row with `UNKNOWN`, and a second post of the same nonce records no further PATCH.
- [ ] `test_only_the_flip_action_can_reach_the_writing_token` passes, and fails when a second module names `ld.write_secret`.
- [ ] No tracked file under `ld/` or `tests/` holds a real project, environment or flag key: the leak guard's scan is clean.

## Measurement

The operator reads both on the Changes and Health views on 2027-02-26, and notes the result on sd-plugins sd:15926.

- **Incidents with a flag change in the window:** of the incidents the operator opened the Incident view for, how many listed a change of `on`. Today it is not known.
- **Cleanup debt:** the count of debt rows, at slice 4's landing and on that date. If it did not fall, the rows did not help.

## Risks

- A session on the hub can post to the flip route as the operator's browser does. No code tells the two apart; the rule holds it, and the journal row shows it.
  Cost: a production flag changed without the operator's press.
  Accepted by the operator (ruling 4): the rule, the journal row and the narrow role hold it. No approval requirement in the service and no passphrase is added.
- Accepted by the operator's ruling: the hub holds a credential that can change production flags. The role bounds it to on and off in the named environments.
  Go back: unset `ld.flip`, and have the token revoked in the service.
- A flag turned off in production changes what customers see. The dialog is the one check, and the typed key slows a wrong press. Go back: the same dialog, the other way.
- The stored copy is up to 10 minutes old. Cost: a view shows a state that changed. Each view says when it was read, and the flip rereads before it sends.
- Accepted by the operator (ruling 2): a member's name is kept for 30 days, in the workflow database alone. The mail address is never kept.
- The service's limits are per account and unpublished. Cost: the job could slow a teammate's script. The job reads the remaining-calls headers, stops on the first 429, and never retries in a run.
- The operator's seat in the service is not confirmed: a request is open, due 2026-12-28. This page and every slice on invented answers need no seat; the two vault entries and the first live read do.
- What waits on the account's admin (ruling 3): both tokens and their roles, so both vault entries, the first live read, every live view, and the Flip control.
  Asking is the operator's own step. Until the answer the plugin reads `unset`, and every slice still lands on the invented answers.
  If the plan has no custom roles, the reading token is a Reader one and no writing token exists: slice 8 still lands, and every flip is a draft.
- Not verified: each line of "Not verified" in the interface section. The first live read settles the paging facts; until then the reader is right only against the fixtures.
- Settled at the build: a plugin's write runs in the request's own thread, so the call runs inside the request and no other process holds the token.
- Not verified: how the on-call plugin stores an incident. The design asks it for one link, and nothing of its data.
- Accepted: `launched` and `inactive` are the service's own words for a flag's use. A flag that the service judges wrong is listed wrong.
- Accepted: the plugin shows `on`, the targeting switch. A flag that is on may still serve one variation to everybody through its rules. The Flags view says "targeting on", not "feature on".
- Accepted: a change made by a token shows the token's name and no person.
- What ties a pass to its subject: the flip's key holds the project, the flag, the environment, from, to and the version, and the server builds it again from its own reread.
  The audit entry of a flip is tied to its press by the nonce in the comment.

## Open questions

No question stays open. All 14 were ruled on 2026-12-26, as decision notes on sd-plugins sd:15926. The page above is the ruled design.

| # | Question | Ruling | Who ruled | Not taken |
| --- | --- | --- | --- | --- |
| 1 | How the installed dashboard gets a token. Its launchd environment passes a fixed list of eight variables, and neither token's. | The variable where a process has it, else the vault secret that a setting names, read by the pack's secret reader. The writing variable is exported in no shell profile. | The lead | Sourcing the shell's env file at each press: every session's shell would hold the writing token. Both names in the launchd environment: a file would hold both values. |
| 2 | Whose name a stored change holds | The member's name as the service gives it, for 30 days, in the workflow database alone. Never the mail address. | The operator | The member's id alone, with the name read live. No person at all. |
| 3 | The kind of the two tokens | Two tokens with a custom role or inline policy each, the writing one limited to `updateOn` in the named environments. Without custom roles in the plan: Reader, and no writing token, so every flip is a draft. Read-only until the account's admin answers. The asking is the operator's own step. | The lead | Two service tokens. The base role Writer. |
| 4 | A hub session can post the flip route | The rule, the journal row and the narrow role. No new mechanism. | The operator | An approval requirement for production in the service. A passphrase at each production flip. |
| 5 | What a notify message holds | The environment and a link. No flag key and no name. | The lead | The flag's key and the environment. The whole line with who. |
| 6 | How on-call meets this plugin | The on-call page links an incident's start time to the Incident view. | The lead | The on-call page calls `/api/ld/window` and draws the rows. A shared incident row in the database. |
| 7 | The page's place and its rows' area | A pack item: a plugin's `area` key is read as `repos` and `watchers` are. Until then the page lists under Plugins. | The lead | A setting read when the module loads. A literal in code. |
| 8 | Flag changes on Activity and Today, and health rows on the pack's Health page | One pack field, `Page(events=fn)`, for Activity and Today. Health stays in the plugin's view and badge. | The lead | A second hook for Health. No hook at all. |
| 9 | What cleanup debt becomes | A row on Tickets, and no item. | The lead | One item per flag past N days. |
| 10 | A flip outside production | The same dialog with one Confirm. | The lead | One press with no dialog. |
| 11 | How often the job reads | One job every 10 minutes, for flags and changes. | The lead | Changes every 5 minutes and flags hourly. A read on a page view alone. |
| 12 | How long change rows stay | 30 days. | The lead | 90 days. |
| 13 | The chat line of a draft | Text to copy. No model, no send. | The lead | A chat draft by one bounded model run. |
| 14 | The train's flag on the item's page | The plugin's Trains view now; the `switch` field when the preview train's panel exists. | The lead | Waiting for the panel. |

## Sources

Read on 2026-12-26.

| Label | Page |
| --- | --- |
| S1 | REST API overview: authentication, updates, errors, rate limiting, versioning. <https://launchdarkly.com/docs/api> |
| S2 | List feature flags. <https://launchdarkly.com/docs/api/feature-flags/get-feature-flags> |
| S3 | Get feature flag. <https://launchdarkly.com/docs/api/feature-flags/get-feature-flag> |
| S4 | List feature flag statuses. <https://launchdarkly.com/docs/api/feature-flags/get-feature-flag-statuses> |
| S5 | Update feature flag. <https://launchdarkly.com/docs/api/feature-flags/patch-feature-flag> |
| S6 | List audit log entries. <https://launchdarkly.com/docs/api/audit-log/get-audit-log-entries> |
| S7 | API access tokens. <https://launchdarkly.com/docs/home/account/api> |
| S8 | Role actions. <https://launchdarkly.com/docs/home/account/roles/role-actions> |
| S9 | Role resources. <https://launchdarkly.com/docs/home/account/roles/role-resources> |
| S10 | Role policies. <https://launchdarkly.com/docs/home/account/roles/role-policies> |
| S11 | Change history. <https://launchdarkly.com/docs/home/account/audit-log> |
| S12 | The field names of the generated client's models: the audit log entry, its member and token, the access token, the flag status. <https://github.com/launchdarkly/api-client-python/tree/main/docs> |
