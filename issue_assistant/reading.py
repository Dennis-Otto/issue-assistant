"""How the texts of a command reach the AI: the switch `reading` (#521, #585).

`rendered`, the default since #585, is way D of #488: after the sources, it reads
GitHub's rendering of each text by its number (`GitHub.renderings`), and the readers
take the converter's Markdown of it (`markdown_of`). A text without a rendering is left out, and a note of the script
takes its place (#585): neither its source nor anything cleaned of it reaches the
AI, its links give no attachment and its words no word of a search. When a text of
the task itself is left out, the AI skips the run. A second notice of each command
counts what the converter took out of the renderings, by kind and name, never a word
of a text (#585). `cleaned`, the way back, reads each text from its source, cleaned
as `shown` and `as_shown` clean it, and asks GitHub for no rendering. The discussion
assistant stays on `cleaned` in this step.

What the assistant decides by itself reads the same renderings on `rendered`: the
language of its comments, the area label of a form with its owners, and whether the
description of a merged pull request denies a fix. None of their texts is a text of
the task, and a text left out decides nothing; it never falls back to its cleaned
source, since anyone can write a text too large to render.
"""

from __future__ import annotations

import re
import time
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from typing import Any

from .converter import (
    DEEPEST,
    LONGEST_ALT,
    PICTURE_IN_CODE,
    TAKEN_OUT,
    WIDEST,
    Converted,
    markdown_of,
)
from .errors import AssistantError
from .github import GitHub
from .page import ShownPage, converted_page
from .renderings import (
    ANSWER,
    CHANGED,
    COMMENT,
    CONTEXT_RENDERING_LIMITS,
    DISCUSSION,
    FAILED,
    ISSUE,
    PULL,
    Limits,
    RenderingKey,
    Renderings,
    Text,
    comment_id,
)
from .structures import DRAWN
from .threads import withheld
from .values import command, login

# The values of the switch, the first the default (#585), and the variable of the
# environment through which the action hands it to the command line.
READING_CLEANED = "cleaned"
READING_RENDERED = "rendered"
READINGS = (READING_RENDERED, READING_CLEANED)
READING_VARIABLE = "READING"

# The address of a picture uploaded to GitHub, as its source holds it.
UPLOADED = "https://github.com/user-attachments/assets/"
# The same picture in a rendering: a signed address of private-user-images, valid for
# minutes and new on every read, whose path holds the uuid of the source's address,
# as /<user id>/<number>-<uuid>.<kind>. Every quantifier has a bound.
SIGNED_PICTURE = re.compile(
    r"https://private-user-images\.githubusercontent\.com/[0-9]{1,20}/[0-9]{1,20}-"
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
    r"\.[A-Za-z0-9]{1,16}(?:\?[^\"'\s<>]{0,4096})?"
)


# The names of what the converter took out, as the notice shows them: the converter's
# own words, with the names of the tags and attributes that GitHub's HTML holds, which
# GitHub's list of what it keeps decides, and never the value of an attribute, which
# the author of a text writes. A name of any other shape shows as OTHER_NAME.
HTML_NAME = r"[a-z][a-z0-9:-]{0,31}"
ATTRIBUTE_VALUE = re.compile(rf"(value {HTML_NAME}\[{HTML_NAME})=.*\]", re.DOTALL)
SHOWN_NAME = re.compile(
    rf"(?:(?:tag |in code |element without end )?<|</){HTML_NAME}>"
    rf"|(?:attribute|value) {HTML_NAME}\[{HTML_NAME}\]"
    rf"|{HTML_NAME}(?:\.sr-only)?"
    r"|<!-- -->|<!>|<\?>|<markup without end>|element in math"
    r"|element in a footnote reference|back link|back link with other text"
    rf"|content below {DEEPEST} elements|(?:cells|spans) past {WIDEST} columns"
    rf"|{PICTURE_IN_CODE}|alt past {LONGEST_ALT} characters"
)
OTHER_NAME = "a name of another shape"
# The name of a drawing is the type that GitHub's section of it carries, the value of
# an attribute: it shows only when it is one of the drawings that GitHub draws, or
# the converter's own word for a section without a type.
DRAWING_NAMES = DRAWN | {"drawing"}
# The names that the notice shows of each kind, the most frequent first.
MOST_NAMES = 10


def shown_name(name: str, kind: str = "unknown") -> str:
    """The name of a kind as the notice shows it: without the value of an
    attribute, and OTHER_NAME for a name of a shape that the converter doesn't
    write, or for a drawing of a type that GitHub doesn't draw."""
    if kind == "drawings":
        return name if name in DRAWING_NAMES else OTHER_NAME
    valued = ATTRIBUTE_VALUE.fullmatch(name)
    if valued:
        name = valued[1] + "]"
    return name if SHOWN_NAME.fullmatch(name) else OTHER_NAME


@dataclass
class TakenOut:
    """What the converter took out of the renderings of a command, each text once:
    how many it converted and, for each kind of TAKEN_OUT, how often each name came,
    as `shown_name` shows it."""

    texts: int = 0
    counts: dict[str, Counter[str]] = field(
        default_factory=lambda: {kind: Counter() for kind in TAKEN_OUT}
    )

    def add(self, counts: dict[str, Counter[str]]) -> None:
        """Take in the counts of one more converted text."""
        self.texts += 1
        for kind in TAKEN_OUT:
            for name, count in counts[kind].items():
                self.counts[kind][shown_name(name, kind)] += count

    def by_kind(self) -> dict[str, int]:
        """How often each kind of TAKEN_OUT came, all names together."""
        return {kind: self.counts[kind].total() for kind in TAKEN_OUT}

    def line(self) -> str:
        """The line of the notice: the texts converted, and each kind with its count
        and its names, numbers and names alone."""
        parts = []
        for kind, total in self.by_kind().items():
            names = sorted(
                self.counts[kind].items(), key=lambda item: (-item[1], item[0])
            )
            shown = [f"{name}: {count}" for name, count in names[:MOST_NAMES]]
            rest = names[MOST_NAMES:]
            if rest:
                shown.append(
                    f"{len(rest)} more names: {sum(count for _, count in rest)}"
                )
            parts.append(
                f"{kind}: {total}" + (f" ({', '.join(shown)})" if shown else "")
            )
        return (
            f"What the converter took out of the renderings: {self.texts} converted; "
            + "; ".join(parts)
            + "."
        )


def canonical_pictures(html: str) -> str:
    """The rendering with each signed address of an uploaded picture written back as
    the address of the source, found by its uuid: the converter keeps an address only
    where the source holds it, and no signed address reaches the AI or
    attachments.md."""
    if "private-user-images" not in html:
        return html
    return SIGNED_PICTURE.sub(lambda found: UPLOADED + found[1], html)


def body_of(item: dict[str, Any]) -> str:
    """The text of an item of the first step, whole, as the answer of a rendering
    holds it beside its HTML."""
    return str(item.get("body") or "")


def issue_texts(
    repository: str,
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    reporter_only: bool = False,
    task: Collection[str] = (),
    first: bool = True,
) -> list[Text]:
    """The issue and its comments, in their order, as texts of renderings: a
    comment whose text the AI doesn't read is never asked for, nor, with
    `reporter_only`, one that its reporter didn't write. The issue is a text of the
    task unless `first` is False, as for what the assistant decides by itself, and
    so is each comment whose REST id is in `task`, the one that started a follow-up
    and those that a reply task judges."""
    number = issue["number"]
    reporter = login(issue.get("user"))
    return [Text(repository, ISSUE, number, body_of(issue), first=first)] + [
        Text(
            repository,
            COMMENT,
            number,
            body_of(comment),
            comment_id(comment),
            withheld(comment)
            or (reporter_only and login(comment.get("user")) != reporter),
            comment_id(comment) in task,
        )
        for comment in comments
    ]


def other_texts(repository: str, items: list[dict[str, Any]]) -> list[Text]:
    """Other issues, those of issues.jsonl or of a related repository."""
    return [Text(repository, ISSUE, item["number"], body_of(item)) for item in items]


def discussion_texts(repository: str, items: list[dict[str, Any]]) -> list[Text]:
    """The other discussions, each with its marked answer, unless GitHub shows that
    collapsed."""
    texts = []
    for item in items:
        texts.append(Text(repository, DISCUSSION, item["number"], body_of(item)))
        answer = item.get("answer") or {}
        if answer and not answer.get("isMinimized"):
            texts.append(Text(repository, ANSWER, item["number"], body_of(answer)))
    return texts


@dataclass(frozen=True)
class LeftOut:
    """A text that the reading `rendered` leaves out, since GitHub's rendering of it
    couldn't be read, for `reason`, one of REASONS: the AI reads the note of the
    script in its place, outside any fence, never its source."""

    reason: str

    @property
    def note(self) -> str:
        return (
            f"(GitHub's rendering of this text couldn't be read: {self.reason}; its "
            "text isn't shown.)"
        )


# What a reader gives for a text: the converter's Markdown of its rendering, a text
# left out, or None for its cleaned source: on `cleaned`, and on `rendered` for a
# text that is never asked for, a comment that GitHub shows collapsed or an empty
# text.
Read = str | LeftOut | None
# What the rendering of a text shows of addresses for the attachments
# (Converted.shown), a text left out, or None for its cleaned source.
Shown = tuple[tuple[str, bool], ...] | LeftOut | None


class LeftOutTask(AssistantError):
    """A text of the task itself is left out on `rendered`: the AI skips the run,
    and nothing is posted. The message names the text and the reason, never a word
    of the text."""

    def __init__(self, what: str, reason: str) -> None:
        super().__init__(
            f"GitHub's rendering of {what} couldn't be read: {reason}. The AI skips "
            "this run, so nothing is posted; a run by hand starts it again."
        )
        self.reason = reason


@dataclass
class TextReader:
    """The texts of one command as its readers take them: on `cleaned` nothing, so
    that each reader reads the cleaned source as before; on `rendered` the
    converter's Markdown of each text that GitHub rendered, read within `limits`,
    which each read uses up for the next, and a text left out for each other text
    that was asked for."""

    repository: str = ""
    reading: str = READING_CLEANED
    limits: Limits = CONTEXT_RENDERING_LIMITS
    renderings: Renderings | None = None
    converted: dict[tuple[RenderingKey, bool], Converted] = field(default_factory=dict)
    taken: TakenOut = field(default_factory=TakenOut)
    # The page of each text that a decision read, which the box of the opt-out reads.
    pages: dict[RenderingKey, ShownPage] = field(default_factory=dict)

    @property
    def renders(self) -> bool:
        """Whether the reader reads GitHub's renderings: on `rendered`."""
        return self.reading == READING_RENDERED

    def read(self, github: GitHub, texts: list[Text]) -> None:
        """Ask GitHub for the renderings of the texts; nothing on `cleaned`.

        A text whose rendering or reason an earlier read of the command holds is
        read once: it stays in the list, not asked for, as a collapsed comment does,
        so that each comment keeps its place among those of its issue, by which the
        windows of the request find it, and it keeps what it holds."""
        if not self.renders:
            return
        held = self.renderings or Renderings()
        texts = [
            replace(text, hidden=True)
            if text.key in held.html or text.key in held.reasons
            else text
            for text in texts
        ]
        began = time.monotonic()
        found = github.renderings(texts, self.limits)
        self.limits = self.limits.after(found, time.monotonic() - began)
        if self.renderings is None:
            self.renderings = found
        else:
            self.renderings.add(found)

    def notice(self) -> None:
        """The notice of the renderings of the command, with counts alone."""
        if self.renderings is not None:
            self.renderings.notice()

    def taken_notice(self) -> None:
        """The notice of what the converter took out of the renderings of the
        command, once its texts are written: counts and names alone, also when it
        took out nothing; none on `cleaned`."""
        if self.renderings is not None:
            command("notice", self.taken.line())

    def left_out(self, texts: list[Text]) -> tuple[Text, str] | None:
        """The first of the texts that is left out, with its reason; None when each
        has its rendering or isn't asked for."""
        reasons = self.renderings.reasons if self.renderings else {}
        return next(
            ((text, reasons[text.key]) for text in texts if text.key in reasons), None
        )

    def conversion(
        self, key: RenderingKey, source: str, notes: bool = True
    ) -> Converted | LeftOut | None:
        """The converter's reading of the rendering of a text, once for each key, so
        that its Markdown and its links come from one conversion; a LeftOut for a
        text that was asked for and has no rendering; None for its cleaned source.
        With `notes` False, as `as_shown` reads, each note is a space, and the page of
        the text is recorded from the same parse, for the box of the opt-out."""
        renderings = self.renderings
        html = renderings.html.get(key) if renderings else None
        if html is None:
            reason = renderings.reasons.get(key) if renderings else None
            return None if reason is None else LeftOut(reason)
        if (key, notes) not in self.converted:
            html = canonical_pictures(html)
            if notes:
                converted = markdown_of(html, source)
            else:
                converted, self.pages[key] = converted_page(html, source, notes)
            self.converted[(key, notes)] = converted
            # With and without its notes, a text takes out the same: it counts once.
            if (key, not notes) not in self.converted:
                self.taken.add(converted.counts)
        return self.converted[(key, notes)]

    def markdown(self, key: RenderingKey, source: str, notes: bool = True) -> Read:
        """The converter's Markdown of the rendering of a text (conversion)."""
        converted = self.conversion(key, source, notes)
        return converted.text if isinstance(converted, Converted) else converted

    def page(
        self, item: dict[str, Any], repository: str = ""
    ) -> ShownPage | LeftOut | None:
        """The boxes and blocks of the page of the issue `item` of this repository, or
        of the related `repository` (record_page), as `conversion` gives it."""
        key = (repository or self.repository, ISSUE, item["number"], "")
        converted = self.conversion(key, body_of(item), notes=False)
        return self.pages[key] if isinstance(converted, Converted) else converted

    def shown(self, item: dict[str, Any], number: int = 0) -> Shown:
        """What the rendering of the issue `item`, or with `number` of its comment
        `item`, shows of addresses for the attachments (Converted.shown)."""
        if number:
            key = (self.repository, COMMENT, number, comment_id(item))
        else:
            key = (self.repository, ISSUE, item["number"], "")
        converted = self.conversion(key, body_of(item))
        return converted.shown if isinstance(converted, Converted) else converted

    def issue(
        self, item: dict[str, Any], repository: str = "", notes: bool = True
    ) -> Read:
        """An issue of this repository, or of the related `repository`."""
        key = (repository or self.repository, ISSUE, item["number"], "")
        return self.markdown(key, body_of(item), notes)

    def comment(self, number: int, item: dict[str, Any], notes: bool = True) -> Read:
        """A comment of the issue `number`."""
        key = (self.repository, COMMENT, number, comment_id(item))
        return self.markdown(key, body_of(item), notes)

    def pull(self, item: dict[str, Any], notes: bool = False) -> Read:
        """The description of the pull request `item` of this repository, with a
        space for each note, as the sweep reads it for the denial of a fix."""
        key = (self.repository, PULL, item["number"], "")
        return self.markdown(key, body_of(item), notes)

    def read_pulls(self, github: GitHub, pulls: list[dict[str, Any]]) -> None:
        """Ask for the renderings of the descriptions of the pull requests, none a
        text of the task; nothing on `cleaned`."""
        self.read(
            github,
            [
                Text(self.repository, PULL, pull["number"], body_of(pull))
                for pull in pulls
            ],
        )

    def read_reporter(
        self, github: GitHub, issue: dict[str, Any], comments: list[dict[str, Any]]
    ) -> None:
        """Ask for the renderings of the issue and of the comments of its reporter,
        none a text of the task; nothing on `cleaned`."""
        self.read(
            github,
            issue_texts(
                self.repository, issue, comments, reporter_only=True, first=False
            ),
        )

    def read_issues(self, github: GitHub, issues: list[dict[str, Any]]) -> None:
        """Ask for the renderings of the texts of the issues, none a text of the
        task; nothing on `cleaned`."""
        self.read(github, other_texts(self.repository, issues))

    def changed(self, item: dict[str, Any]) -> bool:
        """Whether the rendering of the issue `item` was left out because its text
        changed before the request. That reason is forgotten, so that a read of the
        issue as it is now asks for its rendering again."""
        return self.forgot(item, CHANGED)

    def failed(self, item: dict[str, Any]) -> bool:
        """Whether the rendering of the issue `item` was left out because its request
        failed. That reason is forgotten, so that the request goes once more, as that
        of a text of the task does (#598)."""
        return self.forgot(item, FAILED)

    def forget(self, reason: str) -> None:
        """Forget the texts that were left out for `reason`, so that the next read
        asks for them again."""
        renderings = self.renderings or Renderings()
        for key in [key for key, why in renderings.reasons.items() if why == reason]:
            del renderings.reasons[key]
            renderings.fallbacks[reason] -= 1

    def forgot(self, item: dict[str, Any], reason: str) -> bool:
        """Whether the rendering of the issue `item` was left out for `reason`, which
        is forgotten then, so that the next read asks for it again."""
        key = (self.repository, ISSUE, item["number"], "")
        renderings = self.renderings
        if renderings is None or renderings.reasons.get(key) != reason:
            return False
        del renderings.reasons[key]
        renderings.fallbacks[reason] -= 1
        return True

    def discussion(self, item: dict[str, Any]) -> Read:
        return self.markdown(
            (self.repository, DISCUSSION, item["number"], ""), body_of(item)
        )

    def answer(self, item: dict[str, Any]) -> Read:
        """The marked answer of the discussion `item`."""
        return self.markdown(
            (self.repository, ANSWER, item["number"], ""),
            body_of(item.get("answer") or {}),
        )


# The reader of every command that reads no rendering.
CLEANED_READER = TextReader()
