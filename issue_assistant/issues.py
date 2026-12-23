"""What an issue and its comments say: who wrote them, the marks of the assistant, the
issue forms and the commands."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .cleaning import shown_references
from .constants import BOT, DIGEST, MAX_TEXT, MUTED, PINNED
from .github import GitHub
from .patterns import INVISIBLE, fenced, without_references
from .settings import DEFAULT_LIFECYCLE, Config, Label, Lifecycle, label_names
from .values import created, login

MAINTAINERS = {"OWNER", "MEMBER", "COLLABORATOR"}

# The reasons for which GitHub shows a comment collapsed, as the REST API names them.
COLLAPSE_REASONS = frozenset(
    {"abuse", "duplicate", "low-quality", "off-topic", "outdated", "resolved", "spam"}
)

# A command on the first line of a comment: /assistant, its name and what follows,
# such as /assistant duplicate #12. Maintainers use every command, the reporter
# those of REPORTER_COMMANDS; from anyone else, the line is an ordinary comment.
# Commands steer the assistant and are no part of the conversation: they answer no
# question, ask none and object to no duplicate notice.
COMMAND_LINE = re.compile(r" {0,3}/assistant(?![\w-])[ \t]*(\S*)[ \t]*(.*)", re.I)
COMMANDS = ("again", "duplicate", "not-duplicate", "waiting", "mute", "unmute", "ask")
REPORTER_COMMANDS = ("again", "not-duplicate")

MARKER = re.compile(r"<!-- issue-assistant:([a-z-]+)((?: [a-z]+=[\w.+/-]+)*) -->")

# A heading of an issue form: GitHub writes the label of each field as `### Label`
# above its answer.
FORM_HEADING = re.compile(r"^###[ \t]+(.*)$", re.MULTILINE)
# The mark of a list item, which GitHub shows as a box when `[x]` follows it: a
# hyphen, an asterisk, a plus or a number with a dot or a parenthesis, and a blank
# or the end of the row, as an item may start with its mark alone on its row.
LIST_MARK = re.compile(r"(?:[-*+]|[0-9]{1,9}[.)])(?:[ \t\r]|$)")
# The start of a heading of a row, after its quotes and blanks, which ends a list
# item that the row is indented less than.
ATX_HEADING = re.compile(r"#{1,6}(?:[ \t\r]|$)")
# A piece of the words of a box or the name of its field, as box_ticked compares
# them: letters and digits one after the other, with an underscore only inside a
# word, as the page shows `ISSUE_ASSISTANT_AI_RUNNER` and `_x_`. The words count
# when their letters are those of a run of whole pieces, so markup inside a word
# splits it into pieces that still count, while a name inside a longer word doesn't.
SHOWN_LETTERS = re.compile(r"[^\W_]+(?:_+[^\W_]+)*")
# What the page may show as no words between them: the destination of an inline
# link (one level of parentheses), the label of a reference link, the mark of a
# footnote and an HTML tag. Each stops at the next bracket, so a row is read once.
# The rows are read with and without them, as the page shows them as typed where
# the link or the note is not defined.
NOT_SHOWN = re.compile(
    r"\]\((?:[^()\s]|\([^()\s]*\))*+\)|\]\[[^\[\]]*\]|\[\^[^\[\]\s]*\]|</?[A-Za-z][^<>]*>"
)


# An account that a text mentions, outside code, where GitHub mentions nobody.
MENTIONED = re.compile(r"(?<![\w/@.-])@([A-Za-z0-9][A-Za-z0-9-]{0,38})(?![\w/-])")
IN_CODE = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)


def is_bot(user: dict[str, Any] | None) -> bool:
    return (user or {}).get("type") == "Bot" or login(user).endswith("[bot]")


def is_maintainer(item: dict[str, Any]) -> bool:
    return item.get("author_association") in MAINTAINERS


def collapsed(comment: dict[str, Any]) -> bool:
    """Whether GitHub shows the comment collapsed, as spam or off-topic, with its
    text only after a click: someone with the right to hide it chose that it doesn't
    belong to the conversation. The REST API sends `minimized` with every comment,
    null or an object whose reason may itself be null.

    Only what the AI reads and answers leaves such a comment out. What closes,
    locks or reopens an issue and what keeps the AI out counts it as before: an
    organization's moderator may hide comments, but neither close, label nor lock an
    issue, and hiding a reporter's answer must not close their issue.
    """
    return comment.get("minimized") is not None


def collapse_reason(comment: dict[str, Any]) -> str:
    """Why GitHub shows the comment collapsed, as one of COLLAPSE_REASONS, in the
    words of the REST API; `hidden` for any other reason or none. GraphQL spells the
    same reason `SPAM`, `spam` or `OFF_TOPIC`, so case and underscores don't count."""
    minimized = comment.get("minimized")
    reason = minimized.get("reason") if isinstance(minimized, dict) else None
    name = str(reason or "").lower().replace("_", "-")
    return name if name in COLLAPSE_REASONS else "hidden"


def text_of(item: dict[str, Any]) -> str:
    """The text of an issue or a comment, as much of it as GitHub keeps."""
    return str(item.get("body") or "")[:MAX_TEXT]


def as_shown(text: str | None) -> str:
    """The text as GitHub shows it, cleaned as the AI reads it, with a space in the
    place of each part that went, where the AI reads a note: what the assistant
    decides from a reporter's words, such as the search for older issues, the
    language or the area, it decides from this, so that nothing that the page hides
    chooses for it, and no word of a note either. The space keeps the words on both
    sides apart, as the page does: `Value` and `Error` on both sides of a drawing
    stay two words for the search.

    The references of characters outside code read as the page shows them
    (shown_references): those of invisible characters go with the characters, and
    the others become their characters, such as `doesn&#39;t` and `[&#120;]`.
    """
    return INVISIBLE.sub("", shown_references(text or "", False, decode=True)[0])


def marker(comment: dict[str, Any]) -> tuple[str, dict[str, str]] | None:
    """The kind and attributes of an assistant comment; None for every other comment."""
    if login(comment.get("user")) != BOT:
        return None
    match = MARKER.search(text_of(comment))
    if not match:
        return None
    attributes = dict(part.split("=", 1) for part in match[2].split())
    return match[1], attributes


def kind_of(comment: dict[str, Any]) -> str | None:
    found = marker(comment)
    return found[0] if found else None


def is_digest(issue: dict[str, Any]) -> bool:
    """Whether the issue is the one that keeps the digest of the sweep: the assistant
    opened it, with its marker, so that nobody else can make an issue pass for it."""
    return kind_of(issue) == DIGEST


def render_marker(kind: str, **attributes: object) -> str:
    parts = "".join(f" {key}={value}" for key, value in attributes.items())
    return f"<!-- issue-assistant:{kind}{parts} -->"


def form_parts(
    body: str, outside_code: bool = False
) -> tuple[str, list[tuple[str, str]]]:
    """The text of an issue before the first heading of a form, and the label and
    the answer of each field in their order, a label that comes twice with each of
    its answers.

    An answer is the text between its heading and the next one. A heading is a row
    of its own; with `outside_code` only one outside fenced code, where `### ` is
    code that a reporter pasted, such as a changelog. Only the excerpt reads so: a
    fence that a reporter leaves open would hide every later field, the box of the
    opt-out as well, so what decides reads every heading. Each row is read a bounded number of times and the answers
    are cut out between the headings, so the time grows with the length of the text
    and no faster. GitHub writes an answer under every heading of a form, so a
    heading on the last line, with no line break after it, is a heading of free
    text and starts no field; it still ends the answer before it.
    """
    body = body or ""
    first, spans = form_spans(body, outside_code)
    fields = []
    for label, start, end in spans:
        value = body[start:end].strip()
        fields.append((label, "" if value == "_No response_" else value))
    return body[:first], fields


def form_spans(body: str, outside_code: bool) -> tuple[int, list[tuple[str, int, int]]]:
    """Where the first heading of a form starts in the text, or its end without one;
    and the label of each field with the start and the end of its answer, as
    `form_parts` reads them."""
    rows = body.split("\n")
    if outside_code:
        code = fenced([row.removesuffix("\r") for row in rows])
    else:
        code = [False] * len(rows)
    headings = []
    start = 0
    for row, in_code in zip(rows, code, strict=True):
        heading = None if in_code else FORM_HEADING.match(row)
        if heading:
            headings.append((start, start + len(row), heading[1].strip()))
        start += len(row) + 1
    if not headings:
        return len(body), []
    ends = [heading[0] for heading in headings[1:]] + [len(body)]
    spans = [
        (label, end_of_heading, end)
        for (_, end_of_heading, label), end in zip(headings, ends, strict=True)
        if end_of_heading != len(body)
    ]
    return headings[0][0], spans


def form_fields(body: str) -> dict[str, str]:
    """The answers of an issue form, by the label of their field, as `form_parts`
    reads them with every heading, also one in fenced code, so that no fence of a
    reporter hides the box of the opt-out; a label that comes twice keeps its last
    answer, in the place of the first."""
    return dict(form_parts(body)[1])


def labels_of_form(form: dict[str, Any]) -> list[str]:
    """The labels that an issue form gives each issue opened with it. GitHub takes a
    list of names or one text of them separated by commas."""
    names = form.get("labels") or []
    if isinstance(names, str):
        return [name.strip() for name in names.split(",") if name.strip()]
    return [str(name) for name in names]


def first_heading(form: dict[str, Any]) -> str | None:
    """The heading that the text of an issue opened with the form begins with: the
    label of its first field, as GitHub writes every field but the texts of type
    markdown. None for a form without such a field, such as the chooser."""
    for item in form.get("body") or []:
        if item.get("type") != "markdown":
            return str((item.get("attributes") or {}).get("label") or "").strip()
    return None


def box_ticked(body: str | None, config: Config) -> bool:
    """Whether the text of an issue has the box of [forms] opt_out_field ticked, with
    which its reporter keeps the AI out of it.

    The box counts as ticked when an answer of its field is ticked anywhere, in the
    text as GitHub stores it or as it shows it: a fence that a reporter leaves open
    can't hide a ticked box, and a box that the page doesn't show can't untick the
    one it does. So hidden text can only keep the AI out, never let it in.

    It also reads the other ways of writing that GitHub shows as the box of the
    field ticked (opt_out_of): the heading and the box need not be written as GitHub
    writes them, since the page shows `- \\[x]`, `+ [x]`, `1. [x]` and `> - [x]` ticked
    under `### Automated analysis ###` or `<h3>Automated analysis</h3>` all the
    same. Where it can't tell, it counts the box as ticked. A ticked box whose item
    holds the words of the box in the forms, Config.opt_out_options, counts without
    any heading of its field above it, as the page shows it under the field before.
    The words of the box and the name of the field count as whole words of the page
    over every row of their item or paragraph, with markup, a link, a `<br>` or the
    mark of a footnote between their letters, and never inside a longer word.
    """
    body = body or ""
    # A text without `[x]` once its backslashes are out has no ticked box to read.
    return any(
        any(box in text.replace("\\", "") for box in ("[x]", "[X]"))
        and opt_out_of(text, config.opt_out_field, config.opt_out_options)[1]
        for text in (body, as_shown(body))
    )


def offers_box(body: str | None, config: Config) -> bool:
    """Whether a row of the text of an issue names the field of [forms]
    opt_out_field or holds the box of its words, as box_ticked reads them, ticked or
    not."""
    body = body or ""
    return any(
        opt_out_of(text, config.opt_out_field, config.opt_out_options)[0]
        for text in (body, as_shown(body))
    )


def ticked_row(row: str, marked: bool = False) -> bool:
    """Whether the row is a list item that GitHub may show as a ticked box: after
    the marks of quotes, blanks and at least one mark of a list, `[x]` or `[X]`.
    `marked` when the row above held the marks of an item alone, as `-` above
    `  [x]`. Each character is read once."""
    at, marked = after_marks(row, marked)
    return marked and row[at : at + 3] in ("[x]", "[X]")


def after_marks(row: str, marked: bool = False) -> tuple[int, bool]:
    """Where the marks of quotes and lists and the blanks at the start of the row
    end, and whether a mark of a list is among them, or `marked`."""
    at = after_quotes(row, 0)
    while mark := LIST_MARK.match(row, at):
        at = after_quotes(row, mark.end())
        marked = True
    return at, marked


def after_quotes(row: str, at: int) -> int:
    """Where the marks of quotes and the blanks from `at` on end in the row."""
    while at < len(row) and row[at] in " \t\r>":
        at += 1
    return at


class Runs:
    """Reads rows one after the other for the letters of the `words`, as the page
    shows the words of a row and of the rows before it in one paragraph or item.

    The words count where their letters are those of a run of whole pieces
    (SHOWN_LETTERS) that ends in the row just read: `Auto**mated**`,
    `Automated<br>analysis` and words over three rows count, while `nonautomated`,
    `again` and `Expected` hold no `automated`, `AI` or `X`. Each row is read once
    without what NOT_SHOWN takes out and once as it stands, and either reading
    counts, so a link or a note that the page shows as typed counts as well. Of the
    rows before, it keeps fewer letters than the longest of the words have: all that
    a run that goes on into the row just read needs, so each row is read a bounded
    number of times, and a run of the longest words found once doesn't count again
    on the next row. A row that holds one of the words as it is written, between
    two characters that are no part of a word, counts at once, and its pieces are
    read only when a row of the same paragraph or item follows."""

    def __init__(self, words: tuple[str, ...]) -> None:
        self.letters = [
            shown
            for word in words
            if (shown := "".join(SHOWN_LETTERS.findall(word.casefold())))
        ]
        # A run of the letters of one of the words, with each piece whole: a NUL
        # stands between two pieces and at both ends.
        self.run = re.compile(
            "\0(?:"
            + "|".join("\0?".join(map(re.escape, shown)) for shown in self.letters)
            + ")\0"
        )
        # One of the words as it is written: between two characters that are no part
        # of a word, the pieces of the row there are those of the word.
        written = "|".join(
            re.escape(word.casefold()) for word in words if SHOWN_LETTERS.search(word)
        )
        self.written = re.compile(rf"(?<!\w)(?:{written})(?!\w)" if written else "(?!)")
        self.size = max(map(len, self.letters), default=0)
        # The pieces at the end of the rows before, without and with NOT_SHOWN, each
        # after a NUL; and the row whose pieces are still to be added to them.
        self.tails = ("", "")
        self.unread = ""

    def end(self) -> None:
        """Ends the paragraph or the item: no run goes on over it."""
        self.tails = ("", "")
        self.unread = ""

    def read(self, row: str) -> bool:
        """Whether a run of the words ends in the row."""
        if self.unread:
            self.pieces(self.unread)
        if self.written.search(row.casefold()):
            self.unread = row
            return True
        return self.pieces(row)

    def pieces(self, row: str) -> bool:
        """Adds the pieces of the row to the tails: whether a run of the words ends
        in it."""
        self.unread = ""
        # Each part that NOT_SHOWN takes out starts with a bracket or a `<`.
        hidden = (
            NOT_SHOWN.sub("", row) if "<" in row or "[" in row or "]" in row else row
        )
        found, tail = self.after(self.tails[0], hidden)
        if hidden == row and self.tails[1] == self.tails[0]:
            self.tails = (tail, tail)
            return found
        also, other = self.after(self.tails[1], row)
        self.tails = (tail, other)
        return found or also

    def after(self, tail: str, row: str) -> tuple[bool, str]:
        """Whether a run of the words ends in the row after the `tail`, and the tail
        after the row: its last whole pieces, with fewer letters than `size`."""
        pieces = "\0".join(SHOWN_LETTERS.findall(row.casefold()))
        if not pieces:
            return False, tail
        seen = f"{tail}\0{pieces}"
        found = self.run.search(f"{seen}\0") is not None
        # A piece and its NUL take two characters at least, so the tail is among the
        # last 2 * size characters.
        start = seen.find("\0", max(0, len(seen) - 2 * self.size))
        kept = seen[start:] if start >= 0 else ""
        while len(kept) - kept.count("\0") >= self.size:
            start = kept.find("\0", 1)
            kept = kept[start:] if start > 0 else ""
        return found, kept


def opt_out_of(
    text: str, field: str, options: tuple[str, ...] = ()
) -> tuple[bool, bool, str]:
    """Whether a row of the text names the field; whether a row below such a row
    is a ticked box, up to the next heading of a form; and the text without the
    rows below the name up to that heading, to tell a click from an edit.

    A box whose item holds the words of one of the `options`, the boxes of the field
    in the forms, also names the field, counts when it is ticked and is left out of
    the text, wherever it stands: the page shows it under the field above it when
    the heading of its own field is missing.

    A row names the field when a run of the letters of the name ends in it (Runs),
    over the rows of its paragraph, in any case and whatever stands around and
    between its words: `### Automated analysis ###`, `> ### …`, `#### …`, `### *…*`,
    `<h3>…</h3>`, `### Automated<br>analysis`, `### Auto**mated** analysis`, a
    heading over rows, and also a row of text, which the page shows as no heading:
    where it can't tell, the AI stays out. A box, ticked or not, names no field and
    ends the paragraph, as a blank row does, and a name without a letter names the
    field only as `### name`.

    The boxes and the names are read without backslashes, as the page ticks
    `- \\[x]` and `- [x\\]`; the heading that ends the field is read as stored, as
    the page shows `\\### Note` as text. Each row is read a bounded number of
    times."""
    name = Runs((field,))
    rows = text.split("\n")
    named, ticked, of_options = option_boxes(rows, options)
    inside = alone = False
    kept = []
    for number, row in enumerate(rows):
        bare = row.replace("\\", "")
        at, marked = after_marks(bare)
        state = bare[at : at + 3] if marked or alone else ""
        box = state in ("[x]", "[X]")
        alone = marked and at == len(bare)
        heading = row.startswith("###") and FORM_HEADING.match(row)
        if not name.letters:
            names = bool(heading and heading[1].strip() == field)
        elif box or state == "[ ]" or at == len(bare):
            # A box names no field, ticked or not, and a blank row ends a paragraph.
            names = False
            name.end()
        else:
            names = name.read(bare)
        if box:
            ticked = ticked or inside
        elif names:
            named = True
            inside = True
        elif heading:
            inside = False
        if (names or not inside) and number not in of_options:
            kept.append(row)
    return named, ticked, "\n".join(kept)


def option_boxes(
    rows: list[str], options: tuple[str, ...]
) -> tuple[bool, bool, set[int]]:
    """Whether a box among the rows holds the words of one of the `options`, the boxes
    of the field in the forms; whether such a box is ticked; and the rows of those
    boxes.

    The words follow the box, in any case, as Runs reads them, over every row of its
    item, as the page shows the item: up to the next box, up to a blank row that a
    row indented less than the box follows, or up to a heading indented less than
    the box. They are read without backslashes, as the boxes are. Each row is read a
    bounded number of times."""
    reader = Runs(options)
    found = ticked = alone = gap = False
    boxed: set[int] = set()
    # The row of the box whose item goes on, whether it is ticked, and its column.
    item: tuple[int, bool, int] | None = None
    for number, row in enumerate(rows if reader.letters else []):
        bare = row.replace("\\", "")
        at, marked = after_marks(bare)
        state = bare[at : at + 3] if marked or alone else ""
        alone = marked and at == len(bare)
        if state in ("[x]", "[X]", "[ ]"):
            item, gap = (number, state != "[ ]", at), False
            reader.end()
            words = bare[at + 3 :]
        elif item is None:
            continue
        elif at == len(bare):
            # A blank row: the item goes on only to a row indented as far as its box.
            gap = True
            continue
        elif after_quotes(bare, 0) < item[2] and (
            gap or ATX_HEADING.match(row, after_quotes(row, 0))
        ):
            # A row indented less than the box after a blank row, or a heading
            # indented less, ends the item: the page shows it outside the item.
            item = None
            continue
        else:
            gap = False
            words = bare
        if reader.read(words):
            found = True
            ticked = ticked or item[1]
            boxed.add(item[0])
            item = None
    return found, ticked, boxed


def without_box(body: str | None, config: Config) -> str:
    """The text of an issue without the answers of the box of [forms]
    opt_out_field, as box_ticked reads the field, to tell a click on the box from
    an edit of the text."""
    return opt_out_of(body or "", config.opt_out_field, config.opt_out_options)[2]


def follow_up_due(
    comments: list[dict[str, Any]],
    author: str,
    most: int = DEFAULT_LIFECYCLE.max_follow_ups,
) -> dict[str, Any] | None:
    """The assistant's comment with the questions that the reporter answered, when
    the assistant asked them last and may follow up, up to `most` times; None
    otherwise, also when GitHub shows that comment collapsed: the AI would follow up
    on questions that it can't read. A maintainer's comment keeps the assistant out
    also when it is collapsed."""
    asks = [
        (index, comment)
        for index, comment in enumerate(comments)
        if kind_of(comment) in {"analysis", "follow-up"}
    ]
    if not asks:
        return None
    index, last = asks[-1]
    found = marker(last)
    if not found or found[1].get("questions") != "1" or collapsed(last):
        return None
    if sum(kind_of(comment) == "follow-up" for comment in comments) >= most:
        return None
    # Once the maintainer joined the conversation, the assistant stays out of it.
    if any(
        is_maintainer(comment) and login(comment.get("user")) != author
        for comment in comments[index + 1 :]
    ):
        return None
    return last


def edited_since(github: GitHub, issue: dict[str, Any], since: datetime) -> bool:
    """Whether the reporter changed the text of the issue after the moment.

    That answers the assistant's questions as a comment does, since they offer both;
    a new title answers nothing.
    """
    edit = github.last_edit(issue["number"])
    return edit is not None and edit[0] == login(issue.get("user")) and edit[1] > since


def read_before_asking(comments: list[dict[str, Any]]) -> datetime | None:
    """The moment at which the AI read the issue for the last questions of the
    assistant, which their marker records; None when the assistant asked nothing last,
    or in a comment from before it recorded the moment.

    What the reporter wrote after it answers the questions, also when it came in
    before them: minutes pass until the answer of the AI is checked and posted, and
    more when the jobs wait for their runners."""
    asks = [found for comment in comments if (found := marker(comment))]
    kind, said = next(
        (found for found in reversed(asks) if found[0] in {"analysis", "follow-up"}),
        ("", {}),
    )
    read = said.get("read", "")
    if said.get("questions") != "1" or not re.fullmatch(r"\d{1,10}", read):
        return None
    return datetime.fromtimestamp(int(read), UTC)


def runs_of(comment: dict[str, Any]) -> list[int]:
    """The moments, in seconds since 1970, of the AI runs that answered this comment
    of the assistant, which its marker records; nobody else can change it."""
    found = marker(comment)
    runs = found[1].get("runs", "") if found else ""
    return [int(moment) for moment in re.findall(r"\d{1,10}", runs)]


def record_run(
    github: GitHub,
    comment: dict[str, Any],
    at: datetime,
    marks: dict[str, str] | None = None,
) -> None:
    """Add the run of the AI that starts at the moment to the marker of the
    assistant's comment that it answers, with the attributes `marks`. Only the
    assistant can change its comments, so the record holds where a reporter could
    delete their own."""
    runs = ".".join(str(moment) for moment in [*runs_of(comment), int(at.timestamp())])
    attributes = {**(marks or {}), "runs": runs}

    def recorded(match: re.Match[str]) -> str:
        others = re.sub(rf" (?:{'|'.join(attributes)})=\S+", "", match[2])
        added = "".join(f" {key}={value}" for key, value in attributes.items())
        return f"<!-- issue-assistant:{match[1]}{others}{added} -->"

    github.edit_comment(comment["id"], MARKER.sub(recorded, text_of(comment), count=1))


@dataclass(frozen=True)
class Command:
    """A command of a comment: its name, in lower case, and what follows it."""

    name: str
    argument: str


def command_of(issue: dict[str, Any], comment: dict[str, Any]) -> Command | None:
    """The command on the first line of a comment of a maintainer or of the reporter
    of the issue; None for any other comment. The same line from anyone else is an
    ordinary comment.

    The argument is the rest of the comment, for the question of ask, which may
    take several lines.
    """
    if is_bot(comment.get("user")) or not (
        is_maintainer(comment) or login(comment.get("user")) == login(issue.get("user"))
    ):
        return None
    first, _, rest = text_of(comment).partition("\n")
    match = COMMAND_LINE.fullmatch(first.rstrip("\r"))
    if not match:
        return None
    return Command(match[1].lower(), f"{match[2]}\n{rest}".strip())


def refusal(comment: dict[str, Any], given: Command) -> str:
    """Why the line is no command that its author may give, or empty when it is one.

    Its text is the author's, so the reason doesn't repeat it.
    """
    if given.name not in COMMANDS:
        return f"No command of the assistant; the commands are {', '.join(COMMANDS)}."
    if not is_maintainer(comment) and given.name not in REPORTER_COMMANDS:
        return (
            f"Only maintainers use /assistant {given.name}; the reporter may use "
            f"{' and '.join(REPORTER_COMMANDS)}."
        )
    return ""


def conversing(issue: dict[str, Any], comment: dict[str, Any]) -> bool:
    """Whether the comment is part of the conversation: no command that its author
    may give, which asks, answers and objects to nothing. A refused line, such as a
    mistyped command, is an ordinary comment."""
    given = command_of(issue, comment)
    return given is None or bool(refusal(comment, given))


def objecting(issue: dict[str, Any], comment: dict[str, Any]) -> bool:
    """Whether the comment says that the issue is no duplicate, where it follows the
    notice or the closing of one: every comment of the conversation does, and of the
    commands `/assistant not-duplicate`, which says just that. The event job carries
    that one out, so the sweep meets it only where the job never ran."""
    given = command_of(issue, comment)
    return conversing(issue, comment) or (
        given is not None and given.name == "not-duplicate"
    )


def defined_label(config: Config, starter: Label) -> Label:
    """A label that the assistant creates when it needs it, as labels.toml defines
    it or else as `starter` does."""
    return next(
        (label for label in config.labels if label.name == starter.name), starter
    )


def muted_label(config: Config) -> Label:
    """The label of muted issues."""
    return defined_label(
        config,
        Label(
            MUTED,
            "ededed",
            "The assistant starts no AI run on this issue; /assistant unmute ends it",
            "decision",
        ),
    )


def pinned_label(config: Config) -> Label:
    """The label that exempts the issue of the digest from the lifecycle."""
    return defined_label(
        config,
        Label(
            PINNED,
            "ededed",
            "Stays open: the sweep never reminds, closes or locks this issue",
            "lifecycle",
        ),
    )


@dataclass
class Visible:
    """Takes the characters that GitHub shows as nothing out of texts, and counts
    them; `definitions` counts the link reference definitions and footnotes that
    GitHub shows as nothing, which the context takes out of the same texts, and
    `structures` the parts of tables, drawings and math that GitHub doesn't show as
    they are written, `titles` the titles of links and images, which the page
    shows only on hover, and `collapsed` the comments that GitHub shows collapsed,
    whose texts the AI doesn't read."""

    removed: int = 0
    definitions: int = 0
    structures: int = 0
    titles: int = 0
    collapsed: int = 0

    def __call__(self, text: str) -> str:
        text, count = INVISIBLE.subn("", text)
        self.removed += count
        return text

    def title(self, text: str) -> str:
        """A title or a name of a category without the invisible characters and
        every reference of one, such as `&#xE0041;` or `&ZeroWidthSpace;`, which
        GitHub reads as the characters in Markdown, also in a code span: what GitHub
        shows of a reference there is unknown, so the safe side; each counts. An
        answer of the engine and an attached file, which GitHub never reads as
        Markdown, show a reference as it is written, so they go through the call."""
        text, count = without_references(text)
        self.removed += count
        return self(text)

    def everywhere(self, value: Any) -> Any:
        """A value of JSON with each of its texts, at any depth, taken through."""
        if isinstance(value, str):
            return self(value)
        if isinstance(value, dict):
            return {key: self.everywhere(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.everywhere(item) for item in value]
        return value


def judges(issue: dict[str, Any], comment: dict[str, Any], mode: str) -> bool:
    """Whether a reply task may act on the comment: release-reply on one of the
    reporter, maintainer-reply on one of a maintainer who isn't the reporter and
    gives no command, maintainer-question on a maintainer's /assistant ask."""
    reporter = login(issue.get("user"))
    if mode == "release-reply":
        return login(comment.get("user")) == reporter
    given = command_of(issue, comment)
    if mode == "maintainer-question":
        return is_maintainer(comment) and given is not None and given.name == "ask"
    return (
        is_maintainer(comment)
        and login(comment.get("user")) != reporter
        and conversing(issue, comment)
    )


def judged_comment(
    issue: dict[str, Any],
    comments: list[dict[str, Any]],
    mode: str,
    comment_id: int | None,
) -> dict[str, Any] | None:
    """The comment that a reply task judges: the one whose event started the run,
    not a newer one that came in while the run waited, or, in a run by hand, the
    newest on which the task may act. None once it is deleted or GitHub shows it
    collapsed, whose text the AI doesn't read, or without one."""
    if comment_id is not None:
        found = next((item for item in comments if item.get("id") == comment_id), None)
        return None if found is None or collapsed(found) else found
    fitting = [
        item for item in comments if judges(issue, item, mode) and not collapsed(item)
    ]
    return fitting[-1] if fitting else None


def issue_of(comment: dict[str, Any]) -> int:
    """The number of the issue or pull request of a comment of the repository's list."""
    return int(str(comment["issue_url"]).rsplit("/", 1)[1])


def is_duplicate_notice(comment: dict[str, Any]) -> bool:
    """Whether the comment names a sure duplicate: an analysis, or the comment that a
    maintainer's /assistant duplicate posted."""
    found = marker(comment)
    return (
        found is not None
        and found[0] in {"analysis", "duplicate"}
        and "duplicate" in found[1]
    )


def upvotes(issue: dict[str, Any]) -> int:
    return int((issue.get("reactions") or {}).get("+1") or 0)


def among_maintainers(issue: dict[str, Any], comments: list[dict[str, Any]]) -> bool:
    """Whether only maintainers and bots take part in the issue, so that a comment
    would tell them what they did themselves: one of them opened it and wrote every
    comment, nobody gave it a 👍, and no text mentions another account, such as that
    of the person who reported it elsewhere, whom GitHub notifies from then on."""
    author = login(issue.get("user")).casefold()
    texts = [issue, *comments]
    return (
        not upvotes(issue)
        and all(is_bot(text.get("user")) or is_maintainer(text) for text in texts)
        and not any(
            name.casefold() != author
            for text in texts
            if not marker(text)
            for name in MENTIONED.findall(IN_CODE.sub(" ", text_of(text)))
        )
    )


@dataclass(frozen=True)
class Activity:
    """What the summary of the sweep reads once: the comments written since the
    moment, the oldest first, by the number of their issue or pull request, and the
    issues that changed since, by their number."""

    since: datetime
    comments: dict[int, list[dict[str, Any]]]
    issues: dict[int, dict[str, Any]]

    @classmethod
    def read(cls, github: GitHub, since: datetime) -> Activity:
        comments: dict[int, list[dict[str, Any]]] = {}
        # GitHub lists the comments edited since as well; only those written count.
        for comment in sorted(github.comments_since(since), key=created):
            if created(comment) >= since:
                comments.setdefault(issue_of(comment), []).append(comment)
        issues = {issue["number"]: issue for issue in github.issues_since(since)}
        return cls(since, comments, issues)

    def posted(self, kind: str) -> Iterator[tuple[int, dict[str, Any]]]:
        """The assistant's comments of the kind, with the number of their issue."""
        for number, comments in self.comments.items():
            for comment in comments:
                if kind_of(comment) == kind:
                    yield number, comment

    def analyzed(self) -> dict[int, datetime]:
        """The issues with an analysis, and the moment of their first one."""
        first: dict[int, datetime] = {}
        for number, comment in self.posted("analysis"):
            if number in self.issues:
                first.setdefault(number, created(comment))
        return first


def reactions_on(activity: Activity, kind: str) -> tuple[int, int, int]:
    """How many comments of the kind the assistant posted, and their 👍 and 👎."""
    count = up = down = 0
    for _, comment in activity.posted(kind):
        reactions = comment.get("reactions") or {}
        count += 1
        up += int(reactions.get("+1") or 0)
        down += int(reactions.get("-1") or 0)
    return count, up, down


def exemption(issue: dict[str, Any], lifecycle: Lifecycle) -> str:
    """Why the sweep leaves the issue to the maintainers: a label of exempt_labels,
    an assignee or enough 👍, in words for its summary; empty when it doesn't."""
    exempt = {name.casefold() for name in lifecycle.exempt_labels}
    labels = sorted(name for name in label_names(issue) if name.casefold() in exempt)
    if labels:
        return f"labeled {labels[0]}"
    if lifecycle.exempt_assignees and issue.get("assignees"):
        return "assigned"
    count = upvotes(issue)
    if lifecycle.exempt_upvotes and count >= lifecycle.exempt_upvotes:
        return f"{count} 👍"
    return ""
