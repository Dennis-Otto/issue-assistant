"""Where an HTML comment of an issue ends for GitHub: at its `-->`, or not before
the end of the text, where a block of another kind may end before that `-->`, or
where GitHub's HTML parser ends the comment before CommonMark does and a tag may
follow; tags.py reads the tags with it.
"""

from __future__ import annotations

from .markup import ROW_END, Blocks, Fences, Rows, Searches, row_end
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


def comment_closes(
    text: str, start: int, closed: int, fences: Fences, blocks: Blocks, search: Searches
) -> bool:
    """Whether a comment that starts at a position ends at the `-->` that ends at
    `closed` for GitHub: where an HTML block may hold it, no block of another kind
    that may hold it ends before that `-->`, such as one of a tag at a blank row, and
    in a quote or a list item every row up to that `-->` is surely a row of the
    block, as the blocks of tags ask of their later rows, or a blank row of a list
    item. Otherwise the block may end before it: GitHub shows that `-->` as text, and
    the comment hides the rest of the text. So it does where GitHub's HTML parser
    ends it before CommonMark does and a tag may follow, as comment_runs_on says."""
    if fences.holds(start):
        return True
    if comment_runs_on(text, start, closed - len("-->"), search):
        return False
    if ROW_END.search(text, start, closed) is None:
        return True
    held = blocks.holding(start)
    if not held:
        return True  # A comment of a paragraph, which its own `-->` ends.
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
