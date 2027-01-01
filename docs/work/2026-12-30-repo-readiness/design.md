---
title: Repo readiness: a Mezmo view of which team repositories require an approval, checks and a ticket
created: 2026-12-30
item: sd:16524
---

# Design: repo-readiness

A path that starts with "pack" is in the sd-workflow repository.
The measured counts are in a note on sd:16524, not here: this repository is public.

## Problem

A team agrees on rules for each repository: a person approves, checks pass, and a commit names its ticket.
Nobody can see which repositories enforce them.

The GitHub plugin's Protection view answers part of this, and stops short for a team in three ways:

- It reads managed repositories only (pack `lib/sd_db/protection.py`, `_drop_not_polled`). Most team repositories are registered and not managed.
- Classic protection needs admin rights on GitHub. Without them the row says `unknown`, even where a review is required.
- It says nothing about tickets, or about who merges.

## Approach

One more view on the Mezmo page, **Readiness**, with one row per repository. A daily job reads GitHub and stores the answer; the view reads the store.

### What a row shows

| Column | Met | Gap | Not known | Source |
| --- | --- | --- | --- | --- |
| Approval | At least one approval is required; the cell adds "code owners" when they must approve | No rule requires one | The read failed | Both rule reads below |
| Checks | At least one check is required; the cell names them | None is required | The read failed | Both rule reads below |
| Ticket | The `Jenkinsfile` runs a commit lint | A `Jenkinsfile` without one | No `Jenkinsfile`, its text came back cut, or it names a lint and no plain call of one is found | The file's text on the default branch |
| Who merges | "The lane" or "A person": a fact, never a gap | | | The repository's `policy.merge` (pack `writes.policy_merge`), for a managed one; else "A person" |

- A repository in `mezmo.exempt_repos` shows "does not apply" under Ticket.
- The row's mark is Gap with any gap, else Not known with any unknown, else Ready. Gaps sort first, then Not known, then by name.
- The tally counts repositories: "N ready, N with a gap, N not known". There is no score.
- A filter picks All or Managed.
- Each row links to the repository. No row names a person.

### One query, two kinds of rule

GitHub answers two fields of a branch to a reader without admin rights. Both were tried on 2026-12-30 with such a login.

- `refUpdateRule` holds classic protection: the approval count, the check names, and whether code owners must approve.
- `rules` holds the active rulesets' rules, with the same facts in their parameters.

**Neither is enough alone.** A branch that only a ruleset protects answers null for `refUpdateRule`, which reads as "no protection".
The collector reads both and keeps the higher approval count and the union of the check names.

The same query takes the `Jenkinsfile`'s text, `isArchived` and the branch name. It asks for 25 repositories at a time.
The whole trial took 7 seconds with three queries at once, and cost 5 points of GitHub's hourly allowance.

### Which repositories

Each registered repository whose GitHub owner is in `mezmo.owners`, once per remote. An archived one is left out.
No new setting: both keys exist, and the Jenkins view reads the first.

### The commit lint test

The collector drops the comments from the `Jenkinsfile`, then looks for one of two calls:

- The shared step, `commitlint(...)`, in any case. A word such as `def` before it, on its line or the line above, or a body after its arguments makes it a definition, which reads as Not known.
- An `sh` step whose whole script is one plain command, in lower case as a shell tells case apart: `npm run commitlint`, `npx commitlint` or `npx commitlint-config-<name>`, the last two with or without a scope. Only `--format=<word>` may follow, after an optional `--` for `npm run`. With another argument, such as `--help`, the lint may check no message.

A pattern for the shared step alone missed all but one in the trial.
A file that names a lint in any other way reads as Not known: a stage's name, a flag, a report's path, or a script with another argument, a second command, a quote, a pipe or a comment. A form outside this list shows as Not known until someone adds it. The collector does not parse shell text, as each partial reading of it called some printed or disabled lint Met.

### Where the code goes

- `mezmo/pages/lib/readiness.py`: `run`, the collector, and `document`, the view's answer. It follows `jenkins.py`.
- `mezmo/bin/sd-mezmo readiness`: a second verb beside `jenkins`.
- `/api/mezmo/readiness` in `mezmo/pages/mezmo.py`, a section in `mezmo.html`, and `static/readiness.js`.
- One `state` row, `mezmo:readiness`, holds every repository's facts and the time of each read.
- A `local-cron-jobs` job on the hub runs the verb once a day. The job file is in the config folder, and machine-setup's profile gets its line.

### Options weighed

1. **A collector in the Mezmo plugin (chosen).** It serves unmanaged repositories, and the pack does not change. Cost: two readers of branch rules, so this view and Protection can differ on the same day.
2. **Teach the pack's Protection sweep the non-admin read.** One reader. Rejected for this item: the sweep leaves unmanaged repositories out on purpose, and a ticket rule does not belong in the pack. It is still worth doing for the managed rows that say `unknown`, as its own pack item.
3. **Run the query once and paste the table into the wiki.** Cheapest, and enough for one meeting. Rejected as the end state: nobody sees a rule that is dropped later. It stays the fallback if the view is late for the workshop.
4. **Read GitHub when the view opens.** No job and no row. Rejected: the page would wait seconds on each open, and show nothing when GitHub is down.

## Non-goals

- **Secret scanning.** GitHub shows that setting to admins only, so most rows would say "not known". The view's help says it is not read. It becomes a column once a login can read it.
- **Admin bypass.** The two fields do not say whether an admin can skip the rules. The help says "required" means required of a person without admin rights.
- **Changing a rule.** The view writes nothing to GitHub.
- **Publishing.** The table stays on the operator's dashboard. It lists where controls are missing, so sharing it is the operator's own step.
- **A figure per person or per team.**

## Failure table

| Step | State moved | Failure | Recovery | Test |
| --- | --- | --- | --- | --- |
| Start | none | `mezmo.owners` is unset | No call; the run names the key and exits 1; the view says the same | `test_with_no_owner_set_nothing_is_called` |
| Read | none | One query of 25 fails or times out | Those repositories keep their last facts and their old read time, with the reason; the others go on; exit 1 | `test_a_failed_batch_keeps_its_last_facts_and_says_when` |
| Read | none | GitHub does not answer for one repository: renamed, or no access | That row says Not known with the reason, never Gap; its cells keep the last facts and their read time; exit 1 | `test_a_repository_with_no_answer_is_not_known_and_no_gap` |
| Read | none | GitHub's answer holds an error beside data, or more rules than one page | The columns that rest on it say Not known; an error also exits 1 | `test_a_partial_answer_never_reads_as_a_gap` |
| Write | the one `mezmo:readiness` row | The run stops before or in the write | One transaction: the old row stays whole; the next run reads all again | `test_a_run_stopped_at_the_write_leaves_the_old_row` |
| View | none | No run yet, or a row's read is over two days old | "The collector has not run", or the age above the table; an old Ready shows as Not known | `test_an_old_read_no_longer_says_ready` |

## Acceptance criteria

- [ ] `make check` exits 0.
- [ ] A fixture protected by a ruleset alone, with `refUpdateRule` null, reads as Met for Approval and Checks.
- [ ] A fixture protected by classic rules alone reads the same.
- [ ] A fixture with neither reads as Gap, and one with an error reads as Not known.
- [ ] A `Jenkinsfile` whose only `commitlint` is in a `//` line reads as Gap.
- [ ] An exempt repository shows "does not apply" and can still be Ready.
- [ ] Two checkouts of one remote give one row; an archived repository gives none.
- [ ] On the hub, `sd-mezmo readiness` exits 0 in under 60 seconds, and its counts match the note on sd:16524 or the difference is explained.
- [ ] Three rows, one of each mark, agree with the repository's page on GitHub.

## Risks

- **A required check can be empty.** The view shows that a check with that name is required, not that it tests anything.
- **The ticket test is a text match.** A call under a condition that never holds still reads as Met. A lint that runs and does not fail the build still reads as Met. The cell says "commit lint runs", not "ticket enforced".
- **A lint outside Jenkins is missed.** With a `Jenkinsfile` beside it, the row shows a false Gap. The workshop is the check: an owner who disagrees names the file.
- **The operator's registry bounds the list.** A repository that is not registered here is absent, and the tally says "registered".
- **A deliberate exception shows as a gap.** A low-risk repository with no required approval is a Gap until the team agrees on such a class.

What ties the evidence to the subject: every GitHub fact of a row comes from one answer for one `owner/name` on its default branch, stored with that read's time.

## Open questions

No question stays open.

| # | Question | Ruling | Who ruled | Not taken |
| --- | --- | --- | --- | --- |
| 1 | May this add one verb and one daily job? | Yes: option 1 | The operator, 2026-12-30 | Run the query once for the workshop, option 3 |

Ruled by the lead, open to the operator's veto: secret scanning is left out until it can be read; "Who merges" is a fact and not a gap; a missing approval is a gap even on a low-risk repository.
