"""The box of the forms that keeps the AI out of an issue, and the forms themselves."""

import dataclasses
import html.parser
import json
import re
import shutil
from pathlib import Path

import pytest

import issue_assistant as assistant
from scenes import (
    GERMAN_REPORT,
    MUTED_NOTE,
    SERVER,
    STARTER_OPTIONS,
    TICKED_NOTE,
    command_event,
    read_lines,
    related,
    with_server,
)
from support import (
    BOT_USER,
    BOX,
    BOX_TICKED,
    BOX_TICKED_HTML,
    BOX_UNTICKED,
    BUG_BODY,
    BUG_HTML,
    CONFIG,
    OPT_OUT_RENDERED,
    REPOSITORY,
    FakeGitHub,
    analysis,
    at,
    earlier_form_fields,
    event,
    make_comment,
    make_issue,
    run_main,
)

# Reading issues


def test_form_answers_are_read_by_their_label():
    fields = assistant.form_fields(BUG_BODY)
    assert fields["Area"] == "Live card"
    assert fields["Version"] == "1.9.0"
    assert fields["Last version that worked"] == ""
    assert assistant.form_fields("Just text") == {}


@pytest.mark.parametrize(
    "body",
    [
        BUG_BODY,
        BUG_BODY.replace("\n", "\r\n"),
        "### Area\n\nOther\n",
        "### What happened?\n\nOld\n\n### Area\n\n_No response_\n",
        "### What happened?\n\nThe card <!-- hidden --> is empty.\n",
        # Headings back to back, with tabs, and an answer without a line break.
        "### Area\n### Version\n1.9.0\n###\tSteps\t\n\n1. Throw\n2. Look",
        "###  \n\nNo label\n",
        # Text before the first heading; other headings and code in an answer.
        "Hello\n\n### Logs\n\n```text\n#### not a heading\n###no blank\n```\n#### Sub\n",
        # A label twice keeps its last answer, in the place of the first.
        "### A\n\none\n\n### B\n\ntwo\n\n### A\n\nthree\n",
        "### Größe\n\n12 cm\n\n### 型号\n\nX-1\n",
        "Just text",
        "",
    ],
)
def test_forms_read_as_they_always_did(body):
    assert assistant.form_fields(body) == earlier_form_fields(body)


def test_a_form_heading_is_one_whole_line():
    # The label of a heading is never the next line; earlier, it was.
    assert assistant.form_fields("### \nArea\n") == {"": "Area"}
    # A heading on the last line has no answer under it, so it starts no field.
    assert assistant.form_fields("### Area\n\nLive card\n\n### Version") == {
        "Area": "Live card"
    }
    assert assistant.form_fields("Some text\n\n### Thanks") == {}


def test_a_form_reads_in_its_parts():
    body = "Before\r\n\r\n### A\r\n\r\none\r\n\r\n### B\r\n\r\ntwo\r\n\r\n### A\r\n\r\nthree"
    assert assistant.form_parts(body) == (
        "Before\r\n\r\n",
        [("A", "one"), ("B", "two"), ("A", "three")],
    )
    assert assistant.form_fields(body) == {"A": "three", "B": "two"}
    assert assistant.form_parts("Just text") == ("Just text", [])
    assert assistant.form_parts("") == ("", [])
    # For the excerpt, a heading in fenced code is part of the answer around it, also
    # with the line breaks of Windows, up to the fence that closes the code.
    code = "### Logs\r\n\r\n~~~\r\n### Fixed\r\n~~~\r\n### Version\r\n\r\n1.2\r\n"
    assert assistant.form_parts(code, outside_code=True)[1] == [
        ("Logs", "~~~\r\n### Fixed\r\n~~~"),
        ("Version", "1.2"),
    ]
    # Code that the text doesn't close runs to its end, as GitHub shows it.
    unclosed = "### Logs\n\n```\n### Version\n\n1.2\n"
    assert assistant.form_parts(unclosed, outside_code=True)[1] == [
        ("Logs", "```\n### Version\n\n1.2")
    ]
    # What decides, such as the box of the opt-out, reads every heading.
    assert assistant.form_fields(code) == {
        "Logs": "~~~",
        "Fixed": "~~~",
        "Version": "1.2",
    }
    assert assistant.form_fields(unclosed) == {"Logs": "```", "Version": "1.2"}


@pytest.mark.parametrize(
    "answer",
    [
        # A fence that the reporter never closes.
        "```yaml\nkey: value",
        # A pasted line of three backticks in a field with `render: shell`, which
        # GitHub fences itself: its closing fence then opens a new one.
        "```shell\n$ make\n```\nmore\n```",
    ],
)
def test_no_fence_of_a_reporter_hides_the_box_of_the_opt_out(answer):
    body = f"### Logs\n\n{answer}\n{BOX.format('X')}"
    assert assistant.box_ticked(body, CONFIG)
    assert assistant.opted_out(
        {"body": body, "labels": [{"name": assistant.MUTED}]}, CONFIG
    )
    assert "[X]" not in assistant.without_box(body, CONFIG)


# The box of the forms that keeps the AI out of an issue


def opened_with(config, body, author="reporter", association="NONE"):
    """A new issue with the text `body`, its fake GitHub and its plan."""
    issue = make_issue(body=body, author=author, association=association, labels=())
    github = FakeGitHub(config, issue)
    payload = event("opened", github.issue(12), author)
    return github, assistant.handle_event(github, "issues", payload, config)


@pytest.mark.parametrize(
    "box",
    ["- [X] No AI", "- [x] No AI", "* [x] No AI", "  - [X] No AI", "- [ ] A\n- [x] B"],
)
def test_a_ticked_box_keeps_the_ai_out_of_a_new_issue(config, box):
    body = f"{BUG_BODY}\n### Automated analysis\n\n{box}\n"
    github, plan = opened_with(config, body)
    assert (plan.mode, plan.notes) == ("none", [TICKED_NOTE])
    # All that runs without AI goes on: the labels of its form and the triage.
    assert github.labels_of(12) == {"area: cards", "needs-triage", "assistant-muted"}


@pytest.mark.parametrize(
    "body",
    [
        BUG_BODY,
        BOX_UNTICKED,
        f"{BUG_BODY}\n### Automated analysis\n\n_No response_\n",
        # A box of another field, and a box without a field.
        f"{BUG_BODY}\n### Checklist\n\n- [X] I searched the issues\n",
        f"- [X] Automated analysis\n\n{BUG_BODY}",
        # No list item, whatever the words look like.
        f"{BUG_BODY}\n### Automated analysis\n\nSee [x] in the log\n",
    ],
)
def test_without_a_ticked_box_a_new_issue_gets_its_analysis(config, body):
    github, plan = opened_with(config, body)
    assert plan.mode == "triage"
    assert "assistant-muted" not in github.labels_of(12)


def test_the_box_of_a_maintainer_s_issue_mutes_it_too(config):
    github, plan = opened_with(config, BOX_TICKED, "maintainer", "OWNER")
    assert plan.notes == [TICKED_NOTE]
    assert "assistant-muted" in github.labels_of(12)


READINGS_OF_AN_EVENT = [assistant.READING_CLEANED, assistant.READING_RENDERED]


@pytest.mark.parametrize("reading_", READINGS_OF_AN_EVENT)
def test_the_box_follows_the_name_in_the_settings(config, reading_):
    """A form in another language names the field in its own words: the box below that
    heading keeps the AI out, and one below another heading doesn't."""
    named = dataclasses.replace(config, opt_out_field="Keine KI")
    for field, mode in (("Automated analysis", "triage"), ("Keine KI", "none")):
        body = BOX_TICKED.replace("Automated analysis", field)
        page = BOX_TICKED_HTML.replace("Automated analysis", field)
        github = FakeGitHub(named, make_issue(body=body, body_html=page))
        reader = assistant.TextReader(REPOSITORY, reading_)
        payload = event("opened", github.issue(12))
        plan = assistant.handle_event(github, "issues", payload, named, reader=reader)
        assert plan.mode == mode, field
        assert bool(github.rendering.requests) is reader.renders
        if mode == "none":
            note = TICKED_NOTE.replace("Automated analysis", field)
            assert plan.notes == [note]
            # Only the box that the text offers lets its reporter ask for the AI.
            plan, _ = command_event(
                named, github, "/assistant again", "reporter", "NONE"
            )
            assert plan.mode == "triage"


def test_a_click_on_a_box_of_another_name_answers_no_question(config):
    named = dataclasses.replace(config, opt_out_field="Keine KI")
    ticked, unticked = (
        body.replace("Automated analysis", "Keine KI")
        for body in (BOX_TICKED, BOX_UNTICKED)
    )
    _, plan = edited_box(named, ticked, unticked)
    assert plan.notes == ["Unticking the box alone starts nothing."]
    # Its words alone offer it as well, below no heading of the field.
    options = dataclasses.replace(named, opt_out_options=STARTER_OPTIONS)
    assert assistant.offers_box(f"- [ ] {OPTION}\n", options)
    assert not assistant.offers_box(f"- [ ] {OPTION}\n", named)


@pytest.mark.parametrize("reading_", READINGS_OF_AN_EVENT)
def test_the_area_follows_the_name_of_its_field_in_the_settings(config, reading_):
    named = dataclasses.replace(config, area_field="Bereich")
    for field, labels in (("Area", set()), ("Bereich", {"area: cards"})):
        github = FakeGitHub(
            named,
            make_issue(
                labels=(),
                body=BUG_BODY.replace("### Area", f"### {field}"),
                body_html=BUG_HTML.replace(">Area<", f">{field}<"),
            ),
        )
        reader = assistant.TextReader(REPOSITORY, reading_)
        payload = event("opened", github.issue(12))
        assistant.handle_event(github, "issues", payload, named, reader=reader)
        assert github.labels_of(12) - {"needs-triage"} == labels, field


def test_a_ticked_box_creates_the_label_where_it_is_missing(config):
    github, _ = opened_with(config, BOX_TICKED)
    created = [
        call[2]["name"] for call in github.calls if call[:2] == ("POST", "labels")
    ]
    assert created == ["assistant-muted"]


def edited_box(config, before, after, editor="reporter", labels=("bug",)):
    """The text of #12 changed from `before` to `after`; its fake GitHub and plan."""
    github = FakeGitHub(config, make_issue(labels=labels, body=before))
    changes = github.edit(12, editor, body=after)
    payload = event("edited", github.issue(12), editor, changes=changes)
    return github, assistant.handle_event(github, "issues", payload, config)


def test_a_click_on_the_box_in_the_issue_keeps_the_ai_out_from_then_on(config):
    github, plan = edited_box(
        config, BOX_UNTICKED, BOX_TICKED, labels=("bug", "needs-info", "stale")
    )
    assert (plan.mode, plan.notes) == ("none", [TICKED_NOTE])
    # A click answers no question, so the issue goes on waiting.
    assert github.labels_of(12) == {"bug", "needs-info", "stale", "assistant-muted"}


@pytest.mark.parametrize(
    ("before", "after", "editor"),
    [
        # A box that stays ticked doesn't undo the /assistant unmute of a maintainer.
        (BOX_TICKED, f"{BOX_TICKED}\nVersion 1.9.1", "reporter"),
        # Only the reporter speaks for the reporter.
        (BOX_UNTICKED, BOX_TICKED, "maintainer"),
    ],
)
def test_other_edits_of_a_ticked_box_mute_nothing(config, before, after, editor):
    github, plan = edited_box(config, before, after, editor)
    assert plan.notes == ["Edit without a pending question."]
    assert "assistant-muted" not in github.labels_of(12)


def test_a_box_written_into_an_old_text_mutes_it_as_an_edit_of_the_text(config):
    github, plan = edited_box(config, BUG_BODY, BOX_TICKED)
    assert plan.notes == [TICKED_NOTE, "Edit without a pending question."]
    assert "assistant-muted" in github.labels_of(12)


def test_a_click_that_unticks_the_box_answers_no_question(config):
    waiting = ("bug", "needs-info", "stale")
    github, plan = edited_box(config, BOX_TICKED, BOX_UNTICKED, labels=waiting)
    assert (plan.mode, plan.notes) == (
        "none",
        ["Unticking the box alone starts nothing."],
    )
    assert github.labels_of(12) == set(waiting)


# A box of the opt-out that GitHub doesn't show, below the one that it shows.
HIDDEN_BOX = "\n<!--\n### Automated analysis\n\n- [{}] Something else.\n-->\n"


@pytest.mark.parametrize(
    "body",
    [
        # GitHub shows the box ticked: an unticked one that it hides unticks nothing.
        BOX_TICKED + HIDDEN_BOX.format(" "),
        # GitHub shows it unticked, and a ticked one that it hides keeps the AI out
        # all the same: hidden text can only keep the AI out, never let it in.
        BOX_UNTICKED + HIDDEN_BOX.format("x"),
    ],
)
def test_a_box_ticked_anywhere_keeps_the_ai_out(body):
    assert assistant.box_ticked(body, CONFIG)
    assert assistant.opted_out(
        {"body": body, "labels": [{"name": assistant.MUTED}]}, CONFIG
    )


def test_a_box_unticked_everywhere_lets_the_ai_in():
    assert not assistant.box_ticked(BOX_UNTICKED + HIDDEN_BOX.format(" "), CONFIG)


def test_a_click_on_the_box_above_a_hidden_one_is_still_a_click(config):
    waiting = ("bug", "needs-info", "stale")
    hidden = HIDDEN_BOX.format(" ")
    github, plan = edited_box(
        config, BOX_UNTICKED + hidden, BOX_TICKED + hidden, labels=waiting
    )
    assert (plan.mode, plan.notes) == ("none", [TICKED_NOTE])
    assert github.labels_of(12) == {*waiting, "assistant-muted"}
    github, plan = edited_box(
        config, BOX_TICKED + hidden, BOX_UNTICKED + hidden, labels=waiting
    )
    assert (plan.mode, plan.notes) == (
        "none",
        ["Unticking the box alone starts nothing."],
    )
    assert github.labels_of(12) == set(waiting)


def test_an_answer_saved_with_a_tick_counts_and_starts_no_follow_up(config):
    github = FakeGitHub(
        config, make_issue(labels=("bug", "needs-info"), body=BOX_UNTICKED)
    )
    github.comment_store[12] = [analysis(questions=1)]
    changes = github.edit(12, "reporter", body=f"The log says this.\n\n{BOX_TICKED}")
    payload = event("edited", github.issue(12), "reporter", changes=changes)
    plan = assistant.handle_event(github, "issues", payload, config)
    assert github.labels_of(12) == {"bug", "assistant-muted"}
    assert plan.mode == "none"
    assert plan.notes[0] == TICKED_NOTE
    assert "The reporter answered." in plan.notes


def test_an_answer_saved_with_an_untick_counts_as_an_answer(config):
    github, plan = edited_box(
        config,
        BOX_TICKED,
        f"The log says this.\n\n{BOX_UNTICKED}",
        labels=("bug", "needs-info", "assistant-muted"),
    )
    assert github.labels_of(12) == {"bug", "assistant-muted"}
    assert plan.mode == "none"
    assert "The reporter answered." in plan.notes


def test_a_click_that_unticks_the_box_lets_in_no_ai_by_itself(config):
    muted = ("bug", "needs-triage", "assistant-muted")
    github, plan = edited_box(config, BOX_TICKED, BOX_UNTICKED, labels=muted)
    assert (plan.mode, plan.notes) == (
        "none",
        ["Unticking the box alone starts nothing."],
    )
    assert "assistant-muted" in github.labels_of(12)
    # The reporter's request does, as the form says.
    plan, reactions = command_event(
        config, github, "/assistant again", "reporter", "NONE"
    )
    assert (plan.mode, reactions) == ("triage", ["eyes"])
    assert "assistant-muted" not in github.labels_of(12)


# The whole bug form of the starter templates with the field of the opt-out written
# in 89 ways, GitHub's HTML of each (`gh api -X POST markdown`, mode gfm) and what a
# browser shows of it under the heading of the field: `ticked`, `unticked`, `no
# box`, or one state for each box.
OPT_OUT_BOXES = json.loads(
    (Path(__file__).with_name("fixtures") / "opt-out-boxes.json").read_text("utf-8")
)


# The texts whose page shows no ticked box, which the assistant still counts as
# ticked: where it can't tell, the AI stays out. Each is a price, counted here.
BOX_PRICE = {
    "t17": "five blanks after the hyphen: code in the list item",
    "t19": "no blank after the box",
    "t30": "a comment before the box on its row: an HTML block",
    "t32": "the box inside <div> without blank rows",
    "t36": "a box without its text",
    "t37": "a box with only a blank after it",
    "t41": "a backslash before the hyphen",
    "t42": "four blanks before the hyphen: indented code",
    "t44": "the box in fenced code",
    "t45": "a zero-width space before the box",
    "t48": "the box inside <details> without blank rows",
    "t49": "a number other than 1 that can't start a list after text",
    "t53": "a backslash before the x",
    "n01": "the mark of an item alone, then the box not indented below it",
    "n04": "a quoted mark of an item alone, then the box too little indented",
}


def with_starter_forms(config):
    """The settings with the words of the box of the opt-out in the starter forms."""
    return dataclasses.replace(config, opt_out_options=STARTER_OPTIONS)


@pytest.mark.parametrize("case", OPT_OUT_BOXES, ids=lambda case: case["id"])
def test_every_box_that_github_shows_ticked_keeps_the_ai_out(config, case):
    config = with_starter_forms(config)
    ticked = "ticked" in case["page"].split("/")
    assert ticked or "checked" not in case["html"].split("Automated", 2)[-1]
    kept_out = ticked or case["id"] in BOX_PRICE
    assert assistant.box_ticked(case["text"], config) == kept_out
    github, plan = opened_with(config, case["text"])
    assert (plan.mode == "none") == kept_out


def test_the_starter_forms_give_the_words_of_their_box(config):
    starter = dataclasses.replace(config, root=assistant.TEMPLATES)
    assert assistant.opt_out_options(starter) == STARTER_OPTIONS
    # Another name of the field has other boxes, here none.
    assert (
        assistant.opt_out_options(dataclasses.replace(starter, opt_out_field="Other"))
        == ()
    )


def test_a_form_that_can_t_be_read_gives_no_words_of_the_box(config, tmp_path):
    forms = tmp_path / assistant.FORMS
    forms.mkdir(parents=True)
    (forms / "a.yml").write_text("body: [", encoding="utf-8")
    (forms / "b.yml").write_text("- a list\n", encoding="utf-8")
    (forms / "c.yml").write_text("body: a text\n", encoding="utf-8")
    (forms / "d.yml").write_text(
        "body:\n"
        "  - a text\n"
        "  - attributes: a text\n"
        "  - attributes: {label: Automated analysis, options: a text}\n"
        "  - attributes:\n"
        "      label: Automated analysis\n"
        "      options: [{required: false}, {label: '  '}, 3, Plain words, "
        "{label: ' Keep it out. '}]\n",
        encoding="utf-8",
    )
    (forms / "e.yaml").write_text(
        "body:\n"
        "  - attributes: {label: Automated analysis, options: [{label: Keep it out.}]}\n",
        encoding="utf-8",
    )
    assert assistant.opt_out_options(dataclasses.replace(config, root=tmp_path)) == (
        "Plain words",
        "Keep it out.",
    )


def test_forms_without_a_reader_of_yaml_give_no_words_of_the_box(config, monkeypatch):
    def unreadable(path, where=""):
        raise assistant.AssistantError("Reading YAML needs PyYAML or yq")

    monkeypatch.setattr(assistant.setup_check, "load_yaml", unreadable)
    starter = dataclasses.replace(config, root=assistant.TEMPLATES)
    assert assistant.opt_out_options(starter) == ()


def test_the_box_of_the_option_counts_without_the_heading_of_its_field():
    field = "Automated analysis"
    for row in [
        "- [x] Don't let the AI assistant read this issue.",
        "- \\[X] don't let the ai assistant READ this issue",
        "1. [x] Please: don't let the AI assistant read this issue!",
        "> * [x] Don\\'t let the AI assistant read this issue.",
    ]:
        text = f"### Checklist\n\n- [X] I searched.\n\n{row}\n\n### After\n\nText\n"
        named, ticked, kept = assistant.opt_out_of(text, field, STARTER_OPTIONS)
        assert (named, ticked) == (True, True), row
        # A click on it is no edit of the text.
        assert kept == "### Checklist\n\n- [X] I searched.\n\n\n### After\n\nText\n"
    # Unticked, it offers the box and ticks nothing.
    unticked = "- [ ] Don't let the AI assistant read this issue.\n"
    assert assistant.opt_out_of(unticked, field, STARTER_OPTIONS) == (True, False, "")
    # Its words may go on over every row of its item, as the item does on the page,
    # also into a second paragraph of the item.
    for text, ticked in [
        ("- [x] Don't let the AI\n  assistant read this issue.\n", True),
        ("- [ ] Don't let the AI\nassistant read this issue.\n", False),
        ("- [x] Don't let the\nAI\nassistant read this issue.\n", True),
        ("- [ ] Don't let the\nAI\nassistant read this issue.\n", False),
        ("- [x] Don't let the AI\n\n  assistant read this issue.\n", True),
        ("- [x] Don't let the AI\n  ### assistant read this issue.\n", True),
    ]:
        assert assistant.opt_out_of(text, field, STARTER_OPTIONS) == (
            True,
            ticked,
            text.split("\n", 1)[1],
        ), text
    # The words one right after the other, after a box, and only words of a box: a
    # new box, a blank row and a row indented less than the box, or a heading
    # indented less than the box, ends its item.
    for text in [
        "- [x] Don't let the AI\n### assistant read this issue.\n",
        "> - [x] Don't let the AI\n> # assistant read this issue.\n",
        "- [x] Don't let the AI read this assistant issue.\n",
        "Don't let the AI assistant read this issue.\n- [x] Other\n",
        "- [ x] Don't let the AI assistant read this issue.\n",
        "- [x] Let the AI assistant read this issue.\n",
        "- [x] Do let the AI assistant read this issue.\n",
        "- [x] Don't let the AI\n- [x] assistant read this issue.\n",
        "- [x] Don't let the AI\n\nassistant read this issue.\n",
        "  - [x] Don't let the AI\n\n assistant read this issue.\n",
    ]:
        assert assistant.opt_out_of(text, field, STARTER_OPTIONS) == (
            False,
            False,
            text,
        ), text
    # Without the words of the forms, or with a box without a word, it stays unread.
    text = "- [x] Don't let the AI assistant read this issue.\n"
    assert assistant.opt_out_of(text, field)[:2] == (False, False)
    assert assistant.opt_out_of(text, field, ("🤖", ""))[:2] == (False, False)


def rows_read(words, text):
    """For each row of the text, whether a run of the words ends in it."""
    runs = assistant.Runs(words)
    return [runs.read(row) for row in text.split("\n")]


def test_the_words_of_the_box_are_read_as_whole_words_of_the_page():
    for text in [
        "Don't let the AI<br>assistant read this issue.",
        "Don't let the AI<br/>assistant read this issue.",
        "Don't let the AI assis**tant** read this issue.",
        "Don't let the AI assis`tant` read this issue.",
        "_Don't let the AI assistant read this issue._",
        "Don't let the AI <b>assistant</b> read this issue.",
        "Don't let the [AI assistant](https://example.com) read this issue.",
        "Don't let the [AI assistant](https://example.com/a_(b)) read this issue.",
        "Don't let the [AI assistant][r] read this issue.",
        "Don't let the AI[^1] assistant read this issue.",
        # A reference or a note that is not defined, which the page shows as typed.
        "Don't let the [AI][assistant] read this issue.",
        "Don't let the AI][assistant] read this issue.",
        "Don't let the AI](assistant) read this issue.",
        "Don't let the AI [^assistant] read this issue.",
        # Over rows, also with a tag of its own between them, or after a link.
        "Don't let the\nAI\nassistant read this issue.",
        "Don't let the AI\n<b>\nassistant</b> read this issue.",
        "Don't let the [AI](https://example.com)\nassistant read this issue.",
        "Don't let the AI assistant\nread this issue.",
    ]:
        assert rows_read(STARTER_OPTIONS, text)[-1], text
    name = ("Automated analysis",)
    for text in [
        "### Automated<br>analysis",
        "<h3>Automated<br>analysis</h3>",
        "### Auto**mated** analysis",
        "### Auto`mated` analysis",
        "### [Automated](https://example.com) [analysis](https://example.com)",
        "### Automated[^1] analysis",
        "### _Automated analysis_",
        "### Automated](analysis)",
        "The\nautomated\nanalysis",
    ]:
        assert rows_read(name, text)[-1], text
    # Never inside a longer word, nor as letters that only a word holds.
    assert rows_read(name, "The nonautomated analysis") == [False]
    assert rows_read(name, "Automated analysisx") == [False]
    assert rows_read(("AI",), "It fails again.\nISSUE_ASSISTANT_AI_RUNNER") == [
        False,
        False,
    ]
    assert rows_read(("AI",), "_AI_ fails") == [True]
    # A run found on one row doesn't count again on the next.
    assert rows_read(name, "Automated analysis\nanalysis") == [True, False]
    # Words as they are written count at once, and their pieces still go on into
    # the next row.
    assert rows_read(name, "### Automated analysis\nautomated\nanalysis") == [
        True,
        False,
        True,
    ]
    # The end of a paragraph or an item ends every run, also one of the words as
    # they are written.
    runs = assistant.Runs(name)
    assert not runs.read("Automated")
    runs.end()
    assert not runs.read("analysis")
    assert runs.read("analysis automated analysis")
    runs.end()
    assert runs.tails == ("", "") and not runs.read("analysis")
    # Of the rows before, it keeps the last whole pieces with fewer letters than the
    # words: none after a piece longer than them.
    runs = assistant.Runs(("abcd",))
    assert runs.read("a bcd e") and runs.tails == ("\0e", "\0e")
    assert not runs.read("x abcdefg") and runs.tails == ("", "")
    assert not runs.read("abcdef") and runs.tails == ("", "")
    assert not runs.read("ab <b>") and runs.tails == ("\0ab", "\0ab\0b")
    assert runs.read("cd")
    # Words without a letter give no run.
    assert assistant.Runs(("🤖", "")).letters == []


def test_a_run_goes_on_over_the_hidden_parts_and_the_typed_ones_of_the_rows_before():
    name = ("Automated analysis",)
    # A row with only the `]` of a link takes out its destination as well.
    assert rows_read(name, "[Auto\n](x)mated analysis") == [False, True]
    # A note that the page may show as typed goes on into a row without one.
    assert rows_read(name, "[^Automated]\nanalysis") == [False, True]
    # The tail keeps all whole pieces with fewer letters than the words, not only
    # the last.
    assert rows_read(name, "xxxxxxxxxxxxxxxxxxxx Auto mated\nanalysis") == [False, True]
    # Words without a letter are never written in a row.
    runs = assistant.Runs(("?!",))
    assert not runs.read("?!") and not runs.read("") and not runs.read(" ")


# The settings of a short name of the field, or a short word of its box, and a text
# of an author who did not opt out, whose letters hold that name only inside longer
# words or over the end of a word.
SHORT_NAMES = [
    ("X", (), "### Expected behaviour\n\n- [x] It works.\n"),
    ("AI", (), "It fails again.\n- [x] I tried it twice.\n"),
    ("AI", (), "Pair\nprogramming fails.\n- [x] I tried it twice.\n"),
    ("Checklist", (), "I read the checklists.\n- [x] I tried it twice.\n"),
    (
        "Automated analysis",
        (),
        "The nonautomated analysis fails.\n- [x] I tried it twice.\n",
    ),
    ("Automated analysis", ("Yes",), "- [x] They establish a link.\n"),
    ("Automated analysis", ("Yes",), "- [x] Eyes\n  sight is fine.\n"),
]


# Letters of a short name of the field split by a blank or punctuation still name
# it, as markup between them does: the price is that the AI stays out.
SPLIT_NAMES = [
    ("AI", "This is a I/O bug.\n- [x] I tried it twice.\n"),
    ("AI", "Is it A.I.?\n- [x] I tried it twice.\n"),
]


@pytest.mark.parametrize(("field", "text"), SPLIT_NAMES)
def test_a_short_name_of_the_field_split_by_a_blank_still_names_it(config, field, text):
    config = dataclasses.replace(config, opt_out_field=field, opt_out_options=())
    assert assistant.box_ticked(text, config)


@pytest.mark.parametrize(("field", "options", "text"), SHORT_NAMES)
def test_a_short_name_of_the_field_counts_only_as_whole_words(
    config, field, options, text
):
    config = dataclasses.replace(config, opt_out_field=field, opt_out_options=options)
    assert not assistant.box_ticked(text, config)
    assert not assistant.offers_box(text, config)


def test_a_click_on_the_box_of_the_option_without_its_heading_answers_no_question(
    config,
):
    config = with_starter_forms(config)
    waiting = ("bug", "needs-info", "stale")
    # Also with its words over three rows, and in a second paragraph of its item.
    for words in [
        "Don't let the AI assistant read this issue.",
        "Don't let the\n  AI\n  assistant read this issue.",
        "Don't let the AI\n\n  assistant read this issue.",
    ]:
        box = f"{BUG_BODY}\n- [{{}}] {words}\n"
        github, plan = edited_box(
            config, box.format(" "), box.format("x"), labels=waiting
        )
        assert (plan.mode, plan.notes) == ("none", [TICKED_NOTE]), words
        assert github.labels_of(12) == {*waiting, "assistant-muted"}, words


OPTION = "Don't let the AI assistant read this issue."


# The box of the option in place of the field of the opt-out of the bug form, below
# its checklist, and whether the page shows it ticked, as GitHub's renderer writes it
# (`gh api -X POST markdown`, mode gfm): `price` where the page shows no ticked box
# and the assistant still keeps the AI out, as it can't tell.
@pytest.mark.parametrize(
    ("box", "shown"),
    [
        (f"- [x] {OPTION}", "ticked"),
        (f"- [X] {OPTION.lower()}", "ticked"),
        (f"> - [x] {OPTION}", "ticked"),
        (f"1. [x] {OPTION}", "ticked"),
        (f"- \\[x] {OPTION}", "ticked"),
        ("- [x] Don't let the AI assistant read <b>this</b> issue.", "ticked"),
        ("- [x] Don't let the AI assistant read this&#32;issue.", "ticked"),
        (f"- [x] [{OPTION}](https://example.com)", "ticked"),
        (f"<details><summary>More</summary>\n\n- [x] {OPTION}\n\n</details>", "ticked"),
        (f"- [x] {OPTION[:-1]}, please.", "ticked"),
        ("- [x] Don't let the AI\n  assistant read this issue.", "ticked"),
        (f"-\n  [x] {OPTION}", "ticked"),
        ("- [x] **Don't** let the AI assistant read this issue.", "ticked"),
        (f"- [x] {OPTION}<!-- -->", "ticked"),
        ("- [x] Don’t let the AI assistant read this issue.", "ticked"),
        (f"```\n- [x] {OPTION}\n```", "price"),
        (f"<!--\n- [x] {OPTION}\n-->", "price"),
        # The words of the box below its item, which the page shows outside it.
        ("- [x] Don't let the AI\n```\nassistant read this issue.\n```", "price"),
        ("- [x] Don't let the AI\n> assistant read this issue.", "price"),
        ("- [x] Don't let the AI\n***\nassistant read this issue.", "price"),
        (f"| a |\n|---|\n| - [x] {OPTION} |", "no box"),
        (f"- [ ] {OPTION}", "unticked"),
        # Another box, which the page shows ticked: not the one of the opt-out.
        ("- [x] Do let the AI assistant read this issue.", "another box"),
    ],
)
def test_the_box_of_the_option_keeps_the_ai_out_where_github_shows_it(
    config, box, shown
):
    config = with_starter_forms(config)
    head = next(case for case in OPT_OUT_BOXES if case["id"] == "v11")["text"]
    text = head.rpartition("\n- [x]")[0] + f"\n{box}\n\nThe end.\n"
    assert assistant.box_ticked(text, config) == (shown in ("ticked", "price"))


@pytest.mark.parametrize(
    "text",
    [
        "### Automated analysis\n\n{mark}\n  {box} Keep it out.",
        f"{{mark}}\n  {{box}} {OPTION}",
    ],
    ids=["below its field", "the words of the option"],
)
@pytest.mark.parametrize("mark", ["-", "*", "1.", "> -"])
def test_a_box_below_the_mark_of_its_item_keeps_the_ai_out(config, text, mark):
    """A list item may start with its mark alone on its row; GitHub shows the box on
    the row below as ticked (`gh api markdown`, mode gfm, 2026-12-22)."""
    config = with_starter_forms(config)
    if mark == "1.":
        text = text.replace("  {box}", "   {box}")
    if mark == "> -":
        text = text.replace("  {box}", ">   {box}")
    assert assistant.box_ticked(text.format(mark=mark, box="[x]"), config)
    assert not assistant.box_ticked(text.format(mark=mark, box="[ ]"), config)


# The box of the option, or the box "Keep it out." below a heading of its field,
# written in 74 ways in place of the field of the opt-out of the bug form, below its
# checklist, with GitHub's HTML of each (`gh api -X POST markdown`, mode gfm).
OPT_OUT_WORDS = json.loads(
    (Path(__file__).with_name("fixtures") / "opt-out-words.json").read_text("utf-8")
)


# The texts whose page shows no ticked box with the words of the option, which the
# assistant still counts as ticked: where it can't tell, the AI stays out.
WORDS_PRICE = {
    "w56": "the box alone on its row, and its words on the rows below",
    "w57": "the box alone on its row, and its words on the row below",
    "w58": "a picture in place of a word of the box",
    "w59": "a word of the box split over two rows",
}


# The elements that end a run of words on the page: the rows of the page.
PAGE_BLOCKS = frozenset(
    [
        "blockquote",
        "details",
        "div",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "li",
        "ol",
        "p",
        "pre",
        "section",
        "summary",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    ]
)


# What the page doesn't show as part of a word.
NO_LETTERS = str.maketrans({"\u00ad": "", "\u200b": "", "\u200d": "", "\u00a0": " "})


class ShownPage(html.parser.HTMLParser):
    """What a page of GitHub's HTML shows: its rows, and each list item with the
    state of its box and its words, with those of its paragraphs and of the lists
    it holds. A box is the first thing in its item; the mark of a footnote and the
    text of a picture are no words; a `<br>` is a blank."""

    def __init__(self, page):
        super().__init__()
        self.rows, self.items, self.open, self.row = [], [], [], []
        self.footnote = 0
        self.feed(page)
        self.close()
        self.end_row()

    def end_row(self):
        words = " ".join("".join(self.row).translate(NO_LETTERS).split())
        if words:
            self.rows.append(words)
        self.row = []

    def text(self, data):
        if self.footnote:
            return
        self.row.append(data)
        for item in self.open:
            item["words"].append(data)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "sup" or self.footnote:
            self.footnote += tag == "sup"
        elif tag == "input" and attributes.get("type") == "checkbox":
            box = "[x]" if "checked" in attributes else "[ ]"
            if self.open and not "".join(self.open[-1]["words"]).strip():
                self.open[-1]["box"] = box
            self.row.append(box + " ")
        elif tag == "br":
            self.text(" ")
        if tag in PAGE_BLOCKS:
            self.end_row()
            self.text(" ")
        if tag == "li":
            self.open.append({"box": None, "words": []})

    def handle_endtag(self, tag):
        if tag == "sup" and self.footnote:
            self.footnote -= 1
            return
        if tag in PAGE_BLOCKS:
            self.end_row()
            self.text(" ")
        if tag == "li" and self.open:
            item = self.open.pop()
            words = " ".join("".join(item["words"]).translate(NO_LETTERS).split())
            self.items.append((item["box"], words))

    def handle_data(self, data):
        self.text(data)


def shown_words(text):
    """The words that a reader takes from the text: its letters and digits, in any
    case, with whatever stands between them as one blank."""
    return f" {' '.join(re.findall(r'[^\W_]+', text.casefold()))} "


def shown_ticked(page, case):
    """Whether the page shows the box of the field ticked: the box of the option
    with all its words one after the other in its item, or the box "Keep it out."
    right below a row that shows the name of the field and nothing else."""
    shown = ShownPage(page)
    if case["id"].startswith("w"):
        option = shown_words(OPTION)
        return any(
            box == "[x]" and option in shown_words(words) for box, words in shown.items
        )
    row = shown.rows.index("[x] Keep it out.")
    return shown_words(shown.rows[row - 1]) == " automated analysis "


@pytest.mark.parametrize("case", OPT_OUT_WORDS, ids=lambda case: case["id"])
def test_the_box_counts_however_the_page_shows_its_words(config, case):
    config = with_starter_forms(config)
    ticked = shown_ticked(case["html"], case)
    # A price is where the page shows no ticked box of the field.
    assert not (ticked and case["id"] in WORDS_PRICE)
    kept_out = ticked or case["id"] in WORDS_PRICE
    assert assistant.box_ticked(case["text"], config) == kept_out
    github, plan = opened_with(config, case["text"])
    assert (plan.mode == "none") == kept_out


def test_the_page_of_the_box_is_read_as_a_browser_shows_it():
    shown = ShownPage(
        '<h3>A<br>b<sup><a href="#fn">1</a></sup></h3><ul><li><input type="checkbox"'
        ' checked=""> c\u00ad<em>d</em><p>e</p><ul><li>f</li></ul></li>'
        '<li>g <input type="checkbox"></li><li><input type="checkbox"> h</li></ul>'
    )
    assert shown.rows == ["A b", "[x] cd", "e", "f", "g [ ]", "[ ] h"]
    assert shown.items == [(None, "f"), ("[x]", "cd e f"), (None, "g"), ("[ ]", "h")]


def test_the_event_command_reads_the_words_of_the_box_from_the_forms(
    monkeypatch, tmp_path, root, config
):
    forms = root / assistant.FORMS
    shutil.copy(
        assistant.TEMPLATES / assistant.FORM_STARTERS["bug"], forms / "bug_report.yml"
    )
    case = next(case for case in OPT_OUT_BOXES if case["id"] == "v11")
    # On the reading rendered, the default, as GitHub's HTML of the text shows it.
    issue = make_issue(labels=("bug",), body=case["text"], body_html=case["html"])
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps(event("opened", issue)), encoding="utf-8")
    github = FakeGitHub(config, issue)
    code, outputs, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "event",
        GITHUB_EVENT_NAME="issues",
        GITHUB_EVENT_PATH=str(payload),
    )
    assert code == 0
    assert "mode=triage" not in outputs
    assert "assistant-muted" in github.labels_of(12)


# The box of the opt-out on the reading rendered reads the page of GitHub's HTML of
# its text (record_page, shown_box): each text of the three fixtures as the page shows
# it. A ticked box whose words are close to the option's keeps the AI out on the safe
# side, as on the reading cleaned.
SAFE_SIDE = dict.fromkeys(
    ["o08", "o09", "o10", "o11", "F2", "F4", "w58", "w59"],
    "a ticked box whose words are close to the option's",
)


OPT_OUT_PAGES = [
    *(("boxes", case) for case in OPT_OUT_BOXES),
    *(("words", case) for case in OPT_OUT_WORDS),
    *(("rendered", case) for case in OPT_OUT_RENDERED),
]


# A box ticked on the page, in GitHub's HTML, with the words of its item.
CHECKED = re.compile(r'<input type="checkbox"[^>]*checked[^>]*>(.*?)</li>', re.DOTALL)


def page_shows_ticked(fixture, case):
    """Whether the page of a case shows the box of the field ticked."""
    if fixture == "boxes":
        return "ticked" in case["page"].split("/")
    if fixture == "words":
        return shown_ticked(case["html"], case)
    return case["page"] == "ticked"


def rendered_box(config, case):
    """Whether the page of a case offers the box, and shows it ticked, as the reading
    rendered reads it: from one parse of GitHub's HTML of the text."""
    _, page = assistant.converted_page(case["html"], case["text"], notes=False)
    return assistant.shown_box(page, config.opt_out_field, config.opt_out_options)


@pytest.mark.parametrize(
    ("fixture", "case"),
    OPT_OUT_PAGES,
    ids=[f"{fixture}-{case['id']}" for fixture, case in OPT_OUT_PAGES],
)
def test_the_box_of_the_page_is_read_from_github_s_html(config, fixture, case):
    config = with_starter_forms(config)
    shown = page_shows_ticked(fixture, case)
    assert not (shown and case["id"] in SAFE_SIDE)
    offered, ticked = rendered_box(config, case)
    assert ticked == (shown or case["id"] in SAFE_SIDE)
    assert offered or not ticked


def test_the_rendering_keeps_out_every_ticked_box_that_the_source_kept_out(config):
    """Each page with a ticked box besides the checklist of the form that the source
    reading keeps out, the rendered one keeps out too."""
    config = with_starter_forms(config)
    counted = 0
    for _, case in OPT_OUT_PAGES:
        other = [
            words
            for words in CHECKED.findall(case["html"])
            if "I searched" not in words and "I removed" not in words
        ]
        if other and assistant.box_ticked(case["text"], config):
            counted += 1
            assert rendered_box(config, case)[1], case["id"]
    assert counted == 161


@pytest.mark.parametrize(
    ("fixture", "case"),
    OPT_OUT_PAGES,
    ids=[f"{fixture}-{case['id']}" for fixture, case in OPT_OUT_PAGES],
)
def test_on_cleaned_the_box_reads_the_source_as_before(config, fixture, case):
    """The reading cleaned reads the box from the source, whatever the rendering
    shows, and asks for no rendering."""
    config = with_starter_forms(config)
    issue = make_issue(body=case["text"], body_html=case["html"], labels=())
    github = FakeGitHub(config, issue)
    reader = assistant.TextReader(REPOSITORY, assistant.READING_CLEANED)
    plan = assistant.handle_event(
        github, "issues", event("opened", issue), config, reader=reader
    )
    kept_out = assistant.box_ticked(case["text"], config)
    assert (plan.mode == "none") == kept_out
    assert ("assistant-muted" in github.labels_of(12)) == kept_out
    assert not github.rendering.requests


BOX_HTML = (
    '<input type="checkbox" id="" disabled="" class="task-list-item-checkbox" '
    'aria-label="Completed task" checked="">'
)


EMPTY_BOX_HTML = BOX_HTML.replace(' checked=""', "")


def page_record(html):
    """The boxes and blocks of the page of the HTML, each with the pieces of its
    words as the box compares them."""
    return [
        (block.kind, block.tag, block.ticked, assistant.pieces(block.words)[1:-1])
        for block in assistant.record_page(assistant.tree_of(html))
    ]


def test_the_converter_records_the_boxes_and_blocks_of_the_page():
    footnote = (
        '<sup><a href="#user-content-fn-1" id="user-content-fnref-1" '
        'data-footnote-ref="" aria-describedby="footnote-label">1</a></sup>'
    )
    html = (
        "<h3>Automated<br>analysis</h3>"
        f'<p>Do{footnote}n\'t <img src="https://example.com/a.png" alt="AI"> '
        '<math-renderer class="js-inline-math">$\\text{as}$</math-renderer>sis'
        "\u200btant re\u200dad th\u00adis</p>"
        f'<ul class="contains-task-list"><li class="task-list-item">{BOX_HTML} One '
        '<a href="https://example.com/x">link</a><ul><li>nested words</li>'
        f'<li class="task-list-item">{EMPTY_BOX_HTML} own box</li></ul></li></ul>'
        f"<ul><li>{BOX_HTML} plain item</li></ul>"
        f"<table><tbody><tr><td>cell<ul><li>{BOX_HTML} in a cell</li></ul></td></tr>"
        "</tbody></table>"
    )
    assert page_record(html) == [
        ("block", "h3", None, "automated\0analysis"),
        ("block", "p", None, "don\0t\0ai\0text\0as\0sistant\0read\0this"),
        ("box", "li", True, "one\0link\0nested\0words"),
        ("box", "li", False, "own\0box"),
        ("box", "li", True, "plain\0item"),
        ("block", "td", None, "cell"),
        ("box", "li", True, "in\0a\0cell"),
    ]
    # The record goes on past the cut of the Markdown.
    late = f"<p>{'x ' * assistant.LONGEST}</p><ul><li>{BOX_HTML} late</li></ul>"
    assert page_record(late)[-1] == ("box", "li", True, "late")
    # A box inside an element that the converter doesn't enter counts as unread.
    for html in [
        f"<foo><ul><li>{BOX_HTML} unknown</li></ul></foo>",
        "<div>" * 130 + f"<ul><li>{BOX_HTML} deep</li></ul>" + "</div>" * 130,
        f'<math-renderer class="js-inline-math"><b>{BOX_HTML}</b></math-renderer>',
    ]:
        page = assistant.record_page(assistant.tree_of(html))
        assert page[-1] == ("box", "input", True, "", True)
        assert [block.kind for block in page] == ["block", "box"]
        assert assistant.shown_box(page, "Automated analysis", ()) == (True, True)
    # A box that is no first content of its item is no box.
    assert page_record(
        f"<ul><li>text {BOX_HTML}</li><li><p>x</p>{BOX_HTML}</li></ul>"
    ) == [("block", "p", None, "x")]


def element(tag, *children, **attributes):
    """An ended element of GitHub's HTML with its children, as the converter's tree
    holds it; `class_` stands for the attribute `class`."""
    if "class_" in attributes:
        attributes["class"] = attributes.pop("class_")
    found = assistant.HtmlElement(tag, attributes, ended=True)
    found.children.extend(children)
    return found


@pytest.mark.parametrize(
    ("shown", "hidden"),
    [
        # A back link of a footnote, by its attribute or by its class alone.
        (element("a"), element("a", **{"data-footnote-backref": ""})),
        (element("a", class_="x"), element("a", class_="x data-footnote-backref")),
        # What only a screen reader reads.
        (element("span", class_="only"), element("span", class_="sr-only")),
        # A chip of a color is a `span` of exactly these classes.
        (
            element("div", class_=" ".join(assistant.converter.CHIP)),
            element("span", class_=" ".join(assistant.converter.CHIP)),
        ),
        (
            element("span", class_=" ".join(assistant.converter.CHIP) + " x"),
            element("span", class_=" ".join(sorted(assistant.converter.CHIP))),
        ),
        # The title of an alert.
        (
            element("p", class_="markdown-alert"),
            element("p", class_="markdown-alert-title"),
        ),
        # The mark of a footnote is a `sup` with GitHub's link to it.
        (element("b", element("a", **{"data-footnote-ref": ""})), None),
        (element("sup", element("a"), "1"), None),
        (None, element("sup", "x", element("a", **{"data-footnote-ref": ""}))),
    ],
)
def test_the_page_shows_no_words_of_footnote_marks_back_links_chips_and_titles(
    shown, hidden
):
    """Each part that GitHub writes besides the words of the text gives none, each
    told by itself; an element like it gives its words."""
    if shown is not None:
        assert not assistant.page.no_words(shown)
        assert not assistant.page.footnote_mark(shown)
    if hidden is not None:
        assert assistant.page.no_words(hidden)


def test_the_box_of_a_list_item_is_its_first_content_or_that_of_its_paragraph():
    box = assistant.tree_of(BOX_HTML).children[0]
    first_box = assistant.page.first_box
    assert first_box(element("li", " ", box)) is box
    assert first_box(element("li", element("p", " ", box))) is box
    # Not that of a paragraph in a paragraph, nor of another element.
    assert first_box(element("li", element("p", element("p", box)))) is None
    assert first_box(element("li", element("span", box))) is None


def test_the_converter_enters_known_elements_up_to_its_depth():
    not_entered = assistant.page.not_entered
    deepest = assistant.converter.DEEPEST
    assert not not_entered(element("div"), deepest)
    assert not_entered(element("div"), deepest + 1)


def test_the_words_of_an_element_that_the_converter_doesn_t_enter_keep_their_gaps():
    """An inline element joins its words with those around it, a block stands apart,
    and a part that shows no words leaves out only itself."""
    shown_words = assistant.page.shown_words
    assert shown_words(element("b", "x")) == ["", "x", ""]
    assert shown_words(element("div", "x")) == [" ", "x", " "]
    assert shown_words(
        element("div", element("span", "!", class_="sr-only"), "after")
    ) == [" ", "after", " "]


@pytest.mark.parametrize(
    ("html", "record"),
    [
        # An inline element joins its words with those around it.
        ("<p>a<b>x</b>y</p>", [("block", "p", None, "axy")]),
        # An input of another type is no box: the converter doesn't know it.
        ('<input type="radio">', [("block", "input", None, "")]),
        # A text after a block is none of its words.
        ("<p>a</p>b", [("block", "p", None, "a")]),
        # A list in a paragraph has words of its own, and those after it are the
        # paragraph's again.
        ("<p>a<ul><li>x</li></ul>b</p>", [("block", "p", None, "a\0b")]),
        # A block in a nested box stands apart in the words of that box.
        (
            f"<ul><li>{BOX_HTML} one<ul><li>{BOX_HTML} two<div>x</div>y</li></ul>"
            "</li></ul>",
            [("box", "li", True, "one"), ("box", "li", True, "two\0x\0y")],
        ),
        # A paragraph after a nested box is still inside the box around it.
        (
            f"<ul><li>{BOX_HTML} one<ul><li>{BOX_HTML} two</li></ul><p>after</p>"
            "</li></ul>",
            [("box", "li", True, "one\0after"), ("box", "li", True, "two")],
        ),
    ],
)
def test_the_record_of_the_page_gives_each_word_to_its_box_or_block(html, record):
    assert page_record(html) == record


def test_the_words_inside_an_element_that_the_converter_doesn_t_enter_count():
    """GitHub shows the words of an element that the converter doesn't know: they
    still tick the box of the option and name the field, as the source does."""
    unknown = '<span itemprop="x">'
    shown = (
        '<foo><h3>Automated <img alt="analysis" src="a.png"></h3>'
        '<rp>hidden</rp><span class="sr-only">!</span></foo>'
    )
    yes = f'<ul class="contains-task-list"><li class="task-list-item">{BOX_HTML} Yes'
    for rendering in [
        f'<ul class="contains-task-list"><li class="task-list-item">{BOX_HTML} '
        f"{unknown}Don't let the AI <em>assistant</em> read this issue.</span></li></ul>",
        f"<h3>{unknown}Automated analysis</span></h3>{yes}</li></ul>",
        f"{shown}{yes}</li></ul>",
    ]:
        page = assistant.record_page(assistant.tree_of(rendering))
        offered = assistant.shown_box(page, "Automated analysis", (OPTION,))
        assert offered == (True, True), rendering
    assert page_record(shown) == [("block", "foo", None, "automated\0analysis")]


def test_a_box_is_told_by_its_type_and_checked_alone():
    """Other attributes of the input of a box, such as a new label of GitHub, make no
    box unread: a ticked box outside the field doesn't tick the opt-out."""
    for drift in [
        BOX_HTML.replace("Completed task", "Task done"),
        BOX_HTML.replace("<input ", '<input data-x="1" '),
    ]:
        html = (
            f'<ul class="contains-task-list"><li class="task-list-item">{drift} I '
            "searched the issues</li></ul><h3>Automated analysis</h3>"
            '<ul class="contains-task-list"><li class="task-list-item">'
            f"{EMPTY_BOX_HTML} {OPTION}</li></ul>"
        )
        page = assistant.record_page(assistant.tree_of(html))
        offered = assistant.shown_box(page, "Automated analysis", (OPTION,))
        assert offered == (True, False)
        assert page_record(html)[0] == ("box", "li", True, "i\0searched\0the\0issues")


def test_the_words_of_the_box_hold_the_letters_of_an_option_over_whole_pieces():
    def holds(text, words):
        return assistant.phrase(words).search(assistant.pieces(text)) is not None

    for text in [
        "Don't let the AI assistant read this issue.",
        "DON'T let the A.I. assis tant réad this issue",
        "Do\u0301n't let the \u00c4I assistant read this issue.",
    ]:
        assert holds(text, OPTION), text
    assert not holds("Don't let the AI assistant read this issues.", OPTION)
    assert not holds("nonautomated analysis", "Automated analysis")
    assert assistant.phrase("!?") is None
    # A field whose name has no letter is named only by a heading of the third level.
    for tag, named in [("h3", True), ("h2", False)]:
        page = assistant.record_page(
            assistant.tree_of(f"<{tag}>?!  ?</{tag}><ul><li>{BOX_HTML} x</li></ul>")
        )
        assert assistant.shown_box(page, "?! ?", ()) == (named, named)


def test_a_ticked_box_is_a_list_item_with_an_x_in_brackets():
    for row in [
        "- [x]",
        "* [X] a",
        "+ [x]",
        "1. [x]",
        "1) [x]",
        "> - [x]",
        ">- [x]",
        " > 1. - [x]",
        "-\t[x]",
        "123456789. [x]",
    ]:
        assert assistant.ticked_row(row), row
    # The box on the row below the mark of its item alone.
    assert assistant.ticked_row("  [x] a", marked=True)
    assert assistant.ticked_row("> [X]", marked=True)
    assert not assistant.ticked_row("  [ ] a", marked=True)
    for row in [
        "[x] a",
        "-[x]",
        "- [ ]",
        "- [ x]",
        "See [x]",
        "1234567890. [x]",
        "a - [x]",
        "-\u00a0[x]",
        "",
    ]:
        assert not assistant.ticked_row(row), row


def test_the_field_of_the_box_is_read_however_its_heading_is_written():
    for heading in [
        "### Automated analysis",
        "### Automated analysis ###",
        "   ### Automated analysis",
        "> ### Automated analysis",
        "#### Automated analysis",
        "### *Automated analysis*",
        "<h3>Automated analysis</h3>",
        "Automated analysis\n---",
        "### Automated  analysis",
        "**Automated analysis**",
        "Automated\nanalysis\n---",
        "**Automated\nanalysis**",
        "### automated ANALYSIS",
    ]:
        text = f"{BUG_BODY}\n{heading}\n\n- \\[x] No AI\n"
        named, ticked, _ = assistant.opt_out_of(text, "Automated analysis")
        assert named and ticked, heading
    # A heading of the form that names another field ends the field of the box, also
    # right below the heading of the box.
    for text in [
        "### Automated analysis\n\n- [ ] No AI\n\n### Checklist\n\n- [X] Searched\n",
        "### Automated analysis\n### Checklist\n- [X] Searched\n",
    ]:
        assert assistant.opt_out_of(text, "Automated analysis")[:2] == (True, False)
    # A row that is a heading only without its backslash is text on the page, and
    # ends no field.
    for row in ["\\### Note", "#\\## Note", "###\\ Note"]:
        text = f"### Automated analysis\n\n{row}\n\n- [x] No AI\n"
        assert assistant.opt_out_of(text, "Automated analysis")[:2] == (True, True), row
    # A box whose words name the field is no heading of it.
    assert assistant.opt_out_of(
        "- [X] Automated analysis\n- [x] Other\n", "Automated analysis"
    )[:2] == (False, False)
    # Nor is a box that is not ticked: the item below it is no answer of the field.
    for box in ["[ ]", "[x]"]:
        text = (
            f"### Checklist\n\n- {box} I know the automated analysis may read this.\n"
            "- [x] I searched the existing issues.\n\n### Automated analysis\n\n"
            "- [ ] Don't let the AI assistant read this issue.\n"
        )
        assert assistant.opt_out_of(text, "Automated analysis")[:2] == (True, False)
    # A name without a word names the field only as GitHub writes its heading.
    assert assistant.opt_out_of("- [X] x\n", "")[:2] == (False, False)
    assert assistant.opt_out_of("### 🤖\n\n- [x] No AI\n", "🤖")[:2] == (True, True)
    assert assistant.opt_out_of("🤖\n\n- [x] No AI\n", "🤖")[:2] == (False, False)


@pytest.mark.parametrize(
    "heading",
    [
        "### Automated analysis ###",
        "**Automated analysis**",
        "Automated\nanalysis\n---",
    ],
)
def test_a_click_on_a_box_under_another_heading_answers_no_question(config, heading):
    box = f"{BUG_BODY}\n{heading}\n\n- [{{}}] No AI\n"
    waiting = ("bug", "needs-info", "stale")
    github, plan = edited_box(config, box.format(" "), box.format("x"), labels=waiting)
    assert (plan.mode, plan.notes) == ("none", [TICKED_NOTE])
    assert github.labels_of(12) == {*waiting, "assistant-muted"}
    github, plan = edited_box(config, box.format("x"), box.format(" "), labels=waiting)
    assert plan.notes == ["Unticking the box alone starts nothing."]


def test_a_reporter_s_edit_to_a_box_with_a_backslash_mutes_as_a_click(config):
    box = BUG_BODY + "\n### Automated analysis\n\n- {} Don't let the AI read it.\n"
    waiting = ("bug", "needs-info", "stale")
    github, plan = edited_box(
        config, box.format("[ ]"), box.format("\\[x]"), labels=waiting
    )
    assert (plan.mode, plan.notes) == ("none", [TICKED_NOTE])
    assert github.labels_of(12) == {*waiting, "assistant-muted"}


def test_the_reporter_s_again_ends_the_mute_of_a_box_with_another_heading(config):
    body = BUG_BODY + "\n### Automated analysis ###\n\n- \\[x] No AI\n"
    github = FakeGitHub(
        config, make_issue(labels=("bug", "needs-triage", "assistant-muted"), body=body)
    )
    plan, reactions = command_event(
        config, github, "/assistant again", "reporter", "NONE"
    )
    assert (plan.mode, reactions) == ("triage", ["eyes"])
    assert "assistant-muted" not in github.labels_of(12)


def muted_by_the_box(config, *comments, **options):
    """#12 with the ticked box of its form, muted, and no analysis yet."""
    labels = options.pop("labels", ("bug", "needs-triage", "assistant-muted"))
    github = FakeGitHub(config, make_issue(labels=labels, body=BOX_TICKED))
    github.comment_store[12] = list(comments)
    return github


def test_the_reporter_s_again_lets_the_ai_in_after_the_box(config):
    github = muted_by_the_box(config)
    plan, reactions = command_event(
        config, github, "/assistant again", "reporter", "NONE"
    )
    assert (plan.mode, plan.notes, reactions) == (
        "triage",
        ["New analysis on request."],
        ["eyes"],
    )
    assert "assistant-muted" not in github.labels_of(12)
    # The issue is one that the AI reads again, with the box still ticked.
    assert not assistant.opted_out(github.issue(12), config)
    # A comment of the assistant keeps the record: the run counts, and it says so.
    note = github.comment_store[12][-1]
    assert assistant.kind_of(note) == "let-in"
    assert assistant.runs_of(note) and "@reporter" in note["body"]


def test_a_german_reporter_reads_in_german_that_the_ai_comes_in(config):
    github = muted_by_the_box(config)
    github.store[12]["body"] = BOX_TICKED.replace(
        "The live card stays empty after a throw.", GERMAN_REPORT
    )
    command_event(config, github, "/assistant again", "reporter", "NONE")
    assert (
        "Danke, @reporter: Die KI darf dieses Issue jetzt lesen" in github.posted(12)[0]
    )


def test_the_reporter_s_again_after_the_box_is_refused_a_second_time(config):
    # Also when the first one posted no analysis: untick, tick, again gives no run.
    github = muted_by_the_box(config)
    command_event(config, github, "/assistant again", "reporter", "NONE")
    github.add_labels(12, ["assistant-muted"])
    plan, reactions = command_event(
        config, github, "/assistant again", "reporter", "NONE", comment_id=6
    )
    assert (plan.mode, reactions) == ("none", ["confused"])
    assert plan.notes == ["The reporter of #12 asked for a new analysis once already."]
    assert "assistant-muted" in github.labels_of(12)
    assert [assistant.kind_of(item) for item in github.comment_store[12]].count(
        "let-in"
    ) == 1


def test_the_reporter_s_again_after_the_box_is_refused_after_the_analysis_it_got(
    config,
):
    github = muted_by_the_box(config)
    command_event(config, github, "/assistant again", "reporter", "NONE")
    github.comment_store[12].append(analysis(1, days_ago=0))
    plan, reactions = command_event(
        config, github, "/assistant again", "reporter", "NONE", comment_id=6
    )
    assert (plan.mode, reactions) == ("none", ["confused"])
    assert plan.notes == ["The reporter of #12 asked for a new analysis once already."]


def test_the_reporter_s_agains_after_the_box_count_against_the_limit_of_the_day(config):
    # Issues older than a day, whose opening no longer counts: each request does.
    limits = dataclasses.replace(config, max_per_day=2, max_per_author_per_day=1)
    labels = ("bug", "needs-triage", "assistant-muted")
    numbers = (12, 13, 14)
    github = FakeGitHub(
        limits,
        *(make_issue(n, labels=labels, body=BOX_TICKED, days_ago=3) for n in numbers),
    )
    modes = []
    for number in numbers:
        comment = make_comment(number * 10, "reporter", "/assistant again", 0, "NONE")
        github.comment_store[number] = [comment]
        payload = event("created", github.issue(number), "reporter", comment)
        modes.append(
            assistant.handle_event(github, "issue_comment", payload, limits).mode
        )
    assert modes == ["triage", "triage", "none"]
    assert "assistant-muted" in github.labels_of(14)
    assert len(github.comment_store[14]) == 1


def test_the_reporter_s_again_after_the_box_counts_as_once_after_an_analysis(config):
    # A box ticked after the first analysis: the one request that the reporter has.
    github = muted_by_the_box(config, analysis(1, days_ago=1))
    plan, _ = command_event(config, github, "/assistant again", "reporter", "NONE")
    assert (plan.mode, plan.marks) == ("triage", {"again": "1"})
    assert "assistant-muted" not in github.labels_of(12)
    github.add_labels(12, ["assistant-muted"])
    plan, reactions = command_event(
        config, github, "/assistant again", "reporter", "NONE", comment_id=6
    )
    assert (plan.mode, reactions) == ("none", ["confused"])
    assert plan.notes == ["The reporter of #12 asked for a new analysis once already."]
    assert "assistant-muted" in github.labels_of(12)


def test_the_reporter_s_again_after_the_box_counts_the_newer_issues_of_the_day(
    config,
):
    """As a request, it counts every issue of the day, also those opened after
    the reporter's."""
    github = muted_by_the_box(dataclasses.replace(config, max_per_day=3))
    for number in (13, 14, 15):
        github.store[number] = make_issue(
            number, author=f"stranger{number}", days_ago=0.1
        )
    plan, reactions = command_event(
        dataclasses.replace(config, max_per_day=3),
        github,
        "/assistant again",
        "reporter",
        "NONE",
    )
    assert (plan.mode, reactions) == ("none", ["confused"])
    assert plan.notes == [
        "Daily limit of AI runs reached (max_per_day = 3); the maintainer takes over."
    ]


def test_the_reporter_s_again_after_the_box_waits_for_the_limits(config):
    limited_config = dataclasses.replace(config, max_per_day=0)
    github = muted_by_the_box(limited_config)
    plan, reactions = command_event(
        limited_config, github, "/assistant again", "reporter", "NONE"
    )
    assert (plan.mode, reactions) == ("none", ["confused"])
    # It stays muted, for the request of a later day.
    assert "assistant-muted" in github.labels_of(12)


def test_the_reporter_s_again_after_the_box_needs_the_triage_still_open(config):
    github = muted_by_the_box(config, labels=("bug", "assistant-muted"))
    plan, reactions = command_event(
        config, github, "/assistant again", "reporter", "NONE"
    )
    assert (plan.mode, reactions) == ("none", ["confused"])
    assert "assistant-muted" in github.labels_of(12)


def test_the_box_ends_no_mute_of_a_maintainer(config):
    # With the command, and the box added to the text afterwards.
    muted = make_comment(5, "maintainer", "/assistant mute", 1, "OWNER")
    github = muted_by_the_box(config, muted)
    plan, reactions = command_event(
        config, github, "/assistant again", "reporter", "NONE", comment_id=6
    )
    assert (plan.mode, reactions) == ("none", ["confused"])
    assert plan.notes == ["#12 has no analysis that the reporter could ask again."]
    assert "assistant-muted" in github.labels_of(12)
    # With an analysis, the mute stops the request as on any muted issue.
    github = muted_by_the_box(config, analysis(1, days_ago=2), muted)
    plan, _ = command_event(
        config, github, "/assistant again", "reporter", "NONE", comment_id=6
    )
    assert (plan.mode, plan.notes) == ("none", [MUTED_NOTE])
    assert "assistant-muted" in github.labels_of(12)
    # By hand: the label that a person added, and no command.
    github = muted_by_the_box(config)
    person = {"login": "maintainer", "type": "User"}
    github.event_store[12] = [
        {
            "event": "labeled",
            "label": {"name": "assistant-muted"},
            "actor": person,
            "created_at": at(1),
        }
    ]
    plan, _ = command_event(config, github, "/assistant again", "reporter", "NONE")
    assert plan.mode == "none"
    assert "assistant-muted" in github.labels_of(12)


def test_labels_of_a_bot_and_others_of_a_person_keep_the_box_the_reporter_s(config):
    github = muted_by_the_box(config)
    person = {"login": "maintainer", "type": "User"}
    github.event_store[12] = [
        {
            "event": "labeled",
            "label": {"name": "assistant-muted"},
            "actor": BOT_USER,
            "created_at": at(1),
        },
        {
            "event": "labeled",
            "label": {"name": "bug"},
            "actor": person,
            "created_at": at(1),
        },
        {"event": "renamed", "actor": person, "created_at": at(1)},
    ]
    plan, _ = command_event(config, github, "/assistant again", "reporter", "NONE")
    assert plan.mode == "triage"


def test_a_form_without_the_field_gives_the_reporter_no_way_past_a_mute(config):
    github = FakeGitHub(
        config, make_issue(labels=("bug", "needs-triage", "assistant-muted"))
    )
    plan, _ = command_event(config, github, "/assistant again", "reporter", "NONE")
    assert plan.notes == ["#12 has no analysis that the reporter could ask again."]
    assert "assistant-muted" in github.labels_of(12)


@pytest.mark.usefixtures("root")
def test_the_text_of_an_opted_out_issue_reaches_no_other_analysis(config):
    muted = ("bug", "assistant-muted")
    github = FakeGitHub(
        config,
        make_issue(12),
        # Out: the box is ticked and the issue muted.
        make_issue(20, labels=muted, body=BOX_TICKED),
        # In: a maintainer's mute says nothing of the reporter's wish.
        make_issue(21, labels=muted),
        # In: the reporter's /assistant again, or an /assistant unmute, took the label.
        make_issue(22, labels=("bug",), body=BOX_TICKED),
    )
    others = assistant.related_issues(github, github.issue(12), "triage", config)
    assert [item["number"] for item in others] == [22, 21]
    assistant.write_context(github, 12, "triage", config)
    folder = config.root / ".issue-assistant"
    assert not (folder / "issues" / "20.md").exists()
    assert (folder / "issues" / "21.md").exists()


@pytest.mark.usefixtures("root")
def test_the_text_of_an_opted_out_issue_of_a_related_repository_stays_out(config):
    config = related(config, SERVER)
    new = make_issue(title="Live card stays empty", body="TypeError: x is undefined")
    found = make_issue(
        31, title="Empty card", labels=("assistant-muted",), body=BOX_TICKED
    )
    github = with_server(config, found)
    github.store[12] = new
    query = "is:issue (typeerror OR live OR card OR stays OR empty)"
    github.sibling_store[SERVER].search_store[f"repo:{SERVER} {query}"] = [found]
    assistant.write_context(github, 12, "triage", config)
    lines = config.root / ".issue-assistant" / "related-issues.jsonl"
    assert lines.read_text("utf-8") == ""
    # The search does find it: once the reporter lets the AI in, it is there.
    found["labels"] = []
    assistant.write_context(github, 12, "triage", config)
    assert [line["number"] for line in read_lines(lines)] == [31]
