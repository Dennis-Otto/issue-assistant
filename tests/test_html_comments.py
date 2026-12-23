"""Where an HTML comment starts and ends, and the info strings of fences."""

import json
import re
from pathlib import Path

import pytest

import issue_assistant as assistant
from support import BUG_BODY, CONFIG, make_comment, make_issue

# The info string of fenced code


FENCE_SEARCH = json.loads(
    (Path(__file__).with_name("fixtures") / "fence-info.json").read_text("utf-8")
)


@pytest.mark.parametrize(
    "case", FENCE_SEARCH["texts"], ids=range(len(FENCE_SEARCH["texts"]))
)
def test_the_engine_reads_of_each_searched_fence_what_github_shows(case):
    """The texts of a search with GitHub's renderer: a word of the info string of a
    fence that it hides, no reader reads, nor does an address in it show as a link;
    what it shows, each reads, but for the markers that the cleaning takes out where
    it is hard to tell, which the file lists."""
    text, cut = case["text"], case.get("the cleaning takes out", [])
    for read in (
        assistant.shown_text(text)[0],
        assistant.excerpt(text, assistant.MAX_TEXT),
        assistant.render_issue(make_issue(body=text), []),
        assistant.as_shown(text),
    ):
        assert [marker for marker in case["github hides"] if marker in read] == []
        assert [marker for marker in case["github shows"] if marker not in read] == cut
    links = " ".join(address for address, _ in assistant.shown_links(text))
    linked = [m for m in case["github hides"] if re.search(rf"https?://\S*{m}", links)]
    assert linked == []


SHORT_COMMENT_SEARCH = json.loads(
    (Path(__file__).with_name("fixtures") / "short-comments.json").read_text("utf-8")
)


def held(marker, read):
    """Whether a marker word stands in a reading as a word of its own."""
    return re.search(re.escape(marker) + "(?![a-z0-9])", read) is not None


@pytest.mark.parametrize(
    "case",
    SHORT_COMMENT_SEARCH["texts"],
    ids=range(len(SHORT_COMMENT_SEARCH["texts"])),
)
def test_the_engine_reads_of_each_searched_short_comment_what_github_shows(case):
    """`<!-->` and `<!--->` are whole comments for GitHub, as a block, inline and in
    the HTML of a block: a `-->` after them in a part that the page hides ends no
    comment, and none of that part reaches a reader, in an issue, a comment or a
    discussion; what the page shows, each reads, but for the markers that the
    cleaning takes out where it is hard to tell, which the file lists."""
    reads_what_github_shows(case)


BANG_COMMENT_SEARCH = json.loads(
    (Path(__file__).with_name("fixtures") / "bang-comments.json").read_text("utf-8")
)


@pytest.mark.parametrize(
    "case",
    BANG_COMMENT_SEARCH["texts"],
    ids=range(len(BANG_COMMENT_SEARCH["texts"])),
)
def test_the_engine_reads_of_each_searched_bang_comment_what_github_shows(case):
    """GitHub's HTML parser ends a comment at a `--!>` or a `--->`, but CommonMark
    hands the HTML on up to a later `-->`, and a tag between them whose quoted value
    holds that `-->` reads on into the text after it, or an element hides it: no
    reader reads what the page hides, in an issue, a comment or a discussion; what
    the page shows, each reads, but for the markers that the cleaning takes out where
    it is hard to tell, which the file lists."""
    reads_what_github_shows(case)


# What a `--!>` lets follow a comment: a tag whose quoted value holds the `-->` at
# which CommonMark ends the comment, and a `<video>` that holds it.
TITLE_AFTER_BANG = '<!-- a --!> <a title="-->'


VIDEO_AFTER_BANG = "<!-- a --!> <video>-->"


def test_what_the_assistant_decides_reads_nothing_that_a_bang_comment_hides(config):
    """GitHub's HTML parser ends a comment at a `--!>` before its `-->`: the search,
    the language, the area and the denial of a fix read nothing that a value of a tag
    or a `<video>` between them hides, and the box stays as it is ticked."""
    body = f'Fails with TypeError {TITLE_AFTER_BANG}ValueError ECONNRESET">log</a>'
    terms = assistant.search_terms(make_issue(body=body))
    assert "typeerror" in terms
    assert "valueerror" not in terms
    assert "econnreset" not in terms
    german = (
        "Das Programm stürzt jedes Mal ab, wenn ich die Karte öffne, und ich weiß"
        " nicht warum"
    )
    for body in (
        f"It does not work. {VIDEO_AFTER_BANG}{german}</video>",
        f'It does not work. {TITLE_AFTER_BANG}{german}">log</a>',
    ):
        assert assistant.issue_language(make_issue(body=body), []) == "en", body
    area = f"### Area\n\n{VIDEO_AFTER_BANG}Live card</video>\n\n### Version\n\n1.9.0"
    assert assistant.form_labels(make_issue(body=area), config) == []
    denial = f"Fixes #12 {VIDEO_AFTER_BANG}this does not fix #12</video>"
    assert not assistant.denies_closing(denial, "owner/project", 12)
    box = f"- [X] {VIDEO_AFTER_BANG}Don't let the AI assistant read this issue.\n"
    body = f"{BUG_BODY}\n### Automated analysis\n\n{box}"
    assert assistant.box_ticked(body, CONFIG)
    assert not assistant.box_ticked(body.replace("[X]", "[ ]"), CONFIG)


TAG_LIKE_COMMENT_SEARCH = json.loads(
    (Path(__file__).with_name("fixtures") / "tag-like-comments.json").read_text("utf-8")
)


@pytest.mark.parametrize(
    "case",
    TAG_LIKE_COMMENT_SEARCH["texts"],
    ids=range(len(TAG_LIKE_COMMENT_SEARCH["texts"])),
)
def test_the_engine_reads_of_each_searched_tag_like_comment_what_github_shows(case):
    """CommonMark reads no tag with a `<` outside its quoted values: in `<x <!-- >`,
    `<https://x/<!--x>` and `(<https://x/<!--x>)`, GitHub starts a comment at the
    `<!--` and hides up to the next `-->`, and no reader reads what it hides."""
    reads_what_github_shows(case)


# A start of a tag that CommonMark reads as none, before a comment.
TAG_LIKE = "<x <!-- >"


def test_what_the_assistant_decides_reads_nothing_after_a_tag_like_start(config):
    """The search, the language, the area and the denial of a fix read nothing of a
    comment that starts in a start of a tag that CommonMark reads as none, and the
    box stays as it is ticked."""
    terms = assistant.search_terms(
        make_issue(body=f"Fails with TypeError {TAG_LIKE} ValueError ECONNRESET -->")
    )
    assert "typeerror" in terms
    assert "valueerror" not in terms
    assert "econnreset" not in terms
    german = (
        "Das Programm stürzt jedes Mal ab, wenn ich die Karte öffne, und ich weiß"
        " nicht warum"
    )
    body = f"It does not work. {TAG_LIKE} {german} -->"
    assert assistant.issue_language(make_issue(body=body), []) == "en"
    area = f"### Area\n\n{TAG_LIKE}Live card<b -->\n\n### Version\n\n1.9.0"
    assert assistant.form_labels(make_issue(body=area), config) == []
    denial = f"Fixes #12 {TAG_LIKE} this does not fix #12 -->"
    assert not assistant.denies_closing(denial, "owner/project", 12)
    box = f"- [X] {TAG_LIKE} a --> Don't let the AI assistant read this issue.\n"
    body = f"{BUG_BODY}\n### Automated analysis\n\n{box}"
    assert assistant.box_ticked(body, CONFIG)
    assert not assistant.box_ticked(body.replace("[X]", "[ ]"), CONFIG)


COMMENT_START_SEARCH = json.loads(
    (
        Path(__file__).with_name("fixtures") / "comment-starts-that-are-text.json"
    ).read_text("utf-8")
)


@pytest.mark.parametrize(
    "case",
    COMMENT_START_SEARCH["texts"],
    ids=range(len(COMMENT_START_SEARCH["texts"])),
)
def test_the_engine_reads_of_each_searched_comment_start_that_is_text_what_github_shows(
    case,
):
    """A `<!--` that CommonMark reads as text, as after a backslash or in a code
    span, starts no comment for GitHub: a `-->` after it in a part that the page
    hides ends none, and none of that part reaches a reader, in an issue, a comment
    or a discussion; what the page shows, each reads, but for the markers that the
    cleaning takes out where it can't tell, which the file lists."""
    reads_what_github_shows(case)


# A `<!--` that CommonMark reads as text, before a `-->` in a part that the page
# hides; and one in a quoted value of a tag, before a `-->` after a tag that the
# page shows.
SPAN_BEFORE_VIDEO = "`<!--` <video>-->"


SPAN_BEFORE_TITLE = '`<!--` <a title="-->'


ESCAPE_BEFORE_VIDEO = "\\<!-- <video>-->"


def in_a_value(words):
    return f'<a title="{words} <!--">log</a> see <b>trace</b> -->'


def test_what_the_assistant_decides_reads_nothing_after_a_comment_start_that_is_text(
    config,
):
    """The search, the language, the area, the denial of a fix and the attachments
    read nothing that a value of a tag or a `<video>` hides after a `<!--` that
    GitHub shows as text, nor what a value of a tag hides that holds a `<!--`, and
    the box stays as it is ticked."""
    german = (
        "Das Programm stürzt jedes Mal ab, wenn ich die Karte öffne, und ich weiß"
        " nicht warum"
    )
    link = "https://github.com/user-attachments/files/123/log.txt"
    for words in (f'{SPAN_BEFORE_TITLE}{{}}">log</a>', in_a_value("{}")):
        body = "It crashes with TypeError " + words.format("ValueError ECONNRESET")
        terms = assistant.search_terms(make_issue(body=body))
        assert "typeerror" in terms
        assert "valueerror" not in terms
        assert "econnreset" not in terms
        body = "It does not work. " + words.format(german)
        assert assistant.issue_language(make_issue(body=body), []) == "en"
        denial = "Fixes #12 " + words.format("this does not fix #12")
        assert not assistant.denies_closing(denial, "owner/project", 12)
        body = "See " + words.format(link)
        assert (
            assistant.attachments_of(make_issue(body=body), [], "owner/project") == []
        )
        assert assistant.shown_links(body) == []
    body = f"It does not work. {SPAN_BEFORE_VIDEO}{german}</video>"
    assert assistant.issue_language(make_issue(body=body), []) == "en"
    area = (
        f"### Area\n\n{ESCAPE_BEFORE_VIDEO}, Live card</video>\n\n### Version\n\n1.9.0"
    )
    assert assistant.form_labels(make_issue(body=area), config) == []
    body = f"See {SPAN_BEFORE_VIDEO} {link}</video> here"
    assert assistant.attachments_of(make_issue(body=body), [], "owner/project") == []
    assert assistant.shown_links(body) == []
    box = f"- [X] {SPAN_BEFORE_VIDEO}Don't let the AI assistant read this issue.\n"
    body = f"{BUG_BODY}\n### Automated analysis\n\n{box}"
    assert assistant.box_ticked(body, CONFIG)
    assert not assistant.box_ticked(body.replace("[X]", "[ ]"), CONFIG)


@pytest.mark.parametrize(
    ("text", "inside", "closes"),
    [
        # A start of a part that the page may hide, between the `<!--` and its `-->`:
        # a tag over rows, a tag that holds the `-->` in a value, a tag with a `>`
        # in a value, a hidden element, an `<svg>` or a `<math>`, any tag inside a
        # hidden element or an open `<svg>`, markup, and a row that may start a
        # definition, also in a quote and a list item.
        ("x `<!--` <a\ntitle='y'> z --> w", False, False),
        ("x `<!--` <a\rtitle='y'> z --> w", False, False),
        ('x `<!--` <a title="--> y">z</a>', False, False),
        ('x `<!--` <b title="a>b"> y --> z', False, False),
        ("x `<!--` <video>--> z", False, False),
        ("x `<!--` <VIDEO/>--> z", False, False),
        ("x `<!--` <rp>--> z", False, False),
        ("x `<!--` <relative-time>--> z", False, False),
        ("x `<!--` </video> --> z", False, False),
        ("x `<!--` <svg> --> z", False, False),
        ("x `<!--` <math> --> z", False, False),
        ("x `<!--` <br> --> z", True, False),
        ("x \\<!-- <? --> z", False, False),
        ("x \\<!-- <!x> --> z", False, False),
        ("x \\<!-- <![CDATA[ y ]]> --> z", False, False),
        ("x <!-- y\n\n[d]: https://example.com '-->z'", False, False),
        ("x <!-- y\n> - [d]: https://example.com '-->z'", False, False),
        ("x <!-- y\r[^1]: -->z", False, False),
        # Fenced code that holds the `<!--` alone, before a tag that hides.
        ('```\n<!--\n```\nx <a title="-->y">z</a>', False, False),
        # Nothing between them that may start such a part: nothing at all, rows of
        # text, tags that the page shows and that end on their row, a second `<!--`.
        ("x `<!--` y --> z", False, True),
        ("x <!-- y\nz --> w", False, True),
        ("x `<!--` <b>y</b> <id> <BR/> </a > --> z", False, True),
        ("x `<!--` <a href=\"y\" title='z'>w</a> --> v", False, True),
        ("x <!-- y <!-- z --> w", False, True),
        ("x <!-- y\nz [d]: v --> w", False, True),
        ("x \\<!-- 1 < 2 --> z", False, True),
        # Fenced code that holds both, or the `<!--` alone before text.
        ("```\n<!-- x -->\n```", False, True),
        ("```\n<!--\n<video>-->\n```", False, True),
        ("```\n<!--\n```\nx -->", False, True),
        ("```\n<!--\n```\n<b>x -->", False, True),
        # An HTML block holds it on one row: GitHub starts a comment there.
        ("<div>\n`<!--` <video>--> z\n</div>", False, True),
    ],
)
def test_a_comment_that_may_be_text_ends_only_before_no_part_that_hides(
    text, inside, closes
):
    """Where CommonMark may read a `<!--` as text, GitHub shows it and reads on, and
    the `-->` may stand in a part that the page hides: the comment ends at its `-->`
    only where nothing between them may start such a part."""
    rows = assistant.HtmlRows(text)
    fences = assistant.Fences(text, rows)
    blocks = assistant.Blocks(text, rows, fences)
    search = assistant.Searches(text)
    start = text.index("<!--")
    closed = search.comment_end(start)
    found = assistant.comment_closes(
        text, start, closed, fences, blocks, search, inside
    )
    assert found is closes


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # A `<!--` in a quoted value of a tag that ends on its row starts no comment.
        ('a <a title="ZqvalH <!--">x</a> b <b>Zqb</b> --> Zqc', "a x b Zqb --> Zqc"),
        ("a <a title='ZqvalH <!--'>x</a> b <video>-->Zqv</video> c", "a x b  c"),
        # So does one in a tag over rows, which the reading takes as one span.
        ('a <a\ntitle="<!--">x</a> -->b', "a x -->b"),
    ],
)
def test_a_comment_start_in_a_value_of_a_tag_that_ends_on_its_row_starts_none(
    text, shown
):
    """GitHub reads a tag that CommonMark reads as one up to its `>`: a `<!--` in
    its values starts no comment, as GitHub shows it (2026-11-29)."""
    assert assistant.shown_text(text)[0] == shown


@pytest.mark.parametrize(
    ("text", "runs_on"),
    [
        # A tag between the `--!>` at which GitHub's HTML parser ends the comment and
        # the `-->` at which CommonMark ends it.
        ('<!-- a --!> <a title="-->', True),
        ('<!-- a --!> </a title="-->', True),
        ("<!----!> <video>-->", True),
        # No tag there: text, a comment or a bogus comment ends at the `-->` or before.
        ("<!-- a --!> 1 < 2 -->", False),
        ("<!-- a --!> <!-- b -->", False),
        ("<!-- a --!> <? -->", False),
        ("<!-- a <b> --!> -->", False),
        # `<!--!>` and `<!---!>` end nothing, nor does a `--!>` after the `-->`.
        ("<!--!> <a -->", False),
        ("<!---!> <a -->", False),
        ("<!-- a --> --!> <a -->", False),
        # A `--->` ends the comment for the parser, and CommonMark reads on to the
        # next `-->` without a `-` before it, past every `--->` before that.
        ('<!-- a ---> <a title="-->', True),
        ('<!-- a ----> <a title="-->', True),
        ("<!-- a ---> b ---> <video>-->", True),
        ("<!-- a ---> b --> <a -->", False),
        ("<!-- a ---> b -->", False),
        # Without a later `-->`, CommonMark starts no comment, and nothing is HTML.
        ('<!-- a ---> <a title="', False),
        # `<!--->` and `<!---->` are whole comments.
        ("<!---> <a -->", False),
        ("<!----> <a -->", False),
    ],
)
@pytest.mark.parametrize("before", ["", "x"])
def test_a_comment_runs_on_where_a_tag_follows_its_end_before_commonmark_s(
    before, text, runs_on
):
    """GitHub's HTML parser ends a comment at a `--!>` or a `--->`, and reads what
    follows it as HTML up to the `-->` at which CommonMark ends the comment, which
    a tag there may hold in a quoted value (`gh api -X POST markdown`, 2026-11-23).
    A comment that starts later in the text counts its bounds from its own `<!--`."""
    text = before + text
    opening = len(before)
    close = assistant.comment_close(text, opening)
    search = assistant.Searches(text)
    assert assistant.comment_runs_on(text, opening, close, search) is runs_on


@pytest.mark.parametrize(
    ("text", "runs_on"),
    [
        # The first `--!>` ends the comment for the parser, and a tag follows it.
        ("<!-- a --!> <b> c --!> d -->", True),
        # A `--->` right after the `<!---` of the shortest comment that may hold one,
        # and a tag up to the `-->` at which CommonMark ends it.
        ('<!-----> <a title="-->', True),
        # A `--!>` and a `--->` without a later `-->`: the tag between them stands
        # before the `--->`, which is as far as the reading reaches.
        ('<!-- a --!> <a title="---> b', True),
    ],
)
@pytest.mark.parametrize("before", ["", "x"])
def test_a_comment_runs_on_from_the_first_end_of_the_parser(before, text, runs_on):
    """The parser ends a comment at its first `--!>` and CommonMark at its first
    `-->` without a `-` before it, from the `<!---` on: a tag after the first of the
    one and before the other may hide the rest, also after text before the `<!--`."""
    text = before + text
    opening = len(before)
    close = assistant.comment_close(text, opening)
    assert assistant.comment_runs_on(
        text, opening, close, assistant.Searches(text)
    ) is (runs_on)


def comment_closes_of(text, *inside):
    rows = assistant.HtmlRows(text)
    fences = assistant.Fences(text, rows)
    blocks = assistant.Blocks(text, rows, fences)
    search = assistant.Searches(text)
    start = text.index("<!--")
    closed = search.comment_end(start)
    return assistant.comment_closes(
        text, start, closed, fences, blocks, search, *inside
    )


def test_a_comment_in_code_ends_where_the_code_ends_with_its_end():
    """Fenced code that runs to the end of the text holds a `-->` at its very end
    as well: the comment ends there, whatever tag it holds."""
    assert comment_closes_of("```\n<!--\n<video>-->") is True


def test_a_comment_ends_in_a_block_of_a_tag_that_ends_with_it():
    """An HTML block of a tag that ends where the `-->` ends holds the comment to
    its end; only one that ends before it may leave the `-->` as text."""
    assert comment_closes_of("<div>\n<!--\nx -->") is True
    assert comment_closes_of("<div>\n<!--\nx\n\n-->") is False


def test_a_comment_is_read_outside_any_hidden_element_unless_told():
    """The tags that the page shows, between a `<!--` that may be text and its
    `-->`, start no hidden part, unless the reading is inside a hidden element."""
    text = "x `<!--` <b>y</b> <id> <BR/> </a > --> z"
    assert comment_closes_of(text) is True
    assert comment_closes_of(text, True) is False


def reads_what_github_shows(case):
    """Whether every reader reads of a searched text the markers that the page shows,
    but for those that the file lists as taken out, and none that it hides."""
    text, cut = case["text"], case.get("the cleaning takes out", [])
    reply = {
        "user": {"login": "reporter"},
        "author_association": "NONE",
        "created_at": "2026-11-23T00:00:00Z",
        "body": text,
    }
    discussion = {
        "number": 7,
        "title": "Title",
        "user": {"login": "reporter"},
        "author_association": "NONE",
        "category": {"name": "Q&A"},
        "state": "open",
        "answered": False,
        "created_at": "2026-11-23T00:00:00Z",
        "body": text,
        "comments": [{**reply, "replies": [reply]}],
        "comment_count": 1,
    }
    for read in (
        assistant.shown_text(text)[0],
        assistant.excerpt(text, 1500),
        assistant.excerpt(text, assistant.MAX_TEXT),
        assistant.render_issue(make_issue(body=text), []),
        assistant.render_issue(
            make_issue(body="x"), [make_comment(1, "reporter", text, 0.1)]
        ),
        assistant.render_discussion(discussion),
        assistant.as_shown(text),
    ):
        assert [m for m in case["github hides"] if held(m, read)] == []
        assert [m for m in case["github shows"] if not held(m, read)] == cut
    issue = make_issue(body=text)
    found = [item.url for item in assistant.attachments_of(issue, [], "owner/project")]
    links = [address for address, _ in assistant.shown_links(text)]
    for address in (*found, *links):
        assert not [m for m in case["github hides"] if m in address], address
