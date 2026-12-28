"""What type an area is, `work` or `personal`, as its plugin's page declares it (sd:16133), for code that picks an account
or files an item by it. An area's id says nothing: the day job's area is `mezmo` here and another word elsewhere.

A type that is not known raises `ValueError` with the reason, so a work document never goes to the personal account by
default. The realm words `work` and `personal` of `google.accounts.<realm>.email` and the sweeps are the types, not areas.
"""

from __future__ import annotations


def types() -> dict[str, str]:
    """Each area's type by its id, the core's own Personal too; `ValueError` while a plugin is skipped."""
    from sd_dashboard import places
    from sd_dashboard.v2 import plugins

    if not (plugins.LOADED or plugins.SKIPPED):  # a render or a sweep is a process the dashboard's start did not load
        plugins.install()
    return {**places.read_area_types(), "personal": "personal"}


def type_of(area: str, known: dict[str, str], rules: list[dict] | None = None) -> str:
    """The type of `area` in `known` (`types`). `rules` is the realm list that placed a repository: one no line names is
    Personal only while each work area has a line, as the repository may be that area's."""
    if area not in known:
        raise ValueError(f"no loaded plugin has the area {area}, so its type is not known")
    if area == "personal" and rules is not None:
        listed = {rule["id"] for rule in rules}
        missing = sorted(id_ for id_, kind in known.items() if kind == "work" and id_ not in listed)
        if missing:
            raise ValueError(f"no repository is listed for the work area {', '.join(missing)}, so this one may be its")
    return known[area]


def work_area() -> str:
    """The one area of type work; `ValueError` with none or more than one."""
    found = sorted(area for area, kind in types().items() if kind == "work")
    if len(found) != 1:
        raise ValueError("the work sweep files under the one area of type work, and "
                         + (f"there are {len(found)}: {', '.join(found)}" if found else "no loaded plugin has one"))
    return found[0]
