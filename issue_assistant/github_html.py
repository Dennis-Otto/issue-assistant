"""The HTML that GitHub writes of a text, as a tree, and the closed list of what the
converter knows of it.

`tree_of` parses GitHub's HTML, and `unknown_part` says what of an element isn't on the
list: its tag, an attribute, a class or a value. The converter (converter.py) gives no
text of an element that isn't on it, nor of anything inside it.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from html.parser import HTMLParser

# The elements that hold no content, and those that hold blocks.
VOID_TAGS = frozenset({"br", "hr", "img", "input", "source", "wbr"})
HEADINGS = {f"h{level}": level for level in range(1, 7)}
BLOCK_ELEMENTS = frozenset(
    {
        "p",
        "ul",
        "ol",
        "li",
        "blockquote",
        "pre",
        "div",
        "hr",
        "table",
        "details",
        "summary",
        "markdown-accessiblity-table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "th",
        "td",
        "section",
        "dl",
        "dt",
        "dd",
        *HEADINGS,
    }
)
# The inline elements and their marks; the others of INLINE_TAGS give their text.
MARKS = {
    "strong": "**",
    "b": "**",
    "em": "_",
    "i": "_",
    "del": "~~",
    "s": "~~",
    "strike": "~~",
    "q": '"',
}
INLINE_TAGS = frozenset(
    {
        *MARKS,
        "sub",
        "sup",
        "tt",
        "kbd",
        "ins",
        "mark",
        "var",
        "samp",
        "span",
        "ruby",
        "rt",
        "picture",
        "themed-picture",
        "g-emoji",
        "a",
        "code",
    }
)

# A rule for the value of an attribute: any value, a set of values or a test.
ANY_VALUE = None
Rule = frozenset[str] | Callable[[str], bool] | None
ALERTS = ("note", "tip", "important", "warning", "caution")
CHIP = frozenset({"ml-1", "d-inline-block", "border", "circle", "color-border-subtle"})
CHIP_STYLE = re.compile(
    r"background-color: #[0-9a-fA-F]{3,8}; height: 8px; width: 8px;"
)
PICTURE_STYLE = re.compile(
    r"max-width: 100%;(?: height: auto; max-height: [0-9]+px;)?"
    r"(?:; aspect-ratio: [0-9]+ / [0-9]+; background-color: var\(--bgColor-muted\);"
    r" border-radius: 6px)?"
)
REFERENCE_CLASSES = frozenset(
    {"issue-link", "js-issue-link", "user-mention", "commit-link", "notranslate"}
)
REFERENCES = frozenset({"issue-link", "js-issue-link", "user-mention", "commit-link"})
# The word before a reference that closes its issue, such as `Fixes`, which GitHub
# underlines in a pull request and in an issue.
KEYWORD_CLASSES = frozenset({"issue-keyword", "tooltipped", "tooltipped-se"})
# The parts of a comment that its author sent by mail, whose rows and blank rows the
# page keeps as they are: the text, a part of an earlier mail and the signature.
MAIL_CLASSES = frozenset(
    {"email-fragment", "email-quoted-reply", "email-signature-reply"}
)
# The earlier mails below an answer by mail, which the page shows only after a click,
# and the toggle that shows them.
HIDDEN_MAIL = frozenset({"email-hidden-reply", "email-hidden-toggle"})
CODE_CLASSES = frozenset(
    {
        "highlight",
        "notranslate",
        "position-relative",
        "overflow-auto",
        "snippet-clipboard-content",
        "markdown-alert",
        *(f"markdown-alert-{kind}" for kind in ALERTS),
    }
)
HIGHLIGHT = re.compile(r"highlight-(?:source|text)-([\w.+-]+)")
NUMBER = re.compile(r"-?[0-9]{1,9}")
# A decimal reference to a character: html.parser reads its digits with int(),
# which refuses more than 4,300 of them. Past 7 digits, without the zeros before
# them, it stands for no character, which HTML shows as U+FFFD.
DECIMAL_REFERENCE = re.compile(r"&#(0*+)([0-9]*+)")
# A `<` before another is text, which html.parser hands on by itself, one `<` at a
# time; as a reference it comes in one piece with the text around it. Not inside
# an element whose text html.parser reads raw, nor after where one may start.
LESS_THAN_RUN = re.compile(r"<(?=<)")
RAW_TEXT_START = re.compile(
    r"<(?i:script|style|xmp|iframe|noembed|noframes|noscript|textarea|title|plaintext)"
)


def classes(allowed: frozenset[str], pattern: re.Pattern[str] | None = None) -> Rule:
    """The rule of a class attribute: each of its classes allowed or matched."""
    return lambda value: all(
        one in allowed or (pattern is not None and pattern.fullmatch(one) is not None)
        for one in value.split()
    )


def matches(pattern: re.Pattern[str]) -> Rule:
    return lambda value: pattern.fullmatch(value) is not None


def prefixed(value: str) -> bool:
    """An id or a name that GitHub's sanitizer wrote, with its prefix."""
    return value.startswith("user-content-")


def rel(value: str) -> bool:
    return set(value.split()) <= {"noopener", "noreferrer", "nofollow"}


def whole_number(value: str | None, default: int = 1) -> int:
    """The number of an attribute such as `start` or `colspan`; the default for a
    value that is none, as the page takes it."""
    return int(value) if value and NUMBER.fullmatch(value) else default


# The attributes that GitHub's sanitizer keeps on every element of a text written as
# HTML, such as the `valign` of a cell, the `width` of a picture and the `clear` of a
# `<br>` (`gh api markdown`, 2026-12-22). They place or size an element, or say
# nothing on the page, and none hides what the element shows.
KEPT = dict.fromkeys(
    (
        "abbr",
        "align",
        "axis",
        "cellpadding",
        "cellspacing",
        "char",
        "charoff",
        "checked",
        "clear",
        "colspan",
        "color",
        "compact",
        "datetime",
        "disabled",
        "frame",
        "headers",
        "height",
        "hspace",
        "itemprop",
        "label",
        "noshade",
        "nowrap",
        "open",
        "rowspan",
        "rules",
        "scope",
        "size",
        "span",
        "start",
        "summary",
        "tabindex",
        "type",
        "valign",
        "value",
        "width",
    ),
    ANY_VALUE,
)
# Allowed on every element of the list, and never read, but the `lang` of a `pre`, the
# numbers of a list and the spans of a cell.
GLOBAL: dict[str, Rule] = {
    **KEPT,
    "dir": frozenset({"auto", "ltr", "rtl"}),
    "id": prefixed,
    "name": prefixed,
    "title": ANY_VALUE,
    "lang": ANY_VALUE,
}
# The attributes of GitHub's references and footnote links, never read.
LINK_DATA = dict.fromkeys(
    (
        "data-hovercard-type",
        "data-hovercard-url",
        "data-error-text",
        "data-id",
        "data-permission-text",
        "data-url",
        "data-octo-click",
        "data-octo-dimensions",
        "data-footnote-ref",
        "data-footnote-backref",
        "aria-describedby",
        "aria-label",
    ),
    ANY_VALUE,
)
PLAIN = (
    "strong",
    "b",
    "em",
    "i",
    "s",
    "strike",
    "sub",
    "sup",
    "tt",
    "kbd",
    "mark",
    "var",
    "samp",
    "br",
    "hr",
    "summary",
    "thead",
    "tbody",
    "tfoot",
    "tr",
    "markdown-accessiblity-table",
    "ruby",
    "rt",
    "dl",
    "dt",
    "dd",
    "picture",
    "th",
    "td",
    "details",
)
# For each tag of the list, the attributes that it may carry besides GLOBAL.
LISTED_ATTRIBUTES: dict[str, dict[str, Rule]] = {
    **{tag: {} for tag in PLAIN},
    "p": {"class": frozenset({"markdown-alert-title"})},
    **{tag: {} for tag in HEADINGS},
    "h2": {
        "class": frozenset({"sr-only"}),
        "id": lambda value: value == "footnote-label" or prefixed(value),
    },
    "ul": {"class": frozenset({"contains-task-list"})},
    "ol": {"class": frozenset({"contains-task-list"})},
    "li": {"class": frozenset({"task-list-item"})},
    "input": {
        "type": frozenset({"checkbox"}),
        "id": frozenset({""}),
        "class": frozenset({"task-list-item-checkbox"}),
        "aria-label": frozenset({"Completed task", "Incomplete task"}),
    },
    "blockquote": {"cite": ANY_VALUE},
    "q": {"cite": ANY_VALUE},
    "del": {"cite": ANY_VALUE},
    "ins": {"cite": ANY_VALUE},
    "div": {
        "class": classes(CODE_CLASSES | MAIL_CLASSES, HIGHLIGHT),
        "data-snippet-clipboard-copy-content": ANY_VALUE,
    },
    "section": {"class": frozenset({"footnotes"}), "data-footnotes": frozenset({""})},
    # The first word of an info string and the words after it: `fence` keeps only
    # a word of CODE_LANGUAGES, so any value of them is known, and the code stays.
    "pre": {
        "class": frozenset({"notranslate"}),
        "lang": ANY_VALUE,
        "data-meta": ANY_VALUE,
    },
    "code": {"class": frozenset({"notranslate"})},
    "span": {
        "class": lambda value: (
            set(value.split()) in ({"sr-only"}, CHIP)
            or set(value.split()) <= KEYWORD_CLASSES
            or all(one.startswith("pl-") for one in value.split())
        ),
        "aria-label": ANY_VALUE,
        "style": matches(CHIP_STYLE),
    },
    "table": {"role": frozenset({"table"})},
    "a": {
        "href": ANY_VALUE,
        "rel": rel,
        "target": frozenset({"_blank"}),
        "class": classes(REFERENCE_CLASSES | {"data-footnote-backref"}),
        **LINK_DATA,
    },
    "img": {
        "src": ANY_VALUE,
        "alt": ANY_VALUE,
        "data-canonical-src": ANY_VALUE,
        "data-animated-image": ANY_VALUE,
        "class": frozenset({"js-gh-image-fallback", "emoji"}),
        "style": matches(PICTURE_STYLE),
    },
    "g-emoji": {
        "class": frozenset({"g-emoji"}),
        "alias": ANY_VALUE,
        "fallback-src": ANY_VALUE,
    },
    "themed-picture": {"data-catalyst-inline": frozenset({"true"})},
    "source": dict.fromkeys(("media", "srcset", "data-canonical-src"), ANY_VALUE),
    "math-renderer": {
        "class": frozenset({"js-inline-math", "js-display-math"}),
        "style": frozenset({"display: inline-block", "display: block"}),
        "data-run-id": ANY_VALUE,
    },
}
# The elements whose content the page never shows.
HIDDEN_TAGS = frozenset({"rp", "relative-time", "video"})


class HtmlElement:
    """An element of GitHub's HTML: its tag, attributes and content, and whether its
    end came. A comment, a declaration, an instruction and an end tag that closes
    nothing are elements of a tag of their own that never ends."""

    __slots__ = ("tag", "attributes", "children", "ended")

    def __init__(self, tag: str, attributes: dict[str, str], ended: bool = False):
        self.tag = tag
        self.attributes = attributes
        self.children: list[HtmlElement | str] = []
        self.ended = ended

    def classes(self) -> set[str]:
        return set(self.attributes.get("class", "").split())


class TreeBuilder(HTMLParser):
    """The tree of GitHub's HTML, built with a stack of open elements."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = HtmlElement("", {}, ended=True)
        self.open = [self.root]
        self.names: Counter[str] = Counter()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes: dict[str, str] = {}
        for name, value in attrs:
            attributes.setdefault(name, value or "")
        element = HtmlElement(tag, attributes, ended=tag in VOID_TAGS)
        self.open[-1].children.append(element)
        if tag not in VOID_TAGS:
            self.open.append(element)
            self.names[tag] += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # `<div/>` opens a div in HTML: only a void element ends in its tag.
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if not self.names[tag]:
            self.open[-1].children.append(HtmlElement(f"</{tag}>", {}))
            return
        while True:
            element = self.open.pop()
            self.names[element.tag] -= 1
            if element.tag == tag:
                element.ended = True
                return

    def handle_data(self, data: str) -> None:
        self.open[-1].children.append(data.replace("\x00", "\ufffd"))

    def handle_comment(self, data: str) -> None:
        self.open[-1].children.append(HtmlElement("<!-- -->", {}))

    def handle_decl(self, decl: str) -> None:
        self.open[-1].children.append(HtmlElement("<!>", {}))

    def handle_pi(self, data: str) -> None:
        self.open[-1].children.append(HtmlElement("<?>", {}))

    def unknown_decl(self, data: str) -> None:
        self.handle_decl(data)

    def close(self) -> None:
        # A tag, a comment or other markup that the text leaves unfinished is no
        # text: html.parser would hand some of it on as text, in a way that differs
        # between the releases of Python, and a browser shows none of it.
        if self.rawdata.startswith("<"):
            self.rawdata = ""
            self.open[-1].children.append(HtmlElement("<markup without end>", {}))
        super().close()


def short_reference(found: re.Match[str]) -> str:
    """A decimal reference to the same character in at most 7 digits."""
    zeros, digits = found[1], found[2]
    if len(digits) > 7:
        return "&#65533"
    return "&#" + (digits or zeros[:1])


def tree_of(html: str) -> HtmlElement:
    builder = TreeBuilder()
    if "&#" in html:
        html = DECIMAL_REFERENCE.sub(short_reference, html)
    if "<<" in html:
        raw = RAW_TEXT_START.search(html)
        end = raw.start() if raw else len(html)
        html = LESS_THAN_RUN.sub("&lt;", html[:end]) + html[end:]
    builder.feed(html)
    builder.close()
    # html.parser hands on a run of text in pieces, such as each `<` of `<<<` by
    # itself; a browser makes one text node of them, and so does the tree, so that
    # the walk reads each run once.
    elements = [builder.root]
    while elements:
        element = elements.pop()
        children: list[HtmlElement | str] = []
        texts: list[str] = []
        for child in element.children:
            if isinstance(child, str):
                texts.append(child)
                continue
            if texts:
                children.append("".join(texts))
                texts = []
            children.append(child)
            elements.append(child)
        if texts:
            children.append("".join(texts))
        element.children = children
    return builder.root


def unknown_part(element: HtmlElement) -> str | None:
    """What the converter doesn't know of the element, by name, or None when it
    knows its tag and each of its attributes, classes and values."""
    tag = element.tag
    if not element.ended:
        return f"element without end <{tag}>" if tag[:1].isalpha() else tag
    allowed = LISTED_ATTRIBUTES.get(tag)
    if allowed is None:
        return f"tag <{tag}>"
    for name, value in element.attributes.items():
        if name in allowed:
            rule = allowed[name]
        elif name in GLOBAL:
            rule = GLOBAL[name]
        else:
            return f"attribute {tag}[{name}]"
        if rule is None:
            continue
        if not (value in rule if isinstance(rule, frozenset) else rule(value)):
            return f"value {tag}[{name}={value[:40]!r}]"
    return None


def hidden_by_github(element: HtmlElement) -> str | None:
    """The name of what GitHub adds to a text and shows only after a click or on
    hover, the earlier mails below an answer by mail (HIDDEN_MAIL) and the tip of a
    label; None for any other element. GitHub's sanitizer keeps no class that a text
    writes, so no text can pass for one."""
    if element.tag == "tool-tip":
        return element.tag
    return next(iter(sorted(element.classes() & HIDDEN_MAIL)), None)


def descendant(
    element: HtmlElement, wanted: Callable[[HtmlElement], bool]
) -> HtmlElement | None:
    """The first element inside the element, in the order of the page, that is
    `wanted`; each is read once."""
    elements = [element]
    while elements:
        node = elements.pop()
        if node is not element and wanted(node):
            return node
        elements += [
            child for child in reversed(node.children) if isinstance(child, HtmlElement)
        ]
    return None
