"""The boxes and blocks of a page as GitHub shows it, which the box of the opt-out
reads on the reading `rendered` (shown_box of decisions.py).

`record_page` walks the tree that the converter walks, once, so that a rendering costs one
parse: it records, in the order of the page, each box of a task list with its state and
its words, and each block that may name the field of the opt-out with its own words.
It reads the whole page, also past the length at which the converter cuts its
Markdown.

- A box is an `<input type="checkbox">` that starts a list item, directly or as the
  first content of the item's first paragraph, in any list. GitHub drops an `<input>`
  written in a text, so every box of a page is GitHub's own. It is ticked when the
  input carries `checked`.
- The words of a box are what its item shows: its text, the text of a link without
  its address, the description of a picture and the source of math, with the words of
  the nested items that have no box of their own. A nested item with a box is a box
  of its own. The mark of a footnote, a back link and what the page hides give no
  words.
- A block is a heading, a paragraph, a summary, a cell, a term or a definition outside
  the item of a box, with its own words: those of the blocks and lists inside it are
  their own.
- Inside an element that the converter doesn't enter, because it doesn't know it or
  because it lies below DEEPEST open elements, each box counts as `unread`, whatever
  its place and words: the decision can't tell what the page shows there, so it takes
  the safe side. Its words still count, as the page shows them: as words of the box
  or block around it, or else as a block of their own.
- A box is told by its type and `checked` alone, whatever other attributes GitHub
  gives its input.

Each node of the tree is read once, and each text goes to one record, so the time
grows with the length of the page.
"""

from __future__ import annotations

from typing import NamedTuple

from .converter import DEEPEST, Converted, markdown_of
from .github_html import (
    CHIP,
    HIDDEN_TAGS,
    INLINE_TAGS,
    HtmlElement,
    tree_of,
    unknown_part,
)

BOX = "box"
BLOCK = "block"
# The blocks that may name the field of the opt-out.
NAMING_BLOCKS = frozenset(
    {"h1", "h2", "h3", "h4", "h5", "h6", "p", "summary", "th", "td", "dt", "dd"}
)
# What a block holds that gives no own words of it.
NOT_OWN = NAMING_BLOCKS | {"ul", "ol", "li", "blockquote", "pre", "table", "details"}
# The elements whose words stand apart from those around them on the page.
JOINED = INLINE_TAGS | {"math-renderer"}


class ShownBlock(NamedTuple):
    """A box or a block of the page: its kind (BOX or BLOCK), its tag, whether a box
    is ticked (None for a block), its words, and whether it lies inside an element
    that the converter doesn't enter."""

    kind: str
    tag: str
    ticked: bool | None
    words: str
    unread: bool = False


ShownPage = tuple[ShownBlock, ...]


def is_box(element: HtmlElement) -> bool:
    return (
        element.tag == "input"
        and element.attributes.get("type", "").lower() == "checkbox"
    )


def first_box(item: HtmlElement, inside: bool = False) -> HtmlElement | None:
    """The box that starts the list item: its first content, or, unless `inside`, the
    first content of its first paragraph; only blanks may stand before it."""
    for child in item.children:
        if isinstance(child, str):
            if child.strip():
                return None
            continue
        if is_box(child):
            return child
        if child.tag == "p" and not inside:
            return first_box(child, inside=True)
        return None
    return None


def footnote_mark(element: HtmlElement) -> bool:
    """A `sup` with GitHub's link to a footnote: a small number, no part of a word."""
    return element.tag == "sup" and any(
        isinstance(child, HtmlElement) and "data-footnote-ref" in child.attributes
        for child in element.children
    )


def no_words(element: HtmlElement) -> bool:
    """What the converter reads as no text of the page, and the page shows as none:
    the mark of a footnote, a back link, what only a screen reader reads, a chip of
    a color and the title of an alert, which GitHub writes."""
    classes = element.classes()
    return (
        footnote_mark(element)
        or "data-footnote-backref" in element.attributes
        or "data-footnote-backref" in classes
        or "sr-only" in classes
        or (element.tag == "span" and classes == CHIP)
        or "markdown-alert-title" in classes
    )


def not_entered(element: HtmlElement, depth: int) -> bool:
    """Whether the converter leaves the element out without reading what it holds:
    an element that it doesn't know, a drawing, content in math, and content below
    DEEPEST open elements."""
    return (
        depth > DEEPEST
        or unknown_part(element) is not None
        or "js-render-needs-enrichment" in element.classes()
        or (
            element.tag == "math-renderer"
            and any(isinstance(child, HtmlElement) for child in element.children)
        )
    )


def unread_boxes(element: HtmlElement) -> list[ShownBlock]:
    """Each box inside an element that the converter doesn't enter, each node read
    once."""
    found = []
    elements = [element]
    while elements:
        node = elements.pop()
        if is_box(node):
            found.append(
                ShownBlock(BOX, "input", "checked" in node.attributes, "", True)
            )
        elements.extend(
            child for child in reversed(node.children) if isinstance(child, HtmlElement)
        )
    return found


def shown_words(element: HtmlElement) -> list[str]:
    """The words that the page shows of an element that the converter doesn't enter,
    read as record_page reads them elsewhere, each node once."""
    found: list[str] = []
    pending: list[HtmlElement | str] = [element]
    while pending:
        node = pending.pop()
        if isinstance(node, str):
            found.append(node)
        elif node.ended and node.tag in HIDDEN_TAGS or no_words(node):
            continue
        elif node.tag == "img":
            found.append(f" {node.attributes.get('alt', '')} ")
        else:
            gap = "" if node.tag in JOINED else " "
            pending.append(gap)
            pending.extend(reversed(node.children))
            pending.append(gap)
    return found


class Walked:
    """An element that the walk is in: the index of its next child, whether it chose
    the words that its text goes to, and whether it is the item of a box."""

    __slots__ = ("node", "index", "chosen", "item")

    def __init__(self, node: HtmlElement, chosen: bool = False, item: bool = False):
        self.node = node
        self.index = 0
        self.chosen = chosen
        self.item = item


# A box or a block whose words the walk still writes.
Record = tuple[str, str, bool | None, list[str]]


def record_page(root: HtmlElement) -> ShownPage:
    """The boxes and blocks of the page of the tree, in its order."""
    records: list[Record | ShownBlock] = []
    # The words that the text goes to: those of the innermost box or block, or None
    # for text that is no own text of a block.
    owners: list[list[str] | None] = [None]
    boxes = 0
    stack = [Walked(root)]
    while stack:
        frame = stack[-1]
        node, words = frame.node, owners[-1]
        if frame.index == len(node.children):
            stack.pop()
            if frame.chosen:
                owners.pop()
            boxes -= frame.item
            if node.tag not in JOINED and owners[-1] is not None:
                owners[-1].append(" ")
            continue
        child = node.children[frame.index]
        frame.index += 1
        if isinstance(child, str):
            if words is not None:
                words.append(child)
            continue
        tag = child.tag
        if child.ended and tag in HIDDEN_TAGS or no_words(child):
            continue
        if is_box(child):
            # A box is decided by its type and `checked` alone (first_box), whatever
            # its other attributes say, and it holds nothing that goes unread.
            if words is not None:
                words.append(" ")
            continue
        if not_entered(child, len(stack)):
            # The page shows its words: they count where they stand, or as a block
            # of their own, so that a ticked box of the option or the name of the
            # field stays one there.
            shown = shown_words(child)
            if words is not None:
                words += shown
            else:
                records.append((BLOCK, tag, None, shown))
            records += unread_boxes(child)
            continue
        if tag == "img":
            if words is not None:
                words.append(f" {child.attributes.get('alt', '')} ")
            continue
        if tag not in JOINED and words is not None:
            words.append(" ")
        own: list[str] = []
        if tag == "li" and (box := first_box(child)) is not None:
            records.append((BOX, tag, "checked" in box.attributes, own))
            owners.append(own)
            boxes += 1
            stack.append(Walked(child, chosen=True, item=True))
        elif not boxes and tag in NAMING_BLOCKS:
            records.append((BLOCK, tag, None, own))
            owners.append(own)
            stack.append(Walked(child, chosen=True))
        elif not boxes and tag in NOT_OWN and words is not None:
            owners.append(None)
            stack.append(Walked(child, chosen=True))
        else:
            stack.append(Walked(child))
    return tuple(
        record
        if isinstance(record, ShownBlock)
        else ShownBlock(
            record[0], record[1], record[2], " ".join("".join(record[3]).split())
        )
        for record in records
    )


def converted_page(
    html: str, source: str, notes: bool = True
) -> tuple[Converted, ShownPage]:
    """The converter's reading of GitHub's HTML of a text (markdown_of) and its page
    (record_page), from one parse of the HTML."""
    root = tree_of(html or "")
    return markdown_of(root, source, notes), record_page(root)
