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

- `research/`: the Research page, `/research`, and the research-repo
  engine behind it (sd:15111): `lib/sd_research_*` (render, review,
  publish, deck, pins, highlight, fonts), `bin/sd-research-kit`, the
  deck's fonts in `fonts/`, the `sd-research` and `sd-research-repo`
  skills, and the `sd-source-reader` and `sd-claim-verifier` agents.
  The manifest lists the skills, agents and kit, so
  `sd_install.py --user` installs them beside the pack's. The core's
  `pack_module("sd_research_*")` finds the engine in `research/lib/`.
  The kit finds the core's `sd_lib` through `SD_PACK`, else the `sd`
  on PATH. The board read moved to `/api/research/page`; every other
  route and journal command keeps its address. `make fonts` refetches
  the deck's faces.

- `mail/`: the mail code behind three core pages (sd:15142): the Work and
  Personal sweeps' runner (`sd_mail_realm_sweep`) and its start and
  status (`sd_mail_sweep`), Draft email (`sd_mail_email_draft`), and
  Today's mail threads (`sd_mail_today_mail`). It has no page: Tasks,
  Decide and Today stay the core's, and find each module in `mail/lib/`
  with `pack_module("sd_mail_*")`.

- `demo/`: the Demo page, `/demo` (sd:15419): one page and one config
  key, to try Settings > Plugins' Install, Update and Remove on
  (sd-workflow sd:15418). It shows `demo.greeting` (set it with
  `sd config set demo.greeting <line>`, one line of 80 characters at
  most) and the `CHANGE` number in `demo/pages/demo.py`: edit that
  number, press Update and Restart, and the page shows the new one.

Register each with `sd plugin add <checkout>/<plugin>`, then restart
the dashboard.

Register `research` in the same step that drops the core's copies
(sd-workflow sd:13594): while the core still ships `sd-research-kit`
and the two skills, `sd_install.py --user` refuses the clash, and the
core's own engine and page answer first.

Registering `mail` changes nothing until the core calls it: sd-workflow
sd:13652 repoints the core's callers and drops its own copies. Both
copies keep their record and locks in the same state folder, so no
realm runs twice at once. The HOA and Research plugins still call the
core's `realm_sweep`, and all three use the realm-free parts of the
core's `sweep`; `tests/test_mail_plugin.py` lists each, and sd:13652
keeps those parts in the core.

## Cutover

The cutover is one core change (sd:11260): the core registers no
`/hoa` or `/home` page of its own. Before it, the dashboard skips a
plugin's page and Health names the collision. After it, both pages
serve from here. `tests/test_cutover.py` runs that cutover on the
core's own server and requests every route.

The cutover deletes nothing else. Plugin code calls none of the core's
HOA or Home modules, but each plugin route still runs through these
core parts. The core keeps each until the item beside it lands:

- the journal's rows (command_journal): sd:13737
- the raw upload staging at /api/<prefix>/attach/file (server):
  sd:13737
- the Settings rows home-map.js writes through /api/settings/row:
  sd:13737
- the hoa area and the Tasks, Briefs and Reports views (places):
  sd:13737

Since sd:13737 the core keeps no HOA or Home entry in those parts:
each plugin's `PAGE` declares its journal commands (with the
download's reader), its upload route and its Settings rows. Since
sd:14967 the core keeps no Home reader and no HOA sweep realm either:
Home's `PAGE` declares the tile's Read state action
(`home.sensor_read`) and the `/home/assistant` link, and HOA's its
sweep's reader (sd:15164). Home needs a core that has sd:14967; an
older one skips the plugin, and Health names why.

A core change that drops one of these first fails
`tests/test_cutover.py` here.

The HOA and Home attachments still call the core's
`research_slides._call` (the workspace-mcp call): sd:13594 keeps that
call in the core before it deletes the Research screens, and this
repository then repoints both (`tests/test_research_plugin.py`).

The core also keeps the `vote` and `home_asset` tables for good: a
plugin runs no schema migration, and `sd votes` writes the same
table. The code that reads and writes them is the plugins' own
(sd:13736): `hoa/pages/lib/hoa_votes.py` and
`home/pages/lib/home_assets.py`.

## Checks

`make check` runs every test under `tests/`. The lane runs it as the
`sd/local-gate` check before a merge.

The tests load the plugins through the core dashboard: they find it
through `SD_PACK`, or the installed `sd` when that is unset. `make`
runs them on that core's `.venv` interpreter when it has one: the
research deck tests read decks with its python-pptx.
