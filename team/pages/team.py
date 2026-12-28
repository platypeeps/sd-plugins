"""Team (sd:15871), at /team: three views, This week, Worth a word and Cheers (sd:16162), and four small pages under them:
the rulings (sd:15872), the weekly recap, a handoff, and the catalogue of plugins and skills (sd:15874).

A view reads one document (`lib/views.py`), and a press the document of its feature (`lib/messages.py`). Each starts at the
gate (`lib/optin.py`): a feature that is off reads nothing. The one write is the press (`lib/press.py`), a journal command. No schedule and no command of this plugin
drafts, sends, posts or publishes: `bin/sd-team` tells the operator that something waits, and nothing more."""

from __future__ import annotations

import re
from datetime import datetime

from sd_dashboard.command_journal import Command, Settle
from sd_dashboard.v2.pages import Api, Area, Page, Setting

from .lib import optin, recognition


def _document(read):
    from .lib import forge_read, messages, press, views

    job = "job" in read.parameters
    given = (read.parameters.get("item") or [""])[0]
    if given and not re.fullmatch(r"[1-9][0-9]{0,11}", given):
        return 400, {"error": "item is not an item's number"}
    with forge_read.answers(last=not job) as answers:
        name = read.path.rsplit("/", 1)[1]
        found = views.VIEWS[name](read.connection) if name in views.VIEWS else messages.build(read.connection, name, int(given) if given else None, job=job)
    said = forge_read.said(answers if found["state"] != "down" else [])
    if said["unread"]:
        at = datetime.fromisoformat(said["read"]).astimezone().strftime("%Y-%m-%d %H:%M %Z")
        found.update(state="partial", reason=f"{found['reason']} The forge was not read again: {said['unread']}. This is its answer of {at}.".strip())
    return {**found, "running": press.status()["state"] == "running", "read": said["read"] or read.now, "refreshing": said["refreshing"]}


def _status(read):
    from .lib import press

    return press.status()


def _press(payload, principal):
    from .lib import press

    return press.request(dict(payload), principal)


def _preview(payload, principal):
    from .lib import press

    return press.preview(dict(payload))


def _look(handle):
    from .lib import press

    return press.look(handle)


def _what(match, payload) -> str:
    about = f" sd:{payload['item']}" if payload.get("item") else ""
    return f"{payload['feature']}{about}, {payload['mode']}: {', '.join(payload['ids'])}"


RUN = Settle(lambda answer, record: {"run": answer["run"]} if isinstance(answer.get("run"), str) else None, _look)

PAGE = Page(section="Team", routes=("/team",), html="team.html", item="sd:15871",
            api=(Api(pattern=r"/api/team/(?:week|word|cheers|digest|recap|kudos|handoff|decisions|wall|catalogue)", example="/api/team/week", read=_document, query=True),
                 Api("/api/team/run", _status), Api("/api/team/press", write=_press),
                 Api("/api/team/preview", write=_preview)),
            commands=(Command(r"/api/team/press", "Team messages", _what, run=RUN),),
            settings=(Setting(optin.ROSTER, "Who agreed to which team feature, one person a line: login=<forge login> "
                              "features=<ids> agreed=<date> how=<words> slack=<member id> recognition=<name in the recognition service>. A line without agreed and how "
                              "does not save; hide=badges on it shows no badge of theirs.", lines=True, problems=optin.problems),
                      Setting(recognition.VALUES, "The company values and goals a thanks is tied to, one a line: tag=<hashtag> name=<words> "
                              "means=<one line> for=<deeds: review, handoff> points=<number>. One line at most claims each deed.",
                              lines=True, problems=recognition.problems)),
            area=Area("message-square", group="Work"))
