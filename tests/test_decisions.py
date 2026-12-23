"""What the assistant decides by itself, on both readings: the area label of a form
with its owners, the language of its comments, the box of the opt-out and the denial
of a fix in the description of a merged pull request. On `rendered` each follows GitHub's rendering
of its texts, read by number and once for each command, and a text without one
decides nothing; on `cleaned` each reads the cleaned source, as before, and asks
for no rendering."""

import dataclasses
import json
from pathlib import Path

import pytest

import issue_assistant as assistant
from support import (
    BOT_USER,
    BOX_TICKED,
    BOX_TICKED_HTML,
    BOX_UNTICKED,
    BUG_BODY,
    NOW,
    OPT_OUT_RENDERED,
    REPOSITORY,
    FakeGitHub,
    at,
    event,
    make_comment,
    make_issue,
    make_pull,
    make_release,
    run_main,
)

CLEANED = assistant.READING_CLEANED
RENDERED = assistant.READING_RENDERED
FIXTURE = json.loads(
    (Path(__file__).with_name("fixtures") / "rendered-decisions.json").read_text(
        "utf-8"
    )
)
TEXTS = {text["name"]: text for text in FIXTURE["texts"]}
# Footnote references whose estimate of the rendering is above the cap, so that the
# text is left out with no request.
TOO_LARGE = "\n\n" + "[^1]" * 3000
GERMAN = TEXTS["language-german"]["text"]
ENGLISH = TEXTS["language-english"]["text"]


@pytest.fixture
def decided(config):
    """The settings of the sample repository with two areas more, each with an owner,
    which the forms of the fixture choose."""
    labels = (
        *config.labels,
        assistant.Label("docs", "fff", "Docs", "area", ("Docs",), owners=("ann",)),
        assistant.Label(
            "security", "fff", "Security", "area", ("Security",), owners=("bob",)
        ),
    )
    return dataclasses.replace(config, labels=labels)


def reader(reading=RENDERED):
    return assistant.TextReader(
        REPOSITORY, reading, assistant.DECISION_RENDERING_LIMITS
    )


def shown(name, **item):
    """An item whose text is the fixture's, with GitHub's HTML beside it."""
    text = TEXTS[name]
    return {**item, "body": text["text"], "body_html": text["html"]}


def at_(days_ago):
    return assistant.moment(at(days_ago))


def requests(github):
    return len(github.rendering.requests)


@pytest.mark.parametrize("reading", [RENDERED, CLEANED])
@pytest.mark.parametrize("name", TEXTS)
def test_each_decision_follows_what_its_reading_reads(decided, name, reading):
    """On `rendered` as the page shows the text, also where its rendering shows other
    words than its source; on `cleaned` as the cleaned source reads, as before."""
    text = TEXTS[name]
    expected = text[reading]
    issue = make_issue(**shown(name), labels=())
    pull = make_pull(**shown(name))
    github = FakeGitHub(decided, issue)
    github.pull_store = [pull]
    taken = reader(reading)
    taken.read_issues(github, [issue])
    taken.read_pulls(github, [pull])
    assert requests(github) == (2 if reading == RENDERED else 0)
    decisions = {
        "denies": assistant.description_denies(pull, REPOSITORY, 12, taken),
        "area": assistant.form_labels(issue, decided, taken),
        "language": assistant.issue_language(issue, [], taken, github),
    }
    for key, value in expected.items():
        assert decisions[key] == value, key
    # Nothing more is read for them.
    assert requests(github) == (2 if reading == RENDERED else 0)


def test_the_cleaned_denial_reads_the_source_as_before():
    for text in TEXTS.values():
        if "denies" in text["cleaned"]:
            assert (
                assistant.denies_closing(text["text"], REPOSITORY, 12)
                == text["cleaned"]["denies"]
            )


def test_the_area_of_a_form_follows_github_s_rendering_when_an_issue_is_opened(
    decided,
):
    issue = make_issue(body=TEXTS["form-shown-only"]["text"], labels=())
    github = FakeGitHub(decided, shown("form-shown-only", **issue))
    plan = assistant.handle_event(
        github, "issues", event("opened", issue), decided, reader=reader()
    )
    assert plan.mode == "triage"
    assert github.writes == [
        "add docs to #12",
        "assign #12 to ann",
        "add needs-triage to #12",
    ]
    # The label and the owners read one rendering.
    assert requests(github) == 1


def test_a_run_by_hand_takes_the_area_of_the_form_from_its_rendering(decided):
    github = FakeGitHub(decided, make_issue(**shown("form-shown-only"), labels=()))
    payload = {"inputs": {"issue": "12", "mode": "triage"}}
    assistant.handle_event(
        github, "workflow_dispatch", payload, decided, "owner", reader=reader()
    )
    assert github.writes[0] == "add docs to #12"
    assert requests(github) == 1


@pytest.mark.parametrize(
    "case",
    [
        "above the cap",
        "a null answer",
        "a failed request",
    ],
)
def test_an_issue_whose_rendering_can_t_be_read_gets_no_area_label_and_no_owners(
    decided, case, capsys
):
    body = BUG_BODY + (TOO_LARGE if case == "above the cap" else "")
    issue = make_issue(body=body, labels=())
    github = FakeGitHub(decided, dict(issue))
    reason = assistant.ESTIMATED_TOO_LARGE
    if case == "a null answer":
        github.store.pop(12)
        reason = assistant.NULL_ANSWER
    elif case == "a failed request":
        github.rendering.failing = lambda aliases, request: SHAPES_FAILED
        reason = assistant.FAILED
    added = assistant.add_form_labels(github, issue, decided, reader())
    assert added == []
    assert not [write for write in github.writes if "area" in write]
    assert (
        f"::notice::#12: GitHub's rendering of its text couldn't be read ({reason}), "
        "so its form chooses no area label and no owners.\n"
    ) in capsys.readouterr().out


def test_an_edit_before_the_request_takes_the_area_from_the_issue_as_it_is_now(
    decided, capsys
):
    """The reporter edits the issue before the job asks for its rendering: the issue
    as GitHub holds it now chooses the area and the owners, read once more."""
    opened = make_issue(body=TEXTS["form-shown-only"]["text"] + "\nTypo", labels=())
    github = FakeGitHub(decided, make_issue(**shown("form-shown-only"), labels=()))
    taken = reader()
    plan = assistant.handle_event(
        github, "issues", event("opened", opened), decided, reader=taken
    )
    assert plan.mode == "triage"
    assert github.writes[:2] == ["add docs to #12", "assign #12 to ann"]
    assert requests(github) == 2
    assert not taken.renderings.reasons
    assert "couldn't be read" not in capsys.readouterr().out


def test_an_issue_edited_again_before_its_second_request_gets_no_area(decided):
    """Read once more, and edited once more: the form chooses nothing."""
    issue = make_issue(body=BUG_BODY, labels=())
    github = FakeGitHub(decided, dict(issue))
    github.store[12]["body"] = BUG_BODY + "\nEdited."
    real = github.issue
    github.issue = lambda number: {**real(number), "body": BUG_BODY + "\nAgain."}
    taken = reader()
    assert assistant.add_form_labels(github, issue, decided, taken) == []
    assert requests(github) == 2
    assert set(taken.renderings.reasons.values()) == {assistant.CHANGED}


def test_a_reason_that_is_not_an_edit_is_kept():
    taken = reader()
    issue = make_issue(body=BUG_BODY)
    assert not taken.changed(issue)
    taken.renderings = assistant.Renderings()
    key = (REPOSITORY, assistant.ISSUE, 12, "")
    taken.renderings.fall(key, assistant.FAILED)
    assert not taken.changed(issue)
    assert taken.renderings.reasons == {key: assistant.FAILED}


SHAPES_FAILED = assistant.subprocess.CompletedProcess(["gh"], 1, "", "gh: HTTP 502")


def test_the_opening_of_an_issue_owns_no_area_without_its_rendering(decided, capsys):
    """The owners as well: only the labels that the issue already has count. The box
    of the opt-out counts as ticked then, and the reporter learns why."""
    issue = make_issue(body=BUG_BODY + TOO_LARGE, labels=())
    github = FakeGitHub(decided, issue)
    assistant.handle_event(
        github, "issues", event("opened", issue), decided, reader=reader()
    )
    assert github.writes == [
        "add needs-triage to #12",
        "create label assistant-muted",
        "add assistant-muted to #12",
        "comment on #12",
    ]
    assert requests(github) == 0


def spied(monkeypatch, module):
    """The languages that the callers in `module` chose."""
    chosen = []
    real = assistant.decisions.issue_language

    def language(*arguments):
        found = real(*arguments)
        chosen.append(found)
        return found

    monkeypatch.setattr(module, "issue_language", language)
    return chosen


def reporter_comment(comment_id=2, days_ago=0.5):
    """A comment of the reporter in English whose rendering shows German."""
    return shown(
        "language-shown-only", **make_comment(comment_id, "reporter", "", days_ago)
    )


def test_the_language_follows_the_rendering_of_the_reporter_s_comment_when_locking(
    config, monkeypatch
):
    chosen = spied(monkeypatch, assistant.sweeps)
    issue = make_issue(body=ENGLISH, state="closed", labels=())
    github = FakeGitHub(config, issue)
    github.comment_store[12] = [reporter_comment()]
    assistant.lock_issue(github, issue, config.lifecycle, reader())
    assert chosen == ["de"]
    chosen.clear()
    github = FakeGitHub(config, issue)
    github.comment_store[12] = [reporter_comment()]
    assistant.lock_issue(github, issue, config.lifecycle, reader(CLEANED))
    assert chosen == ["en"] and requests(github) == 0


def test_the_language_follows_the_rendering_when_a_maintainer_names_a_duplicate(
    config, monkeypatch
):
    chosen = spied(monkeypatch, assistant.commands)
    issue = make_issue(body=ENGLISH)
    github = FakeGitHub(config, issue, make_issue(13))
    github.comment_store[12] = [reporter_comment()]
    asked = make_comment(5, "maintainer", "/assistant duplicate #13", 0, "OWNER")
    assistant.mark_duplicate(github, issue, asked, "#13", config, reader())
    assert chosen == ["de"]


def test_the_language_follows_the_rendering_when_the_reporter_answers(
    config, monkeypatch
):
    chosen = spied(monkeypatch, assistant.commands)
    issue = make_issue(body=ENGLISH, state="closed", labels=("bug",))
    issue["state_reason"] = "not_planned"
    closing = assistant.render_closed_unanswered("reporter", "en")
    github = FakeGitHub(config, issue)
    github.comment_store[12] = [
        make_comment(1, "bot", closing, 1),
        reporter_comment(),
    ]
    github.event_store[12] = [
        {"event": "closed", "actor": BOT_USER, "created_at": at(1)}
    ]
    assistant.reopen_if_answered(github, issue, at(0.5), config, reader=reader())
    assert chosen == ["de"]


def asked_by_a_maintainer(config, days, *comments):
    """An issue without an analysis whose questions a maintainer asked `days` ago."""
    github = FakeGitHub(
        config, make_issue(body=ENGLISH, labels=("bug", "needs-info"), days_ago=17)
    )
    github.event_store[12] = [
        {
            "event": "labeled",
            "label": {"name": "needs-info"},
            "actor": {"login": "owner", "type": "User"},
            "created_at": at(days),
        }
    ]
    asked = make_comment(7, "owner", "Which version?", days, association="OWNER")
    github.comment_store[12] = [*comments, asked]
    return github


def test_the_language_follows_the_rendering_when_the_reporter_is_reminded(
    config, monkeypatch
):
    chosen = spied(monkeypatch, assistant.sweeps)
    github = asked_by_a_maintainer(config, 16, reporter_comment(6, 16.5))
    issue = github.store[12]
    decision = assistant.sweep_waiting(github, issue, NOW, config.lifecycle, reader())
    assert decision.write()
    assert chosen == ["de"]


def test_a_waiting_issue_that_gets_no_comment_reads_no_rendering(config, monkeypatch):
    chosen = spied(monkeypatch, assistant.sweeps)
    github = asked_by_a_maintainer(config, 5, reporter_comment(6, 5.5))
    issue = github.store[12]
    decision = assistant.sweep_waiting(github, issue, NOW, config.lifecycle, reader())
    assert decision.texts == [] and decision.write() == []
    assert chosen == [] and requests(github) == 0


def readers_of_the_language(monkeypatch, module):
    """The readers that the callers in `module` gave for the language."""
    given = []
    real = assistant.decisions.issue_language

    def language(issue, comments, reader=None, github=None):
        given.append(reader)
        return real(issue, comments, reader, github)

    monkeypatch.setattr(module, "issue_language", language)
    return given


def test_the_closing_of_a_duplicate_reads_the_language_with_the_sweep_s_reader(
    config, monkeypatch
):
    given = readers_of_the_language(monkeypatch, assistant.sweeps)
    github = FakeGitHub(
        config,
        make_issue(7, labels=("bug",)),
        make_issue(labels=("bug", "needs-triage", "possible-duplicate")),
    )
    body = assistant.render_marker("analysis", lang="en", questions=0, duplicate=7)
    github.comment_store[12] = [make_comment(50, "bot", body, 3)]
    taken = reader()
    issue = github.store[12]
    decision = assistant.sweep_duplicate(github, issue, NOW, config.lifecycle, taken)
    assert decision.write() == ["#12: closed as a duplicate of #7."]
    assert given == [taken]


def test_a_reporter_s_again_reads_the_language_with_the_command_s_reader(
    config, monkeypatch
):
    given = readers_of_the_language(monkeypatch, assistant.commands)
    issue = make_issue(
        labels=("bug", "needs-triage", "assistant-muted"), body=BOX_TICKED
    )
    github = FakeGitHub(config, issue)
    comment = make_comment(5, "reporter", "/assistant again", 0)
    github.comment_store[12] = [comment]
    taken = reader()
    plan = assistant.again(github, github.store[12], comment, False, config, taken)
    assert plan.mode == "triage"
    assert given == [taken]


def test_the_language_follows_the_rendering_when_a_fix_is_merged_and_released(
    config, monkeypatch
):
    chosen = spied(monkeypatch, assistant.sweeps)
    github = FakeGitHub(config, make_issue(body=ENGLISH, labels=("bug",)))
    github.comment_store[12] = [reporter_comment()]
    github.pull_store = [make_pull()]
    assistant.mark_fixed(github, NOW, reader=reader())
    assert chosen == ["de"]
    github.release_store = [make_release()]
    github.contained = {(f"{40:040x}", "v1.10.0")}
    github.event_store[12] = [
        {
            "event": "labeled",
            "label": {"name": "fixed-in-next-release"},
            "actor": BOT_USER,
            "created_at": at(0.9),
        }
    ]
    assert assistant.close_released(github, reader=reader()) == [
        "#12: closed, released in v1.10.0."
    ]
    assert chosen == ["de", "de"]


def test_a_sweep_reads_only_the_descriptions_that_name_an_open_issue_of_its_own(config):
    """Not that of a pull request into another branch, nor of one that names only a
    closed issue or an issue of another repository."""
    github = FakeGitHub(
        config, make_issue(labels=("bug",)), make_issue(number=13, state="closed")
    )
    github.pull_store = [
        make_pull(40),
        make_pull(41, base="dev"),
        make_pull(42, fixes=(13,)),
        make_pull(43, fixes=("other/repo#12",)),
    ]
    assistant.mark_fixed(github, NOW, reader=reader())
    read = github.rendering.requests[0]["query"]
    assert "p40:" in read
    assert not any(f"p{number}:" in read for number in (41, 42, 43))


DENIALS = [name for name, text in TEXTS.items() if "denies" in text["rendered"]]


def merged_with(config, name, **issue):
    """Open issue #12, which the merged pull request #40 names in the fixture's
    description `name`, with GitHub's HTML."""
    github = FakeGitHub(config, make_issue(labels=("bug",), **issue))
    github.pull_store = [make_pull(**shown(name))]
    return github


@pytest.mark.parametrize("reading", [RENDERED, CLEANED])
@pytest.mark.parametrize("name", DENIALS)
def test_the_denial_follows_the_rendering_of_the_description(config, name, reading):
    """Also where the page shows a denial that the cleaning of the source drops,
    after a fenced or an escaped `<!--`."""
    github = merged_with(config, name)
    done = assistant.mark_fixed(github, NOW, reader=reader(reading))
    denies = TEXTS[name][reading]["denies"]
    assert ("fixed-in-next-release" in github.labels_of(12)) is not denies
    assert done == (
        ["#12: #40 names it after words against the fix; it stays open."]
        if denies
        else ["#12: fixed by #40; closes with the next release."]
    )
    # The language of the notice of a fix reads the issue in a request of its own.
    assert requests(github) == ((1 + (not denies)) if reading == RENDERED else 0)


def released_by(config, *names):
    """Issue #12, labeled fixed, which the pull requests #40 on name in the fixture's
    descriptions `names`, each merged three days ago and in v1.10.0."""
    github = FakeGitHub(
        config,
        make_issue(labels=("bug", "fixed-in-next-release"), days_ago=10),
    )
    github.pull_store = [
        make_pull(40 + index, days_ago=3, **shown(name))
        for index, name in enumerate(names)
    ]
    github.release_store = [make_release()]
    github.contained = {
        (f"{pull['number']:040x}", "v1.10.0") for pull in github.pull_store
    }
    github.event_store[12] = [
        {
            "event": "labeled",
            "label": {"name": "fixed-in-next-release"},
            "actor": BOT_USER,
            "created_at": at(2),
        }
    ]
    return github


def test_the_release_awaits_and_names_only_the_fixes_that_github_shows(config):
    github = released_by(config, "fix-shown-only", "deny-fence")
    assert assistant.close_released(github, reader=reader()) == [
        "#12: closed, released in v1.10.0."
    ]
    (comment,) = github.posted(12)
    assert "#40" in comment and "#41" not in comment
    # One request for both descriptions, none for the language: the issue has no
    # comment of its reporter, and its text is read in the same request.
    assert requests(github) <= 2
    github = released_by(config, "fix-shown-only", "deny-fence")
    assistant.close_released(github, reader=reader(CLEANED))
    (comment,) = github.posted(12)
    assert "#41" in comment and "#40" not in comment


def test_a_description_without_a_rendering_labels_nothing_and_says_so(config, capsys):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    github.pull_store = [make_pull(body="Fixes #12")]
    github.rendering.failing = lambda aliases, request: SHAPES_FAILED
    notice = (
        "#12: GitHub's rendering of the description of #40 couldn't be read "
        f"({assistant.FAILED}); it stays as it is, and the next sweep reads it again."
    )
    assert assistant.mark_fixed(github, NOW, reader=reader()) == [notice]
    assert f"::notice::{notice}\n" in capsys.readouterr().out
    assert github.writes == []


def test_each_issue_of_a_description_without_a_rendering_says_so(config):
    github = FakeGitHub(
        config, make_issue(labels=("bug",)), make_issue(number=13, labels=("bug",))
    )
    github.pull_store = [make_pull(fixes=(12, 13))]
    github.rendering.failing = lambda aliases, request: SHAPES_FAILED
    done = assistant.mark_fixed(github, NOW, reader=reader())
    assert [line.split(":")[0] for line in done] == ["#12", "#13"]
    assert github.writes == []


def test_a_description_too_large_to_render_counts_as_github_s_link(config, capsys):
    """Its rendering never fits, so waiting for it would keep the issue for good."""
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    github.pull_store = [make_pull(body="Fixes #12" + TOO_LARGE)]
    notice = (
        "#12: the description of #40 is too large to render "
        f"({assistant.ESTIMATED_TOO_LARGE}); GitHub's link counts as the fix."
    )
    done = assistant.mark_fixed(github, NOW, reader=reader())
    assert done[0] == notice
    assert f"::notice::{notice}\n" in capsys.readouterr().out
    assert "add fixed-in-next-release to #12" in github.writes
    # None for the description, one for the language of the issue's comment.
    assert requests(github) == 1


def test_a_fixing_pull_request_without_a_rendering_stays_awaited(config, capsys):
    github = released_by(config, "fix-plain", "deny-visible")
    github.pull_store[1]["body"] += TOO_LARGE
    # The release ships only #40, so the issue waits for #41.
    github.contained = {(f"{40:040x}", "v1.10.0")}
    assert assistant.close_released(github, reader=reader()) == []
    assert github.posted(12) == []
    assert (
        "::notice::#12: GitHub's rendering of the description of #41 couldn't be "
        f"read ({assistant.ESTIMATED_TOO_LARGE}); the release waits for it as a fix.\n"
    ) in capsys.readouterr().out


def test_a_text_without_a_rendering_counts_as_no_words_for_the_language(config, capsys):
    issue = make_issue(body=GERMAN + TOO_LARGE)
    github = FakeGitHub(config, issue)
    assert assistant.issue_language(issue, [], reader(), github) == "en"
    assert (
        "::notice::The language of #12 reads 1 texts without GitHub's rendering as "
        f"no words: {assistant.ESTIMATED_TOO_LARGE}: 1.\n"
    ) in capsys.readouterr().out
    issue = make_issue(body=GERMAN)
    comments = [make_comment(2, "reporter", (ENGLISH + " ") * 3 + TOO_LARGE, 0.5)]
    github = FakeGitHub(config, issue)
    github.comment_store[12] = comments
    assert assistant.issue_language(issue, comments, reader(), github) == "de"
    # On `cleaned`, the source decides.
    assert assistant.issue_language(issue, comments, reader(CLEANED), github) == "en"


def test_on_rendered_only_the_shown_comments_of_the_reporter_choose_the_language(
    config,
):
    """Neither the comment of someone else nor one of the reporter's that GitHub
    shows collapsed counts, however much it says."""
    issue = make_issue(body="")
    comments = [
        make_comment(2, "someone", (ENGLISH + " ") * 3, 0.6),
        make_comment(3, "reporter", GERMAN, 0.5),
        make_comment(
            4, "reporter", (ENGLISH + " ") * 3, 0.4, minimized={"reason": "spam"}
        ),
    ]
    github = FakeGitHub(config, issue)
    github.comment_store[12] = comments
    assert assistant.issue_language(issue, comments, reader(), github) == "de"


def test_the_notice_of_the_language_counts_each_text_left_out(config, capsys):
    issue = make_issue(body=GERMAN + TOO_LARGE)
    comments = [
        make_comment(2, "reporter", GERMAN + TOO_LARGE, 0.5),
        make_comment(3, "reporter", GERMAN + TOO_LARGE, 0.4),
    ]
    github = FakeGitHub(config, issue)
    github.comment_store[12] = comments
    assert assistant.issue_language(issue, comments, reader(), github) == "en"
    assert (
        "::notice::The language of #12 reads 3 texts without GitHub's rendering as "
        f"no words: {assistant.ESTIMATED_TOO_LARGE}: 3.\n"
    ) in capsys.readouterr().out


def test_a_recorded_language_reads_no_rendering(config):
    issue = make_issue(body=GERMAN)
    analysis = make_comment(
        1, "bot", assistant.render_marker("analysis", lang="fr") + "\nBonjour", 1
    )
    github = FakeGitHub(config, issue)
    github.comment_store[12] = [analysis, reporter_comment()]
    assert (
        assistant.issue_language(issue, github.comments(12), reader(), github) == "fr"
    )
    assert requests(github) == 0


def test_a_reader_that_holds_the_renderings_needs_no_github(config):
    issue = make_issue(**shown("language-shown-only"))
    github = FakeGitHub(config, issue)
    taken = reader()
    taken.read_issues(github, [issue])
    assert assistant.issue_language(issue, [], taken) == "de"
    assert requests(github) == 1


def test_on_cleaned_every_comment_of_the_reporter_counts_and_on_rendered_the_first_99(
    config,
):
    issue = make_issue(body="")
    comments = [make_comment(index, "someone", "x", 1) for index in range(1, 120)]
    comments.append(make_comment(120, "reporter", GERMAN, 0.5))
    github = FakeGitHub(config, issue)
    github.comment_store[12] = comments
    assert assistant.issue_language(issue, comments, reader(CLEANED), github) == "de"
    assert requests(github) == 0
    assert assistant.issue_language(issue, comments, reader(), github) == "en"


def test_a_text_read_twice_in_one_command_keeps_the_places_of_its_comments(
    config, capsys
):
    """What a read holds is read no more, and stays in the list as a text that isn't
    asked for, so that a comment after it keeps its place in its window."""
    issue = make_issue(body=ENGLISH)
    comments = [reporter_comment(2), make_comment(3, "someone", GERMAN, 0.4)]
    github = FakeGitHub(config, issue)
    github.comment_store[12] = comments
    taken = reader()
    assert assistant.issue_language(issue, comments, taken, github) == "de"
    assert requests(github) == 1
    assert assistant.issue_language(issue, comments, taken, github) == "de"
    assert requests(github) == 1
    # The comment of someone else, after the reporter's: its cursor, then its window.
    taken.read(github, assistant.issue_texts(REPOSITORY, issue, comments))
    assert requests(github) == 3
    assert taken.comment(12, comments[1]) == GERMAN
    assert not taken.renderings.reasons
    taken.notice()
    assert "Texts left out: 0." in capsys.readouterr().out


def test_the_corrections_count_the_area_of_the_rendered_form(decided):
    """A label that the form chose, as GitHub shows it, is no choice of the AI, and
    its removal no correction of one."""
    issue = make_issue(**shown("form-shown-only"), labels=())
    events = [
        {
            "event": "labeled",
            "label": {"name": "docs"},
            "actor": BOT_USER,
            "created_at": at(0.9),
        },
        {
            "event": "unlabeled",
            "label": {"name": "docs"},
            "actor": {"login": "owner", "type": "User"},
            "created_at": at(0.8),
        },
    ]
    activity = assistant.Activity(assistant.moment(at(5)), {12: []}, {12: issue})
    github = FakeGitHub(decided, issue)
    for reading, labeled in ((RENDERED, 0), (CLEANED, 1)):
        taken = reader(reading)
        taken.read_issues(github, [issue])
        found = assistant.corrected_labels(decided, activity, 12, at_(1), events, taken)
        assert (found.labeled, len(found.removed)) == (labeled, labeled), reading


def label_event(kind, name, actor, days_ago):
    return {
        "event": kind,
        "label": {"name": name},
        "actor": actor,
        "created_at": at(days_ago),
    }


def test_the_corrections_count_the_labels_at_the_bounds_of_their_periods(decided):
    """A label of the assistant at the very moment of the activity counts, and so
    does its removal at the end of CORRECTION_PERIOD; a maintainer's label at the
    first analysis and at the end of ADDITION_PERIOD; a removal before the label of
    the assistant undoes none of it."""
    issue = make_issue(body="", labels=())
    owner = {"login": "owner", "type": "User"}
    events = [
        label_event("labeled", "bug", BOT_USER, 20),
        label_event("labeled", "docs", owner, 9),
        label_event("unlabeled", "area: games", owner, 8),
        label_event("labeled", "area: games", BOT_USER, 7),
        label_event("unlabeled", "bug", owner, 6),
        label_event("labeled", "security", owner, 2),
    ]
    activity = assistant.Activity(at_(20), {12: []}, {12: issue})
    found = assistant.corrected_labels(
        decided, activity, 12, at_(9), events, reader(CLEANED)
    )
    assert found == assistant.Corrections(
        2,
        (assistant.Correction(12, "bug", True, "owner", at_(6)),),
        (
            assistant.Correction(12, "docs", False, "owner", at_(9)),
            assistant.Correction(12, "security", False, "owner", at_(2)),
        ),
        1,
        1,
    )


def test_the_corrections_skip_only_the_labels_of_an_issue_whose_rendering_is_left_out(
    decided, capsys
):
    issue = make_issue(body=BUG_BODY + TOO_LARGE)
    events = [
        {
            "event": "labeled",
            "label": {"name": "area: games"},
            "actor": BOT_USER,
            "created_at": at(0.9),
        }
    ]
    activity = assistant.Activity(assistant.moment(at(5)), {12: []}, {12: issue})
    github = FakeGitHub(decided, issue)
    taken = reader()
    taken.read_issues(github, [issue])
    found = assistant.corrected_labels(decided, activity, 12, at_(1), events, taken)
    assert found == assistant.Corrections(0, (), (), 1, 1)
    assert (
        "::notice::#12: GitHub's rendering of its text couldn't be read "
        f"({assistant.ESTIMATED_TOO_LARGE}), so the corrections of its labels don't "
        "count.\n"
    ) in capsys.readouterr().out


def test_the_corrections_of_an_analysis_ask_for_no_more_renderings(decided):
    """The context step reads the issue and its window before the corrections, which
    take their forms from those renderings."""
    issue = make_issue(**shown("form-shown-only"))
    other = make_issue(13, **shown("form-visible"))
    github = FakeGitHub(decided, issue, other)
    github.comment_store[13] = [
        make_comment(1, "bot", assistant.render_marker("analysis"), 2)
    ]
    taken = reader()
    taken.read(github, assistant.issue_texts(REPOSITORY, issue, []))
    taken.read_issues(github, [other])
    asked = requests(github)
    assistant.render_learned(github, decided, issue, [], [other], taken)
    assert requests(github) == asked


def analyzed_issues(count):
    """An activity of `count` issues, each with an analysis, and their store."""
    issues = {
        number: make_issue(number, body=BUG_BODY) for number in range(1, count + 1)
    }
    comments = {
        number: [make_comment(number, "bot", assistant.render_marker("analysis"), 1)]
        for number in issues
    }
    return issues, assistant.Activity(at_(5), comments, issues)


def many_comments(count, reporter):
    """`count` comments, those at the places that `reporter` picks by the
    reporter."""
    return [
        make_comment(
            index + 1, "reporter" if reporter(index) else "someone", ENGLISH, 0.5
        )
        for index in range(count)
    ]


LANGUAGE_COSTS = {
    "no comment": ([], 1),
    "10 comments, every third the reporter's": (
        many_comments(10, lambda index: index % 3 == 2),
        2,
    ),
    "2,500 comments, every other the reporter's": (
        many_comments(2500, lambda index: index % 2),
        2,
    ),
    "2,500 comments, the first 40 the reporter's": (
        many_comments(2500, lambda index: index < 40),
        1,
    ),
}


@pytest.mark.parametrize("case", LANGUAGE_COSTS)
def test_the_language_reads_its_renderings_in_one_or_two_requests(config, case):
    comments, cost = LANGUAGE_COSTS[case]
    issue = make_issue(body=ENGLISH)
    github = FakeGitHub(config, issue)
    github.comment_store[12] = comments
    assistant.issue_language(issue, comments, reader(), github)
    assert requests(github) == cost
    assistant.issue_language(issue, comments, reader(CLEANED), github)
    assert requests(github) == cost


@pytest.mark.parametrize(("count", "cost"), [(100, 1), (250, 3)])
def test_the_descriptions_of_a_sweep_go_a_hundred_to_a_request(config, count, cost):
    github = FakeGitHub(config)
    github.pull_store = [make_pull(number) for number in range(1, count + 1)]
    taken = reader()
    taken.read_pulls(github, github.pull_store)
    assert requests(github) == cost
    assert len(taken.renderings.html) == count


def test_the_digest_reads_the_bodies_of_its_corrections_in_one_request(decided):
    issues, activity = analyzed_issues(100)
    github = FakeGitHub(decided, *issues.values())
    found = assistant.corrections(github, decided, activity, reader())
    assert found.read == 100 and requests(github) == 1
    github = FakeGitHub(decided, *issues.values())
    assistant.corrections(github, decided, activity, reader(CLEANED))
    assert requests(github) == 0


def test_the_digest_reads_its_bodies_after_a_sweep_that_used_up_its_limits(
    monkeypatch, tmp_path, sample_root, config
):
    """The sweep and the digest read with readers of their own: what the sweep used
    up leaves the digest its limits."""
    readers = {}

    def sweep(github, now, releases, lifecycle, reader):
        readers["sweep"] = reader
        reader.limits = dataclasses.replace(reader.limits, requests=0)
        return []

    def report(github, config, now, event, reader):
        readers["digest"] = reader
        return [], ""

    monkeypatch.setattr(assistant.cli, "sweep", sweep)
    monkeypatch.setattr(assistant.cli, "report", report)
    code, _, _ = run_main(
        monkeypatch, tmp_path, sample_root, FakeGitHub(config), "sweep"
    )
    assert code == 0
    assert readers["sweep"] is not readers["digest"]
    assert readers["digest"].reading == RENDERED
    assert readers["digest"].limits == assistant.DECISION_RENDERING_LIMITS


@pytest.mark.parametrize(("given", "asked"), [("", 1), (RENDERED, 1), (CLEANED, 0)])
def test_the_event_job_reads_the_renderings_of_its_reading(
    monkeypatch, tmp_path, sample_root, config, given, asked, capsys
):
    issue = make_issue(**shown("form-bug"), labels=())
    github = FakeGitHub(config, issue)
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps(event("opened", issue)), encoding="utf-8")
    code, outputs, _ = run_main(
        monkeypatch,
        tmp_path,
        sample_root,
        github,
        "event",
        GITHUB_EVENT_NAME="issues",
        GITHUB_EVENT_PATH=str(payload),
        READING=given,
    )
    assert (code, outputs) == (0, "issue=12\nmode=triage\nattachments=false\n")
    assert "add area: cards to #12" in github.writes
    assert requests(github) == asked
    assert ("::notice::Renderings of GitHub: 1 read" in capsys.readouterr().out) is (
        asked == 1
    )


@pytest.mark.parametrize(("given", "asked"), [(RENDERED, 1), (CLEANED, 0)])
def test_the_sweep_reads_the_renderings_of_its_reading(
    monkeypatch, tmp_path, sample_root, config, given, asked
):
    github = merged_with(config, "deny-shown-only")
    code, _, summary = run_main(
        monkeypatch, tmp_path, sample_root, github, "sweep", READING=given
    )
    assert code == 0
    assert ("names it after words against the fix" in summary) is (given == RENDERED)
    assert requests(github) == asked


def test_the_converter_gives_no_decision_a_word_that_github_hides():
    """Over the texts of the fixtures of the converter that hold GitHub's HTML: no
    word that the page hides is an answer of a form that could choose an area."""
    for path in sorted(Path(__file__).with_name("fixtures").glob("*.json")):
        found = json.loads(path.read_text("utf-8"))
        texts = found.get("texts") if isinstance(found, dict) else None
        for text in texts or []:
            if not isinstance(text, dict) or not text.get("github hides"):
                continue
            if "html" not in text:
                continue
            converted = assistant.markdown_of(text["html"], text["text"], False)
            seen = assistant.Visible()(converted.text)
            # Each row as the answer of the area field.
            answers = {
                answer
                for row in seen.splitlines()
                for answer in assistant.form_fields("### Area\n\n" + row + "\n")
                .get("Area", "")
                .split(", ")
            }
            for word in text["github hides"]:
                assert word not in answers, (path.name, word)


LOCKING = assistant.Lifecycle(lock_closed_after_days=90)


def busy(config, fixed, locks):
    """A busy sweep: `fixed` open German issues from #100 on, each labeled fixed
    and fixed by a pull request from #500 on merged 20 days ago, outside the
    lookback of the merges, and in v1.10.0; and `locks` German issues from #300 on,
    closed 91 days ago, which LOCKING locks."""
    issues = [
        make_issue(
            100 + index,
            body=GERMAN,
            labels=("bug", "fixed-in-next-release"),
            days_ago=30,
        )
        for index in range(fixed)
    ] + [
        make_issue(
            300 + index,
            body=GERMAN,
            labels=("bug",),
            state="closed",
            days_ago=101,
            closed_at=at(91),
        )
        for index in range(locks)
    ]
    github = FakeGitHub(config, *issues)
    github.pull_store = [
        make_pull(500 + index, fixes=(100 + index,), days_ago=20)
        for index in range(fixed)
    ]
    github.release_store = [make_release()]
    github.contained = {
        (f"{pull['number']:040x}", "v1.10.0") for pull in github.pull_store
    }
    for index in range(fixed):
        github.event_store[100 + index] = [
            {
                "event": "labeled",
                "label": {"name": "fixed-in-next-release"},
                "actor": BOT_USER,
                "created_at": at(20),
            }
        ]
    return github


def released_in_german(github, number, pull):
    return github.posted(number) == [
        assistant.render_released("reporter", make_release(), [pull], "de", LOCKING)
    ]


def locked_in_german(github, number):
    return github.store[number]["locked"] and github.posted(number) == [
        assistant.render_locked("de", LOCKING)
    ]


def test_a_busy_sweep_gives_every_later_issue_its_language(config):
    """Each step reads the texts of the language of all its comments in one go, a
    hundred to a request, before its first comment: with one request for each, the
    limits of the sweep ran out after 60, and the later comments came in English
    for good."""
    github = busy(config, 40, 25)
    taken = reader()
    done = assistant.sweep(github, NOW, lifecycle=LOCKING, reader=taken)
    assert len(done) == 65
    assert all(
        released_in_german(github, 100 + index, 500 + index) for index in range(40)
    )
    assert all(locked_in_german(github, 300 + index) for index in range(25))
    assert taken.renderings.stopped is None and not taken.renderings.reasons
    # The descriptions, the language of the releases and that of the locks.
    assert requests(github) == 3


def test_a_busy_sweep_reads_every_description(config):
    """The descriptions of the fixes of all the released issues go in one read, so
    that the denial of the last issue counts too: with a request for each issue,
    the last 40 of 100 were left out and counted as fixes."""
    github = busy(config, 99, 0)
    github.store[12] = make_issue(labels=("bug", "fixed-in-next-release"), days_ago=30)
    github.event_store[12] = github.event_store[100]
    github.pull_store += [
        make_pull(40, days_ago=20, **shown("fix-shown-only")),
        make_pull(41, days_ago=20, **shown("deny-fence")),
    ]
    github.contained |= {(f"{40:040x}", "v1.10.0"), (f"{41:040x}", "v1.10.0")}
    taken = reader()
    done = assistant.sweep(github, NOW, lifecycle=LOCKING, reader=taken)
    # Issue #12 is the last of the open issues, after the other 99.
    assert done[-1] == "#12: closed, released in v1.10.0."
    (comment,) = github.posted(12)
    assert "#40" in comment and "#41" not in comment
    assert len(done) == 100 and not taken.renderings.reasons
    assert requests(github) == 3


def test_a_failed_request_of_a_step_still_gives_every_comment_its_language(config):
    """A request that fails is split in halves, so one failure of the read of a
    step gives no comment of it English."""
    github = busy(config, 0, 25)
    failed = []

    def failing(aliases, request):
        if len(aliases) > 1 and not failed:
            failed.append(aliases)
            return SHAPES_FAILED
        return None

    github.rendering.failing = failing
    taken = reader()
    assistant.sweep(github, NOW, lifecycle=LOCKING, reader=taken)
    assert failed
    assert all(locked_in_german(github, 300 + index) for index in range(25))
    assert not taken.renderings.reasons
    # The failed request and its halves.
    assert requests(github) == 3


# The box of the opt-out
#
# On `rendered` the box follows GitHub's rendering of the text, read by number, as the
# AI reads it; a text whose rendering can't be read counts as the box ticked; on
# `cleaned` it reads the source, as before. Each text of WIRING has GitHub's HTML of
# another visible text: a decision that follows the rendering and one that reads the
# source give different answers.

STARTER_OPTIONS = ("Don't let the AI assistant read this issue.",)
WIRING = {case["id"]: case for case in OPT_OUT_RENDERED if case["id"].startswith("x")}
# The source unticked and the page ticked, and the reverse.
PAGE_TICKED, PAGE_UNTICKED = WIRING["x01"], WIRING["x02"]
UNREAD_NOTE = (
    "GitHub's rendering of #12 couldn't be read ({reason}), so the box 'Automated "
    "analysis' counts as ticked: muted on #12 (assistant-muted), no AI run; "
    "/assistant again of the reporter or /assistant unmute ends it."
)


@pytest.fixture
def boxed(decided):
    """The settings with the words of the box of the starter forms."""
    return dataclasses.replace(decided, opt_out_options=STARTER_OPTIONS)


def on_page(case, number=12, **item):
    """An issue whose text and rendering are those of the case."""
    return make_issue(number, body=case["text"], body_html=case["html"], **item)


def kept_out_on(case, reading):
    """Whether the AI stays out of a text of WIRING on the reading."""
    if reading == RENDERED:
        return case["page"] == "ticked"
    return "[X]" in case["text"]


def muted(github):
    return assistant.MUTED in github.labels_of(12)


@pytest.mark.parametrize("reading", [RENDERED, CLEANED])
@pytest.mark.parametrize("case", WIRING.values(), ids=WIRING)
def test_the_box_follows_github_s_rendering_when_an_issue_is_opened(
    boxed, case, reading
):
    """One request reads the rendering for the area label, the owners and the box."""
    issue = on_page(case, labels=())
    github = FakeGitHub(boxed, issue)
    plan = assistant.handle_event(
        github, "issues", event("opened", issue), boxed, reader=reader(reading)
    )
    assert muted(github) == (plan.mode == "none") == kept_out_on(case, reading)
    assert requests(github) == (reading == RENDERED)
    assert not github.comment_store.get(12)


@pytest.mark.parametrize("reading", [RENDERED, CLEANED])
def test_a_click_follows_the_rendering_of_the_text_as_it_is_now(boxed, reading):
    """GitHub keeps no rendering of the text before the edit, which is read from its
    source: only the text as it is now has one."""
    github = FakeGitHub(boxed, make_issue(body=BOX_UNTICKED))
    changes = github.edit(12, "reporter", body=PAGE_TICKED["text"] + "\nEdited.")
    github.rendering.html[PAGE_TICKED["text"] + "\nEdited."] = PAGE_TICKED["html"]
    payload = event("edited", github.issue(12), "reporter", changes=changes)
    plan = assistant.handle_event(
        github, "issues", payload, boxed, reader=reader(reading)
    )
    assert muted(github) == (reading == RENDERED)
    assert requests(github) == (reading == RENDERED)
    if reading == RENDERED:
        assert plan.notes[0].startswith("The reporter ticked the box")


def test_two_quick_edits_of_the_reporter_mute_nothing(boxed, capsys):
    """The text changed again before each read: the event of the later edit decides,
    with this text as the one before it."""
    github = FakeGitHub(boxed, make_issue(body=BOX_UNTICKED))
    changes = github.edit(12, "reporter", body=BOX_UNTICKED + "\nFirst.")
    payload = event("edited", github.issue(12), "reporter", changes=changes)
    github.store[12]["body"] = BOX_UNTICKED + "\nSecond."
    real = github.issue
    github.issue = lambda number: {**real(number), "body": BOX_UNTICKED + "\nThird."}
    taken = reader()
    plan = assistant.handle_event(github, "issues", payload, boxed, reader=taken)
    assert set(taken.renderings.reasons.values()) == {assistant.CHANGED}
    assert requests(github) == 2
    assert not muted(github) and not github.comment_store.get(12)
    assert plan.notes == ["Edit without a pending question."]
    assert "couldn't be read" not in capsys.readouterr().out


def test_a_click_whose_rendering_can_t_be_read_mutes_with_its_comment(boxed, capsys):
    github = FakeGitHub(boxed, make_issue(body=BOX_UNTICKED))
    changes = github.edit(12, "reporter", body=BOX_UNTICKED + TOO_LARGE)
    payload = event("edited", github.issue(12), "reporter", changes=changes)
    plan = assistant.handle_event(github, "issues", payload, boxed, reader=reader())
    note = UNREAD_NOTE.format(reason=assistant.ESTIMATED_TOO_LARGE)
    # The rows below the box are rows of its field: a click, which answers nothing.
    assert plan.notes == [note]
    assert muted(github) and requests(github) == 0
    assert [assistant.kind_of(item) for item in github.comment_store[12]] == ["unread"]
    assert f"::notice::{note}" in capsys.readouterr().out
    # A second such edit mutes again, and the reporter hears it once.
    github.remove_label(12, assistant.MUTED)
    changes = github.edit(12, "reporter", body=BOX_UNTICKED + TOO_LARGE + "x")
    payload = event("edited", github.issue(12), "reporter", changes=changes)
    assistant.handle_event(github, "issues", payload, boxed, reader=reader())
    assert muted(github) and len(github.comment_store[12]) == 1


def unreadable(github, case):
    """The rendering of #12 can't be read for the reason of the case; the reason."""
    if case == "a null answer":
        github.rendering.issues.clear()
        github.hold_renderings = lambda fake: None
        return assistant.NULL_ANSWER
    if case == "a failed request":
        github.rendering.failing = lambda aliases, request: SHAPES_FAILED
        return assistant.FAILED
    if case == "a text that kept changing":
        github.store[12]["body"] += "\nEdited."
        real = github.issue
        github.issue = lambda number: {**real(number), "body": BUG_BODY + "\nAgain."}
        return assistant.CHANGED
    return assistant.ESTIMATED_TOO_LARGE


def test_a_german_reporter_reads_in_german_that_the_page_can_t_be_read(boxed):
    """The issue has no words that could be read, so the language is that of the
    assistant's comments on it, such as of a run that a maintainer started before."""
    github = FakeGitHub(boxed, make_issue(body=BOX_UNTICKED))
    marker = assistant.render_marker("analysis", lang="de", questions=0)
    github.comment_store[12] = [make_comment(1, "bot", marker, 1)]
    changes = github.edit(12, "reporter", body=BOX_UNTICKED + TOO_LARGE)
    payload = event("edited", github.issue(12), "reporter", changes=changes)
    assistant.handle_event(github, "issues", payload, boxed, reader=reader())
    assert "ließ sich nicht lesen" in github.posted(12)[0]


UNREADABLE = [
    "above the cap",
    "a null answer",
    "a failed request",
    "a text that kept changing",
]


@pytest.mark.parametrize("case", UNREADABLE)
def test_an_issue_whose_rendering_can_t_be_read_counts_as_kept_out(boxed, case, capsys):
    """It mutes with its notice and the comment, the backlog leaves the issue out and
    opted_out is true; the note and the notice name the reason, never a word."""
    issue = make_issue(body=BUG_BODY + (TOO_LARGE if case == "above the cap" else ""))
    github = FakeGitHub(boxed, dict(issue))
    reason = unreadable(github, case)
    plan = assistant.handle_event(
        github, "issues", event("opened", issue), boxed, reader=reader()
    )
    note = UNREAD_NOTE.format(reason=reason)
    assert (plan.mode, plan.notes) == ("none", [note])
    assert f"::notice::{note}" in capsys.readouterr().out
    (comment,) = github.comment_store[12]
    assert assistant.kind_of(comment) == "unread" and "@reporter" in comment["body"]
    assert "/assistant again" in comment["body"]
    assert assistant.opted_out(github.issue(12), boxed, reader_of_now(github, issue))
    github = FakeGitHub(boxed, dict(issue))
    unreadable(github, case)
    # The list of the backlog holds the text as it was before an edit.
    github.every_open_issue = lambda: [dict(issue)]
    plan = assistant.handle_event(
        github,
        "workflow_dispatch",
        {"inputs": {"issue": "0", "mode": "backlog"}, "sender": {"login": "owner"}},
        boxed,
        "owner",
        reader=reader(),
    )
    assert plan.backlog == []
    assert f"Left out, its rendering couldn't be read ({reason}): #12." in plan.notes
    assert plan.notes[-2].startswith("An issue left out because its rendering")


def test_an_issue_with_a_long_log_in_a_fence_with_a_language_is_analyzed(boxed):
    """A log of the largest length that GitHub takes, in a fence with a language,
    keeps the AI from no issue: it is no text too large to render."""
    log = "2026-12-01 10:00:00 ERROR (MainThread) [demo] KeyError: 'value'\n"
    body = f"{BUG_BODY}\n\n```text\n"
    body += log * ((65_536 - len(body) - 4) // len(log)) + "```\n"
    issue = make_issue(body=body)
    github = FakeGitHub(boxed, dict(issue))
    plan = assistant.handle_event(
        github, "issues", event("opened", issue), boxed, reader=reader()
    )
    assert plan.mode == "triage" and not muted(github)
    assert not github.comment_store.get(12)


def reader_of_now(github, issue):
    """A reader that read the rendering of the issue as the event job does."""
    taken = reader()
    assistant.read_now(github, issue, taken)
    return taken


@pytest.mark.parametrize("action", ["opened", "edited"])
def test_a_request_of_the_box_that_fails_once_goes_once_more(boxed, action):
    """A failed request of the rendering at the opening or at an edit goes once more
    (#598), so that a one-off failure mutes nothing."""
    github = FakeGitHub(boxed, make_issue(body=BOX_UNTICKED))
    failures = [SHAPES_FAILED]
    github.rendering.failing = lambda aliases, request: (
        failures.pop() if failures else None
    )
    changes = {}
    if action == "edited":
        changes = github.edit(12, "reporter", body=BOX_UNTICKED + "\nMore.")
    payload = event(action, github.issue(12), "reporter", changes=changes)
    taken = reader()
    assistant.handle_event(github, "issues", payload, boxed, reader=taken)
    assert requests(github) == 2 and not taken.renderings.reasons
    assert not muted(github) and not github.comment_store.get(12)


def test_a_maintainer_s_issue_whose_rendering_can_t_be_read_gets_no_comment(boxed):
    """It is muted on the safe side, but no one is told: a maintainer's issue gets no
    analysis anyway."""
    issue = make_issue(body=BUG_BODY + TOO_LARGE, author="owner", association="OWNER")
    github = FakeGitHub(boxed, dict(issue))
    plan = assistant.handle_event(
        github, "issues", event("opened", issue, "owner"), boxed, reader=reader()
    )
    assert plan.notes == [UNREAD_NOTE.format(reason=assistant.ESTIMATED_TOO_LARGE)]
    assert muted(github) and not github.comment_store.get(12)


def test_the_note_of_an_unread_rendering_names_the_box_of_the_settings(boxed):
    named = dataclasses.replace(boxed, opt_out_field="Ohne KI")
    issue = make_issue(body=BUG_BODY + TOO_LARGE)
    plan = assistant.handle_event(
        FakeGitHub(named, dict(issue)),
        "issues",
        event("opened", issue),
        named,
        reader=reader(),
    )
    note = UNREAD_NOTE.format(reason=assistant.ESTIMATED_TOO_LARGE)
    assert plan.notes == [note.replace("Automated analysis", "Ohne KI")]


def test_the_reporter_ends_a_mute_of_an_unread_rendering(boxed):
    """An issue without the field, muted since its rendering couldn't be read: the
    reporter's /assistant again ends it, once its page can be read, while it waits
    for triage; their own mute is the reporter's to end."""
    issue = make_issue(body=BUG_BODY + TOO_LARGE)
    github = FakeGitHub(boxed, dict(issue))
    assistant.handle_event(
        github, "issues", event("opened", issue), boxed, reader=reader()
    )
    assert muted(github)
    github.store[12]["body"] = BUG_BODY
    comment = make_comment(5, "reporter", "/assistant again", 0, "NONE")
    github.comment_store[12].append(comment)
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), "reporter", comment),
        boxed,
        reader=reader(),
    )
    assert plan.mode == "triage" and not muted(github)
    assert assistant.kind_of(github.comment_store[12][-1]) == "let-in"


@pytest.mark.parametrize("reading", [RENDERED, CLEANED])
def test_the_reporter_s_again_ends_a_mute_whose_box_the_rendering_offers(
    boxed, reading
):
    """The source offers no box and its page does: on `rendered` the mute is the
    reporter's to end, in one request with the texts of the language."""
    github = FakeGitHub(
        boxed,
        make_issue(body=BUG_BODY, labels=("bug", "needs-triage", assistant.MUTED)),
    )
    github.rendering.html[BUG_BODY] = BOX_TICKED_HTML
    github.comment_store[12] = []
    comment = make_comment(5, "reporter", "/assistant again", 0, "NONE")
    github.comment_store[12].append(comment)
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), "reporter", comment),
        boxed,
        reader=reader(reading),
    )
    assert (plan.mode == "triage") == (reading == RENDERED) != muted(github)
    assert requests(github) == (reading == RENDERED)


@pytest.mark.parametrize("reading", [RENDERED, CLEANED])
def test_the_backlog_reads_the_box_from_its_renderings_a_hundred_to_a_request(
    boxed, reading
):
    issues = [make_issue(number, body=BUG_BODY) for number in range(1, 151)]
    issues[2] = on_page(PAGE_TICKED, 3)
    issues[3] = on_page(PAGE_UNTICKED, 4)
    github = FakeGitHub(dataclasses.replace(boxed, backlog_per_run=200), *issues)
    payload = {
        "inputs": {"issue": "0", "mode": "backlog"},
        "sender": {"login": "owner"},
    }
    many = dataclasses.replace(boxed, backlog_per_run=200)
    plan = assistant.handle_event(
        github, "workflow_dispatch", payload, many, "owner", reader=reader(reading)
    )
    left = 3 if reading == RENDERED else 4
    assert left not in plan.backlog and len(plan.backlog) == 149
    assert requests(github) == (2 if reading == RENDERED else 0)
    github = FakeGitHub(boxed, *issues)
    few = dataclasses.replace(boxed, backlog_per_run=5)
    plan = assistant.handle_event(
        github, "workflow_dispatch", payload, few, "owner", reader=reader(reading)
    )
    assert plan.backlog == ([1, 2, 4, 5, 6] if reading == RENDERED else [1, 2, 3, 5, 6])
    assert requests(github) == (reading == RENDERED)


@pytest.mark.parametrize("reading", [RENDERED, CLEANED])
def test_the_call_of_the_backlog_reads_the_box_of_its_issue_once(boxed, reading):
    github = FakeGitHub(boxed, on_page(PAGE_TICKED, labels=("bug",)))
    payload = {
        "inputs": {"issue": "0", "mode": "backlog"},
        "sender": {"login": "owner"},
    }
    plan = assistant.handle_event(
        github, "workflow_dispatch", payload, boxed, "owner", 12, reader(reading)
    )
    assert (plan.mode == "none") == (reading == RENDERED)
    assert requests(github) == (reading == RENDERED)


@pytest.mark.usefixtures("root")
@pytest.mark.parametrize("reading", [RENDERED, CLEANED])
def test_a_muted_issue_whose_page_shows_the_box_ticked_stays_out_of_the_context(
    boxed, reading
):
    """Read with the other texts, without a request of its own; a muted issue whose
    page shows no ticked box is read for another issue."""
    labels = ("bug", assistant.MUTED)
    github = FakeGitHub(
        boxed,
        make_issue(body=BUG_BODY, labels=("bug",)),
        on_page(PAGE_TICKED, 20, labels=labels),
        on_page(PAGE_UNTICKED, 21, labels=labels),
    )
    assistant.write_context(github, 12, "triage", boxed, reading=reading)
    lines = (boxed.root / assistant.CONTEXT / "issues.jsonl").read_text("utf-8")
    numbers = [json.loads(line)["number"] for line in lines.splitlines()]
    assert numbers == ([21] if reading == RENDERED else [20])
    assert requests(github) == (2 if reading == RENDERED else 0)


@pytest.mark.usefixtures("root")
@pytest.mark.parametrize("reading", [RENDERED, CLEANED])
def test_a_muted_issue_of_a_related_repository_follows_its_page_too(boxed, reading):
    server = "owner/server"
    config = dataclasses.replace(boxed, related_repositories=(server,))
    labels = ("bug", assistant.MUTED)
    found = [
        on_page(PAGE_TICKED, 31, labels=labels),
        on_page(PAGE_UNTICKED, 32, labels=labels),
    ]
    github = FakeGitHub(
        config,
        make_issue(title="Live card stays empty", body="TypeError: x is undefined"),
    )
    github.sibling_store[server] = FakeGitHub(config, *found, repository=server)
    query = "is:issue (typeerror OR live OR card OR stays OR empty)"
    github.sibling_store[server].search_store[f"repo:{server} {query}"] = found
    assistant.write_context(github, 12, "triage", config, reading=reading)
    lines = (config.root / assistant.CONTEXT / "related-issues.jsonl").read_text(
        "utf-8"
    )
    numbers = [json.loads(line)["number"] for line in lines.splitlines()]
    assert numbers == ([32] if reading == RENDERED else [31])
