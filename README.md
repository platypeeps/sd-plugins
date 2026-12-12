# sd-plugins

Plugins for the sd workflow dashboard. Each folder here is one plugin that
`sd plugin add` registers: its manifest, its pages and the code behind them.

Personal pages (HOA, Home, Koi, Writing, research publishing, mail) live here
instead of in the dashboard core, so the core stays a general tool.

## Layout

- `<plugin>/` holds one plugin: its manifest, pages and code.
- `tests/` holds the tests `make check` runs.

## Checks

`make check` runs every test under `tests/`. The lane runs it as the
`sd/local-gate` check before a merge.
