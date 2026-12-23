"""Whether a run of the AI still has something to do when its turn comes.

Minutes pass between an event and the AI, up to an hour when the runners are busy, and
the conversation goes on. The event job asks before it names a task, and `context`
once more before the AI starts, so that no run costs anything whose answer `apply`
would throw away: `nothing_left` gives the reason, and empty while there is a task.
Whatever it leaves out, a person has seen to it already or a later run reads it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .applying import (
    answered_discussion,
    answered_since,
    has_its_answer,
    no_follow_up,
)
from .constants import MUTED, NEEDS_INFO
from .errors import AssistantError
from .github import GitHub
from .issues import (
    command_of,
    follow_up_due,
    is_maintainer,
    judged_comment,
    kind_of,
)
from .settings import Config, label_names
from .threads import judged_with, starts_a_reply, taken_over
from .values import created, login


@dataclass(frozen=True)
class Turn:
    """A task of the AI on an issue: its mode, the comment whose event started it, and
    since when the conversation may have moved on, the moment of that event. `first`
    is the analysis that every new issue gets, and `asked` a run that a person asked
    for, by hand or with a command: it goes on whatever was written meanwhile.
    `recorded` says that the event job counted the run toward `release_replies`, so
    that a later comment may find none left: this one then reads its own."""

    mode: str
    comment_id: int | None = None
    since: datetime | None = None
    first: bool = False
    asked: bool = False
    recorded: bool = False


class NothingLeft(AssistantError):
    """The conversation moved on while the run waited, so the AI skips it."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            f"{reason[0].upper()}{reason[1:]}, so the AI skips this run; nothing is "
            "posted and nothing spent."
        )


def nothing_left(
    github: GitHub,
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    turn: Turn,
    config: Config,
) -> str:
    """Why the task has nothing left to do on the issue, as its state, its labels and
    its comments are now; empty when the AI may start.

    For most of the reasons, `apply` would write nothing either. Besides them, a
    maintainer muted the issue, or answered a new one and so took it over; and a
    comment that its author followed up within the hour is read with the later one,
    in the run of that one alone. A dry run goes on where only the state is in the
    way, to show what it would post, as the event job does."""
    number = issue["number"]
    if not github.dry_run:
        if issue.get("locked"):
            return f"#{number} is locked"
        shut = issue["state"] != "open"
        if shut != (turn.mode == "release-reply"):
            return f"#{number} is {'closed' if shut else 'open again'}"
    if turn.mode == "maintainer-question":
        judged = judged_comment(issue, comments, turn.mode, turn.comment_id)
        if judged is None:
            return f"the question on #{number} is gone"
        if turn.comment_id is not None and has_its_answer(comments, judged):
            return f"the question on #{number} has its answer"
        return ""
    if turn.asked:
        return ""
    if MUTED in label_names(issue) or muted_since(issue, comments, turn.since):
        return f"the assistant is muted on #{number}"
    if turn.first:
        if any(kind_of(comment) == "analysis" for comment in comments):
            # Such as one that came with its issue from another repository.
            return f"#{number} has a first analysis"
        if taken_over(issue, comments, turn.since):
            return f"a maintainer answered on #{number}"
        return ""
    if turn.mode == "follow-up":
        author = login(issue.get("user"))
        if follow_up_due(comments, author, config.lifecycle.max_follow_ups) is None:
            return no_follow_up(number)
        return ""
    if turn.mode in {"maintainer-reply", "release-reply"}:
        return reply_left(github, issue, comments, turn)
    return ""


def discussion_left(
    github: GitHub, discussion: dict[str, Any], turn: Turn, config: Config
) -> str:
    """Why a discussion gets no first answer any more, as apply decides it; empty when
    the AI may start."""
    number = discussion["number"]
    if not github.dry_run and (discussion["state"] != "open" or discussion["locked"]):
        return f"Discussion #{number} is closed or locked"
    return "" if turn.asked else answered_discussion(discussion, config)


def reply_left(
    github: GitHub,
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    turn: Turn,
) -> str:
    """Why nobody needs to judge the comment of a reply task any more."""
    number = issue["number"]
    judged = judged_comment(issue, comments, turn.mode, turn.comment_id)
    if judged is None:
        return f"the comment on #{number} is gone"
    if turn.mode == "maintainer-reply":
        if NEEDS_INFO in label_names(issue):
            return f"#{number} waits for its reporter already"
        if answered_since(github, issue, comments, created(judged)):
            return f"the reporter of #{number} answered"
    if not turn.recorded and any(
        judged in judged_with(issue, comments, later, turn.mode)
        for later in comments[comments.index(judged) + 1 :]
        if starts_a_reply(issue, later, turn.mode)
    ):
        return (
            f"the author of the comment on #{number} wrote another one, whose own "
            "run reads both"
        )
    return ""


def muted_since(
    issue: dict[str, Any], comments: list[dict[str, Any]], since: datetime | None
) -> bool:
    """Whether a maintainer muted the issue with a command whose own run still waits
    for this one to end, as the runs of an issue wait for each other."""
    given = [
        found.name
        for comment in comments
        if since is not None
        and created(comment) > since
        and is_maintainer(comment)
        and (found := command_of(issue, comment)) is not None
        and found.name in {"mute", "unmute"}
    ]
    return given[-1:] == ["mute"]
