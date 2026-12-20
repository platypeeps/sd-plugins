# sd-plugins

Plugins for the sd workflow dashboard. Each folder here is one plugin that
`sd plugin add` registers: its manifest, its pages and the code behind them.

Personal pages (HOA, Home, Koi, Writing, research publishing, mail) live here
instead of in the dashboard core, so the core stays a general tool.

## Layout

- `<plugin>/` holds one plugin: its manifest, pages and code.
- `tests/` holds the tests `make check` runs.

A plugin's pages sit in `<plugin>/pages/`: one module per page that
defines `PAGE`, its HTML and `static/` files. The code behind them sits
in `<plugin>/pages/lib/`, a folder with no `__init__.py`, so the
dashboard does not read it as a page. Code shared with the core imports
from `sd_dashboard`.

- `hoa/`: the HOA page, `/hoa` (water system, trends, alarms, phone).
- `home/`: the Home page, `/home`, with its Map and Koi views. Koi
  stays a view of Home: it shares the Map's assets, Drive folders and
  the Home Assistant client.

- `work/`: the Work report page, `/work/report`: the operator's Mezmo work.
  It reads the workflow database's shadow table alone and calls no
  tracker: open Jira tickets with the pull requests that name them,
  GitHub issues, and pull requests with no ticket. Set who the
  operator is and where their work sits with `sd config set` on
  `work.github_login`, `work.jira_account` and `work.owners` (GitHub
  owners, comma-separated); `work.exempt_repos` names the repos
  whose pull requests need no ticket. The page names a key unset.
  Its rail lists two views: Tickets (Jira tickets and GitHub issues)
  and Untracked PRs (pull requests with no ticket).

Register each with `sd plugin add <checkout>/<plugin>`, then restart
the dashboard.

## Cutover

The cutover is one core change (sd:11260): the core registers no
`/hoa` or `/home` page of its own. Before it, the dashboard skips a
plugin's page and Health names the collision. After it, both pages
serve from here. `tests/test_cutover.py` runs that cutover on the
core's own server and requests every route.

The cutover deletes nothing else. Plugin code calls none of the core's
HOA or Home modules, but each plugin route still runs through these
core parts. The core keeps each until the item beside it lands:

- the journal's rows and its sweep and download readers
  (command_journal): sd:13737
- the raw upload staging at /api/<prefix>/attach/file (server):
  sd:13737
- the Settings rows home-map.js writes through /api/settings/row:
  sd:13737
- the hoa area and the Tasks, Briefs and Reports views (places):
  sd:13737

Since sd:13737 the core keeps no HOA or Home entry in those parts:
each plugin's `PAGE` declares its journal commands (with the
download's reader), its upload route and its Settings rows.

A core change that drops one of these first fails
`tests/test_cutover.py` here.

The core also keeps the `vote` and `home_asset` tables for good: a
plugin runs no schema migration, and `sd votes` writes the same
table. The code that reads and writes them is the plugins' own
(sd:13736): `hoa/pages/lib/hoa_votes.py` and
`home/pages/lib/home_assets.py`.

## Checks

`make check` runs every test under `tests/`. The lane runs it as the
`sd/local-gate` check before a merge.

The tests load the plugins through the core dashboard: they find it
through `SD_PACK`, or the installed `sd` when that is unset.
