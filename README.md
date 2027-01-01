# sd-plugins

Plugins for the sd workflow dashboard. Each folder here is one plugin that
`sd plugin add` registers: its manifest, its pages and the code behind them.

The operator's own pages (HOA, Home, Koi, the day job's area, research
publishing, mail and the rest listed below) live here instead of in the
dashboard core, so the core stays a general tool.

## Starter kit

The approved plugins, skills and settings for a colleague who starts on
a machine of their own. A change to this list is a pull request here.

- Plugin `github`: the GitHub page, with your pull requests,
  contributions, alerts and branch protection. It needs `gh`, signed in.
- Plugin `team`: the Team page. It shows your own work alone and sends
  nothing. It needs `gh`, signed in.
- Plugin `research`: the Research page and the `sd-research-kit`
  command.
- Skill `sd-research`: a sourced brief or notes on a question.
- Skill `sd-research-repo`: write, render and publish a document in a
  research repository.
- Setting `team.features`: wins, the weekly recap, badges and a quest.

An installed plugin runs with your rights, so read it first. Then:

1. Install the pack with its [quick start](https://platypeeps.github.io/sd-workflow/quickstart).
   It lands in `~/sd-workflow`.
2. Run these lines. The installer line adds the two skills.

```bash
git clone https://github.com/platypeeps/sd-plugins "$HOME/sd-plugins"
sd plugin add "$HOME/sd-plugins/github"
sd plugin add "$HOME/sd-plugins/team"
sd plugin add "$HOME/sd-plugins/research"
python3 "$HOME/sd-workflow/bin/sd_install.py" --user
sd config set team.features wins,recap,badges,quest
```

3. Restart the dashboard.

The list holds no secret and no value of one person. Set your own
goal with `team.quest`. The other plugins here are tied to one person's
accounts, house or job, so they are not in the kit.

## Layout

- `<plugin>/` holds one plugin: its manifest, pages and code.
- `tests/` holds the tests `make check` runs.
- `shared/` holds code two plugins run, loaded by path: `drive_attach.py`
  is the Drive attachments of the HOA map and of Home's Map.
  `hoa` and `home` load it from this folder, beside their own, so
  register them from a clone of the whole repository: a copy of one
  plugin folder alone does not load. `claude_text.py` and its command
  `claude_stdin.sh` are one `claude -p` run with its prompt on stdin,
  inside the plugin's budget: `mail` and `team` load it, so the same
  holds for those two. `team` also runs `skills/lib/sd_skill_eval.py`
  by path. `area_type.py` reads an area's type, `work` or
  `personal`, from the loaded plugins and refuses one it does not know:
  `mail` and `research` pick a Google account by it.
- `research/lib/sd_research_slides.py` makes one workspace-mcp tool call.
  `hoa` and `home` (through `drive_attach.py`) and `mezmo` load it by
  path, so `mezmo` too needs a clone of the whole repository. Research
  need not be registered for it.

A plugin's pages sit in `<plugin>/pages/`: one module per page that
defines `PAGE`, its HTML and `static/` files. The code behind them sits
in `<plugin>/pages/lib/`, a folder with no `__init__.py`, so the
dashboard does not read it as a page. Code shared with the core imports
from `sd_dashboard`.

- `hoa/`: the HOA page, `/hoa` (water system, trends, alarms, phone).
  `hoa.repos` names more checkouts that are this area's, as globs,
  comma-separated: their rows list under HOA, and its Tasks lamp counts
  them. The repo whose folder is named `hoa` is the area's without it,
  and the page's readings come from that one alone.
  `hoa/lib/sd_votes.py` is the home of `sd votes`, the board votes
  (sd:16811). Its store is the page's, `hoa/pages/lib/hoa_votes.py`.
- `home/`: the Home page, `/home`, with its Map view. `home.repos`
  names the checkouts that are this area's, in the same form. The Map's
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

- `mezmo/`: the Mezmo page, `/mezmo`: the operator's day job, the
  area `mezmo`, of type work. Overview is that area's, from the core,
  and links to the core pages that list its tasks, briefs and reports.
  Experiments ties a research checkout to a
  row of the team's experiments list (`sd.notion_experiments`) and
  imports a built deck into Google Slides. Set these with
  `sd config set`, each optional. `mezmo.owners` names the GitHub
  owners whose pull requests need a ticket, and `mezmo.exempt_repos`
  the repos of theirs that need none: the No ticket filter on GitHub's
  Pull requests and the Readiness view read both. `mezmo.repos` and
  `mezmo.watchers` name the checkouts and the message watchers that are
  this area's.

  Jenkins lists the newest build of each open pull request you opened
  under `mezmo.owners`, failed first, with at most 10 redacted failing
  lines. The page reads the workflow database alone. The collector,
  `sd-mezmo jenkins <path to jenkins.sh>`, fills it: run it from a job
  every 10 minutes on the machine where Jenkins answers. It calls
  `jenkins.sh wait <owner/repo#N> --timeout 0` for each pull request and
  exits 1 when one was not read. That one keeps its last result, with
  the time of that read and the reason.
  A StrongDM logout, as `jenkins.sh` names it, exits 0 for its first 4
  working hours (Monday to Friday, 09:00 to 17:00 in the machine's
  zone), so it opens no alert before then. The view says how long it
  has lasted.
  A hub that runs another `sd_db` build, as after a pack merge, is a
  note and exit 0: nothing was written, and the next run reads again.
  A read that failed before it still decides the exit.
  If it lasts, the view says after 30 minutes that the collector has
  not run.

  Readiness lists what each registered repository under `mezmo.owners`
  requires before a merge to its default branch: an approval, checks and
  a commit lint in its `Jenkinsfile`, and whether the lane or a person
  merges. A gap comes first, and what GitHub did not answer is not known,
  never a gap. An archived repository is left out, and one in
  `mezmo.exempt_repos` needs no ticket. The collector,
  `sd-mezmo readiness`, reads GitHub through `gh` and fills it: run it
  from a daily job on the hub. It needs no admin rights, and exits 1 when
  a repository was not read in full. One not read at all keeps its last
  answer and that read's time. Secret scanning is not read: GitHub
  shows it to admins only.

  This plugin was `work/`, the Work report page at `/work/report`. A
  machine that still has it runs `sd plugin remove work`, which offers
  to delete the old keys.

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
  listed under it, and Checkouts, `/github/checkouts`, listed under the
  core's Machines: pull requests,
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

- `ld/`: the Flags page, `/ld` (sd:15926): LaunchDarkly's feature
  flags per environment, who changed one and when, flags to remove, the
  changes in the minutes before an incident, and the flag of each train
  that lands dark. `ld.projects` and `ld.environments` name what to
  read; until both are set, nothing is called and no row is kept.
  - `sd-ld sync` reads the flags and the changes into the workflow
    database, for a job every 10 minutes on the hub. The pages read
    those rows, so they work on every machine. A change's row holds the
    member's name for 30 days, and never a mail address.
  - Two tokens, each a secret in your vault. `ld.read_secret` names the
    one that reads, which needs a role that changes nothing.
    `ld.write_secret` names the one that turns a flag on or off, which
    one confirmed press alone reads. A process that has
    `SD_LD_READ_TOKEN` or `SD_LD_WRITE_TOKEN` uses that. Export the
    writing one in no shell profile.
  - Turn on and Turn off work on the hub with `ld.flip` on. The dialog
    shows the flag, the environment, from and to, and in production
    (`ld.production`) it asks for the flag's key, typed. Anywhere else
    the same press shows a text to copy and a link. No job and no
    command turns a flag on or off.
  - `ld.area` is the id of the area the page sits under in the
    sidebar, and its rows are that area's too. Unset, the page lists
    under Plugins.
  - `/ld?at=<time>&minutes=<n>#view=incident` is the link for an
    incident's page. `ld.notify` names the environments whose on and
    off changes go to your notification channels.
  - Before `sd plugin remove ld`, run `sd-ld sync --forget`: it deletes
    the rows. Then revoke the two tokens in the service.

- `mws/`: the World Simulator page, `/mws`: the simulator studio's
  runs, jobs and experiments, read from the studio's own API on the
  loopback address. Start and Stop are the buttons of the studio's
  Overview tile, run by the core. Both keys are optional:
  `mws.studio` is where the studio listens (`http://127.0.0.1:8740`
  unset) and `mws.tile` the tile, as `<area>/<tile id>`
  (`mezmo/simulator` unset).
  - `mws.remotes` names studios on your other machines, such as
    `work=https://<machine>.<tailnet>.ts.net:8740`; a Studio pick then
    reads one. On that machine, start the studio with
    `MEZMO_WORLD_SIMULATOR_STUDIO_ALLOW_HOSTS=<machine>.<tailnet>.ts.net`
    and run `tailscale serve --bg --https=8740 http://127.0.0.1:8740`.
  - Start, Stop and Status for the studio `work` are those of the tile
    `mezmo/simulator-work`: the tile's id, then `-` and the studio's
    name. Its line in `place-tiles.conf` names the other machine as its
    host, and that machine's own file holds the same tile and actions.
    A press is a request, which that machine runs within five minutes.
    With no such tile the page names the line to add, and it never
    offers this machine's buttons for another studio.
  - The studio has no login: every device your tailnet lets reach that
    port can start its runs, paid ones too.

- `ponytail/`: the Ponytail Board page, `/ponytail`, listed under
  Today: the board the Ponytail coding plugin writes. The page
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
  the deck's faces. Sources and Claim map each have a View dropdown,
  List or Evidence map: the map draws a curve from each claim to each
  source it cites (`?show=map`).

- `skills/`: the Skills page, `/skills`, and the home of the skills
  commands (sd:16811). `skills/lib/` holds `sd skill intake`, `review`,
  `promote`, `demote` and `apply` (`sd_skill*`), `sd skill-adopt`
  (`sd_skill_adopt_cli`) and the catalog the page and the commands read
  (`sd_skills_catalog`). The tables stay in the core. The core's sidebar
  lists the page under Knowledge.

- `mail/`: the mail code behind three core pages (sd:15142): the Work and
  Personal sweeps' runner (`sd_mail_realm_sweep`) and its start and
  status (`sd_mail_sweep`), Draft email (`sd_mail_email_draft`), and
  Today's mail threads (`sd_mail_today_mail`). It has no page: Tasks,
  Decide and Today stay the core's, and find each module in `mail/lib/`
  with `pack_module("sd_mail_*")`. The sweeps' filters are its config
  keys, `mail.work_*` and `mail.personal_*` (sd:16442): Settings lists
  them on the Mail plugin's view, and `sd config list mail` names each.
  A key never set there reads the core's older `sweep.<realm>.<name>`
  row, which Settings lists under Sweeps until the core drops it. The
  Mail view shows such a key as unset; once set or cleared there, the
  key ignores the older row.

- `team/`: the Team page, `/team` (sd:15871), three light views and four
  small pages under them (sd:16162). Each part is off until
  `team.features` names its feature, and with that alone it shows your
  own work. No view shows an age, a count or a rank of a person.
  - This week (`wins`, `quest`): a quilt with one patch for each change
    that landed since Monday, 72 to a picture. Pick a patch to see the
    change. A star stays in your browser. Each band is one goal
    of `team.quest`, with its done, open and blocked tickets
    (sd:16525). A goal names its items and tickets, as `sd:12`,
    `github:owner/name#3` or `jira:KEY-4`; several goals each take a
    name: `Checkout = jira:KEY-4, sd:12; Search = jira:KEY-9`. A
    GitHub ticket this machine has no row for shows as not known.
    `wall` adds the button that publishes the team wall to Notion, with
    no age and no name of who a change waits on.
    - With `team.areas` set, a Jira epic stands for its tickets, read
      under your own Jira login: `JIRA_BASE_URL`, `JIRA_EMAIL` and
      `JIRA_API_TOKEN`. Sub-tasks do not count, and a goal that names
      one says so, with no figure.
    - A ticket is blocked with the status Blocked, the Flagged mark, or
      an "is blocked by" link to a ticket that is not done. It is not
      also open. A closed ticket is done, a cancelled one too.
    - A goal Jira gave no whole answer for says so, with no figure.
  - Worth a word (`digest`, `load`, `wall`): three cards at most, only
    where your open work meets another person's: a review or an answer
    waits, or two open changes name one ticket or change one repository.
    "Not today" hides a card until tomorrow, in your browser. Where
    your change waits on a person, `digest` adds a Slack draft, on a
    card for each of them: the reviews and mentions that ask for them,
    with no age and nothing of their own work. A required review with
    no joined reviewer is a card that names nobody.
  - Cheers (`kudos`, `badges`): one thanks at a time, in your own words,
    and last week's badges as stickers: green at the first try, a fix
    with its failing test, net lines deleted, and with a team, a review
    answered within the hour. A press on one says who. `hide=badges` on
    a roster line leaves that person out.
  - Small links lead to Decisions (`decisions`), every ruling of the
    areas past the 7 days of Decide (sd:15872); the Weekly recap
    (`recap`), which names one change still open for a review, with no
    age; Write a handoff (`handoff`), for whoever takes a work
    item next; and Skills and plugins (`catalogue`), those of your
    registered plugin repositories (sd:15874).
  - A view shows the forge's last answer at once. Past ten minutes it
    says the answer's time and refreshes it in the background. A press
    and a job wait for the new answer. A restart forgets it: the first
    look then asks the forge, and any other look waits for that answer.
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
  - Cheers can give through the company's recognition service, Bonusly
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
  - The catalogue gives a skill the score of `sd skill review --eval`,
    which it runs from this clone's `skills/lib/`, registered or not. It
    reads the answers recorded in its repository's
    `tests/fixtures/skill_evals/`. It asks no model, so a skill with no
    recorded answers is "not measured" or "not scored". No store holds
    an install count, so that column says "not known".
  - Publish writes the log as one Notion page per project, the wall as
    one more, and the goals as one more, under `team.notion_page`: a page's id or address. Each
    person who can open that page reads them. It needs the `research/`
    plugin, whose queue and drain write the page. A publish of a project
    first reads the comments on its page. Each becomes one question on
    Decide, with no author.
  - `sd-team digest` and `sd-team recap` are for a daily and a Monday
    job: each tells you once that messages wait. `digest` counts the
    people whose card on Worth a word offers a message, and nothing
    else: your own waiting items and open decisions are on Tasks and
    Decide, a thanks on Cheers. No command and no job drafts or sends.
  - For one contributor, `sd config set team.features
    wins,recap,badges,quest` is the whole setup. The recap also holds
    the badges and one line for each goal when those two are on.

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

The pack's built-in Skills page holds the prefix `skills`, so turn it
off before you register this one: `sd plugin remove skills`, then
`sd plugin add <checkout>/skills`. Registering `skills` or `hoa` changes
no `sd` verb yet: the core answers `sd skill`, `sd skill-adopt` and
`sd votes` with its own copies until sd-workflow sd:16812 drops them and
loads these. From then on each verb needs its plugin registered.

Registering `mail` changes nothing until the core calls it: sd-workflow
sd:13652 repoints the core's callers and drops its own copies. Both
copies keep their record and locks in the same state folder, so no
realm runs twice at once. The HOA, Mail, Mezmo and Team plugins
start each `claude` run through the core's `realm_sweep.ask` with
their own prefix, so the plugin's budget covers it, and Research reads
its accounts there. HOA, Mail and Research use the realm-free parts of
the core's `sweep`; `tests/test_mail_plugin.py` lists each, and sd:13652
keeps those parts in the core.

## Cutover

The cutover is one core change (sd:11260): the core registers no
`/hoa` or `/home` page of its own. Before it, the dashboard skips a
plugin's page and Machines names the collision. After it, both pages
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
- the hoa area and its open items (places): sd:13737

Since sd:13737 the core keeps no HOA or Home entry in those parts:
each plugin's `PAGE` declares its journal commands (with the
download's reader), its upload route and its Settings rows. Since
sd:14967 the core keeps no Home reader and no HOA sweep realm either:
Home's `PAGE` declares the tile's Read state action
(`home.sensor_read`) and the `/home/assistant` link, and HOA's its
sweep's reader (sd:15164). Home needs a core that has sd:14967; an
older one skips the plugin, and Machines names why.

A core change that drops one of these first fails
`tests/test_cutover.py` here.

The core also keeps the `vote` and `home_asset` tables for good: a
plugin runs no schema migration. The code that reads and writes them is
the plugins' own (sd:13736): `hoa/pages/lib/hoa_votes.py`, which
`sd votes` uses too, and `home/pages/lib/home_assets.py`.

## Checks

`make check` runs every test under `tests/`. The lane runs it as the
`sd/local-gate` check before a merge.

The tests load the plugins through the core dashboard: they find it
through `SD_PACK`, or the installed `sd` when that is unset. `make`
runs them on that core's `.venv` interpreter when it has one: the
research deck tests read decks with its python-pptx.

The core must hold sd-workflow sd:15783. The Home, HOA and Mezmo pages
link its Decide and Briefs with an area picked, and an older core opens
those links on every area, or on 7 days of briefs. `test_cutover` fails
on such a core.

## License

MIT. See [LICENSE](LICENSE). The IBM Plex fonts are not under it: the
files in `research/fonts/`, and their copies in
`research/lib/sd_research_fonts.py`, keep the SIL Open Font License in
[`OFL.txt`](research/fonts/OFL.txt).
