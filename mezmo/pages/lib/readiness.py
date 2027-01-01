"""Mezmo's Readiness view (sd:16524): which registered team repositories require an approval, checks and a ticket.

The design is `docs/work/2026-12-30-repo-readiness/design.md`. `run`, which `bin/sd-mezmo readiness` calls once a day, reads
GitHub with one query for `BATCH` repositories at a time and writes one database row; `document` reads that row alone, and
joins it to what this database knows: which repositories are registered, exempt, managed, and merged by the lane.

GitHub holds branch rules in two places, and a reader without admin rights gets both: `refUpdateRule` for classic protection
and `rules` for rulesets. A branch only a ruleset protects answers null for the first, so neither is enough alone.

| What fails | What the row then says | What puts it right |
| --- | --- | --- |
| `mezmo.owners` is unset | nothing is called or written; the run exits 1 and the view names the key | the setting |
| a whole batch: no answer, a timeout, an error that names no repository | each keeps its last facts and their time, with the reason; exit 1 | the next run |
| GitHub has no answer for one repository: renamed, no access | it keeps its last facts and their time, with the reason, and is marked not known, never a gap; exit 1 | the registry or the access |
| an error beside the data | the columns that rest on it are not known; exit 1 | the next run |
| more rules than one page | the columns that rest on them are not known | a second page in `FACTS` |
| the run is stopped, or its write fails | as it was: one transaction | the next run |
| no run for `OLD` | a ready repository no longer reads as ready, and the page says how old the read is | the job |
"""

from __future__ import annotations

import json
import re
import subprocess
from contextlib import closing
from datetime import datetime, timedelta

from sd_dashboard.active_sessions import elapsed
from sd_db import repos, writes
from sd_db.database import transaction
from sd_db.plugin_state import plugin_rows

ROW = "readiness"
BATCH, CALL_SECONDS, CHARS = 25, 60, 300
OLD = timedelta(days=2)
NO_OWNERS = "mezmo.owners is not set, so no repository is read"
#: `followRenames: false`: a registered name GitHub no longer has is not known, and not another repository's facts.
ASK = "r{n}: repository(owner: {owner}, name: {name}, followRenames: false) {{ ...facts }}"
FACTS = """fragment facts on Repository { isArchived object(expression: "HEAD:Jenkinsfile") { ... on Blob { text isTruncated } }
  defaultBranchRef { refUpdateRule { requiredApprovingReviewCount requiredStatusCheckContexts requiresCodeOwnerReviews }
    rules(first: 100) { pageInfo { hasNextPage } nodes { type parameters {
      ... on PullRequestParameters { requiredApprovingReviewCount requireCodeOwnerReview }
      ... on RequiredStatusChecksParameters { requiredStatusChecks { context } } } } } } }"""
#: Classic protection that asks for nothing, as `refUpdateRule` null means.
NO_RULE = {"requiredApprovingReviewCount": 0, "requiredStatusCheckContexts": [], "requiresCodeOwnerReviews": False}
#: A Groovy comment or string. A comment that never closes runs to the end.
TOKEN = re.compile(r"""//[^\n]*|/\*.*?(?:\*/|\Z)|'''(?:\\.|[^\\])*?'''|\"\"\"(?:\\.|[^\\])*?\"\"\"|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*\"""", re.S)
#: The code up to the string an `sh` step runs, with each earlier string cut to `""`: a named argument but `script` is no command.
SHELL = re.compile(r"(?<!\w)sh\s*\(?\s*(?:(?!script\b)\w+\s*:[^,()]*,\s*)*(?:script\s*:\s*)?\Z")
#: The Groovy string that holds one plain command, the lint, and no more. All other shell text proves nothing, and none is parsed.
#: `--format` is the one argument in use; with another, such as `--help`, the lint may check no message. A shell and npm tell
#: `NPM` from `npm`, so the case counts.
COMMAND = re.compile(r"""('''|\"\"\"|'|")\s*(?:npm run commitlint(?: --(?= --))?|npx (?:@[\w.-]+/)?commitlint(?:-config-[\w.-]+)?)(?: --format=\w+)?\s*\1""", re.A)
#: `COMMAND` as all that an `sh` step runs: what follows the string must not add to it, as `+` does.
RUNS = re.compile(r'"lint"\s*(?:[\w;,)}]|\Z)')
#: The shared step, and the word before it: on its line, any but `CALLS` makes it a definition; on a line above, one of `DEFINES`.
STEP = re.compile(r"(?<!\w)(?:(\w+)(\s+))?commitlint\s*\(", re.I)
CALLS = (None, "return", "else", "do")
DEFINES = ("def", "void", "boolean", "private", "protected", "public", "static", "final", "abstract", "synchronized")
#: What follows the arguments of a definition, whatever its type is.
BODY = re.compile(r"\s*(?:\{|throws\b)")
UNKNOWN = {"tone": "unknown", "text": ""}
BLANK = {"archived": False, "approval": UNKNOWN, "checks": UNKNOWN, "ticket": UNKNOWN, "read": "", "problem": "", "silent": False}


def _plural(count: int) -> str:
    return f"{count} repositor{'y' if count == 1 else 'ies'}"


def _rules(node: dict, kind: str) -> tuple[dict, list[dict]]:
    """The default branch's classic rule, and the parameters of its rulesets' rules of that kind."""
    branch = node["defaultBranchRef"]
    if branch is None:
        raise ValueError("no default branch")
    if branch["rules"]["pageInfo"]["hasNextPage"]:
        raise ValueError("more rules than one page holds")
    return branch["refUpdateRule"] or NO_RULE, [rule["parameters"] for rule in branch["rules"]["nodes"] if rule["type"] == kind]


def _approval(node: dict) -> tuple[str, str]:
    classic, rules = _rules(node, "PULL_REQUEST")
    count = max([classic["requiredApprovingReviewCount"] or 0, *(rule["requiredApprovingReviewCount"] for rule in rules)])
    if count < 1:
        return "warning", "None required"
    owners = classic["requiresCodeOwnerReviews"] or any(rule["requireCodeOwnerReview"] for rule in rules)
    return "ok", f"{count} approval{'' if count == 1 else 's'}{', code owners' if owners else ''}"


def _checks(node: dict) -> tuple[str, str]:
    classic, rules = _rules(node, "REQUIRED_STATUS_CHECKS")
    names = {*(classic["requiredStatusCheckContexts"] or []), *(check["context"] for rule in rules for check in rule["requiredStatusChecks"])}
    return ("ok", ", ".join(sorted(names))) if names else ("warning", "None required")


def _calls(code: str, step: re.Match) -> bool:
    """Whether the shared step is called at `step`, and not defined there. Arguments that do not end prove nothing."""
    word, gap = step.groups()
    if word in DEFINES or word not in CALLS and "\n" not in gap:
        return False
    depth = 0
    # shortcut: arguments of over 2000 characters are not known, so a broken file costs no long scan; raise it when one is real.
    for at, sign in enumerate(code[step.end() - 1:step.end() + 2000], step.end()):
        depth += {"(": 1, ")": -1}.get(sign, 0)
        if not depth:
            return not BODY.match(code, at)
    return False


def _lint(text: str) -> bool | None:
    """Whether a Jenkinsfile starts a commit lint; None when its code only names one, as a stage's name or a report's path does."""
    code, last, named = "", 0, False
    for match in TOKEN.finditer(text):
        code, last = code + text[last:match.start()], match.end()
        if match[0].startswith(("//", "/*")):
            code += " "
            continue
        named = named or "commitlint" in match[0].casefold()
        code += '"lint"' if COMMAND.fullmatch(match[0]) and SHELL.search(code[-300:]) else '""'
    code += text[last:]
    # shortcut: a call under a condition that never holds still counts, and a slashy string is read as code; run the
    # pipeline's own check when one is found.
    if RUNS.search(code) or any(_calls(code, step) for step in STEP.finditer(code)):
        return True
    return None if named or "commitlint" in code.casefold() else False


def _ticket(node: dict) -> tuple[str, str]:
    held = node["object"]
    if held is None:
        raise ValueError("no Jenkinsfile")
    if held["isTruncated"] or held["text"] is None:
        raise ValueError("the Jenkinsfile did not come back whole")
    lint = _lint(held["text"])
    if lint is None:
        raise ValueError("the Jenkinsfile names a commit lint, but no plain call of one was found")
    return ("ok", "Commit lint runs") if lint else ("warning", "No commit lint in the Jenkinsfile")


#: Each column, the field of the answer it rests on, and what reads it.
COLUMNS = (("approval", "defaultBranchRef", _approval), ("checks", "defaultBranchRef", _checks), ("ticket", "object", _ticket))


def _facts(node: dict | None, errors: dict[str, str]) -> dict:
    """What this answer changes of one repository's facts: with no answer for it, only that. `errors` holds GitHub's error by
    the field it names, `""` for the repository itself."""
    problem = next(iter(errors.values()), "")
    if node is None or "" in errors:
        return {"problem": problem or "GitHub gave no answer and no reason", "silent": True}
    found = {**BLANK, "archived": node.get("isArchived") is True, "read": writes.now(), "problem": problem}
    for column, field, judge in COLUMNS:
        reason = errors.get(field)
        if not reason:
            try:
                tone, text = judge(node)
                found[column] = {"tone": tone, "text": text}
                continue
            except ValueError as error:
                reason = str(error)
            except (KeyError, TypeError, AttributeError):
                reason = "GitHub's answer is not in the expected form"
        found[column] = {"tone": "unknown", "text": reason}
    return found


def read(specs: list[str]) -> dict[str, dict] | str:
    """GitHub's facts for each `owner/name`, or in a string why none of them was read."""
    asks = (ASK.format(n=n, owner=json.dumps(owner), name=json.dumps(name)) for n, (owner, name) in enumerate(spec.split("/") for spec in specs))
    try:
        done = subprocess.run(["gh", "api", "graphql", "-f", f"query=query {{ {' '.join(asks)} }} {FACTS}"], stdin=subprocess.DEVNULL,
                              capture_output=True, encoding="utf-8", errors="replace", timeout=CALL_SECONDS, check=False)
    except subprocess.TimeoutExpired:
        return f"no answer in {CALL_SECONDS} s"
    except OSError as error:
        return f"gh did not start: {error.strerror}"
    try:
        answer = json.loads(done.stdout)
        data, named = answer["data"], {f"r{n}": {} for n in range(len(specs))}
        for error in answer.get("errors") or []:
            alias, *path = error["path"]  # an error that names no repository spoils the batch
            named[alias].setdefault(path[0] if path and path[0] in ("defaultBranchRef", "object") else "", str(error["message"])[:CHARS] or "an error with no message")
        # gh exits 1 for an answer with errors, which the columns then carry; for any other reason it is no answer.
        if done.returncode and not answer.get("errors"):
            raise ValueError
        return {spec: _facts(data[f"r{n}"], named[f"r{n}"]) for n, spec in enumerate(specs)}
    except (ValueError, KeyError, TypeError, AttributeError):
        said = " ".join(done.stderr.split()).removeprefix("gh: ")[:CHARS]
        return said or f"GitHub's answer is not in the expected form (gh exit {done.returncode})"


def _repositories(connection) -> dict[str, dict] | None:
    """Each registered repository of an owner in `mezmo.owners`, once per remote, by its lower-case `owner/name`; None while that is unset."""
    settings = writes.read_settings(connection, ["mezmo.owners", "mezmo.exempt_repos"])
    owners, exempt = ({name.strip().casefold() for name in (settings.get(key) or "").split(",")} - {""}
                      for key in ("mezmo.owners", "mezmo.exempt_repos"))
    if not owners:
        return None
    found: dict[str, dict] = {}
    for row in repos.registered(connection):
        remote = repos.parse_remote(row["remote"])
        if remote.kind != "github" or remote.owner.casefold() not in owners:
            continue
        one = found.setdefault(f"{remote.owner}/{remote.name}".casefold(), {"repo": f"{remote.owner}/{remote.name}", "managed": False,
                                                                           "lane": False, "exempt": remote.name.casefold() in exempt})
        if row["managed"]:
            one["managed"] = True
            one["lane"] = one["lane"] or writes.policy_merge(row["declarations"]) == "auto"
    return found


def _held(connection) -> dict | None:
    """The stored row, each repository's facts whole: a row an earlier build wrote lacks the keys added since."""
    rows = plugin_rows(connection, "mezmo", ROW)
    held = json.loads(rows[-1]["body"]) if rows else None
    return held and {**held, "repos": {spec: {**BLANK, **facts} for spec, facts in held["repos"].items()}}


def run(opened, say) -> int:
    """One pass over the registered repositories. `opened` opens a database session, and none is open while GitHub answers.
    Exit 1: `mezmo.owners` is unset, or a repository was not read in full."""
    with closing(opened()) as connection:
        wanted = _repositories(connection)
    if wanted is None:
        say(NO_OWNERS)
        return 1
    specs, found = sorted(wanted), {}
    for start in range(0, len(specs), BATCH):
        batch = specs[start:start + BATCH]
        got = read(batch)
        found.update(dict.fromkeys(batch, {"problem": got}) if isinstance(got, str) else got)
    problems = [facts["problem"] for facts in found.values() if facts["problem"]]
    reason = f"{len(problems)} of {_plural(len(specs))} not read in full: {problems[0]}" if problems else ""
    with closing(opened()) as connection, transaction(connection):
        kept = (_held(connection) or {"repos": {}})["repos"]
        facts = {spec: {**kept.get(spec, BLANK), **found[spec]} for spec in specs}
        writes.record_state(connection, "watermark", key=f"mezmo:{ROW}", body={"reason": reason, "repos": facts})
    say(reason or f"{_plural(len(specs))} read")
    return int(bool(problems))


def _row(known: dict, facts: dict, now: datetime) -> dict:
    ticket = {"tone": "na", "text": "Does not apply"} if known["exempt"] else facts["ticket"]
    tones = {facts["approval"]["tone"], facts["checks"]["tone"], ticket["tone"]}
    old = not facts["read"] or now - datetime.fromisoformat(facts["read"]) > OLD
    return {"repo": known["repo"], "url": f"https://github.com/{known['repo']}", "managed": known["managed"],
            "tone": "unknown" if facts["silent"] else "warning" if "warning" in tones else "unknown" if old or "unknown" in tones else "ok",
            "approval": facts["approval"], "checks": facts["checks"], "ticket": ticket, "merges": "The lane" if known["lane"] else "A person",
            "read": facts["read"], "problem": facts["problem"]}


def document(connection, now: str) -> dict:
    """The view's rows: those with a gap first, then those not known, then the ready ones."""
    wanted, held = _repositories(connection), _held(connection)
    if wanted is None or held is None:
        return {"state": "unset", "rows": [], "reason": NO_OWNERS if wanted is None else
                "The collector has not run yet. A daily job on the hub runs `sd-mezmo readiness`."}
    at, new = datetime.fromisoformat(now), {**BLANK, "problem": "Registered since the last run"}
    rows = [_row(known, facts, at) for spec, known in wanted.items() if not (facts := held["repos"].get(spec, new))["archived"]]
    rows.sort(key=lambda row: ({"warning": 0, "unknown": 1}.get(row["tone"], 2), row["repo"].casefold()))
    ages = [age for row in rows if row["read"] and (age := at - datetime.fromisoformat(row["read"])) > OLD]
    aged = ages and (f"{_plural(len(ages))} {'was' if len(ages) == 1 else 'were'} last read more than 2 days ago, "
                     f"the oldest {elapsed(int(max(ages).total_seconds()))} ago.")
    reason = " ".join(filter(None, (aged, held["reason"])))
    return {"state": "partial" if reason else "read", "reason": reason, "rows": rows}
