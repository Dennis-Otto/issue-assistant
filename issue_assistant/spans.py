"""The parts of a text outside spans that the reading of its tags takes out: the
text that a span leaves, the pieces between spans, and what goes of pieces once they
are joined, in time linear in the length of the text.
"""

from __future__ import annotations

from .markup import HtmlRows


def dated(
    text: str, spans: list[tuple[int, int]], rows: HtmlRows
) -> tuple[str, list[tuple[int, int]]]:
    """The text with a space in place of the `<` of each `relative-time` whose
    content a span takes out, and in place of the first character of what a void
    element holds inside `<svg>` or `<math>`, and the spans without them: the page
    draws a date, a line break, a rule or an image there, so the words on both sides
    stay apart, as `Value` and `Error` around one stay two words for the search. The
    text keeps its length, so a position in it is one in the text as it is written
    for every other reading. Of a `video` and an `rp`, which draw no words in their
    place, nothing stays, as before."""
    places = [
        start
        for start, end in spans
        if start in rows.hidden
        and end > start
        and (start in rows.spaced or text[start + 2] in "Ee")
    ]
    if not places:
        return text, spans
    pieces, position = [], 0
    for place in places:
        pieces += [text[position:place], " "]
        position = place + 1
    pieces.append(text[position:])
    starts = set(places)
    return "".join(pieces), [(start + (start in starts), end) for start, end in spans]


def between(
    spans: list[tuple[int, int]], start: int, stop: int
) -> list[tuple[int, int]]:
    """The parts of a text from `start` to `stop` outside the spans, which follow
    each other and don't overlap, that `without` joins."""
    pieces, position = [], start
    for begin, end in spans:
        if begin >= stop:
            break
        if end > position:
            pieces.append((position, max(begin, position)))
            position = end
    pieces.append((position, stop))
    return [(first, last) for first, last in pieces if last > first]


def subtract(
    pieces: list[tuple[int, int]], removed: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """The pieces of a text without what goes of them once they are joined: spans of
    the joined pieces, in order and apart."""
    kept: list[tuple[int, int]] = []
    offset, index = 0, 0
    for first, last in pieces:
        position, top = offset, offset + last - first
        while index < len(removed) and removed[index][0] < top:
            begin, end = removed[index]
            if begin > position:
                kept.append((first + position - offset, first + begin - offset))
            position = max(position, min(end, top))
            if end > top:
                break
            index += 1
        if position < top:
            kept.append((first + position - offset, last))
        offset = top
    return kept


def without(text: str, spans: list[tuple[int, int]], start: int, stop: int) -> str:
    """The part of a text from `start` to `stop`, without the spans, which follow
    each other and don't overlap."""
    pieces, position = [], start
    for begin, end in spans:
        if begin >= stop:
            break
        if end > position:
            pieces.append(text[position : max(begin, position)])
            position = end
    pieces.append(text[position:stop])
    return "".join(pieces)
