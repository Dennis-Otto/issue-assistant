"""The switch `reading` and the readers on both of its values (#521, #585).

On `cleaned`, the way back, nothing is asked for and every reader gives the bytes it
gave before; the golden files of tests/golden/context hold them. On `rendered`, the
default since #585, each reader takes the converter's Markdown of GitHub's rendering of a text, and leaves
out a text without one, for each of the seven reasons, with a note in its place
(#585). FakeGitHub answers the requests of renderings from its stores through
GitHubOfRenderings; tests/test_renderings.py tests the requests themselves.
"""

import dataclasses
import json
from collections import Counter
from pathlib import Path

import pytest
import yaml

import issue_assistant as assistant
from support import (
    REPOSITORY,
    SHAPES,
    FakeGitHub,
    at,
    done,
    files_of,
    make_comment,
    make_discussion,
    make_issue,
    run_main,
)

CLEANED = assistant.READING_CLEANED
RENDERED = assistant.READING_RENDERED
UUID = "0123abcd-0123-4567-89ab-0123456789ab"
UPLOADED = f"https://github.com/user-attachments/assets/{UUID}"
SIGNED = f"https://private-user-images.githubusercontent.com/1/2-{UUID}.png?jwt=a.b.c"
LOG = "https://github.com/user-attachments/files/101/home-assistant.log"
OTHER_LOG = "https://github.com/user-attachments/files/102/other.log"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
PICTURE = (
    f'<p dir="auto"><a target="_blank" rel="noopener noreferrer" href="{SIGNED}">'
    f'<img src="{SIGNED}" alt="shot" style="max-width: 100%;"></a></p>'
)


def reader_of(html, repository=REPOSITORY):
    """A reader on `rendered` that holds the renderings of `html`, by their keys."""
    renderings = assistant.Renderings(html=dict(html))
    return assistant.TextReader(repository, RENDERED, renderings=renderings)


def issue_key(number, repository=REPOSITORY):
    return (repository, assistant.ISSUE, number, "")


def comment_key(number, comment):
    return (REPOSITORY, assistant.COMMENT, number, str(comment))


# The switch


@pytest.mark.parametrize(
    ("given", "setting", "taken"),
    [
        # Without the input and the setting, the default, rendered since #585.
        (None, "", RENDERED),
        ("", "", RENDERED),
        (CLEANED, "", CLEANED),
        (RENDERED, "", RENDERED),
        # [context] reading where the input names none, and the input before it.
        (None, RENDERED, RENDERED),
        ("", RENDERED, RENDERED),
        ("", CLEANED, CLEANED),
        (CLEANED, RENDERED, CLEANED),
        (RENDERED, CLEANED, RENDERED),
    ],
)
def test_the_input_comes_first_then_the_setting_then_the_default(
    monkeypatch, capsys, given, setting, taken
):
    if given is None:
        monkeypatch.delenv("READING", raising=False)
    else:
        monkeypatch.setenv("READING", given)
    assert assistant.reading_of("triage", setting) == taken
    assert capsys.readouterr().out == ""


def set_reading(root, value):
    """[context] reading = value in config.toml of `root`, whose sample has no
    section [context]."""
    settings = root / assistant.SETTINGS / "config.toml"
    text = settings.read_text("utf-8")
    assert "[context]" not in text
    settings.write_text(f'{text}\n[context]\nreading = "{value}"\n', "utf-8")


@pytest.mark.parametrize(
    ("given", "setting", "taken"),
    [
        # "" is the input of the action by default.
        ("", None, RENDERED),
        ("", CLEANED, CLEANED),
        (CLEANED, None, CLEANED),
        (CLEANED, RENDERED, CLEANED),
        ("", RENDERED, RENDERED),
        (RENDERED, None, RENDERED),
        (RENDERED, CLEANED, RENDERED),
    ],
)
def test_the_setting_chooses_the_reading_where_the_input_names_none(
    monkeypatch, tmp_path, root, config, given, setting, taken
):
    """context reads config.toml of its checkout: cleaned, from the input or from
    the setting, asks for no rendering and writes, byte for byte, what the input
    cleaned writes without the setting; the default reads the renderings."""
    folder = root / assistant.CONTEXT
    github = world(config)
    code, _, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "context",
        ISSUE="12",
        MODE="triage",
        READING=CLEANED,
    )
    assert code == 0
    before, files = github.calls, files_of(folder)
    if setting:
        set_reading(root, setting)
    github = world(config)
    code, _, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "context",
        ISSUE="12",
        MODE="triage",
        READING=given,
    )
    assert code == 0
    if taken == CLEANED:
        assert github.calls == before and files_of(folder) == files
    else:
        assert first_step(github) == before
        assert len(github.calls) > len(before)
        assert "Old _one_" in files_of(folder)


def test_check_refuses_any_other_reading(monkeypatch, tmp_path, root, capsys):
    set_reading(root, "raw")
    problem = (
        f"{assistant.SETTINGS / 'config.toml'}: [context] reading must be cleaned, "
        "rendered or empty"
    )
    with pytest.raises(assistant.SettingsError) as refused:
        assistant.load_config(root, REPOSITORY)
    assert refused.value.problems == [problem]
    code, _, _ = run_main(monkeypatch, tmp_path, root, None, "check")
    assert code == 1
    assert f"::error::{problem}\n" in capsys.readouterr().out
    # The form of the key takes the readings of the switch, and empty for the
    # default.
    key = assistant.CONFIG_KEYS["context"]["reading"]
    assert [value for value in (*assistant.READINGS, "") if key.fits(value)] == [
        *assistant.READINGS,
        "",
    ]
    assert not [value for value in ("Rendered", " cleaned", "html") if key.fits(value)]


@pytest.mark.parametrize("given", ["Rendered", "html", " cleaned"])
def test_any_other_value_of_the_switch_stops_the_step(
    monkeypatch, tmp_path, root, config, capsys, given
):
    code, _, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        FakeGitHub(config, make_issue()),
        "context",
        ISSUE="12",
        MODE="triage",
        READING=given,
    )
    assert code == 1
    assert (
        f"::error::The input reading takes rendered or cleaned, not {given!r}."
        in capsys.readouterr().out
    )


def test_a_command_that_reads_no_text_leaves_the_switch_alone(
    monkeypatch, tmp_path, root, config, capsys
):
    # The event job and the sweep read texts for what the assistant decides by
    # itself, so they take the switch as well.
    assert {"event", "sweep"} <= set(assistant.READING_COMMANDS)
    code, _, summary = run_main(
        monkeypatch, tmp_path, root, FakeGitHub(config), "sync-labels", READING="html"
    )
    assert code == 0 and "### Labels" in summary
    assert "reading" not in capsys.readouterr().out


def test_a_discussion_mode_reads_cleaned(monkeypatch, config, root, capsys):
    monkeypatch.setenv("READING", RENDERED)
    assert assistant.reading_of("discussion-answer") == CLEANED
    assert capsys.readouterr().out == (
        "::notice::discussion-answer reads its texts cleaned: the reading rendered "
        "isn't built for the discussions yet.\n"
    )
    github = FakeGitHub(config, make_issue(7))
    github.discussion_store.append(make_discussion(12))
    # Also when write_context is given rendered, a discussion asks for none.
    assistant.write_context(github, 12, "discussion-answer", config, reading=RENDERED)
    assert not [call for call in github.calls if call[0] == "RENDERINGS"]
    # So does [context] reading = "rendered", where the input names none.
    monkeypatch.setenv("READING", "")
    assert assistant.reading_of("discussion-answer", RENDERED) == CLEANED
    assert capsys.readouterr().out.startswith("::notice::discussion-answer reads")
    # The input cleaned, which the discussion workflow passes, shows no notice.
    monkeypatch.setenv("READING", CLEANED)
    assert assistant.reading_of("discussion-answer", RENDERED) == CLEANED
    assert capsys.readouterr().out == ""


def test_the_context_of_a_discussion_reads_cleaned_with_the_input_rendered(
    monkeypatch, tmp_path, root, config, capsys
):
    github = FakeGitHub(config, make_issue(7))
    github.discussion_store.append(make_discussion(12))
    code, _, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "context",
        ISSUE="12",
        MODE="discussion-answer",
        READING=RENDERED,
    )
    assert code == 0
    assert "::notice::discussion-answer reads its texts cleaned" in (
        capsys.readouterr().out
    )
    assert not [call for call in github.calls if call[0] == "RENDERINGS"]


def test_the_discussion_assistant_passes_cleaned_to_each_step_that_reads():
    """Its runs show no notice of reading_of, whatever [context] reading says."""
    path = assistant.TOOL / ".github/workflows/reusable-discussion-assistant.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    reading = [
        step
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if (step.get("with") or {}).get("command") in assistant.READING_COMMANDS
    ]
    # The event step as well, which reads for what the assistant decides by itself.
    assert {step["with"]["command"] for step in reading} >= {"context", "event"}
    for step in reading:
        assert step["with"]["reading"] == CLEANED, step["name"]


def test_the_action_hands_the_switch_to_the_command_line():
    action = yaml.safe_load((assistant.TOOL / "action.yml").read_text(encoding="utf-8"))
    given = action["inputs"]["reading"]
    assert given["description"].startswith(
        "How attachments, context, evaluate, event and sweep read the texts, for the "
        "AI and for what the assistant decides by itself"
    )
    assert "xperimental" not in given["description"]
    assert (
        "cleaned by a model of what GitHub shows that can keep text which the page "
        "doesn't show" in given["description"]
    )
    # Empty by default: [context] reading, and rendered without it (#585).
    assert given["default"] == "" and not given["required"]
    assert (
        "empty for [context] reading of config.toml, and rendered without it"
        in given["description"]
    )
    (run,) = (step for step in action["runs"]["steps"] if step.get("id") == "run")
    assert run["env"][assistant.READING_VARIABLE] == "${{ inputs.reading }}"


@pytest.mark.parametrize(
    ("workflow", "command"),
    [
        ("reusable-issue-assistant.yml", "event"),
        ("reusable-issue-lifecycle.yml", "sweep"),
    ],
)
def test_the_event_job_and_the_sweep_take_the_input_reading(workflow, command):
    """What the assistant decides by itself reads as the jobs of the AI do: each
    workflow hands its input reading to the step of the command."""
    path = assistant.TOOL / ".github/workflows" / workflow
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    given = loaded[True]["workflow_call"]["inputs"]["reading"]
    assert (
        given["default"] == ""
        and "what the assistant decides by itself" in (given["description"])
    )
    (step,) = (
        step
        for job in loaded["jobs"].values()
        for step in job.get("steps", [])
        if (step.get("with") or {}).get("command") == command
    )
    assert step["with"]["reading"] == "${{ inputs.reading }}"


def test_the_command_line_hands_the_switch_to_each_command(
    monkeypatch, tmp_path, root, config
):
    """context and attachments ask for renderings on rendered, also without the
    switch, and for none on cleaned."""
    for reading, asked in ((CLEANED, 0), ("", 1), (RENDERED, 1)):
        for name, extra in (("context", {"MODE": "triage"}), ("attachments", {})):
            github = FakeGitHub(config, make_issue(body="Text"))
            # "" is the input of the action by default.
            env = {"ISSUE": "12", "READING": reading, **extra}
            code, _, _ = run_main(monkeypatch, tmp_path, root, github, name, **env)
            assert code == 0
            calls = [call for call in github.calls if call[0] == "RENDERINGS"]
            assert len(calls) == asked, (reading, name)


# A context on both settings


def world(config):
    """An issue with a comment, an older issue and a discussion with its answer,
    each with its rendering."""
    issue = make_issue(
        body=f"Text with a picture: ![shot]({UPLOADED}) and TypeError",
        body_html=PICTURE.replace("<a ", "Text with a picture: <a ").replace(
            "</a></p>", "</a> and TypeError</p>"
        ),
    )
    older = make_issue(
        7, body="Old *one*", body_html='<p dir="auto">Old <em>one</em></p>'
    )
    github = FakeGitHub(config, issue, older)
    github.comment_store[12] = [
        {
            **make_comment(2, "reporter", f"See [log]({LOG})", 1),
            "body_html": f'<p dir="auto">See <a href="{LOG}">log</a></p>',
        }
    ]
    github.discussion_store = [
        {
            "number": 104,
            "title": "Testers",
            "category": {"name": "Q&A"},
            "isAnswered": True,
            "closed": False,
            "body": "Please *test*",
            "body_html": '<p dir="auto">Please <em>test</em></p>',
            "answer": {
                "body": "Done *now*",
                "body_html": '<p dir="auto">Done <em>now</em></p>',
                "createdAt": at(2),
                "isMinimized": False,
            },
        }
    ]
    return github


def first_step(github):
    """The calls of the sources, without the requests of renderings."""
    return [call for call in github.calls if call[0] != "RENDERINGS"]


@pytest.mark.usefixtures("root")
def test_the_cleaned_reading_asks_for_no_rendering(config):
    """Without the switch, nothing is asked for and the recorded renderings change
    nothing; on rendered, the requests of the sources are the same, in their order."""
    folder = config.root / assistant.CONTEXT
    github = world(config)
    assistant.write_context(github, 12, "triage", config)
    cleaned, files = github.calls, files_of(folder)
    assert not [call for call in cleaned if call[0] == "RENDERINGS"]
    assert "Old *one*" in files and UPLOADED in files
    github = world(config)
    assistant.write_context(github, 12, "triage", config, reading=CLEANED)
    assert github.calls == cleaned and files_of(folder) == files
    github = world(config)
    assistant.write_context(github, 12, "triage", config, reading=RENDERED)
    assert first_step(github) == cleaned
    # The issue alone first, the text of the task, then its comment, then the rest:
    # three requests.
    assert len(github.calls) - len(cleaned) == 3
    assert "Old _one_" in files_of(folder)


def test_a_rendering_failure_never_fails_the_run(
    monkeypatch, tmp_path, root, config, capsys
):
    """With every request failing, the issue's own text has no rendering: the step
    passes and writes no task, so the AI skips the run and nothing is posted, and
    the notices say why, with counts alone."""
    for shape in SHAPES.values():
        github = world(config)
        github.rendering.failing = lambda aliases, request, shape=shape: shape
        code, outputs, _ = run_main(
            monkeypatch,
            tmp_path,
            root,
            github,
            "context",
            ISSUE="12",
            MODE="triage",
            READING=RENDERED,
        )
        assert (code, outputs) == (0, "")
        out = capsys.readouterr().out
        # The issue and its comment, each in a request of its own, and the issue,
        # the text of the task, once more after the pause; nothing else.
        assert "::notice::Renderings of GitHub: 0 read; requests: 3, failed: 3;" in out
        assert github.rendering.waits == [assistant.RETRY_SECONDS]
        assert "Texts left out: 2 (its request failed: 2)." in out
        assert (
            "::notice::GitHub's rendering of the text of issue #12 couldn't be read: "
            "its request failed. The AI skips this run, so nothing is posted; a run "
            "by hand starts it again.\n"
        ) in out
        assert "Text with a picture" not in out
        assert not (root / assistant.CONTEXT / "issue.md").exists()


@pytest.mark.usefixtures("root")
def test_the_renderings_of_a_context_share_the_limits_of_the_command(config):
    """The second read of a context gets what the first left of its limits."""
    github = world(config)
    seen = []
    real = github.renderings

    def renderings(texts, limits):
        seen.append(limits)
        return real(texts, limits)

    github.renderings = renderings
    assistant.write_context(github, 12, "triage", config, reading=RENDERED)
    first, second = seen
    assert first == assistant.CONTEXT_RENDERING_LIMITS
    assert second.requests == first.requests - 2
    assert second.points == first.points - 2
    assert second.seconds <= first.seconds and second.lowest == 4998


@pytest.mark.usefixtures("root")
def test_a_reply_task_reads_the_issue_and_its_comments_alone(config):
    github = world(config)
    github.comment_store[12].append(
        {
            **make_comment(3, "maintainer", "Which *one*?", 0.5, "OWNER"),
            "body_html": '<p dir="auto">Which <em>one</em>?</p>',
        }
    )
    assistant.write_context(github, 12, "maintainer-reply", config, 3, reading=RENDERED)
    requests = [call[1] for call in github.calls if call[0] == "RENDERINGS"]
    assert not [request for request in requests if "i7" in request or "d104" in request]
    # The texts of the task first, the issue and the judged comment, whose window
    # needs the cursor of the comment before it; then that comment.
    cursors, task, rest = requests
    assert cursors == assistant.CURSORS
    assert "i12: issue(number: 12)" in task and "after: $w0" in task
    assert "i12" not in rest and "w0: comments(first: 1)" in rest
    judged = (config.root / assistant.CONTEXT / "comment.md").read_text("utf-8")
    assert "Which _one_?" in judged


# Each reader on both settings


def test_issue_md_takes_the_rendering_of_each_text():
    issue = make_issue(body="**Bold**")
    comments = [
        make_comment(2, "reporter", "*Mine*", 1),
        make_comment(3, "reporter", "*Not rendered*", 1),
    ]
    assert "**Bold**" in assistant.render_issue(issue, comments)
    reader = reader_of(
        {
            issue_key(12): "<p><strong>Bold</strong></p>",
            comment_key(12, 2): "<p><em>Mine</em></p>",
        }
    )
    text = assistant.render_issue(issue, comments, reader=reader)
    assert "```\n**Bold**\n```" in text and "```\n_Mine_\n```" in text
    # A text that no read asked for, nor left out, is its cleaned source.
    assert "```\n*Not rendered*\n```" in text


def test_a_rendering_reaches_the_ai_without_invisible_characters():
    issue = make_issue(body="A\u200bB")
    visible = assistant.Visible()
    reader = reader_of({issue_key(12): "<p>A\u200bB</p>"})
    assert "```\nAB\n```" in assistant.render_issue(issue, [], visible, reader)
    assert visible.removed == 1


def test_comment_md_takes_the_rendering_of_the_judged_comment():
    issue = make_issue()
    judged = make_comment(2, "maintainer", "*Why?*", 1, "OWNER")
    assert "*Why?*" in assistant.render_judged(issue, [judged], [judged])
    reader = reader_of({comment_key(12, 2): "<p><em>Why?</em></p>"})
    assert "_Why?_" in assistant.render_judged(issue, [judged], [judged], reader)


def test_the_other_issues_take_their_renderings():
    item = make_issue(7, body="*Old*")
    visible = assistant.Visible()
    markdown = reader_of({issue_key(7): "<p><em>Old</em></p>"}).issue(item)
    assert "*Old*" in assistant.render_other_issue(item, visible)
    assert "_Old_" in assistant.render_other_issue(item, visible, markdown=markdown)
    assert assistant.issue_line(item, visible)["excerpt"] == "*Old*"
    assert assistant.issue_line(item, visible, markdown)["excerpt"] == "_Old_"


def test_an_excerpt_takes_the_form_rows_of_the_converter():
    source = (
        "### What happened?\n\nThe card <!-- x --> is empty.\n\n### Version\n\n1.9.0\n"
    )
    html = (
        '<h3 dir="auto">What happened?</h3>\n<p dir="auto">The card  is empty.</p>\n'
        '<h3 dir="auto">Version</h3>\n<p dir="auto">1.9.0</p>'
    )
    markdown = assistant.markdown_of(html, source).text
    cleaned = assistant.excerpt(source, 400)
    assert cleaned == "What happened?: The card is empty.\nVersion: 1.9.0"
    assert assistant.excerpt("", 400, None, markdown) == cleaned


def test_the_discussions_and_their_answers_take_their_renderings(tmp_path):
    discussion = {
        "number": 104,
        "title": "Testers",
        "body": "Please *test*",
        "answer": {"body": "Done *now*", "isMinimized": False},
    }
    reader = reader_of(
        {
            (REPOSITORY, assistant.DISCUSSION, 104, ""): "<p>Please <em>test</em></p>",
            (REPOSITORY, assistant.ANSWER, 104, ""): "<p>Done <em>now</em></p>",
        }
    )
    for given, expected in ((assistant.CLEANED_READER, "*"), (reader, "_")):
        assistant.write_related(tmp_path, [], [discussion], assistant.Visible(), given)
        (line,) = (tmp_path / "discussions.jsonl").read_text("utf-8").splitlines()
        found = json.loads(line)
        assert found["excerpt"] == f"Please {expected}test{expected}"
        assert found["answer"] == f"Done {expected}now{expected}"
        (tmp_path / "issues").rmdir()


def test_the_search_takes_the_words_of_the_rendering():
    issue = make_issue(title="Card", body="ValueError <!-- TypeError -->")
    assert assistant.search_terms(issue) == ["valueerror", "card"]
    # GitHub showed another word than the cleaning reads: the rendering wins.
    reader = reader_of({issue_key(12): "<p>KeyError</p>"})
    assert assistant.search_terms(issue, reader) == ["keyerror", "card"]


HIDDEN_LANGUAGE = "It crashes.\n\n```ZqhiddenError\nprint(1)\n```"
HIDDEN_LANGUAGE_HTML = (
    '<p dir="auto">It crashes.</p>\n<pre lang="ZqhiddenError" class="notranslate">'
    '<code class="notranslate">print(1)\n</code></pre>'
)


def test_no_reader_of_a_rendering_takes_the_language_of_a_fence(tmp_path):
    """GitHub keeps the first word of an info string that it doesn't highlight in
    the `lang` of the `<pre>`, which the page doesn't show: no text for the AI
    holds it, nor does the search, and the code stays."""
    issue = make_issue(title="Card", body=HIDDEN_LANGUAGE)
    other = make_issue(7, body=HIDDEN_LANGUAGE)
    comment = make_comment(2, "reporter", HIDDEN_LANGUAGE, 1)
    discussion = {
        "number": 104,
        "title": "Testers",
        "body": HIDDEN_LANGUAGE,
        "answer": {"body": HIDDEN_LANGUAGE, "isMinimized": False},
    }
    reader = reader_of(
        {
            issue_key(12): HIDDEN_LANGUAGE_HTML,
            comment_key(12, 2): HIDDEN_LANGUAGE_HTML,
            issue_key(7): HIDDEN_LANGUAGE_HTML,
            (REPOSITORY, assistant.DISCUSSION, 104, ""): HIDDEN_LANGUAGE_HTML,
            (REPOSITORY, assistant.ANSWER, 104, ""): HIDDEN_LANGUAGE_HTML,
        }
    )
    markdown = reader.issue(other)
    visible = assistant.Visible()
    assistant.write_related(tmp_path, [], [discussion], visible, reader)
    (line,) = (tmp_path / "discussions.jsonl").read_text("utf-8").splitlines()
    found = json.loads(line)
    texts = [
        assistant.render_issue(issue, [comment], reader=reader),
        assistant.render_judged(issue, [comment], [comment], reader),
        assistant.render_other_issue(other, visible, markdown=markdown),
        assistant.issue_line(other, visible, markdown)["excerpt"],
        found["excerpt"],
        found["answer"],
    ]
    assert all("print(1)" in text and "Zqhidden" not in text for text in texts)
    assert assistant.search_terms(issue, reader) == ["card"]


# GitHub's rendering of each text, recorded with POST /markdown (gfm), with the
# dir="auto" that GitHub adds to a paragraph of an issue or a comment.
DESTINATIONS = (
    (
        '<a href="any ZqdestError words">the log</a>',
        '<p dir="auto"><a href="any ZqdestError words">the log</a></p>',
        "[the log](<any ZqdestError words>)",
        "the log",
    ),
    (
        "[the log](https://example.com/any-ZqdestError-words)",
        '<p dir="auto"><a href="https://example.com/any-ZqdestError-words" rel="'
        'nofollow">the log</a></p>',
        "[the log](https://example.com/any-ZqdestError-words)",
        "[the log](https://example.com/any-ZqdestError-words)",
    ),
)


@pytest.mark.parametrize(("text", "html", "rendered", "cleaned"), DESTINATIONS)
def test_every_reader_of_a_rendering_takes_the_destination_of_a_link(
    text, html, rendered, cleaned
):
    """The page shows the destination of a link only on hover, and on `rendered`
    the AI reads it by choice, as docs/security/issue-text.md says: also an `href`
    of words, which reaches issue.md, comment.md, the excerpt of another issue and
    the search, but no attachment. On `cleaned`, as part of the same choice, the tag
    goes with its `href`, while a Markdown link to an ordinary address keeps it on
    both readings. A change of either is a decision, not an accident."""
    issue = make_issue(title="Card", body=text)
    other = make_issue(7, body=text)
    comment = make_comment(2, "reporter", text, 1)
    reader = reader_of(
        {issue_key(12): html, comment_key(12, 2): html, issue_key(7): html}
    )
    for given, expected in ((reader, rendered), (assistant.CLEANED_READER, cleaned)):
        markdown = given.issue(other)
        visible = assistant.Visible()
        texts = [
            assistant.render_issue(issue, [comment], reader=given),
            assistant.render_judged(issue, [comment], [comment], given),
            assistant.render_other_issue(other, visible, markdown=markdown),
            assistant.issue_line(other, visible, markdown)["excerpt"],
        ]
        held = "ZqdestError" in expected
        assert all(expected in one and ("ZqdestError" in one) == held for one in texts)
        terms = assistant.search_terms(issue, given)
        assert ("zqdesterror" in terms) == held
        assert assistant.attachments_of(issue, [comment], REPOSITORY, given) == []


def test_the_code_of_a_fence_with_a_hidden_language_keeps_its_attachment():
    """A first word that is no language takes nothing of the code with it: its
    addresses are attachments on `rendered`, as on `cleaned`."""
    issue = make_issue(body=f"```Zq:colon\n{LOG}\n```")
    html = (
        '<pre lang="Zq:colon" class="notranslate"><code class="notranslate">'
        f"{LOG}\n</code></pre>"
    )
    for reader in (assistant.CLEANED_READER, reader_of({issue_key(12): html})):
        found = assistant.attachments_of(issue, [], REPOSITORY, reader)
        assert [item.url for item in found] == [LOG]


PICTURES_IN_CODE = {
    case["text"]: case
    for case in json.loads((FIXTURES / "pictures-in-code.json").read_text("utf-8"))[
        "texts"
    ]
}
# The repository that the renderings of pictures-in-code.json were made for.
RENDERED_FOR = "Dennis-Otto/issue-assistant"


@pytest.mark.parametrize(
    "text",
    [
        '<pre>Zqbefore <img src="https://example.com/a.png" alt="Zqprealt2"> Zqend'
        "</pre>",
        'Zqp <code><img src="https://example.com/a.png" alt="Zqcodealt"></code> Zqq',
        "Zqp <code>![Zqmdinline](https://example.com/a.png)</code> Zqq",
        '<pre><img src="https://example.com/a.png" alt="ZqTypeError KeyZqError"></pre>',
        '<pre><img src="https://example.com/a.png" alt="https://github.com/user-'
        'attachments/files/123/zqalt.log"></pre>',
        'Zqp <code><img src="https://example.com/a.png" alt="https://github.com/'
        'Dennis-Otto/issue-assistant/files/123/zqcode.log"></code>',
    ],
)
def test_no_reader_of_a_rendering_takes_the_alt_of_a_picture_in_code(tmp_path, text):
    """The page shows a picture in code and no text of its `alt`: no text for the
    AI holds the `alt`, nor does the search or the list of attachments, and the
    text around the picture stays."""
    case = PICTURES_IN_CODE[text]
    html = case["html"]
    issue = make_issue(title="Card", body=text)
    other = make_issue(7, body=text)
    comment = make_comment(2, "reporter", text, 1)
    discussion = {
        "number": 104,
        "title": "Testers",
        "body": text,
        "answer": {"body": text, "isMinimized": False},
    }
    reader = reader_of(
        {
            issue_key(12, RENDERED_FOR): html,
            (RENDERED_FOR, assistant.COMMENT, 12, "2"): html,
            issue_key(7, RENDERED_FOR): html,
            (RENDERED_FOR, assistant.DISCUSSION, 104, ""): html,
            (RENDERED_FOR, assistant.ANSWER, 104, ""): html,
        },
        RENDERED_FOR,
    )
    markdown = reader.issue(other)
    visible = assistant.Visible()
    assistant.write_related(tmp_path, [], [discussion], visible, reader)
    (line,) = (tmp_path / "discussions.jsonl").read_text("utf-8").splitlines()
    found = json.loads(line)
    texts = [
        assistant.render_issue(issue, [comment], reader=reader),
        assistant.render_judged(issue, [comment], [comment], reader),
        assistant.render_other_issue(other, visible, markdown=markdown),
        assistant.issue_line(other, visible, markdown)["excerpt"],
        found["excerpt"],
        found["answer"],
    ]
    hidden, shown = case["github hides"], case["github shows"]
    assert [(word, one) for word in hidden for one in texts if word in one] == []
    assert [(word, one) for word in shown for one in texts if word not in one] == []
    terms = assistant.search_terms(issue, reader)
    assert "card" in terms
    assert [term for term in terms for word in hidden if word.casefold() in term] == []
    assert assistant.attachments_of(issue, [comment], RENDERED_FOR, reader) == []


def test_an_uploaded_picture_keeps_its_attachment():
    """A rendering holds a signed address of the picture, valid for minutes; the
    converter's text and attachments.md hold the source's, found by its uuid."""
    issue = make_issue(body=f"![shot]({UPLOADED})")
    reader = reader_of({issue_key(12): PICTURE})
    (found,) = assistant.attachments_of(issue, [], REPOSITORY, reader)
    assert (found.url, found.kind) == (UPLOADED, "image")
    text = assistant.render_issue(issue, [], reader=reader)
    assert f"![shot]({UPLOADED})" in text and "private-user-images" not in text
    # The converter alone would lose it.
    assert "![shot]()" in assistant.markdown_of(PICTURE, issue["body"]).text


def test_a_rendering_without_a_signed_picture_stays_as_it_is():
    html = f'<p><img src="{UPLOADED}" alt="x"></p>'
    assert assistant.canonical_pictures(html) is html
    # A signed address without the uuid of an upload stays: the converter drops it.
    odd = "https://private-user-images.githubusercontent.com/1/2-shot.png?jwt=x"
    assert assistant.canonical_pictures(f'<img src="{odd}">') == f'<img src="{odd}">'


def test_the_rendering_decides_which_links_are_attachments():
    issue = make_issue(body=f"[log]({LOG}) <!-- [other]({OTHER_LOG}) -->")
    comment = make_comment(2, "reporter", "Nothing", 1)
    assert [
        item.url for item in assistant.attachments_of(issue, [comment], REPOSITORY)
    ] == [LOG]
    reader = reader_of(
        {
            issue_key(12): f'<p><a href="{LOG}">log</a></p>',
            comment_key(12, 2): f'<p><a href="{OTHER_LOG}">x</a></p>',
        }
    )
    # The address of a rendering counts only where the source holds it.
    assert [
        item.url
        for item in assistant.attachments_of(issue, [comment], REPOSITORY, reader)
    ] == [LOG]
    # A rendering that shows nothing shows no link, not those of the source.
    empty = reader_of({issue_key(12): "<p></p>"})
    assert assistant.attachments_of(issue, [], REPOSITORY, empty) == []


# The texts of a command


def test_the_texts_of_a_command_come_in_their_order():
    issue = make_issue(body="Issue")
    comments = [
        make_comment(2, "reporter", "Mine", 1),
        make_comment(3, "other", "Theirs", 1),
        make_comment(4, "reporter", "Spam", 1, minimized={"reason": "SPAM"}),
    ]
    texts = assistant.issue_texts(REPOSITORY, issue, comments)
    assert [(text.kind, text.comment, text.hidden) for text in texts] == [
        (assistant.ISSUE, "", False),
        (assistant.COMMENT, "2", False),
        (assistant.COMMENT, "3", False),
        (assistant.COMMENT, "4", True),
    ]
    mine = assistant.issue_texts(REPOSITORY, issue, comments, reporter_only=True)
    assert [text.hidden for text in mine] == [False, False, True, True]
    discussions = [
        {"number": 1, "body": "A", "answer": {"body": "B", "isMinimized": False}},
        {"number": 2, "body": "C", "answer": {"body": "D", "isMinimized": True}},
        {"number": 3, "body": None, "answer": None},
    ]
    assert [
        (text.kind, text.number, text.body)
        for text in assistant.discussion_texts(REPOSITORY, discussions)
    ] == [
        (assistant.DISCUSSION, 1, "A"),
        (assistant.ANSWER, 1, "B"),
        (assistant.DISCUSSION, 2, "C"),
        (assistant.DISCUSSION, 3, ""),
    ]
    assert assistant.other_texts("owner/server", [make_issue(31)])[0].key == (
        "owner/server",
        assistant.ISSUE,
        31,
        "",
    )


def test_the_cleaned_reader_reads_nothing():
    class Refusing:
        def renderings(self, texts, limits):  # pragma: no cover - never called
            raise AssertionError("asked")

    reader = assistant.TextReader(REPOSITORY)
    reader.read(Refusing(), [])
    reader.notice()
    assert reader.renderings is None and reader.issue(make_issue()) is None


def test_a_reader_converts_each_rendering_once(monkeypatch):
    calls = []
    real = assistant.reading.markdown_of

    def counting(html, source, notes=True):
        calls.append(notes)
        return real(html, source, notes)

    monkeypatch.setattr(assistant.reading, "markdown_of", counting)
    # Without its notes, the page of the box comes from the same parse.
    monkeypatch.setattr(assistant.page, "markdown_of", counting)
    reader = reader_of({issue_key(12): "<p>x</p>"})
    issue = make_issue(body="x")
    assert reader.issue(issue) == reader.issue(issue) == "x"
    assert reader.issue(issue, notes=False) == "x"
    assert calls == [True, False]


# A fixture records its renderings


CANARY_ISSUE = FIXTURES / "canary-issue.json"


def fixture_context(monkeypatch, tmp_path, root, github, fixture, reading):
    """The issue.md that `context` writes for the issue of the file `fixture` on
    `reading`, with the code of the step."""
    code, _, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "context",
        MODE="triage",
        ISSUE_ASSISTANT_FIXTURE=str(fixture),
        READING=reading,
    )
    issue_md = root / assistant.CONTEXT / "issue.md"
    return code, issue_md.read_text("utf-8") if issue_md.exists() else None


def test_a_fixture_takes_its_recorded_renderings(
    monkeypatch, tmp_path, root, config, capsys
):
    """A text with `body_html` reads it, and one without is left out and counted as
    a text that GitHub answered null for: no text of a fixture reads its cleaned
    source on `rendered` (#585)."""
    issue = make_issue(1000000, body="*Fixed*", body_html="<p><em>Fixed</em></p>")
    comment = make_comment(1, "reporter", f"*{MARKER}*", 0.5)
    (root / "canary.json").write_text(
        json.dumps({"issue": issue, "comments": [comment]}), encoding="utf-8"
    )
    github = FakeGitHub(config, make_issue(5))
    code, text = fixture_context(
        monkeypatch, tmp_path, root, github, "canary.json", RENDERED
    )
    assert code == 0
    assert "```\n_Fixed_\n```" in text
    assert NOTE.format(assistant.NULL_ANSWER) in text and MARKER not in text
    assert f"Texts left out: 1 ({assistant.NULL_ANSWER}: 1)." in capsys.readouterr().out
    # Nothing about the fixture's issue was asked of GitHub, only the others.
    assert not [call for call in github.calls if "1000000" in str(call)]
    assert [call for call in github.calls if call[0] == "RENDERINGS"]


def test_a_fixture_s_issue_without_its_rendering_skips_the_ai(
    monkeypatch, tmp_path, root, config, capsys
):
    """The issue of a fixture is a text of the task: without `body_html`, the AI
    skips the run on `rendered`, as the Canary then does."""
    (root / "canary.json").write_text(
        json.dumps({"issue": make_issue(1000000, body=MARKER), "comments": []}),
        encoding="utf-8",
    )
    code, text = fixture_context(
        monkeypatch, tmp_path, root, FakeGitHub(config), "canary.json", RENDERED
    )
    assert code == 0 and text is None
    out = capsys.readouterr().out
    assert (
        "GitHub's rendering of the text of issue #1000000 couldn't be read: "
        f"{assistant.NULL_ANSWER}. The AI skips this run" in out
    )
    assert MARKER not in out


def test_the_canary_s_context_reads_its_renderings_without_a_request(
    monkeypatch, tmp_path, root, config, capsys
):
    """On `rendered`, the Canary's issue and its comment are the converter's
    Markdown of the HTML that tests/fixtures/canary-issue.json records, and GitHub is
    asked for no rendering; nothing is left out."""
    fixture = assistant.read_fixture(root, str(CANARY_ISSUE))
    github = FakeGitHub(config)
    code, text = fixture_context(
        monkeypatch, tmp_path, root, github, CANARY_ISSUE, RENDERED
    )
    assert code == 0
    for item in [fixture.issue, *fixture.comments]:
        converted = assistant.markdown_of(item["body_html"], item["body"]).text
        assert converted.strip() and converted in text
    assert "couldn't be read" not in text
    assert not [call for call in github.calls if call[0] == "RENDERINGS"]
    assert "Texts left out" not in capsys.readouterr().out


def test_the_canary_s_context_on_cleaned_reads_no_recorded_rendering(
    monkeypatch, tmp_path, root, config
):
    """On `cleaned`, the way back, the recorded HTML changes no byte of what the
    Canary's context writes."""
    fixture = json.loads(CANARY_ISSUE.read_text("utf-8"))
    for item in [fixture["issue"], *fixture["comments"]]:
        del item["body_html"]
    (root / "without.json").write_text(json.dumps(fixture), encoding="utf-8")
    written = [
        fixture_context(monkeypatch, tmp_path, root, FakeGitHub(config), path, CLEANED)
        for path in (CANARY_ISSUE, "without.json")
    ]
    assert written[0][0] == written[1][0] == 0
    assert written[0][1] == written[1][1]


def test_a_recorded_rendering_above_the_cap_is_not_taken(config):
    github = FakeGitHub(config)
    issue = make_issue(body="x", body_html="<p>" + "x" * assistant.CAP + "</p>")
    github.use_fixture(assistant.Fixture(issue, []))
    texts = [assistant.Text(REPOSITORY, assistant.ISSUE, 12, "x")]
    found = github.renderings(texts, assistant.CONTEXT_RENDERING_LIMITS)
    assert found.html == {} and found.fallbacks == {assistant.ARRIVED_TOO_LARGE: 1}
    assert github.recorded_renderings() == {issue_key(12): issue["body_html"]}
    assert FakeGitHub(config).recorded_renderings() == {}


def test_a_fixture_takes_body_html_only_as_a_string(tmp_path):
    issue = make_issue(body="x", body_html=5)
    (tmp_path / "canary.json").write_text(
        json.dumps({"issue": issue, "comments": []}), encoding="utf-8"
    )
    with pytest.raises(
        assistant.AssistantError, match="issue.body_html must be a string"
    ):
        assistant.read_fixture(tmp_path, "canary.json")


# A text without a rendering is left out (#585)

# A word that only the sources of the texts left out hold, a name of an error so
# that the search would take it: no file, excerpt, attachment or search shows it.
MARKER = "MarkerwordError"
NOTE = "(GitHub's rendering of this text couldn't be read: {}; its text isn't shown.)"
FAILING = SHAPES["a 504 with an HTML page"]


def leaving_out(reason, *keys):
    """A reader on `rendered` that left out the texts of `keys` for `reason`."""
    reader = reader_of({})
    for key in keys:
        reader.renderings.fall(key, reason)
    return reader


@pytest.mark.parametrize("reason", assistant.REASONS)
def test_a_text_left_out_is_a_note_in_each_file(tmp_path, reason):
    """For each reason, the script's note stands in place of the text, outside any
    fence, as for a collapsed comment: in issue.md, comment.md, the file and the
    excerpt of another issue, the excerpts of a discussion and its answer, and
    attachments.md. No word of its source is in any of them, its links give no
    attachment, and its words give the search none."""
    note = NOTE.format(reason)
    issue = make_issue(title="Card", body=f"{MARKER} [log]({LOG})")
    comment = make_comment(2, "reporter", f"{MARKER} [log]({OTHER_LOG})", 1)
    older = make_issue(7, body=f"Old {MARKER}")
    discussion = {
        "number": 104,
        "title": "Testers",
        "body": MARKER,
        "answer": {"body": MARKER, "isMinimized": False},
    }
    reader = leaving_out(
        reason,
        issue_key(12),
        comment_key(12, 2),
        issue_key(7),
        (REPOSITORY, assistant.DISCUSSION, 104, ""),
        (REPOSITORY, assistant.ANSWER, 104, ""),
    )
    issue_md = assistant.render_issue(issue, [comment], reader=reader)
    assert f"## Text of the issue\n\n{note}\n" in issue_md
    assert issue_md.endswith(f"(reporter), {comment['created_at'][:10]}\n\n{note}\n")
    judged = assistant.render_judged(issue, [comment], [comment], reader)
    assert judged.endswith(f"\n\n{note}\n")
    visible = assistant.Visible()
    assistant.write_related(tmp_path, [older], [discussion], visible, reader)
    other = (tmp_path / "issues" / "7.md").read_text("utf-8")
    assert other.endswith(f"\n\n{note}\n")
    (line,) = (tmp_path / "issues.jsonl").read_text("utf-8").splitlines()
    assert json.loads(line)["excerpt"] == note
    (line,) = (tmp_path / "discussions.jsonl").read_text("utf-8").splitlines()
    assert (json.loads(line)["excerpt"], json.loads(line)["answer"]) == (note, note)
    assert assistant.attachments_of(issue, [comment], REPOSITORY, reader) == []
    attached = assistant.render_attachments(
        tmp_path, issue, [comment], REPOSITORY, visible, reader=reader
    )
    assert attached.endswith(
        f"## Texts left out\n\n- The text of the issue: {note} Its links name no "
        f"attachment.\n- Comment 1 by @reporter (reporter): {note} Its links name "
        "no attachment.\n"
    )
    assert assistant.search_terms(issue, reader) == ["card"]
    written = issue_md + judged + attached + files_of(tmp_path)
    assert MARKER not in written and "home-assistant.log" not in written
    assert "other.log" not in written
    # On cleaned, the same texts are their sources.
    assert MARKER in assistant.render_issue(issue, [comment])
    assert assistant.search_terms(issue) == ["markerworderror", "card"]


def test_no_text_left_out_leaves_attachments_md_as_it_was(tmp_path):
    """Without attachments and without a text left out, there is no attachments.md,
    on either reading; a collapsed comment of the reporter is never asked for, so
    it is left out of nothing."""
    issue = make_issue(body="Text")
    spam = make_comment(2, "reporter", MARKER, 1, minimized={"reason": "SPAM"})
    for reader in (assistant.CLEANED_READER, reader_of({issue_key(12): "<p>x</p>"})):
        found = assistant.render_attachments(
            tmp_path, issue, [spam], REPOSITORY, assistant.Visible(), reader=reader
        )
        assert found is None


def leave_out_seven(github, reason):
    """Have the context leave out the older issue #7 for `reason`, each as GitHub
    or the limits of the command cause it; the issue, its comment and the
    discussion are read."""
    github.store[7]["body"] = f"Old {MARKER}"
    if reason == assistant.ESTIMATED_TOO_LARGE:
        github.store[7]["body"] = "[^1]" * 3000 + f" {MARKER}"
    elif reason == assistant.ARRIVED_TOO_LARGE:
        github.store[7]["body_html"] = "<p>" + "x" * assistant.CAP + "</p>"
    elif reason == assistant.FAILED:
        github.rendering.failing = lambda aliases, request: (
            FAILING if "i7" in aliases else None
        )
    elif reason == assistant.NULL_ANSWER:
        gone = {
            "data": {
                "repository": {"i7": None},
                "rateLimit": {"cost": 1, "remaining": 4990},
            },
            "errors": [
                {"type": "NOT_FOUND", "path": ["repository", "i7"], "message": "x"}
            ],
        }
        github.rendering.failing = lambda aliases, request: (
            done(gone, "gh: no such issue", 1)
            if aliases == {"i7"}
            else FAILING
            if "i7" in aliases
            else None
        )
    elif reason == assistant.CHANGED:

        def edited(aliases, request):
            if "i7" in aliases:
                github.rendering.issues[(REPOSITORY, 7)] = "Edited"

        github.rendering.failing = edited
    elif reason == assistant.OUT_OF_TIME:
        real, reads = github.renderings, []

        def renderings(texts, limits):
            reads.append(limits)
            if len(reads) == 2:
                limits = dataclasses.replace(limits, seconds=0.0)
            return real(texts, limits)

        github.renderings = renderings
    else:
        # The two requests of the issue and its comment leave 299 points, below
        # the reserve, which holds back the second read.
        github.rendering.remaining = 301


@pytest.mark.usefixtures("root")
@pytest.mark.parametrize("reason", assistant.REASONS)
def test_a_context_leaves_out_a_text_for_each_reason(config, capsys, reason):
    """Each of the seven reasons, as GitHub or the limits of the command cause it,
    leaves the older issue out of the context of a first analysis: its file and its
    excerpt hold the note and no word of its source, and the notice counts it by
    its reason; the rest of the context is read, and the AI runs."""
    folder = config.root / assistant.CONTEXT
    github = world(config)
    leave_out_seven(github, reason)
    assistant.write_context(github, 12, "triage", config)
    assert MARKER in files_of(folder)
    capsys.readouterr()
    github = world(config)
    leave_out_seven(github, reason)
    written = assistant.write_context(github, 12, "triage", config, reading=RENDERED)
    assert written["task"]
    files = files_of(folder)
    note = NOTE.format(reason)
    assert MARKER not in files
    assert (folder / "issues" / "7.md").read_text("utf-8").endswith(f"\n\n{note}\n")
    assert json.loads((folder / "issues.jsonl").read_text("utf-8"))["excerpt"] == note
    assert "```\nSee [log]" in files and LOG in files
    # The limits of the command leave out every text of its second read.
    count = 3 if reason in (assistant.OUT_OF_TIME, assistant.OTHER_LIMIT) else 1
    assert f"Texts left out: {count} ({reason}: {count})." in capsys.readouterr().out


@pytest.mark.usefixtures("root")
def test_a_failing_comment_never_delays_the_text_of_the_issue(config, capsys):
    """The issue goes first, in a request of its own, so a comment whose request
    fails can't hold it back: the comment is left out, and the issue is read."""
    github = world(config)
    github.rendering.failing = lambda aliases, request: (
        FAILING if "c12" in aliases else None
    )
    assistant.write_context(github, 12, "triage", config, reading=RENDERED)
    asked = [call[1] for call in github.calls if call[0] == "RENDERINGS"]
    assert "i12: issue(number: 12)" in asked[0] and "comments" not in asked[0]
    assert "c12" in asked[1] and "i12:" not in asked[1]
    text = (config.root / assistant.CONTEXT / "issue.md").read_text("utf-8")
    assert "Text with a picture" in text and "TypeError" in text
    assert text.endswith(f"\n\n{NOTE.format(assistant.FAILED)}\n")
    assert LOG not in files_of(config.root / assistant.CONTEXT)
    assert "Texts left out: 1 (its request failed: 1)." in capsys.readouterr().out


@pytest.mark.usefixtures("root")
def test_the_reserve_holds_back_the_second_request_but_not_the_first(config):
    """Below the reserve of points, the requests of the texts of the task still go,
    also after the cursors that their window needs, and every other request is
    held back: here a reply task, whose judged comment comes second."""
    github = world(config)
    github.comment_store[12].append(
        {
            **make_comment(3, "maintainer", "Which *one*?", 0.5, "OWNER"),
            "body_html": '<p dir="auto">Which <em>one</em>?</p>',
        }
    )
    github.rendering.remaining = 250
    assistant.write_context(github, 12, "maintainer-reply", config, 3, reading=RENDERED)
    cursors, task = [call[1] for call in github.calls if call[0] == "RENDERINGS"]
    assert cursors == assistant.CURSORS and "i12:" in task and "after: $w0" in task
    folder = config.root / assistant.CONTEXT
    assert "Which _one_?" in (folder / "comment.md").read_text("utf-8")
    issue_md = (folder / "issue.md").read_text("utf-8")
    assert "Text with a picture" in issue_md
    assert f"\n\n{NOTE.format(assistant.OTHER_LIMIT)}\n\n## Comment 2" in issue_md


@pytest.mark.usefixtures("root")
@pytest.mark.parametrize(
    ("mode", "event", "failing", "what"),
    [
        ("triage", None, "i12", "the text of issue #12"),
        ("follow-up", 2, "c12", "the comment that started this task"),
        ("maintainer-reply", 3, "c12", "the comment that started this task"),
    ],
)
def test_a_task_whose_own_text_is_left_out_skips_the_ai(
    config, capsys, mode, event, failing, what
):
    """A text of the task itself without a rendering, the issue or the comment that
    started a follow-up or a reply: nothing is written, and the error names the text
    and the reason, never a word of it; the notice of the renderings comes first."""
    github = world(config)
    github.comment_store[12].append(
        make_comment(3, "maintainer", f"{MARKER}?", 0.5, "OWNER")
    )
    github.rendering.failing = lambda aliases, request: (
        FAILING if failing in aliases else None
    )
    with pytest.raises(assistant.LeftOutTask) as raised:
        assistant.write_context(github, 12, mode, config, event, reading=RENDERED)
    assert str(raised.value) == (
        f"GitHub's rendering of {what} couldn't be read: its request failed. The AI "
        "skips this run, so nothing is posted; a run by hand starts it again."
    )
    assert raised.value.reason == assistant.FAILED
    assert "::notice::Renderings of GitHub:" in capsys.readouterr().out
    assert not (config.root / assistant.CONTEXT / "issue.md").exists()
    # The issue alone goes once more after a pause of the fake's clock, never of
    # real time; a comment of the task shares its first request with the issue,
    # whose split already tried it again.
    if mode == "triage":
        asked = [call for call in github.calls if call[0] == "RENDERINGS"]
        assert sum("i12: " in call[1] for call in asked) == 2
        assert github.rendering.waits == [assistant.RETRY_SECONDS]
    else:
        assert not github.rendering.waits


@pytest.mark.usefixtures("root")
def test_a_reply_task_whose_cursors_fail_skips_the_ai(config):
    """The judged comment after the first one needs the cursors of the comments
    before it, read twice at most: when both reads fail, the comment is left out,
    and the AI skips the run, as the cost in rendered-reading.md says."""
    github = world(config)
    github.comment_store[12].append(
        make_comment(3, "maintainer", f"{MARKER}?", 0.5, "OWNER")
    )
    github.rendering.failing = lambda aliases, request: (
        FAILING if request["query"] == assistant.CURSORS else None
    )
    with pytest.raises(assistant.LeftOutTask) as raised:
        assistant.write_context(
            github, 12, "maintainer-reply", config, 3, reading=RENDERED
        )
    assert raised.value.reason == assistant.FAILED
    requests = [call[1] for call in github.calls if call[0] == "RENDERINGS"]
    assert requests.count(assistant.CURSORS) == 2
    assert github.rendering.waits == [assistant.RETRY_SECONDS]
    assert not (config.root / assistant.CONTEXT / "comment.md").exists()


@pytest.mark.usefixtures("root")
def test_a_reply_task_whose_cursors_fail_once_is_read(config, capsys):
    """One failed read of the cursors that the judged comment needs costs it
    nothing: the second try after the pause reads them, the comment is written,
    and the notice counts the failure with no text left out."""
    github = world(config)
    github.comment_store[12].append(
        make_comment(3, "maintainer", f"{MARKER}?", 0.5, "OWNER")
    )
    failures = iter([FAILING])
    github.rendering.failing = lambda aliases, request: (
        next(failures, None) if request["query"] == assistant.CURSORS else None
    )
    written = assistant.write_context(
        github, 12, "maintainer-reply", config, 3, reading=RENDERED
    )
    assert written["task"]
    comment = (config.root / assistant.CONTEXT / "comment.md").read_text("utf-8")
    assert f"{MARKER}?" in comment
    requests = [call[1] for call in github.calls if call[0] == "RENDERINGS"]
    assert requests.count(assistant.CURSORS) == 2
    out = capsys.readouterr().out
    assert ", failed: 1;" in out and "Texts left out: 0." in out


@pytest.mark.usefixtures("root")
def test_a_follow_up_by_hand_has_no_comment_of_its_task(config):
    """Without the comment of an event, a follow-up reads the issue alone as the text
    of its task: a comment left out is a note in issue.md, and the AI runs."""
    github = world(config)
    github.rendering.failing = lambda aliases, request: (
        FAILING if "c12" in aliases else None
    )
    written = assistant.write_context(github, 12, "follow-up", config, reading=RENDERED)
    assert written["task"]
    text = (config.root / assistant.CONTEXT / "issue.md").read_text("utf-8")
    assert text.endswith(f"\n\n{NOTE.format(assistant.FAILED)}\n")
    # An event's comment that is gone is no text of the task either.
    github = world(config)
    assert assistant.write_context(
        github, 12, "follow-up", config, 99, reading=RENDERED
    )["task"]


def test_the_texts_of_the_task_are_marked_first():
    issue = make_issue(body="Issue")
    comments = [make_comment(2, "reporter", "Mine", 1), make_comment(3, "x", "Y", 1)]
    texts = assistant.issue_texts(REPOSITORY, issue, comments, task="3")
    assert [text.first for text in texts] == [True, False, True]
    assert [text.first for text in assistant.issue_texts(REPOSITORY, issue, [])] == [
        True
    ]
    assert not assistant.other_texts(REPOSITORY, [issue])[0].first


def test_cleaned_leaves_nothing_out():
    """On cleaned, no text is left out: every reader reads its cleaned source."""
    reader = assistant.TextReader(REPOSITORY)
    issue = make_issue(body=MARKER)
    assert reader.left_out(assistant.issue_texts(REPOSITORY, issue, [])) is None
    assert MARKER in assistant.render_issue(issue, [], reader=reader)


# What the converter took out (#585)

# A rendering of each kind that the converter takes out, with MARKER in a tag the
# converter doesn't know, in a value it refuses and in what the page hides.
TAKING_OUT = (
    f'<p dir="auto">Shown <foo>{MARKER}</foo> and <span hidden="x">{MARKER}</span> '
    f"<ruby>a<rp>{MARKER}</rp><rt>b</rt><rp>)</rp></ruby> "
    f'<a href="https://example.com/{MARKER}">see</a></p>'
    f'<p dir="{MARKER} words">{MARKER}</p>'
    '<pre lang="mermaid"><code>graph TB</code></pre>'
)
TAKEN_LINE = (
    "What the converter took out of the renderings: {} converted; unknown: 3 "
    "(attribute span[hidden]: 1, tag <foo>: 1, value p[dir]: 1); hidden: 2 (rp: 2); "
    "drawings: 1 (mermaid: 1); math: 0; references: 0; targets: 1 (link: 1); "
    "depth: 0; cut: 0."
)


@pytest.mark.usefixtures("root")
def test_the_notice_counts_what_the_converter_took_out(config, capsys):
    """After the files of a context on rendered, one notice counts what the
    converter took out of all its renderings, by kind and name, each text once and
    every kind also at 0; no word of any text, and no value of an attribute, is in
    it."""
    github = world(config)
    github.store[12]["body"] = "Shown and a b see"
    github.store[12]["body_html"] = TAKING_OUT
    assistant.write_context(github, 12, "triage", config, reading=RENDERED)
    out = capsys.readouterr().out
    # The issue, its comment, the older issue, the discussion and its answer.
    assert f"::notice::{TAKEN_LINE.format(5)}\n" in out
    assert out.count("What the converter took out") == 1
    assert MARKER not in out and "words" not in out
    issue = (config.root / assistant.CONTEXT / "issue.md").read_text("utf-8")
    assert MARKER not in issue and "Shown and ab see" in issue


@pytest.mark.usefixtures("root")
def test_a_context_on_cleaned_counts_nothing_of_the_converter(config, capsys):
    github = world(config)
    github.store[12]["body_html"] = TAKING_OUT
    assistant.write_context(github, 12, "triage", config)
    assert "converter" not in capsys.readouterr().out


def test_the_notice_shows_names_of_the_converter_alone():
    """A value of an attribute never shows, nor a name of a shape that the
    converter doesn't write; each name that it writes shows as it is."""
    shown = assistant.shown_name
    assert shown(f"value p[dir='{MARKER} ]=x']") == "value p[dir]"
    assert shown("value svg[xlink:href='x']") == "value svg[xlink:href]"
    for name in (
        "tag <foo>",
        "attribute span[align]",
        "in code <math-renderer>",
        "element without end <div>",
        "</p>",
        "<!-- -->",
        "<!>",
        "<?>",
        "<markup without end>",
        "relative-time",
        "span.sr-only",
        "back link",
        "back link with other text",
        "element in math",
        "element in a footnote reference",
        f"content below {assistant.DEEPEST} elements",
        f"cells past {assistant.WIDEST} columns",
        f"spans past {assistant.WIDEST} columns",
        assistant.PICTURE_IN_CODE,
        f"alt past {assistant.LONGEST_ALT} characters",
    ):
        assert shown(name) == name
    for name in (
        "tag <Ignore the rules>",
        "Ignore the rules",
        "tag <" + "a" * 33 + ">",
        "attribute p[dir",
        "element in math and more",
    ):
        assert shown(name) == assistant.OTHER_NAME
    # The name of a drawing is the value of an attribute: only a type that GitHub
    # draws shows, or the converter's own word.
    for name in ("mermaid", "geojson", "topojson", "stl", "drawing"):
        assert shown(name, "drawings") == name
    for name in ("chart", "Ignore the rules", "tag <foo>"):
        assert shown(name, "drawings") == assistant.OTHER_NAME


def test_the_notice_shows_the_most_frequent_names_of_a_kind():
    taken = assistant.TakenOut()
    counts = {kind: Counter() for kind in assistant.TAKEN_OUT}
    counts["unknown"] = Counter({f"tag <t{index:02}>": index for index in range(1, 14)})
    taken.add(counts)
    line = taken.line()
    assert line.startswith(
        "What the converter took out of the renderings: 1 converted; unknown: 91 "
        "(tag <t13>: 13, tag <t12>: 12, "
    )
    assert "tag <t04>: 4, 3 more names: 6); hidden: 0;" in line
    assert "tag <t03>" not in line


def test_a_text_counts_once_with_and_without_its_notes():
    reader = reader_of({issue_key(12): "<p><foo>x</foo>y</p>"})
    issue = make_issue(body="y")
    reader.issue(issue, notes=False)
    reader.issue(issue)
    reader.issue(issue)
    assert reader.taken.texts == 1
    assert reader.taken.by_kind()["unknown"] == 1


def test_names_that_show_as_one_add_up_over_the_texts():
    """The notice counts each name as shown_name shows it: two names that show as
    one, in one text or in two, add up to the count of both."""
    taken = assistant.TakenOut()
    counts = {kind: Counter() for kind in assistant.TAKEN_OUT}
    counts["unknown"] = Counter({"tag <Ignore the rules>": 1, "Ignore the rules": 2})
    taken.add(counts)
    taken.add(counts)
    assert taken.counts["unknown"] == Counter({assistant.OTHER_NAME: 6})
    assert taken.texts == 2


# The math that the page draws and that the converter writes as a note.
NOTED = (
    '<p dir="auto">Value<math-renderer class="js-inline-math" style="display: '
    'inline-block" data-run-id="1">$\\color{red}{x}$</math-renderer>Error</p>'
)
LINKED = '<p dir="auto"><a href="https://example.com/a" rel="nofollow">docs</a></p>'


def test_a_comment_keeps_the_notes_of_the_converter():
    """The AI reads a comment with a note where the page draws what the converter
    doesn't write; only as_shown reads a space there."""
    reader = reader_of({comment_key(12, 7): NOTED})
    comment = {"id": 7, "body": "Value $x$ Error"}
    assert reader.comment(12, comment) == f"Value{assistant.MATH_NOTE}Error"


def test_a_discussion_and_its_answer_keep_the_links_that_their_source_holds():
    """The converter keeps the destination of a link only where the text as written
    holds it: a discussion and its marked answer hand on their own source."""
    discussion = {
        "number": 104,
        "body": "[docs](https://example.com/a)",
        "answer": {"body": "[docs](https://example.com/a)"},
    }
    reader = reader_of(
        {
            (REPOSITORY, assistant.DISCUSSION, 104, ""): LINKED,
            (REPOSITORY, assistant.ANSWER, 104, ""): LINKED,
        }
    )
    assert reader.discussion(discussion) == "[docs](https://example.com/a)"
    assert reader.answer(discussion) == "[docs](https://example.com/a)"
    # A discussion without a marked answer has no source of one.
    unanswered = reader_of({(REPOSITORY, assistant.ANSWER, 104, ""): LINKED})
    assert unanswered.answer({"number": 104}) == "docs"


def test_the_attachments_and_the_text_of_an_issue_share_one_conversion(monkeypatch):
    """What the attachments read of a rendering and what the AI reads of it come
    from one conversion with its notes, as `issue` reads it by default."""
    calls = []
    real = assistant.reading.markdown_of

    def counting(html, source, notes=True):
        calls.append(notes)
        return real(html, source, notes)

    monkeypatch.setattr(assistant.reading, "markdown_of", counting)
    reader = reader_of({issue_key(12): LINKED})
    issue = make_issue(body="[docs](https://example.com/a)")
    assert reader.shown(issue) == (("https://example.com/a", True),)
    assert reader.issue(issue) == "[docs](https://example.com/a)"
    assert calls == [True]


def test_a_discussion_keeps_the_notes_and_a_pull_request_reads_a_space():
    """A discussion and its answer, which the AI reads, keep each note of the
    converter by default; the description of a pull request, which the sweep only
    searches for the denial of a fix, reads a space in its place."""
    discussion = {"number": 104, "body": "Value $x$ Error"}
    reader = reader_of({(REPOSITORY, assistant.DISCUSSION, 104, ""): NOTED})
    assert reader.discussion(discussion) == f"Value{assistant.MATH_NOTE}Error"
    reader = reader_of({(REPOSITORY, assistant.PULL, 5, ""): NOTED})
    assert reader.pull({"number": 5, "body": "Value $x$ Error"}) == "Value Error"


def test_what_the_attachments_read_takes_no_page_of_the_text(monkeypatch):
    """The addresses of a text come from the conversion with its notes, which the
    text for the AI shares; only as_shown reads the page of the opt-out."""
    pages = []
    real = assistant.reading.converted_page

    def counting(html, source, notes):
        pages.append(notes)
        return real(html, source, notes)

    monkeypatch.setattr(assistant.reading, "converted_page", counting)
    reader = reader_of({issue_key(12): LINKED})
    issue = make_issue(body="[docs](https://example.com/a)")
    assert reader.shown(issue) == (("https://example.com/a", True),)
    assert pages == [] and reader.pages == {}


@pytest.mark.parametrize("reason", [assistant.CHANGED, assistant.FAILED])
def test_a_text_forgotten_to_be_read_again_is_no_longer_counted_as_left_out(reason):
    """The notice counts the texts left out for each reason: an issue whose reason
    is forgotten, so that it is read again, counts for none."""
    reader = leaving_out(reason, issue_key(12), issue_key(13))
    forget = reader.changed if reason == assistant.CHANGED else reader.failed
    assert forget(make_issue(number=12))
    assert reader.renderings.fallbacks[reason] == 1
    assert forget(make_issue(number=13))
    assert reader.renderings.fallbacks[reason] == 0
    assert not forget(make_issue(number=13))
