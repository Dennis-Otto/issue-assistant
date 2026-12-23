"""The comments of an issue that one task of the AI is about: those that it judges
together, and, of a thread too long to read whole, the first and the newest."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any

from .issues import (
    collapsed,
    conversing,
    is_bot,
    is_maintainer,
    judged_comment,
    judges,
    kind_of,
    text_of,
)
from .settings import LIGHT
from .values import created, login

# The most of one text, the issue's or a comment's, that the engine reads in
# issue.md; a longer one is cut off with a note.
MAX_RENDERED_TEXT = 20_000
# The most of all comments of the issue together that it reads there, with the first
# and the newest of a longer thread (shortened): an analysis pages through a long
# file, while a reply has four turns, and a tool of an engine may give a file of at
# most about 25,000 tokens in one. The longest of the 14 threads of other people that the assistant
# analyzed until 2026-12 had 30,000 characters.
MAX_THREAD = 200_000
MAX_THREAD_OF_REPLY = 50_000
# The part of it that goes to the newest comments, which say how things stand.
NEWEST = 0.75

# The tasks that judge one comment, the one that started them, and read nothing of
# the repository's issues besides their own.
REPLIES = ("maintainer-reply", "release-reply", "maintainer-question")

# The key that context gives a comment of a thread too long to read whole, for one of
# those that the AI doesn't read (shortened); GitHub sends no such key.
NOT_READ = "not_read"


def withheld(comment: dict[str, Any]) -> bool:
    """Whether the AI reads no text of the comment: GitHub shows it collapsed, or the
    thread is too long to read whole."""
    return collapsed(comment) or NOT_READ in comment


# The time in which the comments that a reply task may judge count as one, each after
# the one before it.
TOGETHER = timedelta(hours=1)


def starts_a_reply(issue: dict[str, Any], comment: dict[str, Any], mode: str) -> bool:
    """Whether the comment starts a run of the reply task of its own: one of its side
    that is no command, whose text GitHub shows, and that no bot wrote."""
    return (
        judges(issue, comment, mode)
        and conversing(issue, comment)
        and not is_bot(comment.get("user"))
        and not collapsed(comment)
    )


def judged_with(
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    judged: dict[str, Any],
    mode: str,
) -> list[dict[str, Any]]:
    """The comments that a reply task judges together with `judged`, which comes last:
    those that its side wrote before it, each within TOGETHER of the next, such as a
    question and the log that it forgot. A comment of the reporter ends them for the
    maintainers', and a closing by a release those of the reporter. The run of an
    earlier one leaves them to that of the last (turns.reply_left)."""
    if mode == "maintainer-question":
        return [judged]
    reporter = login(issue.get("user"))
    row = [judged]
    for comment in reversed(comments[: comments.index(judged)]):
        if kind_of(comment) == "released" or created(row[0]) - created(comment) > (
            TOGETHER
        ):
            break
        if starts_a_reply(issue, comment, mode):
            row.insert(0, comment)
        elif mode == "maintainer-reply" and login(comment.get("user")) == reporter:
            break
    return row


def taken_over(
    issue: dict[str, Any], comments: list[dict[str, Any]], since: datetime | None
) -> bool:
    """Whether a maintainer wrote to the reporter after the moment, in a comment that
    is no command and that GitHub doesn't show collapsed."""
    return since is not None and any(
        created(comment) > since
        and is_maintainer(comment)
        and not is_bot(comment.get("user"))
        and conversing(issue, comment)
        and not collapsed(comment)
        for comment in comments
    )


def task_comments(
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    mode: str,
    comment_id: int | None,
) -> list[dict[str, Any]]:
    """The comments that a task is about: those that a reply task judges, or, for a
    follow-up, the one whose event started the run; none for any other task."""
    if mode in REPLIES:
        judged = judged_comment(issue, comments, mode, comment_id)
        return [] if judged is None else judged_with(issue, comments, judged, mode)
    if mode == "follow-up" and comment_id is not None:
        return [item for item in comments if item.get("id") == comment_id]
    return []


def shortened(
    comments: list[dict[str, Any]], most: int, kept: Collection[int] = ()
) -> list[dict[str, Any]]:
    """The comments of a thread as the AI reads them: all of one that holds at most
    `most` characters, and of a longer one the newest, up to NEWEST of them, and the
    first, up to the rest; each other one gets the mark NOT_READ in its place, so that
    the numbers of the comments stay those of the page. Those at the places `kept`
    always stay, such as the comment that a reply task judges."""
    sizes = [
        0 if collapsed(comment) else min(len(text_of(comment)), MAX_RENDERED_TEXT)
        for comment in comments
    ]
    if sum(sizes) <= most:
        return comments
    read = set(kept)
    room = most - sum(sizes[index] for index in read)
    newest = range(len(comments) - 1, -1, -1)
    for places, least in ((newest, room * (1 - NEWEST)), (range(len(comments)), 0)):
        for index in places:
            if index in read:
                continue
            if room - sizes[index] < least:
                break
            room -= sizes[index]
            read.add(index)
    return [
        comment if index in read else {**comment, NOT_READ: True}
        for index, comment in enumerate(comments)
    ]


def read_of_thread(
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    mode: str,
    comment_id: int | None,
) -> list[dict[str, Any]]:
    """The comments of the issue as the task reads them (shortened), with those that it
    needs however long the thread is: those that it is about, and the assistant's last
    ones, whose questions a follow-up takes up and whose release a reply is about."""
    started = task_comments(issue, comments, mode, comment_id)
    own = [
        index
        for index, comment in enumerate(comments)
        if kind_of(comment) in {"analysis", "follow-up", "released"}
    ]
    return shortened(
        comments,
        MAX_THREAD_OF_REPLY if mode in LIGHT else MAX_THREAD,
        [comments.index(comment) for comment in started] + own[-2:],
    )


def part_read(
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    mode: str,
    comment_id: int | None,
    read: datetime | None,
) -> tuple[int, int] | None:
    """How many comments of the thread the AI read, and how many there were when it
    began to `read`, for the comment that it leads to; None for a thread read whole."""
    there = [item for item in comments if read is None or created(item) <= read]
    thread = read_of_thread(issue, there, mode, comment_id)
    unread = sum(NOT_READ in comment for comment in thread)
    return (len(thread) - unread, len(thread)) if unread else None
