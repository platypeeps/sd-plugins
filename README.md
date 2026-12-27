# sd-plugins

Plugins for the sd workflow dashboard. Each folder here is one plugin that
`sd plugin add` registers: its manifest, its pages and the code behind them.

The operator's own pages (HOA, Home, Koi, the day job's area, research
publishing, mail and the rest listed below) live here instead of in the
dashboard core, so the core stays a general tool.

## Layout

- `<plugin>/` holds one plugin: its manifest, pages and code.
- `tests/` holds the tests `make check` runs.
- `shared/` holds code two plugins run, loaded by path: `drive_attach.py`
  is the Drive attachments of the HOA map and of Home's Map.
  `hoa` and `home` load it from this folder, beside their own, so
  register them from a clone of the whole repository: a copy of one
  plugin folder alone does not load.

A plugin's pages sit in `<plugin>/pages/`: one module per page that
defines `PAGE`, its HTML and `static/` files. The code behind them sits
in `<plugin>/pages/lib/`, a folder with no `__init__.py`, so the
dashboard does not read it as a page. Code shared with the core imports
from `sd_dashboard`.

- `hoa/`: the HOA page, `/hoa` (water system, trends, alarms, phone).
- `home/`: the Home page, `/home`, with its Map view. The Map's
  services are three Settings rows, as a public repository names no
  place: `dashboard.home_map_locator` (the https address of an ArcGIS
  geocode service's `findAddressCandidates`),
  `dashboard.home_map_aerial` (the https address of an ArcGIS
  ImageServer's `exportImage`) and `dashboard.home_map_sr` (the EPSG
  code of the map's projected coordinate system, in feet). An install
  that drew the map before sets the three once; unset, the map draws
  with no aerial and names the keys to set. `PIXEL_FT` and `MAX_PX` in
  `home/pages/lib/home_map.py` fit one imagery server: another
  server's pixel size and largest export need those two changed.
- `koi/`: the Koi page, `/koi`, listed under Home (operator 2026-12-24).
  It needs `home/`: the pond and the fish are the Map's assets, and it
  uses Home's Drive folders and Home Assistant client.
  Pond, at the top, draws one still mark per fish, its length from the
  last measured size; a mark picks its row in the Fish table. The
  water is plain while the last test is 14 days old or newer, half
  hatched to 35 days, and fully hatched after that or with no test.

- `mezmo/`: the Mezmo page, `/mezmo`: the operator's day job, an area
  over the realm `work`. Overview, Tasks, Briefs and Reports are that
  realm's, from the core. Untracked PRs reads the workflow database's
  shadow table alone and calls no tracker: the operator's pull requests
  that name no ticket. Experiments ties a research checkout to a
  row of the team's experiments list (`sd.notion_experiments`) and
  imports a built deck into Google Slides. Set who the operator is and
  where their work sits with `sd config set` on `mezmo.github_login`
  and `mezmo.owners` (GitHub owners, comma-separated);
  `mezmo.exempt_repos` names the repos whose pull requests need no
  ticket. Untracked PRs names a required key that is unset.
  `mezmo.repos` and `mezmo.watchers` are optional: the checkouts and
  the message watchers that are this area's. `mezmo.jira_account` is
  optional too: only the report's `tickets` list reads it, and no view
  draws that list now.

  This plugin was `work/`, the Work report page at `/work/report`.
  Its four keys are now `mezmo.github_login`, `mezmo.jira_account`,
  `mezmo.owners` and `mezmo.exempt_repos`; no `work.*` key is read. A
  machine that had them sets each again under its new name with
  `sd config set`, then runs `sd plugin remove work`, which offers to
  delete the old keys.

- `calendar/`: the Calendar page, `/calendar`, listed under Today: the
  operator's Google calendars as one agenda, for today, the next 7 days
  or the next 30, with each meeting's link and the operator's own
  answer. The address holds the range as `?range=24h` or `?range=30d`;
  7 days is the default. An account with more than 250 events in the
  range is cut there, and the page says so. It reads
  one account per realm through workspace-mcp's `get_events`:
  `google.accounts.personal.email` and `google.accounts.work.email`,
  the keys the mail sweeps read. It has no key of its own, and names
  an account that was not read.

- `github/`: the GitHub page, `/github`, with Repos, `/github/repos`,
  and Checkouts, `/github/checkouts`, listed under it: pull requests,
  contributions, Dependabot alerts and branch protection; every
  registered repo and its settings; this machine's worktrees, merged
  branches and missing checkouts. The reads and writes are still the
  core's routes. It has no key.

- `lab/`: the Gen-AI lab page, `/lab`. Projects lists each trace
  project of the local Phoenix with its newest span, read from
  Phoenix's REST API on the loopback address; the port is the
  `GENAI_TRACES_UI_PORT` variable, 6016 unset. Collected counts the
  collector's files by day and signal from names, sizes and times:
  `lab.raw` is the live folder
  (`~/.local/share/system/telemetry/raw` unset) and `lab.archive` the
  archive folder. Both keys are optional; the page names an archive
  that is unset and a folder that does not read.

- `mws/`: the World Simulator page, `/mws`: the simulator studio's
  runs, jobs and experiments, read from the studio's own API on the
  loopback address. Start and Stop are the buttons of the studio's
  Overview tile, run by the core. Both keys are optional:
  `mws.studio` is where the studio listens (`http://127.0.0.1:8740`
  unset) and `mws.tile` the tile, as `<area>/<tile id>`
  (`work/simulator` unset).

- `ponytail/`: the Ponytail Board page, `/ponytail`, listed under
  Activity: the board the Ponytail coding plugin writes. The page
  reads nothing of its own: the core serves the board as a pinned
  document of the root `ponytail` in the dashboard's
  `documents.conf`. It has no key.

- `print/`: the 3D-Printing page, `/print`. Printer shows the
  printer's state and current job as a ring with the percent inside
  (a solid arc while it prints, dashed when paused, broken on an
  error, a hatched disc when the printer was not read), read over
  its own PrusaLink
  interface: `print.printer` is its address and `print.key_secret`
  names the secret that holds its key; the `PRUSALINK_API_KEY`
  variable wins over the secret. Models lists the library's
  `CATALOGUE.md`: `print.library` is the library's folder. Open in
  PrusaSlicer opens a catalogued model's files on the machine that
  runs the dashboard. The page names a key that is unset.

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

- `team/`: the Team page, `/team` (sd:15871), in five views. Waiting
  lists what waits on you, Recap what merged last week, Kudos the
  reviews of your pull requests with no thanks yet, Handoff a note
  for whoever takes a work item next, and Catalogue the plugins and
  skills of your registered plugin repositories. Each view is off until
  `team.features` names it (`digest`, `recap`, `kudos`, `handoff`,
  `catalogue`), and with that alone it shows your own rows.
  - `team.areas` names the areas whose repositories are the team's.
    Until it is set, nobody else is read and nothing leaves. `home`,
    `hoa` and `personal` are refused.
  - `team.roster`, in the plugin's Settings, holds one line for each
    person who agreed: `login=<forge login> features=<ids>
    agreed=<date> how=<words> slack=<member id>`. Nobody without a line
    is named or messaged. Their work shows as "a teammate".
  - A press on the page saves Slack drafts through one bounded `claude`
    run each. `team.send` names the features whose press may send, and
    a handoff's comment on its GitHub ticket needs it. `team.channel`
    is the recap's Slack channel id.
  - Kudos can give through the company's recognition service, Bonusly
    first (sd:15886). `team.values`, in Settings, holds one company
    value or goal a line: `tag=<hashtag> name=<words> means=<one line>
    for=<review, handoff> points=<number>`. A review or a finished
    handoff is suggested only when a line claims its kind.
    - A give needs `team.recognition` (`bonusly`), `kudos` in
      `team.send`, `recognition=<name in the service>` on the person's
      roster line, and your own token: `SD_TEAM_RECOGNITION_TOKEN`, or
      the secret `team.recognition_secret` names. Without one of the
      first two or the token, a press saves a Slack draft and
      never sends one.
    - You may write each sentence yourself. Give sends what the page
      shows, once for each deed. A give with no clear answer is never
      sent again: look in the service.
    - A review by a person with no roster line shows as a link and a
      day, with no name.
  - The catalogue gives a skill the score of the pack's own evaluation,
    from the answers recorded in its repository's
    `tests/fixtures/skill_evals/`. It asks no model, so a skill with no
    recorded answers is "not measured" or "not scored". No store holds
    an install count, so that column says "not known".
  - `sd-team digest` and `sd-team recap` are for a daily and a Monday
    job: each tells you once that messages wait. No command and no job
    drafts or sends.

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
`research_slides.call` (the workspace-mcp call): sd:13594 keeps that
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
