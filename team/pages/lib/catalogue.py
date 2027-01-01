"""The team plugin's catalogue (sd:15874): each plugin and skill the registered plugin repositories hold, with its score.

It reads the checkouts on this machine alone: no forge, no model, no person. A row names a repository, never an author.
A skill's score is what the evaluation of `sd skill eval` gives from the answers recorded beside it, so an answer that is not
there is "not scored", and nothing asks for it. No store holds an install count: that is "not known", never a zero."""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

from . import messages

EVALS = Path("tests/fixtures/skill_evals")
SECONDS = 10
#: The skills plugin's commands, in this clone: `sd_skill_eval` scores. That plugin need not be registered.
SKILLS = Path(__file__).resolve().parents[3] / "skills" / "lib"
#: Scores in a process of its own: another repository's pattern may never end, and only a process can be stopped.
SCORE = """import json, pathlib, sys
sys.path[:0] = sys.argv[1:3]
import sd_skill_eval
try:
    found = sd_skill_eval.eval_skill(pathlib.Path(sys.argv[3]), sys.argv[4], pathlib.Path(sys.argv[5]))
    print(json.dumps({"wins": found["wins"], "of": len(found["rows"]), "model": found["model"], "beats": found["beats_bare"]}))
except (sd_skill_eval.EvalError, OSError, UnicodeError) as error:
    print(json.dumps({"why": str(error)}))
"""


def _score(top: Path, skill: Path) -> str:
    """What the recorded answers say of the skill in the folder `skill`."""
    from sd_dashboard import pack_folders

    path = top / EVALS / f"{skill.name}.json"
    if not path.exists():
        return "not measured"
    if not all(each.resolve().is_relative_to(top) for each in (path, path.with_suffix(".answers.json"))):
        return "not scored: its eval is a link out of the repository"
    try:
        done = subprocess.run([sys.executable, "-I", "-c", SCORE, str(SKILLS), str(pack_folders()[1]), str(path), skill.name, str(skill.parent.parent)],  # noqa: S603
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=SECONDS, check=False)
        found = json.loads(done.stdout) if done.returncode == 0 else {"why": "the scorer failed"}
        if "why" in found:
            return f"not scored: {messages.line(str(found['why']).replace(f'{top}/', ''), 200)}"
        if type(found["wins"]) is not int or type(found["of"]) is not int:
            raise TypeError("a count is no number")
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as error:
        return f"not scored: the scorer gave no answer ({type(error).__name__})"
    return (f"better on {found['wins']} of {found['of']} prompts than bare {messages.line(found['model'])}: "
            + ("beats it" if found["beats"] is True else "not shown to beat it"))


def _skills(top: Path, folder: Path) -> list[Path]:
    """The skill folders of one plugin, or of the checkout itself. A link out of the checkout is left out."""
    return [path.parent for parent in ("skills", "contrib") for path in sorted((folder / parent).glob("*/SKILL.md"))
            if path.resolve().is_relative_to(top)]


def build(connection) -> dict:
    """The catalogue's `rows`, and the `state` and `reason` a checkout that did not read gives."""
    from sd_dashboard import settings_screen
    from sd_db import paths, repos

    remotes = {each["root"]: each["url"] for each in settings_screen.repositories()}
    for row in repos.registered(connection):
        try:
            remotes[str(paths.expand(row["path"]))] = row["remote"]
        except (ValueError, paths.PathRefused):
            continue
    offers: dict[str, list] = {key: [] for key in remotes}
    for offer in settings_screen.available(connection, []):
        offers.setdefault(offer["repo"], []).append(offer)
    rows, scored, unread, seen = [], [], [], set()
    for key in sorted(offers):
        remote = repos.parse_remote(remotes.get(key))
        slug = f"{remote.owner}/{remote.name}" if remote.kind == "github" else ""
        where = messages.line(slug or Path(key).name)
        if any(offer["prefix"] is None and offer["why"].startswith("Not installable: its checkout ") for offer in offers[key]):
            unread.append(where)
            continue

        def row(kind, name, folder, why):
            url = f"https://github.com/{slug}/tree/HEAD/{quote(folder.relative_to(top).as_posix())}" if slug else ""
            return {"what": f"{messages.line(name)} ({kind}, {where})", "url": url, "why": why, "since": "not known"}

        try:
            top = Path(key).resolve()
            if not offers[key] and not (top / EVALS).is_dir() or (slug.lower() or key) in seen:
                continue
            seen.add(slug.lower() or key)
            folders = {top, *(Path(offer["root"]) for offer in offers[key])}
            for offer in offers[key]:
                rows.append(row("plugin", offer["prefix"] or Path(offer["root"]).name, Path(offer["root"]),
                                messages.line(offer["why"]) or "only a skill has a score"))
            for skill in (skill for folder in sorted(folders) for skill in _skills(top, folder)):
                rows.append(row("skill", skill.name, skill, ""))
                scored.append((rows[-1], top, skill))
        except OSError as error:
            unread.append(f"{where} ({type(error).__name__})")
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (each, *_), said in zip(scored, pool.map(lambda job: _score(*job[1:]), scored)):
            each["why"] = said
    rows.sort(key=lambda each: each["what"].casefold())
    return {"rows": rows, **({"state": "partial", "reason": f"Not the whole list: {', '.join(unread)} was not read."} if unread else {})}
