"""Tables, fenced code, drawings and math, and what GitHub shows of each."""

import dataclasses

import pytest

import issue_assistant as assistant
from scenes import DEEP, DEEP_QUOTE, GERMAN_REPORT, INFO
from support import FakeGitHub, make_issue


@pytest.mark.parametrize(
    ("mark", "blanks", "fit"),
    [
        # At the start of a row, four blanks make indented code.
        ("", "", True),
        ("", "   ", True),
        ("", "    ", False),
        # After a `>`, one of the blanks belongs to the mark.
        (">", "", True),
        (">", "    ", True),
        (">", "     ", False),
        # A list mark needs a blank, and five make the rest indented code.
        ("-", "", False),
        ("-", " ", True),
        ("-", "    ", True),
        ("-", "     ", False),
    ],
)
def test_the_blanks_after_a_mark_that_leave_its_text_outside_code(mark, blanks, fit):
    assert assistant.blanks_fit(mark, blanks) is fit


@pytest.mark.parametrize(
    ("text", "listed", "found"),
    [
        ("```\na\n```\nb", False, (9, True)),
        ("```\na\n   ```\nb", False, (12, True)),
        # A shorter fence, one of the other character and one indented as code
        # close nothing, and fenced code that no fence closes ends with the text.
        ("```\n``\n```\nb", False, (10, True)),
        ("~~~\na\n```\n~~~~\nb", False, (14, True)),
        ("```\na\n    ```\nb", False, (15, True)),
        ("```\na", False, (5, True)),
        # A fence after blanks in a list item, or after a tab, may close it or
        # not: the code surely ends before it.
        ("```\na\n  ```\nb", True, (6, False)),
        ("```\na\n\t```\nb", False, (6, False)),
    ],
)
def test_the_row_of_a_fence_that_closes_code_of_no_marks(text, listed, found):
    assert assistant.closing_row(text, 3, text[:3], listed) == found


@pytest.mark.parametrize(
    ("text", "state", "taken"),
    [
        # In markup read as a comment, only a `>` ends it, the first one too.
        ("x>y", "!", (2, ">")),
        (">y", "!", (1, ">")),
        ("xy", "!", (2, "!")),
        # A quoted value ends at its own quote, the first one, and the tag goes on
        # between attributes, or ends at its `>`.
        ('"y', '"', (2, "")),
        ('x"y', '"', (3, "")),
        ('x"a="y', '"', (6, '"')),
        ('x" b>', '"', (5, ">")),
        ("x' b>", "'", (5, ">")),
        # A value after a `=` on the row before, quoted or not.
        ("x y", "=", (3, "")),
        ('"x>" b>', "=", (7, ">")),
        ("x>", "=", (2, ">")),
        # A row that ends after a `=` leaves the value to the next.
        ("a=", "", (2, "=")),
        ("a= ", "", (3, "=")),
        ("a b", "", (3, "")),
        ('a="x>" b>', "", (9, ">")),
        ("a=x b>", "", (6, ">")),
    ],
)
def test_how_far_a_row_takes_a_tag(text, state, taken):
    assert assistant.tag_row(text, 0, len(text), state) == taken


def test_a_value_of_a_tag_ends_with_its_row():
    assert assistant.tag_row("x yz", 0, 1, "=") == (1, "")


@pytest.mark.parametrize(
    ("text", "closed"),
    [
        (">a", 0),
        ("a>", 1),
        ("a", -1),
        # The mark of a quote at the start of a later row is no end of a tag.
        ("a\n> b>", 5),
        ("\n> a>", 4),
        ("a\nb\n> c>", 7),
        ("a\rb\r> c>", 7),
    ],
)
def test_the_first_close_of_a_tag(text, closed):
    assert assistant.first_close(text, 0) == closed


@pytest.mark.parametrize("dollar", ["$", "&#36;", "&dollar;"])
def test_math_is_found_between_dollar_signs_written_as_entities(dollar):
    """GitHub reads the entities of a dollar sign as one, so the quick look for
    math must not pass over a text that holds no `$`."""
    text = rf"{dollar}\sqrt{{x}}{dollar} a"
    math = [(0, len(text) - 2, assistant.MATH_NOTE)]
    assert assistant.structures_of(text).hidden() == math
    assert assistant.math_between(text, [(0, len(text))]) == math


def test_the_math_of_parts_of_a_text_is_found_where_each_part_stands():
    text = r"a  $\sqrt{x}$ c"
    spans = [(0, 1), (1, 2), (2, len(text))]
    assert assistant.math_between(text, spans) == [(3, 13, assistant.MATH_NOTE)]
    # All three kinds of dollar signs in one text.
    text = r"$\sqrt{x}$ &#36; &dollar;"
    assert assistant.math_between(text, [(0, len(text))]) == [
        (0, 10, assistant.MATH_NOTE)
    ]


@pytest.mark.parametrize(
    ("text", "before", "after", "pieces"),
    [
        ("a $x$ b", " ", " ", ["a ", "$", "x", "$", " b"]),
        # A dollar sign after a letter closes math only where one opened it, or
        # where code before the text may hold the start of the math.
        ("a$ b", " ", " ", ["a$ b"]),
        ("a$ b", "`", " ", ["a", "$", " b"]),
        # One before a letter opens math that code after the text may close, but
        # only on the last row.
        ("$x", " ", "`", ["", "$", "x"]),
        ("a\n$x\nb", " ", "`", ["a\n$x\nb"]),
    ],
)
def test_the_dollar_signs_that_could_open_or_close_math(text, before, after, pieces):
    assert assistant.math_signs(text, before, after) == pieces


@pytest.mark.parametrize(
    ("row", "pipes"),
    [
        ("a||b", [1, 2]),
        ("|a|b|", [2]),
        # A pipe after a backslash splits nothing, and the reading goes on.
        ("a\\|b|c", [4]),
    ],
)
def test_the_pipes_that_split_a_row_into_cells(row, pipes):
    assert assistant.splits(row, 0, len(row)) == pipes


@pytest.mark.parametrize(
    ("marks", "columns"),
    [("> >  ", 1), (">", 0), (">   ", 2), ("  ", 2), (">\t", 2)],
)
def test_the_columns_of_the_blanks_after_the_last_quote_mark(marks, columns):
    assert assistant.indent(marks) == columns


@pytest.mark.parametrize(
    ("tag", "closes"),
    [
        ("<a/>", True),
        ('<a x="y"/>', True),
        ("<a x=y />", True),
        # A `/` at the end of an unquoted value, or right after a `=`, is part of
        # the value.
        ("<a x=y/>", False),
        ("<a x=/>", False),
        ("<a x= />", False),
        ("<a>", False),
    ],
)
def test_a_start_tag_that_closes_itself(tag, closes):
    assert assistant.closes_itself(tag) is closes


def test_the_content_of_a_hidden_element_takes_in_the_spans_that_start_in_it():
    rows = assistant.HtmlRows("")
    spans = [(0, 2), (5, 9), (7, 8)]
    assistant.tags.close(spans, 5, 6, rows)
    assert spans == [(0, 2), (5, 9)]
    assert rows.hidden == {5}


def test_every_ampersand_of_code_is_guarded():
    text, guard = assistant.patterns.guarded("a `&x&y` & b")
    assert (text, guard) == ("a `\ue000x\ue000y` & b", "\ue000")
    text, _ = assistant.patterns.guarded("`&x&y&z`")
    assert text == "`\ue000x\ue000y\ue000z`"


@pytest.mark.parametrize(
    ("text", "close"),
    [
        # At the start of the text, nothing comes before; the end of the text
        # isn't before it.
        ("-->a-", 0),
        ("--->", -1),
        ("--->a-->b--->", 5),
    ],
)
def test_an_inline_comment_ends_at_the_first_close_without_a_dash_before(text, close):
    assert assistant.patterns.plain_comment_close(text, 0) == close


@pytest.mark.parametrize(
    ("reference", "rest"),
    [
        ("&shy;", ""),
        ("&#xAD;", ""),
        ("&#173;", ""),
        # HTML reads `&shy` of a name that it doesn't know, and the rest stays.
        ("&shyx;", "x;"),
        ("&amp;", None),
        ("&#x10FFFF;", None),
        ("&#x110000;", None),
    ],
)
def test_what_stays_of_a_reference_of_an_invisible_character(reference, rest):
    assert assistant.hidden_rest(assistant.REFERENCE.search(reference)) == rest


@pytest.mark.parametrize(
    ("reference", "characters"),
    [
        ("&#x41;", "A"),
        ("&#00000065;", "A"),
        ("&#000000065;", None),
        # Tabs and line breaks, the latter as spaces; no other control character.
        ("&#9;", "\t"),
        ("&#10;", " "),
        ("&#13;", " "),
        ("&#x7F;", None),
        ("&#x9F;", None),
        ("&#xA0;", "\xa0"),
        # The last character, and no surrogate.
        ("&#x10FFFF;", "\U0010ffff"),
        ("&#xD7FF;", "퟿"),
        ("&#xDFFF;", None),
    ],
)
def test_the_characters_of_a_reference_in_markdown(reference, characters):
    found = assistant.REFERENCE.search(reference)
    assert assistant.markdown_characters(found) == characters


def test_the_references_of_invisible_characters_go_and_are_counted():
    for decode in (False, True):
        assert assistant.without_references("a&#x200B;b&#x200B;c", decode) == ("abc", 2)
    # Each way of writing a reference is read for itself.
    assert assistant.without_references("&#x200B;&#x41;", True) == ("A", 1)
    # A character that could make a block of a row stays as it is written at the
    # start of a row, also after a carriage return.
    assert assistant.without_references("x\r&#35;# T", True) == ("x\r&#35;# T", 0)
    assert assistant.without_references("a &#35;# T", True) == ("a ## T", 0)


@pytest.mark.parametrize(
    ("text", "end"),
    [
        ("<!-- a\nb -->c\nd", 13),
        ("<!-- a", 6),
        ("<?a\nb?>c\nd", 8),
        ("<!x\ny>\nz", 6),
        ("<div>\na\n\nb", 8),
        # A block of a tag in quotes ends at a row of no more quotes and nothing
        # else, read for three quotes at most.
        ("> <div>\n> a\n>\nb", 12),
        ("> <div>\n> >\nb", 13),
        ("> > > <div>\n> > >\nb", 12),
        ("> > > > <div>\n> > >\nb", 14),
        ("> > > > <div>\n> > > >\nb", 23),
    ],
)
def test_where_an_html_block_ends(text, end):
    row = assistant.HTML_ROW.match(text)
    assert assistant.block_end(text, row, assistant.Searches(text)) == end


@pytest.mark.parametrize(
    ("text", "start"),
    [
        ("| a |\n|---|\n| b | c |", 16),
        ("   | a |\n   |---|\n   | b | c |", 25),
        ("> | a |\n> |---|\n> | b | c |", 22),
        ("a\n| a |\n|---|\n| b | c |", 18),
        # In a list item, its rows are indented as its content.
        ("- x\n\n    | a |\n    |---|\n    | b | c |", 33),
        # Four columns make indented code, after a quote too; a heading is no
        # header, and each row of its own list item is no table.
        ("    | a |\n    |---|\n    | b | c |", None),
        (">     | a |\n>     |---|\n>     | b | c |", None),
        ("# a\n|---|\n| b | c |", None),
        ("- | a |\n- |---|\n- | b | c |", None),
    ],
)
def test_the_cells_beyond_the_header_of_a_table(text, start):
    note = assistant.TABLE_NOTE
    hidden = [] if start is None else [(start, start + 5, note)]
    assert assistant.structures_of(text).hidden() == hidden


@pytest.mark.parametrize("name", ["rt", "rb", "rtc"])
def test_a_tag_of_ruby_ends_the_hidden_brackets_before_it(name):
    """HTML's parser closes an open `<rp>` at the start tag of another part of the
    ruby, so the page shows what follows; another `<rp>` hides its own content."""
    text = f"<ruby>a<rp>(<{name}>b</{name}></ruby> c"
    assert assistant.shown_html(text) == ("ab c", False)
    assert assistant.shown_html("<ruby>a<rp>(<rp>x</ruby> c") == ("a c", False)


@pytest.mark.parametrize(
    ("text", "math"),
    [
        ("$x$", [((0, 3), (1, 2))]),
        ("$$x$$", [((0, 5), (2, 3))]),
        ("$x$ $y$", [((0, 3), (1, 2)), ((4, 7), (5, 6))]),
        ("$$x$$ $$y$$", [((0, 5), (2, 3)), ((6, 11), (8, 9))]),
        ("$$x$ $y$$", [((0, 9), (2, 7))]),
        ("$xX$", [((0, 4), (1, 3))]),
        ("$Xx$", [((0, 4), (1, 3))]),
        # A code span may stand between the signs, and a sign in it is none.
        ("$`x`$", [((0, 5), (1, 4))]),
        ("$x `$` y$", [((0, 9), (1, 8))]),
        # A sign before a blank opens nothing, one after a blank closes nothing,
        # and neither does one next to a letter outside the math; nor one of the
        # other kind.
        ("$ x$", []),
        ("$x $", []),
        ("a$x$", []),
        ("$x$a", []),
        ("$x$$y$$", []),
    ],
)
def test_the_math_of_a_row(text, math):
    assert assistant.inline_math(text, 0, len(text)) == math


def test_the_math_of_a_row_that_starts_inside_a_text():
    assert assistant.inline_math("b $x$", 2, 5) == [((2, 5), (3, 4))]


@pytest.mark.parametrize(
    ("text", "spans"),
    [
        ("`x`", [(0, 3)]),
        ("``x`` `y`", [(0, 5), (6, 9)]),
        ("`a``b`", [(0, 6)]),
        ("``a` b``", [(0, 8)]),
        # A backslash before a backtick escapes it, so the span starts later.
        ("\\`x` `y`", [(3, 6)]),
    ],
)
def test_the_code_spans_of_a_row(text, spans):
    assert assistant.code_spans(text, 0, len(text)) == spans


def test_a_row_goes_on_with_fenced_code_by_its_containers():
    assert assistant.code_row(" >  ", " > ") == (True, True)
    assert assistant.code_row(" >      ", " > ") == (True, False)
    assert assistant.code_row("", "> ") == (False, False)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        # In a list item, a row that starts with less than the item's blanks ends the
        # code and the item where the fence has its own list mark; a list mark
        # counts as blanks as wide as it is, so one blank is too few.
        ("- ```\n  a\nb", (10, True)),
        ("- ```\n a\nb", (6, True)),
        ("- ```\nX>", (6, True)),
        # Where the fence is only below the first list item, it may stand outside
        # the item that its blanks seem to put it in: the code may go on.
        ("- a\n  ```\nb", (10, False)),
        # So may a row that starts a quote after blanks.
        ("- ```\n >", (6, False)),
        # A blank row in the quotes of the code goes on with it, blanks after the
        # last `>` too, but a form feed is no blank.
        ("> > - ```\n> >\n> >   ```", (23, True)),
        ("> - ```\n> \n>   ```", (18, True)),
        ("> - ```\n>\f\n>   ```", (8, False)),
        # Only spaces and tabs go before and after a closing fence.
        ("- ```\n  \f```", (12, True)),
        ("- ```\n  X```", (12, True)),
        ("- ```\n  ```\f\n  a", (16, True)),
        ("- ```\n  ```X\n  a", (16, True)),
        ("- ```\n  ``` \n  a", (12, True)),
        ("- ```\n  ```\n  a", (11, True)),
        # Blanks before a closing fence in a list item, or a tab: the code surely
        # ends before it.
        ("- ```\n   ```\nb", (6, False)),
        ("> ```\n>\t```\n> a", (6, False)),
        ("- a\n```\nb\n  ```\nc", (10, False)),
        # In a quote, four blanks after the `>`, one of them the mark's, leave the
        # closing fence outside indented code; code that nothing closes ends with
        # the text.
        ("> ```\n>    ```\n> a", (14, True)),
        ("> ```\n>  ```\n> a", (12, True)),
        ("> ```\n> a", (9, True)),
    ],
)
def test_where_the_fenced_code_ends_that_a_row_opens(text, found):
    """Fences.closed: after the closing row, or before a row that the code may not
    hold, and whether the code surely ends there."""
    fences = assistant.Fences(text, assistant.HtmlRows(text))
    assert fences.closed(assistant.markup.FENCE_ROW.search(text)) == found


@pytest.mark.parametrize(
    ("text", "position", "held"),
    [
        # Up to the end of the closing row, not its line break, nor a row after it.
        ("```\na\n```\nb", 8, True),
        ("```\na\n```\nb", 9, False),
        ("```\na\n```\nb\n```", 10, False),
        # After the `>` of a quote, a second `>` four blanks on, one of them the
        # mark's, starts a quote of its own, and four blanks before a fence in a
        # quote leave it a fence; four blanks before the first mark make code.
        (">    > ```\n>    > a", 18, True),
        (">    ```\n> a", 11, True),
        ("    > ```\n    > a", 16, False),
        # A fence on the row of the label of a footnote is hard to tell.
        ("[^1]: ```\n      a\n      ```", 16, False),
    ],
)
def test_where_fenced_code_surely_holds_a_position(text, position, held):
    assert assistant.Fences(text, assistant.HtmlRows(text)).holds(position) is held


def found_structures(text):
    """The structures that structures_of finds in a text, each as its parts of the
    text, without those that it finds none of."""
    found = dataclasses.asdict(assistant.structures_of(text))
    return {
        name: sorted(text[start:end] for start, end in spans)
        if isinstance(spans, (list, set))
        else spans
        for name, spans in found.items()
        if spans and name != "deep"
    }


@pytest.mark.parametrize(
    ("text", "cells"),
    [
        # A table in a quote right after a table starts at the row that ended it.
        ("a | b\n|-|-|\nc | d | e\n> f | g\n> |-|-|\n> h | i | j", ["| e", "| j"]),
        # A delimiter row on the first row has no header, and the next one counts.
        ("|-|-|\na | b\n|-|-|\nc | d | e", ["| e"]),
        # A delimiter row of a list item below a header outside it starts no table.
        ("a\n- |-|\nb | c", []),
        # A delimiter row, or a header, indented as code starts none, and a table
        # further on still counts.
        ("a | b\n    |-|-|\nc | d | e", []),
        ("    a | b\n|-|-|\nc | d | e", []),
        ("    a | b\n    |-|-|\n\nf | g\n|-|-|\nc | d | e", ["| e"]),
        # So does one after a delimiter row of other cells than its header.
        ("a | b\n|-|-|-|\n\nf | g\n|-|-|\nc | d | e", ["| e"]),
        # A header in an HTML block starts none.
        ("<!--\na | b -->\n|-|-|\nc | d | e", []),
        # In a list item, a row is code from four columns past the delimiter row.
        ("- a | b\n  |-|-|\n  c | d | e\n    f | g | h", ["| e", "| h"]),
        ("- a | b\n  |-|-|\n  c | d | e\n      f | g | h", ["| e"]),
        # The rows of a table go on to the last one of the text, of one character
        # too, and a second table after a blank row counts as well.
        ("a | b\n|-|-|\nc | d | e\nf", ["| e"]),
        ("a | b\n|-|-|\nc | d | e\n\nf | g\n|-|-|\nh | i | j", ["| e", "| j"]),
        # A row with a tab after the `>` goes on the table, and so does the next.
        ("> a | b\n> |-|-|\n>\tc | d | e\n> f | g | h", ["| e", "| h"]),
    ],
)
def test_the_cells_beyond_the_header_of_each_table_of_a_text(text, cells):
    """Each text is as GitHub showed it (`gh api markdown`, 2026-12-06)."""
    assert found_structures(text).get("cells", []) == cells


@pytest.mark.parametrize(
    ("text", "infos"),
    [
        # A row that an HTML block surely holds shows its words, after fenced code
        # that surely ends; after a fence that the reading can't tell, the words go.
        ("```\na\n```\n<div>\n```x y\n</div>", []),
        ("```\na\n\t```\nb\n<div>\n```x y\n</div>", ["x y"]),
        # A fence of a list item below a declaration that runs over rows.
        ("<!x\n- ```a b", ["a b"]),
    ],
)
def test_the_words_of_a_fence_that_go_after_an_html_block(text, infos):
    assert found_structures(text).get("infos", []) == infos


@pytest.mark.parametrize(
    ("text", "found"),
    [
        # The source of math or of a drawing up to its closing fence, after a fence
        # on the row of the label of a footnote, which GitHub shows as it is, and
        # after a fence that a backtick in its info string makes code of a row.
        ("[^1]:```\n```math\n>", {"plain": [">"]}),
        ("```x`\n```math\na", {"plain": ["a"]}),
        ("- ```mermaid\n```math\n>", {"plain": [">"]}),
        # A tab after the `>` of the fence.
        (">\t```math\n> a", {"plain": ["> a"]}),
        (">\t```mermaid\n> a", {"drawn": ["> a"], "readable": ["> a"]}),
        ("```mermaid\na", {"drawn": ["a"], "readable": ["a"]}),
        # A drawing in a quote whose only row is its closing fence holds nothing,
        # and blanks after a closing fence leave it one.
        ("> ```mermaid\n>```", {}),
        ("```mermaid\na\n``` \nb", {"drawn": ["a"], "readable": ["a"]}),
        # Math between `$$` rows, and the math after them on the last row.
        ("$$\n$$$$", {"dollars": True, "plain": ["$$\n$$"]}),
        ("$$\na\n$$ $b$", {"dollars": True, "plain": ["$$\na\n$$", "$b$"]}),
        ("\n$$\n$$", {"dollars": True, "plain": ["$$\n$$"]}),
        ("$$\r&#36;&#36;$$", {"dollars": True, "math": ["$$\r&#36;&#36;$$"]}),
        # A dollar sign in the info string of a fence, or in math of a fence, opens
        # no other math.
        ("```$x$", {"dollars": True, "infos": ["$x$"]}),
        (">\t```math\n> $b$", {"dollars": True, "plain": ["> $b$"]}),
        (">>```math\r>>&#36;x&#36;", {"dollars": True, "math": [">>&#36;x&#36;"]}),
        (
            " >```mermaid\n>$",
            {"dollars": True, "drawn": [">$"], "readable": [">$"]},
        ),
        (
            "- ```&#36;\n&#36;x&#36;",
            {"dollars": True, "infos": ["&#36;"], "plain": ["&#36;x&#36;"]},
        ),
    ],
)
def test_the_math_and_the_drawings_of_fences_and_dollar_signs(text, found):
    assert found_structures(text) == found


@pytest.mark.parametrize(
    ("text", "titles"),
    [
        # Indented code from the first row, or after a line break of its own.
        ("\t[a](y 't')", []),
        ('\r\t[a](y "t")', []),
        ('\ta\n\t[b](c "t")', []),
        # A code span of a row holds the `](` only where it opens before it and
        # closes after it; a run of backticks that closes nothing holds nothing.
        (':````[a](b "t")\n````', [' "t"']),
        ('`[a](b "t")``', [' "t"']),
        ('``[a](b "t")`', [' "t"']),
        ('`a``[b](y "t")', [' "t"']),
        # A backtick after a backslash opens nothing, and the next one may; a code
        # span that closes before the `](` holds nothing after it.
        ('\\`[a](b "t")`', [' "t"']),
        ('\\` `[a](b "t")`', []),
        ('`a` `[b](c "t")`', []),
        # A backtick of an earlier row of the paragraph may open a code span that
        # holds the link; here, it closes on its row. One of an earlier paragraph
        # opens none.
        ("`\n`[a](y 't')`", [" 't'"]),
        ('`a`\n\n`[b](c "t")`', []),
        ('`a`\n\nx\n\n`[b](c "t")`', []),
        # A `](` right before the `](` of the title, with no blank between them, is
        # in the destination of the same link.
        ('[a ](](y "t")', [' "t"']),
        # A `]` that a link before it took, or that opens nothing, leaves no link.
        ('[a]]](y "t")', []),
        ('][a]](y "t")', []),
        ('[a](> "t")[b]](y "u")', [' "t"']),
        ('    [a](y "t")\n](y "u")', []),
    ],
)
def test_the_titles_of_links_around_code_and_brackets(text, titles):
    """Each text is as GitHub showed it (`gh api markdown`, 2026-12-06)."""
    assert found_structures(text).get("titles", []) == titles


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # A code span before the `<rp>` on its row holds nothing after it.
        ("a <ruby>b`c`<rp>(</rp>d</ruby> e", "a b`c`d e"),
        # A backtick in a section of CDATA, in a tag or in an autolink that
        # CommonMark reads first starts no code span.
        ("a <![CDATA[ `b` ]]> <video>c</video> d", "a   d"),
        ("-<![CDATA[`<video>a", "-<![CDATA[`"),
        ("a <b `x` <video>c</video> d", "a <b `x`  d"),
        ("a <http://x`y> `<video>`c</video> d", "a  ``c d"),
        ("`<<rp>a", "`<"),
        ("``<video>`a`", "``"),
        ("`a`<relative-time>b", "`a` "),
        # A start tag of an element that GitHub's parser keeps open hides the rest
        # in an HTML block, where it ignores the end tag of the video.
        ("<div>\n<video>a<div>b</video> c\n\nd", "\n"),
        # An `<rp>` ends at the next `<rp>` or `<rt>` that starts its content,
        # where a `ruby` holds it, and at its `</ruby>`, unless a `<ruby>` in it
        # opened another.
        ("<ruby>a<rp><rp>b</rp>c</ruby> d", "ac d"),
        ("x\n<ruby>a<rp><rt>b</rt>c</rp> d", "x\nabc d"),
        ("<ruby>a<rp>(<ruby>x</ruby>y</rp>z</ruby> w", "az w"),
        # Outside a ruby, an `<rp>` hides its content to its end tag or to the end.
        ("<ruby>a</ruby><rp><rt>b</rt>c</rp> d", "a d"),
        ("<rp>a</ruby>b", ""),
        # At the top of the text, an end tag alone on a row after a blank row ends
        # the content, also after a list item in it.
        ("<video>\n- a\n  \n</video>\nb", "\nb"),
        # Rows that end with a carriage return.
        ("# <video>a\rb", "# \rb"),
        ("\r><b>\r<x<video>a", "\r>\r<x"),
        # A start tag that the reading of a tag of a list item took in.
        ("- <b>\n<x<><x<video>a", "- \n<x"),
        ("- a\n <b>\n1<!x\n<relative-time>b\n", "- a\n \n1b\n"),
    ],
)
def test_what_the_hidden_elements_and_the_code_spans_before_them_show(text, shown):
    """Each text is as GitHub showed it (`gh api markdown`, 2026-12-06), but for
    `<relative-time>`, whose words GitHub's script replaces with a date."""
    assert assistant.shown_text(text)[0] == shown


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # Markup over rows of the HTML block of an instruction ends at its `>`.
        ("<?x\r>\n<!-- a", "\n"),
        (" <?\n><!-- a", ""),
        # A quoted value of a tag over the rows of an HTML block ends at its quote.
        ('<div>\n<a title="\nb>c\n">d', "\nd"),
        ('<div>\n1. <!-- --><a x=\n-\n"> b', "\n1.  b"),
        (">\n<table><b\n''", ">\n"),
        # A tag that its block doesn't end takes the block below.
        ("<div\n\n- <p", "\n- "),
    ],
)
def test_where_a_tag_or_markup_over_the_rows_of_an_html_block_ends(text, shown):
    """Each text is as GitHub showed it (`gh api markdown`, 2026-12-06)."""
    assert assistant.shown_text(text)[0] == shown


def test_every_footnote_goes_with_the_rest():
    note = assistant.FOOTNOTE_NOTE
    text = f"a[^1] b[^2]\n\n[^1]: one\n\n    more\n\nmiddle\n\n[^2]: two\n{DEEP_QUOTE}"
    assert assistant.shown_text(text)[0] == f"a[^1] b[^2]\n\n{note}middle\n\n{DEEP}"
    assert assistant.shown_text(f"[^1]: one\n[^2]: two\n\n{DEEP_QUOTE}")[0] == DEEP


# Tables, drawings and math. What GitHub shows of each text was asked of its
# renderer (`gh api -X POST markdown` with the mode gfm and a repository as context,
# 2026-11-21), and what a drawing and math show of it in a browser.
CELLS = assistant.TABLE_NOTE


DRAWING = assistant.DRAWING_NOTE


DIAGRAM = assistant.DIAGRAM_NOTE


MATH = assistant.MATH_NOTE


# GitHub drops each cell of a row beyond the cells of the table's header.
DROPPED_CELLS = [
    ("| a |\n|---|\n| b | Xyzzy |", f"| a |\n|---|\n| b {CELLS}"),
    (
        "Steps:\n\n| step | result |\n| --- | --- |\n| 1 | ok | Xyzzy |",
        f"Steps:\n\n| step | result |\n| --- | --- |\n| 1 | ok {CELLS}",
    ),
    ("a | b\n--|--\nc | d | Xyzzy", f"a | b\n--|--\nc | d {CELLS}"),
    ("> | a |\n> |---|\n> | b | Xyzzy |", f"> | a |\n> |---|\n> | b {CELLS}"),
    ("- | a |\n  |---|\n  | b | Xyzzy |", f"- | a |\n  |---|\n  | b {CELLS}"),
    (
        "x[^1]\n\n[^1]: note\n    | a |\n    |---|\n    | b | Xyzzy |",
        f"x[^1]\n\n[^1]: note\n    | a |\n    |---|\n    | b {CELLS}",
    ),
    (
        "<details>\n\n| a |\n|---|\n| b | Xyzzy |\n\n</details>",
        f"\n\n| a |\n|---|\n| b {CELLS}\n\n",
    ),
    (
        "| a |\n|---|\n| b | Xyzzy\n| c | Xyzzy",
        f"| a |\n|---|\n| b {CELLS}\n| c {CELLS}",
    ),
    # Every pipe splits a row before anything else is read of it, also in code and
    # in the value of a tag.
    ("| a |\n|---|\n| `b | Xyzzy` |", f"| a |\n|---|\n| `b {CELLS}"),
    ('| a |\n|---|\n| <span title="x|y">Xyzzy</span> |', f"| a |\n|---|\n| {CELLS}"),
    ("| a |\n|---|\n| [b|Xyzzy](https://example.com) |", f"| a |\n|---|\n| [b{CELLS}"),
    # A pipe after two backslashes splits nothing: `Xyzzy\\|Xyzzy` is one cell.
    ("| a |\n|---|\n|b|Xyzzy\\\\|Xyzzy|", f"| a |\n|---|\n|b{CELLS}"),
    ("| a |\n|---|\n| b |\tXyzzy |", f"| a |\n|---|\n| b {CELLS}"),
    # A quote in a list item, a header without pipes and a row of its own.
    (
        "1. > | a |\n   > |---|\n   > | b | Xyzzy |",
        f"1. > | a |\n   > |---|\n   > | b {CELLS}",
    ),
    ("abc\n:-:\nd | Xyzzy", f"abc\n:-:\nd {CELLS}"),
    ("zqx\nzqy | a\n--|--\nb | c | Xyzzy", f"zqx\nzqy | a\n--|--\nb | c {CELLS}"),
    # After a comment of its own row, and after a table of HTML.
    ("<!-- x -->\n| a |\n|---|\n| b | Xyzzy |", f"\n| a |\n|---|\n| b {CELLS}"),
    (
        "<table><tr><td>x</td></tr></table>\n\n| a |\n|---|\n| b | Xyzzy |",
        f"x\n\n| a |\n|---|\n| b {CELLS}",
    ),
    # A row of a tag alone is a row of the table, and a row up to three blanks in.
    (
        "| a |\n|---|\n| b | Xyzzy |\n<span>x</span>\n| c | Xyzzy |",
        f"| a |\n|---|\n| b {CELLS}\nx\n| c {CELLS}",
    ),
    (
        "| a |\n|---|\n|b|Xyzzy|\n   | c | Xyzzy |",
        f"| a |\n|---|\n|b{CELLS}\n   | c {CELLS}",
    ),
    (
        "| a |\n|---|\n| b | Xyzzy |\r\n| c | Xyzzy |",
        f"| a |\n|---|\n| b {CELLS}\r\n| c {CELLS}",
    ),
    # The header on the first row of a footnote, whose label is one of its marks,
    # in a quote and in a list item too (`gh api -X POST markdown` with the mode
    # gfm, 2026-11-22).
    (
        "x [^1]\n\n[^1]: | a |\n    |---|\n    | b | Xyzzy |",
        f"x [^1]\n\n[^1]: | a |\n    |---|\n    | b {CELLS}",
    ),
    (
        "x [^1]\n\n[^1]:\t|a|\n    |---|\n    |b|Xyzzy|",
        f"x [^1]\n\n[^1]:\t|a|\n    |---|\n    |b{CELLS}",
    ),
    (
        "> x [^1]\n>\n> [^1]: | a |\n>     |---|\n>     | b | Xyzzy |",
        f"> x [^1]\n>\n> [^1]: | a |\n>     |---|\n>     | b {CELLS}",
    ),
    (
        "- x [^1]\n\n  [^1]: | a\n      |---\n      | b | Xyzzy",
        f"- x [^1]\n\n  [^1]: | a\n      |---\n      | b {CELLS}",
    ),
    # A tab after `>` is 2 columns in, as GitHub counts it from where it stands
    # without the column of the `>`: no code (2026-11-22).
    (">| a |\n>|---|\n>\t| b | Xyzzy |", f">| a |\n>|---|\n>\t| b {CELLS}"),
    (
        "> >| a |\n> >|---|\n> >\t| b | Xyzzy |",
        f"> >| a |\n> >|---|\n> >\t| b {CELLS}",
    ),
    (">\t| a |\n>\t|---|\n>\t| b | Xyzzy |", f">\t| a |\n>\t|---|\n>\t| b {CELLS}"),
    (
        "> \t| a |\n> \t|---|\n> \t| b | Xyzzy |",
        f"> \t| a |\n> \t|---|\n> \t| b {CELLS}",
    ),
    # Below an instruction or a comment that ends on its row (2026-11-23).
    ("<?>\n| a |\n|---|\n| b | Xyzzy |", f"\n| a |\n|---|\n| b {CELLS}"),
    ("<!-->\n| a |\n|---|\n| b | Xyzzy |", f"\n| a |\n|---|\n| b {CELLS}"),
    ("<!--->\n| a |\n|---|\n| b | Xyzzy |", f"\n| a |\n|---|\n| b {CELLS}"),
]


@pytest.mark.parametrize(("text", "shown"), DROPPED_CELLS)
def test_the_engine_reads_no_cell_beyond_the_header_of_a_table(text, shown):
    assert assistant.shown_counts(text) == (shown, 0, shown.count(CELLS))


# Texts that GitHub shows whole: no table, or no cell beyond its header; and the
# rows after a table that end it.
WHOLE_TABLES = [
    "| a |\n|---|\n| b \\| shown |",
    "| a |\n|---|\n| b \\\\| shown |",
    "| a | b |\n|---|---|\n| c |",
    "> | a |\n> |---|\n> | b |\n| c | shown |",
    "| a |\n|-|-|\n| b | shown |",
    "a | b\n---\nshown",
    "    | a |\n    |---|\n    | b | shown |",
    "```\n| a |\n|---|\n| b | shown |\n```",
    "- | a |\n  |---|\n| b | shown |",
    "<div>\n| a |\n|---|\n| b | shown |\n</div>",
    # A block that only the end of its kind ends, or the end of the text.
    "<pre>\n| a |\n|---|\n| b | shown |\n</pre>",
    "<pre>\n| a |\n|---|\n| b | shown |",
    # A delimiter row without a row above, and one within a table of more cells.
    "|---|\n| a | shown |",
    "| a | b |\n|---|---|\n| c |\n|---|\n| d | shown |",
    # A row indented by four columns is code, however far in the delimiter row
    # stands, where no list item or footnote holds the table; and a delimiter row
    # less indented than the text of a footnote is none of it (2026-11-22 and 23).
    "| a |\n|---|\n\t||shown",
    "  | a |\n  |---|\n    | b | shown |",
    ">  | a |\n>  |---|\n>     | b | shown |",
    "x [^1]\n\n[^1]: | a |\n  |---|\n  | b | shown |",
]


TABLE_ENDS = ["# x | shown", "- x | shown", "2. x | shown", "***", "> x | shown"]


def test_a_table_that_github_shows_whole_stays_whole():
    for text in WHOLE_TABLES:
        assert assistant.shown_counts(text) == (assistant.strip_html(text), 0, 0)
    for end in [*TABLE_ENDS, "    | c | shown |", "```\n| c | shown |\n```"]:
        text = f"| a |\n|---|\n| b | Xyzzy |\n{end}"
        assert assistant.shown_text(text)[0] == f"| a |\n|---|\n| b {CELLS}\n{end}"
    text = "| a |\n|---|\n| b | Xyzzy |\n<div>shown</div> | shown"
    assert assistant.shown_text(text)[0] == f"| a |\n|---|\n| b {CELLS}\nshown | shown"
    # A tab before the text of a row, read alone, ends a table where it reaches
    # code and goes on in it otherwise; and HTML in fenced code starts no block.
    text = (
        "> | a |\n> |---|\n>\t| b | Xyzzy |\n>\t| c |\n> | d | Xyzzy |\n\t| e | shown |"
    )
    assert assistant.shown_text(text)[0] == (
        f"> | a |\n> |---|\n>\t| b {CELLS}\n>\t| c |\n> | d {CELLS}\n\t| e | shown |"
    )
    text = "```\n<div>\n```\n| a |\n|---|\n| b | Xyzzy | Xyzzy |"
    assert assistant.shown_text(text)[0] == f"```\n\n```\n| a |\n|---|\n| b {CELLS}"
    # Math in a cell that goes, goes with the cell.
    text = "| a |\n|---|\n| b | $x % Xyzzy$ |"
    assert assistant.shown_counts(text) == (f"| a |\n|---|\n| b {CELLS}", 0, 1)


def test_the_cells_and_the_html_go_as_either_reads_the_text():
    """Both are read from the text as it was written, and what either takes out
    goes: taken out first, a cell could take a `<!--` that hides the rest with it,
    and the HTML the pipe by which GitHub drops a cell."""
    text = "<div>\n| a |\n|---|\n| b | <!-- Xyzzy |\nXyzzy\n\nXyzzy"
    assert assistant.shown_counts(text) == ("\n| a |\n|---|\n| b | ", 0, 0)
    # GitHub reads the header as two cells, `<!--` and `x`, and drops the third.
    text = "| <!-- | x |\n|---|---|\n| b | --> shown | Xyzzy |"
    assert assistant.shown_counts(text) == (f"|  shown {CELLS}", 0, 1)
    text = "<!--\n| a |\n|---|\n| b | --> shown |\nshown"
    assert assistant.shown_counts(text) == (" shown |\nshown", 0, 0)


# What GitHub draws of a fence or a `<pre>` of the languages mermaid, geojson,
# topojson and stl, and what the engine reads of each: of a diagram what its
# drawing shows, without its comments, its title and description for screen
# readers and its tooltips; of the rest, and of a diagram that something in it
# could draw otherwise than it reads, a note in place of its source.
DRAWINGS = [
    (
        "```mermaid\ngraph TD\n%% Xyzzy\nA[Start] --> B[End]\n```",
        f"```mermaid\ngraph TD\n{DIAGRAM}\nA[Start] --> B[End]\n```",
    ),
    (
        "```mermaid\ngraph TD\naccTitle: Xyzzy\naccDescr {\nXyzzy\n}\nclick A Xyzzy\n"
        "A[shown] --> B %% Xyzzy\n```",
        f"```mermaid\ngraph TD\n{DIAGRAM}\n{DIAGRAM}\n{DIAGRAM}\nA[shown] --> B {DIAGRAM}"
        "\n```",
    ),
    ("```mermaid\ngraph TD\naccDescr {\nXyzzy", f"```mermaid\ngraph TD\n{DIAGRAM}"),
    (
        "```mermaid\ngraph TD\nstyle A color:#fff0\nA[Xyzzy]\n```",
        f"```mermaid\n{DRAWING}\n```",
    ),
    (
        "```mermaid\n%%{init: {'theme': 'dark'}}%%\ngraph TD\nA[Xyzzy]\n```",
        f"```mermaid\n{DRAWING}\n```",
    ),
    ("```stl\nsolid Xyzzy\nendsolid Xyzzy\n```", f"```stl\n{DRAWING}\n```"),
    ('```geojson\n{"note": "Xyzzy"}\n```', f"```geojson\n{DRAWING}\n```"),
    (
        '```topojson\n{"Xyzzy": 1}\n```\n\nshown',
        f"```topojson\n{DRAWING}\n```\n\nshown",
    ),
    # Any fence, after a blank, with words after the language, written with an
    # entity, unclosed, and in a quote or a list item. The words after the language
    # go as on any fence, and so does a language written with an entity, which is
    # no plain word (info_cut).
    ("~~~~ geojson foo\nXyzzy\n~~~~", f"~~~~ geojson{INFO}\n{DRAWING}\n~~~~"),
    ("```&#115;tl\nXyzzy\n```", f"```{INFO}\n{DRAWING}\n```"),
    ("> ```stl\n> Xyzzy\n\nshown", f"> ```stl\n{DRAWING}\n\nshown"),
    (
        '- ```geojson\n  {"Xyzzy": 1}\n  ```\n\nshown',
        f"- ```geojson\n{DRAWING}\n  ```\n\nshown",
    ),
    (
        '<pre lang="mermaid">graph TD\n%% Xyzzy\nA-->B</pre>\n\nshown',
        f"{DRAWING}\n\nshown",
    ),
    ("<pre lang=mermaid>graph TD\nA[Xyzzy]\n\nXyzzy", DRAWING),
    ("x <pre lang='geojson'>Xyzzy</pre> shown", f"x {DRAWING} shown"),
    # Its end as HTML reads it: not in a comment, nor in a quoted value, and the end
    # of a `<pre>` within it.
    ('<pre lang="mermaid"><!-- </pre> -->Xyzzy</pre>shown', f"{DRAWING}shown"),
    (
        '<pre lang="mermaid"><span title="</pre>">Xyzzy</span></pre>shown',
        f"{DRAWING}shown",
    ),
    ('<pre lang="mermaid"><pre>Xyzzy</pre>Xyzzy</pre>shown', f"{DRAWING}shown"),
    ('<PRE LANG="&#109;ermaid"\n>Xyzzy', DRAWING),
    ("<pre lang=stl>Xyzzy<b", DRAWING),
    ("<pre lang=stl>Xyzzy<!--", DRAWING),
    ("<pre lang=mermaid>Xyzzy\n<pre lang=mermaid>Xyzzy", DRAWING),
    ("<pre lang=Mermaid>shown</pre> <pre lang=stl></pre>shown", "shown shown"),
    # Where it is hard to tell how far the fence reaches, after a tab in a list
    # item: up to a fence that could close it.
    ("- ```stl\n\tXyzzy\n  ```\nshown", f"- ```stl\n{DRAWING}\n  ```\nshown"),
    ("- ```stl\n\tXyzzy\n\nXyzzy", f"- ```stl\n{DRAWING}"),
    ("- ```stl\n\tXyzzy\n  ~~~\n  ```\nshown", f"- ```stl\n{DRAWING}\n  ```\nshown"),
    (
        "x[^1]\n\n[^1]: note\n\n    ```stl\n    Xyzzy\n    ```\nshown",
        f"x[^1]\n\n[^1]: note\n\n    ```stl\n{DRAWING}\n    ```\nshown",
    ),
    # A `<!-->` or a `<!--->` before a drawing, also inline, and in it, ends at
    # once (2026-11-23).
    (
        '<!-->\n<pre lang="mermaid">\ngraph TD\n%% Xyzzy\nA---B\n</pre>',
        f"\n{DRAWING}",
    ),
    ('x <!--> y\n\n<pre lang="mermaid">\n%% Xyzzy\n</pre>', f"x  y\n\n{DRAWING}"),
    ('<pre lang="mermaid">\n<!-->\nXyzzy</pre>\n\nshown', f"{DRAWING}\n\nshown"),
    ('<pre lang="mermaid">\n<!--->\nXyzzy</pre>\n\nshown', f"{DRAWING}\n\nshown"),
]


@pytest.mark.parametrize(("text", "shown"), DRAWINGS)
def test_the_engine_reads_of_a_drawing_what_the_page_shows(text, shown):
    count = shown.count(DRAWING) + shown.count(DIAGRAM) + shown.count(INFO)
    assert assistant.shown_counts(text) == (shown, 0, count)


# Code that GitHub shows as it is: of another language, of a capital M, indented,
# and a fence of mermaid within longer code.
SHOWN_CODE = [
    "```Mermaid\ngraph TD\n%% shown\n```",
    "    ```mermaid\n    %% shown\n    ```",
    "````text\n```mermaid\n%% shown\n```\n````",
    '<pre lang="Mermaid">shown</pre>',
    "<details><summary>Log</summary>shown</details>",
    # A backtick after a fence of backticks makes it none, and a drawn fence that
    # holds nothing shows nothing to take out.
    "```mermaid `x`\n%% shown\n```",
    "```stl\n\n```",
    "```stl\n```\nshown",
    "```stl",
    "> ```mermaid\n> A[shown]\n\nshown",
    # GitHub shows a fence on the row of the label of a footnote as code.
    "x[^1]\n\n[^1]: ```mermaid\n    %% shown\n    ```",
]


def test_code_that_github_shows_as_it_is_stays():
    for text in SHOWN_CODE:
        assert assistant.shown_counts(text) == (assistant.strip_html(text), 0, 0)
    # GitHub highlights `mermaid,foo` as code of mermaid and shows no `,foo`; after
    # an invisible character, or as a word after a backslash, it is no word of
    # CODE_LANGUAGES, and the info string goes. The code stays.
    for text, shown in (
        ("```mermaid,foo\n%% shown\n```", f"```mermaid{INFO}\n%% shown\n```"),
        ("```mer\u200bmaid\n%% shown\n```", f"```{INFO}\n%% shown\n```"),
        ("```\\mermaid\n%% shown\n```", f"```{INFO}\n%% shown\n```"),
    ):
        assert assistant.shown_counts(text) == (shown, 0, 1)
    # A `<pre>` in fenced code, or in a comment, starts nothing; one that no `>`
    # ends is no tag.
    assert assistant.shown_text("```\n<pre lang=mermaid>\n```\nshown")[0] == (
        "```\n\n```\nshown"
    )
    assert assistant.shown_text("<!-- <pre lang=mermaid> -->shown")[0] == "shown"
    assert assistant.shown_text("<!-- <pre lang=mermaid>")[0] == ""
    assert assistant.shown_counts('<pre lang="mermaid" x="y"') == ("", 0, 0)


# What the engine reads of an info string: a plain word of CODE_LANGUAGES, or the
# part before its comma, and nothing after it; nothing of another word.
INFO_CUTS = [
    ("", ""),
    ("python", "python"),
    (" python \t", " python \t"),
    ("python words after it", "python"),
    ("python\twords", "python"),
    ("Python,x", "Python"),
    ("python, x", "python"),
    ("python,", "python"),
    ("c++ x", "c++"),
    ("math\tx", "math"),
    ("x", ""),
    ("x,python", ""),
    (",python", ""),
    ("python{x}", ""),
    ("python:x", ""),
    ("py&#116;hon", ""),
    ("python&#32;x", ""),
    ("python&#44;x", ""),
    ("\\python", ""),
    ("python\\ x", ""),
    ("python\u00a0x", ""),
    # The Kelvin sign is a `k` in small letters, and no plain word.
    ("\u212a", ""),
]


@pytest.mark.parametrize(("info", "kept"), INFO_CUTS)
def test_the_engine_reads_of_an_info_string_a_plain_language_alone(info, kept):
    assert info[: assistant.info_cut(info)] == kept


def test_the_languages_of_fences_are_plain_words():
    """The words that GitHub draws, math, and the first words of the fences of 3,000
    texts of issues of the maintainer's repositories are languages, and so are those
    that GitHub highlights beyond them, such as `dockerfile`, `rust` and
    `powershell`; each is a word in small letters of ASCII without anything at which
    info_cut cuts or which GitHub reads as an entity or an escape."""
    languages = assistant.CODE_LANGUAGES
    assert {*assistant.DRAWN, "math"} <= languages
    corpus = "python php text sh yaml toml json js bash console markdown xml ts jsonl"
    assert {*corpus.split(), "diff", "dockerfile", "rust", "powershell"} <= languages
    for word in languages:
        assert word and word.isascii() and word == word.lower(), word
        assert not set(word) & set(" \t,&\\`~"), word
    # Sorted and once each, so that a new list of Linguist shows what changed.
    words = assistant.LINGUIST_WORDS.split()
    assert words == sorted(set(words))
    assert {*words, "math"} == languages


def test_what_the_assistant_decides_reads_no_word_of_a_fence_that_github_hides(config):
    """The search, the language, the area and a denial of closing read the info
    string of a fence as the page shows it: not at all."""
    fenced = "It crashes.\n\n```python ZqhiddenError ECONNZQ\nprint(1)\n```\n"
    shown = "It crashes.\n\n```python\nprint(1)\n```\n"
    terms = assistant.search_terms(make_issue(body=fenced))
    assert terms == assistant.search_terms(make_issue(body=shown))
    assert "zqhiddenerror" not in terms
    german = " ".join([*GERMAN_REPORT.split()] * 3)
    english = "It crashes on start, and I don't know why."
    body = f"{english}\n\n```text {german}\nlog\n```\n"
    assert assistant.issue_language(make_issue(body=body), []) == "en"
    # The page shows a block of js that holds the rest of the text.
    area = "### Area\n\n```js, Live card\n\n### Version\n\n1.9.0"
    assert assistant.form_labels(make_issue(body=area), config) == []
    denial = "Fixes #12\n\n```sh this does not fix #12\nmake\n```\n"
    assert not assistant.denies_closing(denial, "owner/project", 12)
    # A box in an info string ticks nothing, as before.
    box = "```text - [x] Don't let the AI assistant read this issue.\nx\n```\n"
    assert not assistant.box_ticked(box, config)


def test_what_the_assistant_decides_reads_nothing_hidden_below_a_short_block(config):
    """`<?>`, `<!-->` and `<!--->` end their HTML block on their own row, and the
    page reads the rows below as Markdown: the search, the language, the area and a
    denial of closing read of them what the page shows, also of a drawing after an
    inline `<!-->` (`gh api -X POST markdown` with the mode gfm, 2026-11-23)."""
    shown = assistant.search_terms(make_issue(body="It crashes."))
    hidden = "ZqhiddenError ECONNZQ"
    for body in (
        f"It crashes.\n\n<?>\n```python {hidden}\nprint(1)\n```",
        f"It crashes.\n\n<!-->\n[{hidden}]: https://example.com",
        f"It crashes.\n\n<!--->\n| a |\n|---|\n| b | {hidden} |",
        f'It crashes. <!-->\n\n<pre lang="mermaid">\n%% {hidden}\n</pre>',
    ):
        assert assistant.search_terms(make_issue(body=body)) == shown, body
    german = " ".join([*GERMAN_REPORT.split()] * 3)
    english = "It crashes on start, and I don't know why."
    body = f"{english}\n\n<?>\n```text {german}\nlog\n```\n"
    assert assistant.issue_language(make_issue(body=body), []) == "en"
    area = "### Area\n\n<?>\n```js, Live card\n\n### Version\n\n1.9.0"
    assert assistant.form_labels(make_issue(body=area), config) == []
    for denial in (
        "Fixes #12\n\n<?>\n```sh this does not fix #12\nmake\n```",
        "Fixes #12\n\n<!-->\n[this does not fix #12]: https://example.com",
    ):
        assert not assistant.denies_closing(denial, "owner/project", 12), denial


def test_what_the_assistant_decides_reads_nothing_hidden_after_a_short_comment(config):
    """`<!-->` and `<!--->` are whole comments: a later `-->` in a value of a tag or
    in what a `video` holds ends no comment, and the search, the language, the area
    and a denial of closing read nothing of it (`gh api -X POST markdown` with the
    mode gfm, 2026-11-23)."""
    shown = assistant.search_terms(make_issue(body="It crashes. log"))
    for body in (
        'It crashes. <!--> <a title="-->ZqhiddenError ECONNZQ">log</a>',
        "It crashes. <!---> <video>-->ZqhiddenError ECONNZQ</video> log",
    ):
        assert assistant.search_terms(make_issue(body=body)) == shown, body
    german = " ".join([*GERMAN_REPORT.split()] * 3)
    body = f'It breaks when I open the page. <!--> <a title="-->{german}">log</a>'
    assert assistant.issue_language(make_issue(body=body), []) == "en"
    area = "### Area\n\n<!--> <video>-->Live card</video>\n\n### Version\n\n1.9.0"
    assert assistant.form_labels(make_issue(body=area), config) == []
    denial = 'Fixes #12 <!--> <a title="-->this does not fix #12">x</a>'
    assert not assistant.denies_closing(denial, "owner/project", 12)


def test_a_table_in_fenced_code_stays_after_a_fence_that_is_hard_to_tell():
    """The fenced code found before the reading of the fences stops holds its rows:
    GitHub shows the rows of a table in it as they are, also when a fence that an
    HTML block may hold comes after it (`gh api -X POST markdown`, 2026-11-22)."""
    text = "```\n| a |\n|---|\n| b | Xyzzy |\n```\n\n<div>\n```mermaid\nx\n```\n"
    assert assistant.shown_counts(text) == (assistant.strip_html(text), 0, 0)


# Math whose TeX can draw text as nothing: a colour, a comment, a label, a tag, an
# entity of a backslash. Only math without a backslash, a `%` and an `&` stays.
HIDING_MATH = [
    ("Before $\\color{transparent}\\text{Xyzzy}$ after", f"Before {MATH} after"),
    ("$\\textcolor{transparent}{\\text{Xyzzy}}$", MATH),
    ("$x % Xyzzy$", MATH),
    ("$$\nx % Xyzzy\n$$\n\nshown", f"{MATH}\n\nshown"),
    ("$50\\% Xyzzy$", MATH),
    ("$$x\\label{Xyzzy}$$ and $x\\tag{Xyzzy}$", f"{MATH} and {MATH}"),
    ("$&#92;color{transparent}&#92;text{Xyzzy}$", MATH),
    ("$\\color{white}\\text{Xyzzy}$", MATH),
    ("```math\nx % Xyzzy\n```", f"```math\n{MATH}\n```"),
    ("~~~ math foo\nx % Xyzzy\n~~~", f"~~~ math{INFO}\n{MATH}\n~~~"),
    # Every form of the dollar signs, and code between them.
    ("\\$x % Xyzzy\\$ and &#36;y % Xyzzy&#36;", f"{MATH} and {MATH}"),
    ("&#x24;x % Xyzzy&#x24; &dollar;y % Xyzzy&dollar;", f"{MATH} {MATH}"),
    (
        "$`\\color{red}Xyzzy`$ and `$\\color{red}shown$`",
        f"{MATH} and `$\\color{{red}}shown$`",
    ),
    # A backtick that no other of its length closes opens no code, and GitHub draws
    # the math around it (`gh api -X POST markdown`, 2026-11-22).
    ("$x ` % Xyzzy$", MATH),
    # In list items, quotes, headings and table cells.
    (
        "- $x % Xyzzy$\n\n> $y % Xyzzy$\n\n# $z % Xyzzy$",
        f"- {MATH}\n\n> {MATH}\n\n# {MATH}",
    ),
    ("| a |\n|---|\n| $x % Xyzzy$ |", f"| a |\n|---|\n| {MATH} |"),
    # Math of its own after display math on the row of its end.
    ("$$\nx\n$$ and $\\color{red}Xyzzy$", f"$$\nx\n$$ and {MATH}"),
    # A comment over rows joins two rows into math.
    ("a $x <!--\n-->\\color{transparent}\\text{Xyzzy}$ b", f"a {MATH} b"),
]


@pytest.mark.parametrize(("text", "shown"), HIDING_MATH)
def test_the_engine_reads_no_math_that_could_hide_text(text, shown):
    count = shown.count(MATH) + shown.count(INFO)
    assert assistant.shown_counts(text) == (shown, 0, count)


# What GitHub shows as text, and math that shows all of its source.
SHOWN_DOLLARS = [
    "it costs $5 and $6, 20 % off",
    "$HOME and ${{ x % y }} in `$x % y$`",
    "$ x % y $ and $x % y $",
    "a $x % y\nz$ b",
    "a$x % y$b and $x % y$5",
    "[$x % y$](https://example.com)",
    "```Math\nx % y\n```",
    "$x$ and $$y$$ and $`z`$",
    "$$\nx % y\n\nz",
    "a $x\\$ y % z$",
]


def test_dollars_that_github_shows_as_text_stay():
    for text in SHOWN_DOLLARS[:-1]:
        assert assistant.shown_counts(text) == (text, 0, 0), text
    # `$x\$` is math of its own, and the rest of the row text.
    assert assistant.shown_counts(SHOWN_DOLLARS[-1]) == (SHOWN_DOLLARS[-1], 0, 0)


def test_the_parts_that_github_doesn_t_show_as_written_are_counted(
    config, root, capsys
):
    text = "| a |\n|---|\n| b | Xyzzy |\n\n$x % Xyzzy$"
    github = FakeGitHub(config, make_issue(body=text), make_issue(7, body=text))
    assistant.write_context(github, 12, "triage", config)
    for path in (root / ".issue-assistant").rglob("*.*"):
        assert "Xyzzy" not in path.read_text("utf-8")
    assert capsys.readouterr().out == (
        "::notice::Removed 4 parts that GitHub doesn't show as they are written, "
        "cells beyond the header of a table, words of the row that opens fenced "
        "code, the source of a drawing and math, from the texts for the engine: 2 "
        "from issue #12, 2 from other issues and "
        "discussions.\n"
    )


@pytest.mark.parametrize(
    ("text", "end"),
    [
        # Only a fence of the same character closes, and one with no words after it.
        ("```\n~~~~\nx\n```\ny", 14),
        ("```\n```x\n```\ny", 12),
        ("```\nx", 5),
    ],
)
def test_fenced_code_ends_at_a_fence_of_its_own_character(text, end):
    opening = assistant.structures.FENCE_ROW.match(text)
    assert assistant.structures.closing_fence(text, opening) == end


@pytest.mark.parametrize(
    ("text", "blocks"),
    [
        # A comment ends after its `-->`, or with the text.
        ("<!-- a -->\n| a |\n|---|\n| b |", [(0, 10)]),
        ("<!---->x\n\n| a |\n|---|", [(0, 7)]),
        ("<!-- a\n| a |\n|---|", [(0, 18)]),
        # HTML in fenced code starts no block, and one after the code does.
        ("```\n<div>\n```\n<div>\nx", [(14, 21)]),
    ],
)
def test_the_html_blocks_of_a_text_end_where_their_kind_ends(text, blocks):
    reader = assistant.structures.Reader(text)
    assert assistant.structures.html_blocks(text, reader) == blocks


@pytest.mark.parametrize(
    ("text", "found"),
    [
        # A dollar sign after a blank closes nothing: the math runs on to the next.
        ("$a $ b$", [((0, 7), (1, 6))]),
        ("$a $ b $c$", [((0, 10), (1, 9))]),
        ("$a$ b $c$", [((0, 3), (1, 2)), ((6, 9), (7, 8))]),
    ],
)
def test_math_ends_at_the_next_dollar_sign_that_can_close_it(text, found):
    assert assistant.structures.inline_math(text, 0, len(text)) == found


def test_the_spans_of_a_text_without_others_keep_their_order():
    """cut_out keeps the parts of spans outside the hidden ones, and puts a note
    in place of each hidden one that holds a part of them, and says where each note
    stands."""
    text = "abcdefghij"

    def cut(spans, hidden):
        pieces, placed = assistant.cut_out(text, spans, hidden)
        return "".join(pieces), assistant.places(pieces, placed)

    hidden = [(1, 3, "N"), (5, 6, "M"), (8, 9, "O")]
    assert cut([(0, 4), (6, 10)], hidden) == ("aNdghOj", [(1, 2), (5, 6)])
    assert cut([(0, 10)], []) == (text, [])
    assert cut([(2, 7)], [(0, 3, "NN"), (6, 9, "M")]) == ("NNdefM", [(0, 2), (5, 6)])
    # Hidden spans side by side, of which the second starts at the end of the first.
    hidden = [(1, 4, "N"), (4, 5, "MM")]
    assert cut([(0, 2), (3, 6)], hidden) == ("aNMMf", [(1, 2), (2, 4)])
    # A hidden span that only touches the span, or holds nothing of it, has no note.
    for hidden in ([(0, 2, "N")], [(7, 9, "N")], [(8, 9, "N")]):
        assert cut([(2, 7)], hidden) == ("cdefg", [])
    assert cut([(0, 2), (3, 6)], [(4, 4, "N")]) == ("abdef", [])
    # A part that goes over the end of a piece, and spans within each other.
    assert assistant.subtract([(0, 3), (5, 9)], [(2, 4)]) == [(0, 2), (6, 9)]
    assert assistant.between([(1, 3), (2, 3), (4, 6)], 0, 5) == [(0, 1), (3, 4)]
    # Joined, the pieces are `abc` and `fghi`, of which `b`, `fg` and `i` go.
    assert assistant.subtract([(0, 3), (5, 9)], [(1, 2), (3, 5), (6, 7)]) == [
        (0, 1),
        (2, 3),
        (7, 8),
    ]


def test_between_leaves_no_empty_piece():
    """A span up to the end of the part, or one that starts where it starts, leaves
    no empty piece for `without` to join."""
    assert assistant.between([(0, 2)], 0, 2) == []
    assert assistant.between([(1, 3)], 0, 3) == [(0, 1)]
    assert assistant.between([(0, 1), (3, 5)], 0, 5) == [(1, 3)]


def test_a_span_that_takes_out_nothing_keeps_the_start_of_its_date():
    """Only a span that takes out the content of a `relative-time` leaves a space in
    the place of its `<`; one that takes out nothing leaves the text as it is."""
    text = "a <relative-time>x</relative-time> b"
    rows = assistant.HtmlRows(text)
    spans, _, _ = assistant.html_parts(text, rows)
    assert spans == [(2, 34)]
    assert assistant.dated(text, [(2, 2)], rows) == (text, [(2, 2)])
    assert assistant.dated(text, spans, rows) == (
        "a  relative-time>x</relative-time> b",
        [(3, 34)],
    )


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # In fenced code, an instruction, a declaration and CDATA stay as text.
        ("```\n<?x?>\n```", "```\n<?x?>\n```"),
        ("```\na <!X y> b\n```", "```\na <!X y> b\n```"),
        ("~~~\n<![CDATA[x]]>\n~~~", "~~~\n<![CDATA[x]]>\n~~~"),
        # In a text without fenced code, they go with the tags of their row.
        ("a <?x?> b", "a  b"),
        ("a <!X y> b <![CDATA[x]]> c", "a  b  c"),
    ],
)
def test_the_spans_keep_the_markup_of_a_row_only_in_a_text_with_fences(text, shown):
    """The markup of a row goes by a pattern only where no fenced code may hold it,
    as shown_html reads it."""
    spaced, kept, _ = assistant.shown_spans(text)
    assert "".join(spaced[start:end] for start, end in kept) == shown
    assert assistant.shown_html(text) == (shown, False)


def test_the_spans_before_a_limit_are_read_and_one_span_stands_for_the_rest():
    """Where another reading takes out all from a limit on, the tags after it are
    not read: one span from the limit to the end stands for them."""
    text = "a <b>x</b> c <i>y</i> d"
    assert assistant.shown_spans(text, 8) == (text, [(0, 2), (5, 6), (8, 23)], False)
    whole = [(0, 2), (5, 6), (10, 13), (16, 17), (21, 23)]
    assert assistant.shown_spans(text) == (text, whole, False)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # A `<?>` or `<![CDATA[>` that starts an HTML block ends at its own `>`, so
        # the `<!--` right after it starts a comment that never ends.
        ("<?><!--\n\nz", ("", True)),
        ("<![CDATA[><!--\n\nz", ("", True)),
        # A `-->` in an instruction or in CDATA ends no comment.
        ("<?--><?", ("", False)),
        ("<![CDATA[--><?", ("", False)),
        # A paragraph hands an instruction, a declaration or CDATA on as HTML up to
        # its end on a later row, after a carriage return as after a line feed.
        ("p<!A\r?>", ("p", False)),
        (".<!T\n]>", (".", False)),
        ("-<![CDATA[\r]]>", ("-", False)),
        (".<![CDATA[\n]]>", (".", False)),
        ("t<?\n?>", ("t", False)),
        ("p<!X\n->", ("p", False)),
        # The HTML that a paragraph hands on reads the rest of an instruction or of
        # CDATA, with its tags, up to the end of it.
        ("x<?><b<><?>", ("x", False)),
        ("`<![CDATA[><a<><?]]>", ("`", False)),
        # A quoted value that runs on in that rest ends not before the end of the
        # text.
        ('e<?><a e="\n?>\n\nz', ("e", True)),
        ("r<![CDATA[><a e='\n]]>\n\nz", ("r", True)),
        # A declaration that starts an HTML block holds the tag after it, whose
        # value never ends.
        ('<!X><g c="\n\nz', ("", True)),
    ],
)
def test_what_github_shows_around_instructions_declarations_and_cdata(text, shown):
    """Where GitHub ends an instruction, a declaration or a section of CDATA, and
    what the HTML that follows it holds, as `gh api markdown` shows each text."""
    assert assistant.shown_html(text) == shown


def test_a_tag_after_a_lone_angle_bracket_shows_its_text():
    """GitHub shows the `<` as text and reads the tag after it, whose `>` the text
    after it shows, as `gh api markdown` shows it."""
    assert assistant.shown_html('<<b c="">t>') == ("<t>", False)


def test_an_address_after_an_ampersand_is_shown_as_its_link():
    """A `&` may write the address of an attachment in a tag, so its paragraph is
    read: GitHub links the address after it, as `gh api markdown` shows it."""
    assert assistant.shown_links("&https://example.com/a") == [
        ("https://example.com/a", True)
    ]


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # A tag after the marks of quotes, three deep and four, starts an HTML block
        # that holds only its row.
        ("> > > <div\n\nz", ("> > > \nz", False)),
        (">>>><div\n\nz", (">>>>\nz", False)),
        # A tab after the marks makes the row one of code, which shows its tag.
        ("> > \t<table", ("> > \t<table", False)),
        # A blank row ends the block of a tag that never ends, and the paragraph
        # below it shows, up to a tag at the start of a later row.
        ("<div\n\nx\n<?", ("\nx\n", False)),
        ("<td\n\nv\n</p", ("\nv\n", False)),
        ("<div\n\n[\n<relative-time>u", ("\n[\n", True)),
        # A comment in a quote ends at a `-->` of a later row of the quote.
        ("> <!--\n>-->\n\nz", ("> \n\nz", False)),
        ("> <p><!--\n>-->\nz", ("> \nz", False)),
        # Between two quotes, a row without their mark is a paragraph of its own:
        # what the quote after it holds shows.
        (">\r<rp>>\n>e", (">\r\n>e", False)),
        (">\nx<rp>\n><", (">\nx\n><", False)),
    ],
)
def test_what_github_shows_of_html_blocks_and_paragraphs_in_quotes(text, shown):
    """Where GitHub starts and ends the HTML blocks and the paragraphs of quotes,
    as `gh api markdown` shows each text."""
    assert assistant.shown_html(text) == shown


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # What a `<video>`, a `<relative-time>` or an `<rp>` holds ends with its
        # paragraph; the line break of its row stays as it is written.
        ("<video>>\r\n\nz", ("\r\n\nz", False)),
        ("<relative-time>>\r\r", (" \r\r", False)),
        ('<rp>\n<a e="\n\nz', ("", True)),
        # A heading after a list item or a footnote ends what a `<relative-time>`
        # in it holds, and the paragraph below shows.
        ("\n1.\r# <relative-time>\nz", ("\n1.\r#  \nz", False)),
        ("[^1]:\r\n# <relative-time>\nz", ("[^1]:\r\n#  \nz", False)),
        # The text after an `<rp>` that a `<p>` ends, and after a `<video>` whose
        # end tag follows an `<svg>`, shows.
        ("<y><rp><p></rp>z", ("z", False)),
        ("<v><video><svg></video>z", ("z", False)),
        # An `<svg>` before or in a `<video>` that never ends, with a `<br>` or a
        # `<source>` after it: the `<video>` holds the rest.
        ("<video>><svg><br>", ("", True)),
        ("<svg><video>><source>", ("", True)),
        # A paragraph of an `<svg>` and a `<br>` ends at its blank row, and its line
        # break stays as it is written.
        ("<svg><br>\r\n\nz", ("\r\n\nz", False)),
        # An `<svg>` that a `<div>` follows on the next row ends with its paragraph.
        ("<svg>b\n<div></p><svg></svg><br\n\nz", ("b\n\nz", False)),
    ],
)
def test_what_github_shows_around_elements_whose_content_the_page_doesn_t_show(
    text, shown
):
    """Where GitHub ends the elements whose content no browser shows, and the
    `<svg>` and `<math>` around them, as `gh api markdown` shows each text."""
    assert assistant.shown_html(text) == shown


@pytest.mark.parametrize(
    ("marks", "continued"),
    [
        # A later row of a quote needs only its `>`, with no blank or tab after it.
        ("> ", ">"),
        (">\t", ">"),
        ("> > ", "> >"),
        # A list item needs blanks as wide as its mark, also inside a quote, and the
        # quote in a list item its `>` after them.
        ("- ", "  "),
        ("> - ", ">   "),
        ("- > ", "  >"),
        ("> - > ", ">   >"),
    ],
)
def test_a_later_row_of_a_block_starts_with_the_marks_that_hold_it(marks, continued):
    assert assistant.markup.continuation(marks) == continued


@pytest.mark.parametrize(
    ("text", "position", "closed"),
    [
        # A `>` on a later row counts once the marks of the quotes of that row end,
        # after a line feed, a carriage return or both.
        ("<!x\ny>", 0, 5),
        ("<!x\r\ny>", 0, 6),
        ("<!x\n> y>", 0, 7),
        ("<!x\r> y>", 0, 7),
        ("<!x\n>> >", 0, -1),
        # A line break after the `>` changes nothing, and neither does one before
        # the position: the marks of that row stand before it.
        ("a>\r\n", 0, 1),
        ("<![CDATA[</ b>\r\n", 0, 13),
        ("\n>>", 2, 2),
    ],
)
def test_the_first_close_skips_only_the_marks_of_the_quotes_of_later_rows(
    text, position, closed
):
    assert assistant.markup.first_close(text, position) == closed


@pytest.mark.parametrize(
    ("text", "start", "position", "end"),
    [
        # The last row that ends before the position ends before its line break,
        # a carriage return and a line feed as one.
        ("a\r\nb", 0, 3, 1),
        ("a\r\nb\r\nc", 0, 6, 4),
        ("a\rb\rc", 0, 5, 3),
        ("a\nb", 1, 3, 1),
        ("a\r\nb\nc", 1, 6, 4),
        # No row ends between them: the start.
        ("ab", 1, 2, 1),
        ("\r\nb", 0, 3, 0),
    ],
)
def test_where_the_last_row_before_a_position_ends(text, start, position, end):
    assert assistant.markup.row_before(text, start, position) == end


@pytest.mark.parametrize(
    ("text", "position", "start"),
    [
        # What starts the text of a row after the marks of its quotes and list items.
        ("a\n<!--", 2, 2),
        ("a\n> <!--", 4, 2),
        ("a\r> <!--", 4, 2),
        ("> - <!--", 4, 0),
        # Characters of such marks that are none, and a letter before it.
        ("--><!--", 3, None),
        ("a-<!--", 2, None),
        ("X<!--", 1, None),
    ],
)
def test_where_the_row_starts_of_what_starts_its_text(text, position, start):
    assert assistant.markup.row_start(text, position) == start


@pytest.mark.parametrize(
    ("text", "position", "found"),
    [
        # A shorter fence of the same character leaves the code open.
        ("````\na\n```\n````\nb", 4, (15, True)),
        ("~~~\na\n~~~\nb", 3, (9, True)),
        # No closing fence: the code runs to the end of the text.
        ("```\na", 3, (5, True)),
    ],
)
def test_where_fenced_code_ends_whose_rows_start_with_nothing(text, position, found):
    fence = text[:position]
    assert assistant.markup.closing_row(text, position, fence, False) == found


@pytest.mark.parametrize(
    ("reading", "reached"),
    [
        # A quoted value goes on, and so does a tag without its `>`; one that its
        # `>` ends goes no further.
        ((8, '"'), (True, True, 8)),
        ((8, "'"), (True, True, 8)),
        ((8, ">"), (False, False, 8)),
        ((8, "x"), (False, True, 8)),
    ],
)
def test_how_far_the_reading_of_a_row_takes_a_tag(reading, reached):
    assert assistant.markup.reach(reading) == reached


@pytest.mark.parametrize(
    ("text", "position", "row"),
    [
        # Whether the row is blank, how many quotes hold it, and where the next one
        # starts: after the end of the text where it is the last.
        ("x <rp>", 0, (False, 0, 7)),
        ("x\n> y", 2, (False, 1, 6)),
        ("> \t", 0, (True, 1, 4)),
        ("> X", 0, (False, 1, 4)),
        # A form feed is no blank: GitHub goes on with the paragraph after it.
        (">\f", 0, (False, 1, 3)),
        ("x \t\ny", 0, (False, 0, 4)),
    ],
)
def test_what_a_row_of_a_paragraph_holds(text, position, row):
    assert assistant.markup.Paragraphs(text).row(position) == row


@pytest.mark.parametrize(
    ("text", "position", "end"),
    [
        # With a `<!--` after the position on the row of the tag, the reading goes
        # on after the tag, up to the end of the row, so that a `<!--` in its
        # values starts no comment.
        ('<a t="<!--">', 2, 12),
        ('<a t="<!--">\nb', 2, 12),
        ('<a t="<!--"> b', 2, 12),
        ('<a t="b"> <!--', 2, 9),
        # Without a `<!--` on the row, the reading goes on where it is.
        ('<a t="b">\n<!--', 2, 2),
    ],
)
def test_where_the_reading_goes_on_after_a_tag_of_a_paragraph(text, position, end):
    search = assistant.markup.Searches(text)
    assert assistant.tags.row_tag_end(text, 0, position, search) == end


def test_the_comments_end_at_a_closing_at_the_very_start_of_the_text():
    """A `-->` at the start of the text is the last one: the `<!--` after it stays
    text, as in a paragraph after any other last `-->`."""
    assert assistant.html_parts("-->") == ([], 3, 3)
    assert assistant.html_parts("--> a <!-- b") == ([], 3, 12)
