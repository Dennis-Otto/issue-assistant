"""What the assistant decides from the words that GitHub shows of a text."""

import re
import tomllib

import pytest

import issue_assistant as assistant
from scenes import GERMAN_REPORT, LOCALES, SHORT_GERMAN, routed, routed_github
from support import BUG_BODY, CONFIG, event, make_comment, make_issue

# What the assistant decides from a reporter's words, it decides from the text as
# GitHub shows it: the search for older issues, the language, the area and the
# denial of a fix. Each case is a text, what GitHub shows of it (`gh api markdown`
# with mode gfm, 2026-11-21), and what the assistant decides from both.
LOGGED = "Crash [log](https://example.com/a)"


@pytest.mark.parametrize(
    ("title", "body", "github_shows", "terms"),
    [
        (
            "Crash",
            "It crashes on start.\n\n<!-- ZebraError QuokkaError -->",
            "It crashes on start.",
            ["crash"],
        ),
        (
            "Crash",
            "It crashes on start.\n\n<?x ZebraError ?>",
            "It crashes on start.",
            ["crash"],
        ),
        (
            "Crash",
            'It crashes on start. <span data-x="ZebraError">x</span>',
            "It crashes on start. x",
            ["crash"],
        ),
        (
            "Crash",
            "It crashes on start.\n\n[a]: https://example.com/ZebraError",
            "It crashes on start.",
            ["crash"],
        ),
        # Names of errors that the page doesn't show take no place of one it shows.
        (
            "Fails",
            "<!-- AaaError BbbError CccError -->\n"
            "It fails with ImportError when I start it.",
            "It fails with ImportError when I start it.",
            ["importerror", "fails"],
        ),
        # Visible code, a log in a <details> block and a comment that never ends,
        # which GitHub shows as text, still name their errors.
        (
            "Crash",
            "It crashes.\n\n<details><summary>Log</summary>\n\n```\nTypeError: x\n```"
            "\n\n</details>",
            "It crashes.\n\nLog\n\nTypeError: x",
            ["typeerror", "crash"],
        ),
        (
            "Crash",
            "It crashes. <!-- ZebraError is the name",
            "It crashes. <!-- ZebraError is the name",
            ["zebraerror", "crash"],
        ),
        # A character that GitHub shows as nothing splits no name.
        (
            "Crash",
            "It fails with Zebra\u200bError.",
            "It fails with ZebraError.",
            ["zebraerror", "crash"],
        ),
        # The title of a link or an image shows only on hover; the description of
        # an image stays.
        *(
            ("Crash", f"Crash [log](https://example.com/a{title}", LOGGED, ["crash"])
            for title in (' "ZebraError")', " 'ZebraError')", " (ZebraError))")
        ),
        (
            "Crash",
            'Crash [log](https://example.com/a\n"ZebraError")',
            LOGGED,
            ["crash"],
        ),
        (
            "Crash",
            'Crash ![QuokkaError](https://example.com/p.png "ZebraError")',
            "Crash ![QuokkaError](https://example.com/p.png)",
            ["quokkaerror", "crash"],
        ),
    ],
)
def test_the_search_takes_the_names_of_errors_that_github_shows(
    title, body, github_shows, terms
):
    assert assistant.search_terms(make_issue(title=title, body=body)) == terms
    assert assistant.search_terms(make_issue(title=title, body=github_shows)) == terms


# The instruction of a Markdown template of issues, which GitHub doesn't show.
ENGLISH_INSTRUCTION = (
    "<!-- Please describe the bug in as much detail as you can. Tell us what you "
    "expected to happen and what happened instead, and the steps that reproduce it. "
    "Attach the logs if you have them, and remove any personal data from them before "
    "you post them here. Thank you for taking the time to fill out this report. -->"
)


@pytest.mark.parametrize(
    ("body", "comment", "github_shows", "language"),
    [
        (
            f"It crashes on start.\n\n<!-- {GERMAN_REPORT} -->",
            None,
            "It crashes on start.",
            "en",
        ),
        (
            "It crashes on start.",
            f"Thanks.\n\n<!-- {GERMAN_REPORT} -->",
            "It crashes on start.",
            "en",
        ),
        # The report below the instruction of a template decides, not the
        # instruction, which holds more words.
        (f"{ENGLISH_INSTRUCTION}\n\n{GERMAN_REPORT}", None, GERMAN_REPORT, "de"),
        (
            f"### What happened?\n\n{ENGLISH_INSTRUCTION}\n{GERMAN_REPORT}\n",
            None,
            f"### What happened?\n\n{GERMAN_REPORT}\n",
            "de",
        ),
        # The title of a link shows only on hover.
        (
            f'It crashes on start. [log](https://example.com/a "{GERMAN_REPORT}")',
            None,
            "It crashes on start. [log](https://example.com/a)",
            "en",
        ),
    ],
)
def test_the_language_is_the_one_of_the_words_that_github_shows(
    body, comment, github_shows, language
):
    comments = [] if comment is None else [make_comment(1, "reporter", comment, 0)]
    shown = [] if comment is None else [make_comment(1, "reporter", "Thanks.", 0)]
    assert assistant.issue_language(make_issue(body=body), comments) == language
    assert assistant.issue_language(make_issue(body=github_shows), shown) == language


# The seven kinds of parts that GitHub doesn't show as they are written, each with
# its note, as close to the words around them as Markdown lets them stand: a
# drawing and math within a row, the others on rows of their own.
REMOVED = {
    "table": (assistant.TABLE_NOTE, "\n\n| a |\n|---|\n| b | c |\n\n"),
    "info": (assistant.INFO_NOTE, "\n\n```python x\ny\n```\n\n"),
    "drawing": (assistant.DRAWING_NOTE, '<pre lang="mermaid">x</pre>'),
    "diagram": (assistant.DIAGRAM_NOTE, "\n\n```mermaid\ngraph TB\n%% x\n```\n\n"),
    "math": (assistant.MATH_NOTE, " $\\color{red}x$ "),
    "definition": (assistant.DEFINITION_NOTE, "\n\n[a]: https://example.com\n\n"),
    "footnote": (assistant.FOOTNOTE_NOTE, "\n\n[^n]: x\n\n"),
}


NOTES = [note for note, _ in REMOVED.values()] + [assistant.DEPTH_NOTE]


@pytest.mark.parametrize(("note", "part"), REMOVED.values(), ids=REMOVED)
def test_the_notes_of_the_cleaning_count_for_no_language(note, part):
    """The AI reads a note in the place of each part that went, so that it knows
    that something was there. What the assistant decides by itself reads a space
    there instead, so that no word of a note counts: the space keeps the words on
    both sides apart, as the note does, and the rows as they are."""
    text = f"Value{part}Error"
    read = assistant.shown_text(text)[0]
    assert note in read
    shown = assistant.as_shown(text)
    assert not [note for note in NOTES if note in shown]
    assert shown == read.replace(note, " ")
    words = re.findall(r"\w+", shown)
    assert (words[0], words[-1]) == ("Value", "Error")
    assert "ValueError" not in words
    assert "valueerror" not in assistant.search_terms(make_issue(body=text))
    assert "valueerror" in assistant.search_terms(make_issue(body="ValueError"))


@pytest.mark.parametrize(
    "removed",
    [
        # Rows with a cell too many, and a diagram with comments, made it English.
        "| a |\n|---|\n" + "| b | c |\n" * 3,
        "```mermaid\ngraph TB\n" + "%% x\n" * 3 + "```\n",
        '<pre lang="mermaid">x</pre>\n\n' * 3,
        "$\\color{red}x$\n",
        "[a]: https://example.com\n\n[^n]: x\n",
        "```text a b c\nx\n```\n" * 3,
    ],
    ids=["table", "diagram", "drawings", "math", "definitions", "fences"],
)
def test_a_report_keeps_its_language_beside_what_github_doesn_t_show(removed):
    body = f"{SHORT_GERMAN}\n\n{removed}"
    assert assistant.issue_language(make_issue(body=body), []) == "de"
    comments = [make_comment(1, "reporter", body, 0)]
    assert assistant.issue_language(make_issue(body=SHORT_GERMAN), comments) == "de"


@pytest.mark.parametrize(("note", "part"), REMOVED.values(), ids=REMOVED)
def test_a_box_beside_a_part_that_went_is_read_as_github_shows_it(note, part):
    """A box above or below a part that went is ticked when it is ticked, and
    unticked when it isn't: the space in the place of the note ticks nothing."""
    for tick, ticked in (("X", True), (" ", False)):
        box = f"- [{tick}] Don't let the AI assistant read this issue.\n"
        for answer in (f"{part}{box}", f"{box}{part}"):
            body = f"{BUG_BODY}\n### Automated analysis\n\n{answer}"
            assert assistant.box_ticked(body, CONFIG) is ticked, answer


def test_a_box_after_a_part_that_went_on_its_row_keeps_the_ai_out():
    """Where a drawing or math stood before the box on its row, the box counts as
    ticked: so hidden text only keeps the AI out, never lets it in."""
    for part in ('<pre lang="mermaid">x</pre>', "$\\color{red}x$"):
        box = f"- {part}[X] Don't let the AI assistant read this issue.\n"
        body = f"{BUG_BODY}\n### Automated analysis\n\n{box}"
        assert assistant.box_ticked(body, CONFIG)
        assert not assistant.box_ticked(body.replace("[X]", "[ ]"), CONFIG)


@pytest.mark.parametrize(
    ("note", "part", "denies"),
    [
        (note, part, kind in {"drawing", "math"})
        for kind, (note, part) in REMOVED.items()
    ],
    ids=REMOVED,
)
def test_a_part_that_went_ends_no_clause_of_a_denial(note, part, denies):
    """A drawing or math between a negation and a closing keyword leaves one clause,
    so the issue stays open. The other parts stand on rows of their own, between
    which a clause ends, as it does between the words of two rows."""
    text = f"This doesn't{part}close #12"
    assert note in assistant.shown_text(text)[0]
    assert assistant.denies_closing(text, "owner/project", 12) is denies
    assert not assistant.denies_closing("This doesn't\n\nclose #12", "o/p", 12)


@pytest.mark.parametrize(
    ("note", "part", "labels"),
    [
        (note, part, [] if kind in {"table", "info", "diagram"} else ["area: cards"])
        for kind, (note, part) in REMOVED.items()
    ],
    ids=REMOVED,
)
def test_the_answer_of_the_area_is_read_without_a_note(config, note, part, labels):
    """The answer of the area chooses its label beside a part that went, as GitHub
    shows it. Of a table, fenced code and a diagram, GitHub shows the rest in the
    answer."""
    body = f"### Area\n\nLive card{part}\n"
    assert note in assistant.shown_text(body)[0]
    assert assistant.form_labels(make_issue(body=body), config) == labels


def test_a_row_that_held_only_a_part_that_went_still_holds_text():
    """A definition can't interrupt a paragraph, so GitHub shows one below a row of
    math as text. The definitions are found in the text with the notes, so that the
    space in the place of the math leaves no blank row after which the definition
    would go, and with it the words that deny the fix."""
    rest = '[a]: https://example.com "This doesn\'t close #12"\n'
    text = f"$\\color{{red}}x$\n{rest}"
    assert assistant.shown_text(text)[0] == f"{assistant.MATH_NOTE}\n{rest}"
    assert assistant.as_shown(text) == f" \n{rest}"
    assert assistant.denies_closing(text, "owner/project", 12)
    # In a definition, a note of a part goes with the definition.
    text = "[a]: https://example.com '<pre lang=\"mermaid\">x</pre>'\n\nshown"
    assert assistant.shown_text(text)[0] == f"{assistant.DEFINITION_NOTE}\n\nshown"
    assert assistant.as_shown(text) == " \n\nshown"


@pytest.mark.parametrize("code", ["de", "ja", "ru", "zh"])
def test_a_report_below_the_instruction_of_a_template_keeps_its_language(code):
    catalog = tomllib.loads((LOCALES / f"{code}.toml").read_text("utf-8"))
    issue = make_issue(body=f"{ENGLISH_INSTRUCTION}\n\n{catalog['sample']}")
    assert assistant.issue_language(issue, []) == code
    # A text with too few words still gets English.
    assert assistant.issue_language(make_issue(body=ENGLISH_INSTRUCTION), []) == "en"


# An answer of the area field that GitHub doesn't show, below the one it shows.
HIDDEN_AREA = "\n<!--\n### Area\n\nX01 game\n\n### x\n-->\n"


def test_the_area_is_the_one_that_github_shows(config):
    for body in (f"### Area\n\nLive card\n{HIDDEN_AREA}", "### Area\n\nLive card\n"):
        assert assistant.form_labels(make_issue(body=body), config) == ["area: cards"]
    # Several options of a dropdown, and no answer, read as before.
    several = f"### Area\n\nLive card, X01 game\n\n<!-- Other -->\n{HIDDEN_AREA}"
    assert assistant.form_labels(make_issue(body=several), config) == [
        "area: cards",
        "area: games",
    ]
    unanswered = f"### Area\n\n_No response_\n{HIDDEN_AREA}"
    assert assistant.form_labels(make_issue(body=unanswered), config) == []
    # GitHub shows the area `Live card, x`: the title of the link only on hover.
    titled = '### Area\n\nLive card, [x](https://example.com/a "a, X01 game, b")\n'
    assert assistant.form_labels(make_issue(body=titled), config) == ["area: cards"]


def test_a_new_issue_gets_the_labels_and_owners_of_the_area_that_github_shows(config):
    config = routed(config, games=("bob",))
    issue = make_issue(labels=(), body=BUG_BODY + HIDDEN_AREA)
    github = routed_github(config, issue)
    assistant.handle_event(github, "issues", event("opened", issue), config)
    assert "area: games" not in github.labels_of(12)
    assert "area: cards" in github.labels_of(12)
    assert github.store[12]["assignees"] == [{"login": "alice"}]
