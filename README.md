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

Register each with `sd plugin add <checkout>/<plugin>`, then restart
the dashboard. Each page serves once the core no longer serves its
route itself (sd:11260); until then the dashboard skips it and Health
names the collision.

## Checks

`make check` runs every test under `tests/`. The lane runs it as the
`sd/local-gate` check before a merge.

The tests load the plugins through the core dashboard: they find it
through `SD_PACK`, or the installed `sd` when that is unset.
