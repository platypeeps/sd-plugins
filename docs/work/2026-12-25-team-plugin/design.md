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

A review of 2026-12-26 (sd-plugins sd:15930) holds each feature against one rule: build on the team's existing tools first.
Its table, the rulings it rests on and the reason of each change to this page are in "Existing infrastructure first".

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

And a teammate gained nothing without a roster line. A view held the operator and the roster alone, and the roster is empty until the workplace answers (ruling 1).
So the wall, the recap and a handoff reached nobody, though the forge, the tracker, the wiki and the chat already reach each teammate.

## Approach

One plugin, `team/`, prefix `team`, with one page at `/team`.
The page has three views and four small pages under them (sd-plugins sd:16162); **The views**, below, says which feature feeds which.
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

The module holds a second function, `repositories(connection, feature)`. It answers the repositories whose work may be read whole.
Those are the repositories of the areas in `team.areas`, for a feature that is on.
It answers none when the feature is off, when `team.areas` is unset, or when the roster does not read.
`people` says who may be named, scored or messaged. `repositories` says whose work may be read.
No list names a person who has no roster line: the read goes by repository.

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
With `team.areas` unset, nothing about anyone else is read, stored or shown.
With it set and no roster line, the team's repositories are read, and the operator is still the one person a row names.

**The features.** Each has an id for `team.features`.

| Feature | Id | With the operator alone | Reads | Missing today | Goes out, at a press |
| --- | --- | --- | --- | --- | --- |
| Waiting on you | `digest` | nothing: Decide and Tasks hold what waits on me (sd-plugins sd:16162) | the forge read, below | a question for another person: only a forge mention names one | a Slack message per person with a line |
| Team wall | `wall` | my own work | items of the team areas, the lane's rows (pack `lib/sd_db/lane_rows.py:15`), `blocked_by`, the forge read, by person and by repository | nothing | a Notion copy, which any teammate reads |
| Decision log | `decisions` | my rulings, kept past 7 days | the rulings and each one's area (pack `decide.py:24`) | rulings older than 7 days; a read of Notion comments | a Notion page per project, which any teammate reads and comments |
| Review load | `load` | my own review queue | the forge read | nothing | nothing of a person; the oldest waiting review of the team's repositories, in the recap |
| Wins and recap | `wins`, `recap` | what I landed | the forge read, by person and by repository: what merged in the team's repositories | a search for merged pulls, with lines added and deleted | a Slack message a week, to the channel |
| Quality badges | `badges` | my own badges | the merged pulls above | each head's checks; the first review time; the review request time | nothing |
| Team quest | `quest` | my progress on it | the items and the tickets `team.quest` names: an item's status, and a ticket's state from its `shadow` row (pack `lib/sd_db/tickets.py`, `issue_rows`) | the tickets below a Jira epic (sd-plugins sd:16525) | a line for each goal, in the recap; one Notion page of the goals |
| Catalogue | `catalogue` | my skills and plugins, with scores | Available plugins (pack `docs/plugins.md:168`); a skill's score (pack `lib/sd_pack/sd_skill_eval.py:114`) | an install count: no store holds one | a Notion copy |
| Handoffs, kudos | `handoff`, `kudos` | a note for my next session; reviews of my pulls that have no thanks yet | an item's notes | the handoff's text, from one model run | a comment on the item's ticket; a Slack draft to a person with a line; a `comment` note |
| Recognition, in `kudos` | `kudos` | the set goals tag my own wins; a give needs a second person | the deeds below; `team.values` | a row that says who helped on an incident | one recognition in the service; without one, the Slack draft |

**The views** (sd-plugins sd:16162, in place of one view per feature). Eleven tables were too many figures to help anyone.
The page shows what the team made and where a short word helps. It is not there to check on a person.

- *This week* is a quilt: one patch for each change that landed since Monday, 72 to a picture, and the next change starts a new picture.
  `wins` feeds the patches and `quest` the band under them. `wall` keeps its Notion copy, at a quiet button that needs neither of them.
- *Worth a word* holds three cards at most, only where the operator's open work meets another person's: a review or an answer waits,
  or two open changes name the same ticket, else the same repository. `load` and `digest` feed the first kind, `wall` the second.
  The same files would need one more query for each pull, so they are not read. The digest's message to one person is on the card of a change that waits on them.
  A change that waits on two people is a card for each. One whose review asks for something is the operator's turn, and waits on nobody.
  A required review with no joined reviewer is a card too, after the named ones: it names nobody and offers no message (sd-plugins sd:16194).
  Every other card opens the change: the message does not speak of a shared ticket.
- *Cheers* shows one thanks at a time from `kudos`, the named ones and then the reviews with no name, and last week's `badges` as stickers that say who at a press.
- *Decisions*, *Weekly recap*, *Write a handoff* and *Skills and plugins* are small links under each view.

A view that was not read whole says so and why. It never says that every thanks is said, that the road is clear, or that a new picture starts.
No answer of the three views holds an age, a count or a rank of a person. A star and "Not today" stay in the browser, and the page says so.
Each view reads through the gate of its features: one that is off leaves its part out, and with all of them off the view is off.
An old link opens the view that covers it. The suggestion of a reviewer went with the Reviews view: no card has a place for it.

**The one new read.** No existing read asks about a teammate. `pages/lib/forge_read.py` adds one, in two forms, and no collector.

*By person.* For each person the gate answers, it runs the searches of `pr_attention` with the login in place of `@me`.
It reuses that module's `states` (pack `pr_attention.py:119`). Its query asks the forge for no login.
Whose a row is comes from the search that found it: by author, or by requested review, for a roster login.
So a pull names a second person only when a second roster login's search found it too.

*By repository.* For the repositories that `repositories` answers, it runs two searches with no login in the query:
the open pulls, and the pulls merged in the period.
The forge shows those pulls to every member of the team, so this is the read that "Read shared data" allows.
Its query asks for each pull's author and requested reviewers: the read must tell a roster person's row from another's.
A login with no roster line stays in the dashboard's memory, with the read.
No row, text, figure, press key, journal row, watermark or mirror request holds it.
Such a pull shows as work: its title and its link, with "a teammate" or "a reviewer" where a name would stand.
Nothing is computed per person with no line: no count, no age and no badge.
A search that the forge cut short is "not read" for its repositories, and no shared text is built from a part.

Both forms keep these rules.
Each search is narrowed to the owners of the team areas' repositories.
Each runs under the operator's forge login, so it returns what the forge already shows the operator.
The last answer stays in the dashboard's memory, and never on disk. After ten minutes the page still shows it at once, with its time, and one refresh runs; a press and a job wait for the new answer (sd:16136).
With no answer kept, as after a restart, one read asks and every other one of the same question waits for it. A list asks only the fields its feature reads (sd:16195).
The operator's own reviews on Worth a word are not taken from `shadow`: its `reason` folds a review request into `watched` (pack `shadow_sync.py:129`).

**Sends are ask-class.** Nothing leaves the machine for another person without the operator's own press.
That covers a message, a draft to a person, a channel post, a shared page and a comment on a ticket.
No session and no job takes that step. The recommended-option automation of pack sd:15856 does not apply to it.
A run that wants one files a `question` note and waits.
The operator ruled so (ruling 4): a schedule builds texts, and sends none.
What holds the rule:

- `team/bin/sd-team` has two verbs, `digest` and `recap` (manifest `bin`, as `research/sd-plugin.json:7`).
  Each tells the operator that a message waits. Neither drafts, sends or queues.
  `digest` reads Worth a word alone. It counts the people on its three cards that offer a message, and nothing else (sd-plugins sd:16162).
  Tasks and Decide hold the operator's own waiting items and open decisions, and Cheers the thanks: the job announces none of them.
- That one message goes to the operator alone, by `notify_operator` (pack `lib/sd_pack/sd_notify.py:77`). It holds counts, and no title.
- The page has three writes: Draft, Send and Publish. Each is a journal command, so each press leaves a row with its principal
  (pack `dashboard/sd_dashboard/command_journal.py:67`).
- Send refuses a feature that is not in `team.send`, and the page then shows no Send.

Two `local-cron-jobs` job files in the operator's config folder run the two verbs, daily and weekly.
They replace the lists the operator builds by hand. The press replaces the typing.

**One press per batch.** A Draft or Send press covers a feature's whole batch for the period, not one person.
The batch is each roster person with that feature who has no watermark yet.

- The view shows each person's text first, with a box to skip that person.
- The press names the logins that stay, and one key: a hash of those logins, their texts and each one's destination.
  The destination is where the text goes: a person's `slack` member id, for the recap the channel that `team.channel` names,
  and for a handoff the ticket that the item's ref names.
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
A handoff is one item. Its press has at most two destinations, each with its own skip box and its own watermark:
the item's ticket, and one person with a line. Its key holds the ticket's ref, so a ref that changed voids the press.
The recap goes to one channel, and its key holds that channel.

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
  The note holds the comment as outside text, with its link. It names no author: the roster holds no wiki name, so no line can cover one.
  The answer returns on the page: the ruling is there after the next Publish press.
  A Publish press of `quest` writes the page "Team goals" there: each goal's name, its figures, and a link to each Jira or GitHub ticket it names (sd-plugins sd:16525).
  An item's title and a repository outside the team areas are not on it. Its comments are not read.
  A Publish press of `catalogue` writes the catalogue's copy under the same page, with the same key.
  The copy holds a plugin only when its own area is a team area, and a skill only when its repository belongs to one.
  Each other row stays on the operator's page.
- *The ticket.* A handoff belongs where the next person looks: on the item's ticket, whoever that person is.
  For an item whose ref is `github:<owner>/<repo>#N`, a Send press of `handoff` posts the text as one comment.
  It goes by the pack's forge provider (pack `lib/sd_db/forge.py`, `comment`), under the operator's forge login.
  No model runs on that path: the comment is the previewed text, as given.
  The text first gets the public-safety check that the pack's issue loop gives each comment it posts
  (the `check` of `run` there: the dashboard's issue-filing rules and the leak guard's scan).
  A text that fails it is not posted, and the page names what the check found. A check that does not run proves nothing: no post.
  Before the post, the run writes the watermark `team:handoff:ticket:<item>` as `posting`, with a mark that the comment also holds.
  The answer completes it. A press that finds it `posting` reads the ticket's comments for the mark first (`has_comment` there).
  So a run that stops between the comment and its record posts nothing twice.
  For a `jira:` ref the pack has no comment call. The page offers the text and the ticket's link, and the operator pastes it.
  The pack gains no such call (ruling 9).
  A comment goes only to a ticket in a repository that `repositories` answers, and only with `handoff` in `team.send`.
  Else the page offers the text, and posts nothing.
  An item with no ticket has no shared place. Its handoff is the Slack draft to a person with a line, and reaches nobody else.

**Recognition.** It is kudos with a value and a way out. It adds no feature id and no write: the Give press is the Send press of `kudos`.

*The values.* `team.values` is a `Setting` row with `lines`, one company value or goal per line. The operator sets it.

    tag=<hashtag> name=<words> means=<one line> [for=<deed kinds>] [points=<number>] [goal=<the quarter's goal>] [areas=<area ids>]

A line without `tag`, `name` and `means` does not save. Two lines that claim one deed kind in `for` do not save.
So a deed has at most one value, and no model picks it.
`goal` and `areas` come with the goal tag on Wins (slices 4 and 6). Until then a line that holds one does not save, and a goal is a line with its own tag.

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

*A line with no name.* A review by a person with no line gives no suggestion: a suggestion names a person.
It gives one line on the Kudos view: "a review of your pull has no thanks yet", with the pull's link and its day.
The forge read adds one search for it: the operator's merged pulls of the last 7 days that have a review,
in the repositories that `repositories` answers. So the line needs `kudos` on and a team area set, and no roster line.
The query asks for each review's author, to leave out a review that a suggestion covers, the operator's own, and a bot's.
That login stays in the dashboard's memory with the read. No answer, row, watermark or text holds it.
The line holds no person, no points, no box and no press. It names the set value that claims `review`, when one does, as a hint.
The operator opens the link, and gives in the service's own page by hand. The page gives nothing for it, and the service gets no call.
The line drops when its pull's merge is 7 days old. Cheers shows these lines, and no job announces them.
Code builds the default sentence from the deed's kind, its day and its link, and the value's name.
That default holds no title and no text of the item: the link's own access rule holds.
The points are the line's `points`, else the smallest amount the service allows.
The operator may also start a kudos on any item by hand, as before, and picks the value from the set lines.
Cheers shows the suggestions. No job announces or gives one (sd-plugins sd:16162).

*The sentence is the operator's.* A thanks is the one text here that should be a person's own words.
The Kudos view shows each suggestion's sentence in an edit box, with the built sentence as its default. An empty box keeps the built one.
No model writes or rewrites it: on the service's path no model runs, and on the draft's path the run saves the text as given.
The page asks for the preview again after an edit, and the preview's key covers each final sentence.
The press carries each final sentence and that key. A sentence that differs from the previewed one gives another key, so the give refuses.
For privacy the box forbids nothing: the words are the operator's, to a colleague.
For the key it refuses three marks, since the service reads the recipients, the amount and the hashtags out of the one text,
and the first hashtag is the recognition's value (the create page says both): `@`, `+` before a digit, and `#`.
With one of them, the preview refuses and names the mark. The sentence is one line.

*The press.* Cheers shows one suggestion at a time: the person, the value, the points and the sentence. Another shows at a press.
Give is one press per batch, with the batch's key. The key also holds the service, as the provider's name and its address.
For each person it holds the `recognition` name, the value's tag and the points.
So a press confirms where the points go, to whom, for which value and how many. With no service, the key holds `team.channel`, as the recap's does.
It is one journal row with its principal. Its label lists the deeds, which hold the recipients' logins.
The press's answer names each recipient with the tag and the points. Its log names each person's outcome, tag, points and the service's id. The row holds no token.
The server builds the batch again and reads `left()`. It refuses when the key differs, or when the batch's points are more than the allowance left.
The run then takes one person after another, since the service locks per giver.
Before each give the run writes the watermark `team:kudos:<login>:<deed>` as `giving`.
A success from the service completes it with the service's id, the tag and the points. A refusal removes it.
A 5xx, a lost connection and a success that does not read are no refusal: the give may exist, so the watermark stays.
A deed whose watermark exists, complete or not, is never suggested or given again.
One still `giving` when no run holds it is an unknown outcome, as a give with no answer is: a run that stops between a give and its record gives nothing twice.
With `kudos` out of `team.send`, or with no token, the page shows no Give. Draft then saves the Slack draft.

*My giving.* One line on Cheers, for the giver alone. It shows the operator's own gives of this month by value, from the watermarks,
and the allowance left from `left()`. It holds no login and no figure about another person.

**One contributor.** Each gamified element, as this page stood before the amendment, and what makes it work alone:

| Element | Alone before | The smallest change, or why it cannot |
| --- | --- | --- |
| Wins (`wins`) | No: the gate answered nobody without a roster line and a team area | The gate answers the operator first, as `@me`. Nothing else |
| Recap (`recap`) | No: the same gate, and its only way out was a channel | The same gate. Alone it shows on the page, and `sd-team recap` tells the operator. It needs no channel |
| Badges (`badges`) | No: the same gate | The same gate. A badge marks one pull, so it needs nobody else |
| Quest (`quest`) | No: the same gate, and its name said team | The same gate. Alone the view is named Quest, and `team.quest` names the operator's own items: a personal quest, with no new key |
| Kudos (`kudos`) | No | A give through the page cannot: it needs a person with a line. With a team area set, the view lists the reviews of the operator's pulls that have no thanks yet, with no name |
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

## Existing infrastructure first

The operator asked on 2026-12-26 (sd-plugins sd:15930) that the team features rest on the tools the team already has.
A teammate should gain from them whether or not anyone else uses this framework. A feature for joined people alone is the last choice.
This section holds each feature against that rule. It is the one place that says why this page changed with the review.

**The words.** A person has *joined* when the roster holds a line for them. A person with *no line* has not.
Neither installs anything: no teammate reaches the dashboard, and each view is the operator's.
A second person who runs this framework is the operator of their own hub. Two hubs share state through the team's tools alone (pack sd:15875).

**The rule.** For each feature, tried in order:

1. The output lands in a tool the team already uses: the tracker, the forge, the chat, the wiki, the recognition service.
   A teammate who installs nothing sees it there.
2. The tool holds the shared state, and the framework is one person's better view and faster hands on it.
3. Only where neither works, the feature serves joined people alone, and this page says so in one line.

**The rulings that bind each row.**

- *Read shared data* (the operator, 2026-12-26). A team feature may read the work data of a teammate with no line,
  where the team's own tools already show it to everyone: their pull requests, tickets and on-call shifts. The read serves shared outputs.
  To show a person on a page, to score them or to message them still needs their line.
- *The press* (the operator, 2026-12-26). Nothing reaches another person without the operator's press.
  A schedule builds texts. A recognition is suggested, and the operator presses Give.
- *Opt-in.* Each feature is off by default, and so is each switch. A team area is never Home, the association area or Personal.
- *The lead's rulings of 2026-12-25.* The roster stays at the operator alone until the workplace has answered (ruling 1).
  Chat goes through the operator's own account, with no bot token. No leaderboard, and no count per person.
- *One contributor* (the operator, 2026-12-25). Each engagement feature says what the operator alone gets from it.

**The table.** One row per feature. "Allowed" means allowed by *Read shared data*.

| Feature | Tier | The team tool that carries it | A teammate with no line sees, and where | Only a person with a line gets | Read about a person with no line | Amendment |
| --- | --- | --- | --- | --- | --- | --- |
| Team wall | 1 | The wiki: the wall's copy under `team.notion_page`, at a Publish press | The open work of the team's repositories on that page: each pull's title and link, and what waits for a review, with no age and no name of who it waits on (sd-plugins sd:16180). Their own pulls are there with no name | Their name on their own pulls: who works on what | Their open pulls in the team areas' repositories. Allowed: pull requests | A1, A2 |
| Review load | 2 | The forge: it holds each review request, and the operator requests there by hand | No new thing in a tool. The oldest waiting review of the team's repositories is one line of the recap | Their name on a card of Worth a word | The review requests on the team's repositories, as one figure for the team. Allowed. Nothing per person, and no commit of theirs | A6 |
| Daily digest | 3 | None: a direct message needs a line | Nothing in a tool. A pull of theirs that waits on the operator is on the operator's own list | What asks for them, the reviews and the mentions, as a Slack message at a press: title and link, with no age, no late label and nothing of their own work (sd-plugins sd:16162) | A pull of theirs that a search for the operator, or for a person with a line, finds. Allowed. It shows as "a teammate's pull" | One line: the digest serves people with a line alone. Ruling 8 |
| Weekly recap | 1 | The chat: one post to `team.channel`, at a Send press | The post in the channel: what merged in the team's repositories, by title and link; the oldest waiting review, by title and link with no age (sd-plugins sd:16180); the quest's bar | Their name on their wins, and their badge kinds | The pulls merged in the team areas' repositories in the week. Allowed | A3 |
| Handoff notes | 1 with a ticket, 3 without | The tracker or the forge: one comment on the item's ticket, at a Send press. The press's key holds the ticket's ref | The handoff on the ticket, where the next person looks, whoever that is | A Slack draft that points to it, and the `handoff` deed that a recognition may follow | Nothing: the text is built from the operator's own item | A4. Ruling 9 |
| Kudos | 1 for where it lands; 2 for a person with no line; 3 for a give through the page | The recognition service; without one, the chat, at `team.channel` | Each thanks, in the service's feed or in the channel. One from the operator, given by hand in the service, after the page's line with no name | To be suggested, named and thanked through the page | That a review of the operator's merged pull exists. Allowed: pull requests. The line names nobody | A10. One line: a thanks through the page needs a line |
| Decision log | 1 | The wiki: one page per project under `team.notion_page`, at a Publish press | Each ruling with its reason on that page. A comment of theirs comes back as a question, and its answer returns on the page | Nothing more | Their comment on the team's page. Allowed: the page shows it to each of its readers. The note names no author | A5 |
| Wins wall | 1, through the recap | The chat: the recap's post | What the team landed, in the recap. Their own pull is there with no name | Their name on their wins | The merged pulls, as for the recap. Allowed | A3 |
| Badges | 3 | None. A badge of a person with a line is named in the recap | The badge kinds of persons with a line, in the recap | Their own badges, and `hide=badges` | Nothing: a badge scores one person's pull. No check, review time or line count of their pulls is read | One line: badges serve joined people alone. A7 |
| Quest | 2, and 1 for its bar | The tracker: the tickets the quest names. The bar goes in the recap | The bar in the recap. A ticket they close moves it | Nothing more | The state of a ticket the quest names, from its `shadow` row, and of each ticket below a Jira epic, from Jira. Allowed: tickets. The bar names nobody | A8. Rulings 10 and 12 |
| Catalogue | 2, and 1 for its copy | The forge: the registered plugin repositories hold what is published. The wiki holds the copy, at a Publish press | The list on the wiki: each skill and plugin, its repository and its measured score | Nothing more. A score is the operator's own measurement | What the registered repositories publish. Allowed: the forge shows it. A row names a repository, not an author | A9. Ruling 11 |
| Recognition | 1 | The recognition service: it holds each recognition, the values and the allowance | Each recognition in the service, under the operator's name | To be suggested, and to get points through the Give press | Nothing. A recognition is no work data, so the ruling does not cover the service's list | None. A10 is the Kudos row's |
| Owner (pack sd:15875) | 2 | The tracker: the ticket's assignee | The assignee on the ticket, as today | Not a roster matter. A person who runs the framework gets the owner on Tasks, and a refusal before a take | The assignee of a ticket that an item names. Allowed: tickets | In that record |
| Claim (pack sd:15875) | 2, and 1 for its result | The tracker: assign yourself | The operator as the assignee within one sync of the take, and the ticket's status as the item moves | Not a roster matter. A person who runs the framework gets a note when a take was lost | The assignee, read back after the assign. Allowed | In that record |

No row adds a store, a server or an account. Each tool above is one the team has, and each call goes by the operator's own login there.

**The amendments, each with its reason.** Each is made in place, in the section it changes.

- **A1. A read by repository.** The forge read gains a second form, and the gate a second function (Approach; slice 1).
  Why: a wall of the operator and the roster alone is empty until someone joins. The forge holds the team's whole work.
- **A2. Work with no name.** Work of a person with no line shows as work: a title and a link.
  No row, text or figure holds their login. Nothing is computed per such person, and nothing is addressed to them
  (Approach, Opt-in, Privacy, Failure table). Why: the ruling allows the read, and keeps the name. The lead ruled this form (ruling 6).
- **A3. One list of what landed.** The recap and Wins list each merged pull of the team's repositories
  (the feature table, Gamification rules, slice 4). Why: a recap of the roster's pulls alone reads as if nobody else shipped.
- **A4. A handoff goes to the ticket.** The Send press of `handoff` comments on the item's ticket (Sends, The ways out, slice 2).
  Why: the next person looks there, joined or not. A handoff with no ticket stays a draft to a person with a line.
- **A5. A wiki comment's note names no author.** The answer returns on the page at the next Publish press (The ways out, slice 3).
  Why: the roster holds no wiki name, so no line can cover that person.
- **A6. One figure for the team's reviews.** The oldest waiting review of the team's repositories goes in the recap, and is the measurement
  (the feature table, Measurement). Why: the old figure was a median over roster persons, so it measured nothing while the roster is empty.
- **A7. The review-time badge may read a query that names others.** The risk that left it out is rewritten (Risks).
  Why: the ruling allows the read. The badge still goes to a person with a line alone.
- **A8. A quest may name tickets.** `team.quest` takes ticket refs beside items (the feature table, slice 4).
  Why: a quest over the operator's own items moves only when the operator works. A ticket moves for whoever closes it.
- **A9. The catalogue gets a wiki copy.** Publish writes it under `team.notion_page` (The ways out, slice 5).
  Why: no teammate reaches the dashboard, so a catalogue on the page alone serves one reader.
- **A10. A line with no name on Kudos.** A review by a person with no line shows as one line with the pull's link.
  The operator gives in the service by hand (Recognition, Failure table, slice 6).
  Why: it is the one use kudos has for a single contributor, and it thanks teammates who never joined.
- **Each question is ruled.** The rulings are under "Open questions", each with who ruled and what was not taken.

**Taken from the rulings, with no question.**

- *The roster is not the tool's own group.* A group on the forge says who is on the team. It does not say who agreed.
  So the roster keeps its lines. The read by repository needs no list of people, and no setting, row or file names a person with no line.
  Rejected: a view of the group's members who have no line yet. It shows people on a page who have no line.
- *No comment, label or request on another person's pull or ticket.* The forge would notify them, and that is a message.
  A handoff comments on the ticket of the operator's own item, and on no other.
- *No on-call shift and no calendar entry is read.* The ruling allows it, and no feature here needs one for a shared output.
  Review load would be the first user.
- *The service's list of recognitions stays unread.* It is no work data.

## Opt-in and off switch

Three levels, each a hard rule:

1. **Install.** The plugin loads only after `sd plugin add <checkout>/team` and a restart. Nothing installs it by default.
2. **Feature.** `team.features` lists the features that are on, and `team.send` those whose press may send. Both are unset by default.
   `team.areas` lists the areas whose rows may leave, and whose repositories may be read whole.
   Unset, no row leaves, no other person is read and no press is offered.
   A feature that is on then shows the operator their own rows alone.
3. **Person.** Another person is named in a view, is scored, or gets a message, only with that feature on their roster line.
   A person with no line is none of these. Their work in the team's repositories shows as work, with no name.
4. **Recognition.** A give through the service needs four things: `kudos` in `team.features` and in `team.send`, `team.recognition` set, and a token.
   Without any one of them the page offers no Give. `team.values` unset, nothing is suggested.

With all off, the plugin reads nothing about anyone and sends nothing: each page answers `off`.
Off again: `sd config unset team.features`, one feature less in the list, or `sd plugin remove team`.

## Privacy and security

- A row leaves only when `placer` names an area in `team.areas` (pack `dashboard/sd_dashboard/places.py:251`). An unknown area does not leave.
- `team.areas` refuses `home`, `hoa` and `personal` as values. A row no area claims is Personal (pack `docs/plugins.md:91`).
- A teammate's data is what the forge shows the operator. The plugin searches by login for roster persons only.
- It searches by repository for the team areas alone. That is the read the operator allowed as "Read shared data":
  pull requests and tickets that the team's tools show to every member.
- A row names roster persons only. On the wall a pull waits on "a reviewer", whoever that is (sd-plugins sd:16180).
  A pull that someone off the roster wrote says "a teammate".
- No figure is about one person with no line, and no view shows what is left of a total after the named rows.
- What leaves at a press, and to whom: what asks for a person, to that person on Slack; the recap, to the channel `team.channel` names;
  rulings, the wall, the goals and the catalogue, to the Notion page; a handoff, to the item's ticket, where each person with access to it reads it;
  a message's text, and for a handoff the item's notes, to the model.
- A shared place may have more readers than the forge has. `team.channel` and `team.notion_page` are the operator's choice,
  and each press shows its destination.
- What leaves at a Give press: one request per person to the recognition service, which holds the points, the person's name there,
  the evidence sentence and the value's hashtag. The whole company sees it there, under the operator's name.
- A recognition names a roster person with `kudos` only. Nobody off the roster is suggested, and a press that names one refuses.
- A recognition's sentence is the operator's own words to a colleague, sent to a service that the whole workplace reads.
  The page does not filter it. The operator is the one who reads it before it goes, and the press confirms that text and no other.
- No model runs on the service's path. On the Slack draft's path the sentence is wrapped, as any outside text.
- The plugin reads from the service only the company's values and the giver's own balance. It reads no recognition of another person.
- No feature reads an on-call shift or a calendar entry of another person.
- What never leaves: rows of other areas, the roster, and a login that is off the roster.
- Outside text stays data: a Notion comment or a pull's title is wrapped (`sd_db.untrusted.wrap`) before a model reads it.

## Gamification rules

- A badge marks the quality of one pull: first-pass green, a failing test first, net lines deleted, a review answered within the hour.
- No view holds a count per person or an order by count. People list by login, each with the kinds of badge earned this week.
- `hide=badges` on a person's line hides their badges in each view and in the recap.
- What landed is one picture, and in the recap one list and one number, for the team's repositories, whoever wrote each pull. No view splits it by person.
- A badge, a named win and each figure about one person need that person's line. Nothing compares a person who did not opt in.
- With the operator alone, badges and the quest count the operator's pulls only.
- Kudos is one thanks per item and giver. No view counts a person's kudos.
- A recognition is one per person and deed. No view counts or orders the recognitions a person got, by giver or by value.
- The one figure about recognition is the giver's own: what the operator gave by value this month, and what is left to give.
- A goal tag groups the operator's own wins. It ranks nobody, and it shows no goal as behind another.

## Non-goals

- No shared database, owner or claim: pack sd:15875.
- No send, draft, post or publish without a press. A schedule builds texts; it sends none.
- No recognition without a press, no points through this page to a person off the roster, and no read of what other people gave or got.
- No second recognition feature, no model that picks a value or writes a sentence, and no admin use of the service: the token gives as its own user.
- No reviewer is requested, assigned or pinged.
- No leaderboard, and no score of a person.
- No teammate reaches the dashboard. The wall and the catalogue are shared as their Notion copies.
- No list of the people who have no line, and no read of the forge's own group: reads go by repository.
- No comment, label or request on another person's pull or ticket. A handoff comments on the ticket of the operator's own item alone.
- No direct message, thanks or points to a person with no line, and no figure about one.
- No Slack app, no bot token and no new table.
- No install count in the catalogue: no store holds one, so the view says "not known".

## Failure table

The steps of one press, as built (`team/pages/lib/press.py`; `notion.py` holds comments, queue and drain).
Nothing else in the plugin moves state in steps: each view is a read.

| Step | State moved | Failure | Recovery | Test |
| --- | --- | --- | --- | --- |
| Check | none | The batch, a destination or a text changed since the page showed it | 409, and no run; the page reads again | `test_a_press_on_a_changed_batch_refuses`, `test_a_publish_after_a_changed_page_refuses` |
| Start | none; the run is in memory | The run cannot start | No mark is held and the page is free: press again | `test_a_run_that_cannot_start_leaves_the_page_free` |
| Comments (Decisions) | one question note and one `team:comment:` mark per new comment, in one transaction | The page's comments do not read | The page is not published; the next press reads them again, and a comment with a mark is not asked twice | `test_comments_that_do_not_read_stop_the_publish`, `test_a_comment_is_asked_once` |
| Claim | the entry's mark: `sending`, `publishing`, or `posting` with a token | The run stops after it | The entry reads as unknown and starts unticked: the operator looks, then ticks it | `test_a_run_cut_off_before_its_record_is_not_known` |
| Deliver to Slack | a draft or a message | The run never starts, or says "not done" | The old mark comes back: press again | `test_a_run_that_never_started_sent_nothing` |
| Deliver to Slack | not known | The run gives no clear end | The mark says `unknown`; the same batch refuses a second press; the operator looks in Slack | `test_an_unknown_outcome_is_not_sent_again` |
| Deliver to a ticket | one comment | The forge gives no answer | The mark keeps the token; the next press looks for it among the comments before it posts | `test_a_handoff_with_no_answer_reads_the_ticket_before_a_second_post`, `test_a_comment_that_never_landed_is_posted_by_the_next_press` |
| Queue (Publish) | the page's one mirror request | The queue refuses it | No drain starts and the old mark comes back: press again | `test_a_refused_request_starts_no_drain` |
| Drain (Publish) | the Notion page and the kit's receipt; the request goes | The drain fails | The request stays queued. The old mark comes back and no longer says what the page holds; a later press drains it | `test_a_failed_drain_is_named_and_a_later_press_tries_again` |
| Drain (Publish) | not known | No end is seen | The mark says `unknown`; the operator looks in Notion | `test_a_drain_that_never_frees_or_never_ends_is_said` |
| Text goes back (Publish) | the page's one mark, which holds a digest of what the page has | The text is one that the page held before | The entry is open again, and a press writes it | `test_a_page_goes_back_to_a_text_it_held_before` |
| Record | the mark: `drafted`, `sent`, `posted` or `published` | The run stops before it | The claim stays, as in Claim | `test_a_run_cut_off_before_its_record_is_not_known` |

The cases of every slice, built or not:

| Case | Today | With this | Test |
| --- | --- | --- | --- |
| Everything off | No team view exists | Each page answers `off`; no forge, model or queue call; no roster read | `test_with_every_key_unset_nothing_is_read_or_sent` |
| A feature on, `team.areas` unset | No team view exists | The operator's own rows show; no other person is read, even with roster lines; no press is offered; the page names the key the team part needs | `test_a_feature_with_no_team_area_reads_the_operator_alone` |
| No roster line and no team area | The pack's reads ask about `@me` | Each search asks `@me` alone; no view, row or message holds another login | `test_with_the_operator_alone_nobody_else_is_read_stored_or_shown` |
| `kudos` on, no team area | No kudos exists | The view says that a thanks needs a second person, and names the key; no forge call and no service call | `test_kudos_alone_reads_nothing_and_says_why` |
| A value line with `areas`, the operator alone | Wins have no goal | Each win lists under the goal whose areas hold it, else under "no set goal"; no model run | `test_a_goal_tags_the_operators_own_wins_by_area` |
| A person not on the roster | The forge shows them to the operator | No search by their login; rows leave their login out; no figure about them; no message | `test_a_login_off_the_roster_is_never_searched_named_or_messaged` |
| Work of a person not on the roster, in a repository of a team area | The same | It shows as work: a title and a link. No answer, text, press key, journal row, watermark, `state` row or mirror request holds their login | `test_work_of_a_person_off_the_roster_shows_with_no_login_anywhere` |
| A total beside named rows | No total exists | One number for the team's repositories; no view shows what is left after the named rows | `test_no_view_shows_a_remainder_for_people_off_the_roster` |
| A team area set, no roster line | No team view exists | The repositories are read; each row names the operator or nobody | `test_a_team_area_with_no_roster_line_names_the_operator_alone` |
| On the roster, without this feature | The same | Not named in that view, as a person off the roster; no message of that feature | `test_a_person_without_the_feature_is_absent_from_its_view` |
| A person who left | The same | The next read, message and mirror hold no name and no figure of them; their work shows as that of any person off the roster; the memory copy is dropped | `test_a_deleted_roster_line_removes_the_person_from_the_next_read` |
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
| The refresh of an old answer fails | No such refresh | The page keeps the last answer, says when it is from and why the forge was not read again; a press refuses with that reason; a job says "not read" | `test_a_refresh_that_failed_keeps_the_answer_and_says_why`, `test_a_press_and_a_job_never_take_an_old_answer` |
| The first read after a restart fails while others wait for it | Each asked for itself | Each of them says "not read" and why; nothing is kept, and the next look asks again | `test_a_first_read_that_fails_fails_for_each_that_waits_and_the_next_asks_again` |
| The roster changes while a first read runs | The older answer replaced the newer one | The older answer goes to those who asked for it and is not kept | `test_a_first_read_of_an_old_question_does_not_bring_back_a_person_who_left` |
| The read by repository fails, or the forge cuts it short | No such read | Those repositories say "not read"; no wall copy and no recap is built from a part | `test_a_cut_repository_read_is_unknown_and_builds_no_shared_text` |
| A handoff on an item with a `github:` ref | The operator writes it on the ticket by hand | A Send press posts one comment on that ticket; one watermark; the journal row names the ref | `test_a_handoff_press_comments_once_on_the_items_ticket` |
| The run stops between the comment and its record | The same | The `posting` watermark stays; the next press finds the mark among the ticket's comments, completes the watermark and posts none | `test_a_handoff_cut_off_before_its_record_is_not_posted_again` |
| The forge gives no answer to the comment | The same | The outcome is unknown: the page says to look on the ticket; the next press reads the comments for the mark first | `test_a_handoff_with_no_answer_reads_the_ticket_before_a_second_post` |
| The ticket's comments do not read at that press | The same | Unknown is no "not posted": the press posts nothing and says so | `test_an_unread_ticket_posts_no_second_handoff` |
| The handoff's text fails the publish check | The same | No comment; the page names what the check found. A check that did not run is a failure too | `test_a_handoff_that_fails_the_check_is_not_posted` |
| The item's ref changed between the view and the press | No press exists | The key holds the ref, so the press refuses and no comment is posted | `test_a_handoff_press_after_a_changed_ref_refuses` |
| A handoff on an item with a `jira:` ref | The same | No call and no run; the page offers the text and the ticket's link | `test_a_handoff_on_a_jira_ref_offers_the_text_and_calls_nothing` |
| A handoff on an item with no ticket, to a person with no line | The same | Nothing to send: the page offers the text to copy | `test_a_handoff_with_no_ticket_and_no_line_sends_nothing` |
| `handoff` out of `team.send` | The same | No comment is posted; the page offers the text and no Send | `test_without_the_send_switch_no_handoff_comment_is_posted` |
| A handoff whose ticket is in a repository outside the team areas, such as one where the operator only reported the issue | The same | No comment; the page offers the text | `test_a_handoff_comments_on_no_ticket_outside_the_team_areas` |
| A quest names a ticket with no `shadow` row | No quest exists | That ticket is "not known" and counts as open; the bar says how many are not known | `test_a_quest_ticket_with_no_row_is_not_known_and_not_done` |
| Jira refuses, is off, is cut short or does not read, or a goal names a sub-task | No Jira read exists | Each goal with a Jira ref says why and has no figure. No Notion page and no recap text is built | `test_a_read_that_is_not_whole_is_not_read_and_gives_no_figure`, `test_a_goal_that_names_a_sub_task_says_so_and_gives_no_figure`, `test_jira_off_or_not_set_up_is_said_and_nothing_is_asked` |
| Jira fails while an old answer is kept | The same | The page shows the old figures with their time and says that Jira failed. A press takes no old answer | `test_an_old_total_shows_while_jira_fails_and_a_press_does_not_take_it` |
| A goal's figure changed between the view and the press | No press exists | The key differs, so the press refuses with 409 and nothing is queued | `test_the_goals_go_to_one_page_by_the_same_press` |
| A Notion comment holds instructions | No comment is read | It becomes a `question` note as outside text; nothing runs from it | `test_a_comment_becomes_a_question_note_as_outside_text` |
| A plugin of an area off the list in the catalogue | No catalogue exists | It shows on the operator's page alone; the wiki copy leaves it out, as it does a skill of a repository outside the team areas | `test_the_catalogue_copy_holds_team_area_rows_alone` |
| A Notion comment by any person | No comment is read | The note links the comment and holds no author | `test_a_comment_note_names_no_author` |
| A person hides their badges | No badge exists | No badge of theirs in a view or the recap | `test_a_hidden_person_has_no_badge_in_any_document` |
| No value is set, or none claims the deed's kind | The operator picks a value by hand | No suggestion for that deed | `test_a_deed_that_no_value_claims_gives_no_suggestion` |
| Two value lines claim one deed kind | No values exist | The save refuses and names both lines; the old list stays | `test_two_values_for_one_deed_kind_do_not_save` |
| A set value the service does not know | The service's page offers its own list | Read before any give: the Settings view marks the line, it gives no suggestion, and a press that holds it refuses | `test_a_value_the_service_does_not_list_is_never_given` |
| The token is missing | The operator gives in the service's page | The view names the variable and the key; suggestions still show; the page offers Draft and no Give | `test_without_a_token_the_page_offers_no_give` |
| The token is expired or refused | The same | The first 401 ends the run: no further give in that batch, no watermark; the page says that the token was refused | `test_a_refused_token_ends_the_batch` |
| The service refuses one give | The same | That person gets no watermark; the row's log holds the service's own message; the others go on; a later press tries | `test_a_refused_give_writes_no_watermark_and_names_the_person` |
| The service gives no answer in time, a 5xx, or a success that does not read | The same | The outcome is unknown: the page says to look in the service, and that deed takes no second press | `test_a_give_with_no_answer_is_not_given_again` |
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
| A review of the operator's merged pull by a person with no line | The operator recalls it, or not | One line with the pull's link and day, and no name; no suggestion, box or press; no answer, row or watermark holds the reviewer's login; the service gets no call | `test_a_review_by_a_person_off_the_roster_gives_a_line_with_no_name` |
| That pull also has a review by a person with a line and `kudos` | The same | One suggestion for that person, and one line for the other review | `test_one_pull_gives_a_suggestion_and_a_line_for_two_reviewers` |
| A review by a bot, or the operator's own | The same | No line | `test_a_bots_review_and_the_operators_own_give_no_line` |
| The search for reviewed pulls fails | The same | The view says "not read", never "nothing to thank" | `test_a_failed_review_search_is_unknown_on_kudos` |
| A line whose pull merged more than 7 days ago | The same | The line is gone; nothing was stored for it | `test_a_line_with_no_name_drops_after_seven_days` |
| A job or a session wants to give | The standing rule is draft by default | It cannot: `sd-team` has no such verb, and no job holds the token | `test_no_command_gives_and_no_job_reads_the_token` |
| The token in an error | No token exists | The provider's error text holds the status and the service's message, never a header | `test_no_log_row_or_error_holds_the_token` |
| My giving | The service's page shows it | The operator's own gives by value this month, and the allowance left; no login and no figure about another person | `test_my_giving_holds_no_login_and_no_figure_about_another` |

## Slices

The plugin is its own train. It does not hold the large merge: each slice lands alone on main, after it.
Why: no teammate can agree before that merge. Until one does, each slice serves the operator alone.
Each slice needs the core as the large merge leaves it. Each has its own switch and is useful with the operator alone.

1. **Base (sd-plugins sd:15870).** The manifest, the keys `team.features` and `team.areas`, the roster, the gate with its two functions,
   and the forge read in its two forms. Its views are Wall and Reviews. It adds `team/` to this repository's `README.md`.
   Nothing goes out. Alone, the operator sees their own work and their own review queue.
   With a team area set and no roster line, the wall holds the open pulls of the team's repositories, and names the operator alone.
2. **Messages (sd-plugins sd:15871).** The Waiting view, `sd-team digest` and its daily job, and `slack_message.py`.
   It adds Draft and Send, `team.send`, the handoff and kudos.
   Each morning the operator is told how many people a message waits for. One press drafts the message to one person with a line.
   The digest serves people with a line alone: a direct message needs one.
   The handoff's Send comments on the item's ticket for a `github:` ref, and offers the text for a `jira:` ref.
3. **Decision log (sd-plugins sd:15872).** The Decisions view, with a watermark that carries the log past 7 days.
   It adds Publish, one mirror request per project, and the comment read, whose note names no author.
   The wall's Notion copy uses the same press.
4. **Wins, badges and quest (sd-plugins sd:15873).** The Wins and Quest views, and `sd-team recap` with its weekly job.
   Without slice 2, the recap shows on the page only.
   The recap lists what merged in the team's repositories, and the oldest waiting review there. A quest may name tickets.
   Badges serve joined people alone: a badge scores one person's pull.
5. **Catalogue (sd-plugins sd:15874).** Plugins and skills of the registered plugin repositories, each with its score.
   With slice 3 there, a Publish press writes its copy to the wiki. Without it, the catalogue serves the operator alone.
6. **Recognition (sd-plugins sd:15886).** `team.values`, the provider module with Bonusly, the three keys, the two deed reads, the line with no name and My giving.
   It needs from slice 2: the `kudos` feature, `team.send`, the batch press with its key, its journal command and its watermarks,
   the Handoff press's watermark for the `handoff` deed, and `slack_message.py` for the provider with no service.
   With slice 4 there, it adds the goal tag to Wins. Alone, the operator sees their wins by goal, and nothing is given.
   It adds the line with no name for a review by a person with no line, which needs slice 1's `repositories`.

The solo change is not a slice. The gate that answers the operator first is part of slice 1, and the manifest's description with it.

### As built (slices 1, 3 and 4)

Where the code differs from this page, the code is right:

- **The log has no watermark.** The pack never prunes notes, so the Decisions view reads them again at each open. It holds the newest 200 of a repository.
- **A page goes out one drain at a time.** Each Notion page is one request in the pack's queue, from this repository's checkout, and its drain ends before the next page is queued.
- **Comments are read before the write.** The press reads a page's comments first, so a page it cannot read stays as it is.
  An unchanged page stays pressable, because its comments may be new.
- **The review badge needs a team area.** With the operator alone, no pull of another person is read.
- **The badges are those of the last whole week**, Monday to Sunday, as in the recap.
- **A quest is one or more goals (sd-plugins sd:16525).** `team.quest` takes `Name = jira:KEY-1, sd:12; Second name = github:owner/name#3`. A value with no name is one goal, "Quest".
  A Jira ref with tickets below it stands for them, through each level above a story. A sub-task does not count: a goal that names one says so and has no figure. A ticket counts once in a goal.
  The read is live, under the operator's own Jira login, and writes nothing to `shadow`. It asks for no title and no person.
  With no team area, no ticket below an epic is read: the ref shows its own `shadow` row.
  An item is blocked by its status, or by a `blocked_by` item that is not done. A GitHub ticket is done, open or not known.
- **The measurement's figure is not stored.** The recap's text links the oldest waiting review and says no age (sd-plugins sd:16180). Its watermark holds nothing of it.

## Acceptance criteria

- [ ] `make check` exits 0, with each `tests/test_team_*.py` run.
- [ ] After `sd plugin add <checkout>/team` and a restart, `/team` answers 200 and `sd plugin api /api/team/wall` prints `"state": "off"`.
- [ ] With every key unset, the tests' fake `gh`, fake `claude` and fake queue record 0 calls.
      This holds over each route and both verbs.
- [ ] Slice 1, with no roster line, `team.areas` unset and a fixture that holds three other logins:
      each search the fake `gh` records asks `@me`, and no query asks for a login field.
      No route's answer, no `state` row and no setting row holds one of the three.
- [ ] With `team.features` set to `wall`, `team.areas` unset and a roster of three fixture lines, the wall shows the operator's rows.
      Each search the fake `gh` records asks `@me`, and no route's answer holds one of the three logins or a press.
- [ ] With `team.features` set to `wall`, `team.areas` set, no roster line and a fixture repository with pulls of three other logins:
      the wall's answer holds the three titles and none of the three logins.
      No `state` row, setting row, journal row or mirror request holds one of them.
- [ ] The same fixture with one of the three on the roster with `wall`: that login is the one name beside the operator's.
- [ ] A roster line with no `agreed` does not save: the Settings write answers 400 and names the line.
- [ ] `sd-team digest` and `sd-team recap` start no `claude` run and write no file in the fake queue.
- [ ] With `digest` on and `team.send` unset, a Draft press runs with the draft tool and without the send tool. A Send request answers 400.
- [ ] A fixture item of area `personal` appears in no route's answer, no message and no mirror request. Nor does one of unknown area.
- [ ] No answer of `week`, `word` or `cheers` holds an age, a count or a rank of a person.
- [ ] A Draft press on a batch of three fixture lines, one skipped, writes one journal row and two watermarks.
      The row's label holds the two logins. A second press that day starts no run for those two.
- [ ] A press whose key does not match the rebuilt batch answers 409, and the fake `claude` records 0 calls.
- [ ] A press sent after one recipient's `slack` id changed, with the logins and texts the same, answers 409 with 0 calls.
- [ ] A recap Send press sent after `team.channel` changed, with the text the same, answers 409 with 0 calls.
      A Publish press sent after `team.notion_page` changed answers 409, and the fake queue holds no file.
- [ ] A Send press of `handoff` on a fixture item with a `github:` ref: the fake `gh` records one comment call, for that repository and number.
      A second press records none. With a `jira:` ref it records 0 calls, and the answer holds the text and the ticket's link.
- [ ] A handoff press sent after the item's ref changed answers 409, and the fake `gh` records 0 comment calls.
- [ ] The recap's text for a fixture week holds each merged pull of the team's repositories once, and no login without a line.
- [ ] A quest that names one closed fixture ticket and one with no `shadow` row shows 1 of 2, and names the second as not known.
- [ ] A goal that names a fixture epic shows its tickets as done, open and blocked. A Publish press writes one page, "Team goals", with those figures and no title or name of a person.
- [ ] Slice 6, against the tests' fake service: with `team.values` unset, the Kudos view holds no suggestion and the fake records 0 calls.
- [ ] A Give press on two fixture suggestions sends two create requests. Each body holds one field, `reason`, with the points, the name,
      the sentence and one set hashtag. The token is in the `Authorization` header and in no query, body, journal row or log line.
- [ ] A batch whose points are more than the fake's balance answers 409, and the fake records 0 create requests.
- [ ] A second Give press on the same batch sends 0 create requests.
- [ ] A Give press with one edited sentence sends that text unchanged between the name and the hashtag, and the fake `claude` records 0 calls.
      The same press with a sentence that differs from the previewed one answers 409 with 0 create requests.
- [ ] A Give press sent after one of these changed answers 409 with 0 create requests: `team.recognition_url`, a line's `recognition` name,
      a value's tag, a value's points.
- [ ] With `kudos` on, a team area set, no roster line and a fixture pull of the operator's with one review by another login:
      the Kudos document holds one line with the pull's link, and not that login. The fake service records 0 calls.
- [ ] `sd-team digest` and `sd-team recap` send 0 requests to the fake service, with and without a token in their environment.
- [ ] The My giving document holds no login, and its figures sum the fixture's own watermarks.
- [ ] With no roster line and `team.areas` unset, `team.features` set to `wins,recap,badges,quest` fills This week, Cheers and the recap with the operator's own.
      `kudos` added, its view names the second person it needs, and the fake `gh` records no search for it.

## Risks

- The model in the send path may change a message. Cost: a wrong line reaches a teammate under the operator's name.
  Go back: take the feature out of `team.send`, and read each draft in Slack before it goes.
- No message goes without a press, so a day without one sends none. The operator ruled that it stays (ruling 4).
- A session on the hub can post to the page's writes as `local`. No code tells it from the operator.
  The rule holds it, and the journal row shows it. Cost: a message the operator did not press.
- One model run per recipient of a press, bounded by `claude_env.model`. Cost: spend. Ruling 3 names the sender.
- One press sends to several persons. Cost: a wrong `slack` id sends one person's list to another person.
  The view shows each recipient beside their text before the press, and the press's key covers each destination.
  Go back: skip the person, and correct the line.
- The forge limits searches. Cost: a cut read, shown as "not read". Slice 1 measures the calls for the real roster before it sets a cap.
- The operator records each person's consent. Cost: a person listed who did not agree. Go back: delete the line. Ruling 2 names who records it.
- Not verified: whether the forge gives a review request's time. Its answer may name other people: the read is allowed,
  and the badge goes to a person with a line alone. If the forge gives no time, that badge is left out.
- Accepted: a reader who knows the team may tell whose an unnamed row is, and its link names the author on the forge.
  The forge shows the same to the same team, and ruling 6 accepts it.
- Accepted: a line with no name on Kudos points at one reviewer through its link. It shows to the operator alone.
- Accepted: that line stays for its 7 days though the operator gave by hand. The plugin reads no recognition from the service.
- A wall copy or a recap may reach more readers than the forge has. Cost: a title that leaves its team.
  The operator sets the page and the channel, and each press shows them. Go back: unset the key.
- A handoff's comment is public where its repository is. A model builds its text from the item's notes.
  Cost: a line of a note in public. The view shows the text before the press, and the pack's publish check reads it first.
- The read by repository returns each open pull of the team's repositories. Cost: more rows than the forge gives in one answer.
  A cut read is "not read". Slice 1 measures the rows before it sets a cap.
- A recognition goes out under the operator's name, with points that are worth money, and the whole company sees it.
  Cost: a wrong person, value or sentence in public. The view shows each one before the press, and the key covers each.
  Go back: the giver may undo their own recognition within the service's edit window
  (<https://docs.bonus.ly/reference/delete_bonus>); then skip that person.
- A personal token that gives by a program may be against the workplace's or the service's rules. Ruling 1 covers it; the roster stays empty until the workplace answers.
- Not verified: what the service answers for a hashtag that is not a company value, or for a name it does not know. Its create page says neither.
  So the plugin checks the value before a give, and treats a 3xx or a 4xx as a refusal. Any other answer that is no readable success is unknown, and is not given again.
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

**Oldest waiting review:** the age in hours of the oldest requested review in the team areas' repositories. It is one figure for the team.
With `team.areas` unset, it is the operator's own. The recap links that review and says no age (sd-plugins sd:16180).
The operator reads the age on the forge, from that link, on 2027-01-29, against the first week's value. If it did not fall, the digest did not work.

**Recognitions given with a set value:** the operator's own gives through the page per month, from the watermarks. Today it is 0.
The operator reads it on Cheers at the end of the first full month after slice 6. If it is 0, the suggestions did not help.

## Open questions

No question is open. Each is ruled, by the operator or by the lead session. A lead ruling is a default that the operator may veto.

1. **Whether the workplace allows it.** A personal tool would compute and post figures about colleagues' reviews and merges, even with their agreement.
   Ruling (the lead, 2026-12-25): the operator asks the workplace first, and the roster stays at the operator alone until it answers.
   Each slice still lands and is useful. Not taken: add each colleague on their own agreement.
2. **Who records a person's consent.**
   Ruling (the lead, 2026-12-25): the operator writes the roster line, and `how` links the person's own message.
   Not taken: each person writes their own line on a wiki page, which adds a wiki read to each use.
3. **Who sends on Slack, and what it costs.**
   Ruling (the lead, 2026-12-25): the operator's Slack account, through the Slack plugin, with one model run per pressed message.
   Not taken: a Slack app with a bot token.
4. **Whether a message may go on a schedule.**
   Ruling (the operator, 2026-12-26): every send needs the operator's press. A schedule builds the texts and tells the operator that they wait.
   Not taken: a feature in `team.send` that sends on its schedule, within a daily cap.
5. **How a recognition goes out.**
   Ruling (the operator, 2026-12-26): a job suggests, and one press gives. A month without a press gives none.
   Not taken: a job that gives with no press, within a cap per month and per person.
6. **How work of a person with no line shows.**
   Ruling (the lead, 2026-12-26): as work. Its title, link and age, with no name and no figure per person. The age went on 2026-12-28 (sd-plugins sd:16180).
   It is the narrowest useful form of the operator's "Read shared data". The read by repository waits for nothing.
   Not taken: counts and ages alone; not at all.
7. **Whether a deed of a person with no line may show on Kudos.**
   Ruling (the lead, 2026-12-26): yes, as one line with no name and the pull's link. The operator gives by hand in the service.
   Not taken: deeds of persons with a line alone.
8. **Whether the digest also posts one text to the channel.**
   Ruling (the lead, 2026-12-26): no. The wall's wiki copy and the weekly recap carry what waits.
   Not taken: one text a day to `team.channel`.
9. **How a handoff reaches a ticket outside the forge.**
   Ruling (the lead, 2026-12-26): the page offers the text and the ticket's link, and the operator pastes it.
   Not taken: a comment call in the pack beside the hourly job's assign.
10. **What a quest may name.**
    Ruling (the lead, 2026-12-26): items and ticket refs. A ticket's state comes from its `shadow` row.
    Not taken: also a milestone of the forge; items alone.
11. **Whether the catalogue gets a wiki copy.**
    Ruling (the lead, 2026-12-26): yes, at a Publish press, with team-area rows alone.
    Not taken: the catalogue for the operator alone.
12. **What makes a Jira ticket blocked in a goal's total.**
    Ruling (2026-12-30, note #166090): any of three signs: a status named Blocked, the Flagged mark, or an "is blocked by" link to a ticket that is not done.
    Not taken: one of the three alone.
