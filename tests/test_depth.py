"""How deep a text nests, below which GitHub drops the rest."""

import pytest

import issue_assistant as assistant
from scenes import DEEP, DEEP_QUOTE
from support import BUG_BODY, CONFIG, make_issue


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (
            f"Thanks for the app.\n\n{DEEP_QUOTE}\n\nhidden words",
            f"Thanks for the app.\n\n{DEEP}",
        ),
        # A quote with no text in it, and elements of HTML.
        (">" * 256 + "\n\nhidden words", DEEP),
        ("<div>" * 256 + "</div>" * 256 + "\n\nhidden words", DEEP),
        # Emphasis within a deep quote.
        (">" * 254 + " shown *hidden* hidden words", DEEP),
        # A footnote above the deep row: GitHub prints it after the text.
        (f"Intro.[^1]\n\n[^1]: hidden words\n\n{DEEP_QUOTE}", f"Intro.[^1]\n\n{DEEP}"),
        # Few tags, which close nothing, or which the parser nests in more elements.
        ("<div></b>" * 256 + "x\n\nhidden words", DEEP),
        ("<div/>" * 256 + "x\n\nhidden words", DEEP),
        ("<div></div2>" * 256 + "x\n\nhidden words", DEEP),
        ("<b><div></b>" * 256 + "x\n\nhidden words", DEEP),
        ("<table><td>" * 64 + "x\n\nhidden words", DEEP),
        ("| " + "<table><td>" * 63 + "x |\n|---|\n\nhidden words", DEEP),
        # A deep footnote hides the one that is written above it but referenced
        # after it.
        (
            "a[^2] b[^1]\n\n[^1]: hidden words\n\n[^2]: " + ">" * 254 + " x",
            f"a[^2] b[^1]\n\n{DEEP}",
        ),
    ],
)
def test_text_nested_deeper_than_github_shows_goes_with_the_rest(text, shown):
    assert assistant.shown_text(text)[0] == shown
    assert assistant.as_shown(text) == shown.replace(DEEP, " ")


def test_list_items_deeper_than_the_count_go_with_the_rest():
    """GitHub shows 127 levels of a list and none below; the count of the cleaning
    reaches 128 at the 62nd level, from where the rest goes."""
    text = "".join(" " * (2 * k) + f"- x{k}\n" for k in range(128)) + "\nhidden words"
    shown = assistant.shown_text(text)[0]
    assert shown.endswith(f"- x60\n{DEEP}")
    assert "x61" not in shown


def test_more_blocks_of_tags_than_the_cleaning_tells_apart_take_out_the_rest():
    """A tag that its row of a list item doesn't end goes on in the rows that its
    HTML block surely holds. The cleaning tells apart MOST_ROWS such blocks, each of
    which may be a row of the one before, and the next list item ends them. With one
    more, it can't tell whether the next list item is in the same block and takes
    out the rest of the text, as much as any of them may hide. Only the timing tests
    reached this before their tries ran without the tracer of the coverage (#532)."""
    tags, after = "- <div\n  a\n", "- shown words\n"
    told = assistant.as_shown(tags * assistant.MOST_ROWS + after)
    assert told == "- \n" * assistant.MOST_ROWS + after
    many = assistant.as_shown(tags * (assistant.MOST_ROWS + 1) + after)
    assert many == "- \n" * assistant.MOST_ROWS + "- "


def test_a_scope_of_html_keeps_the_markdown_around_it_open():
    """A quote or a list item that ends in Markdown stays open around a table, an
    object or a select of HTML, whose scope keeps its end tag from closing it: in
    12 quotes of 20 marks with a table each, GitHub hides the last two. The count
    takes in what each keeps open, also once it closed on a later row."""
    for tag in ("<table><td>", "<object>", "<select>"):
        text = "".join(">" * 20 + f" a {tag}x{k}\n\n" for k in range(12)) + "hidden"
        shown = assistant.shown_text(text)[0]
        assert shown.endswith(DEEP) and "hidden" not in shown and "x0" in shown, tag
    later = "".join(">" * 20 + f" a <object>x{k}\n\n</object>\n\n" for k in range(14))
    assert "hidden" not in assistant.shown_text(later + "hidden")[0]
    # Closed on its own row, it keeps nothing open.
    same = "".join(">" * 20 + f" a <object>x{k}</object>\n\n" for k in range(14))
    assert assistant.shown_text(same + "shown")[0].endswith("shown")


def test_what_the_assistant_decides_reads_nothing_nested_too_deep(config):
    hidden = f"\n\n{'>' * 255} "
    body = f"The card is empty.{hidden}ZqaError"
    assert "zqaerror" not in assistant.search_terms(make_issue(body=body))
    german = (
        "Die Karte bleibt leer, wenn ich die Seite neu lade. Das passiert jeden Tag."
    )
    issue = make_issue(body=f"The card is empty.{hidden}{german}")
    assert assistant.issue_language(issue, []) == "en"
    area = f"### What happened?\n\nThe live card stays empty.{hidden}x\n\n### Area\n\n"
    assert assistant.form_labels(make_issue(body=f"{area}Live card"), config) == []
    denial = f"Fixes #12{hidden}This doesn't close #12"
    assert not assistant.denies_closing(denial, "owner/project", 12)
    # Below the depth of the cut, each reads as it did.
    shallow = "\n\n" + ">" * 100 + " "
    assert "zqaerror" in assistant.search_terms(
        make_issue(body=f"The card is empty.{shallow}ZqaError")
    )
    shown_area = area.replace(hidden, shallow) + "Live card"
    assert assistant.form_labels(make_issue(body=shown_area), config) == ["area: cards"]
    assert assistant.denies_closing(
        denial.replace(hidden, shallow), "owner/project", 12
    )


def test_a_box_beside_a_deep_row_is_read_as_ever():
    """A ticked box above the deep row shows and is read; one below it shows on no
    page, and a hidden ticked box only keeps the AI out: the safe side."""
    box = "- [{}] Don't let the AI assistant read this issue.\n"
    for tick, ticked in (("X", True), (" ", False)):
        above = (
            f"{BUG_BODY}\n### Automated analysis\n\n{box.format(tick)}\n{DEEP_QUOTE}"
        )
        assert assistant.box_ticked(above, CONFIG) is ticked
    below = f"{BUG_BODY}\n### Automated analysis\n\n{DEEP_QUOTE}\n\n{box.format('X')}"
    assert assistant.box_ticked(below, CONFIG)


def test_the_note_of_the_depth_counts_for_no_language():
    text = f"Value\n\n{DEEP_QUOTE}\n\nError"
    assert assistant.shown_text(text)[0] == f"Value\n\n{DEEP}"
    assert assistant.as_shown(text) == "Value\n\n "
    assert "error" not in assistant.search_terms(make_issue(body=text))
    assert not assistant.denies_closing(
        f"This doesn't\n\n{DEEP_QUOTE} close #12", "o/p", 12
    )


@pytest.mark.parametrize(
    "text",
    [
        # A long tight list of bold items, and as many bold words as the count lets
        # through in one paragraph.
        "".join(f"- **item{k}** text\n" for k in range(70)),
        "**a** " * 60,
        # A quote of 100 marks with what goes in it as ever: a cell too many, a
        # footnote that nothing refers to, a comment, a definition.
        ">" * 100
        + " x\n"
        + ">" * 100
        + " | a |\n"
        + ">" * 100
        + " |---|\n"
        + ">" * 100
        + " | b | c |\n\n[^n]: x\n\n<!-- c -->\n\n[a]: https://example.com",
        # Elements that close, a thousand of them, and nested ones.
        "<details><summary>Log</summary>\n\n- [a](https://example.com/a)\n\n</details>\n"
        * 1_000,
        "<div>" * 100 + "x" + "</div>" * 100 + "<div>y</div>" * 1_000,
        # Tags in code, which GitHub shows as text.
        "```java\n" + "List<String> x;\n" * 1_000 + "```",
    ],
    ids=["bold items", "bold words", "quote", "details", "elements", "code"],
)
def test_a_text_below_the_cut_shows_what_it_showed(text):
    shown = assistant.shown_text(text)[0]
    assert DEEP not in shown
    assert assistant.deep_spans(text) == []


def test_some_texts_that_github_shows_go_for_the_safe_side():
    """Where the count can't tell, it counts more: a numbered list of bold items,
    whose rows can go on a paragraph, and text 128 to 255 levels deep."""
    numbered = "".join(f"{k + 1}. **item{k}** text\n" for k in range(70))
    assert assistant.shown_text(numbered)[0].endswith(f"60. **item59** text\n{DEEP}")
    assert assistant.shown_text(">" * 130 + " x")[0] == DEEP


def test_no_answer_of_the_engine_nests_so_deep_that_it_hides_the_rest():
    """In a comment of the assistant, its answer comes before the questions, the
    links and the footer: an answer in a deep quote would hide them all."""
    answer = f"Fine.\n\n{DEEP_QUOTE}\n\nSecret line for later."
    assert assistant.sanitize(answer, CONFIG) == f"Fine.\n\n{DEEP}"
    ordinary = "Fine.\n\n> a quote\n> - a list\n\n1. one\n2. two"
    assert assistant.sanitize(ordinary, CONFIG) == ordinary
    assert assistant.sanitize(">" * 120 + " x", CONFIG) == ">" * 120 + " x"


@pytest.mark.parametrize(
    ("piece", "deep"),
    [
        ("<div>a</div>\n", False),
        # What may hold the end tag as text, after the start tag.
        ("<div>`</div>`\n", True),
        ("<div>`x`\n\n</div>\n\n", False),
        ("<div>[a](b)</div>\n", False),
        ("<div>[a](</div>)\n", True),
        ("<div>![a](b)</div>\n", True),
        ("<div>| a | </div>\n", True),
        ("<div>\n| a |\n</div>\n", False),
        ("<div>$</div>$\n", True),
        ("<div>[a]: </div>\n", True),
        ("<div>\\</div>\n", True),
        ("<div>\n    </div>\n", True),
        ("<div>\n\t</div>\n", True),
        ("<div>\n```\n</div>\n```\n", True),
        ("<div>\n~~~\n</div>\n~~~\n", True),
        ("<div><!-- </div> -->\n", True),
        # Markup that ends before the end tag.
        ("<div><!-- a --></div>\n", False),
        ("<div><!-- <!-- </div> -->\n", True),
        ("<div><?a?></div>\n", False),
        ("<div><![CDATA[</div>]]>\n", True),
        ("<div><!a></div>\n", False),
        # Tags: one with quoted values that ends on its row, one that runs past it,
        # an end tag with more than its name, and tags inside a tag.
        ('<div title="a > b">x</div>\n', False),
        ("<div a='x>' b c = d e/ f=\"g\">x<br></div>\n", False),
        ("<div><a title='x></div>'>\n", True),
        ("<div><a \"title='x></div>\n", True),
        ('<div title="a\nb">x</div>\n', True),
        ("<div\n>x</div>\n", True),
        ("<div>x</div title>\n", True),
        ('<b t="<div>"></b>\n', False),
        ('<b t="<div>"></b><i>\n', True),
        ('<b t="<div></b>\n', True),
        ("<DIV>x</div>\n", False),
        ("<div>x</span>\n", True),
    ],
)
def test_an_end_tag_closes_an_element_only_where_it_surely_does(piece, deep):
    """Of each element, the count closes the innermost one where its end tag surely
    is one: not where a code span, math, a cell, a link destination or markup could
    hold the end tag as text, and not inside another tag. Each piece comes 130
    times, so that it reaches the cut where its elements stay open."""
    assert bool(assistant.deep_spans(piece * 130)) is deep


@pytest.mark.parametrize(
    ("text", "deep"),
    [
        # Fenced code that surely holds its rows counts no tag in them.
        ("```\n" + "<div>\n" * 200 + "```\n<div>x</div>", False),
        ("> ~~~\n" + "> <div>\n" * 200, False),
        ("> ```\n" + "<div>\n" * 200, True),
        ("<p>\n```\n" + "<div>\n" * 200 + "```", True),
        ("<p>\n\n```\n" + "<div>\n" * 200 + "```", False),
        ("<pre>\n\n```\n" + "<div>\n" * 200 + "```", True),
        ("- ```\n" + "  <div>\n" * 200, True),
        # Emphasis, strikethrough and brackets.
        ("> </b>" + "<object>" * 20 + '<a t="x', False),
        ("a_b " * 200, False),
        ("_a " * 200, True),
        ("~~a " * 100, True),
        ("a * b " * 200, False),
        ("[a] " * 200, False),
        ("*a*\n" * 200, True),
        ("- *a\n" * 200, False),
        # A row after a line break of `\r` alone, and labels of footnotes.
        ("x\r" + ">" * 200 + " y", True),
        ("[^a]: " * 60 + "x", True),
        ("[^a]: x\n" * 200, False),
        # Elements whose scope keeps the Markdown around them, few and many.
        ("<table>" * 10 + "*" * 20, False),
        ("*" * 30 + "x " + "<object>" * 3, True),
    ],
)
def test_the_count_of_the_depth(text, deep):
    assert bool(assistant.deep_spans(text)) is deep


def test_the_quick_count_reads_no_tag_in_fenced_code_that_surely_is_code():
    """Of fenced code from a fence at the start of a row to the fence that closes it
    there, Markdown reads all as code, where no HTML block can hold the fence."""
    code = "```\n" + "<div>\n" * 200 + "~~~\n````\n"
    assert assistant.without_code(f"a\n{code}b") == "a\n\nb"
    assert assistant.shallow(f"a\n{code}b")
    assert assistant.without_code(f"<div>\n{code}") is None
    assert assistant.without_code(f"<pre>\n\n{code}") is None
    # A fence of backticks with a backtick after it opens no code.
    assert assistant.without_code("``` a`\n<div>\n```") is None
    assert assistant.deep_spans("``` a`\n" + "<div>\n" * 200)


def test_the_quick_count_reads_no_void_element():
    """A start tag of a void element adds nothing to the depth, so the quick count
    leaves it out, in either case of its letters; a longer name is another element,
    which counts."""
    for tag in ("<br>", "<BR>", "<Hr/>", '<img src="x">', "<wbr\n", "<input\t"):
        assert assistant.shallow(tag * 200), tag
        assert assistant.deep_spans(tag * 200) == [], tag
    for tag in ("<brx>", "<b>", "<br-x>"):
        assert not assistant.shallow(tag * 200), tag
        assert assistant.deep_spans(tag * 200), tag
    # HTML lowers only ASCII letters: a Kelvin sign makes another element of
    # `<link>`, which nests in an HTML block (`gh api markdown`, 2026-11-22).
    assert not assistant.shallow("<linK>" * 200)
    assert assistant.deep_spans("<linK>" * 200)
    text = "Intro words.\n\n<div>" + "<linK>" * 300 + " inner\n\nafter words"
    assert "after words" not in assistant.shown_text(text)[0]


@pytest.mark.parametrize(
    ("foreign", "tag"),
    [
        ("<svg>", "<image>"),
        ("<math>", "<input>"),
        ("<SVG>", "<Source>"),
        ("<svg>", "<br>"),
        ("<math>", "<embed>"),
        ("<svg>", "<Meta>"),
    ],
)
def test_void_names_nest_inside_svg_and_math(foreign, tag):
    """Inside `<svg>` or `<math>`, GitHub's HTML parser makes no element void, and
    none breaks out of them, `<br>`, `<embed>` and `<meta>` neither: 300 tags of a
    void name nest there, and GitHub shows nothing after them, also not in the next
    paragraph (`gh api markdown`, 2026-11-22). A void tag after they close stays
    void, and so do 200 `<br>` without them."""
    text = f"Intro words.\n\n{foreign}{tag * 300} inner\n\nafter words"
    assert not assistant.shallow(text)
    shown = assistant.shown_text(text)[0]
    assert "Intro words." in shown
    assert "inner" not in shown
    assert "after words" not in shown
    assert assistant.DEPTH_NOTE in shown
    assert assistant.deep_spans(f"{foreign}{'<br>' * 300} inner")
    end = "</" + foreign[1:]
    for text in (f"{'<br>' * 200} inner", f"{foreign}{end}{tag * 300} x"):
        assert assistant.deep_spans(text) == [], text


TRACEBACK = '  File "a/__init__.py", line 9, in f(*args, **kwargs)\n' * 60


LOG_TEXTS = [
    f'<img src="https://x/y.png">\n\n```\n{TRACEBACK}```\n\nrest',
    f"<details><summary>Log</summary>\n\n```\n{TRACEBACK}```\n\n</details>\n\nrest",
    '<img src="https://x/y.png">\n\n> ```\n'
    + TRACEBACK.replace("  File", ">     File")
    + "> ```\n\nrest",
]


@pytest.mark.parametrize("text", LOG_TEXTS, ids=["image", "details", "quote"])
def test_indented_rows_of_fenced_code_stay_code(text):
    """The rows of fenced code may be indented past its fence, as a traceback is,
    and their marks count nothing, also where a tag of HTML above keeps the quick
    count from leaving the code out."""
    assert assistant.shown_text(text)[0].endswith("rest")
    rendered = assistant.render_issue(make_issue(body=text), [])
    assert "\nrest\n" in rendered and DEEP not in rendered
    assert assistant.deep_spans(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "  ```\ncode\n```\n" + DEEP_QUOTE + "\n\nhidden words\n```\nx\n",
        "```\ncode\n  ```\n" + DEEP_QUOTE + "\n\nhidden words\n```\nx\n",
        "```\n" + "<div>\n" * 200 + "   ```\n" + "<div>\n" * 200,
        "> ```\n>     </div>\n>    ```\n" + "> <div>\n" * 200,
    ],
)
def test_a_fence_indented_by_up_to_three_blanks_opens_and_closes_code(text):
    """GitHub ends fenced code at a fence indented by up to three blanks, and opens
    it at one too: the text below it counts again."""
    assert assistant.deep_spans(text)


@pytest.mark.parametrize(
    ("text", "deep"),
    [
        # A fence indented by four blanks past the fence is code, and a tab, whose
        # columns are hard to tell, ends the code for the count.
        ("```\n" + "<div>\n" * 200 + "    ```\n" + "<div>\n" * 200, False),
        ("<img>\n\n```\n" + "\t<div>\n" * 200 + "```", True),
        ("<img>\n\n```\n" + "  <div>\n" * 200 + "```", False),
    ],
    ids=["fence inside", "tab", "blanks"],
)
def test_the_rows_of_fenced_code_past_its_fence(text, deep):
    assert bool(assistant.deep_spans(text)) is deep


def test_each_row_of_a_table_is_read_by_itself():
    """GitHub reads each cell of a table by itself, so that the marks of a row can't
    go on in the next one: a long table of bold cells or code spans shows in full,
    with 140 rows of an emphasis and a bracket that never close."""
    for cell in ("**sensor.x{}**", "`__opt{}__`", "**zq{} [x"):
        rows = "".join(f"| {cell.format(k)} |\n" for k in range(140))
        text = f"| a |\n|---|\n{rows}\nrest"
        assert assistant.shown_text(text)[0].endswith("rest"), cell
        # Without a delimiter row, or with as many cells, it is no table.
        assert assistant.deep_spans(f"| a |\n{rows}"), cell
        assert assistant.deep_spans(f"| a | b |\n|---|\n{rows}"), cell
    marks = "".join(f"> | **x{k} |\n" for k in range(140))
    assert assistant.deep_spans(f"> | a |\n> |---|\n{marks}") == []
    # Another block ends it, and the rows after it go on with a paragraph.
    for after in ("> ", "\n", "# ", "<b>", "***\n", "[a]"):
        text = f"| a |\n|---|\n| b |\n{after}" + "**x\n" * 140
        assert assistant.deep_spans(text), after
    for header in ("# a | b", "> # a | b", "<b> | c", "    a | b", "\ta | b"):
        marks = header[: len(header) - len(header.lstrip("> \t"))]
        rows = f"{marks}-|-\n" + f"{marks}**x |\n" * 140
        assert assistant.deep_spans(f"{header}\n{rows}"), header


@pytest.mark.parametrize(
    ("row", "cells"),
    [
        ("| a |", 1),
        ("a | b", 2),
        ("|a|b|", 2),
        ("a \\| b", 0),
        ("a \\\\| b", 2),
        ("|", 1),
        ("||", 1),
        ("X | a |", 2),
        ("---|---", 2),
    ],
)
def test_the_cells_of_a_row_of_a_table(row, cells):
    assert assistant.cells(row) == cells


# Rows whose count of Depth reaches DEPTH_LIMIT by one unit or one mark: 32 tabs
# count 128 before the text, 31 tabs 124, and the text of a row adds 2, a `|` in the
# text 5, each of the first three `[` 1, a `*` before more text 1, and each start tag
# its weight. counted_shallow, the quick way out of `shallow`, must answer False for
# each, or `shallow` takes its word and the note on the depth is lost.
REACHING_THE_DEPTH = {
    "32 tabs": "\t" * 32 + "a",
    "a pipe": "\t" * 31 + "a|b",
    "three brackets": "\t" * 31 + "[[[a",
    "a tag in svg": "\t" * 31 + "a*<svg>",
    "a tag": "\t" * 31 + "a*<b>",
    "a tr of weight 2": "\t" * 31 + "a<tr>",
}


# Texts whose count stays just below DEPTH_LIMIT, where the bound of counted_shallow
# is as tight as its units of 4 allow: one more mark or tag would reach its bound.
# It must answer True for each, or every such text takes the slow count.
JUST_SHALLOW = {
    "31 tabs": "\t" * 31 + "a",
    "a mark at the end": "\t" * 31 + "a*",
    "a pipe": "\t" * 30 + "a|b",
    "a bracket and marks": "\t" * 30 + "[**",
    "closed pairs after a blank row": "\t" * 31 + "a*\n\n<b><i>x</i></b>",
    "an end tag that closes nothing": "\t" * 31 + "a*</b>",
    "a comment": "\t" * 31 + "a*<!-- c -->",
    "an instruction": "\t" * 31 + "a*<?x?>",
    "two tr": "\t" * 30 + "a<tr><tr>",
    "125 marks and no unit": "a" + "*" * 125,
    "tabs inside a row": "aX" + "\t" * 32 + "b",
}


@pytest.mark.parametrize("text", REACHING_THE_DEPTH.values(), ids=REACHING_THE_DEPTH)
def test_the_quick_way_out_of_the_depth_never_passes_a_row_that_reaches_it(text):
    assert assistant.Depth(text).cut() == 0
    assert not assistant.counted_shallow(text)
    assert not assistant.shallow(text)
    assert assistant.deep_spans(text) == [(0, len(text), assistant.DEPTH_NOTE)]


@pytest.mark.parametrize("text", JUST_SHALLOW.values(), ids=JUST_SHALLOW)
def test_the_quick_way_out_of_the_depth_takes_a_text_just_below_its_bound(text):
    assert assistant.Depth(text).cut() is None
    assert assistant.counted_shallow(text)


@pytest.mark.parametrize(
    ("text", "position", "end"),
    [
        ("<a>", 2, 3),
        ("<a b>", 2, 5),
        ('<a b="x>y">z', 2, 11),
        ("<a b='x>y'>z", 2, 11),
        ('<a b = "x>y">', 2, 13),
        ("<a b=\f'x>y'>", 2, 12),
        # An unquoted value ends at `>`, and a blank ends it before the next
        # attribute, whose value may be quoted again.
        ("<a b=x>y>", 2, 7),
        ('<a b=x c="y>z">', 2, 15),
        ('<a b=x"y>z">', 2, 9),
        ('<a b=xy="p>q">', 2, 11),
        # A quote that no `=` starts is part of a name, and so is a `=` before any
        # name or after a `/`.
        ('<a b "x>y">', 2, 8),
        ('<a ="x>y">', 2, 7),
        ('<a / ="x>y">', 2, 9),
        ('<a b/="x>y">', 2, 9),
        # A quoted value closes at its own quote only.
        ('<a b="x\'>y">', 2, 12),
        # The reading starts at the position, past a `>` before it.
        ("<b>a<a c>", 6, 9),
        ("<a X>", 2, 5),
        ("<a b=Xc>", 2, 8),
        ('<a b=xy=="p>q">', 2, 12),
        # Blanks after a name and before its `=` go together.
        ('<a b  ="p>q">', 2, 13),
        # No `>` on the row: the tag is none there.
        ("<a b", 2, None),
        ('<a b="x\n>">', 2, None),
        ("<a b\r>", 2, None),
    ],
)
def test_the_end_of_a_tag_on_its_row(text, position, end):
    assert assistant.tag_end(text, position) == end


# Six elements after an end tag, so that the row of the end tag counts deepest: one
# more where the end tag closes nothing.
SIX = "<i>" * 6


@pytest.mark.parametrize(
    ("text", "deepest"),
    [
        # The counts that Depth's docstring gives, each an upper bound of what
        # GitHub nests: 2 for the text of a row, 5 more where the text holds a `|`.
        ("a", 2),
        ("a|b", 7),
        # 2 for each 2 columns of blanks, rounded up, a tab as 4; 1 for each `>`,
        # 2 for each list mark, 3 for a footnote label.
        ("  a", 4),
        ("\ta", 6),
        ("> a", 5),
        ("- a", 6),
        ("[^1]: a", 7),
        # 1 for each of the first three `[`, and the marks count again only after
        # a blank row.
        ("a [b [c [d [e", 5),
        ("x\n\na", 2),
        # A start tag of SCOPES keeps the paragraph around it open, with 2 for its
        # text and 5 for a table, but one of BLOCK_SCOPES at the start of a row
        # starts an HTML block, around which no paragraph is.
        ("a <table>", 5),
        ("a <table>|", 15),
        ("<table>", 3),
        ("<button>", 5),
        ("<td>", 5),
        # Inside two `<svg>`, after one closed, a void element still nests.
        ("<svg><svg></svg><br><br><br>", 6),
        # A fence row's info is code, and holds no tag.
        ("```<b>\nx\n```", 2),
    ],
)
def test_the_count_of_the_depth_of_a_row(text, deepest):
    depth = assistant.Depth(text)
    assert depth.cut() is None
    assert depth.deepest == deepest


@pytest.mark.parametrize(
    ("text", "closes"),
    [
        # An end tag inside a comment that started before the element closes it.
        ("<!-- <b></b> --><i>", True),
        # A blank row ends the code span of a paragraph, but no fence.
        ("<b>`x\n\n</b>" + SIX, True),
        ("<b>\n- ```\n\n</b>" + SIX, False),
        ("<b>\n- ````\n\n</b>" + SIX, False),
        ("<b>\n- ```\n\n</b>" + SIX + "`", False),
        ("<b>\n- a ```\n\n</b>" + SIX, True),
        ("<b>\n- ```x`\n\n</b>" + SIX, True),
        # Fenced code of a quote ends with a row out of the quote, but its fence
        # still holds what follows, as a row with text after the fence does.
        ("<b>\n\n> ```\n</b>" + SIX, False),
        ("<b>\n> ```\n> ```x`\n</b>" + SIX, False),
        ("<b>\n> ```\n> ```x`\n\n</b>" + SIX, False),
        # Four blanks after the last `>` may make indented code, but not before.
        ("<b>\n>    > </b>" + SIX, True),
        # A run of `*` at the start of a row is no fence.
        ("<b>\n**x\n</b>" + SIX, True),
    ],
)
def test_where_an_end_tag_closes_an_element_for_the_depth(text, closes):
    closed = text.replace("</b>", "").replace("<b>", "<!---->", 1)
    depth, without = assistant.Depth(text), assistant.Depth(closed)
    assert depth.cut() is None
    assert without.cut() is None
    assert depth.deepest == without.deepest + (not closes)


def test_a_row_keeps_the_containers_of_the_row_above_it_up_to_a_blank_row():
    """A row that goes on lazily may be in all the containers of the row above."""
    assert assistant.deep_spans("\t" * 31 + "a\n[[[b") == [
        (33, 37, assistant.DEPTH_NOTE)
    ]
    assert assistant.deep_spans("\t" * 31 + "a\n\n[[[b") == []


def test_a_table_in_quotes_indented_between_them_reads_each_row_by_itself():
    rows = ">    > **x |\n" * 140
    assert assistant.deep_spans(f">    > a | b\n>    > -|-\n{rows}") == []
    assert assistant.deep_spans(f">    > a | b\n{rows}")


def test_a_footnote_goes_on_over_its_rows_up_to_one_after_a_blank_row():
    text = "[^1]: a\nb\n\nc\n\n" + "\t" * 32 + "x"
    assert assistant.deep_spans(text) == [
        (0, 11, assistant.FOOTNOTE_NOTE),
        (14, len(text), assistant.DEPTH_NOTE),
    ]


def test_shallow_takes_out_fenced_code_of_either_fence():
    for fence in ("```", "~~~"):
        text = f"{fence}\n" + "\t" * 32 + f"a\n{fence}"
        assert not assistant.counted_shallow(text)
        assert assistant.shallow(text), fence
    # A fence of `~` may have a backtick in its info, one of backticks not.
    assert assistant.shallow("~~~ a`b\n" + "\t" * 32 + "a\n~~~")
    assert not assistant.shallow("``` a`b\n" + "\t" * 32 + "a\n```")


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [("<!-- a --> b c d e", 0, 10), ("<!-- a", 0, 6), ("a <? b ?> c", 2, 9)],
)
def test_where_markup_ends_for_the_depth(text, start, end):
    assert assistant.Depth(text).markup_end(start) == end


@pytest.mark.parametrize("comments", [True, False])
@pytest.mark.parametrize("fenced", [True, False])
@pytest.mark.parametrize("inner", assistant.CONTENT_KINDS)
@pytest.mark.parametrize("foreign", [True, False])
def test_where_the_reading_of_the_tags_takes_its_next_step(
    comments, fenced, inner, foreign
):
    """What each search of the reading of the tags stops at, by the kind of each
    stop: tags that end on their row are no stop, unless they may end or start
    content; nor is markup that ends on its row in a text without fenced code."""
    starts = assistant.tag_starts(comments, fenced, inner, foreign)
    expected = {
        "<!-- x": "comment" if comments else None,
        "<!x>": "markup" if fenced else None,
        "<?x?>": "markup" if fenced else None,
        "<!x\ny>": "markup",
        "</ b>": "markup",
        "<b>": None,
        "<b x": "tag",
        "<svg>": "inner" if inner else "foreign",
        "</svg>": "inner" if inner else "foreign" if foreign else None,
        "<br>": "void" if foreign or inner == "void" else None,
        "<video>": "inner" if inner == "hidden" else "hidden",
        "</rp>": "inner" if inner == "hidden" else None,
        "<div>": "inner" if inner == "hidden" else None,
    }
    for text, kind in expected.items():
        found = starts.match(text)
        assert (found and (found.lastgroup or "tag")) == kind, text


@pytest.mark.parametrize(
    ("text", "start", "end", "own"),
    [
        ("a\n\n<b>\nc", 3, 6, True),
        ("a\n\n   <b>", 6, 9, True),
        ("a\n\n<b> ", 3, 6, True),
        ("\n\n<b>", 2, 5, True),
        ("\n \n<b>", 3, 6, True),
        ("\r\na\n\n<b>", 5, 8, True),
        # No blank row above, or none at all, or text before or after the tag on
        # its row, or four blanks before it, which make code.
        ("a\n<b>", 2, 5, False),
        ("a\r\n<b>\r\n", 3, 6, False),
        ("a \n<b>", 3, 6, False),
        ("aX\n<b>", 3, 6, False),
        ("a\nX\n<b>", 4, 7, False),
        ("\n<b>\n", 1, 4, False),
        ("\n\nX<b>", 3, 6, False),
        ("a\n\n<b> x", 3, 6, False),
        ("a\n\n    <b>", 7, 10, False),
    ],
)
def test_a_tag_on_a_row_of_its_own_after_a_blank_row(text, start, end, own):
    assert assistant.own_row(text, start, end) is own


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("`x`", [(0, 3)]),
        # A `<` may start a tag or an autolink that holds the backtick, a `|` may
        # cut the span into cells: no span is sure up to the next blank row.
        ("<b `x`", []),
        ("<b\n`x`", []),
        ("a <b `x`\n`y`", []),
        ("`a|b`\n`y`", []),
        ("a <b\n\f\n`x`", []),
        ("a <b\nX\n`x`", []),
        ("a <b\n\n`x`", [(6, 9)]),
        ("<b\n\n`x`", [(4, 7)]),
        # Fenced code from its fence row to the closing fence, after which a span
        # counts again, whatever the code held.
        ("```\na\n```\n`x`", [(3, 9), (10, 13)]),
        ("```\n<\n```\n`x`", [(3, 9), (10, 13)]),
        ("```\n\na\n```", [(3, 10)]),
        # A fence of a quote may open code whose language follows.
        ("> ```\n`x`", []),
    ],
)
def test_the_parts_that_github_surely_shows_as_code(text, parts):
    assert assistant.code_parts(text) == parts


@pytest.mark.parametrize(
    ("row", "closes"),
    [
        ("```", True),
        ("  ```", True),
        ("   ```", True),
        ("````", True),
        ("```  ", True),
        # Four blanks make it code, a tab too; and a fence closes with nothing
        # but blanks after it.
        ("    ```", False),
        ("\t```", False),
        ("X```", False),
        ("``", False),
        ("```x", False),
        ("```X", False),
        ("```\f", False),
    ],
)
def test_the_fence_that_closes_fenced_code(row, closes):
    text = f"```\na\n{row}"
    assert assistant.code_parts(text) == ([(3, len(text))] if closes else [])
    assert assistant.fenced(["```", "a", row, "b"]) == [True, True, True, not closes]
    assert assistant.fenced(["a"]) == [False]
