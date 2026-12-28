"""What GitHub would make of a comment, judged by rules of its own.

The property tests and the fuzzers judge the assistant's comments with this oracle,
so it shares no code with the assistant: only the type of its settings. A CommonMark
parser decides what is code, HTML, a link or text. On top of it, the oracle follows
what GitHub adds to CommonMark, as GitHub's own renderer showed it
(`gh api markdown -f mode=gfm`, 2026-10-13); tests/test_oracle.py holds the
examples:

- **Tables.** A line of hyphens with a colon or a pipe, such as `:-:` or `--|--`,
  makes the line above it the header of a table, also in a quote or a list item.
  Each row is split at every `|` that no backslash escapes, also inside backticks,
  and each cell is read alone, so that a pipe can cut code in two.
- **Autolinks.** An address that starts with http:// or https://, in any case and
  after anything but a letter, or with www. in lower case at the start, after a
  space or one of `* _ ~ (`, runs over the source to the next space or `<`: past
  brackets, entities, backslashes and into the code that follows. Then GitHub
  leaves out of its end the characters `? ! . , : * _ ~ ' "`, a `)` without its
  `(`, and a `;` with the entity that it ends. An e-mail address in the text is a
  link too.
- **Where a link leads** is where a browser goes: a user or a password before the
  host hides it, and `.` and `..` segments, also percent-encoded, climb out of a
  path. A backslash or a backtick in a link is a problem in itself.
- **Mentions and references:** `@name`, `@org/team`, `#1`, `GH-1`, `owner/repo#1`,
  and commits of other repositories or forks, `owner/repo@sha` and `user@sha`.
- **Link reference definitions,** where markdown-it reads more of them than
  CommonMark (2026-11-20): none runs over the line under a heading, and in a
  destination, a backslash before a space, a tab or a line feed escapes nothing.
- **HTML blocks.** GitHub's parser takes the block tags of CommonMark 0.29, where a
  `<source>` starts a block and a `<search>` stands in a paragraph; markdown-it takes
  those of 0.31, where it is the other way round (2026-12-22).
- **Tags and comments of HTML.** For GitHub's parser, a `--->` ends no comment, and any
  space of ASCII separates the parts of a tag, also a vertical tab or a form feed, but
  no other one (`gh api markdown -f mode=gfm`, 2026-12-28); markdown-it-py 4.3 and 4.4
  each read some of it otherwise.
- **Depth.** GitHub builds the HTML only so deep: text inside more than 255
  elements shows as nothing, and neither does anything after it (2026-11-21). The
  parser nests as deep as the text, and the browser reads the elements by the rules
  of HTML's parser (Tree).
- **The tree.** GitHub parses the HTML of a text, sanitizes it and writes the tree
  out, every element closed, and parses that once more (github_tree, 2026-11-29).
  github_html hands that tree to the converter, and browser_text reads its text,
  by one set of rules.

Where GitHub's rules depend on what exists, or on details that a cleaning should not
rely on, the oracle errs on the safe side: it counts a mention or a reference after
any character but a letter or a digit, and any address that GitHub might link, also
in the text of a link. A paragraph that might hold a table it reads both as a table
and as it is, since GitHub makes no table of it when the header has other cells than
the delimiter row or a quote holds that row, and it counts what either finds.
"""

import html
import importlib
import re
import string
import unicodedata
from collections import Counter
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from types import FunctionType, SimpleNamespace
from typing import Any
from urllib.parse import unquote

import markdown_it.helpers
from markdown_it import MarkdownIt, rules_block
from markdown_it.common import html_re
from markdown_it.common.html_blocks import block_names
from markdown_it.rules_block import StateBlock
from markdown_it.token import Token

from issue_assistant import Config


class Parser(MarkdownIt):
    """CommonMark that keeps what was written: the destination of each link as
    GitHub passes it on, with its escapes and entities read but nothing encoded,
    and the escapes and entities of the text as tokens of their own. Where
    markdown-it reads a link reference definition that GitHub shows as text, it
    reads it as GitHub does."""

    def __init__(self, config: str) -> None:
        super().__init__(config)
        # CommonMark's preset nests 20 levels, GitHub more than 255.
        self.options["maxNesting"] = 1_000
        # Its own helpers, so that the module of markdown-it stays as it is for
        # every other parser.
        self.helpers = SimpleNamespace(
            **{**vars(markdown_it.helpers), "parseLinkDestination": destination}
        )
        self.block.ruler.at("reference", reference)
        self.block.ruler.at(
            "html_block", html_block, {"alt": ["paragraph", "reference", "blockquote"]}
        )
        self.inline.ruler.at("html_inline", html_inline)

    def parse(self, src: str, env: Any = None) -> list[Token]:
        # markdown-it-py 4.3.0 raises an IndexError in StateBlock.getLines for a
        # text such as `>- <!A\n>` that ends without a line feed. A final line feed
        # changes nothing in CommonMark.
        return super().parse(src if src.endswith("\n") else src + "\n", env)

    def normalizeLink(self, url: str) -> str:
        # markdown-it would percent-encode a backslash, which a browser reads as a
        # slash, and GitHub keeps it as it is.
        return url

    def validateLink(self, url: str) -> bool:
        # A link that markdown-it refuses, such as javascript:, is still a link
        # that a comment shouldn't hold.
        return True


# A backslash that escapes nothing in a destination, since a space ends it.
LITERAL_BACKSLASH = re.compile(r"\\[ \t\n]")


def destination(string: str, pos: int, maximum: int) -> Any:
    """The destination of a link that starts at `pos`, as markdown-it reads it, but
    with a backslash before a space, a tab or a line feed as a backslash, not as an
    escape: only punctuation can be escaped, and a destination without `<>` ends at
    a space or a control character. GitHub shows `[0]:\\<tab>0` and
    `[a](\\<tab>0)` as text, and markdown-it would read the tab as escaped."""
    if not string.startswith("<", pos):
        literal = LITERAL_BACKSLASH.search(string, pos, maximum)
        if literal:
            maximum = literal.start() + 1
    return markdown_it.helpers.parseLinkDestination(string, pos, maximum)


# A row of `=` or `-` that may underline a setext heading.
SETEXT_UNDERLINE = re.compile(r"(?:=+|-+)[ \t]*")


def reference(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    """markdown-it's rule for a link reference definition, which reads it only up to
    the first blank row or row that underlines a setext heading. markdown-it reads
    a destination or a title over such a row, but in CommonMark the row first ends
    the paragraph and makes a heading of it, so GitHub shows `[0]:\\n=` and
    `[0]: /u "a\\n=\\nb"` as headings. A lazy row, without the marks of its quote or
    less indented than its list item, underlines nothing, and GitHub reads on over
    it, as markdown-it does."""
    last = start + 1
    while last < end and not state.isEmpty(last):
        indent = state.sCount[last] - state.blkIndent
        row = state.src[state.bMarks[last] + state.tShift[last] : state.eMarks[last]]
        if 0 <= indent < 4 and SETEXT_UNDERLINE.fullmatch(row):
            break
        last += 1
    limit = state.lineMax
    state.lineMax = min(limit, last)
    try:
        return rules_block.reference(state, start, min(end, last), silent)
    finally:
        state.lineMax = limit


# A space in a pattern of markdown-it for a tag of HTML: in 4.3 one of Unicode, in 4.4
# one of ASCII without the vertical tab and the form feed.
SPACE_IN_A_TAG = re.compile(r"\[ \\t\\n\\r\]|\\s(?!\\S)")


def as_github_reads(pattern: re.Pattern[str]) -> re.Pattern[str]:
    """A pattern of markdown-it for tags of HTML, with the end of a comment and the
    spaces in a tag as GitHub's parser takes them."""
    text = pattern.pattern.replace(
        html_re.comment, r"<!---?>|<!--(?:[^-]|-[^-]|--[^>])*-->"
    )
    text = SPACE_IN_A_TAG.sub(lambda _: r"[ \t\n\v\f\r]", text)
    return re.compile(text, pattern.flags)


# markdown-it's rule for HTML in a paragraph with that pattern, on a copy of its
# variables, as that for an HTML block below.
html_inline_module = importlib.import_module("markdown_it.rules_inline.html_inline")
html_inline: Any = FunctionType(
    html_inline_module.html_inline.__code__,
    {
        **vars(html_inline_module),
        "HTML_TAG_RE": as_github_reads(html_inline_module.HTML_TAG_RE),
    },
)

# The names of the tags that start an HTML block for GitHub.
BLOCK_TAGS = "|".join(sorted({*block_names, "source"} - {"search"}))
# The module of the rule, whose name in its package is that of the function.
html_block_module = importlib.import_module("markdown_it.rules_block.html_block")
# markdown-it's rule for an HTML block with those names, on a copy of its variables, so
# that every other parser keeps its own.
html_block: Any = FunctionType(
    html_block_module.html_block.__code__,
    {
        **vars(html_block_module),
        "HTML_SEQUENCES": [
            (
                as_github_reads(
                    re.compile(
                        opening.pattern.replace("|".join(block_names), BLOCK_TAGS),
                        opening.flags,
                    )
                ),
                *rest,
            )
            for opening, *rest in html_block_module.HTML_SEQUENCES
        ],
    },
)


PARSER = Parser("commonmark").disable("text_join")
# A start or an end tag of code, of HTML in a paragraph.
CODE_TAG = re.compile(r"<(/?)(?:code|pre)(?=[\s/>])", re.IGNORECASE)


def described(
    self: Any, tokens: list[Token], index: int, options: Any, env: Any
) -> str:
    """A Markdown image as the text of its description, which the page shows where
    the picture fails, and the engine reads as shown: `![a [b](u "t")](p.png)` as
    `a b`. Its title shows only on hover, as that of a link. Inside a `<code>` or a
    `<pre>` of the paragraph, it is nothing: code has no description, and the page
    shows the picture there."""
    depth = 0
    for token in tokens[:index]:
        found = CODE_TAG.match(token.content) if token.type == "html_inline" else None
        if found:
            depth = max(depth - 1, 0) if found[1] else depth + 1
    if depth:
        return ""
    text = self.renderInlineAsText(tokens[index].children or [], options, env)
    return html.escape(text)


# The parser of browser_text, with GitHub's tables, whose cells a browser reads as
# cells, so that a `</table>` in one closes the table; and the same with the
# description of each Markdown image as text.
BROWSING = Parser("commonmark").disable("text_join").enable("table")
DESCRIBING = Parser("commonmark").disable("text_join").enable("table")
DESCRIBING.add_render_rule("image", described)
# One way to read a paragraph: its parts, each read on its own.
Reading = list[list[Token]]

# The delimiter row of a table: cells of hyphens, each perhaps with a colon at its
# ends, between pipes.
MARKER = r"[ \t]*:?-+:?[ \t]*"
DELIMITER_ROW = re.compile(rf"[ \t]*\|?{MARKER}(?:\|{MARKER})*\|?[ \t]*")
# What ends an autolink in the source: an ASCII space or a <.
ENDS_ADDRESS = frozenset(" \t\n\r\x0b\x0c<")
# What GitHub leaves out at the end of an autolink, and the entity that a ; ends.
TRIMMED = frozenset("?!.,:*_~'\"")
ENTITY_END = re.compile(r"&[A-Za-z]+;\Z")
SCHEME = re.compile(r"https?://", re.IGNORECASE)
WWW = re.compile(r"www\.")
WWW_AFTER = frozenset(" \t\n\r\x0b\x0c*_~(")
# What GitHub links in the text besides addresses. The oracle counts each wherever
# it starts, or after anything but a letter or a digit.
EMAIL = re.compile(r"[A-Za-z0-9.+_-]+@[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+")
COMMIT = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?@[0-9a-f]{7}", re.IGNORECASE)
CROSS_REFERENCE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+")
REFERENCE = re.compile(r"(?<![A-Za-z0-9])(?:#|GH-)([0-9]+)", re.IGNORECASE)
MENTION = re.compile(r"(?<![A-Za-z0-9])@[A-Za-z0-9][A-Za-z0-9-]*(?:/[A-Za-z0-9_-]+)?")


@dataclass(frozen=True)
class Piece:
    """A part of a paragraph: what was written, and what GitHub shows of it as text,
    or the destination of a link."""

    source: str
    shown: str = ""
    # text, label (the text of a link), code, link, html, image, or other, such as
    # the marks of emphasis.
    kind: str = "other"


def problems(
    markdown: str, numbers: Collection[int | str], config: Config
) -> list[str]:
    """What in the Markdown would mention, reference, link elsewhere or show HTML.

    `numbers` are the issues that it may reference: those of the repository by their
    number, and those of other repositories, as owner/name#123, that it may link to.
    `config` names the repository and the sites that it may link to.
    """
    found: list[str] = []
    for readings in inline_parts(markdown, found):
        found += either(
            [
                problem
                for children in reading
                for problem in judged(children, set(numbers), config)
            ]
            for reading in readings
        )
    if "\0" in markdown or "\r" in markdown:
        found.append("a NUL or carriage return")
    return found + drawn_or_math(markdown)


# The languages of fenced code that GitHub draws as a diagram, a map or a 3D model;
# fenced code whose language is `math`, and no other word, is math: `mathx`,
# `math,x` and `Math` are code (`gh api markdown` with a repository as context,
# 2026-11-21). The language is the first word of the info string, up to a space or a
# tab, with its entities and escapes read.
DRAWN = ("mermaid", "geojson", "topojson", "stl")
INFO_BLANKS = re.compile(r"[ \t]+")


def drawn_or_math(markdown: str) -> list[str]:
    """The fenced code that GitHub would draw or read as math, or whose info string
    holds words after its language, which GitHub shows nowhere; and each pair of
    dollar signs on a line of shown text that GitHub might read as math: one before
    no blank, and a later one after no blank. GitHub reads fewer pairs as math; a
    code span counts as text that is no blank, since `$` and code may form math. An
    address that GitHub links holds no math."""
    found = []
    for token in PARSER.parse(markdown):
        if token.type == "fence":
            words = INFO_BLANKS.split(token.info.strip(" \t"))
            if words[0] in DRAWN or words[0] == "math":
                found.append(f"fenced code that GitHub draws: {token.info!r}")
            if len(words) > 1:
                found.append(f"words that GitHub hides after a fence: {token.info!r}")
        elif token.type == "inline":
            shown, index = "".join(math_text(c) for c in token.children or []), 0
            while index < len(shown):
                end = autolink(shown, index)
                if end is None:
                    index += 1
                    continue
                shown = shown[:index] + "u" * (end - index) + shown[end:]
                index = end
            for line in shown.split("\n"):
                opened = False
                for index, character in enumerate(line):
                    if character != "$":
                        continue
                    if opened and line[index - 1] not in " \t":
                        found.append(f"math in {line!r}")
                        break
                    after = line[index + 1 : index + 2]
                    opened = opened or after not in ("", " ", "\t")
    return found


def math_text(token: Token) -> str:
    """What a part of a paragraph adds to the text in which GitHub looks for math:
    the text that it shows, a mark for code, an image or HTML, a line break."""
    if token.type in {"text", "text_special"}:
        return token.content
    if token.type in {"softbreak", "hardbreak"}:
        return "\n"
    if token.type in {"code_inline", "image", "html_inline"}:
        return "c"
    return ""


def headings(markdown: str) -> list[str]:
    """The text of each heading in the Markdown, with `#` or underlined with `=` or
    `-`, also in a quote or a list item. The engine's text holds none: only the
    assistant writes the headings of its comments."""
    tokens = PARSER.parse(markdown)
    return [
        tokens[index + 1].content
        for index, token in enumerate(tokens)
        if token.type == "heading_open"
    ]


def inline_parts(markdown: str, found: list[str]) -> Iterator[list[Reading]]:
    """The ways in which GitHub might read each heading and paragraph. The HTML
    blocks go to `found`."""
    env: dict[str, Any] = {}
    tokens = PARSER.parse(markdown, env)
    for index, token in enumerate(tokens):
        if token.type == "html_block":
            found.append(f"HTML {token.content.strip()!r}")
        elif token.type == "inline" and tokens[index - 1].type == "paragraph_open":
            yield readings(token, env)
        elif token.type == "inline":
            yield [[token.children or []]]


def readings(paragraph: Token, env: dict[str, Any]) -> list[Reading]:
    """A paragraph as it is, and, when it might hold a table, first as its lines
    before the table and each cell of the table."""
    whole = [paragraph.children or []]
    lines = paragraph.content.split("\n")
    for row in range(1, len(lines)):
        delimiter = lines[row]
        if DELIMITER_ROW.fullmatch(delimiter) and (
            "|" in delimiter or ":" in delimiter
        ):
            table = [inline("\n".join(lines[: row - 1]), env)] if row > 1 else []
            table += [
                inline(cell, env)
                for line in [lines[row - 1], *lines[row + 1 :]]
                for cell in cells(line)
            ]
            return [table, whole]
    return [whole]


def either(found: Iterable[list[str]]) -> list[str]:
    """What the readings of a paragraph find, in their order: each problem as often
    as the reading that finds it most often."""
    union: list[str] = []
    for reading in found:
        more = Counter(reading) - Counter(union)
        for problem in reading:
            if more[problem]:
                more[problem] -= 1
                union.append(problem)
    return union


def cells(row: str) -> list[str]:
    """The cells of a row of a table: split at each `|` that no backslash escapes,
    also inside code, each with `\\|` as a `|`."""
    found, cell, index = [], "", 0
    while index < len(row):
        pair = row[index : index + 2]
        if pair[0] == "\\" and pair[1:] in set(string.punctuation):
            cell += pair
            index += 2
            continue
        if pair[0] == "|":
            found.append(cell)
            cell = ""
        else:
            cell += pair[0]
        index += 1
    found.append(cell)
    return [cell.strip().replace("\\|", "|") for cell in found]


def inline(text: str, env: dict[str, Any]) -> list[Token]:
    return PARSER.parseInline(text, env)[0].children or []


def pieces(children: list[Token]) -> Iterator[Piece]:
    """The parts of a paragraph, each with what was written for it. GitHub links,
    references and mentions nothing in the text of a link, so that text is a label,
    not text."""
    href = ""
    inside = 0
    for token in children:
        if token.type == "text":
            yield Piece(token.content, token.content, "label" if inside else "text")
        elif token.type == "text_special":
            # An escape or an entity: GitHub shows one character for it.
            yield Piece(token.markup, token.content, "label" if inside else "text")
        elif token.type in {"softbreak", "hardbreak"}:
            # GitHub would link the backslash of a hard break as part of an address
            # before it; a backslash that the cleaning leaves is always escaped.
            yield Piece("\n", "\n", "text")
        elif token.type == "code_inline":
            yield Piece(token.markup + token.content + token.markup, kind="code")
        elif token.type == "html_inline":
            yield Piece(token.content, kind="html")
        elif token.type == "image":
            yield Piece(f"![{token.content}]({token.attrGet('src')})", kind="image")
        elif token.type == "link_open":
            href = str(token.attrGet("href"))
            inside += 1
            yield Piece("<" if token.markup == "autolink" else "[", href, "link")
        elif token.type == "link_close":
            inside -= 1
            yield Piece(">" if token.markup == "autolink" else f"]({href})")
        else:
            # The marks of emphasis.
            yield Piece(token.markup)


def judged(children: list[Token], numbers: set[int | str], config: Config) -> list[str]:
    """What a paragraph would mention, reference, link elsewhere or show."""
    found = []
    # The issues of other repositories that the comment may reference and link.
    checked = {str(item).casefold() for item in numbers if isinstance(item, str)}
    elsewhere = {
        f"https://github.com/{repository}/issues/{number}"
        for repository, _, number in (item.rpartition("#") for item in checked)
    }
    parts = list(pieces(children))
    starts, source = [], ""
    for part in parts:
        starts.append(len(source))
        source += part.source
        if part.kind == "link" and not (
            allowed(part.shown, config) or part.shown.casefold() in elsewhere
        ):
            found.append(f"link to {part.shown}")
        elif part.kind == "html":
            found.append(f"HTML {part.source!r}")
        elif part.kind == "image":
            found.append(f"image {part.source}")
    in_text = [False] * len(source)
    for part, start in zip(parts, starts, strict=True):
        if part.kind == "text":
            in_text[start : start + len(part.source)] = [True] * len(part.source)
    # Addresses first, as GitHub links them while it reads the paragraph; the rest
    # is linked in the text that they leave.
    taken = [False] * len(source)
    index = 0
    while index < len(source):
        end = autolink(source, index) if in_text[index] else None
        if end is None:
            index += 1
            continue
        address = source[index:end]
        url = address if SCHEME.match(address) else f"https://{address}"
        if not allowed(url, config):
            found.append(f"link to {address}")
        taken[index:end] = [True] * (end - index)
        index = end
    for node in text_nodes(parts, starts, taken):
        found += [f"e-mail link to {m[0]}" for m in EMAIL.finditer(node)]
        found += [f"reference {m[0]}" for m in COMMIT.finditer(node)]
        found += [
            f"reference {m[0]}"
            for m in CROSS_REFERENCE.finditer(node)
            if m[0].casefold() not in checked
        ]
        found += [
            f"reference {m[0]}"
            for m in REFERENCE.finditer(node)
            if int(m[1]) not in numbers
        ]
        found += [f"mention {m[0]}" for m in MENTION.finditer(node)]
    return found


def autolink(source: str, start: int) -> int | None:
    """The end of the address that GitHub links from `start` on, if it links one."""
    if scheme := SCHEME.match(source, start):
        before = source[start - 1] if start else " "
        # Letters before it make another scheme, such as xhttp://, and the host
        # must start with a character that can start a name.
        if (before.isascii() and before.isalpha()) or not starts_host(
            source[scheme.end() : scheme.end() + 1]
        ):
            return None
    elif not WWW.match(source, start) or (start and source[start - 1] not in WWW_AFTER):
        return None
    end = start
    while end < len(source) and source[end] not in ENDS_ADDRESS:
        end += 1
    while end > start:
        last = source[end - 1]
        if last in TRIMMED:
            end -= 1
        elif last == ";":
            entity = ENTITY_END.search(source, start, end)
            end = entity.start() if entity else end - 1
        elif last == ")" and source.count(")", start, end) > source.count(
            "(", start, end
        ):
            end -= 1
        else:
            break
    return end if end > start else None


def starts_host(character: str) -> bool:
    """Whether a host can start with the character: one that is no space and no
    punctuation."""
    return bool(character) and not (
        character.isspace()
        or character in string.punctuation
        or unicodedata.category(character).startswith("P")
    )


def text_nodes(parts: list[Piece], starts: list[int], taken: list[bool]) -> list[str]:
    """The text that GitHub shows, in runs between code, links, HTML and the marks of
    emphasis, with a space for each character of an address that it links."""
    nodes, node = [], ""
    for part, start in zip(parts, starts, strict=True):
        if part.kind != "text":
            nodes.append(node)
            node = ""
        elif part.source == part.shown:
            node += "".join(
                " " if taken[start + index] else character
                for index, character in enumerate(part.shown)
            )
        else:
            node += " " if taken[start] else part.shown
    return [*nodes, node]


def allowed(url: str, config: Config) -> bool:
    """Whether a browser that follows the link lands where a comment may lead: at a
    file, a folder or a release of the repository on GitHub, or on an allowed site.

    By the rules for URLs that browsers follow: any number of slashes may follow
    the scheme, a user or a password stands before the host and a port after it,
    and the path's `.` and `..` segments are resolved, percent-encoded ones too.
    """
    if "\\" in url or "`" in url:
        return False
    url = re.sub(r"[\t\n\r]", "", url).strip(" " + "".join(map(chr, range(32))))
    https = re.match(r"https:/*", url, re.IGNORECASE)
    if not https:
        return False
    rest = url[https.end() :]
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    if "@" in authority or ":" in authority:
        return False
    host = unquote(authority).lower()
    path = re.split(r"[?#]", rest[len(authority) :], maxsplit=1)[0]
    segments = resolved(unquote(path))
    if host == "github.com":
        return (
            [segment.lower() for segment in segments[:2]]
            == config.repository.lower().split("/")
            and len(segments) > 3
            and (
                segments[2] == "releases"
                or (segments[2] in {"blob", "tree"} and own_ref(segments[3:], config))
            )
        )
    return host in {name.lower() for name in config.hosts}


def own_ref(segments: list[str], config: Config) -> bool:
    """Whether the segments after /blob/ or /tree/ start with a ref of the
    repository: HEAD, which GitHub reads as the default branch, or a branch, a tag
    or a commit of its history, as `config.refs` names them. A link with any other
    ref leaves the repository's own files, whatever its address."""
    return any(
        segments[: len(ref.split("/"))] == ref.split("/")
        for ref in {"HEAD", *config.refs}
    )


def resolved(path: str) -> list[str]:
    """The segments of a path after its `.` and `..` are resolved, as a browser
    resolves them."""
    segments: list[str] = []
    names = path.removeprefix("/").split("/")
    for index, name in enumerate(names):
        if name == "..":
            if segments:
                segments.pop()
        elif name != ".":
            segments.append(name)
            continue
        if index == len(names) - 1:
            segments.append("")
    return segments


def hides_the_rest(markdown: str) -> bool:
    """Whether GitHub shows nothing of the rest of a text from an HTML block on: the
    block holds a `<!--` that no `-->` follows, and GitHub hands the block on as
    HTML, in which the comment runs to the end of the text, also past the end of the
    quote or the list item that holds the block (`gh api markdown -f mode=gfm`,
    2026-11-20)."""
    markdown = markdown.replace("\r\n", "\n").replace("\r", "\n")
    rows = markdown.split("\n")
    starts = [0]
    for row in rows:
        starts.append(starts[-1] + len(row) + 1)
    for token in PARSER.parse(markdown):
        if token.type == "html_block" and token.map:
            first, last = token.map
            comment = markdown.rfind("<!--", starts[first], starts[last])
            if comment >= 0 and "-->" not in markdown[comment:]:
                return True
    return False


def code_text(markdown: str) -> str:
    """What a CommonMark parser reads of a text as code, in code spans, fenced code
    and indented code, each part on a row of its own: the only places where GitHub
    shows a character reference as it is written, but after a backslash, in an
    entity such as `&amp;` and where Markdown takes no reference, such as one without
    its `;` (`gh api markdown -f mode=gfm`, 2026-11-22)."""
    parts: list[str] = []

    def read(tokens: list[Token]) -> None:
        for token in tokens:
            if token.type in ("code_inline", "fence", "code_block"):
                parts.append(token.content)
            read(token.children or [])

    read(PARSER.parse(markdown))
    return "\n".join(parts)


# The tags that GitHub's filter of tags shows as text, wherever they stand.
FILTERED_TAG = re.compile(
    r"<(/?(?:iframe|noembed|noframes|plaintext|script|style|textarea|title|xmp)"
    r"(?=[\t\n\v\f\r >]|/>))",
    re.IGNORECASE,
)
SPACES = "\t\n\f "


def browser_text(markdown: str, descriptions: bool = False) -> str:
    """What a browser shows of a text that GitHub rendered: the HTML that a CommonMark
    parser makes of it, after GitHub's filter of tags, read by the rules of HTML for
    tags and comments, which show nothing of what they hold (`gh api markdown -f
    mode=gfm`, 2026-11-20). A tag runs over rows to its `>`, past a `>` in a quoted
    value, and to the end of the text when none comes: one that its HTML block ends
    without it takes the start tag of the next block, which CommonMark writes right
    after it, as GitHub's own parser takes it (2026-11-23). The text is read in the
    tree that github_html writes (github_tree), and the page shows nothing of what
    a `video`, an `rp` or a `relative-time` holds there (Tree). A table shows no
    cell of a row beyond the cells of its header. With `descriptions`, the
    description of a Markdown image counts as shown, as the page shows it where the
    picture fails; the `alt` of an `<img>` of HTML never does. No title of a link or
    an image shows: the page shows it only on hover."""
    parser = DESCRIBING if descriptions else BROWSING
    source = FILTERED_TAG.sub(r"&lt;\1", parser.render(without_extra_cells(markdown)))
    return html.unescape("".join(github_tree(source).shown))


# How deep GitHub nests: it drops the text inside more than DEEPEST elements, and
# all after it (`gh api markdown -f mode=gfm`, 2026-11-21). The elements that HTML
# never opens, those that keep an end tag from closing what holds them, those past
# which no end tag of another element closes one, and those that close an open `p`:
# also `<button>`, at which GitHub's parser closes it as at `<dd>` and `<dt>`
# (2026-11-23).
DEEPEST = 255
VOID_ELEMENTS = frozenset(
    [
        "area",
        "base",
        "basefont",
        "bgsound",
        "br",
        "col",
        "embed",
        "hr",
        "image",
        "img",
        "input",
        "keygen",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    ]
)
SCOPES = frozenset(
    [
        "applet",
        "caption",
        "html",
        "marquee",
        "object",
        "table",
        "td",
        "th",
        "template",
        "button",
        "ol",
        "ul",
        "select",
        "foreignobject",
        "desc",
        "title",
        "mi",
        "mo",
        "mn",
        "ms",
        "mtext",
        "annotation-xml",
    ]
)
SPECIAL_ELEMENTS = frozenset(
    [
        "address",
        "applet",
        "area",
        "article",
        "aside",
        "base",
        "basefont",
        "bgsound",
        "blockquote",
        "body",
        "br",
        "button",
        "caption",
        "center",
        "col",
        "colgroup",
        "dd",
        "details",
        "dir",
        "div",
        "dl",
        "dt",
        "embed",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "frame",
        "frameset",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "head",
        "header",
        "hgroup",
        "hr",
        "html",
        "iframe",
        "img",
        "input",
        "keygen",
        "li",
        "link",
        "listing",
        "main",
        "marquee",
        "menu",
        "meta",
        "nav",
        "noembed",
        "noframes",
        "noscript",
        "object",
        "ol",
        "p",
        "param",
        "plaintext",
        "pre",
        "script",
        "search",
        "section",
        "select",
        "source",
        "style",
        "summary",
        "table",
        "tbody",
        "td",
        "template",
        "textarea",
        "tfoot",
        "th",
        "thead",
        "title",
        "tr",
        "track",
        "ul",
        "wbr",
        "xmp",
    ]
)
CLOSES_P = frozenset(
    [
        "address",
        "article",
        "aside",
        "blockquote",
        "center",
        "details",
        "dialog",
        "dir",
        "div",
        "dl",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "header",
        "hgroup",
        "main",
        "menu",
        "nav",
        "ol",
        "p",
        "search",
        "section",
        "summary",
        "ul",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "pre",
        "listing",
        "form",
        "table",
        "hr",
        "li",
        "dd",
        "dt",
        "button",
        "xmp",
    ]
)
TABLE_PARTS = ("table", "tbody", "thead", "tfoot", "tr")
# The elements past which an end tag of a table doesn't close it: a `</table>` in a
# cell closes the cell and the table (`gh api markdown`, 2026-11-23).
TABLE_SCOPES = frozenset(["html", "table", "template"])
# SVG and MathML, the elements inside them that hold HTML again, and the start tags
# that close them, by the rules of HTML's parser for foreign content, but for those
# that GitHub's parser nests inside them: `<br>`, `<embed>`, `<hr>`, `<img>` and
# `<meta>`, which it makes no void element there either, and `<b>`, `<blockquote>`,
# `<center>`, `<code>`, `<div>`, `<em>`, `<h1>`, `<h2>`, `<i>`, `<li>`, `<p>`,
# `<pre>`, `<span>`, `<strong>`, `<table>` and `<ul>`, after which a `<br>` still
# holds what follows it (`gh api markdown`, 2026-11-22 and 23). The other names are
# not asked about yet.
FOREIGN_ROOTS = frozenset(["math", "svg"])
INTEGRATION_POINTS = frozenset(
    [
        "annotation-xml",
        "desc",
        "foreignobject",
        "mi",
        "mn",
        "mo",
        "ms",
        "mtext",
        "title",
    ]
)
BREAKING_OUT = frozenset(
    [
        "big",
        "body",
        "dd",
        "dl",
        "dt",
        "h3",
        "h4",
        "h5",
        "h6",
        "head",
        "listing",
        "menu",
        "nobr",
        "ol",
        "ruby",
        "s",
        "small",
        "strike",
        "sub",
        "sup",
        "tt",
        "u",
        "var",
    ]
)
NAME = re.compile(r"</?([A-Za-z][^\t\n\f\r />]*)")


# The void elements whose tags GitHub's sanitizer keeps: inside SVG or MathML, its
# HTML holds none of what they hold, while it drops the others with their tags and
# keeps what they hold (`gh api markdown`, 2026-11-22).
KEPT_VOID = frozenset(["br", "hr", "img", "source"])

# The elements whose content GitHub keeps and the page doesn't show: a browser hides
# the brackets of ruby and the content for a browser without video, and GitHub's
# script draws a date in place of a `relative-time` of its own, in lower case, whose
# first `datetime` parses, which one with a digit stands for here, unless one around
# it shows its words (2026-11-21 and 22).
HIDDEN_ELEMENTS = frozenset(["rp", "video"])
DATETIME = re.compile(
    r"[\t\n\f\r ]datetime[\t\n\f\r ]*=[\t\n\f\r ]*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]*))",
    re.IGNORECASE,
)
# The tags of ruby that close an open `rp`.
RUBY_PARTS = frozenset(["rb", "rp", "rt", "rtc"])


def dated(tag: str) -> bool:
    """Whether the start tag of a `relative-time` holds a date that GitHub's script
    draws in place of its content."""
    if not tag.startswith("<relative-time"):
        return False
    found = DATETIME.search(tag)
    return found is not None and any(
        character.isdigit() for character in "".join(found.groups(""))
    )


# The formatting elements of HTML. An end that HTML's parser only implies, such as
# that of a `<p>` at a `<div>`, leaves them in its list, and it opens them again
# before the next text or start tag of a phrase, such as a `<video>`, at most three
# of one tag, until their own end tag closes them (2026-11-29). An element of MARKERS
# starts a list of its own, and at a start tag of NOT_REOPENING nothing opens again.
FORMATTING = frozenset(
    [
        "a",
        "b",
        "big",
        "code",
        "em",
        "font",
        "i",
        "nobr",
        "s",
        "small",
        "strike",
        "strong",
        "tt",
        "u",
    ]
)
MARKERS = frozenset(["applet", "caption", "marquee", "object", "td", "template", "th"])
NOT_REOPENING = (CLOSES_P - {"button", "xmp"}).union(
    RUBY_PARTS,
    TABLE_PARTS,
    ["caption", "col", "colgroup", "param", "source", "td", "th", "track"],
)


@dataclass(eq=False)
class Node:
    """An open element of a Tree: its name, its start tag as the HTML writes it, or
    nothing where its tags are left out, whether the page hides what it holds,
    whether GitHub's sanitizer drops what it holds, and whether it starts a list of
    formatting elements of its own."""

    name: str
    tag: str
    hidden: bool = False
    holds_nothing: bool = False
    marker: bool = False


class Tree:
    """The tree that HTML's parser builds of HTML, as GitHub builds it, written out
    again: names in lower case, without comments, declarations, CDATA and
    instructions, and with an end tag for every element that the parser closes, also
    where it only implies the end, and at the end of the HTML.

    An end tag closes the innermost element of its name and those inside it, unless
    an element of SCOPES is inside it, or, for an element that isn't special, one of
    SPECIAL_ELEMENTS, and for a `</table>` only one of TABLE_SCOPES; that of a
    formatting element stays out past a special element as well. HTML moves such an
    element out of the formatting element and out of a `video` between them, and
    the page shows it (`gh api markdown`, 2026-11-29): the tree keeps it where it
    is, which hides more than the page, never less. Nor does it move what a table
    holds outside its cells out of the table, which hides nothing. A `<td>` or
    `<th>` in a table opens the `<tbody>` and the `<tr>`
    around it, and a `<tr>` the `<tbody>`; a block, a `<hr>` and a `<li>` close an
    open `<p>`, a `<li>` an open one, and a tag of ruby or a `</ruby>` an `rp` in a
    `ruby`. Inside SVG or MathML (foreign), no element is void, but one that closes
    itself, an end tag closes the innermost element of its name, of SVG or of HTML,
    past every other, and a tag of BREAKING_OUT closes them and is read as HTML.
    GitHub's sanitizer drops the tags of `<svg>`, of `<math>` and of the elements in
    them that hold HTML again (INTEGRATION_POINTS), and those of the void elements
    inside them but KEPT_VOID, whose tags it keeps without what they hold.
    Past DEEPEST open elements, the element stays, but empty, and nothing after it.
    The text that it writes outside a `video`, an `rp` or a dated `relative-time` is
    what the page shows (dated)."""

    def __init__(self, source: str, lower: bool, tables: bool = False) -> None:
        self.stack: list[Node] = []
        # The list of formatting elements, with None for the mark of an element of
        # MARKERS.
        self.formatting: list[Node | None] = []
        self.written: list[str] = []
        self.shown: list[str] = []
        # Whether each table is written in GitHub's `markdown-accessiblity-table`.
        self.tables = tables
        position = 0
        while (start := source.find("<", position)) >= 0:
            self.text(source[position:start])
            position = markup_end(source, start)
            if position == start:
                self.text("&lt;")
                position += 1
                continue
            found = NAME.match(source, start)
            if found is None or source[position - 1] != ">":
                # Other markup shows nothing, nor does a tag without its `>`, which
                # runs to the end of the HTML.
                continue
            name = found[1].lower()
            if source[start + 1] == "/":
                self.end(name)
                continue
            raw = source[start:position]
            tag = "<" + name + raw[len(found[0]) :] if lower else raw
            self.start(name, raw, tag)
            if len(self.stack) > DEEPEST:
                break
        else:
            self.text(source[position:])
        self.pop(0)

    def names(self) -> list[str]:
        return [node.name for node in self.stack]

    def foreign(self) -> bool:
        """Whether the innermost open element is one of SVG or MathML, below which
        no element holds HTML again."""
        for node in reversed(self.stack):
            if node.name in FOREIGN_ROOTS:
                return True
            if node.name in INTEGRATION_POINTS:
                return False
        return False

    def dropping(self) -> bool:
        return any(node.holds_nothing for node in self.stack)

    def text(self, text: str) -> None:
        if not text or self.dropping():
            return
        if not self.foreign():
            self.reopen()
        self.written.append(text)
        if not any(node.hidden for node in self.stack):
            self.shown.append(text)

    def start(self, name: str, raw: str, tag: str) -> None:
        """A start tag, as written and as the tree writes it."""
        if name in RUBY_PARTS:
            self.ruby()
        closes_itself = tag.endswith("/>")
        if self.foreign() and name not in BREAKING_OUT:
            void = name in VOID_ELEMENTS
            left_out = (
                name in FOREIGN_ROOTS
                or name in INTEGRATION_POINTS
                or (void and name not in KEPT_VOID)
            )
            node = Node(
                name,
                "" if left_out or self.dropping() else tag,
                holds_nothing=name in KEPT_VOID,
            )
            if not closes_itself:
                self.written.append(node.tag)
                self.stack.append(node)
            elif node.tag and not void:
                # An element that closes itself there is empty.
                self.written.append(f"{node.tag[:-2]}></{name}>")
            else:
                self.written.append(node.tag)
            return
        if self.foreign():
            self.pop(max(i for i, n in enumerate(self.names()) if n in FOREIGN_ROOTS))
        if not (closes_itself and name in FOREIGN_ROOTS):
            self.open(name, raw, "" if name in FOREIGN_ROOTS else tag)

    def open(self, name: str, raw: str, tag: str) -> None:
        if name == "a" and self.active("a") is not None:
            self.adopt("a")
        if name in CLOSES_P and "p" in self.names():
            self.close("p")
        if name == "li" and "li" in self.names():
            self.close("li")
        if name in TABLE_PARTS[1:] or name in ("td", "th"):
            table = [part for part in self.names() if part in TABLE_PARTS]
            if "table" not in table:
                # Outside a table, HTML opens none, as after a tag whose block ends
                # without its `>`, which takes the `<table>` (2026-11-23).
                return
            if table[-1] == "table" and name in ("tr", "td", "th"):
                self.push(Node("tbody", "<tbody>"))
            if name in ("td", "th") and table[-1] != "tr":
                self.push(Node("tr", "<tr>"))
        if name not in NOT_REOPENING:
            self.reopen()
        hidden = name in HIDDEN_ELEMENTS or (
            name == "relative-time"
            and "relative-time" not in self.names()
            and dated(raw)
        )
        node = Node(name, tag, hidden=hidden)
        if name in VOID_ELEMENTS:
            self.written.append("" if self.dropping() else tag)
            return
        if name == "table" and self.tables and not self.dropping():
            self.written.append("<markdown-accessiblity-table>")
            node.tag = '<table role="table"' + tag[len("<table") :]
        self.push(node)
        if name in FORMATTING:
            same = [
                entry
                for entry in self.listed()
                if entry.name == name
                and entry.tag[len(name) + 1 :] == tag[len(name) + 1 :]
            ]
            if len(same) > 2:
                self.formatting.remove(same[0])
            self.formatting.append(node)
        elif name in MARKERS:
            node.marker = True
            self.formatting.append(None)

    def push(self, node: Node) -> None:
        if self.dropping():
            node.tag = ""
        self.written.append(node.tag)
        self.stack.append(node)

    def end(self, name: str) -> None:
        if name == "ruby":
            self.ruby()
        names = self.names()
        if FOREIGN_ROOTS.intersection(names):
            if name in names:
                self.pop(len(names) - 1 - names[::-1].index(name))
        elif name in FORMATTING and self.active(name) is not None:
            self.adopt(name)
        else:
            self.close(name)

    def ruby(self) -> None:
        names = self.names()
        if "rp" in names and "ruby" in names:
            self.pop(len(names) - 1 - names[::-1].index("rp"))

    def close(self, name: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            held = self.stack[index].name
            if held == name:
                self.pop(index)
                return
            if name == "table":
                if held in TABLE_SCOPES:
                    return
            elif held in SCOPES or (
                name not in SPECIAL_ELEMENTS and held in SPECIAL_ELEMENTS
            ):
                return

    def pop(self, index: int) -> None:
        """Closes the open elements from the one at an index on."""
        for node in reversed(self.stack[index:]):
            if node.tag and node.name not in VOID_ELEMENTS:
                self.written.append(f"</{node.name}>")
                if node.name == "table" and self.tables:
                    self.written.append("</markdown-accessiblity-table>")
            while node.marker and self.formatting.pop() is not None:
                pass
        del self.stack[index:]

    def listed(self) -> list[Node]:
        """The formatting elements after the last mark."""
        listed: list[Node] = []
        for entry in reversed(self.formatting):
            if entry is None:
                break
            listed.insert(0, entry)
        return listed

    def active(self, name: str) -> Node | None:
        return next((e for e in reversed(self.listed()) if e.name == name), None)

    def adopt(self, name: str) -> None:
        """The end tag of a formatting element that the list holds."""
        entry = self.active(name)
        assert entry is not None
        if entry not in self.stack:
            self.formatting.remove(entry)
            return
        index = self.stack.index(entry)
        if not any(
            node.name in SPECIAL_ELEMENTS or node.name in SCOPES
            for node in self.stack[index + 1 :]
        ):
            self.pop(index)
            self.formatting.remove(entry)

    def reopen(self) -> None:
        """Opens again the formatting elements that an implied end closed."""
        listed = self.listed()
        closed = len(listed)
        while closed and listed[closed - 1] not in self.stack:
            closed -= 1
        start = len(self.formatting) - len(listed)
        for at in range(closed, len(listed)):
            node = Node(listed[at].name, listed[at].tag)
            self.push(node)
            self.formatting[start + at] = node


def github_tree(source: str, tables: bool = False) -> Tree:
    """The tree of the HTML that GitHub writes of the HTML of a text: GitHub writes
    out the tree that its parser built and its sanitizer left, and parses that once
    more, where a block that an `<svg>` held in a `<p>` closes the `<p>` (`gh api
    markdown`, 2026-11-29)."""
    first = "".join(Tree(source, lower=False).written)
    return Tree(first, lower=True, tables=tables)


# The marks of quotes before a line, and what ends a table on GitHub after them: a
# blank line, a heading, a list item, a quote, a fence, a rule, an HTML block that
# can interrupt a paragraph (`gh api markdown -f mode=gfm`, 2026-11-21), and code
# indented by four columns (indented).
QUOTE_MARKS = re.compile(r"(?:[ \t]*>)*")
# The label of a footnote at the start of the text of its first row.
FOOTNOTE_LABEL = re.compile(r"[ \t]*\[\^[^\]\r\n]+\]:[ \t]*")
ENDS_TABLE = re.compile(
    r"[ \t]*$| {0,3}(?:#{1,6}(?:[ \t]|$)|(?:[-+*]|[0-9]+[.)])(?:[ \t]|$)|>|```|~~~"
    r"|(?:[*_-][ \t]*){3,}$|<(?:!--|\?|!|/?(?:div|p|pre|details|table)\b))",
    re.IGNORECASE,
)


def indented(line: str) -> int:
    """How many columns the blanks after the quote marks of a line take, as
    CommonMark counts them: a tab up to the next multiple of four from the column
    where it stands, without the one column after a `>` that belongs to it. A tab
    right after `>` is 2 columns in, as GitHub reads it."""
    marks = QUOTE_MARKS.match(line)
    assert marks is not None
    rest = line[marks.end() :]
    blanks = rest[: len(rest) - len(rest.lstrip(" \t"))]
    start = len(line[: marks.end()].expandtabs(4))
    columns = len((line[: marks.end()] + blanks).expandtabs(4)) - start
    return max(columns - 1, 0) if marks[0] else columns


def without_extra_cells(markdown: str) -> str:
    """The Markdown without the cells of each row of a table beyond the cells of its
    header, which GitHub drops: a paragraph whose line has as many cells as the
    delimiter row below it is a table up to a line that ends it, or one in other
    quotes. Each line is split at every `|` that comes right after no backslash."""
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for token in PARSER.parse("\n".join(lines)):
        if token.type != "paragraph_open" or not token.map:
            continue
        first, last = token.map
        for row in range(first + 1, last):
            depth, delimiter = quoted(lines[row])
            if not (
                DELIMITER_ROW.fullmatch(delimiter)
                and ("|" in delimiter or ":" in delimiter)
            ):
                continue
            # A delimiter row in fewer quotes than its header goes on the paragraph
            # of the quote: GitHub makes no table of it. Nor does one indented by
            # four columns, unless it is one of a footnote whose label stands on
            # the row of the header, which then needs that many, and whose rows are
            # code from eight: the cells of the header start after the label
            # (`gh api markdown`, 2026-11-23).
            above, header = quoted(lines[row - 1])
            label = FOOTNOTE_LABEL.match(header)
            if (indented(lines[row]) >= 4) != (label is not None):
                break
            header = header if label is None else header[label.end() :]
            code = 4 if label is None else 8
            count = len(pipes(header)) + 1
            if above != depth or count != len(pipes(delimiter)) + 1:
                break
            for body in range(row + 1, last):
                inner, rest = quoted(lines[body])
                if (
                    inner != depth
                    or ENDS_TABLE.match(rest)
                    or indented(lines[body]) >= code
                ):
                    break
                split = pipes(rest)
                if len(split) >= count:
                    cut = len(lines[body]) - len(rest) + split[count - 1]
                    lines[body] = lines[body][:cut]
            break
    return "\n".join(lines)


def quoted(line: str) -> tuple[int, str]:
    """The depth of the quotes of a line, and the rest of it."""
    marks = QUOTE_MARKS.match(line)
    assert marks is not None
    return marks[0].count(">"), line[marks.end() :]


def pipes(row: str) -> list[int]:
    """Where the pipes are that split the cells of a row: each but one right after a
    backslash, and one at the start or the end."""
    stripped = row.strip(" \t")
    offset = len(row) - len(row.lstrip(" \t"))
    found = [
        index + offset
        for index, character in enumerate(stripped)
        if character == "|" and (index == 0 or stripped[index - 1] != "\\")
    ]
    if found and found[0] == offset:
        found = found[1:]
    if found and found[-1] == offset + len(stripped) - 1:
        found = found[:-1]
    return found


def markup_end(source: str, start: int) -> int:
    """Where HTML's tokenizer ends the markup that starts at a `<`, or the `<` itself
    where it starts none: a comment, a declaration, an instruction, or a tag."""
    if source.startswith("<!--", start):
        for empty in ("<!-->", "<!--->"):
            if source.startswith(empty, start):
                return start + len(empty)
        ends = [
            found + len(end)
            for end in ("-->", "--!>")
            if (found := source.find(end, start + 4)) >= 0
        ]
        return min(ends, default=len(source))
    following = source[start + 1 : start + 2]
    if following == "/":
        second = source[start + 2 : start + 3]
        if second.isascii() and second.isalpha():
            return tag_end(source, start + 2)
        if not second:
            return start
        if second == ">":
            return start + 3
    if following in ("!", "?", "/"):
        closed = source.find(">", start + 2)
        return closed + 1 if closed >= 0 else len(source)
    if following.isascii() and following.isalpha():
        return tag_end(source, start + 1)
    return start


def tag_end(source: str, position: int) -> int:
    """Where a tag ends whose name starts at a position, by the states of HTML's
    tokenizer: after its `>`, or at the end of the text, which drops the tag."""
    state = "name"
    for index in range(position, len(source)):
        character = source[index]
        if state in ('"', "'"):
            state = "quoted" if character == state else state
        elif character == ">":
            return index + 1
        elif state == "value":
            if character not in SPACES:
                state = character if character in "\"'" else "unquoted"
        elif state == "unquoted":
            state = "before" if character in SPACES else state
        elif character in SPACES:
            state = "after" if state in ("attribute", "after") else "before"
        elif character == "/":
            state = "before"
        elif character == "=" and state in ("attribute", "after"):
            state = "value"
        elif state != "name":
            state = "attribute"
    return len(source)


# The parser of github_html: CommonMark with GitHub's tables.
GITHUB = Parser("commonmark").disable("text_join").enable("table")
# An open tag of HTML as CommonMark reads it, and each attribute in it.
OPEN_TAG = re.compile(
    r"<[A-Za-z][A-Za-z0-9-]*(?:\s+[A-Za-z_:][A-Za-z0-9_.:-]*"
    r"(?:\s*=\s*(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)*\s*/?>"
)
ATTRIBUTE = re.compile(
    r"(\s+)([A-Za-z_:][A-Za-z0-9_.:-]*)(\s*=\s*(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\"))?"
)
# What GitHub's sanitizer takes from a tag that a text wrote, and what of it it
# keeps for footnotes (probe p4 of #520).
DROPPED = re.compile(r"class|style|hidden|aria-[\w-]*|data-[\w-]*", re.IGNORECASE)
FOOTNOTE_ATTRIBUTES = {"data-footnotes", "data-footnote-ref", "data-footnote-backref"}
FOOTNOTE_CLASSES = {"footnotes", "data-footnote-backref"}
TASK = re.compile(r"<li>(<p>)?\[([ xX])\] ")
# markdown-it aligns a cell with a style, GitHub with `align`.
ALIGNED = re.compile(r' style="text-align:(left|right|center)"')


def sanitized(tag: str) -> str:
    """A tag of the text's HTML without what GitHub's sanitizer drops."""

    def attribute(found: re.Match[str]) -> str:
        name = found[2].lower()
        if not DROPPED.fullmatch(name) or name in FOOTNOTE_ATTRIBUTES:
            return found[0]
        value = (found[3] or "").split("=", 1)[-1].strip().strip("\"'")
        if name == "class" and value in FOOTNOTE_CLASSES:
            return found[0]
        return ""

    return OPEN_TAG.sub(lambda tag: ATTRIBUTE.sub(attribute, tag[0]), tag)


def github_fence(
    self: Any, tokens: list[Token], index: int, options: Any, env: Any
) -> str:
    token = tokens[index]
    language = token.info.split()[0] if token.info.split() else ""
    lang = f' lang="{html.escape(language)}"' if language else ""
    return (
        f'<pre{lang} class="notranslate"><code class="notranslate">'
        f"{html.escape(token.content)}</code></pre>\n"
    )


def github_code(
    self: Any, tokens: list[Token], index: int, options: Any, env: Any
) -> str:
    return f'<code class="notranslate">{html.escape(tokens[index].content)}</code>'


def github_raw(
    self: Any, tokens: list[Token], index: int, options: Any, env: Any
) -> str:
    return sanitized(tokens[index].content)


GITHUB.add_render_rule("fence", github_fence)
GITHUB.add_render_rule("code_block", github_fence)
GITHUB.add_render_rule("code_inline", github_code)
GITHUB.add_render_rule("html_inline", github_raw)
GITHUB.add_render_rule("html_block", github_raw)


def github_html(markdown: str) -> str:
    """HTML of a text in the shapes in which GitHub writes it, for the converter of
    way D: fences as `pre[lang]` with `code.notranslate`, code spans with
    `notranslate`, tables in `markdown-accessiblity-table` and task lists, without
    what GitHub's sanitizer drops from the HTML that the text wrote (`class`,
    `style`, `hidden`, `aria-*` and `data-*`, but the attributes of footnotes),
    with the tags that GitHub's filter shows as text escaped, as browser_text reads
    them, and then as the tree that GitHub writes (github_tree), with every element
    closed."""
    rendered = GITHUB.render(without_extra_cells(markdown))
    rendered = ALIGNED.sub(r' align="\1"', rendered)
    rendered = TASK.sub(
        lambda found: (
            '<li class="task-list-item">'
            + (found[1] or "")
            + '<input type="checkbox" id="" disabled="" class="task-list-item-checkbox"'
            + (' checked="">' if found[2] != " " else ">")
            + " "
        ),
        rendered,
    )
    rendered = FILTERED_TAG.sub(r"&lt;\1", rendered)
    return "".join(github_tree(rendered, tables=True).written)
