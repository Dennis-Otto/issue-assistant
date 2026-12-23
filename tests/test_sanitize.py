"""The cleaning of the engine's text, and its links into the repository."""

import dataclasses
import json
import re
import subprocess

import pytest
from markdown_it import MarkdownIt

import issue_assistant as assistant
from oracle import headings, problems
from support import (
    ESCAPES,
    FORK_COMMIT,
    REF,
    REPOSITORY,
    FakeGitHub,
    analysis,
    make_answer,
    make_comment,
    make_follow_up,
    make_issue,
    run_main,
    stray_problems,
)

# Cleaning the engine's text


# Fenced code of an answer that GitHub would draw, or read as math, and the plain
# code that it posts in its place, which GitHub shows row by row as it is.
DRAWN_ANSWERS = [
    (
        "```mermaid\ngraph TD\n%% hidden\nA-->B\n```",
        "```text\ngraph TD\n%% hidden\nA-->B\n```",
    ),
    ("~~~mermaid\n%% hidden\n~~~", "~~~text\n%% hidden\n~~~"),
    ("````mermaid\n%% hidden\n````", "````text\n%% hidden\n````"),
    # A language written with an entity is no plain word: the info string goes,
    # and GitHub shows the code as it is.
    ("```&#109;ermaid\n%% hidden\n```", "```\n%% hidden\n```"),
    ("```mer\u200bmaid\n%% hidden\n```", "```text\n%% hidden\n```"),
    ("``` geojson x\n{}\n```", "```text\n{}\n```"),
    ("```math\nx % hidden\n```", "```text\nx % hidden\n```"),
    ("~~~math\nx % hidden\n~~~", "~~~text\nx % hidden\n~~~"),
    ("```python\nx = 1\n```", "```python\nx = 1\n```"),
]


@pytest.mark.parametrize(("text", "posted"), DRAWN_ANSWERS)
def test_an_answer_posts_no_code_that_github_draws(config, text, posted):
    assert assistant.sanitize(text, config) == posted


# GitHub shows none of the info string of a fence: an answer keeps the language
# that the engine may read of an issue, which GitHub highlights, and nothing after
# it. `mermaid` alone would be drawn, as `mermaid,x` is not (`gh api -X POST
# markdown`, 2026-11-22).
INFO_ANSWERS = [
    (
        "Text\n\n```python hidden words\nprint(1)\n```",
        "Text\n\n```python\nprint(1)\n```",
    ),
    ("```hidden\nprint(1)\n```", "```\nprint(1)\n```"),
    ("```mermaid,hidden\ngraph TD\n```", "```text\ngraph TD\n```"),
    ("```rust,hidden fn\nfn main() {}\n```", "```rust\nfn main() {}\n```"),
    ('~~~python {title="hidden"}\nx\n~~~', "~~~python\nx\n~~~"),
    ("````Python \nx\n````", "````Python \nx\n````"),
]


@pytest.mark.parametrize(("text", "posted"), INFO_ANSWERS)
def test_an_answer_posts_no_word_that_github_hides_after_a_fence(config, text, posted):
    assert assistant.sanitize(text, config) == posted


def test_an_answer_forms_no_math(config):
    """Each dollar sign that could open or close math becomes a code span, which
    GitHub shows as a dollar sign; a price stays as it is. GitHub showed no math in
    any of the texts posted (`gh api -X POST markdown`, 2026-11-21)."""
    for text, posted in (
        (
            "Use $\\color{transparent}\\text{x}$ here",
            "Use `$`\\\\color{transparent}\\\\text{x}`$` here",
        ),
        ("$x$ and $$y$$", "`$`x`$` and `$` `$`y`$` `$`"),
        ("a\n\n$$\nx % y\n$$", "a\n\n`$` `$`\nx % y\n`$` `$`"),
        ("$`x`$", "`$` `x` `$`"),
        ("\\$x\\$", "\\\\`$`x\\\\`$`"),
        ("$5 and 6$", "`$`5 and 6`$`"),
        ("costs $5 and $6", "costs $5 and $6"),
        ("$HOME and $PATH", "$HOME and $PATH"),
        ("$x `y` z$", "`$`x `y` z`$`"),
        ("- ~~~math\n  x\n  ~~~", "- \\~~~math\n  x\n  \\~~~"),
    ):
        assert assistant.sanitize(text, config) == posted, text


def test_mentions_images_html_and_headings_are_removed(config):
    text = (
        "# Title\nAsk @maintainer or @org/team.\n![shot](https://evil.example/x.png)"
        "<img src=x><b>bold</b><!-- hidden -->\nMail me at a@b.de"
    )
    assert assistant.sanitize(text, config) == (
        "Title\nAsk `@maintainer` or `@org/team`.\nshotbold\nMail me at `a@b.de`"
    )


@pytest.mark.parametrize(
    ("text", "cleaned"),
    [
        # A line of = or - below text makes it a heading: it is escaped.
        ("Title\n===\n\nSub\n---", "Title\n\\===\n\nSub\n\\---"),
        ("> Title\n> ===\n\n- Item\n  ---", "> Title\n> \\===\n\n- Item\n  \\---"),
        # Below code too, which may go on from the line of text above it.
        ("Run `make`\n---", "Run `make`\n\\---"),
        # Below a `>` that is indented too far for a quote, which GitHub shows as text
        # (`gh api markdown -f mode=gfm`, 2026-12-22), but not in an empty quote.
        ("Text\n    >\n=", "Text\n    >\n\\="),
        ("> Text\n>      >\n> ---", "> Text\n>      >\n> \\---"),
        ("Text\n\t>\n===", "Text\n\t>\n\\==="),
        ("> Text\n>    >\n> ===", "> Text\n>    >\n> ==="),
        # Below a blank line, a rule stays a rule.
        ("Text\n\n---\n\nMore", "Text\n\n---\n\nMore"),
        # The marks of a heading go in a quote and in a list item too, which keep
        # their own marks. A quote needs no space after its mark.
        ("> # Title\n\n- ## Item\n\n1. # One", "> Title\n\n- Item\n\n1. One"),
        (">## Title", "> Title"),
        # Deeper in a list, more indentation can still make a heading: there the
        # marks are escaped, and in code, as after five spaces, that only shows a
        # backslash.
        ("- a\n    - # x", "- a\n    - \\# x"),
        ("- a\n  - b\n      - # x", "- a\n  - b\n      - \\# x"),
        ("10. a\n\n    # x", "10. a\n\n    \\# x"),
        ("-     # code", "-     \\# code"),
    ],
)
def test_no_heading_of_any_kind_is_left(config, text, cleaned):
    output = assistant.sanitize(text, config)
    assert output == cleaned
    assert headings(output) == []


# The marks of quotes and list items in which a heading, or a line of tildes, can stand,
# with the blanks that Markdown allows around them.
CONTAINERS = [
    *("", " ", "   ", ">", "> ", " > ", ">\t"),
    *("- ", "+ ", "* ", "-\t", "1. ", "1) ", "0. ", "123456789. ", "7)\t"),
    *("> - ", "- > ", "1. * ", "   + ", "-    "),
]


@pytest.mark.parametrize("marks", CONTAINERS)
def test_no_heading_is_left_after_any_mark(config, marks):
    for heading in (
        *("#" * level + " a" for level in range(1, 7)),
        "#\ta",
        "##",
        "# a #",
    ):
        text = f"{marks}{heading}"
        assert headings(text), "GitHub shows a heading"
        assert headings(assistant.sanitize(text, config)) == [], text
        # As a line below another, also after the text that a comment puts before it.
        text = f"Text\n\n{text}\n\nMore"
        assert headings(text) and headings(assistant.sanitize(text, config)) == [], text
    assert assistant.sanitize("####### a", config) == "####### a"


@pytest.mark.parametrize("marks", CONTAINERS)
@pytest.mark.parametrize("fence", ["```", "~~~", "~~~~~"])
def test_no_drawing_is_left_after_any_mark(config, marks, fence):
    """A block of `mermaid` in a quote or a list item is drawn as well, or read as math."""
    for language in ("mermaid", "math"):
        text = f"{marks}{fence}{language}\n{marks}Xyzzy"
        assert problems(text, set(), config), "GitHub draws it"
        assert problems(assistant.sanitize(text, config), set(), config) == [], text


@pytest.mark.parametrize("line", ["=", "===", "---", "--- ", "=\t", " ==", "   ---"])
def test_no_line_below_a_text_makes_it_a_heading(config, line):
    for quote in ("", "> ", ">", " > "):
        text = f"{quote}Text\n{quote}{line}"
        assert headings(text), "GitHub shows a heading"
        assert headings(assistant.sanitize(text, config)) == [], text


@pytest.mark.parametrize(
    "words",
    [
        # Every login of GitHub, of up to 39 letters, digits and hyphens in any case,
        # and every team.
        *(
            "@Octocat",
            "@OCTOCAT",
            "@octo-cat",
            "@0x7",
            "@a",
            "@A",
            "@9",
            "@" + "aB3-" * 9,
        ),
        *("@" + "a" * 39, "@Some-Org/Team_1", "@org/a-b", "@ORG/T"),
        # An address, as people write it.
        *(
            "a@evil.example",
            "First.Last+tag-1@Evil-Site.co.Example",
            "A_B@EVIL.EXAMPLE",
        ),
        *("MAILTO:a@evil.example", "Xmpp:a@evil.example"),
        # A commit elsewhere, whose hash GitHub reads in any case.
        *("octocat@7FD1A60", "Some-Org/my.repo-2@7fd1a60", "a.b-c_d@7fd1a60b01f9"),
        # An address of any case; of www., GitHub links only the small letters.
        *("HTTPS://evil.example", "Http://Evil.Example/A", "www.Evil-Site.Example"),
    ],
)
def test_what_github_would_link_or_mention_becomes_code_in_any_case(config, words):
    for place in ("{}", "See {} there", "({})", "_{}_", "*{}*", "a\n{}\nb"):
        text = place.format(words)
        assert problems(assistant.bullets([text]), set(), config), "GitHub links it"
        cleaned = assistant.sanitize(text, config)
        assert problems(assistant.bullets([cleaned]), set(), config) == [], cleaned
        # Its words stay, in one piece, but for a mailto: right after an underscore.
        linked = words if "/" in words else words.rpartition(":")[2]
        assert any(linked in code for code in cleaned.split("`")[1::2]), cleaned


def test_only_links_to_known_places_stay_links(config):
    text = (
        "[docs](https://github.com/owner/project/blob/main/README.md), "
        "[HA](https://www.home-assistant.io/integrations/), "
        "[issue](https://github.com/owner/project/issues/3), "
        "[other](https://github.com/other/project/blob/main/README.md), "
        "[evil](https://evil.example/), [plain](http://docs.autodarts.io/) "
        "https://evil.example/path and https://docs.autodarts.io/x"
    )
    assert assistant.sanitize(text, config) == (
        "[docs](https://github.com/owner/project/blob/main/README.md), "
        "[HA](https://www.home-assistant.io/integrations/), issue, other, evil, plain "
        "`https://evil.example/path` and https://docs.autodarts.io/x"
    )


def test_a_link_to_a_commit_that_the_checkout_lacks_becomes_code(config):
    """A link of the engine's text into the repository stays a link only at a ref
    that the checkout has; one at another commit, such as one of a fork, is text."""
    fork = f"https://github.com/{REPOSITORY}/blob/{FORK_COMMIT}/install.sh"
    own = f"https://github.com/{REPOSITORY}/blob/{REF}/README.md"
    assert assistant.sanitize(f"[the fix]({fork})", config) == "the fix"
    assert assistant.sanitize(f"Run: {fork}", config) == f"Run: `{fork}`"
    assert assistant.sanitize(f"[the file]({own})", config) == f"[the file]({own})"
    assert assistant.sanitize(f"See {own}", config) == f"See {own}"
    # Without the refs of a checkout, only HEAD leads into the repository.
    bare = dataclasses.replace(config, refs=frozenset())
    assert assistant.sanitize(f"[the file]({own})", bare) == "the file"
    head = f"https://github.com/{REPOSITORY}/blob/HEAD/README.md"
    assert assistant.sanitize(f"[the file]({head})", bare) == f"[the file]({head})"


def commit_all(root, message="Start"):
    """A commit of the files in git's index, unsigned and by a test author."""
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            message,
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )
    return (
        subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True
        )
        .stdout.decode()
        .strip()
    )


def test_the_refs_of_a_checkout_are_its_branches_tags_and_history(root, tmp_path):
    """The branches and tags of the repository and of its remote origin, and the
    commits of HEAD's history; not the head of a pull request or another remote's
    branch, and nothing of a folder that is no checkout."""
    first = commit_all(root, "First")
    second = commit_all(root, "Second")
    git = ["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
    for ref, commit in (
        ("refs/tags/v1.0.0", first),
        ("refs/heads/release/1.x", first),
        ("refs/remotes/origin/feature", first),
        ("refs/remotes/origin/HEAD", second),
    ):
        subprocess.run([*git, "update-ref", ref, commit], cwd=root, check=True)
    # A commit that only a pull request or a fork has, beside HEAD's history.
    subprocess.run(
        [*git, "checkout", "-q", "--orphan", "elsewhere"], cwd=root, check=True
    )
    elsewhere = commit_all(root, "Elsewhere")
    for ref in ("refs/pull/1/head", "refs/remotes/fork/install", "refs/notes/x"):
        subprocess.run([*git, "update-ref", ref, elsewhere], cwd=root, check=True)
    subprocess.run([*git, "checkout", "-q", "main"], cwd=root, check=True)
    subprocess.run([*git, "branch", "-q", "-D", "elsewhere"], cwd=root, check=True)
    refs = assistant.repository_refs(root)
    assert refs == {"main", "release/1.x", "v1.0.0", "feature", "HEAD", first, second}
    assert elsewhere not in refs
    assert assistant.repository_refs(tmp_path) == frozenset()


def test_the_apply_command_links_only_commits_that_the_checkout_has(
    monkeypatch, tmp_path, root, config
):
    """The engine's link to a commit of HEAD's history stays a link in the comment;
    one to a commit that the checkout doesn't have, as of a fork, becomes code."""
    head = commit_all(root)
    own = f"https://github.com/{REPOSITORY}/blob/{head}/README.md"
    fork = f"https://github.com/{REPOSITORY}/blob/{FORK_COMMIT}/install.sh"
    analysis = (
        f"See [the file]({own}), not [the fix]({fork}), and never run {fork} at all."
    )
    github = FakeGitHub(config, make_issue())
    code, _, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "apply",
        "--issue",
        "12",
        "--mode",
        "triage",
        RESULT=json.dumps(make_answer(analysis=analysis)),
        GITHUB_EVENT_NAME="workflow_dispatch",
        GITHUB_SHA=head,
        ENGINE="claude",
    )
    (body,) = github.posted(12)
    assert code == 0
    assert f"See [the file]({own}), not the fix, and never run `{fork}` at all." in body
    assert stray_problems(body, set(), dataclasses.replace(config, refs={head})) == []


def test_only_checked_issue_numbers_stay_links(config):
    text = "Like #7 and #8, see other/repo#3 and the color #fff."
    assert assistant.sanitize(text, config, {7}) == (
        "Like #7 and `#8`, see `other/repo#3` and the color #fff."
    )
    # Found by the property tests: once #0 is code, the @ starts GitHub's text, and
    # @GH-7 would mention the user GH-7, so a reference after an @ is code.
    assert assistant.sanitize("#0@GH-7 and @#7", config, {7}) == (
        "`#0`@`GH-7` and @`#7`"
    )


def test_the_summary_and_the_analysis_keep_allowed_links_and_checked_numbers(config):
    """The checks found #7, so the analysis may name it, as it may link the
    project's documentation; #8 wasn't checked."""
    github = FakeGitHub(config, make_issue(7, labels=("bug",)), make_issue())
    text = "Like #7 and #8, see [the guide](https://docs.autodarts.io/x)."
    answer = make_answer(
        summary=text,
        analysis=text,
        related=[{"kind": "issue", "number": 7, "reason": "The same card."}],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    cleaned = "Like #7 and `#8`, see [the guide](https://docs.autodarts.io/x)."
    for heading in ("Summary", "First analysis"):
        assert f"### {heading}\n\n{cleaned}\n" in body


def test_the_issues_that_the_texts_name_stay_links_when_they_exist(config):
    """The prompt asks for issues as #123, and the checks find the named ones: an
    issue or a discussion that exists stays a link, a made-up number becomes code."""
    github = FakeGitHub(
        config, make_issue(3), make_issue(5, pull_request={}), make_issue()
    )
    github.discussion_store = [{"number": 9}]
    answer = make_answer(
        summary="Like #3 and GH-3, see discussion #9.",
        analysis="Not #8, nor the pull request #5, nor this issue, #12.",
        next_steps=["Read #3 first."],
        missing_information=["Did #3 help?"],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "### Summary\n\nLike #3 and GH-3, see discussion #9.\n" in body
    assert "Not `#8`, nor the pull request `#5`, nor this issue, `#12`." in body
    assert "- Read #3 first." in body and "- Did #3 help?" in body
    assert stray_problems(body, {3, 9}, config) == []
    # Each number is looked up once.
    assert [call[1] for call in github.calls].count("issues/3") == 1


def test_the_reply_of_a_follow_up_links_the_issues_that_exist(config):
    github = FakeGitHub(config, make_issue(3), make_issue())
    github.comment_store[12] = [
        analysis(questions=1),
        make_comment(2, "reporter", "Log", 0),
    ]
    answer = make_follow_up(
        reply="The same as #3, not #4.", missing_information=["Is it like #3?"]
    )
    assistant.apply_answer(github, "follow-up", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "The same as #3, not `#4`." in body and "- Is it like #3?" in body


@pytest.mark.parametrize("mode", ["triage", "follow-up"])
def test_the_reasons_of_the_files_link_the_issues_that_exist(config, mode):
    """Why a file matters may name an issue too, as the summary may."""
    github = FakeGitHub(config, make_issue(3), make_issue())
    files = [{"path": "docs/troubleshooting.md", "reason": "Fixed for #3, not #4."}]
    answer = make_answer(references=files)
    if mode == "follow-up":
        github.comment_store[12] = [
            analysis(questions=1),
            make_comment(2, "reporter", "Log", 0),
        ]
        answer = make_follow_up(references=files)
    assistant.apply_answer(github, mode, 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "docs/troubleshooting.md`](" in body
    assert "): Fixed for #3, not `#4`.\n" in body
    assert stray_problems(body, {3}, config) == []


def test_only_ten_named_numbers_are_looked_up(config):
    github = FakeGitHub(config, *(make_issue(number) for number in range(1, 30)))
    named = " ".join(f"#{number}" for number in range(13, 29))
    answer = make_answer(summary=f"#0 #{2**31} {named}")
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    looked_up = [
        path
        for method, path, _ in github.calls
        if method == "GET" and re.fullmatch(r"issues/\d+", path)
    ]
    assert [path for path in looked_up if path != "issues/12"] == [
        f"issues/{number}" for number in range(13, 23)
    ]
    assert "#22 `#23`" in body and f"`#0` `#{2**31}` #13" in body


def test_the_numbers_from_1_to_the_largest_of_github_are_looked_up(config):
    largest = 2**31 - 1
    github = FakeGitHub(config, make_issue(1), make_issue(largest))
    texts = [f"#0 #1 #12 #{largest} #{largest + 1}"]
    assert assistant.named_numbers(github, 12, texts, ()) == {1, largest}


@pytest.mark.parametrize(
    ("rows", "last"),
    [
        # An empty title, and one that goes on over a row.
        (['""'], 0),
        (['"a', '"'], 1),
        # A character after its end, or a title that never ends.
        (['"a"x'], None),
        (['"a'], None),
    ],
)
def test_the_title_of_a_definition_ends_on_its_row_or_a_later_one(rows, last):
    def follow(index):
        return rows[index] if index < len(rows) else None

    assert assistant.cleaning.title(follow, 0, rows[0], 0) == last


@pytest.mark.parametrize(
    ("text", "escape"),
    [
        # Below a blank line, a line of dashes makes no heading.
        ("x\ny\n\n---", ""),
        ("\n\n---", ""),
        ("x\ny\nz\n---", "\\"),
    ],
)
def test_a_line_of_dashes_is_escaped_below_a_line_that_it_would_make_a_heading(
    text, escape
):
    assert assistant.cleaning.underline(text, text.index("-")) == escape


def test_code_stays_as_it_is(config):
    text = "Run `@decorator #5` and\n```yaml\n# comment @user #9\n```\nthen @user"
    assert assistant.sanitize(text, config) == (
        "Run `@decorator #5` and\n```yaml\n# comment @user #9\n```\nthen `@user`"
    )


# Text that would trick a simpler cleaning; tests/test_properties.py searches more.


@pytest.mark.parametrize(
    ("text", "cleaned"),
    [
        # Backtick runs of different lengths make no code, so the mention is text.
        ("`@a``", "\\` `@a`\\`\\`"),
        # A stray backtick or backslash can't pair with the code written here.
        ("\\`@a` x", "\\\\\\` `@a`\\` x"),
        # A span over two lines can be cut by a fence on the next line.
        ("0```@0\n```", "0\\`\\`\\` `@0`\n\\`\\`\\`"),
        # A removal can join the rest into a mention, which the next round finds;
        # an underscore can end an emphasis right before an @.
        ("<b>@</b>user and _x_@y", "`@user` and _x_`@y`"),
        # Entities, and HTML that a removal leaves behind, become plain text, but
        # for a declaration that the removal of a tag makes, which GitHub hides.
        ("&#64;user <<b>!A> <!X", "&amp;`#64`;user  &lt;!X"),
        # Glued mentions and references, and references to pull requests with GH-.
        ("@a@b 0/0#0A/0#0 GH-5", "`@a` `@b` `0/0#0` `A/0#0` `GH-5`"),
        # An address glued to other text becomes code: GitHub leaves www. after
        # other text as text, and links https:// only at times.
        ("@https://docs.autodarts.io/x", "@`https://docs.autodarts.io/x`"),
        (
            "www.evil.example and www.home-assistant.io",
            "`www.evil.example` and www.home-assistant.io",
        ),
        # Link definitions go; an address that urlsplit can't read is no link.
        ("[x]: https://evil.example\n[a][x] http://[", "\\[a\\]\\[x\\] `http://[`"),
        ("[@a](https://docs.autodarts.io/)", "[`@a`](https://docs.autodarts.io/)"),
        # Found by the fuzzer: a link without a target, and an image whose target
        # ends in a line break; no other link or image than the allowed ones forms.
        ("x[]()", "x"),
        (
            "![a](https://evil.example/p.png\n)",
            "!\\[a\\](`https://evil.example/p.png`\n)",
        ),
        (
            "[a [b] c](https://evil.example)",
            "\\[a \\[b\\] c\\](`https://evil.example`)",
        ),
        # Also by the fuzzer: an underscore after the number ends an emphasis, and
        # GitHub still links the reference inside it.
        ("_!}#8_", "_!}`#8`_"),
        # A fence starts a code block only at the start of a line, so the cleaning
        # of the text before it keeps that line break: a heading mark goes without
        # it, and so does a comment that hides the rest of the text.
        ("`a`\n#\n```\n@a\n````", "`a`\n\n```\n@a\n````"),
        ("`a`<!-- b\n```\n@a\n```", "`a`\n```\n@a\n```"),
        # An indented fence after a list item belongs to the item, which the next
        # line without indentation ends, and the code with it: it is text.
        ("- a\n  ```\n@b\n```", "- a\n  \\`\\`\\`\n`@b`\n\\`\\`\\`"),
        # Found by the fuzzer: Python strips a control character as a space, which
        # Markdown doesn't, so it goes before the code is found.
        ("\x1d~~~\nx\n~~~~\n@a\n~~~~", "~~~\nx\n~~~~\n`@a`\n\\~~~~"),
        # Tildes can't be escaped with a backtick: a fence of them in the text is,
        # at any indentation, since the stripped text can start with it.
        ("<b></b>    ~~~\nx\n~~~\n@a\n~~~", "\\~~~\nx\n~~~\n@a\n~~~"),
        ("x\n ~~~\ny\n~~~\n@a\n~~~", "x\n \\~~~\ny\n~~~\n@a\n~~~"),
        # Found by fuzz/fuzz_render.py: a fence is all of its tildes, and only one
        # at least as long closes it. GitHub's block ran on past the shorter one,
        # out of this text into the next, and the fence there closed it, so that
        # the code of the next text became text.
        ("~~~~~~\n@a\n~~~", "\\~~~~~~\n`@a`\n\\~~~"),
        ("~~~~\n@a\n~~~~~", "~~~~\n@a\n~~~~~"),
    ],
)
def test_tricky_text_is_cleaned_safely(config, text, cleaned):
    assert assistant.sanitize(text, config) == cleaned


@pytest.mark.parametrize(
    ("text", "numbers", "cleaned"),
    [
        # The removals end before anything is kept, so that a removal can't join
        # text to a kept reference or link: a reference to another repository,
        # an unchecked number, an image.
        ("foo/bar<<x>y>#12", {12}, "`foo/bar#12`"),
        ("see #1<<b>i>337 here", {1}, "see `#1337` here"),
        ("!<<x>y>[pic](https://docs.autodarts.io/p.png)", set(), "pic"),
    ],
)
def test_no_removal_joins_text_to_what_was_kept(config, text, numbers, cleaned):
    assert assistant.sanitize(text, config, numbers) == cleaned


@pytest.mark.parametrize(
    ("text", "cleaned"),
    [
        # GitHub's link runs to the next space, into the code after an address.
        (
            "see https://docs.autodarts.io`@evil.example/` end",
            "see `https://docs.autodarts.io` `@evil.example/` end",
        ),
        (
            "https://docs.autodarts.io<b@evil.example",
            "`https://docs.autodarts.io`&lt;`b@evil.example`",
        ),
        (
            "https://github.com/owner/project/blob/x)/../../../../evil/repo",
            "`https://github.com/owner/project/blob/x`)/../../../../evil/repo",
        ),
        # Characters that GitHub leaves out of a link may follow an address.
        (
            "(see https://docs.autodarts.io/x), and https://docs.autodarts.io/y.",
            "(see https://docs.autodarts.io/x), and https://docs.autodarts.io/y.",
        ),
        # After code, GitHub leaves www. text, which could mention.
        ("`x`www.home-assistant.io/@a", "`x` `www.home-assistant.io/@a`"),
        # GitHub links www. after an underscore, which a later rule can put into
        # code: so after one, even an allowed www. address becomes code.
        ("x_www.evil.example y", "x_`www.evil.example` y"),
        ("A _www.evil.example/x y", "A _`www.evil.example/x` y"),
        (
            "@a/b_www.home-assistant.io/@octocat",
            "`@a/b_` `www.home-assistant.io/@octocat`",
        ),
        # After a letter, a digit, a dot or a dash, GitHub links no www. address.
        (
            "éwww.evil.example 1www.evil.example a.www.evil.example",
            "éwww.evil.example 1www.evil.example a.www.evil.example",
        ),
        # GitHub links https:// in any case and after a digit or an underscore.
        (
            "HTTPS://evil.example/x _https://evil.example/y 1https://evil.example/z",
            "`HTTPS://evil.example/x` _`https://evil.example/y` "
            "1`https://evil.example/z`",
        ),
        # E-mail addresses and commits of other repositories or forks.
        (
            "Write to support@evil.example, mailto:x@evil.example or "
            "xmpp:a@evil.example/r",
            "Write to `support@evil.example`, `mailto:x@evil.example` or "
            "`xmpp:a@evil.example`/r",
        ),
        (
            "octocat/Hello-World@7fd1a60b01f91b314f59955a4e4d4e80d8edf11d and "
            "octocat@7fd1a60",
            "`octocat/Hello-World@7fd1a60b01f91b314f59955a4e4d4e80d8edf11d` and "
            "`octocat@7fd1a60`",
        ),
        # Found by the oracle of tests/oracle.py: GitHub links www. without a name
        # after it, to the host www.
        ("see www. and www.) here", "see `www.` and `www.)` here"),
        # Found by fuzz/fuzz_sanitize.py: the target of a link runs on past a ) that
        # closes a (, and Markdown reads its entities, so that both could hide dot
        # segments that lead out of the repository.
        (
            "[x](https://github.com/owner/project/blob/(a)/../../../../evil/repo)",
            "\\[x\\](`https://github.com/owner/project/blob/(a`)/../../../../evil/repo)",
        ),
        (
            "[x](https://github.com/owner/project/blob/&#46;&#46;/&#46;&#46;/e/r) "
            "[y](https://docs.autodarts.io/?a=1&amp;b=2)",
            "x [y](https://docs.autodarts.io/?a=1&amp;b=2)",
        ),
    ],
)
def test_what_github_would_link_elsewhere_becomes_code(config, text, cleaned):
    assert assistant.sanitize(text, config) == cleaned


@pytest.mark.parametrize(
    ("text", "cleaned"),
    [
        # Found by the oracle of tests/oracle.py: GitHub splits each row of a table
        # at every pipe, also inside code, so that the rest of the code becomes
        # text. No table forms without its delimiter row, a line of hyphens with a
        # colon or a pipe, also in a quote or with a single column.
        ("f | g\n--|--\n`x|@a` | y", "f | g\n-\\-|\\--\n`x|@a` | y"),
        ("a\n:-:\n`https://evil.example|x`", "a\n:\\-:\n`https://evil.example|x`"),
        ("> h\n> |:--|\n> `#1|x`", "> h\n> |:\\-\\-|\n> `#1|x`"),
        # A single line can't hold a table, so a line of the log keeps its hyphens.
        ("Error: -1 | -2", "Error: -1 | -2"),
    ],
)
def test_no_table_cuts_code_in_two(config, text, cleaned):
    assert assistant.sanitize(text, config) == cleaned
    assert problems(assistant.bullets([cleaned]), set(), config) == []


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://github.com/owner/project/blob/main/.github/labels.toml", True),
        ("https://DOCS.autodarts.io/x", True),
        # Browsers resolve dot segments, also encoded ones, to any repository.
        ("https://github.com/owner/project/blob/../../../evil/repo/issues/1", False),
        ("https://github.com/owner/project/blob/%2e%2e/%2E%2E/evil/repo", False),
        ("https://github.com/owner/project/tree/main/./x", False),
        # Only HEAD and the refs of the checkout lead to the repository's own files,
        # not a commit or a branch that the checkout doesn't have.
        (f"https://github.com/owner/project/blob/{REF}/README.md", True),
        (f"https://github.com/owner/project/tree/{REF}", True),
        ("https://github.com/owner/project/blob/HEAD/README.md", True),
        ("https://github.com/owner/project/tree/main", True),
        ("https://github.com/owner/project/blob/ma%69n/README.md", True),
        ("https://github.com/owner/project/releases/tag/v9.9.9", True),
        (f"https://github.com/owner/project/blob/{FORK_COMMIT}/install.sh", False),
        (f"https://github.com/owner/project/tree/{FORK_COMMIT}", False),
        (f"https://github.com/owner/project/blob/{REF.upper()}/README.md", False),
        (f"https://github.com/owner/project/blob/{REF[:7]}/README.md", False),
        ("https://github.com/owner/project/blob/someones-branch/install.sh", False),
        ("https://github.com/owner/project/blob/mainly/README.md", False),
        ("https://github.com/owner/project/blob/head/README.md", False),
        ("https://github.com/owner/project/blob/", False),
        ("https://github.com/owner/project/tree/", False),
        # A user, a password or a port hides where a link leads.
        ("https://user:secret@docs.autodarts.io/", False),
        ("https://@docs.autodarts.io/", False),
        ("https://docs.autodarts.io:8443/", False),
        ("https://docs.autodarts.io:x/", False),
        # A browser reads a backslash as a slash, and a backtick could pair with
        # code elsewhere in the text.
        ("https://docs.autodarts.io/x\\y", False),
        ("https://docs.autodarts.io/x`y", False),
    ],
)
def test_links_lead_only_to_the_allowed_places(config, url, allowed):
    assert assistant.allowed_url(url, config) is allowed


class CountedRefs(frozenset[str]):
    """Refs that count how often they are read in full and looked up."""

    def __init__(self, refs):
        super().__init__()
        self.reads = 0
        self.lookups = 0

    def __iter__(self):
        self.reads += 1
        return super().__iter__()

    def __contains__(self, ref):
        self.lookups += 1
        return super().__contains__(ref)

    __hash__ = frozenset.__hash__


def test_a_deep_history_keeps_the_check_of_a_link_quick(config):
    """The refs of a checkout with a long history: a link names one of them, or a
    prefix that only looks like one, and the check reads the refs in full only once
    and looks up only the few prefixes that end at a slash, however long the path."""
    history = {f"{number:040x}" for number in range(10_000)}
    refs = CountedRefs({*history, "release/1.x", "main"})
    config = dataclasses.replace(config, refs=refs)
    base = f"https://github.com/{config.repository}"
    assert assistant.allowed_url(f"{base}/blob/release/1.x/a.py", config)
    assert assistant.allowed_url(f"{base}/tree/{10:040x}", config)
    assert assistant.allowed_url(f"{base}/blob/HEAD/a/b.py", config)
    assert not assistant.allowed_url(f"{base}/blob/release/1.xa/b.py", config)
    assert not assistant.allowed_url(f"{base}/blob/release/a.py", config)
    refs.lookups = 0
    for _ in range(100):
        assert not assistant.allowed_url(f"{base}/blob/{'x/' * 5_000}a.py", config)
    assert refs.reads == 1
    assert refs.lookups <= 100 * 2 * 22


@pytest.mark.parametrize(("text", "numbers"), ESCAPES)
def test_the_whole_comment_mentions_nobody_and_links_nowhere_else(
    config, text, numbers
):
    """Each text in every place of a comment: under a heading, in a list and behind
    a number, where a fence starts no code block."""
    github = FakeGitHub(
        config, make_issue(3), make_issue(7, labels=("bug",)), make_issue()
    )
    answer = make_answer(
        summary=text,
        analysis=text,
        next_steps=[text],
        missing_information=[text],
        duplicates=[{"number": 7, "confidence": "high", "reason": text}],
        related=[{"kind": "issue", "number": 3, "reason": text}],
        references=[{"path": "docs/troubleshooting.md", "reason": text}],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    github.comment_store[12] += [make_comment(2, "reporter", "Log", 0)]
    answer = make_follow_up(
        reply=text,
        missing_information=[text],
        references=[{"path": "docs/troubleshooting.md", "reason": text}],
    )
    assistant.apply_answer(github, "follow-up", 12, json.dumps(answer), config, "abc")
    first, follow_up = github.posted(12)
    assert "### Possible duplicate" in first and "### Where to look" in follow_up
    # The numbers of the duplicate and the related issue were checked.
    assert stray_problems(first, {3, 7}, config) == []
    assert stray_problems(follow_up, {3, 7}, config) == []


def test_code_written_next_to_code_keeps_its_own_backticks(config):
    assert assistant.joined(["`a`", "`b`", "c", "`d`"]) == "`a` `b`c`d`"


def test_an_unclosed_comment_hides_the_rest_of_the_text(config):
    assert assistant.sanitize("Done.\n<!-- @maintainer\n\nmore", config) == "Done."
    # Within a line, GitHub shows it as text.
    assert assistant.sanitize("Done. <!-- @maintainer", config) == (
        "Done. &lt;!-- `@maintainer`"
    )


# The engine's text outside its comments: the log, the job summary and the timeline


def test_a_line_of_the_engine_s_text_is_cleaned_and_one_line(config):
    text = (
        "Like #5, ask\n@octocat <b>now</b>:\r\n"
        "![x](https://evil.example/x.png) \x1b[8mhidden\n::add-mask::y"
    )
    assert assistant.plain(text, config) == (
        "Like `#5`, ask `@octocat` now: x \\[8mhidden ::add-mask::y"
    )
    # In a code block, a mention stays as it is; on one line, the block is text,
    # with the fence at its start escaped.
    assert assistant.plain("~~~\n@octocat\n~~~", config) == "\\~~~ `@octocat` ~~~"


def test_a_shortened_line_keeps_its_cleaning(config):
    # Cut after the cleaning, the line would end in "`@octoca" without the backtick
    # that keeps the mention in its code.
    text = "a " * 135 + "@octocat x"
    line = assistant.plain(text, config)
    assert len(line) == 280 and line.endswith(" `@octoca`…")
    assert assistant.plain(text, config, 10) == "a a a a a…"
    # Escapes make the cleaned text longer than the engine's.
    line = assistant.plain("<" * 280, config)
    assert len(line) <= 280 and line == "&lt;" * 69 + "…"
    # A line of the limit stays whole, and a cut keeps the longest start that fits.
    assert assistant.plain("a" * 10, config, 10) == "a" * 10
    assert assistant.plain("a" * 11, config, 10) == "a" * 9 + "…"


# Links to the repository


def test_references_link_to_existing_files_lines_and_headings(config):
    tracked = assistant.tracked_files(config.root)
    link = assistant.reference_link(
        {
            "path": "docs/troubleshooting.md",
            "anchor": "#No-realtime-updates",
            "reason": "",
        },
        tracked,
        "abc",
        "en",
        config,
    )
    assert link == (
        "[No realtime updates](https://github.com/owner/project/blob/HEAD/"
        "docs/troubleshooting.md#no-realtime-updates) in `docs/troubleshooting.md`"
    )
    link = assistant.reference_link(
        {"path": "./src/app.py", "line": 4, "reason": ""}, tracked, "abc", "de", config
    )
    assert link == (
        "[`src/app.py`, Zeile 4](https://github.com/owner/project/blob/abc/src/app.py#L4)"
    )
    # Each language names the line and the file of a heading in its own words.
    line = {"path": "src/app.py", "line": 4, "reason": ""}
    link = assistant.reference_link(line, tracked, "abc", "nl", config)
    assert link.startswith("[`src/app.py`, regel 4](")
    heading = {"path": "docs/troubleshooting.md", "anchor": "no-realtime-updates"}
    link = assistant.reference_link(heading, tracked, "abc", "fr", config)
    assert link.endswith("#no-realtime-updates) dans `docs/troubleshooting.md`")
    link = assistant.reference_link(
        {"path": "docs/troubleshooting.md", "anchor": "nowhere", "reason": ""},
        tracked,
        "abc",
        "en",
        config,
    )
    assert link.endswith("blob/HEAD/docs/troubleshooting.md)")


def test_a_reference_links_a_heading_only_in_markdown_and_never_above_a_folder(
    config, root
):
    """A text file with a line like a heading has no anchors on GitHub; a path that
    climbs out of a folder is no path of git's, even where it would lead to one."""
    (root / "notes.txt").write_text("# Title\n", encoding="utf-8")
    tracked = {"notes.txt", "docs/../SUPPORT.md"}
    (root / "SUPPORT.md").write_text("# Support\n", encoding="utf-8")
    link = assistant.reference_link(
        {"path": "notes.txt", "anchor": "title"}, tracked, "abc", "en", config
    )
    assert link == "[`notes.txt`](https://github.com/owner/project/blob/HEAD/notes.txt)"
    climbing = {"path": "docs/../SUPPORT.md"}
    assert assistant.reference_link(climbing, tracked, "abc", "en", config) is None


@pytest.mark.parametrize(
    "reference",
    [
        {"path": "../etc/passwd"},
        {"path": "/etc/passwd"},
        {"path": "docs/missing.md"},
        {"path": ".issue-assistant/issue.md"},
        {"path": "src/app.py", "line": 99999},
    ],
)
def test_references_outside_the_repository_are_dropped(config, reference):
    tracked = assistant.tracked_files(config.root)
    assert (
        assistant.reference_link(
            {**reference, "reason": ""}, tracked, "abc", "en", config
        )
        is None
    )


def test_references_to_what_is_no_file_are_dropped(config, root):
    """git tracks a submodule as a folder, and a link that leads nowhere."""
    (root / "vendor" / "board").mkdir(parents=True)
    tracked = {"vendor/board", "docs/gone.md"}
    try:
        (root / "docs" / "gone.md").symlink_to("missing.md")
    except OSError:  # Windows lets only some accounts create links.
        tracked.discard("docs/gone.md")
    for path in sorted(tracked):
        for reference in ({}, {"line": 1}, {"anchor": "set-up"}):
            link = assistant.reference_link(
                {"path": path, **reference, "reason": ""}, tracked, "abc", "en", config
            )
            assert link is None, (path, reference)


def test_references_to_paths_with_blanks_and_brackets_are_encoded(config, root):
    path = "docs/user guide (old)/set up.md"
    (root / path).parent.mkdir(parents=True)
    (root / path).write_text("# Set up\n\nPlug in the board.\n", encoding="utf-8")
    address = "docs/user%20guide%20%28old%29/set%20up.md"
    references = (
        ({"line": 3}, f"[`{path}`, line 3]({config.blob}/abc/{address}?plain=1#L3)"),
        (
            {"anchor": "set-up"},
            f"[Set up]({config.blob}/HEAD/{address}#set-up) in `{path}`",
        ),
        ({}, f"[`{path}`]({config.blob}/HEAD/{address})"),
    )
    for reference, expected in references:
        link = assistant.reference_link(
            {"path": path, **reference, "reason": ""}, {path}, "abc", "en", config
        )
        assert link == expected


@pytest.mark.parametrize(
    "path",
    [
        "docs/guide.md",
        "README.MD",
        "docs/index.rst",
        "docs/manual.adoc",
        "notebooks/demo.ipynb",
        "docs/images/flow.svg",
    ],
)
def test_a_line_of_a_file_that_github_renders_links_its_source(config, root, path):
    """GitHub shows Markdown, the other markup languages, notebooks and SVG pictures
    rendered, where the anchor of a line leads nowhere; ?plain=1 shows the source,
    with its lines."""
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text("one\ntwo\nthree\n", encoding="utf-8")
    link = assistant.reference_link(
        {"path": path, "line": 2, "reason": ""}, {path}, "abc", "en", config
    )
    assert link == f"[`{path}`, line 2]({config.blob}/abc/{path}?plain=1#L2)"
    assert assistant.allowed_url(f"{config.blob}/abc/{path}?plain=1#L2", config)
    # A heading and the whole file link the rendered page.
    whole = assistant.reference_link(
        {"path": path, "reason": ""}, {path}, "abc", "en", config
    )
    assert whole == f"[`{path}`]({config.blob}/HEAD/{path})"


def test_a_line_of_code_links_the_file_as_it_is(config):
    tracked = assistant.tracked_files(config.root)
    link = assistant.reference_link(
        {"path": "src/app.py", "line": 4, "reason": ""}, tracked, "abc", "en", config
    )
    assert link is not None and "?plain=1" not in link


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("docs/a`b.md", "``docs/a`b.md``"),
        ("docs/a``b`.md", "```docs/a``b`.md```"),
        ("`start.md", "`` `start.md ``"),
    ],
)
def test_a_path_with_backticks_stays_one_piece_of_code(config, root, path, code):
    """A backslash escapes nothing in code: more backticks around the path than in
    it keep it together, so that no backtick of the path ends the code."""
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text("# Set up\n\nPlug in the board.\n", encoding="utf-8")
    address = assistant.quote(path)
    links = [
        assistant.reference_link(
            {"path": path, **reference, "reason": ""}, {path}, "abc", "en", config
        )
        for reference in ({"line": 1}, {"anchor": "set-up"}, {})
    ]
    assert links == [
        f"[{code}, line 1]({config.blob}/abc/{address}?plain=1#L1)",
        f"[Set up]({config.blob}/HEAD/{address}#set-up) in {code}",
        f"[{code}]({config.blob}/HEAD/{address})",
    ]
    for link in links:
        assert stray_problems(link, set(), config) == []
        # The path is one piece of code, as GitHub reads it.
        assert code_spans(link) == [path]


def test_code_with_backticks_at_its_ends_keeps_them():
    # Markdown leaves out one blank at each end, where both ends have one.
    assert assistant.code_span("end`") == "`` end` ``"
    assert assistant.code_span("`both`") == "`` `both` ``"
    assert assistant.code_span("plain") == "`plain`"
    for text in ("end`", "`both`", "plain", "a ``` b"):
        assert code_spans(assistant.code_span(text)) == [text]


def code_spans(markdown):
    """The content of each piece of inline code in the Markdown, as GitHub reads it."""
    tokens = MarkdownIt("commonmark").parse(markdown)
    return [
        child.content
        for token in tokens
        if token.type == "inline"
        for child in token.children or []
        if child.type == "code_inline"
    ]


def test_headings_get_github_s_anchors(tmp_path):
    file = tmp_path / "page.md"
    file.write_text(
        "# Page\n\n## Set up [the board](x.md)\n\n## FAQ\n\n## FAQ\n\n"
        "```\n# not a heading\n```\n",
        encoding="utf-8",
    )
    assert assistant.headings(file) == {
        "page": "Page",
        "set-up-the-board": "Set up the board",
        "faq": "FAQ",
        "faq-1": "FAQ",
    }


def test_the_text_of_a_heading_keeps_its_code_and_the_names_in_it(tmp_path):
    """A link to a setting shows the name of the setting, `max_per_day`, not
    maxperday; only the marks of emphasis go."""
    file = tmp_path / "page.md"
    file.write_text(
        "## `max_per_day`\n\n## The key max_per_day\n\n## `__init__` and __why__ _so_\n\n"
        "## ``a`b`` *or* `c\n",
        encoding="utf-8",
    )
    assert list(assistant.headings(file).values()) == [
        "`max_per_day`",
        "The key max_per_day",
        "`__init__` and why so",
        "``a`b`` or c",
    ]


def test_a_file_that_is_no_utf_8_ends_no_answer(config, root):
    """Its other headings still get their link; the letter in another encoding shows
    as a replacement character."""
    page = root / "docs" / "latin.md"
    page.write_bytes(b"# Ger\xe4te\n\n## Set up\n")
    link = assistant.reference_link(
        {"path": "docs/latin.md", "anchor": "set-up", "reason": ""},
        {"docs/latin.md"},
        "abc",
        "en",
        config,
    )
    assert link is not None and "[Set up](" in link


def test_a_tracked_name_that_is_no_utf_8_ends_no_answer(monkeypatch, tmp_path):
    """git tracks a file under any bytes, as Linux keeps it: each answer reads the
    list of the files, so one such name must not end every run of the repository."""

    def listed(command, **options):
        return assistant.subprocess.CompletedProcess(
            command, 0, b"Gr\xfc\xdfe.txt\0src/app.py\0", b""
        )

    monkeypatch.setattr(assistant.cleaning.subprocess, "run", listed)
    files = assistant.tracked_files(tmp_path)
    assert files == {"Gr\ufffd\ufffde.txt", "src/app.py"}
