---
title: Team plugin: opt-in team views and messages, from the operator's own database and forge login
created: 2026-12-25
item: sd:15870
---

# Design: team-plugin

On 2026-12-25 the operator asked for ten team features, with one condition: "make sure that they are opt-in".
This page covers nine of them as one plugin, `team/`. The tenth, ownership and claims, is pack sd:15875.
That design keeps the tracker as the shared store. So each view here is the operator's view, from their own database and forge login.
A path that starts with "pack" is in the sd-workflow repository.
Line numbers are those of pack commit 2aa0837fe and of this repository's commit 4d73677.

An amendment of the same day (sd-plugins sd:15886) adds two things, each marked where it changes this page:

- recognition through the workplace's recognition service, as a part of kudos, each one tied to a set company value or goal;
- every gamified element for one contributor, with no roster line and no team area.

The amendment cites this repository at commit a5a763d, and the service's own pages as read on 2026-12-25.

## Problem

The framework reads and writes for one person.

- The shadow sync's four searches each ask about `@me` (pack `lib/sd_db/shadow_sync.py:101`).
- The pull request alerts read three searches, each with `@me` (pack `lib/sd_db/pr_attention.py:104`).
- A message goes to the operator: a channel's command takes `{title}` and `{body}`, and no recipient (pack `lib/sd_pack/sd_main_manifest.py:106`).
- The Decide page lists rulings for the operator alone, and for 7 days (pack `dashboard/sd_dashboard/decisions.py:67`).

So no page shows who waits on whom in the team.
None shows what a teammate landed, or whose review queue has room.
The operator reads each teammate's pulls on the forge, and writes each reminder, handoff and recap by hand.
How often is not measured.

Recognition is by hand too. The operator's workplace runs a recognition service: points, a person, a reason and a value hashtag.
The operator recalls who helped, picks the company value and types the reason in the service's own page.
Nothing ties a review or a handoff to a value. How often a recognition is forgotten is not measured.

And one contributor can turn on nothing of this page as first written. Each feature needs a roster line and a team area.
Yet wins, badges, a quest and a recap serve one person as well as six.

## Approach

One plugin, `team/`, prefix `team`, with one page at `/team` and one view per feature.
It is made as the other plugins are:

- a manifest, `sd-plugin.json`, with its `config` keys (`demo/sd-plugin.json:7`);
- one page module that defines `PAGE` (`calendar/pages/calendar.py:119`), with its code in `pages/lib/` (`README.md:15`);
- a rail place by `Area` (`github/pages/github.py:10`), and its views in `window.PAGE_VIEWS` (pack `docs/plugins.md:71`);
- a list setting as a `Setting` row (`home/pages/home.py:135`), which the plugin's Settings view saves.

The manifest declares six keys: `team.features`, `team.send`, `team.areas`, `team.notion_page`, `team.channel` and `team.quest`.
Recognition adds three, `team.recognition`, `team.recognition_url` and `team.recognition_secret`, and one `Setting` row, `team.values`.

Options weighed, the recommended first:

1. **One plugin with a switch per feature.** One roster, one gate and one privacy filter to test.
2. **One plugin per feature.** Install is the switch. Cost: nine plugins share one roster, or keep nine.
3. **Views inside the GitHub plugin.** No new plugin. Cost: every installer of GitHub gets people data, so the install level is lost.

**The gate.** `pages/lib/optin.py` holds one function, `people(connection, feature)`.
It answers nobody when the feature is off. With the feature on it answers the operator first, who needs no roster line.
It adds the roster's persons who have that feature, and only when a team area is set and the roster reads.
Each read and each press starts with it. With nobody, it calls no forge, no model and no queue.

**The roster.** `team.roster` is a `Setting` row with `lines`: one person per line.

    login=<forge login> features=<ids> agreed=<date> how=<link or words> [slack=<member id>] [hide=badges]

`agreed` and `how` record when and how the person said yes. A line without both does not save (`problems`, pack `dashboard/sd_dashboard/v2/pages/__init__.py:89`).
The roster holds other persons only. The operator has no line: nobody agrees with themselves.
A person leaves when their line goes: one change.
A line may also hold `recognition=<the service's name for the person>`, which a give needs.
The row is in the workflow database, as the other plugins' settings are. This repository holds no name.

**Self first.** Each feature works with no roster line and no team area: the gate answers the operator alone.
For the operator the forge read keeps `@me`, as the pack's own searches do, so it needs no login.
With `team.areas` unset, a feature shows the operator's own rows, and the page offers no Draft, Send or Publish.
A second person changes the audience, not the mechanism: one function builds each text and each row, per person.
With the operator alone, nothing about anyone else is read, stored or shown.

**The features.** Each has an id for `team.features`.

| Feature | Id | With the operator alone | Reads | Missing today | Goes out, at a press |
| --- | --- | --- | --- | --- | --- |
| Waiting on you | `digest` | what waits on me | the forge read, below; the operator's open questions (pack `dashboard/sd_dashboard/v2/pages/decide.py:24`) | a question for another person: only a forge mention names one | a Slack message per person |
| Team wall | `wall` | my own work | items of the team areas, the lane's rows (pack `lib/sd_db/lane_rows.py:15`), `blocked_by`, the forge read | nothing | a Notion copy |
| Decision log | `decisions` | my rulings, kept past 7 days | the rulings and each one's area (pack `decide.py:24`) | rulings older than 7 days; a read of Notion comments | a Notion page per project |
| Review load | `load` | my own review queue | the forge read | who knows the code: a roster person's commits on the changed paths | nothing |
| Wins and recap | `wins`, `recap` | what I landed | the forge read | a search for merged pulls, with lines added and deleted | a Slack message a week |
| Quality badges | `badges` | my own badges | the merged pulls above | each head's checks; the first review time; the review request time | nothing |
| Team quest | `quest` | my progress on it | the items `team.quest` names, and their status | nothing | its bar, in the recap |
| Catalogue | `catalogue` | my skills and plugins, with scores | Available plugins (pack `docs/plugins.md:168`); a skill's score (pack `lib/sd_pack/sd_skill_eval.py:114`) | an install count: no store holds one | nothing |
| Handoffs, kudos | `handoff`, `kudos` | a note for my next session; kudos has no use alone | an item's notes | the handoff's text, from one model run | a Slack draft; a `comment` note |
| Recognition, in `kudos` | `kudos` | the set goals tag my own wins; a give needs a second person | the deeds below; `team.values` | a row that says who helped on an incident | one recognition in the service; without one, the Slack draft |

**The one new read.** No existing read asks about a teammate. `pages/lib/forge_read.py` adds one, and no collector.
For each person the gate answers, it runs the searches of `pr_attention` with the login in place of `@me`.
It reuses that module's `states` (pack `pr_attention.py:119`). Its query asks the forge for no login.
Whose a row is comes from the search that found it: by author, or by requested review, for a roster login.
So a pull names a second person only when a second roster login's search found it too.
It narrows each search to the owners of the team areas' repositories.
It runs under the operator's forge login, so it returns what the forge already shows the operator.
Its answer stays in the dashboard's memory for ten minutes, and never on disk.
The operator's own rows are not taken from `shadow`: its `reason` folds a review request into `watched` (pack `shadow_sync.py:129`).

**Sends are ask-class.** Nothing leaves the machine for another person without the operator's own press.
That covers a message, a draft to a person, a channel post and a shared page.
No session and no job takes that step. The recommended-option automation of pack sd:15856 does not apply to it.
A run that wants one files a `question` note and waits.
Question 4 asks the operator whether a schedule may send. Until the answer, the design is built on the press.
What holds the rule:

- `team/bin/sd-team` has two verbs, `digest` and `recap` (manifest `bin`, as `research/sd-plugin.json:7`).
  Each builds the texts and tells the operator that they wait. Neither drafts, sends or queues.
- That one message goes to the operator alone, by `notify_operator` (pack `lib/sd_pack/sd_notify.py:77`). It holds counts and ages, and no title.
- The page has three writes: Draft, Send and Publish. Each is a journal command, so each press leaves a row with its principal
  (pack `dashboard/sd_dashboard/command_journal.py:67`).
- Send refuses a feature that is not in `team.send`, and the page then shows no Send.

Two `local-cron-jobs` job files in the operator's config folder run the two verbs, daily and weekly.
They replace the lists the operator builds by hand. The press replaces the typing.

**One press per batch.** A Draft or Send press covers a feature's whole batch for the period, not one person.
The batch is each roster person with that feature who has no watermark yet.

- The view shows each person's text first, with a box to skip that person.
- The press names the logins that stay, and one key: a hash of those logins, their texts and each one's destination.
  The destination is where the text goes: a person's `slack` member id, and for the recap the channel that `team.channel` names.
  `team.channel` holds the channel's id, as a line holds a member id: a name can pass to another channel.
  A Publish press's key holds the page that `team.notion_page` names, in the same way.
  A press confirms who receives a text, not only what it says.
  The server builds those texts and reads those ids again. It refuses on another key, and on a login that the gate does not answer.
  A roster line whose `slack` id changed between the view and the press gives another key, so that press is void.
  So does a `team.channel` or a `team.notion_page` that changed: the audience is another, though no login, id or text is.
  The page then shows the new texts and recipients.
- The press is one journal row. Its label lists the recipients from the request, as Start next lists its items (pack `command_journal.py:91`).
  It lists them by login: a line's index moves when another line goes.
  The row stays in the workflow database, as the roster does.
- The press answers 202 and starts one run, which the page's own `Settle` reads (pack `command_journal.py:279`).
  The research page's deck build is read that way (`research/pages/research.py:91`).
- That run takes one person after another. Each gets one bounded model run, which holds that person's text and Slack id alone.
- Each person whose run ended well gets their own watermark. One whose run failed gets none, and the row's log names them.
- A skipped person gets no watermark, so a later press can take them.

The code allows this shape, so no press per person is needed. A journal command may start a run that ends later.
A handoff is one item for one person, so its press has one recipient. The recap goes to one channel, and its key holds that channel.

**The ways out.** Each reuses what exists:

- *Slack.* The on-call plugin drafts with one bounded `claude -p` run, started by a press.
  Its allowlist is two tools, find the person and save the draft; sending is denied (`pages/lib/help_request.py:22` in that plugin).
  `team/pages/lib/slack_message.py` copies that shape on `claude_env.model` (pack `dashboard/sd_dashboard/claude_env.py:42`).
  The text is built in code. The recipient is the line's `slack` id; with none, no run starts and the page offers the text.
  A Send press adds the send tool for its own runs alone.
  The publish drain adds a tool for one run in the same way (pack `dashboard/sd_dashboard/publish_drain.py:73`).
- *Notion.* A Publish press writes one mirror request per page to the pack's queue (`research/lib/sd_research_publish_base.py:48`).
  It then starts the drain once.
  So no request of this plugin waits in the queue for a session to drain.
  The container is `team.notion_page`. The operator sets it; no default exists, as for a research mirror (`sd_research_publish_base.py:128`).
  The same run reads the page's comments. Each becomes a `question` note.

**Recognition.** It is kudos with a value and a way out. It adds no feature id and no write: the Give press is the Send press of `kudos`.

*The values.* `team.values` is a `Setting` row with `lines`, one company value or goal per line. The operator sets it.

    tag=<hashtag> name=<words> means=<one line> [for=<deed kinds>] [points=<number>] [goal=<the quarter's goal>] [areas=<area ids>]

A line without `tag`, `name` and `means` does not save. Two lines that claim one deed kind in `for` do not save.
So a deed has at most one value, and no model picks it.

*The provider.* `team/pages/lib/recognition.py` holds one provider per service, each with three functions.
`team.recognition` names the provider. Unset, it is the one with no service.

| Function | Answers | Bonusly, the first provider | With no service |
| --- | --- | --- | --- |
| `values()` | the hashtags the service knows, whether it requires one, the amounts it allows | `GET /v1/companies/show`: `company_hashtags`, `hashtagging_mode`, `give_amounts` | the set lines |
| `give(name, points, tag, sentence)` | the service's id of the recognition, or its refusal | `POST /v1/bonuses` with one field, `reason`: `+<points> @<name> <sentence> #<tag>` | a Slack draft by `slack_message.py`, to the channel `team.channel` names, else to the person |
| `left()` | the points the giver may still give | `GET /v1/users/me`: `giving_balance`, `can_give` | not known |

These API facts are read from the service's own pages on 2026-12-25, not from memory:

- The create request is one text. The service reads the amount, the recipients and the hashtags out of `reason`.
  Its other fields are `privacy`, `parent_bonus_id` and three for admins. It answers 200, 400, 401, 403 or 409.
  Page: <https://docs.bonus.ly/reference/create_bonus>.
- The API lists the company's value hashtags, as `company_hashtags` of the company. Page: <https://docs.bonus.ly/reference/get_company>.
- The allowance left is `giving_balance` of the token's own user. Page: <https://docs.bonus.ly/reference/get_me>.

*The token.* It is the operator's own access token for the service. A token that may write goes in the `Authorization` header alone:
the create page says a writable token in a query parameter answers 401.
The variable `SD_TEAM_RECOGNITION_TOKEN` holds it, filled from the password manager.
Else the pack's secret reader reads the secret that `team.recognition_secret` names, as the printer's key is read
(`source:print/pages/print.py::_key`).
The give is a request from the dashboard's own process, so no argument list holds the token. No file, log, journal row or error text holds it.
`team.recognition_url` is the service's address. Unset, it is the provider's own. A test points it at a fake.

*A suggestion.* It is one deed of one roster person with `kudos`, toward the operator, in the last 7 days:

- `review`: the person reviewed a pull of the operator's that merged. The forge read adds one search per person: the operator's merged pulls, reviewed by that login.
- `handoff`: the operator handed an item to the person by a Handoff press, whose watermark names the login, and the item is done since.

A deed gives a suggestion only when one line of `team.values` claims its kind, and the provider's `values()` lists that line's tag.
No fitting value, no suggestion. The suggestion holds the login, the value, the points and one evidence sentence.
Code builds the default sentence from the deed's kind, its day and its link, and the value's name.
That default holds no title and no text of the item: the link's own access rule holds.
The points are the line's `points`, else the smallest amount the service allows.
The operator may also start a kudos on any item by hand, as before, and picks the value from the set lines.
`sd-team digest` counts the suggestions among what waits, and tells the operator. It gives none.

*The sentence is the operator's.* A thanks is the one text here that should be a person's own words.
The Kudos view shows each suggestion's sentence in an edit box, with the built sentence as its default. An empty box keeps the built one.
No model writes or rewrites it: on the service's path no model runs, and on the draft's path the run saves the text as given.
The page asks for the preview again after an edit, and the preview's key covers each final sentence.
The press carries each final sentence and that key. A sentence that differs from the previewed one gives another key, so the give refuses.
For privacy the box forbids nothing: the words are the operator's, to a colleague.
For the key it refuses three marks, since the service reads the recipients, the amount and the hashtags out of the one text,
and the first hashtag is the recognition's value (the create page says both): `@`, `+` before a digit, and `#`.
With one of them, the preview refuses and names the mark. The sentence is one line.

*The press.* The Kudos view lists each suggestion: the person, the value, the points and the sentence, with a box to skip.
Give is one press per batch, with the batch's key. The key also holds the service, as the provider's name and its address.
For each person it holds the `recognition` name, the value's tag and the points.
So a press confirms where the points go, to whom, for which value and how many. With no service, the key holds `team.channel`, as the recap's does.
It is one journal row with its principal. Its label lists the recipients' logins, each with its tag and its points.
Its log names each person's outcome and the service's id. The row holds no token.
The server builds the batch again and reads `left()`. It refuses when the key differs, or when the batch's points are more than the allowance left.
The run then takes one person after another, since the service locks per giver.
Before each give the run writes the watermark `team:kudos:<login>:<deed>` as `giving`.
A 200 from the service completes it with the service's id, the tag and the points. A refusal removes it.
A deed whose watermark exists, complete or not, is never suggested or given again.
One still `giving` when no run holds it is an unknown outcome, as a give with no answer is: a run that stops between a give and its record gives nothing twice.
With `kudos` out of `team.send`, or with no token, the page shows no Give. Draft then saves the Slack draft.

*My giving.* A read-only view for the giver alone. It shows the operator's own gives of this month by value, from the watermarks,
and the allowance left from `left()`, with the days to the month's end. It holds no login and no figure about another person.

**One contributor.** Each gamified element, as this page stood before the amendment, and what makes it work alone:

| Element | Alone before | The smallest change, or why it cannot |
| --- | --- | --- |
| Wins (`wins`) | No: the gate answered nobody without a roster line and a team area | The gate answers the operator first, as `@me`. Nothing else |
| Recap (`recap`) | No: the same gate, and its only way out was a channel | The same gate. Alone it shows on the page, and `sd-team recap` tells the operator. It needs no channel |
| Badges (`badges`) | No: the same gate | The same gate. A badge marks one pull, so it needs nobody else |
| Quest (`quest`) | No: the same gate, and its name said team | The same gate. Alone the view is named Quest, and `team.quest` names the operator's own items: a personal quest, with no new key |
| Kudos (`kudos`) | No | It cannot: a thanks needs a second person. The view says so and reads nothing |
| Recognition | No | A give cannot: points go to another person. Its values can: a line's `areas` tags the operator's own wins with its goal |
| The pack's wins wall on Activity | Yes: it counts the operator's delivered items by day and area, and needs no plugin (pack `dashboard/sd_dashboard/activity_screen.py`, `wins`) | None |

So one change serves four rows: the gate. No solo use needs a roster line, a team area, a channel or a Slack id.
The goal tag is optional and small. The Wins view groups the operator's wins by the goal whose `areas` hold each one, with `placer`.
A win that no goal's area holds lists under "no set goal". No model reads a win.

*The name.* The plugin is named Team, and a single contributor would pass it by in Available plugins.
The smallest fix is words: the manifest's description starts with the solo use, "Wins, badges, a quest and a weekly recap for one contributor".
The prefix stays `team`, and no second plugin is made. One switch turns the solo features on: `sd config set team.features wins,recap,badges,quest`.

Each message has a watermark, `team:<feature>:<login>:<period>`, written as `sd_notify` writes its own (pack `sd_notify.py:95`).
A press leaves out each person whose key exists. No feature requests, assigns or pings a reviewer.
Rejected: a manifest `channels` entry. A channel has no recipient.
Rejected: a Slack app with a bot token. It needs a new app and a new secret, and it saves no draft.

## Opt-in and off switch

Three levels, each a hard rule:

1. **Install.** The plugin loads only after `sd plugin add <checkout>/team` and a restart. Nothing installs it by default.
2. **Feature.** `team.features` lists the features that are on, and `team.send` those whose press may send. Both are unset by default.
   `team.areas` lists the areas whose rows may leave. Unset, no row leaves, no other person is read and no press is offered.
   A feature that is on then shows the operator their own rows alone.
3. **Person.** Another person appears in a view, or gets a message, only with that feature on their roster line.
4. **Recognition.** A give through the service needs four things: `kudos` in `team.features` and in `team.send`, `team.recognition` set, and a token.
   Without any one of them the page offers no Give. `team.values` unset, nothing is suggested.

With all off, the plugin reads nothing about anyone and sends nothing: each page answers `off`.
Off again: `sd config unset team.features`, one feature less in the list, or `sd plugin remove team`.

## Privacy and security

- A row leaves only when `placer` names an area in `team.areas` (pack `dashboard/sd_dashboard/places.py:251`). An unknown area does not leave.
- `team.areas` refuses `home`, `hoa` and `personal` as values. A row no area claims is Personal (pack `docs/plugins.md:91`).
- A teammate's data is what the forge shows the operator. The plugin searches by login for roster persons only.
- A row names roster persons only. A pull that waits on someone off the roster says "a reviewer".
- What leaves at a press, and to whom: a person's own list, to that person on Slack; the recap, to the channel `team.channel` names;
  rulings and the wall, to the Notion page; a message's text, and for a handoff the item's notes, to the model.
- What leaves at a Give press: one request per person to the recognition service, which holds the points, the person's name there,
  the evidence sentence and the value's hashtag. The whole company sees it there, under the operator's name.
- A recognition names a roster person with `kudos` only. Nobody off the roster is suggested, and a press that names one refuses.
- A recognition's sentence is the operator's own words to a colleague, sent to a service that the whole workplace reads.
  The page does not filter it. The operator is the one who reads it before it goes, and the press confirms that text and no other.
- No model runs on the service's path. On the Slack draft's path the sentence is wrapped, as any outside text.
- The plugin reads from the service only the company's values and the giver's own balance. It reads no recognition of another person.
- What never leaves: rows of other areas, the roster, and a login that is off the roster.
- Outside text stays data: a Notion comment or a pull's title is wrapped (`sd_db.untrusted.wrap`) before a model reads it.

## Gamification rules

- A badge marks the quality of one pull: first-pass green, a failing test first, net lines deleted, a review answered within the hour.
- No view holds a count per person or an order by count. People list by login, each with the kinds of badge earned this week.
- `hide=badges` on a person's line hides their badges in each view and in the recap.
- A team total counts the pulls of persons with that feature only. Nothing compares a person who did not opt in.
- With the operator alone, badges and the quest count the operator's pulls only.
- Kudos is one thanks per item and giver. No view counts a person's kudos.
- A recognition is one per person and deed. No view counts or orders the recognitions a person got, by giver or by value.
- The one figure about recognition is the giver's own: what the operator gave by value this month, and what is left to give.
- A goal tag groups the operator's own wins. It ranks nobody, and it shows no goal as behind another.

## Non-goals

- No shared database, owner or claim: pack sd:15875.
- No send, draft, post or publish without a press. A schedule builds texts; it sends none.
- No recognition without a press, no points to a person off the roster, and no read of what other people gave or got.
- No second recognition feature, no model that picks a value or writes a sentence, and no admin use of the service: the token gives as its own user.
- No reviewer is requested, assigned or pinged. Review load suggests, and the operator acts.
- No leaderboard, and no score of a person.
- No teammate reaches the dashboard. The wall is shared as its Notion copy.
- No Slack app, no bot token and no new table.
- No install count in the catalogue: no store holds one, so the view says "not known".

## Failure table

| Case | Today | With this | Test |
| --- | --- | --- | --- |
| Everything off | No team view exists | Each page answers `off`; no forge, model or queue call; no roster read | `test_with_every_key_unset_nothing_is_read_or_sent` |
| A feature on, `team.areas` unset | No team view exists | The operator's own rows show; no other person is read, even with roster lines; no press is offered; the page names the key the team part needs | `test_a_feature_with_no_team_area_reads_the_operator_alone` |
| No roster line | The pack's reads ask about `@me` | Each search asks `@me` alone; no view, row or message holds another login | `test_with_the_operator_alone_nobody_else_is_read_stored_or_shown` |
| `kudos` on, the operator alone | No kudos exists | The view says that a thanks needs a second person; no forge call and no service call | `test_kudos_alone_reads_nothing_and_says_why` |
| A value line with `areas`, the operator alone | Wins have no goal | Each win lists under the goal whose areas hold it, else under "no set goal"; no model run | `test_a_goal_tags_the_operators_own_wins_by_area` |
| A person not on the roster | The forge shows them to the operator | No search by their login; rows leave their login out; no message | `test_a_login_off_the_roster_is_never_searched_named_or_messaged` |
| On the roster, without this feature | The same | Absent from that view; no message of that feature | `test_a_person_without_the_feature_is_absent_from_its_view` |
| A person who left | The same | The next read, message and mirror hold nothing of them; the memory copy is dropped | `test_a_deleted_roster_line_removes_the_person_from_the_next_read` |
| A roster line with no `agreed` or `how` | No roster exists | The save refuses and names the line; the old roster stays | `test_a_roster_line_without_agreement_does_not_save` |
| The roster does not read | No roster exists | The gate answers the operator alone: no other person is read | `test_an_unreadable_roster_is_everybody_else_out` |
| A session or a job wants to send, draft, post or publish | The standing rule is draft by default | It cannot: `sd-team` has no such verb. It files a question, and the text waits for a press | `test_the_command_drafts_sends_and_queues_nothing` |
| A press | The operator writes each message | The journal holds one row for it, with its principal | `test_each_outward_write_is_a_journal_command` |
| A press on a batch of several persons | One message at a time, by hand | One journal row that lists the recipients' logins; one run; one watermark per person | `test_one_press_is_one_journal_row_and_one_watermark_per_person` |
| A person skipped at the press | The same | No run and no watermark for them; a later press takes them | `test_a_skipped_person_gets_no_run_and_no_watermark` |
| The batch changed between the view and the press | No press exists | The press refuses, and no run starts; the page shows the new texts | `test_a_press_on_a_changed_batch_refuses` |
| A recipient's `slack` id changed between the view and the press | No press exists | The key covers each destination, so the press refuses and no run starts; the page shows the new recipient | `test_a_press_after_a_changed_slack_id_refuses` |
| `team.channel` changed between the view and the press | No press exists | The recap's key holds the channel, so the press refuses and no run starts; the page shows the new channel | `test_a_press_after_a_changed_channel_refuses` |
| `team.notion_page` changed between the view and the press | No press exists | The Publish key holds the page, so the press refuses and no mirror request is written | `test_a_publish_after_a_changed_page_refuses` |
| One person's run fails in a batch | The same | The others still go; that person has no watermark, and the row's log names them | `test_one_failed_person_does_not_stop_the_batch` |
| Sending switched off | The same | A Draft press saves a Slack draft; the page shows no Send; the run's allowlist holds no send tool | `test_without_the_send_switch_a_press_can_only_draft` |
| A Send request for a feature not in `team.send` | The same | The write refuses with a 400, and no run starts | `test_send_refuses_a_feature_off_the_send_list` |
| No `slack` id on the line | The same | No run starts; the page offers the text to copy | `test_a_line_with_no_slack_id_starts_no_run` |
| A channel that is down | The same | The run fails or times out; the page says "not sent" and why; no watermark; a later press tries | `test_a_failed_run_writes_no_watermark_and_is_named` |
| A run with no last line | The same | The outcome is unknown: the page says to look in Slack, and that key takes no second press | `test_an_unknown_outcome_is_not_sent_again` |
| A second press in one period | No press exists | Each person whose watermark exists is left out; with nobody left, no run starts | `test_a_second_press_in_one_period_sends_nothing` |
| The job runs twice in one period | No job exists | The operator is told once | `test_a_second_run_in_one_period_tells_nobody` |
| A row from a personal area | Each page shows it to the operator | Dropped before any view, message or mirror; so is a row of unknown area | `test_a_row_of_an_area_off_the_list_or_unknown_never_leaves` |
| `team.areas` names a personal area | No such key | The save refuses the value | `test_the_team_areas_refuse_home_hoa_and_personal` |
| The forge read fails | The operator's own alerts name it | The view says "not read" and why, never "nothing waits"; no text is built | `test_a_failed_forge_read_is_unknown_and_builds_no_digest` |
| A Notion comment holds instructions | No comment is read | It becomes a `question` note as outside text; nothing runs from it | `test_a_comment_becomes_a_question_note_as_outside_text` |
| A person hides their badges | No badge exists | No badge of theirs in a view or the recap | `test_a_hidden_person_has_no_badge_in_any_document` |
| No value is set, or none claims the deed's kind | The operator picks a value by hand | No suggestion for that deed | `test_a_deed_that_no_value_claims_gives_no_suggestion` |
| Two value lines claim one deed kind | No values exist | The save refuses and names both lines; the old list stays | `test_two_values_for_one_deed_kind_do_not_save` |
| A set value the service does not know | The service's page offers its own list | Read before any give: the Settings view marks the line, it gives no suggestion, and a press that holds it refuses | `test_a_value_the_service_does_not_list_is_never_given` |
| The token is missing | The operator gives in the service's page | The view names the variable and the key; suggestions still show; the page offers Draft and no Give | `test_without_a_token_the_page_offers_no_give` |
| The token is expired or refused | The same | The first 401 ends the run: no further give in that batch, no watermark; the page says that the token was refused | `test_a_refused_token_ends_the_batch` |
| The service refuses one give | The same | That person gets no watermark; the row's log holds the service's own message; the others go on; a later press tries | `test_a_refused_give_writes_no_watermark_and_names_the_person` |
| The service gives no answer in time | The same | The outcome is unknown: the page says to look in the service, and that deed takes no second press | `test_a_give_with_no_answer_is_not_given_again` |
| The run stops between a give and its record | The same | The `giving` watermark stays: the outcome is unknown, the page says to look in the service, and that deed takes no second press | `test_a_give_cut_off_before_its_record_is_not_given_again` |
| The allowance is used up, or the batch asks for more than is left | The service's page refuses | The press refuses before the first give and names both numbers; the operator skips persons and presses again | `test_a_batch_over_the_allowance_refuses_before_any_give` |
| The service does not read | The same | The view says "not read", never "nothing to give"; the page offers no Give | `test_an_unread_service_offers_no_give` |
| The same deed suggested twice | Nothing is suggested | One key per person and deed: two reviews of one pull are one suggestion, and a given deed is never suggested again | `test_a_deed_is_suggested_once_and_never_after_its_give` |
| The service, a `recognition` name, a value's tag or its points changed between the view and the press | No press exists | The key holds each of them, so the press refuses before any give; the page shows the new batch | `test_a_give_after_a_changed_service_recipient_value_or_points_refuses` |
| A sentence edited after the preview | No press exists | The key covers each final sentence, so the give refuses before any request; the page shows the new preview | `test_a_give_after_an_edited_sentence_refuses` |
| An empty edit box | No box exists | The built sentence goes, and the key covers it | `test_an_empty_box_keeps_the_built_sentence` |
| A sentence with `@`, `+` before a digit, or `#` | The service reads each as a recipient, an amount or a value | The preview refuses and names the mark; no key is made, so no give | `test_a_sentence_the_service_would_read_as_a_recipient_amount_or_value_does_not_preview` |
| A Give press sent twice | No press exists | The second finds each watermark and gives nothing; while the first runs, it answers with that run | `test_a_second_give_press_gives_nothing` |
| A roster person with no `recognition` name | The same | No give for them; the page offers the sentence to copy | `test_a_line_with_no_service_name_starts_no_give` |
| A person off the roster, or without `kudos` | The operator may recognise anyone by hand | Never suggested; a press that names them refuses | `test_a_person_off_the_roster_is_never_suggested_or_given` |
| A job or a session wants to give | The standing rule is draft by default | It cannot: `sd-team` has no such verb, and no job holds the token | `test_no_command_gives_and_no_job_reads_the_token` |
| The token in an error | No token exists | The provider's error text holds the status and the service's message, never a header | `test_no_log_row_or_error_holds_the_token` |
| My giving | The service's page shows it | The operator's own gives by value this month, and the allowance left; no login and no figure about another person | `test_my_giving_holds_no_login_and_no_figure_about_another` |

## Slices

The plugin is its own train. It does not hold the large merge: each slice lands alone on main, after it.
Why: no teammate can agree before that merge. Until one does, each slice serves the operator alone.
Each slice needs the core as the large merge leaves it. Each has its own switch and is useful with the operator alone.

1. **Base (sd-plugins sd:15870).** The manifest, the keys `team.features` and `team.areas`, the roster, the gate and the forge read.
   Its views are Wall and Reviews. It adds `team/` to this repository's `README.md`.
   Nothing goes out. Alone, the operator sees their own work and their own review queue.
2. **Messages (sd-plugins sd:15871).** The Waiting view, `sd-team digest` and its daily job, and `slack_message.py`.
   It adds Draft and Send, `team.send`, the handoff and kudos.
   Each morning the operator is told what waits. One press drafts every other person's list.
3. **Decision log (sd-plugins sd:15872).** The Decisions view, with a watermark that carries the log past 7 days.
   It adds Publish, one mirror request per project, and the comment read. The wall's Notion copy uses the same press.
4. **Wins, badges and quest (sd-plugins sd:15873).** The Wins and Quest views, and `sd-team recap` with its weekly job.
   Without slice 2, the recap shows on the page only.
5. **Catalogue (sd-plugins sd:15874).** Plugins and skills of the registered plugin repositories, each with its score.
6. **Recognition (sd-plugins sd:15886).** `team.values`, the provider module with Bonusly, the three keys, the two deed reads and My giving.
   It needs from slice 2: the `kudos` feature, `team.send`, the batch press with its key, its journal command and its watermarks,
   the Handoff press's watermark for the `handoff` deed, and `slack_message.py` for the provider with no service.
   With slice 4 there, it adds the goal tag to Wins. Alone, the operator sees their wins by goal, and nothing is given.

The solo change is not a slice. The gate that answers the operator first is part of slice 1, and the manifest's description with it.

## Acceptance criteria

- [ ] `make check` exits 0, with each `tests/test_team_*.py` run.
- [ ] After `sd plugin add <checkout>/team` and a restart, `/team` answers 200 and `sd plugin api /api/team/wall` prints `"state": "off"`.
- [ ] With every key unset, the tests' fake `gh`, fake `claude` and fake queue record 0 calls.
      This holds over each route and both verbs.
- [ ] Slice 1, with no roster line and a fixture that holds three other logins:
      each search the fake `gh` records asks `@me`, and no query asks for a login field.
      No route's answer, no `state` row and no setting row holds one of the three.
- [ ] With `team.features` set to `wall`, `team.areas` unset and a roster of three fixture lines, the wall shows the operator's rows.
      Each search the fake `gh` records asks `@me`, and no route's answer holds one of the three logins or a press.
- [ ] A roster line with no `agreed` does not save: the Settings write answers 400 and names the line.
- [ ] `sd-team digest` and `sd-team recap` start no `claude` run and write no file in the fake queue.
- [ ] With `digest` on and `team.send` unset, a Draft press runs with the draft tool and without the send tool. A Send request answers 400.
- [ ] A fixture item of area `personal` appears in no route's answer, no message and no mirror request. Nor does one of unknown area.
- [ ] The Wins document holds no number per person, and its people are in login order.
- [ ] A Draft press on a batch of three fixture lines, one skipped, writes one journal row and two watermarks.
      The row's label holds the two logins. A second press that day starts no run for those two.
- [ ] A press whose key does not match the rebuilt batch answers 409, and the fake `claude` records 0 calls.
- [ ] A press sent after one recipient's `slack` id changed, with the logins and texts the same, answers 409 with 0 calls.
- [ ] A recap Send press sent after `team.channel` changed, with the text the same, answers 409 with 0 calls.
      A Publish press sent after `team.notion_page` changed answers 409, and the fake queue holds no file.
- [ ] Slice 6, against the tests' fake service: with `team.values` unset, the Kudos view holds no suggestion and the fake records 0 calls.
- [ ] A Give press on two fixture suggestions sends two create requests. Each body holds one field, `reason`, with the points, the name,
      the sentence and one set hashtag. The token is in the `Authorization` header and in no query, body, journal row or log line.
- [ ] A batch whose points are more than the fake's balance answers 409, and the fake records 0 create requests.
- [ ] A second Give press on the same batch sends 0 create requests.
- [ ] A Give press with one edited sentence sends that text unchanged between the name and the hashtag, and the fake `claude` records 0 calls.
      The same press with a sentence that differs from the previewed one answers 409 with 0 create requests.
- [ ] A Give press sent after one of these changed answers 409 with 0 create requests: `team.recognition_url`, a line's `recognition` name,
      a value's tag, a value's points.
- [ ] `sd-team digest` and `sd-team recap` send 0 requests to the fake service, with and without a token in their environment.
- [ ] The My giving document holds no login, and its figures sum the fixture's own watermarks.
- [ ] With no roster line and `team.areas` unset, `team.features` set to `wins,recap,badges,quest` gives four views with the operator's rows.
      `kudos` added, its view names the second person it needs, and the fake `gh` records no search for it.

## Risks

- The model in the send path may change a message. Cost: a wrong line reaches a teammate under the operator's name.
  Go back: take the feature out of `team.send`, and read each draft in Slack before it goes.
- No message goes without a press, so a day without one sends none. Question 4 decides whether that stays.
- A session on the hub can post to the page's writes as `local`. No code tells it from the operator.
  The rule holds it, and the journal row shows it. Cost: a message the operator did not press.
- One model run per recipient of a press, bounded by `claude_env.model`. Cost: spend. Question 3 decides the sender.
- One press sends to several persons. Cost: a wrong `slack` id sends one person's list to another person.
  The view shows each recipient beside their text before the press, and the press's key covers each destination.
  Go back: skip the person, and correct the line.
- The forge limits searches. Cost: a cut read, shown as "not read". Slice 1 measures the calls for the real roster before it sets a cap.
- The operator records each person's consent. Cost: a person listed who did not agree. Go back: delete the line. Question 2 decides.
- Whether the forge gives a review request's time without naming other people is not checked. If not, that badge is left out.
- A recognition goes out under the operator's name, with points that are worth money, and the whole company sees it.
  Cost: a wrong person, value or sentence in public. The view shows each one before the press, and the key covers each.
  Go back: the giver may undo their own recognition within the service's edit window
  (<https://docs.bonus.ly/reference/delete_bonus>); then skip that person.
- A personal token that gives by a program may be against the workplace's or the service's rules. Question 1 covers it; the roster stays empty until then.
- Not verified: what the service answers for a hashtag that is not a company value, or for a name it does not know. Its create page says neither.
  So the plugin checks the value before a give, and treats every answer but 200 as a refusal.
- Not verified: the day the allowance ends. The user page names a balance and no date. The view takes the calendar month's end.
  Cost: a wrong count of days left, if the service resets on another day.
- Not verified: the service's request limit. Its page says that one exists and names no number. A batch is a few requests, one after another.
- The operator may write anything in a recognition's sentence, and the whole workplace reads it. The page filters nothing.
  Cost: a line that names what should stay inside a team. The operator reads each sentence before the press; that is the one check.
- Accepted: a sentence left as built reads cold. The edit box is the answer, and it is one press away.
- Not verified: the longest reason the service takes. Its create page names no limit. The box takes one line, and a refusal names the service's message.
- Accepted: My giving counts the gives made through this page. A give made in the service's own page is not in it.
  Why: the service's list of recognitions names other people, and this plugin reads none of it.
- Accepted: help on an incident gives no suggestion. No row in the operator's database names a helper.
- Accepted: the recap and the draft with no service share `team.channel`. A second key, if the operator wants two channels.
- Accepted: a second copy of the Slack draft runner, beside the on-call plugin's. Fold both into the core at a third caller.
- Accepted: a published Notion page keeps a person's past lines until the next mirror replaces it.
- Accepted: a teammate cannot change their own line, as no teammate reaches the hub. They ask the operator.
- Accepted: "a failing test first" is read from a pull's text. A repository with no test plan earns none.
- What ties a pass to its subject: the gate reads the roster and the switches in the same read as the rows it lets through.

## Measurement

**Oldest waiting review:** per roster person with `load`, the age in hours of their oldest requested review; then the median.
With the operator alone, it is the operator's own. `sd-team recap` records it each week in its watermark.
The operator reads it on the Reviews view on 2027-01-29, against the first week's value. If it did not fall, the digest did not work.

**Recognitions given with a set value:** the operator's own gives through the page per month, from the watermarks. Today it is 0.
The operator reads it on My giving at the end of the first full month after slice 6. If it is 0, the suggestions did not help.

## Open questions

1. **Whether the workplace allows it.** This check is the operator's alone.
   A personal tool would compute and post figures about colleagues' reviews and merges, even with their agreement.
   - Ask the workplace first, and keep the roster empty until it answers (Recommended). Each slice still lands and is useful.
   - Add each colleague on their own agreement, with no question to the workplace.
2. **Who records a person's consent.**
   - The operator writes the roster line, and `how` links the person's own message (Recommended).
   - Each person writes their own line on a page of the team's wiki, which the plugin reads. This adds a wiki read to each use.
3. **Who sends on Slack, and what it costs.**
   - The operator's Slack account, through the Slack plugin: one model run per pressed message (Recommended).
   - A Slack app with a bot token: no model run, but a new app, a new secret, and no drafts.
4. **Whether a message may go on a schedule.** The standing rule is draft by default, and a send is asked.
   - Every send needs the operator's press (Recommended). This is the design as written. A day without a press sends none.
   - A feature in `team.send` sends on its schedule to the persons who opted in.
     A daily cap and the same watermark bound it. This adds three things:
     - a verb that sends, `sd-team send`, where no verb sends today;
     - the send tool in the job's tool list, so a run that no person started holds it;
     - a failure row for a wrong roster line: a wrong `slack` id sends one person's list to another, and nobody reads it first.

     It also adds a key for the cap, and it leaves no journal row, since no press exists.

   The design stays built on the press until the operator answers.
5. **How a recognition goes out.** Points are worth money, come from a monthly allowance, and the whole company sees each one.
   - A job suggests, and one press gives (Recommended). This is the design as written. A month without a press gives none.
   - A job gives with no press, within a cap per month and per person. This adds four things:
     - a verb that gives, `sd-team give`, where no verb sends today;
     - the token in a job's environment, so a run that no person started holds it;
     - two keys for the caps, and a stored count per person for the second, where the gamification rules allow none;
     - a failure row for a wrong value or a wrong name: points go out under the operator's name, and nobody reads the sentence first.

     It leaves no journal row, since no press exists, and it reverses the standing rule that a send is asked.

   The design stays built on the press until the operator answers.
