"""What the assistant decides by itself from the texts of an issue, as GitHub shows
them: the area label of a form with its owners, the language of its comments, and
the box of the opt-out, with which its reporter keeps the AI out.

On the reading `rendered`, each reads the converter's Markdown of GitHub's rendering
of its texts, which a `TextReader` of its command reads once, by number, as the AI
reads them; a text left out decides nothing, and nothing falls back to its cleaned
source, since anyone can write a text too large to render. The box reads the page
of the rendering (shown_box), and a text left out counts as the box ticked, on the
safe side. On `cleaned`, each reads the source cleaned by `as_shown`, as before. The denial of a fix in the description
of a merged pull request reads the same way, in the sweep (`description_denies`).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from functools import lru_cache
from typing import Any

from .constants import MUTED
from .github import GitHub
from .issues import (
    Visible,
    as_shown,
    box_ticked,
    collapsed,
    form_fields,
    marker,
    offers_box,
    text_of,
)
from .languages import ANSWER_LANGUAGES, detect_language
from .page import BOX, ShownPage
from .patterns import INVISIBLE
from .reading import LeftOut, Read, TextReader, issue_texts, other_texts
from .renderings import Text
from .settings import Config, label_names
from .values import command, login

# The comments among which the language looks for the reporter's on the reading
# `rendered`: their ids and cursors fit on one page, so that their renderings take
# one request, or two when the reporter's comments don't stand together.
LANGUAGE_COMMENTS = 99
# A piece of the words of a page: letters and digits between all else.
PIECE = re.compile(r"[^\W_]+")


def shown_by(read: Read, source: str) -> str | LeftOut:
    """A text as what the assistant decides by itself reads it, from what a reader
    gave for it: the converter's Markdown of GitHub's rendering, read with a space
    for each note, as `as_shown` has it; the text left out, which decides nothing;
    or, for None, on `cleaned` and for a text that is never asked for, such as an
    empty one, its source as `as_shown` cleans it."""
    if read is None:
        return as_shown(source)
    if isinstance(read, str):
        return Visible()(read)
    return read


def form_labels(
    issue: dict[str, Any], config: Config, reader: TextReader | None = None
) -> list[str]:
    """The labels that the answer of the area field chooses, as GitHub shows it: on
    `rendered`, from the rendering of the text that `reader` holds, so that its
    form chooses no area label, and no owners, when that is left out; a notice
    says so, with the reason."""
    area = form_area(issue, config, reader)
    if isinstance(area, list):
        return area
    command(
        "notice",
        f"#{issue['number']}: GitHub's rendering of its text couldn't be read "
        f"({area.reason}), so its form chooses no area label and no owners.",
    )
    return []


def form_area(
    issue: dict[str, Any], config: Config, reader: TextReader | None = None
) -> list[str] | LeftOut:
    """The labels that the answer of the area field chooses, as `reader` gives the
    text of the issue (shown_by), or the text left out, which chooses none.

    GitHub joins the options of a dropdown with `multiple: true` with ", "; an
    option that holds ", " itself stays one answer.
    """
    read = None if reader is None else reader.issue(issue, notes=False)
    shown = shown_by(read, text_of(issue))
    if not isinstance(shown, str):
        return shown
    area = form_fields(shown).get(config.area_field, "")
    options = {option for label in config.labels for option in label.form_options}
    answers = {area} if area in options else set(area.split(", "))
    return [label.name for label in config.labels if answers & set(label.form_options)]


def recorded_language(comments: list[dict[str, Any]]) -> str | None:
    """The language that the marker of the assistant's last analysis or follow-up
    records, also when GitHub shows it collapsed; None without one."""
    for comment in reversed(comments):
        found = marker(comment)
        if found and found[0] in {"analysis", "follow-up"} and "lang" in found[1]:
            language = found[1]["lang"]
            return language if language in ANSWER_LANGUAGES else "en"
    return None


def language_texts(
    reader: TextReader, issue: dict[str, Any], comments: list[dict[str, Any]]
) -> list[Text]:
    """The texts that issue_language reads with `reader` for the issue: the issue
    and its reporter's comments among the first LANGUAGE_COMMENTS, none a text of
    the task; none when a marker records the language. A step of the sweep reads
    them for all its comments in one go, so that issue_language finds them held."""
    if recorded_language(comments) is not None:
        return []
    return issue_texts(
        reader.repository,
        issue,
        comments[:LANGUAGE_COMMENTS],
        reporter_only=True,
        first=False,
    )


def issue_language(
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    reader: TextReader | None = None,
    github: GitHub | None = None,
) -> str:
    """The language of the assistant's last analysis, or the one the reporter writes
    in, as GitHub shows their words: a comment of theirs that GitHub shows collapsed
    chooses nothing. The marker of an analysis counts also when it is collapsed,
    and reads no rendering.

    On `rendered`, `reader` reads with `github` the renderings of the text and of
    the reporter's comments among the first LANGUAGE_COMMENTS, unless it holds them
    already, and a text left out counts as no words, with a notice of counts and
    reasons alone; English when no text gives any. On `cleaned`, every comment of
    the reporter counts, cleaned by `as_shown`."""
    language = recorded_language(comments)
    if language is not None:
        return language
    author = login(issue.get("user"))
    if reader is None or not reader.renders:
        body = as_shown(text_of(issue))
        texts = [" ".join(form_fields(body).values()) or body] + [
            as_shown(text_of(comment))
            for comment in comments
            if login(comment.get("user")) == author and not collapsed(comment)
        ]
        return detect_language(" ".join(texts))
    comments = comments[:LANGUAGE_COMMENTS]
    if github is not None:
        reader.read_reporter(github, issue, comments)
    mine = [
        comment
        for comment in comments
        if login(comment.get("user")) == author and not collapsed(comment)
    ]
    reasons: Counter[str] = Counter()
    texts = []
    shown = shown_by(reader.issue(issue, notes=False), text_of(issue))
    if isinstance(shown, str):
        texts.append(" ".join(form_fields(shown).values()) or shown)
    else:
        reasons[shown.reason] += 1
    for comment in mine:
        read = reader.comment(issue["number"], comment, notes=False)
        shown = shown_by(read, text_of(comment))
        if isinstance(shown, str):
            texts.append(shown)
        else:
            reasons[shown.reason] += 1
    if reasons:
        command(
            "notice",
            f"The language of #{issue['number']} reads {reasons.total()} texts "
            "without GitHub's rendering as no words: "
            + "; ".join(f"{reason}: {count}" for reason, count in reasons.items())
            + ".",
        )
    return detect_language(" ".join(texts))


def fold(text: str) -> str:
    """The text as the box compares it: without invisible characters, accents and
    other combining marks, in compatibility forms (NFKD) and without case."""
    if text.isascii():
        return text.casefold()
    text = unicodedata.normalize("NFKD", INVISIBLE.sub("", text))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def pieces(text: str) -> str:
    """The pieces of letters and digits of the text, folded, each between NUL."""
    return "\0" + "\0".join(PIECE.findall(fold(text))) + "\0"


@lru_cache(maxsize=64)
def phrase(words: str) -> re.Pattern[str] | None:
    """What finds the letters of `words` in the pieces of a text: one after the
    other, from the start of a piece to the end of one, with any boundary of pieces
    between them, so that `assis` and `tant` on two rows, `A.I.` and `réad` hold
    their words, while `nonautomated` holds no `automated`; None for words without
    a letter."""
    letters = "".join(PIECE.findall(fold(words)))
    if not letters:
        return None
    return re.compile("\0" + "\0?".join(map(re.escape, letters)) + "\0")


def shown_box(
    page: ShownPage, field: str, options: tuple[str, ...]
) -> tuple[bool, bool]:
    """Whether the page offers the box of the opt-out, and whether it shows it ticked.

    A box of the option holds the letters of one of the `options` in its words
    (phrase). The field starts at a block whose words hold the name of the field, and
    reaches down to the next heading of the third level that doesn't; a name without
    a letter counts only as such a heading. A ticked box of the option anywhere, or
    any ticked box in the field, ticks it; a box of the option or the field, ticked
    or not, offers it. A box that the converter couldn't read counts as a box of the
    option, and a box never names the field."""
    name = phrase(field)
    wanted = [found for found in map(phrase, options) if found is not None]
    bare = " ".join(field.split())
    named = ticked = inside = False
    for block in page:
        if block.kind == BOX:
            text = pieces(block.words)
            option = block.unread or any(found.search(text) for found in wanted)
            named = named or option
            ticked = ticked or bool(block.ticked and (inside or option))
        elif (
            name.search(pieces(block.words))
            if name is not None
            else block.tag == "h3" and block.words == bare
        ):
            named = inside = True
        elif block.tag == "h3":
            inside = False
    return named, ticked


def box_of(
    issue: dict[str, Any],
    config: Config,
    reader: TextReader | None = None,
    repository: str = "",
    offers: bool = False,
) -> bool | LeftOut:
    """Whether the text of the issue has the box of the opt-out ticked, or with
    `offers` whether it offers it: on `rendered`, as GitHub's rendering of the text
    that `reader` holds shows it (shown_box), or the text left out; on `cleaned`,
    and for a text that is never asked for, such as an empty one, from its source
    (box_ticked, offers_box)."""
    page = (
        None if reader is None or not reader.renders else reader.page(issue, repository)
    )
    if page is None:
        return (offers_box if offers else box_ticked)(text_of(issue), config)
    if isinstance(page, LeftOut):
        return page
    return shown_box(page, config.opt_out_field, config.opt_out_options)[not offers]


def ticked_box(
    issue: dict[str, Any],
    config: Config,
    reader: TextReader | None = None,
    repository: str = "",
) -> bool:
    """Whether the box of the opt-out is ticked (box_of); a text left out counts as
    ticked."""
    found = box_of(issue, config, reader, repository)
    return isinstance(found, LeftOut) or found


def offered_box(
    issue: dict[str, Any], config: Config, reader: TextReader | None = None
) -> bool:
    """Whether the text offers the box of the opt-out (box_of); a text left out
    counts as offering it."""
    found = box_of(issue, config, reader, offers=True)
    return isinstance(found, LeftOut) or found


def opted_out(
    issue: dict[str, Any],
    config: Config,
    reader: TextReader | None = None,
    repository: str = "",
) -> bool:
    """Whether the AI stays out of the issue at its reporter's wish, also when it
    reads for another issue: the issue is still muted and the box ticked (ticked_box),
    on `rendered` as the rendering that `reader` holds shows it. Both ways back remove
    the label: the reporter's /assistant again and a maintainer's /assistant
    unmute."""
    return MUTED in label_names(issue) and ticked_box(issue, config, reader, repository)


def read_box(
    github: GitHub,
    reader: TextReader,
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
) -> None:
    """Ask for the rendering of the issue for its box, in one request with the texts
    that issue_language reads, so that the language finds them held; nothing on
    `cleaned`."""
    texts = language_texts(reader, issue, comments)
    reader.read(github, texts or other_texts(reader.repository, [issue]))
