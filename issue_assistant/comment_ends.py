"""Where an HTML comment of an issue ends for GitHub: at its `-->`, or not before
the end of the text, where a block of another kind may end before that `-->`, where
GitHub's HTML parser ends the comment before CommonMark does and a tag may follow,
or where CommonMark may read its `<!--` as text and a part that the page hides may
start before that `-->`; tags.py reads the tags with it.
"""

from __future__ import annotations

import re

from .markup import INLINE_TAG, ROW_END, Blocks, Fences, Rows, Searches, row_end
from .patterns import BANG_END_FROM, DASHED_END_FROM, TAG_START


def comment_runs_on(text: str, opening: int, close: int, search: Searches) -> bool:
    """Whether GitHub may hide text after the `-->` at `close` that ends the comment
    whose `<!--` starts at `opening`, as comment_close finds it.

    GitHub's HTML parser ends a comment at the first `-->` or, from the `<` + 4 on,
    `--!>`. CommonMark ends an inline comment at a `-->` too, but at none that a
    `-` comes before, as in `--->`: from there it reads on to the next `-->` without
    one, as plain_comment_close finds it. Up to its own end it hands the HTML on, and
    the parser reads what follows the end of the comment as HTML: a tag that starts
    there and holds a `-->` in a quoted value reads on into the text after it, to a
    quote in the HTML that follows, and an element such as a `<video>` hides what it
    holds (`gh api -X POST markdown` with the mode gfm, 2026-11-23). Where a tag
    starts there, the reading can't tell how far it reaches, and the comment hides
    the rest of the text."""
    bang = text.find("--!>", opening + BANG_END_FROM, close)
    reach = close
    if close >= opening + DASHED_END_FROM and text[close - 1] == "-":
        plain = search.plain_close(close + len("-->"))
        reach = close if plain < 0 else plain
    if bang < 0 and reach == close:
        return False  # The HTML parser ends the comment where CommonMark does.
    tag = search(TAG_START, close if bang < 0 else bang)
    return tag is not None and tag.start() < reach


# What may start a part of a text that the page hides, between a `<!--` that
# CommonMark may read as text and its `-->`: a tag or an end tag; markup other than
# a comment, as an instruction or a declaration (a second `<!--` would end at the
# same `-->`); or a row that may start a link reference definition or a footnote,
# with a `[` after the marks of its quotes and list items.
PART_START = re.compile(
    r"<(?:[A-Za-z/?]|!(?!--))"
    r"|(?:\r\n?|\n)(?:[ \t]*+(?:>|(?:[-+*]|\d{1,9}[.)])(?=[ \t]|$)))*+[ \t]*+\[",
    re.MULTILINE,
)
# The start of a tag of an element that the page shows, of a name in ASCII letters
# of any case, as the HTML parser reads one: none of a `video`, an `rp` or a
# `relative-time`, whose content the page hides, nor of an `svg` or a `math`, in
# which a void element hides what follows it.
SHOWN_TAG_START = re.compile(
    r"</?(?!(?ai:video|rp|relative-time|svg|math)(?=[\t\n\f\r />]))[A-Za-z]"
)


def parts_between(text: str, start: int, stop: int, inside: bool) -> bool:
    """Whether something from `start` to `stop` may start a part that the page
    hides, as PART_START finds it. A tag passes that ends on its row before `stop`,
    with no `>` in a value, whose element the page shows, as SHOWN_TAG_START finds
    it, where the reading is `inside` no hidden element and no open `<svg>` or
    `<math>`; inside one, every tag counts. The search reads no further than the
    `-->` at `stop`, which the lookaheads of PART_START may read and which starts
    nothing that it finds, and each tag once: what comment_closes asks of one
    comment, it asks of no other, as the reading goes on after its `-->`."""
    position, end = start, stop + len("-->")
    while (found := PART_START.search(text, position, end)) is not None:
        at = found.start()
        shown = not inside and SHOWN_TAG_START.match(text, at)
        tag = INLINE_TAG.match(text, at, stop) if shown else None
        if (
            tag is None
            or ROW_END.search(text, at, tag.end())
            or text.find(">", at, tag.end() - 1) >= 0
        ):
            return True
        position = tag.end()
    return False


def comment_closes(
    text: str,
    start: int,
    closed: int,
    fences: Fences,
    blocks: Blocks,
    search: Searches,
    inside: bool = False,
) -> bool:
    """Whether a comment that starts at a position ends at the `-->` that ends at
    `closed` for GitHub: where an HTML block may hold it, no block of another kind
    that may hold it ends before that `-->`, such as one of a tag at a blank row, and
    in a quote or a list item every row up to that `-->` is surely a row of the
    block, as the blocks of tags ask of their later rows, or a blank row of a list
    item. Otherwise the block may end before it: GitHub shows that `-->` as text, and
    the comment hides the rest of the text. So it does where GitHub's HTML parser
    ends it before CommonMark does and a tag may follow, as comment_runs_on says.

    Where no HTML block may hold it, CommonMark may read its `<!--` as text: after
    a backslash, in a code span, in the title or the destination of a link, in a
    value of a tag, or where its paragraph, item or cell ends before the `-->`; and
    so in fenced or indented code, but for fenced code that holds the `-->` as well.
    GitHub then shows the `<!--` and reads on, and the `-->` may stand in a part that
    the page hides and that starts between them: a quoted value of a tag, what a
    `<video>` or an `<rp>` holds, what a void tag holds in an open `<svg>` or
    `<math>`, or a link reference definition. The reading can't tell such a `<!--`
    from a comment, so the comment ends at its `-->` only where nothing between them
    may start such a part, as parts_between says, `inside` a hidden element or an
    open `<svg>` or `<math>` or not."""
    code = fences.block(start)
    if code is not None and closed <= code[1]:
        return True
    if comment_runs_on(text, start, closed - len("-->"), search):
        return False
    after, stop = start + len("<!--"), closed - len("-->")
    if ROW_END.search(text, start, closed) is None:
        # On one row, where only a `<` may start a part that the page hides, and
        # which an HTML block that may hold the comment holds up to its end.
        if text.find("<", after, stop) < 0 or blocks.holding(start):
            return True
        return not parts_between(text, after, stop, inside)
    held = [] if code is not None else blocks.holding(start)
    if not held:
        return not parts_between(text, after, stop, inside)
    if any(
        blocks.end(block.row) < closed
        for block in held
        if block.row.lastgroup != "comment"
    ):
        return False  # A block of another kind may hold it and end before.
    rows = Rows(text, held, blocks)
    if rows.top:
        return True
    position = start
    while (line := ROW_END.search(text, position, closed)) is not None:
        position = line.end()
        if not rows.surely_held(position) and (
            rows.depth or text[position : row_end(text, position)].strip(" \t")
        ):
            return False
    return True
