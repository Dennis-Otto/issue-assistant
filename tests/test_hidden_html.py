"""What GitHub hides of HTML: tags, markup, elements, and what they hold."""

import json
import re
import string
from pathlib import Path

import pytest

import issue_assistant as assistant
from scenes import ATTACHED, DATED, SHORT_GERMAN, UPLOADED
from support import BUG_BODY, CONFIG, make_comment, make_issue

# The names of the tags that start an HTML block of CommonMark's sixth kind.
COMMONMARK_BLOCK_TAGS = [
    "address",
    "article",
    "aside",
    "base",
    "basefont",
    "blockquote",
    "body",
    "caption",
    "center",
    "col",
    "colgroup",
    "dd",
    "details",
    "dialog",
    "dir",
    "div",
    "dl",
    "dt",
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
    "hr",
    "html",
    "iframe",
    "legend",
    "li",
    "link",
    "main",
    "menu",
    "menuitem",
    "nav",
    "noframes",
    "ol",
    "optgroup",
    "option",
    "p",
    "param",
    "search",
    "section",
    "source",
    "summary",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "title",
    "tr",
    "track",
    "ul",
]


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_a_tag_over_blank_rows_of_a_block_ends_after_its_value(newline):
    # GitHub shows only "x" (checked with `gh api markdown`): the tag over the blank
    # rows ends at its `>`, with every line break between, and so does the `<?`
    # before it, which GitHub's HTML parser reads as a comment up to that `>`.
    text = newline.join(["<?", "<v", "", "b='c'>", "x"])
    assert assistant.strip_html(text) == newline.join(["", "x"])
    # The same in a block of `<pre>`, which only `</pre>` ends.
    text = newline.join(["<pre>", "<v", "", "b='c'>", "x"])
    assert assistant.strip_html(text) == newline.join(["", "", "x"])


def test_each_block_tag_of_commonmark_and_no_other_starts_a_block_without_its_end():
    for name in COMMONMARK_BLOCK_TAGS:
        for tag in (f"<{name}", f"</{name.upper()}", f"<{name}/>"):
            row = assistant.HTML_ROW.match(f"{tag}\nx")
            assert row is not None, tag
            assert row.lastgroup == "tag", tag
    for name in ("a", "span", "pa", "h7", "bases", "colgroups", "tablex", "u", "t"):
        assert assistant.HTML_ROW.match(f"<{name}\nx") is None, name


def test_the_names_of_html_rows_match_what_they_matched_ignoring_case():
    """Each letter of a name matches what it matched with the flag IGNORECASE, among
    all characters: a name with the long s or the Kelvin sign starts a block, as it
    did."""
    characters = "".join(map(chr, [*range(0xD800), *range(0xE000, 0x110000)]))
    for letter in string.ascii_lowercase:
        assert re.findall(assistant.caseless(letter), characters) == re.findall(
            letter, characters, re.IGNORECASE
        ), letter
    for ignoring, pattern in (
        ("[a-z]", assistant.LETTER),
        ("[a-z0-9-]", assistant.TAG_NAME_CHARACTER),
    ):
        assert re.findall(pattern, characters) == re.findall(
            ignoring, characters, re.IGNORECASE
        )
    assert assistant.HTML_ROW.match("<\u017fcript>").lastgroup == "raw"
    assert assistant.HTML_ROW.match("<\u212abd>").lastgroup == "tag"


def test_html_is_removed_as_github_hides_it():
    assert assistant.strip_html("a<b>b</b> <!-- c\n-->d") == "ab d"
    # A line that starts with a comment without its end hides the rest of the text,
    # as on GitHub; within a line, GitHub shows such a `<!--` as text.
    assert assistant.strip_html("Shown\n   <!-- hidden\n\nto the end") == "Shown\n"
    assert assistant.strip_html("<!-- x -->\n<!-- hidden") == "\n"
    shown = "Has `<!--` without -- its end.\n\n    <!-- code\n\n<b>end</b>"
    assert assistant.strip_html(shown) == shown.replace("<b>end</b>", "end")
    assert assistant.strip_html("a <!-- b --> c <!-- d\n<!-- e") == "a  c <!-- d\n"
    # A tag ends on its own line; tag starts that nothing closes stay text, and a
    # comment after them still goes. A tag start that a `<!--` follows goes with it:
    # an HTML block reads the `<!--` as a part of the tag, a paragraph as a comment.
    assert assistant.strip_html("<a <b\n<i>x</i> 1 < 2") == "<a <b\nx 1 < 2"
    assert assistant.strip_html("<a <!-- x\n--> y") == " y"
    assert assistant.strip_html("x <a <!-- > y --> z") == "x  z"
    assert assistant.strip_html("<!--><a y<!-->") == ""


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # At the start of a quote or a list item, of any mark and nesting, also
        # after a tab and below a paragraph, the comment takes the marks of its row.
        ("x\n\n> <!--\n> a\n\nhidden words", "x\n\n"),
        ("> <!--\nhidden words", ""),
        ("> x\n> <!--\n> a\n\nhidden words", "> x\n"),
        ("- <!--\nhidden", ""),
        ("* <!--\n\nhidden words", ""),
        ("> - <!--\nhidden", ""),
        ("+ <!--\n\nhidden", ""),
        ("1. <!--\n\nhidden", ""),
        ("2) <!--\n\nhidden", ""),
        ("- > - 1. <!--\n\nhidden", ""),
        ("   > <!--\n\nhidden", ""),
        ("-\t<!--\n\nhidden", ""),
        (">\t<!--\n\nhidden", ""),
        (">>  <!--\n\nhidden", ""),
        ("x\n- <!--\n\nhidden", "x\n"),
        ("x\n> <!--\n\nhidden", "x\n"),
        # Indented as far as the text of a list item, which makes it no code.
        ("10. item\n\n    <!--\n\nhidden", "10. item\n\n"),
        ("- a\n  - b\n    <!--\n\nhidden", "- a\n  - b\n"),
        ("- a\n\n\t<!--\n\nhidden", "- a\n\n"),
        ("> - a\n>\n>     <!--\n\nhidden", "> - a\n>\n"),
        # In the row that starts an HTML block, or in a later row of the block.
        ("<div><!--\n\nhidden", ""),
        ("<DIV> x <!--\n\nhidden", " x "),
        ("<p>x <!--\n\nhidden", "x "),
        ("</div> <!--\n\nhidden", " "),
        ("<details><summary>s <!--\n\nhidden", "s "),
        ("x\n<div> <!--\n\nhidden", "x\n "),
        ("- <div><!--\n\nhidden", "- "),
        ("<div>\nx <!--\n\nhidden", "\nx "),
        ("<div>\n> x <!--\n\nhidden", "\n> x "),
        ("<div>\n>\n x <!--\n\nhidden", "\n>\n x "),
        ("> <div>\n>>\n> x <!--\n\nhidden", "> \n>>\n> x "),
        ("- <div>\n  x <!--\n\nhidden", "- \n  x "),
        ("<x-y>\nx <!--\n\nhidden", "\nx "),
        ("<!---->x <!--\n\nhidden", "x "),
        ("<!-- a --> <!--\n\nhidden", " "),
        ("> <!-- a --> <!--\n\nhidden", ">  "),
        # A block that only its end ends, also over blank rows, or blocks within
        # blocks, where the outer one ended with its quote.
        ("<?php\n\nx ?> y <!--\n\nhidden", " y "),
        ("<pre>\n\nx <!--\n\nhidden", "\n\nx "),
        ("<script>\n\nx <!--\n\nhidden", "\n\nx "),
        ("<!X\n\nx > y <!--\n\nhidden", " y "),
        ("<![CDATA[\n\nx ]]> y <!--\n\nhidden", " y "),
        ("> <pre>\n>\n> x <!--\n\nhidden", "> \n>\n> x "),
        ("> <div>\n<pre>\n\nx <!--\n\nhidden", "> \n\n\nx "),
        ("> <pre>\n<?\n</pre>\nx <!--\n\nhidden", "> \n\nx "),
        ("<div>\n<pre></pre>\nx <!--\n\nhidden", "\n\nx "),
        ("<div>\n> <div>\n>\nx <!--\n\nhidden", "\n> \n>\nx "),
        # A quoted value of a tag that doesn't end hides the rest the same way.
        ('<div title="\n\nhidden words', ""),
        ("<div title='\n\nhidden", ""),
        ('<div title="a" class="b\n\nhidden', ""),
        ('> <div title="\n\nhidden', ""),
        ('- <div title="x\n\nhidden', ""),
        ("<pre title='x\n\nhidden", ""),
        ('<p>x <a title="\n\nhidden', "x "),
        ('<div><a title="\n\nhidden', ""),
        ('<div title="x -->\n\nhidden', ""),
        # A tag alone on its row whose quoted value holds a `<` or a `>`.
        ('<a title=">">\nx <!--\n\nhidden', "\nx "),
        ('<a title="<">\nx <!--\n\nhidden', "\nx "),
        # GitHub's HTML parser ends a comment at `--!>`, but the block runs on to the
        # row of its `-->`, where a `<!--` still hides the rest.
        ("<!-- a --!>\nx -->b <!--\n\nhidden", "b "),
        ('<!-- a --!>\n<a title="\n\nhidden -->', ""),
        # A footnote holds blocks as a list item does.
        ("x[^1]\n\n[^1]: <div> <!--\n    hidden words\n\nhidden", "x[^1]\n\n[^1]:  "),
        ("x[^1]\n\n[^1]: a\n\n    <div> <!--\n    hidden", "x[^1]\n\n[^1]: a\n\n     "),
        ("> x[^1]\n>\n> [^1]: <div> <!--\n>     hidden", "> x[^1]\n>\n> [^1]:  "),
    ],
)
def test_a_comment_that_an_html_block_holds_hides_the_rest(text, shown):
    """GitHub's renderer (`gh api markdown -f mode=gfm`, 2026-11-20) shows nothing
    after a `<!--` that no `-->` follows wherever an HTML block holds it, also after
    the end of the quote or the list item around the block, nor after a quoted value
    of a tag that doesn't end."""
    assert assistant.shown_text(text) == (shown, 0)


def test_html_that_may_hide_the_rest_takes_it_out():
    """Where it is hard to tell, the cleaning takes out what GitHub shows: a block
    of a quote or a list item after the end of both, and fenced code, in which no
    HTML starts a block."""
    for text in (
        "> <div>\nx <!--\n\nshown",
        "-     <!--\n\nshown",
        "```\n<div> <!--\n```\n\nshown",
    ):
        assert "shown" not in assistant.shown_text(text)[0]


@pytest.mark.parametrize(
    "text",
    [
        # In a paragraph, also of a quote, a list item or a task, GitHub shows the
        # `<!--` as text, and what follows it.
        "x <!--\n\nshown words",
        "x\n\n> text <!--\n\nshown words",
        "- [ ] <!--\n\nshown",
        "- [x] <!--\n\nshown",
        "<span><!--\n\nshown",
        '<a href="y">x</a> <!--\n\nshown',
        "<br> <!--\n\nshown",
        # A tag alone on its row starts no block below a paragraph.
        "x\n<x-y> <!--\n\nshown",
        # An autolink alone on its row is no tag and starts no block.
        "<https://example.com>\nsee `<!--` here\n\nshown",
        "<user@example.com>\nsee `<!--` here\n\nshown",
        # A blank row, also in a quote, ends a block that starts with a tag, and a
        # block of its own kind ends where its end stands.
        "<div>\n\nx <!--\n\nshown",
        "<div>\n<p>\n\nx <!--\n\nshown",
        "> <div>\n>\n> x <!--\n\nshown",
        "<pre></pre>\nx <!--\n\nshown",
        "<!DOCTYPE html>\nx <!--\n\nshown",
        "x <!--\n\n<div>\n\nshown",
        # A value that doesn't end outside an HTML block, which GitHub shows as text.
        'x <div title="\n\nshown',
        # Indented code, where no list item could hold it.
        ">     <!--\n\nshown",
        "    <!--\n\nshown",
        "\t<!--\n\nshown",
        "    > <!--\n\nshown",
        # What GitHub shows after other HTML at the start of a list item.
        "- <?php\n\nshown",
        "- <![CDATA[\n\nshown",
        "- <!X\n\nshown",
        "- <script>\n\nshown",
        "- <style>\n\nshown",
        "- <textarea>\n\nshown",
        "- <title>\n\nshown",
        "- <pre>\n\nshown",
    ],
)
def test_a_comment_that_github_shows_as_text_keeps_what_follows(text):
    assert "shown" in assistant.shown_text(text)[0]


def test_the_cleaning_reads_unclosed_comments_as_before_where_it_was_right():
    assert assistant.shown_text("x\n\n<!--\na\n\nhidden words") == ("x\n\n", 0)
    assert assistant.shown_text("- item\n  <!--\n\nhidden words") == ("- item\n", 0)
    for text in ("x <!--\n\nhidden words", "x\n\n> text <!--\n\nhidden words"):
        assert assistant.shown_text(text) == (text, 0)
    # A comment that ends goes, and what follows it stays.
    assert assistant.shown_text("> <!-- a -->\n\nshown") == ("> \n\nshown", 0)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # A tag that starts an HTML block runs over its rows up to its `>`, or up to
        # the blank row that ends the block when no `>` comes.
        ("x\n\n<div\nhidden words\n\nshown", "x\n\n\nshown"),
        ("x\n\n<div\nhidden words\nmore hidden words\n>\n\nshown", "x\n\n\n\nshown"),
        (
            "x\n\n<div\nhidden words\nand more hidden words\n>\n\nshown",
            "x\n\n\n\nshown",
        ),
        ("x\r\n\r\n<div\r\nhidden words\r\n>shown", "x\r\n\r\nshown"),
        ("<DIV\nhidden\n/>shown", "shown"),
        # In a quote and a list item, whose marks are no end of the tag.
        ("> <div\n> hidden words\n> >shown", "> shown"),
        ("- <details\n  hidden words\n  >shown", "- shown"),
        # Anywhere in a row of an HTML block, and in a paragraph, where CommonMark
        # reads the rows as one tag.
        ("<div>\nx <span\nhidden words\n>shown", "\nx shown"),
        ("x <span\nhidden words>shown", "x shown"),
        ("x <a\nhidden> and <i\nhidden> y", "x  and  y"),
        # A tab before a `>` makes it no quote.
        ("x </hidden-name\n\t> y", "x  y"),
        ('> <a t="\n> hidden words">shown', "> shown"),
        ('<div>\n<span\nhidden="<!--"\n>shown', "\nshown"),
        # A `-->` in a tag ends no comment, and what follows the tag in its block
        # is text.
        ("x <!-- y -->\n\n<div\nhidden-->\n>shown", "x \n\n\n>shown"),
        # A block of `<pre>` runs over blank rows to its end.
        ("<pre\nhidden words\n\nmore hidden\n>shown", "shown"),
        # A quoted value over rows, with a `>` in it, after an `=` on the row above,
        # and after an `=` that is a name of its own.
        ('<div t="a>b\nhidden">shown', "shown"),
        ('<div\nhidden=\n"more>hidden">shown', "shown"),
        ('<div\nhidden\n="more>hidden">shown', "shown"),
        ('<pre t=\n   \n"a>b">shown', "shown"),
        ("<p = hidden='>\nhidden'>shown", "shown"),
        # The tag goes on in the HTML block that follows the block without its `>`.
        ("<div\nhidden\n\n<p\nmore hidden\n>shown", "shown"),
        ("<div\nhidden words\n\n<pre\nmore hidden\n\nhidden", ""),
        ("<div\nhidden=\n\n<p\nmore>shown", "shown"),
        ('<div\nhidden\n\n<p t="a>b">shown', "shown"),
        # A quoted value that the block doesn't end, also of a closing tag: GitHub
        # looks for its end in the rest of the text.
        ('x\n- </div t="hidden\n\nwords">shown', "x\n"),
        # A value that ends in a later row of the block keeps what follows the tag.
        ('x\n\n<div title="\nhidden words\n">\n\nshown', "x\n\n\n\nshown"),
    ],
)
def test_a_tag_over_several_rows_hides_what_it_holds(text, shown):
    """GitHub's renderer (`gh api markdown -f mode=gfm`, 2026-11-20) shows nothing
    of a tag that runs over several rows, wherever its HTML parser reads it: in an
    HTML block and in a paragraph."""
    assert assistant.shown_text(text) == (shown, 0)


@pytest.mark.parametrize(
    "text",
    [
        # Text in a paragraph that CommonMark reads as no tag: no `>`, a row that
        # starts a quote, a `<` among the attributes, a closing tag with words.
        "x <a\nshown words\n\nshown",
        "x <a\nshown\n> c>",
        "x <span\nshown <b\n>shown",
        "x </a\nshown>",
        "<a\n\nshown>",
        "<div>\n\nx <span\nshown words\n\nshown",
        # Tags that GitHub's filter shows as text.
        "x\n\n- <script t='shown\n  words' >shown",
        "<TEXTAREA\nshown\n>shown",
        # Rows that no HTML block holds, without the mark of its quote or the
        # indentation of its list item, and what follows the end of a block.
        "> <pre\nshown\nwords\n>shown",
        "- <div\nshown words\n\nshown",
        "<div\nhidden\n\n- <p\nshown\n>shown",
        "<div\nhidden\n\nshown",
    ],
)
def test_a_tag_that_github_shows_as_text_keeps_its_rows(text):
    assert "shown" in assistant.shown_text(text)[0]


@pytest.mark.parametrize(
    ("text", "hidden", "cut"),
    [
        # Fenced code shows a tag over its rows as it is, in a quote and in a list
        # item too, and the fence that closes it.
        ('```html\n<div\n  class="zqa">\n```\n\nzqd', "", ""),
        ("```\n<div\nzqa\n```\n\nzqd", "", ""),
        (
            'Steps:\n\n```jsx\n<Button\n  onClick={go}\n  label="zqa"\n/>\n```\nzqd',
            "",
            "",
        ),
        ("> ```\n> <div\n> zqa\n> ```\n\nzqd", "", ""),
        ("> ```\n> <div\n>\n> zqa\n> ```\n\nzqd", "", ""),
        ("- a\n\n  ```\n  <div\n  zqa\n  ```\n\nzqd", "", ""),
        ("~~~\n<div\nzqa", "", ""),
        ("> ```\n> <div\n> zqa", "", ""),
        # It closes after as many blanks as open a fence, with a fence as long.
        ("> ```\n> <div\n> zqa\n>      ```\n> <p\n> zqb\n> >zqd", "", ""),
        ("> ```\n> <div\n> zqa\n>    ```\n\nzqd", "", ""),
        ("  ```\n<div\nzqa\n   ```\n\nzqd", "", ""),
        ("```\n<div\nzqa\n    ```\n```\n\nzqd", "", ""),
        ("````\n<div\nzqa\n```\n````\n\nzqd", "", ""),
        # What follows the code is read as outside it.
        ("```\n<div\nzqa\n```\n<div\nzqb\n>\nzqd", "zqb", ""),
        ("~~~\n<p\nzqa\n~~~\n\n<p\nzqb\n>zqd", "zqb", ""),
        ("- ```\n  <div\n  zqa\n\n  ```\n  <div\n  zqb\n  >\nzqd", "zqb", ""),
        ("> ```\n> <div\n> zqa\nzqb\n<p\nzqc\n>zqd", "zqc", ""),
        ("- ```\n  <div\n  zqa\nzqb <p\nzqc\n>zqd", "", ""),
        # A fence in an HTML block or a paragraph, and after another fence of
        # backticks on its row, starts no code.
        ("<div\nzqa\n```\nzqb\n```\n>zqd", "zqa zqb", ""),
        ("<div>\n```\n<p\nzqa\n```\n\nzqd", "zqa", ""),
        ("x <span\nzqa\n```\nzqb\n```\n>zqd", "", ""),
        ("``` a`\n<div\nzqa\n>zqd", "zqa", ""),
        # Indented code holds no fence.
        ("    ```\n<div\nzqa\n>zqd", "zqa", ""),
        ("-     ```\n<div\nzqa\n>zqd", "zqa", ""),
        (">     ```\n<div\nzqa\n>zqd", "zqa", ""),
        (">     - ```\n<div\nzqa\n>zqd", "zqa", ""),
        # Where it is hard to tell whether a row is code, it is read as no code.
        ("\t```\n<div\nzqa\n>zqd", "zqa", ""),
        ("[^1]: ```\n    <div\n    zqa\n    ```\n\nzqd [^1]", "", "zqa"),
        ("- a\n\n  ```\n  <div\n  zqa\n   ```\n  <p\n  zqb\n  >zqd", "zqb", ""),
        ("```\n<div\nzqa\n\t```\n<p\nzqb\n>zqd", "", "zqb"),
        ("> ```\n> <div\n  > zqa\n> ```\n<p\nzqb\n>zqd", "zqb", ""),
        ("- a\n\n  ```\n  <div\nzqa\n```\n<p\nzqb\n>zqd", "", "zqb"),
    ],
)
def test_fenced_code_keeps_a_tag_over_its_rows(text, hidden, cut):
    """GitHub's renderer (`gh api markdown -f mode=gfm`, 2026-11-20) shows fenced
    code as it is, and hides the words of `hidden`; the cleaning takes out those of
    `cut` too, where it is hard to tell whether a row is code."""
    read = assistant.shown_text(text)[0]
    words = re.findall(r"zq[a-d]", text)
    assert [word for word in words if word in read] == [
        word for word in words if word not in hidden.split() + cut.split()
    ]


def test_the_search_for_the_end_of_a_comment_reads_no_part_twice():
    """Each comment ends at the first `-->` from its `<` + 2, so `<!-->` and
    `<!--->` are whole ones, also when the search of an earlier comment found it."""
    search = assistant.Searches("<!-- a --> <!--> <!---> b --> <!-- c")
    found = [search.comment_end(opening) for opening in (0, 11, 17, 30, 0)]
    assert found == [10, 16, 23, -1, 10]
    search = assistant.Searches("<!--<!-->")
    assert [search.comment_end(0), search.comment_end(4)] == [9, 9]


def test_the_search_for_the_end_of_an_inline_comment_reads_no_part_twice(monkeypatch):
    """Comments that end at a `--->` for GitHub's HTML parser share the next `-->`
    without a `-` before it, at which CommonMark ends them: the search finds it once
    for all of them, also that none follows, and reads the text again only from a
    position of which that says nothing."""
    real, read = assistant.markup.plain_comment_close, []

    def counted(text, position):
        read.append(position)
        return real(text, position)

    monkeypatch.setattr(assistant.markup, "plain_comment_close", counted)
    text = "<!-- a ---> <!-- b ---> c --> <!-- d --->"
    end = text.index(" c -->") + len(" c ")
    search = assistant.Searches(text)
    # After the `--->` of the first comment and of the second, and at the end itself.
    assert [search.plain_close(at) for at in (11, 23, end)] == [end] * 3
    assert read == [11]
    # No `-->` without a `-` before it follows, neither here nor up to the end.
    assert [search.plain_close(at) for at in (end + 1, len(text))] == [-1, -1]
    assert read == [11, end + 1]
    # An earlier position again: what was found after it says nothing about it.
    assert search.plain_close(11) == end
    assert read == [11, end + 1, 11]


def test_the_cleaning_reads_tags_as_before_where_it_was_right():
    assert assistant.shown_text('x\n\n<div data-x="hidden words"></div>\n\nshown') == (
        "x\n\n\n\nshown",
        0,
    )
    text = 'x\n\n<img alt="hidden words" src="x">\n\nshown'
    assert assistant.shown_text(text) == ("x\n\n\n\nshown", 0)
    # `<a` starts no HTML block, and the row of `>` starts a quote: GitHub shows the
    # rows as text, and the cleaning takes out only `</a>`, as before.
    text = "x\n\n<a\nhidden words\n>link</a>\n\nshown"
    assert assistant.shown_text(text) == ("x\n\n<a\nhidden words\n>link\n\nshown", 0)
    # A tag on one row goes whole, also past a `>` in a quoted value.
    assert assistant.strip_html('<b title="a>b">x</b>') == "x"


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ('x\n\n<div data-x=">hidden words">\n\nshown', "x\n\n\n\nshown"),
        ("x\n\n<p data-x='>hidden'></p>\n\nshown", "x\n\n\n\nshown"),
        ('x <span foo=">hidden words">y</span> shown', "x y shown"),
        ('> x <span foo=">hidden">y</span> shown', "> x y shown"),
        ('- x <span foo=">hidden">y</span> shown', "- x y shown"),
        (
            '| a |\n|---|\n| x <span foo=">hidden">y</span> shown |',
            "| a |\n|---|\n| x y shown |",
        ),
        (
            '<details><summary>Logs</summary>\n<span data-x=">hidden"></span>\n</details>',
            "Logs\n\n",
        ),
        (
            'Crash <img src="https://example.com/a.png" alt="" data-x=">hidden"> shown',
            "Crash  shown",
        ),
        # The page shows a title only while the pointer rests on the tag.
        ('x <b title=">hidden">y</b> shown', "x y shown"),
        # A tag after markup that ends on its row of a list item goes on in the rows
        # of the item, which a tight list hands on without a paragraph.
        ("- <?php ?><span\n  hidden", "- "),
        ("- <!DOCTYPE html><span\n  hidden", "- "),
        # A lazy row below an HTML block of a quote or a list item starts a paragraph,
        # in which CommonMark reads the tag over rows.
        ("> <div>\n<span\nhidden>", "> \n"),
        ("- <div>\n<span\nhidden>", "- \n"),
        # GitHub's HTML parser ends `<?>` at once and reads what follows as HTML.
        ("x <?><span\nhidden?> shown", "x  shown"),
        ('x <?><span data-x="?>hidden"> more', "x "),
        ("-<![CDATA[><!x<><?hidden]]>", "-"),
        # A name `=`, whose value never ends.
        ('<div\n=="\n\nhidden', ""),
        # A declaration that ends no paragraph runs to the end of the text.
        ("s\n<b>\n<!\n<!D\n\nhidden", "s\n\n"),
    ],
)
def test_a_tag_goes_with_its_quoted_values_where_github_hides_it(text, shown):
    """GitHub's HTML parser reads a quoted value past a `>`, and shows nothing of a
    tag (`gh api -X POST markdown` with the mode gfm, as Chrome shows the HTML,
    2026-11-21): the tag goes whole, on one row and over rows."""
    assert assistant.shown_text(text) == (shown, 0)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ('<div data-x="hidden"></div> shown', " shown"),
        ("x > y", "x > y"),
        ("a <b c", "a <b c"),
        ("<a\n> quote", "<a\n> quote"),
        ('x <a href="https://example.com/?q=>">words</a> shown', "x words shown"),
        # CommonMark reads no tag here, and GitHub shows the text as it is: the
        # cleaning takes out the start of the tag up to the first `>`, as before.
        ('x <span 1=">words">y</span> shown', 'x words">y shown'),
        ('x <span data-x=">words" more', 'x words" more'),
        ("x <span data-x=`>words`> more", "x words`> more"),
        # GitHub shows these tags as text; the cleaning takes out a tag of one row
        # in them, as before, and never more than its row.
        ("<script>x</script> shown", "x shown"),
        ('```\n<a b="\n```\n\nshown', '```\n<a b="\n```\n\nshown'),
    ],
)
def test_what_github_shows_of_a_tag_stays(text, shown):
    assert assistant.shown_text(text) == (shown, 0)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("<ruby>x<rp>(</rp><rt>y</rt><rp>)</rp></ruby>", "xy"),
        ("a <rp>hidden</rp> b", "a  b"),
        ("<video>hidden</video>", ""),
        (
            'Before <video src="https://example.com/a.mp4" width="0" height="0">'
            "hidden</video> After",
            "Before  After",
        ),
        ("Before\n\n<video>\n\nhidden\n\n</video>\n\nAfter", "Before\n\n\n\nAfter"),
        ("Before\n\n<video>\n\nhidden\n\n# Heading\n\n- item", "Before\n\n"),
        # An end tag in a paragraph of its own ends nothing.
        ("Before\n\n<video>\n\nhidden</video>\n\nmore", "Before\n\n"),
        ("<video>\n\nhidden\n\n</video> more\n\nmore", ""),
        ("a <video/>hidden", "a "),
        ("a <video>b <video>c</video> d</video> e", "a  e"),
        # An `rp` of a ruby ends at its `</ruby>`, outside a ruby only at `</rp>`.
        ("<ruby>x<rp>hidden</ruby> shown", "x shown"),
        ("a <rp>hidden<rt>hidden</rt> hidden</rp> b", "a  b"),
        ("<RP>hidden</RP> <Video>hidden</Video> shown", "  shown"),
        ("# a <video>hidden\n\nshown", "# a \n\nshown"),
        # GitHub shows code as it is, and the content of a <details> on a click.
        ("Use `<video>` and `<rp>` as code", "Use `` and `` as code"),
        (
            "<details><summary>Logs</summary>\n\nshown\n\n</details>",
            "Logs\n\nshown\n\n",
        ),
        ("<ruby>漢<rt>kan</rt></ruby> shown", "漢kan shown"),
        # A backtick that starts no code, as a run that no run of its length ends,
        # or HTML before it that CommonMark reads first, leaves the tag one.
        ("a `` b ` <rp>hidden</rp> shown", "a `` b `  shown"),
        ("`a` <!-- b <rp>hidden</rp> shown", "`a` <!-- b  shown"),
        ("`a` <!x> <rp>hidden</rp> shown `", "`a`   shown `"),
        (
            "x <!-- y\n\n`a` <!-- b <rp>hidden</rp> shown",
            "x <!-- y\n\n`a` <!-- b  shown",
        ),
        # The end of its paragraph ends an element that no end tag ends.
        ("a <rp>hidden\n\nshown <div>x</div>", "a \n\nshown x"),
        # An end tag alone on its row after a blank row, of any line break.
        ("<video>\r\n\r\nhidden\r\n\r\n</video>\r\n\r\nshown", "\r\n\r\nshown"),
        ("<video>\n\nhidden\n  \n</video>\n\nshown", "\n\nshown"),
        # After a list item, only an end tag that no list item holds ends it.
        ("<video>\n\nhidden\n- item\n\n  </video>\n\nafter", ""),
        ("<video>\n\nhidden\n\n1. item\n\n   </video>\n\nafter", ""),
        ("<video>\n\nhidden\n\n- item\n\n</video>\n\nafter", "\n\nafter"),
        # A start tag whose quoted value never ends hides the rest of the text.
        ('<div>\n<video title="\n\nhidden', "\n"),
        # A paragraph, a heading or a table whose start tag a tag that its HTML
        # block ends without its `>` takes has no element that would end it: it
        # runs to its end tag or to the end of the text (2026-11-23).
        ("<div\n\n<video>Plugh\n\nZqtail\n\n- Wumpus", "\n"),
        ("<div\n\n# <video>Plugh\n\nZqtail\n\n- Wumpus", "\n# "),
        ("<div\n\n| <video>Plugh |\n|---|\n\nZqtail\n\n- Wumpus", "\n| "),
        ("> <div\n>\n> <video>Plugh\n>\n> Zqtail\n\n- Wumpus", "> >\n"),
        ("<div\n\n<rp>Plugh\n\nZqtail\n\n- Wumpus", "\n"),
        ("<div\n\n<ruby>a<rp>Plugh\n\nZqtail\n\n- Wumpus", "\na"),
        ("<div\n\n<video>Plugh</video> Quux\n\nZqtail", "\n Quux\n\nZqtail"),
        ("<p\n\n<video>Plugh\n\nZqtail", "\n\n\nZqtail"),
        ("<div\n\n> <video>Plugh\n\nZqtail", "\n> \n\nZqtail"),
        # So does one whose `<p>` a tag before it closes, as a `<div>`, an `<hr>`, a
        # `<table>` or a `</p>` does, also on an earlier row, or in the content of
        # another (2026-11-24), but not in a heading, which its end tag ends, nor
        # after a tag of PHRASING; any end tag outside it counts, on the safe side.
        ("x <div><video>Plugh\n\nXyzzy", "x "),
        ("x <hr><video>Plugh\n\nXyzzy", "x "),
        ("x <table><video>Plugh\n\nXyzzy", "x "),
        ("x </p><video>Plugh\n\nXyzzy", "x "),
        ("x <div><rp>Plugh\n\nXyzzy", "x "),
        ("x <div>\ny <video>Plugh\n\nXyzzy", "x \ny "),
        ("<video><details><video>\n\nXyzzy", ""),
        ("<video></p><video>\n\nXyzzy", ""),
        ("x <video>a<hr><video>b\n\nXyzzy", "x "),
        ("x <video>a<div>Plugh\n\nXyzzy", "x "),
        ("x </div><video>Plugh\n\nXyzzy", "x "),
        ("# x <div><video>Plugh\n\nXyzzy", "# x \n\nXyzzy"),
        ("x </b><video>Plugh\n\nXyzzy", "x \n\nXyzzy"),
        ("x <b><video>Plugh\n\nXyzzy", "x \n\nXyzzy"),
        ("x <div><video>Plugh</video> Quux\n\nXyzzy", "x  Quux\n\nXyzzy"),
        ("x <video>a <svg><br>Plugh\n\nXyzzy", "x \n\nXyzzy"),
    ],
)
def test_the_content_of_a_video_or_of_the_brackets_of_ruby_is_hidden(text, shown):
    """GitHub keeps a `video` and an `rp` with what they hold, and no browser shows
    it (`gh api -X POST markdown` with the mode gfm, as Chrome shows the HTML,
    2026-11-21): it goes up to where GitHub's HTML parser ends the element."""
    assert assistant.shown_text(text) == (shown, 0)


# Texts with a `relative-time`, and the text that the cleaning leaves of each: GitHub
# keeps the element with what it holds, and its script for the element draws a date
# from the `datetime` in its place, and nothing that the element holds (`gh api -X
# POST markdown` with the mode gfm, 2026-11-22). A space stands in that place.
DATED_TEXTS = [
    (f"a {DATED}marker</relative-time> b", "a   b"),
    # The script reads more than one form of a date, which the cleaning can't
    # tell apart from one that it doesn't read: every `datetime` counts.
    *(
        (f'a <relative-time datetime="{date}">marker</relative-time> b', "a   b")
        for date in ("January 1, 2020", "2020", "some words Jan 1 2020", "")
    ),
    ("a <relative-time>marker</relative-time> b", "a   b"),
    (
        f"Before\n\n{DATED}\n\nhidden words\n\n## Heading\n\n- item\n\n"
        "</relative-time>\n\nAfter",
        "Before\n\n \n\nAfter",
    ),
    # A start tag alone on its row without its end tag hides the rest of the text.
    (f"Before\n\n{DATED}\n\nhidden words\n\n## Heading\n\n- item", "Before\n\n"),
    ('a <relative-time datetime="2020-01-01T00:00:00Z"/>marker b', "a  "),
    # An end tag in a later paragraph ends nothing, and the paragraph shows.
    (f"a {DATED}x\n\ny </relative-time> z", "a  \n\ny  z"),
    (f"a {DATED}x {DATED}y</relative-time> z</relative-time> b", "a   b"),
    (f"# a {DATED}x\n\nb", "# a  \n\nb"),
    (f"a {DATED}x</RELATIVE-TIME> b", "a   b"),
    # GitHub's sanitizer drops a start tag with a capital letter today, and the page
    # shows its words; the cleaning takes them out, on the safe side.
    ('a <Relative-Time datetime="2020-01-01T00:00:00Z">x</Relative-Time> b', "a   b"),
    ('a <RELATIVE-TIME datetime="2020-01-01T00:00:00Z">x</RELATIVE-TIME> b', "a   b"),
    ('a <relative-time\ndatetime="2020-01-01T00:00:00Z">x</relative-time> b', "a   b"),
    (f"| a |\n|---|\n| {DATED}x</relative-time> b |", "| a |\n|---|\n|   b |"),
    (
        f"<details><summary>{DATED}x</relative-time> a</summary>\n\n"
        f"b {DATED}y</relative-time> c\n\n</details>",
        "  a\n\nb   c\n\n",
    ),
    (
        f"[a {DATED}x</relative-time> b](https://example.com)",
        "[a   b](https://example.com)",
    ),
    (f"- [x] {DATED}x</relative-time> b", "- [x]   b"),
    # The place of the element keeps the words on both sides apart, as the date that
    # the page draws there does.
    (f"Value{DATED}x</relative-time>Error", "Value Error"),
    # Code shows the element as it is written; a backtick that starts no code, as a
    # run that no run of its length ends, leaves the tag one.
    (f"```\n{DATED}x</relative-time>\n```", "```\nx\n```"),
    (f"a `{DATED}x</relative-time>` b", "a `x` b"),
    (f"x `` y ` {DATED}x</relative-time> b", "x `` y `   b"),
    # The other elements that GitHub keeps with a hyphen in their name show their
    # text, and a `video` and an `rp` leave no space.
    (
        "a <copilot-directive>x</copilot-directive> <tracking-block>y</tracking-block>"
        " <tracking-block-omnibar>z</tracking-block-omnibar> b",
        "a x y z b",
    ),
    ("a <video>x</video>b <rp>y</rp>c", "a b c"),
    # Where the paragraph or the heading has no element of its own, or its `<p>` is
    # closed, the element runs to the end of the text (2026-11-23 and 24).
    (f"<div\n\n{DATED}Plugh\n\nZqtail\n\n- Wumpus", "\n"),
    (f"<div\n\n## {DATED}Plugh\n\nZqtail\n\n- Wumpus", "\n## "),
    (f"x <div>{DATED}Plugh\n\nXyzzy", "x "),
]


@pytest.mark.parametrize(("text", "shown"), DATED_TEXTS)
def test_the_content_of_a_relative_time_is_hidden(text, shown):
    """The content of a `relative-time` goes as that of a `video`, up to where
    GitHub's HTML parser ends the element, whatever its `datetime`."""
    assert assistant.shown_text(text) == (shown, 0)


@pytest.mark.parametrize(("text", "shown"), DATED_TEXTS)
def test_both_readings_of_the_html_leave_the_same_text(monkeypatch, text, shown):
    """The cleaning reads the HTML alone, or as spans beside the structures that go
    with it: both leave the same text, with the space in the place of each date."""
    spaced, kept, cut = assistant.shown_spans(text)
    assert len(spaced) == len(text)
    assert ("".join(spaced[start:end] for start, end in kept), cut) == (
        assistant.shown_html(text)
    )

    class Joined:
        """Found structures of none but math, which reads the spans."""

        dollars = True
        deep: list[tuple[int, int, str]] = []

        @staticmethod
        def hidden():
            return []

    monkeypatch.setattr(assistant.cleaning, "structures_of", lambda text: Joined)
    assert assistant.shown_text(text) == (shown, 0)


def test_issue_md_holds_no_word_of_a_relative_time():
    """issue.md shows the issue and each comment without what a `relative-time`
    holds, as the page shows a date in its place."""
    body = f"Card is empty {DATED}Xyzzy, a word of the element</relative-time> today."
    rendered = assistant.render_issue(
        make_issue(body=body), [make_comment(1, "reporter", body, 0)]
    )
    assert "Xyzzy" not in rendered
    assert rendered.count("Card is empty") == 2
    assert rendered.count("today.") == 2


def test_what_the_assistant_decides_reads_no_word_of_a_relative_time(config):
    """The search, the language, the area and the denial of a fix read nothing that
    a `relative-time` holds, and the box stays as it is ticked."""
    body = f"Fails with TypeError {DATED}ValueError ZeroDivisionError</relative-time>"
    terms = assistant.search_terms(make_issue(body=body))
    assert "typeerror" in terms
    assert "valueerror" not in terms
    assert "zerodivisionerror" not in terms
    halves = f"Fails with Value{DATED}x</relative-time>Error"
    assert "valueerror" not in assistant.search_terms(make_issue(body=halves))
    english = "The card stays empty after the update. It shows nothing at all."
    german = f"{SHORT_GERMAN} {DATED}{english}</relative-time>"
    assert assistant.issue_language(make_issue(body=german), []) == "de"
    area = f"### Area\n\n{DATED}Live card</relative-time>\n"
    assert assistant.form_labels(make_issue(body=area), config) == []
    denial = f"{DATED}This doesn't</relative-time> close #12"
    assert not assistant.denies_closing(denial, "owner/project", 12)
    assert assistant.denies_closing("This doesn't close #12", "owner/project", 12)
    box = (
        f"- [X] {DATED}x</relative-time> Don't let the AI assistant read this issue.\n"
    )
    body = f"{BUG_BODY}\n### Automated analysis\n\n{box}"
    assert assistant.box_ticked(body, CONFIG)
    assert not assistant.box_ticked(body.replace("[X]", "[ ]"), CONFIG)


# A row below `- <div>` that starts a quote, a heading or a paragraph of its own
# ends the list item and its HTML block: GitHub reads `<div<svg>` there as the text
# `<div` and an `<svg>`, which hides what a `<source>` in it holds, and `<x<video>`
# as `<x` and a `video` (`gh api -X POST markdown` with the mode gfm, 2026-11-29).
# So it does on a row below `> <div>` without the `>` of the quote. A row that the
# block surely holds, indented as the list item needs, reads them as one tag, as
# GitHub does.
INNER_PREFIXES = [
    "- <div>\n> <div<svg><source>",
    "- <div>\n<div<svg><source>",
    "- <div>\n# <x<video>",
    "> - <div>\n> > <!<svg><br>",
    "[^1]: <div>\n> </<svg><source>",
    # A block on a later row of a list item, without its mark on the block's row.
    "- Zqa\n\n  <div>\n> <div<svg><source>",
    "- Zqa\n  > <div>\n> <x<video>",
    "> - Zqa\n>\n>   <div>\n> > <x<video>",
    # A block in a quote, and a row below it without the quote's `>`.
    "> </a>\n<a <video>",
    "> <div>\nZqb <x<svg><source>",
    "> > <div>\n> Zqb <x<math><hr>",
]


@pytest.mark.parametrize("prefix", INNER_PREFIXES)
def test_no_reader_reads_what_an_element_in_a_tag_below_a_block_hides(prefix, config):
    body = f"Card is empty today.\n\n{prefix}Xyzzy, a hidden word"
    issue = make_issue(body=body)
    comment = make_comment(1, "reporter", body, 0)
    assert "Xyzzy" not in assistant.shown_text(body)[0]
    assert "Xyzzy" not in assistant.render_issue(issue, [comment])
    assert "Xyzzy" not in assistant.excerpt(body, 1500)
    assert "Xyzzy" not in assistant.excerpt(body, assistant.MAX_TEXT // 4)
    assert "Xyzzy" not in assistant.as_shown(body)
    terms = assistant.search_terms(make_issue(body=f"Fails\n\n{prefix}ValueError"))
    assert "valueerror" not in terms
    english = "The card stays empty after the update. It shows nothing at all."
    german = f"{SHORT_GERMAN}\n\n{prefix}{english}"
    assert assistant.issue_language(make_issue(body=german), []) == "de"
    area = f"### Area\n\n{prefix}Live card\n"
    assert assistant.form_labels(make_issue(body=area), config) == []
    denial = f"{prefix}This doesn't close #12"
    assert not assistant.denies_closing(denial, "owner/project", 12)
    links = f'{prefix}[log]({ATTACHED}home-assistant.log) <img src="{UPLOADED}">'
    assert assistant.shown_links(links) == []
    assert assistant.attachments_of(make_issue(body=links), [], "owner/project") == []
    # The box reads the text as stored as well: below the element, it still keeps
    # the AI out, and one that the page shows above stays ticked.
    box = "- [X] Don't let the AI assistant read this issue.\n"
    below = f"{BUG_BODY}\n### Automated analysis\n\n{prefix}\n{box}"
    assert assistant.box_ticked(below, CONFIG)
    shown = f"{BUG_BODY}\n### Automated analysis\n\n{box}\n{prefix}Xyzzy\n"
    assert assistant.box_ticked(shown, CONFIG)
    assert not assistant.box_ticked(shown.replace("[X]", "[ ]"), CONFIG)


def test_a_row_that_the_block_surely_holds_reads_a_tag_as_one():
    """In the HTML block, `<div<svg>` is one tag, as GitHub's HTML parser reads it,
    and what follows the `<source>` shows; and so it does below a list item where
    CommonMark reads a tag, an instruction or a code span that holds the `<svg>`, or
    where the `<svg>` or the void tag closes itself. A tab before the row counts as
    the columns up to its next stop of four, as GitHub counts them."""
    for text in (
        "<div>\n> <div<svg><source>Plugh\n\nXyzzy",
        "- <div>\n  > <div<svg><source>Plugh\n\nXyzzy",
        "- <div>\n   > <div<svg><source>Plugh\n\nXyzzy",
        "- <div>\n  <div<svg><source>Plugh\n\nXyzzy",
        "- <div>\n\t> <div<svg><source>Plugh\n\nXyzzy",
        "- <div>\n \tZqb <x<video>Plugh\n\nXyzzy",
        "10. <div>\n\tZqb <x<video>Plugh\n\nXyzzy",
        "- Zqa\n\n  <div>\n  > <div<svg><source>Plugh\n\nXyzzy",
        "- Zqa\n\n  <div>\n  <x<video>Plugh\n\nXyzzy",
        "- Zqa\n\n  <div>\n\t> Zqb <x<video>Plugh\n\nXyzzy",
        "> <div>\n> <div<svg><source>Plugh\n\nXyzzy",
        "> <div>\n>\tZqb <x<video>Plugh\n\nXyzzy",
        ">> <div>\n> > <div<svg><source>Plugh\n\nXyzzy",
        "> - <div>\n>   <div<svg><source>Plugh\n\nXyzzy",
        "1. <div>\n   > Zqb <x<video>Plugh\n\nXyzzy",
        # The first row of the block, which it holds.
        "- <div><x<svg><source>Plugh\n\nXyzzy",
        # At the start of the row, these start an HTML block of their own.
        "- <div>\n> <div <svg><source>Plugh\n\nXyzzy",
        "- <div>\n> <?x<svg><source>Plugh\n\nXyzzy",
        "- <div>\n> <![CDATA[<svg><source>Plugh\n\nXyzzy",
        # CommonMark reads a tag, an instruction or a code span that holds it.
        '- <div>\n> <x y="<svg>"><source>Plugh\n\nXyzzy',
        "- <div>\n> <?x<svg>?><source>Plugh\n\nXyzzy",
        "- <div>\n> `<x<svg><source>`Plugh\n\nXyzzy",
        # The `<svg>` or the void tag closes itself.
        "- <div>\n> <x<svg/><source>Plugh\n\nXyzzy",
        "- <div>\n> <x<svg><source/>Plugh\n\nXyzzy",
    ):
        read = assistant.shown_text(text)[0]
        assert "Plugh" in read and "Xyzzy" in read, text


def test_an_end_tag_ends_an_element_in_a_tag_below_a_block():
    """The `</svg>` or `</video>` after the element that the paragraph's reading of
    the row starts ends it, as GitHub does: what follows it shows and is read."""
    for prefix in ("- <div>\n> ", "- Zqa\n\n  <div>\n> ", "> <div>\n"):
        for element in ("<svg><source>Plugh</svg> Zqz", "<video>Plugh</video>Zqz"):
            read = assistant.shown_text(f"{prefix}Zqb <x{element}\n\nXyzzy")[0]
            assert "Zqz" in read and "Plugh" not in read, (prefix, element)


# Inside `<svg>` and `<math>`, GitHub's parser makes no element void, and none breaks
# out of them: a `<br>`, `<hr>`, `<img>` or `<source>` there holds what follows it, of
# which GitHub writes nothing, and its sanitizer drops the tags of `<svg>` and
# `<math>` and keeps their text (`gh api -X POST markdown` with the mode gfm,
# 2026-11-22 and 23). The cleaning takes out what any void tag holds there, to the
# end tag that closes the outermost `<svg>` or `<math>`, or to the end of the
# paragraph or the heading, or in an HTML block or a list item to the end of the
# text; the tag stays, and a space in the place of what it holds.
VOID_IN_SVG = [
    ("A\n\n<svg><br> inner\n\nafter", "A\n\n \n\nafter"),
    ("a <svg><br> inner</svg> b", "a   b"),
    ("a <math><br> inner</math> b", "a   b"),
    ("a <SVG><Br> inner</svg> b", "a   b"),
    ("a <svg><hr> inner</svg> b", "a   b"),
    ('a <svg><img src=x alt="alt words"> inner</svg> b', "a   b"),
    ("a <svg><source><b>x</b> inner</svg> b", "a   b"),
    ("a <svg><br> inner\nnext row", "a "),
    ("# a <svg><br> inner\n\nafter", "# a  \n\nafter"),
    ("> a <svg><br> inner\n>\n> after", "> a  \n>\n> after"),
    ("Value<svg><br>x</svg>Error", "Value Error"),
    # Every name of a void element counts, a tag with a `/` at the end of a value
    # holds what follows it, and an inner end tag ends nothing.
    ("a <svg><input> inner</svg> b", "a   b"),
    ("a <svg><br class=x/> inner</svg> b", "a   b"),
    ("a <svg><svg><br> inner</svg> more</svg> b", "a   b"),
    ("a <svg><br> inner <svg/> more</svg> b", "a   b"),
    # In an HTML block, an end tag ends it, and a quoted value that never ends
    # hides the rest of the text.
    ("<div>\n<svg>\n<br> inner\n</svg>\n\nafter", "\n\n \n\nafter"),
    ('<div>\n<svg><br title="x\n\nafter', "\n"),
    # Integration points count as none: GitHub's `<title>` of SVG isn't one.
    ("a <math><mi>x</mi><br> inner</math> b", "a x  b"),
    ("<svg><foreignObject><svg><br> inner", ""),
    # An `<svg>` that starts an HTML block stays open past blank rows; what a void
    # element holds in a paragraph ends at its end, and in a block at the end of
    # the text, as in a list item.
    ("<svg>\n\na <br> inner\n\nafter", "\n\na  \n\nafter"),
    # Past the end of a paragraph, the next void tag or hidden element is read as
    # ever, also after a hidden element.
    ("<svg>\n\na <br> inner\n\nb <br> more", "\n\na  \n\nb "),
    ("a <svg><br> inner\n\n<video>more</video> b", "a  \n\n b"),
    ("<svg>\n\na <video>inner\n\nb <br> more", "\n\na \n\nb "),
    ("<svg>\n\n<hr>\n\nafter\n\n- list\n\n# head", "\n\n"),
    ("<div><svg><br> inner</div> after", ""),
    ("- a <svg><br> inner\n- after", "- a "),
    # An `<svg>` of a paragraph closes at its end.
    ("a <svg>\n\nb <br> c", "a \n\nb  c"),
    # An end tag counts only where it surely is one: not with a blank before its
    # `>`, not after a `\\` or after a backtick, which may start code that holds it.
    ("a <svg><br> inner</svg > more", "a "),
    ("a <svg><br> inner \\</svg> more", "a "),
    ("a <svg><br> inner `</svg>` more", "a "),
    ("a <svg><br> inner\n    </svg> more", "a "),
    # Outside `<svg>` and `<math>`, and after a tag that closes itself, a void tag
    # holds nothing, nor does one in code.
    ("a <br> b", "a  b"),
    ("<svg></svg><br> x", " x"),
    ("<svg/><br> x", " x"),
    ("a <svg><br/> x</svg> b", "a  x b"),
    ("a <svg>x</svg> b", "a x b"),
    ("a <svg><b>x</b> y</svg> b", "a x y b"),
    ("a <svg><p>x</p></svg> b", "a x b"),
    ("a `<svg>` <br> b", "a ``  b"),
    ("```\n<svg>\n```\n\na <br> b", "```\n\n```\n\na  b"),
    # Where a tag before it closes the `<p>` of its paragraph, an `<svg>` or `<math>`
    # stays open past the end of the paragraph, and a void tag in it hides the rest
    # of the text, or up to a `</svg>` alone on a later row (2026-11-23): a start
    # tag of a name outside PHRASING, `</p>`, and the end tag of an element around
    # the paragraph or of any other name outside PHRASING, also in a heading, a
    # quote and a cell, and also one that CommonMark hands on after an autolink
    # that can't hold a `<`.
    ("</pre><div><svg><br>\n\nXyzzy", ""),
    ("x <div><svg><br>Plugh\n\nXyzzy\n\n</p>\n\nAfter", "x "),
    ("x <div><svg><br>Plugh\n\nXyzzy\n\n<div>\nInner\n</div>\n\nAfter", "x "),
    ("<div>\n\nx </div><svg><br>Plugh\n\nXyzzy", "\n\nx "),
    ("<details open>\n\nx </details><svg><br>Plugh\n\nXyzzy", "\n\nx "),
    ("<ul><li>\n\nx </li><svg><br>Plugh\n\nXyzzy", "\n\nx "),
    ("x <div>\n\ny </div><svg><br>Plugh\n\nXyzzy", "x \n\ny "),
    ("> x <div><svg><br>Plugh\n>\n> Xyzzy\n\nAfter", "> x "),
    ("x <div><svg><br>Plugh\n\nXyzzy\n\n</div>\n\nAfter", "x "),
    ("x <div><svg><br>Plugh\n\nXyzzy\n\n</svg>\n\nAfter", "x  \n\nAfter"),
    ("# x </h1><svg><br>Plugh\n\nXyzzy", "# x "),
    ("| a |\n|---|\n| x </table><svg><br>Plugh |\n\nXyzzy", "| a |\n|---|\n| x "),
    ("> x </blockquote><svg><br>Plugh\n>\n> Xyzzy", "> x "),
    ("x <https://e.com/<div>> <svg><br>Plugh\n\nXyzzy", "x > "),
    ("x <hr><svg><br>Plugh\n\nXyzzy", "x "),
    ("x <div><math><br>Plugh\n\nXyzzy", "x "),
    ('x <div><SVG width="1"><br>Plugh\n\nXyzzy', "x "),
    ("x <div><svg><br>Plugh\r\n\r\nXyzzy", "x "),
    ("x \\\\<div><svg><br>Plugh\n\nXyzzy", "x \\\\"),
    # In a later paragraph, whose `<p>` GitHub opens inside the element, a void tag
    # holds to the end of that paragraph, or to the end of the text where an end
    # tag before it closes that `<p>`.
    ("</pre><div><svg>\n\n<br>Plugh\n\nXyzzy", "\n\n \n\nXyzzy"),
    ("</pre><div><svg>\n\nb <img src=x> Plugh\n\nXyzzy", "\n\nb  \n\nXyzzy"),
    ("x <div><svg>\n\ny </p><br>Plugh\n\nXyzzy", "x \n\ny "),
    # An end tag inside the element counts too: a `</p>` closes the element with the
    # `<p>`, so that an `<svg>` after it stays open, which the cleaning can't tell
    # apart from an end tag that closes nothing, as GitHub shows `Xyzzy` of
    # `x <svg></p><br>Plugh`.
    ("<svg></p><svg><hr>\n\nXyzzy", ""),
    ("x <svg></p><br>Plugh\n\nXyzzy", "x "),
    # The element stays open with what the void tag holds, also where a quote ends
    # the paragraph and an `<svg>` or `<math>` opens in it.
    ("x <svg></p><br>\n> <math>\n\nXyzzy", "x "),
    ("<svg></e><source>\n><math\n\nXyzzy", ""),
    # A tag that closes the `<p>` in the content of a hidden element closes the
    # element as well, and a void tag of an `<svg>` after it hides the rest.
    ("<video><details><svg><hr>\n\nXyzzy", ""),
    ("x <video><div><svg><br>Plugh\n\nXyzzy", "x "),
    ("x <rp><div><svg><br>Plugh\n\nXyzzy", "x "),
    ("x <video><svg><br>Plugh\n\nXyzzy", "x \n\nXyzzy"),
    # There, the cleaning doesn't look ahead for the end tag of the `<svg>`, on the
    # safe side, though GitHub shows what follows it.
    ("x <div><video><svg><br></svg></video> Plugh\n\nXyzzy", "x "),
    # A tag of a name of PHRASING closes no `<p>`, nor does one that is none: after
    # a `\\`, in a code span. In a heading, a start tag doesn't, and inside the
    # element neither does a start tag.
    ("x <span><svg><br>Plugh\n\nXyzzy", "x  \n\nXyzzy"),
    ("x <label><svg><br>Plugh\n\nXyzzy", "x  \n\nXyzzy"),
    ("x </b><svg><br>Plugh\n\nXyzzy", "x  \n\nXyzzy"),
    ("<b>\n\nx </b><svg><br>Plugh\n\nXyzzy", "\n\nx  \n\nXyzzy"),
    ("x <b></b><span>a</span><svg><br>Plugh\n\nXyzzy", "x a \n\nXyzzy"),
    ("x \\<div><svg><br>Plugh\n\nXyzzy", "x \\ \n\nXyzzy"),
    ("x `<div>` <svg><br>Plugh\n\nXyzzy", "x ``  \n\nXyzzy"),
    ("# x <div><svg><br>Plugh\n\nXyzzy", "# x  \n\nXyzzy"),
    ("a\n   # x <div><svg><br>Plugh\n\nXyzzy", "a\n   # x  \n\nXyzzy"),
    ("x <svg><div><br>Plugh\n\nXyzzy", "x  \n\nXyzzy"),
    ("x <div><svg>\n\ny <div><br>Plugh\n\nXyzzy", "x \n\ny  \n\nXyzzy"),
    ("x <div><svg>\n\ny <table><br>Plugh\n\nXyzzy", "x \n\ny  \n\nXyzzy"),
    # A `#` indented by four columns or a tab starts no heading, and its row goes
    # on the paragraph above it.
    ("a\n    # x <svg><br>Plugh\nmore\n\nXyzzy", "a\n    # x  \n\nXyzzy"),
    ("a\n\t# x <svg><br>Plugh\nmore\n\nXyzzy", "a\n\t# x  \n\nXyzzy"),
    # A tag, an instruction, a declaration, CDATA or `</` without a name that its
    # HTML block ends without its `>` takes the start tag of the next block that
    # GitHub writes: a paragraph, a heading or a table there has no element of its
    # own, so that an `<svg>` in it stays open past its end, and a void tag in it
    # hides the rest of the text (2026-11-23).
    ("<div\n\n<svg><source>\n\nZqtail", "\n"),
    *(
        (f"Alpha\n\n{opener}\n\n<svg><br>Plugh\n\nZqtail\n\n- Wumpus", "Alpha\n\n\n")
        for opener in (
            "<div",
            "<DIV",
            "<div class=x",
            "<div t=",
            '<div title="a"',
            "</div",
            "<details",
            "<table",
            "<h1",
            "<ul",
            "<section",
            "<blockquote",
            "<hr",
            "<li",
            "<td",
            "<tr",
            "<option",
            "<html",
            "<body",
            "<link",
            "<div\nmore words",
            "<div><?",
            "<div><![CDATA[",
            "<div><!X y",
        )
    ),
    # Also a tag of any name on a later row of a block, and markup that starts it,
    # which ends at the end of the block, not at the `>` of the next one.
    *(
        (f"Alpha\n\n{opener}\n\n<svg><br>Plugh\n\nZqtail\n\n- Wumpus", "Alpha\n\n\n\n")
        for opener in (
            "<div>\n<span",
            "<div>\n<b class=x",
            "<x-y>\n<span",
            "<details>\n<span",
            "<div>\n</1",
            "<div>\n<?x",
            "<div>\n<!x",
            "<div>\n<![CDATA[ x",
        )
    ),
    (
        "Alpha\n\n<div>a</div>\n<div\n\n<svg><br>Plugh\n\nZqtail\n\n- Wumpus",
        "Alpha\n\na\n\n",
    ),
    # Wherever the block stands, after as many blank rows as there are.
    ("Alpha\n<div\n\n<svg><br>Plugh\n\nZqtail\n\n- Wumpus", "Alpha\n\n"),
    ("# H\n\n<div\n\n<svg><br>Plugh\n\nZqtail\n\n- Wumpus", "# H\n\n\n"),
    ("```\nx\n```\n<div\n\n<svg><br>Plugh\n\nZqtail", "```\nx\n```\n\n"),
    ("   <div\n\n<svg><br>Plugh\n\nZqtail\n\n- Wumpus", "   \n"),
    ("Alpha\n\n<div\n\n\n<svg><br>Plugh\n\nZqtail", "Alpha\n\n\n\n"),
    ("Alpha\n\n<div\n  \n<svg><br>Plugh\n\nZqtail", "Alpha\n\n  \n"),
    ("Alpha\r\n\r\n<div\r\n\r\n<svg><br>Plugh\r\n\r\nZqtail", "Alpha\r\n\r\n\r\n"),
    # Whatever the element and the void tag.
    ("<div\n\n<svg><hr>Plugh\n\nZqtail", "\n"),
    ("<div\n\n<svg><img src=x>Plugh\n\nZqtail", "\n"),
    ("<div\n\n<math><br>Plugh\n\nZqtail", "\n"),
    ("<div\n\n<SVG><BR>Plugh\n\nZqtail", "\n"),
    ("<div\n\nx <svg><br>Plugh\n\nZqtail", "\nx "),
    ("<div\n\n<b><svg><br>Plugh\n\nZqtail", "\n"),
    ("<div\n\n<span>x</span><svg><br>Plugh\n\nZqtail", "\nx"),
    ("<div\n\n<svg>Plugh\n\n<br>Quux\n\nZqtail", "\nPlugh\n\n \n\nZqtail"),
    # A heading, a setext heading and a table lose their element as well, and so does
    # a paragraph with a footnote after it.
    ("<div\n\n# <svg><br>Plugh\n\nZqtail", "\n# "),
    ("<div\n\n<svg><br>Plugh\n---\n\nZqtail", "\n"),
    ("<div\n\n| <svg><br>Plugh |\n|---|\n\nZqtail", "\n| "),
    ("<div\n\n| a |\n|---|\n| <svg><br>Plugh |\n\nZqtail", "\n| a |\n|---|\n| "),
    ("<div\n\n<svg><br>Plugh\n\nZqtail\n\n[^1]: note\n\nAfter[^1]", "\n"),
    # In a quote, the next block in the same quote, and the end of the quote ends
    # nothing, on the safe side, as GitHub ends the element there.
    (
        "> Alpha\n>\n> <div\n>\n> <svg><br>Plugh\n>\n> Zqtail\n\nAfter",
        "> Alpha\n>\n> >\n> ",
    ),
    (
        "> > Alpha\n> >\n> > <div\n> >\n> > <svg><br>Plugh\n> >\n> > Zqtail\n\nAfter",
        "> > Alpha\n> >\n> > > >\n> > ",
    ),
    ("<details>\n\n<div\n\n<svg><br>Plugh\n\nZqtail\n\n</details>\n\nAfter", "\n\n\n"),
    ("<div\n\n<svg><br>Plugh</div> Quux\n\nZqtail", "\n"),
    # An HTML block right below the paragraph of an open `<svg>` or `<math>`, which
    # interrupts it or follows a heading, a list item, a fence or a rule that ends it:
    # GitHub ends the paragraph with its `</p>` above the block, and an `<svg>` that
    # opens in the block stays open to its `</svg>` or the end of the text, also
    # inside what a void tag of the paragraph holds, with what a void tag in it holds
    # (`gh api markdown`, 2026-11-29).
    ("a<svg>\n<div><svg><br>Plugh\n\nZqtail", "a\n"),
    ("<svg><div>\n<div><svg><source>\n\nZqtail", "\n"),
    ("a <svg><br>\n<div><svg><br>Plugh\n\nZqtail", "a "),
    ("a <math>\n<details><svg><hr>Plugh\n\nZqtail", "a \n"),
    ("> a <svg>\n> <div><svg><br>Plugh\n>\n> Zqtail", "> a \n> "),
    ("a <svg>Quux\n# Head\n<div><svg><br>Plugh\n\nZqtail", "a Quux\n# Head\n"),
    ("a <svg>Quux\n- Item\n<div><svg><br>Plugh\n\nZqtail", "a Quux\n- Item\n"),
    (
        "a <svg>Quux\n```\ncode\n```\n<div><svg><br>Plugh\n\nZqtail",
        "a Quux\n```\ncode\n```\n",
    ),
    ("a <svg>Quux\n***\n<div><svg><br>Plugh\n\nZqtail", "a Quux\n***\n"),
    ("a <svg>\n<div><svg>Quux\n<source>Plugh\n\nZqtail", "a \nQuux\n"),
    # In a later paragraph, the void tag holds the rest of its own paragraph alone,
    # and a `</svg>` of the block ends what it holds, as on GitHub.
    (
        "a <svg>\n<div><svg>Quux\n\nWord<br>Plugh\n\nZqtail",
        "a \nQuux\n\nWord \n\nZqtail",
    ),
    (
        "a <svg>\n<div><svg><br>Plugh\n\nQuux</svg> After\n\nZqtail",
        "a \n  After\n\nZqtail",
    ),
    (
        "a <svg><br>\n<div><svg><br>Plugh\n\nQuux</svg> After\n\nZqtail",
        "a   After\n\nZqtail",
    ),
    # On the safe side, an element of the paragraph stays open where GitHub ends the
    # element of the block before its end: at a `</svg>` on the row of the block,
    # where the page shows `After` and `Zqtail`; at the end of a quote, where it shows
    # `Zqg`; and inside an `<svg>` of an earlier block, where it shows `Zqc`, `Zqd`,
    # `Zqe` and `Zqf`. A change that reads them as GitHub does shows here.
    ("a <svg>\n<div><svg><source>Quux</svg>After\n\nZqtail", "a \n"),
    ("> > Zqa <svg>Zqb\n> <div>Zqd<svg>Zqe<br>Zqf\n\nZqg", "> > Zqa Zqb\n> ZqdZqe"),
    (
        "<div><svg>\n\nZqa <svg><br>Zqb\n<div><svg>Zqc\n\nZqd</svg>Zqe\n\nZqf",
        "\n\nZqa ",
    ),
    # And where the block's `<svg>` sits above the element of the paragraph, which
    # stays open below it, past a `</div>` or a `</p>` in it: the page shows `Zqc`,
    # `Zqd`, `Zqe` and `Zqf`, and the void tag of the later paragraph holds nothing
    # there, as on GitHub (`gh api markdown`, 2026-11-29).
    (
        "Zqa <svg><br>Zqb\n<div><svg>Zqc</div><svg>Zqd</svg>Zqe\n\nZqf</svg>Zqg<br>Zqk"
        "\n\nZqh",
        "Zqa  ZqgZqk\n\nZqh",
    ),
    (
        "Zqa <svg><br>Zqb\n<div><svg>Zqc</p><svg>Zqd</svg>Zqe\n\nZqf</svg>Zqg<br>Zqk"
        "\n\nZqh",
        "Zqa  ZqgZqk\n\nZqh",
    ),
    # What stays: a tag that starts no block, as GitHub shows `<span` as text; a tag
    # that ends; `<pre`; a start tag named `p`, which GitHub reads as a `<p>` that
    # the paragraph's `</p>` closes, but not `</p`; a row right below the tag, which
    # the tag takes in; a later paragraph; a quote, a rule, a fence, code and a
    # comment as the next block, which keep the elements of their paragraphs; the
    # end of the quote, whose end tag the tag takes; and `</svg>` alone on a row.
    ("<span\n\n<svg><br>Plugh\n\nZqtail", "<span\n\n \n\nZqtail"),
    ("<a\n\n<svg><br>Plugh\n\nZqtail", "<a\n\n \n\nZqtail"),
    ("<div/\n\n<svg><br>Plugh\n\nZqtail", "<div/\n\n \n\nZqtail"),
    ("<div>\n\n<svg><br>Plugh\n\nZqtail", "\n\n \n\nZqtail"),
    ("<pre\n\n<svg><br>Plugh\n\nZqtail", "Plugh\n\nZqtail"),
    ("<p\n\n<svg><br>Plugh\n\nZqtail", "\n \n\nZqtail"),
    ("<P class=x\n\n<svg><br>Plugh\n\nZqtail", "\n \n\nZqtail"),
    ("</p\n\n<svg><br>Plugh\n\nZqtail", "\n"),
    ("<div\n<svg><br>Plugh\n\nZqtail", "Plugh\n\nZqtail"),
    ("<div\n\nfirst words\n\n<svg><br>Plugh\n\nZqtail", "\nfirst words\n\n \n\nZqtail"),
    ("<div\n\n> <svg><br>Plugh\n\nZqtail", "\n>  \n\nZqtail"),
    ("<div\n\n---\n\n<svg><br>Plugh\n\nZqtail", "\n---\n\n \n\nZqtail"),
    ("<div\n\n***\n<svg><br>Plugh\n\nZqtail", "\n***\n \n\nZqtail"),
    ("<div\n\n```\n<svg><br>Plugh\n```\n\nZqtail", "\n```\nPlugh\n```\n\nZqtail"),
    ("<div\n\n    <svg><br>Plugh\n\nZqtail", "\n     \n\nZqtail"),
    ("<div\n\n<!-- c -->\n\n<svg><br>Plugh\n\nZqtail", "\n\n\n \n\nZqtail"),
    ("<div\n\n<svg><br>Plugh\n\n</svg>\n\nZqtail", "\n \n\nZqtail"),
    ("<div\n\n<svg><br>Plugh</svg> Quux\n\nZqtail", "\n  Quux\n\nZqtail"),
    ("> <div\n\n<svg><br>Plugh\n\nZqtail", "> \n \n\nZqtail"),
    ("> <div\n>\n<svg><br>Plugh\n\nZqtail", "> >\n \n\nZqtail"),
    ("> <div\n>\n>> <svg><br>Plugh\n\nZqtail", "> >\n>>  \n\nZqtail"),
    # A list item, in which every paragraph reads as one without its element already.
    ("- <div\n\n  <svg><br>Plugh\n\n  Zqtail\n\nAfter", "- \n  "),
    ("<div\n\n- <svg><br>Plugh\n\nZqtail", "\n- "),
    # A list item that interrupts the paragraph of an open `<svg>`, at whose end
    # GitHub ends what opens in it, and a void tag that the block holds itself, which
    # holds no more than the paragraph above it.
    ("a <svg>\n- <svg><br>Plugh\n\nZqtail", "a \n-  \n\nZqtail"),
    ("a <svg>\n<div><br>Plugh\n\nZqtail", "a \n \n\nZqtail"),
]


@pytest.mark.parametrize(("text", "shown"), VOID_IN_SVG)
def test_what_a_void_element_holds_inside_svg_or_math_is_hidden(text, shown):
    assert assistant.shown_text(text) == (shown, 0)


@pytest.mark.parametrize(("text", "shown"), VOID_IN_SVG)
def test_both_readings_leave_the_same_text_of_a_void_element(text, shown):
    """The cleaning reads the HTML alone, or as spans beside the structures that go
    with it: both leave the same text, with a space in the place of what a void
    element holds."""
    spaced, kept, cut = assistant.shown_spans(text)
    assert len(spaced) == len(text)
    assert ("".join(spaced[start:end] for start, end in kept), cut) == (
        assistant.shown_html(text)
    )
    table = "\n\n| a |\n|---|\n| b | Xyzzy |"
    assert assistant.shown_text(text + table)[0].startswith(shown)


@pytest.mark.parametrize("between", ["\n\n", "\n"])
def test_a_tag_that_its_block_ends_takes_the_block_after_a_definition(between):
    """GitHub writes nothing for a link reference definition where it stands, so a
    tag that its HTML block ends without its `>` takes the start tag of the block
    after it (`gh api -X POST markdown` with the mode gfm, 2026-11-24)."""
    text = f"<div\n\n[x]: https://e.com{between}<svg><br>Plugh\n\nZqtail"
    assert assistant.shown_text(text) == ("\n(link definition removed)" + between, 1)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # A definition over several rows: its destination, its title or its label
        # on the next row. GitHub renders each as `<div><br></div>` (2026-11-24).
        (
            "<div\n\n[x]:\n/u\n\n<svg><br>Plugh\n\nXyzzy",
            "\n(link definition removed)\n\n",
        ),
        (
            '<div\n\n[x]: /u\n"title"\n\n<svg><br>Plugh\n\nXyzzy',
            "\n(link definition removed)\n\n",
        ),
        (
            '<div\n\n[x]: /u\n"title"\n\n<video>Plugh\n\nXyzzy',
            "\n(link definition removed)\n\n",
        ),
        (
            "<div\n\n[x\ny]: /u\n\n<svg><br>Plugh\n\nXyzzy",
            "\n(link definition removed)\n\n",
        ),
        # A paragraph right below the definition, whose start tag the tag takes.
        (
            "<div\n\n[x]: /u\nPlugh <svg><br>Quux\n\nXyzzy",
            "\n(link definition removed)\nPlugh ",
        ),
        # Rows below a definition that no paragraph follows count with it.
        ("<div\n\n[x]: /u\nzz <svg><br>Plugh", "\n(link definition removed)\nzz "),
        (
            "<div\n\n[x]: /u\nzz <svg><br>Plugh\n\n- Xyzzy",
            "\n(link definition removed)\nzz ",
        ),
    ],
)
def test_a_tag_that_its_block_ends_takes_the_block_after_a_definition_over_rows(
    text, shown
):
    assert assistant.shown_text(text)[0] == shown


@pytest.mark.parametrize(
    "text",
    ["<div\n\n# zqh\n<svg><br>Plugh\n\nXyzzy", "<div\n\n## zqh\n<video>Plugh\n\nXyzzy"],
)
def test_a_heading_that_a_tag_takes_leaves_the_paragraph_below_it_its_element(text):
    """The element of an ATX heading ends with its row, so a paragraph right below it
    keeps its `<p>`: GitHub renders `<div>zqh\\n<p><br></p>\\n<p>Xyzzy</p></div>`
    (2026-11-24)."""
    shown = assistant.shown_text(text)[0]
    assert "zqh" in shown
    assert "Plugh" not in shown
    assert shown.endswith("\n\nXyzzy")


def test_a_tag_that_its_block_ends_at_the_end_of_the_text_takes_nothing():
    """After the blank rows and the definitions at the end of the text, no block
    follows whose start tag the tag could take."""
    assert assistant.shown_text("<div\n\n  ") == ("\n  ", 0)
    assert assistant.shown_text("<div\n\n[x]: https://e.com") == (
        "\n(link definition removed)",
        1,
    )
    assert assistant.shown_text("> <div\n>\n> ") == ("> >\n> ", 0)


def test_issue_md_holds_no_word_that_a_void_element_holds_inside_svg():
    """issue.md and the excerpts show the issue and each comment without what a void
    element holds inside `<svg>`, also below an `<svg>` alone on the first row."""
    for body in (
        "Card is empty <svg><br> Xyzzy, a hidden word</svg> today.",
        "<svg>\n\nCard is empty <br> Xyzzy, a hidden word\n\ntoday.",
    ):
        rendered = assistant.render_issue(
            make_issue(body=body), [make_comment(1, "reporter", body, 0)]
        )
        assert "Xyzzy" not in rendered
        assert rendered.count("Card is empty") == 2
        assert rendered.count("today.") == 2
        excerpt = assistant.excerpt(body, 1500)
        assert "Xyzzy" not in excerpt
        assert "today." in excerpt
    # Where a tag before the `<svg>` closes the `<p>` of its paragraph, or a tag that
    # its HTML block ends without its `>` takes it, the void tag holds the rest of
    # the text, of the issue and of each comment, and so does a `<video>`; and of a
    # discussion, its comments and their replies.
    for closed in (CLOSED_P, *TAKEN_P, QUOTED_TAKEN_P, *VOID_P, *INTERRUPTED_P):
        body = f"Card is empty today.\n\n{closed}Xyzzy, a hidden word"
        rendered = assistant.render_issue(
            make_issue(body=body), [make_comment(1, "reporter", body, 0)]
        )
        assert "Xyzzy" not in rendered
        assert rendered.count("Card is empty today.") == 2
        for length in (1500, assistant.MAX_TEXT // 4):
            excerpt = assistant.excerpt(body, length)
            assert "Xyzzy" not in excerpt
            assert "Card is empty today." in excerpt
        assert "Xyzzy" not in assistant.as_shown(body)
        reply = {"user": {"login": "reporter"}, "created_at": "2026-11-29T00:00:00Z"}
        discussion = {
            "number": 104,
            "title": "Help wanted",
            "user": {"login": "reporter"},
            "category": {"name": "Q&A"},
            "state": "open",
            "answered": False,
            "created_at": "2026-11-29T00:00:00Z",
            "body": body,
            "comments": [{**reply, "body": body, "replies": [{**reply, "body": body}]}],
            "comment_count": 1,
        }
        rendered = assistant.render_discussion(discussion)
        assert "Xyzzy" not in rendered, closed
        assert rendered.count("Card is empty today.") == 3


# The smallest text after which an `<svg>` with a void tag in it stays open past the
# end of its paragraph: a stray `</pre>` that starts a paragraph that shows nothing,
# and a `<div>` that closes its `<p>`; the page shows a line break.
CLOSED_P = "</pre><div><svg><br>\n\n"


# The smallest texts after which the next paragraph has no `<p>`: a tag that its HTML
# block ends without its `>` takes it, so that an `<svg>` with a void tag in it and a
# `<video>` stay open past its end; the page shows a line break. Also in a quote, but
# for the answer of a form, which the quote ends.
TAKEN_P = ("<div\n\n<svg><br>\n\n", "<div\n\n<video>x\n\n")


QUOTED_TAKEN_P = "> <div\n>\n> <svg><br>\n>\n> "


# The smallest texts in which a `</p>` in what a void tag inside `<svg>` holds closes
# the `<p>` of its paragraph, so that an `<svg>` with a void tag in it, or a
# `<video>`, after it stays open past its end (2026-11-29); the page shows a line
# break.
VOID_P = ("<svg><br></p><svg><hr>\n\n", "<svg><br></p><video>\n\n")


# The smallest texts in which an HTML block right below the paragraph of an open
# `<svg>` interrupts it, with an `<svg>` and a void tag in the block, which hide the
# rest of the text: after the paragraph's `<svg>` alone, and after what a void tag
# in it holds (2026-11-29); the page shows `a` and a line break.
INTERRUPTED_P = ("a<svg>\n<div><svg><br>\n\n", "a<svg><br>\n<div><svg><br>\n\n")


def test_what_the_assistant_decides_reads_no_word_that_svg_hides(config):
    """The search, the language, the area and the denial of a fix read nothing that
    a void element holds inside `<svg>` or `<math>`, nor a cell that GitHub drops of
    a table on the first row of a footnote or after a tab in a quote; and the box
    stays as it is ticked."""
    for body in (
        "Fails with TypeError <svg><br> ValueError ZeroDivisionError</svg>",
        "<svg>\n\nFails with TypeError <br> ValueError ZeroDivisionError",
        "Fails with TypeError\n\n>| a |\n>|---|\n>\t| b | ValueError |",
        "Fails with TypeError [^1]\n\n[^1]: | a |\n    |---|\n    | b | ValueError |",
        "Fails with TypeError <div><svg><br>\n\nValueError ZeroDivisionError",
        f"Fails with TypeError\n\n{CLOSED_P}ValueError ZeroDivisionError",
        *(
            f"Fails with TypeError\n\n{taken}ValueError ZeroDivisionError"
            for taken in (*TAKEN_P, QUOTED_TAKEN_P, *VOID_P, *INTERRUPTED_P)
        ),
    ):
        terms = assistant.search_terms(make_issue(body=body))
        assert "typeerror" in terms, body
        assert "valueerror" not in terms, body
        assert "zerodivisionerror" not in terms, body
    english = "The card stays empty after the update. It shows nothing at all."
    for german in (
        f"{SHORT_GERMAN} <svg><br> {english}",
        f"{SHORT_GERMAN} <div><svg><br>\n\n{english}",
        *(
            f"{SHORT_GERMAN}\n\n{taken}{english}"
            for taken in (*TAKEN_P, QUOTED_TAKEN_P, *VOID_P, *INTERRUPTED_P)
        ),
    ):
        assert assistant.issue_language(make_issue(body=german), []) == "de"
    for area in (
        "### Area\n\n<svg><br> Live card</svg>\n",
        f"### Area\n\n{CLOSED_P}Live card\n",
        *(f"### Area\n\n{taken}Live card\n" for taken in (*TAKEN_P, *VOID_P)),
        *(
            f"### Version\n\n1.0 {taken}### Area\n\nLive card\n"
            for taken in INTERRUPTED_P
        ),
    ):
        assert assistant.form_labels(make_issue(body=area), config) == []
    for denial in (
        "<svg><br>This doesn't</svg> close #12",
        f"{CLOSED_P}This doesn't close #12",
        *(f"Fixes #12 {taken}This doesn't close #12" for taken in INTERRUPTED_P),
        *(
            f"{taken}This doesn't close #12"
            for taken in (*TAKEN_P, QUOTED_TAKEN_P, *VOID_P)
        ),
    ):
        assert not assistant.denies_closing(denial, "owner/project", 12)
    for box in (
        "- [X] <svg><br> Don't let the AI assistant read this issue.</svg>\n",
        f"{CLOSED_P}- [X] Don't let the AI assistant read this issue.\n",
        *(
            f"{taken}- [X] Don't let the AI assistant read this issue.\n"
            for taken in (*TAKEN_P, *VOID_P, *INTERRUPTED_P)
        ),
    ):
        body = f"{BUG_BODY}\n### Automated analysis\n\n{box}"
        assert assistant.box_ticked(body, CONFIG)


def test_where_github_hides_the_rest_it_hides_the_footnotes():
    """GitHub shows the footnotes after the end of the text, inside an element or a
    comment that runs on to that end (`gh api -X POST markdown` with the mode gfm,
    2026-11-21)."""
    for start in ("<video>", "<div>\n<!--"):
        text = f"[^1]: hidden\n\nSee [^1].\n\n{start}\n\nhidden"
        assert "hidden" not in assistant.shown_text(text)[0]
        # Also where the footnote is the last block before the rest.
        text = f"See [^1].\n\n[^1]: hidden\n\n{start}\n\nhidden"
        assert "hidden" not in assistant.shown_text(text)[0]
        # And where a definition comes before it, on the second row.
        text = f"[b]: /x\n[^1]: hidden\n\nSee [^1].\n\n{start}\n\nhidden"
        assert "hidden" not in assistant.shown_text(text)[0]
    # A comment in a footnote hides only what follows it.
    text = "x[^1]\n\n[^1]: a\n\n    <div> <!--\n    hidden"
    assert assistant.shown_text(text) == ("x[^1]\n\n[^1]: a\n\n     ", 0)


def test_tags_that_may_hide_more_take_out_more():
    """Where it is hard to tell, the cleaning takes out what GitHub shows: a `<!--`
    that starts a row in a tag may start a comment, and in a quote the next block
    may be in the same quote."""
    for text in ("<div\n<!--\nhidden\n>shown", "> <div\n>\n> <p\nhidden\n>shown"):
        assert "shown" not in assistant.shown_text(text)[0]


def markers(text):
    """The marker words of a text: zqa, zqb and so on."""
    return sorted(set(re.findall(r"zq[a-z]", text)))


# Texts with an instruction, a declaration, a section of CDATA, `</` without a name or
# a comment, and the marker words of each that GitHub's renderer shows (`gh api -X
# POST markdown` with mode gfm, 2026-11-20); it hides the others.
MARKUP_SHOWN = [
    # In a paragraph, as CommonMark reads them up to their end, and GitHub's HTML
    # parser up to their first `>`.
    ("x <?php zqa ?> y\n\nzqd", ["zqd"]),
    ("x <? zqa > zqb ?> zqc\n\nzqd", ["zqb", "zqc", "zqd"]),
    ("x <![CDATA[ zqa > zqb ]]> zqc", ["zqb", "zqc"]),
    ("> x <? zqa\n> zqb ?> zqc\n\nzqd", ["zqc", "zqd"]),
    ("> x <!X zqa\n> zqb> zqc\n\nzqd", ["zqc", "zqd"]),
    # What follows the first `>` of an instruction up to its end is HTML as well.
    ("x <? zqa > </ zqb> ?> zqc\n\nzqd", ["zqc", "zqd"]),
    ("x <? zqa > <![CDATA[zqb ?> zqc\n\nzqd", ["zqc", "zqd"]),
    ("x <? zqa > <b zqb</ c> ?> zqd", ["zqd"]),
    # As a block, which only its end ends, also below a paragraph.
    ("x\n\n<?php zqa ?>\n\nzqd", ["zqd"]),
    ("x\n\n<![CDATA[ zqa ]]>\n\nzqd", ["zqd"]),
    ("x\n\n<![CDATA[ zqa > zqb ]]>\n\nzqd", ["zqb", "zqd"]),
    ("<!X zqa\nzqb> zqc\n\nzqd", ["zqc", "zqd"]),
    ("x\n\n<!X zqa\n\nzqd", []),
    ("x\n<!X zqa\n\nzqd", []),
    ("x\n<? zqa\n\nzqd", []),
    # In a quote or a list item, whose end ends the block.
    ("> <? zqa\n> zqb\n\nzqd", ["zqd"]),
    ("> <? zqa\nzqb\n\nzqd", ["zqb", "zqd"]),
    ("> <? zqa\n> zqb > zqc\n\nzqd", ["zqc", "zqd"]),
    ("- <!X zqa\n  zqb\n\nzqd", ["zqd"]),
    # In a row of an HTML block, also `</` without a name and `<!` but for a
    # comment, up to the first `>`, or up to the end of the block, and on into the
    # next block.
    ("<div>\nx <? zqa > zqb\n\nzqd", ["zqb", "zqd"]),
    ("<div>\nx <![CDATA[ zqa\n\nzqd", ["zqd"]),
    ("<div>\nx <!X zqa\n\nzqd", ["zqd"]),
    ("<div>\nx </ zqa> zqb\n\nzqd", ["zqb", "zqd"]),
    ("<div>\n<!- zqa> zqb\n\nzqd", ["zqb", "zqd"]),
    ("<div>\nx <? zqa\n\n<script zqb>\n\nzqd", ["zqd"]),
    # Markup that starts a later row of the block of a block tag at the top of the
    # text ends at the end of that block too, not at a `>` of a later block: the
    # block of the tag holds the row (2026-11-24). Where a row above starts a block
    # of a kind with an end of its own, or the block of the tag is none, the row
    # starts a block of its own.
    ("<div>\n<!X zqa\n\nzqb> zqc\n\nzqd", ["zqb", "zqc", "zqd"]),
    ("<div>\n<? zqa\n\nzqb <b>zqc</b>\n\nzqd", ["zqb", "zqc", "zqd"]),
    ("<div>\n<? zqa\n\nzqb ?> zqc\n\nzqd", ["zqb", "zqc", "zqd"]),
    ("<div>\n<? zqa ?>\n\nzqb\n\nzqd", ["zqb", "zqd"]),
    ("<!X zqa\n<div>\n<? zqb\n\nzqc\n\nzqd", []),
    ("x\n<x-y>\n<? zqa\n\nzqb\n\nzqd", []),
    ("```\n<div>\n```\n<? zqa\n\nzqb\n\nzqd", []),
    # A comment of a block ends only at a `-->` that the block holds.
    ("1. <!--<b>\n-->\n\nzqd", []),
    ("> <!-- zqa\nzqb -->\n\nzqd", []),
    ("- <!-- zqa\nzqb -->\n\nzqd", []),
    ("x\n\n<div>\n<!-- zqa\n\nzqb--> zqc\n\nzqd", []),
    ("- <!-- zqa\n  zqb -->\n\nzqd", ["zqd"]),
    ("- <!-- zqa\n\n  zqb -->\n\nzqd", ["zqd"]),
    ("> <!-- zqa\n> zqb -->\n\nzqd", ["zqd"]),
    # What GitHub shows as text: `</` without a name, `<` and `!` without a letter,
    # and markup in a paragraph whose end doesn't follow in it, or in fenced code.
    ("x </ zqa> y\n\nzqd", ["zqa", "zqd"]),
    ("x <!X zqa\n\nzqd", ["zqa", "zqd"]),
    ("x <!-x zqa> zqb", ["zqa", "zqb"]),
    ("x <? zqa\n\nzqb ?> zqc", ["zqa", "zqb", "zqc"]),
    ("x <? zqa > zqb\n\nzqd", ["zqa", "zqb", "zqd"]),
    ("x <? zqa > zqb\n\nzqc ?> zqd", ["zqa", "zqb", "zqc", "zqd"]),
    ("```\n<?php zqa ?>\n```\nzqd", ["zqa", "zqd"]),
    ("> ```\n> <!X zqa\n> ```\n\nzqd", ["zqa", "zqd"]),
]


@pytest.mark.parametrize(("text", "shown"), MARKUP_SHOWN)
def test_the_engine_reads_of_markup_what_github_shows(text, shown):
    read = assistant.shown_text(text)[0]
    assert [marker for marker in markers(text) if marker in read] == shown


@pytest.mark.parametrize(
    ("text", "shown", "cut"),
    [
        # GitHub's renderer reads a declaration only with a capital letter, as
        # CommonMark did before its version 0.30, which reads any letter.
        ("x <!x zqa> zqb\n\nzqd", ["zqa", "zqb", "zqd"], ["zqa"]),
        ("x\n\n<!x zqa\n\nzqd", ["zqa", "zqd"], ["zqa", "zqd"]),
        # Code of a row and indented code, which the cleaning doesn't follow.
        ("x `<? zqa ?>` y", ["zqa"], ["zqa"]),
        ("x\n\n    <?php zqa ?>\n\nzqd", ["zqa", "zqd"], ["zqa"]),
        # A comment that its block doesn't end hides the rest of the text, also
        # past a later `-->` that GitHub reads as its end.
        ("- <!-- zqa\n-->\n\nzqb\n\n<!-- -->\n\nzqd", ["zqd"], ["zqd"]),
        # Markup in a block of a quote that may run on past the quote, where a row
        # may start a block of its own that hides the rest.
        ("<!X zqa\n\n> <div><![CDATA[\nzqb\n<!DOCTYPE zqc\n\nzqd", ["zqb"], ["zqb"]),
        # A row below the block of a tag of another name than a block tag, which
        # starts no block below a paragraph, may start a block of its own.
        ("<x-y>\n<? zqa\n\nzqb\n\nzqd", ["zqb", "zqd"], ["zqb", "zqd"]),
    ],
)
def test_markup_that_may_hide_more_takes_out_more(text, shown, cut):
    """Where it is hard to tell, the cleaning takes out what GitHub shows."""
    read = assistant.shown_text(text)[0]
    assert [marker for marker in shown if marker not in read] == cut
    assert [marker for marker in markers(text) if marker in read] == [
        marker for marker in shown if marker not in cut
    ]


def test_markup_of_a_row_goes_without_fenced_code_as_with_it():
    """Without fenced code, a pattern takes out the markup that ends on its row; with
    it, the reading of the tags, which leaves the fenced code as it is."""
    for text in ("x <?a?> y <!X b> z <![CDATA[c]]>", "<?a?>\n<!X>\n<![CDATA[c]]>"):
        fenced = f"{text}\n\n```\n<?a?>\n```"
        assert assistant.strip_html(fenced) == (
            assistant.strip_html(text) + "\n\n```\n<?a?>\n```"
        )


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        # The start of a block of a tag without its end, on the last row, in which
        # a list item could go on.
        ("  <div", "  "),
        # An escaped pipe in the head of a table, which splits no cell.
        ("| a \\| b |\n|---|\n| c |", "| a \\| b |\n|---|\n| c |"),
        # Blocks of tags without their end, one after the other.
        ("<div\nx\n\n" * 2, "\n"),
        # A tag whose value holds the end of a comment, after a comment.
        ("<!-- <a> --><b c='-->'>" * 2, ""),
    ],
    ids=["a tag at the end", "escaped pipes", "blocks of tags", "comment ends"],
)
def test_what_the_page_shows_of_the_shapes_of_the_timing(text, shown):
    """Short texts of shapes that the timing reads at length: its tries run without
    the tracer (#532), so that the parts of the reading that only they and the
    property tests reached were covered by chance, as a run with Python 3.12
    without pytest-xdist missed one (#543). Here they run under the tracer."""
    assert assistant.shown_text(text) == (shown, 0)


TAGS_SEARCH = json.loads(
    (Path(__file__).with_name("fixtures") / "tags-over-rows.json").read_text("utf-8")
)


MARKUP_SEARCH = json.loads(
    (Path(__file__).with_name("fixtures") / "markup-over-rows.json").read_text("utf-8")
)


HIDDEN_SEARCH = json.loads(
    (Path(__file__).with_name("fixtures") / "hidden-content.json").read_text("utf-8")
)


SEARCHES = (("tags", TAGS_SEARCH), ("markup", MARKUP_SEARCH), ("hidden", HIDDEN_SEARCH))


@pytest.mark.parametrize(
    "case",
    [case for _, search in SEARCHES for case in search["texts"]],
    ids=[
        f"{name}-{index}"
        for name, search in SEARCHES
        for index in range(len(search["texts"]))
    ],
)
def test_the_engine_reads_of_each_searched_tag_what_github_shows(case):
    """The texts of a search with GitHub's renderer: what it hides, the engine
    doesn't read; what it shows, the engine reads, but for the markers that the
    cleaning takes out where it is hard to tell, which the file lists."""
    read = assistant.shown_text(case["text"])[0]
    cut = case.get("the cleaning takes out", [])
    assert [marker for marker in case["github hides"] if marker in read] == []
    assert [marker for marker in case["github shows"] if marker not in read] == cut
