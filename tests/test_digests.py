"""The digest, the numbers of the quality, the candidates and the issue of the digest."""

import dataclasses
import json
import re
from datetime import UTC, datetime, timedelta

import pytest

import issue_assistant as assistant
from scenes import (
    CUSTOM,
    OWNER,
    SERVER,
    digest_github,
    labeling,
    notice,
    offering,
    private,
    rated,
    read_lines,
    related,
    said,
    waiting,
    with_server,
)
from support import (
    BOT_USER,
    NOW,
    REPOSITORY,
    WEB,
    FakeGitHub,
    at,
    event,
    make_answer,
    make_comment,
    make_issue,
    replace_everywhere,
    run_main,
)


def helper_bot(comment_id, days_ago):
    """A comment of another bot, which GitHub counts among the maintainers."""
    comment = make_comment(comment_id, "helper[bot]", "Deployed.", days_ago, "MEMBER")
    comment["user"]["type"] = "Bot"
    return comment


def test_only_a_person_s_comment_after_the_duplicate_notice_objects():
    """A comment before the notice or at its moment, and one of a bot, object to
    nothing; a maintainer's answer ends the objection."""
    before = said(1, "someone", 4)
    at_notice = said(3, "someone", 3)
    assert assistant.objected([before, notice(2, 3, duplicate=7), at_notice]) is None
    later = said(4, "someone", 2)
    assert assistant.objected([notice(2, 3, duplicate=7), helper_bot(5, 2.5)]) is None
    assert assistant.objected(
        [notice(2, 3, duplicate=7), later, helper_bot(5, 1)]
    ) == assistant.moment(at(2))
    assert (
        assistant.objected(
            [notice(2, 3, duplicate=7), later, said(6, "owner", 1, "OWNER")]
        )
        is None
    )


def test_the_reporter_answered_a_maintainer_past_the_comments_of_bots():
    issue = make_issue()
    asked = said(1, "owner", 3, "OWNER")
    answer = said(3, "reporter", 1)
    assert assistant.reporter_answered(issue, [asked, helper_bot(2, 2), answer]) == (
        assistant.moment(at(1))
    )
    assert assistant.reporter_answered(issue, [asked, answer, helper_bot(4, 0.5)]) == (
        assistant.moment(at(1))
    )


def test_the_reporter_wrote_after_the_last_closing_of_its_kind():
    """The comment at the moment of the closing and those of bots count for
    nothing; a closing of another kind, or none, leaves nothing to wait for."""
    issue = make_issue()
    closing = make_comment(
        1, "bot", assistant.render_marker("closed-duplicate", lang="en"), 3
    )
    wrote = said(3, "reporter", 2)
    assert assistant.wrote_after_closing(issue, [], "closed-duplicate") is None
    assert assistant.wrote_after_closing(issue, [closing, wrote], "released") is None
    assert assistant.wrote_after_closing(
        issue,
        [closing, said(2, "reporter", 3), wrote, helper_bot(4, 1)],
        "closed-duplicate",
    ) == assistant.moment(at(2))


def outcomes_of(issues, comments):
    """The activity of the issues, each with its comments by its number."""
    return assistant.Activity(
        NOW - assistant.FEEDBACK_PERIOD,
        comments,
        {issue["number"]: issue for issue in issues},
    )


def test_the_outcomes_of_duplicate_notices_count_each_issue_once():
    """An issue closed for another reason, a comment before the notice or at its
    moment, and a comment of a bot object to nothing."""
    issues = [
        make_issue(1, state="closed", state_reason="duplicate"),
        make_issue(2, state="closed", state_reason="duplicate"),
        make_issue(3, labels=("bug", "possible-duplicate")),
        make_issue(4, labels=("bug", "possible-duplicate")),
        make_issue(5, labels=("bug",)),
        make_issue(6, labels=("bug",)),
        make_issue(7, state="closed", state_reason="completed"),
        make_issue(8, labels=("bug",)),
        make_issue(9, labels=("bug",)),
        make_issue(10, labels=("bug",)),
    ]
    comments = {number: [notice(number, 3, duplicate=11)] for number in range(1, 11)}
    comments[5].append(said(50, "reporter", 2))
    comments[6].append(said(60, "someone", 1))
    comments[8].insert(0, said(80, "reporter", 4))
    comments[9].append(said(90, "reporter", 3))
    comments[10].append(make_comment(100, "bot", "Deployed to the preview.", 2))
    assert assistant.duplicate_outcomes(outcomes_of(issues, comments)) == (
        "10: closed 2, objected to 2, kept open otherwise 4, waiting 2"
    )


def test_the_outcomes_of_questions_count_each_issue_once():
    """Only a comment of the reporter after the question answers it."""
    closing = assistant.render_marker("closed-unanswered", lang="en")
    issues = [make_issue(number, labels=("bug",)) for number in range(1, 9)]
    for number in (3, 4):
        issues[number - 1] = make_issue(number, labels=("bug", "needs-info"))
    comments = {number: [notice(number, 3, questions=1)] for number in range(1, 9)}
    for number in (1, 2):
        comments[number].append(make_comment(number * 10, "bot", closing, 1))
    comments[5].append(said(50, "reporter", 2))
    comments[6].append(said(60, "reporter", 1))
    comments[7].append(said(70, "someone", 2))
    comments[8].append(said(80, "reporter", 3))
    assert assistant.question_outcomes(outcomes_of(issues, comments)) == (
        "8 issues: answered 2, closed without an answer 2, settled otherwise 2, "
        "waiting 2"
    )


def answered_late(config, *comments, number=40, **changes):
    """The digest's list of a repository with one issue that a maintainer asked about
    before the 30 days that the digest reads at once."""
    changes.setdefault("updated_at", at(1))
    issue = private(number, labels=("bug",), days_ago=90, **changes)
    issue["comments"] = changes.get("comments", len(comments))
    github = FakeGitHub(config, issue)
    github.comment_store[number] = list(comments)
    activity = assistant.Activity.read(github, NOW - assistant.FEEDBACK_PERIOD)
    github.calls.clear()
    found = assistant.waiting_on_maintainers(github, activity, NOW)
    read = [path for _, path, _ in github.calls if f"issues/{number}/comments" in path]
    return [(item.number, item.why) for item in found], len(read)


def test_the_digest_finds_the_answer_to_an_old_question_of_a_maintainer(config):
    """The question is older than the 30 days whose comments the digest reads: the
    answer to it fell out of the list, and nobody saw that the reporter was back."""
    asked = said(401, "owner", 45, "MEMBER")
    answer = said(402, "reporter", 2)
    waits = [(40, "the reporter answered 2 days ago")]
    assert answered_late(config, asked, answer) == (waits, 1)
    # From the first answer on, also one from before the 30 days.
    earlier = said(403, "reporter", 40)
    assert answered_late(config, asked, earlier, answer) == (
        [(40, "the reporter answered 40 days ago")],
        1,
    )
    # No word of a maintainer at all, or one since, or none of the reporter.
    assert answered_late(config, said(404, "someone", 45), answer) == ([], 1)
    replied = said(405, "owner", 1, "MEMBER")
    assert answered_late(config, asked, answer, replied) == ([], 0)
    assert answered_late(config, asked, said(406, "someone", 2)) == ([], 0)
    assert answered_late(config, asked, notice(407, 2)) == ([], 0)
    # The 30 days hold every comment of the issue: no request more.
    assert answered_late(config, answer) == ([], 0)
    assert answered_late(config, answer, comments=None) == ([], 0)


def test_the_digest_reads_the_older_comments_of_a_limited_number(config, monkeypatch):
    monkeypatch.setattr(assistant.digests, "OLDER_CONVERSATIONS", 1)
    known = {"labels": ("bug",), "days_ago": 90, "comments": 2, "updated_at": at(2)}
    github = FakeGitHub(config, *(private(number, **known) for number in (40, 41)))
    for number in (40, 41):
        github.comment_store[number] = [
            said(10 * number, "owner", 45, "MEMBER"),
            said(10 * number + 1, "reporter", 2),
        ]
    activity = assistant.Activity.read(github, NOW - assistant.FEEDBACK_PERIOD)
    found = assistant.waiting_on_maintainers(github, activity, NOW)
    assert len(found) == 1


def test_the_digest_lists_what_waits_on_whom(config, capsys):
    """Every morning, the summary of the sweep says what waits on the maintainers,
    on reporters and on a release: links and numbers alone, no text of an issue."""
    github = digest_github(config)
    lines, sections = assistant.report(github, config, NOW, "schedule")
    link = f"https://github.com/{REPOSITORY}"
    assert sections == "\n".join(
        [
            "#### Maintainer digest",
            "",
            "**Waiting on the maintainers: 4**",
            "",
            f"- [#19]({link}/issues/19): needs triage for 5 days, 👍 5",
            f"- [#20]({link}/issues/20): needs triage for 5 days, 👍 2",
            f"- [#25]({link}/issues/25): someone objected to the duplicate notice"
            " 5 days ago",
            f"- [#23]({link}/issues/23): the reporter answered 2 days ago",
            "",
            "**Waiting on reporters: 3**",
            "",
            f"- [#30]({link}/issues/30): asked 20 days ago; closes on 2026-10-17",
            f"- [#31]({link}/issues/31): asked 4 days ago; exempt (labeled pinned),"
            " never closes",
            f"- [#22]({link}/issues/22): asked 3 days ago; reminder on 2026-10-19",
            "",
            "**Fixed, waiting for a release: 3**",
            "",
            f"- [#36]({link}/issues/36): fixed",
            f"- [#34]({link}/issues/34): fixed",
            f"- [#33]({link}/issues/33): fixed by [#41]({link}/pull/41) today",
        ]
    )
    assert lines == [
        "Feedback of the last 30 days: analyses 8, 👍 0, 👎 0; "
        "follow-ups 1, 👍 0, 👎 0."
    ]
    assert not re.search(r"Private|live card", sections, re.IGNORECASE)
    assert "::warning::" not in capsys.readouterr().out
    # Reading writes nothing.
    assert github.writes == []


def test_the_digest_names_the_days_and_exemptions_of_the_settings(config):
    """As the sweep keeps them: a digest with other days would promise what it doesn't
    do."""
    config = dataclasses.replace(config, lifecycle=CUSTOM)
    github = waiting(config, 16)
    _, sections = assistant.report(github, config, NOW, "schedule")
    # 20 days after the question, in place of the 15 without a setting.
    assert "asked 16 days ago; reminder on 2026-10-11" in sections
    lifecycle = dataclasses.replace(CUSTOM, exempt_upvotes=5)
    github.store[12]["reactions"] = {"+1": 5}
    config = dataclasses.replace(config, lifecycle=lifecycle)
    _, sections = assistant.report(github, config, NOW, "schedule")
    assert "asked 16 days ago; exempt (5 👍), never closes" in sections


def test_a_list_of_the_digest_names_the_first_issues_and_counts_the_rest(
    monkeypatch, config
):
    monkeypatch.setattr(assistant.digests, "DIGEST_ITEMS", 2)
    github = FakeGitHub(config)
    items = [
        assistant.Waiting(NOW - timedelta(days=number), number, 0, "fixed")
        for number in (1, 2, 3)
    ]
    assert assistant.listing(github, "Fixed", items) == "\n".join(
        [
            "**Fixed: 3**",
            "",
            f"- [#3](https://github.com/{REPOSITORY}/issues/3): fixed",
            f"- [#2](https://github.com/{REPOSITORY}/issues/2): fixed",
            "- and 1 more",
        ]
    )
    assert assistant.listing(github, "Fixed", []) == "**Fixed: 0**"


def quality_github(config):
    """A repository with an analysis of every case of the quality numbers."""
    form = "### What happened?\n\nPrivate text\n\n### Area\n\nDocumentation\n\n### V\n\n1\n"
    github = FakeGitHub(
        config,
        # Asked 30 minutes after the opening, and waits for an answer.
        private(40, labels=("bug", "needs-info"), days_ago=10),
        # Opened before the 30 days, analyzed again by hand, answered.
        private(41, labels=("bug",), days_ago=40),
        # Analyzed after two hours, with the kind that the form's area chose.
        private(42, labels=("bug", "documentation"), days_ago=25, body=form),
        # Duplicate notices: closed, waiting and objected to.
        private(45, labels=("duplicate",), days_ago=20, state="closed"),
        private(46, labels=("bug", "possible-duplicate"), days_ago=2),
        private(47, labels=("bug",), days_ago=10),
        # A follow-up's questions, unanswered.
        private(48, labels=("bug",), days_ago=15, state="closed"),
        # A maintainer closed it as a duplicate before the sweep did.
        private(
            49,
            labels=("bug",),
            days_ago=12,
            state="closed",
            state_reason="duplicate",
        ),
        # A maintainer closed it while it waited for an answer.
        private(
            50,
            labels=("bug",),
            days_ago=12,
            state="closed",
            state_reason="not_planned",
        ),
        # A maintainer removed `possible-duplicate` without a word.
        private(51, labels=("bug",), days_ago=12),
        # A maintainer's /assistant duplicate: no notice of the assistant's own.
        private(52, labels=("bug", "possible-duplicate"), days_ago=3),
    )
    github.comment_store[40] = [rated(notice(400, 10 - 1 / 48, questions=1), up=2)]
    github.comment_store[41] = [
        rated(notice(410, 5, questions=1), down=1),
        said(411, "reporter", 4),
    ]
    github.comment_store[42] = [notice(420, 25 - 1 / 12, questions=0)]
    github.comment_store[44] = [notice(440, 3, questions=0)]
    github.comment_store[45] = [
        notice(450, 20 - 1 / 24, duplicate=7),
        make_comment(451, "bot", assistant.render_closed_duplicate(7, "en"), 17),
    ]
    github.comment_store[46] = [notice(460, 2 - 1 / 144, duplicate=7)]
    github.comment_store[47] = [
        notice(470, 10 - 1 / 8, duplicate=7),
        said(471, "reporter", 9),
    ]
    github.comment_store[49] = [notice(490, 12 - 1 / 24, duplicate=7)]
    github.comment_store[50] = [
        notice(500, 12 - 1 / 24, questions=1),
        said(501, "owner", 11, "MEMBER"),
    ]
    github.comment_store[52] = [
        make_comment(520, "bot", assistant.render_marker("duplicate", duplicate=7), 2)
    ]
    github.comment_store[51] = [notice(510, 12 - 1 / 24, duplicate=7)]
    github.comment_store[48] = [
        make_comment(
            480,
            "bot",
            assistant.render_marker("follow-up", lang="en", questions=1),
            12,
        ),
        make_comment(481, "bot", assistant.render_closed_unanswered("r", "en"), 1),
    ]
    github.event_store[40] = [
        # The form's kind, which the reporter's issue form added.
        labeling("labeled", "bug", 10, {"login": "reporter", "type": "User"}),
        labeling("labeled", "area: setup", 10 - 1 / 48),
        labeling("labeled", "enhancement", 10 - 1 / 48),
        labeling("labeled", "needs-info", 10 - 1 / 48),
        # A run again took the kind back: no maintainer's correction.
        labeling("unlabeled", "enhancement", 9.5),
        labeling("labeled", "documentation", 9, OWNER),
        labeling("unlabeled", "area: setup", 8, OWNER),
    ]
    github.event_store[41] = [
        # Before the 30 days.
        labeling("labeled", "bug", 35),
        labeling("labeled", "question", 5),
        # Another bot's label.
        labeling("labeled", "enhancement", 5, {"login": "triage[bot]", "type": "Bot"}),
    ]
    github.event_store[42] = [
        labeling("labeled", "documentation", 25),
        labeling("labeled", "bug", 25 - 1 / 12),
        # Too late to count: kept for 14 days, and missing for longer than 7.
        labeling("labeled", "enhancement", 10, OWNER),
        labeling("unlabeled", "bug", 5, OWNER),
    ]
    for number in github.comment_store:
        if number in github.store:
            github.store[number]["updated_at"] = at(0)
    return github


def test_the_quality_numbers_tell_how_good_the_assistant_is(config):
    """Once a month, the summary of the sweep says how the assistant did in the 30
    days before: numbers alone, which a maintainer can trust or doubt."""
    github = quality_github(config)
    activity = assistant.Activity.read(github, NOW - assistant.FEEDBACK_PERIOD)
    assert assistant.quality(github, config, activity) == "\n".join(
        [
            "| Number | Value |",
            "| --- | --- |",
            "| Analyses posted | 10, on 9 issues |",
            "| Median time from a new issue to its analysis | 60 min |",
            "| Labels of the AI kept for 14 days | 3 of 4 (75 %) |",
            "| Labels that maintainers added within 7 days | 1 |",
            "| Duplicate notices | 5: closed 2, objected to 1, kept open otherwise 1,"
            " waiting 1 |",
            "| Questions to reporters | 4 issues: answered 1, closed without an"
            " answer 1, settled otherwise 1, waiting 1 |",
            "| Feedback on the analyses | 👍 2, 👎 1 |",
        ]
    )


def test_the_corrections_are_those_of_the_maintainers(config):
    """The helper that the quality numbers count with, and that learning from the
    maintainers' corrections reads."""
    github = quality_github(config)
    activity = assistant.Activity.read(github, NOW - assistant.FEEDBACK_PERIOD)
    found = assistant.corrections(github, config, activity)
    assert found == assistant.Corrections(
        labeled=4,
        removed=(
            assistant.Correction(
                40, "area: setup", True, "owner", assistant.moment(at(8))
            ),
        ),
        added=(
            assistant.Correction(
                40, "documentation", False, "owner", assistant.moment(at(9))
            ),
        ),
        read=9,
        analyzed=9,
    )


def test_the_quality_reads_the_events_of_the_latest_issues_alone(monkeypatch, config):
    replace_everywhere(monkeypatch, "MAX_CORRECTED", 2)
    github = quality_github(config)
    activity = assistant.Activity.read(github, NOW - assistant.FEEDBACK_PERIOD)
    table = assistant.quality(github, config, activity)
    assert (
        "| Labels of the AI kept for 14 days | 1 of 1 (100 %), of the 2 issues"
        " analyzed last |"
    ) in table
    assert (
        "| Labels that maintainers added within 7 days | 0, of the 2 issues analyzed"
        " last |"
    ) in table
    read = [
        path for _, path, _ in github.calls if path.endswith("/events?per_page=100")
    ]
    assert read == ["issues/46/events?per_page=100", "issues/41/events?per_page=100"]


def test_the_quality_of_a_quiet_month(config):
    github = FakeGitHub(config)
    activity = assistant.Activity.read(github, NOW - assistant.FEEDBACK_PERIOD)
    assert assistant.quality(github, config, activity).splitlines()[2:] == [
        "| Analyses posted | 0, on 0 issues |",
        "| Median time from a new issue to its analysis | no new issue analyzed |",
        "| Labels of the AI kept for 14 days | 0 of 0 |",
        "| Labels that maintainers added within 7 days | 0 |",
        "| Duplicate notices | 0: closed 0, objected to 0, kept open otherwise 0,"
        " waiting 0 |",
        "| Questions to reporters | 0 issues: answered 0, closed without an answer 0,"
        " settled otherwise 0, waiting 0 |",
        "| Feedback on the analyses | 👍 0, 👎 0 |",
    ]


@pytest.mark.parametrize(
    ("seconds", "words"),
    [
        (59, "1 min"),
        (2 * 3600 - 31, "119 min"),
        (2 * 3600, "2 h"),
        (2 * 86400 - 1, "48 h"),
        (2 * 86400, "2 days"),
    ],
)
def test_a_duration_reads_in_its_unit(seconds, words):
    assert assistant.duration(seconds) == words


@pytest.mark.parametrize(
    ("event", "day", "expected"),
    [
        ("schedule", 1, True),
        ("schedule", 2, False),
        ("workflow_dispatch", 15, True),
        ("", 15, True),
    ],
)
def test_the_quality_comes_on_the_first_of_a_month_and_by_hand(event, day, expected):
    assert assistant.monthly(event, datetime(2026, 11, day, 6, 41, tzinfo=UTC)) is (
        expected
    )


def test_the_summary_of_a_sweep_by_hand_has_the_digest_and_the_quality(
    monkeypatch, tmp_path, sample_root, config, capsys
):
    github = quality_github(config)
    # GitHub fails the digest alone.
    github.fail(r"^GET issues\?state=open&labels=needs-triage")
    code, _, summary = run_main(
        monkeypatch,
        tmp_path,
        sample_root,
        github,
        "sweep",
        GITHUB_EVENT_NAME="workflow_dispatch",
    )
    assert code == 0
    assert "::warning::Maintainer digest: gh api: API rate limit" in (
        capsys.readouterr().out
    )
    assert "#### Maintainer digest\n\nNot made: GitHub failed.\n\n" in summary
    assert "#### Assistant quality (last 30 days)\n\n| Number | Value |" in summary
    assert not re.search(r"Private|live card", summary, re.IGNORECASE)


# The candidates for a label that a maintainer offers to newcomers.

CONFIRMED = {"fit": True, "reason": "One sentence of the guide is wrong."}


LOCATED = [{"path": "docs/troubleshooting.md", "reason": "It says what to do."}]


def suited(**changes):
    return make_answer(**{"newcomer": CONFIRMED, "references": LOCATED, **changes})


def test_only_a_first_analysis_where_there_are_labels_to_offer_is_asked(config):
    offered = offering(config)
    assert "newcomer" not in assistant.answer_schema("triage", config)["properties"]
    schema = assistant.answer_schema("triage", offered)
    assert schema["properties"]["newcomer"] == {
        "type": "object",
        "additionalProperties": False,
        "required": ["fit", "reason"],
        "properties": {
            "fit": {"type": "boolean"},
            "reason": {"type": "string", "maxLength": 200},
        },
    }
    for mode in set(assistant.MODES) - {"triage"}:
        assert "newcomer" not in assistant.answer_schema(mode, offered)["properties"]


def test_the_ai_can_choose_no_label_to_offer(config):
    offered = offering(config)
    assert "good first issue" not in assistant.render_labels(offered)
    assert "good first issue" not in assistant.schema_json("triage", offered)


@pytest.mark.usefixtures("root")
def test_the_task_asks_for_a_candidate_only_where_there_are_labels_to_offer(config):
    github = FakeGitHub(config, make_issue())
    task = assistant.write_context(github, 12, "triage", config)["task"]
    assert "{newcomer}" not in task and "newcomer" not in task
    task = assistant.write_context(github, 12, "triage", offering(config))["task"]
    assert assistant.NEWCOMER_RULE in task
    assert "{newcomer}" not in task


@pytest.mark.parametrize(
    "words",
    [
        "confirmed, small, local change",
        "a bug with a located cause",
        "a fix of the documentation",
        "security report",
        "`reason` stays empty",
        "the language that the maintainers read",
        "a duplicate",
        "open design question",
        "whenever you doubt",
        "don't invite anyone",
    ],
)
def test_the_rule_of_the_candidates_says_what_fits_and_what_never_does(words):
    assert words in assistant.NEWCOMER_RULE


def test_an_answer_may_leave_the_candidate_out(config):
    """A hint that nobody sees must never cost an analysis: not in the schema, and
    not in its strict form, where a null stands for a field that is left out."""
    offered = offering(config)
    schema = assistant.answer_schema("triage", offered)
    assert "newcomer" not in schema["required"]
    strict = assistant.strict_schema(schema)
    assert "newcomer" in strict["required"]
    assert strict["properties"]["newcomer"]["anyOf"][1] == {"type": "null"}
    for answer in (make_answer(), make_answer(newcomer=None)):
        parsed = assistant.parse_answer("triage", json.dumps(answer), offered)
        assert parsed == make_answer()


@pytest.mark.parametrize(
    "candidate",
    [
        {"fit": "yes", "reason": "Small."},
        {"fit": True},
        {"fit": True, "reason": "x" * 201},
        {"fit": True, "reason": "Small.", "label": "good first issue"},
        "yes",
    ],
)
def test_a_candidate_that_breaks_the_schema_costs_no_analysis(
    config, candidate, capsys
):
    """An engine may not enforce the schema, and nobody sees the hint: the reporter
    still gets the analysis, without the mark."""
    parsed = assistant.parse_answer(
        "triage", json.dumps(make_answer(newcomer=candidate)), offering(config)
    )
    assert parsed == make_answer()
    assert "Left out the engine's note on a newcomer" in capsys.readouterr().out


def test_the_rest_of_an_answer_still_has_to_fit_with_a_broken_candidate(config):
    answer = make_answer(newcomer={"fit": "yes"})
    del answer["summary"]
    with pytest.raises(assistant.AssistantError, match="answer.summary is missing"):
        assistant.parse_answer("triage", json.dumps(answer), offering(config))


def test_a_candidate_on_an_answer_that_is_no_object_changes_nothing(config):
    with pytest.raises(assistant.AssistantError, match="answer is not an object"):
        assistant.parse_answer("triage", '"newcomer"', offering(config))


def test_a_repository_without_labels_to_offer_refuses_a_candidate(config):
    with pytest.raises(assistant.AssistantError, match="newcomer is not expected"):
        assistant.parse_answer("triage", json.dumps(suited()), config)


def test_the_mark_changes_no_comment_and_no_label(config):
    """The mark stays in the hidden marker: readers of the analysis see the same
    comment, and the issue has the same labels, with it and without it."""
    offered = offering(config)

    def applied(answer):
        github = FakeGitHub(offered, make_issue())
        done = assistant.apply_answer(
            github, "triage", 12, json.dumps(answer), offered, "abc"
        )
        return github, done

    with_mark, done = applied(suited())
    without, _ = applied(make_answer(references=LOCATED))
    ((body,), (other,)) = (with_mark.posted(12), without.posted(12))
    assert " newcomer=1 -->" in body
    assert body.replace(" newcomer=1", "") == other
    assert with_mark.labels_of(12) == without.labels_of(12)
    assert not with_mark.labels_of(12) & set(offered.group("contribution"))
    assert assistant.marks_newcomer(with_mark.comment_store[12][-1])
    assert not assistant.marks_newcomer(without.comment_store[12][-1])
    assert done[-1] == (
        "#12 may suit a newcomer, so the digest names it once a maintainer has "
        "triaged it: One sentence of the guide is wrong."
    )


def test_the_reason_of_a_candidate_mentions_nobody_in_the_summary(config):
    offered = offering(config)
    github = FakeGitHub(offered, make_issue())
    answer = suited(newcomer={"fit": True, "reason": "Ask @someone\nabout it."})
    done = assistant.apply_answer(
        github, "triage", 12, json.dumps(answer), offered, "abc"
    )
    assert done[-1].endswith("triaged it: Ask `@someone` about it.")


@pytest.mark.parametrize(
    "changes",
    [
        {"newcomer": {"fit": False, "reason": "An open design question."}},
        {"references": []},
        {"references": [{"path": "no/such/file.md", "reason": "Made up."}]},
        {"missing_information": ["Which version do you run?"]},
        {"duplicates": [{"number": 7, "confidence": "medium", "reason": "The same."}]},
        {"duplicates": [{"number": 7, "confidence": "high", "reason": "The same."}]},
        {"security_report": True},
    ],
)
def test_only_a_confirmed_and_located_change_gets_the_mark(config, changes):
    """Whatever the AI says: a reporter's text can talk it into a `fit`."""
    offered = offering(config)
    github = FakeGitHub(offered, make_issue(), make_issue(7, labels=("bug",)))
    done = assistant.apply_answer(
        github, "triage", 12, json.dumps(suited(**changes)), offered, "abc"
    )
    (body,) = github.posted(12)
    assert "newcomer" not in body
    assert "newcomer" not in " ".join(done)


@pytest.mark.parametrize(
    ("changes", "findings"),
    [
        ({}, {}),
        ({"security_report": True}, {}),
        ({"duplicates": [{"number": 7}]}, {}),
        ({"missing_information": ["Which version?"]}, {}),
        ({}, {"belongs_in": "owner/server"}),
        ({}, {"references": []}),
    ],
)
def test_the_script_checks_what_the_ai_says_of_a_candidate(changes, findings):
    checked = assistant.Findings(**{"references": ["a link"], **findings})
    expected = not changes and not findings
    assert assistant.suits_newcomer(suited(**changes), checked) is expected


def test_an_answer_without_the_field_marks_nothing():
    checked = assistant.Findings(references=["a link"])
    assert assistant.suits_newcomer(make_answer(), checked) is False


def marked(comment_id, days_ago):
    """An analysis of the assistant that marks its issue as a candidate."""
    return notice(comment_id, days_ago, newcomer=1)


def candidates_github(config):
    """A repository with a candidate of every case of the digest and the quality."""
    triaged = ("bug",)
    github = FakeGitHub(
        config,
        # Triaged, so that a maintainer can confirm them, the longest waiting first.
        private(60, labels=triaged, days_ago=9),
        private(61, labels=triaged, days_ago=6, reactions={"+1": 2}),
        private(62, labels=triaged, days_ago=6),
        # A maintainer's own issue, analyzed by hand.
        private(63, days_ago=4, author="owner", association="OWNER"),
        # Marked again by a second analysis, and with a 👎 of someone else, and a
        # label that a bot took back, and the name of another label removed.
        private(64, labels=triaged, days_ago=8),
        private(65, labels=triaged, days_ago=4),
        private(66, labels=triaged, days_ago=4),
        # No maintainer has triaged it yet.
        private(70, days_ago=3),
        # Settled by a maintainer's label.
        private(71, labels=("bug", "good first issue"), days_ago=5),
        private(72, labels=("bug", "help wanted"), days_ago=5, state="closed"),
        # A decision against the issue, or it waits on someone else.
        private(73, labels=("bug", "wontfix"), days_ago=5),
        private(74, labels=("bug", "assistant-muted"), days_ago=5),
        private(75, labels=("bug", "invalid"), days_ago=5),
        private(76, labels=("bug", "duplicate"), days_ago=5),
        private(77, labels=("bug", "needs-info"), days_ago=5),
        private(78, labels=("bug", "possible-duplicate"), days_ago=5),
        private(79, labels=("bug", "fixed-in-next-release"), days_ago=5),
        private(80, labels=triaged, days_ago=5, locked=True),
        # Closed without a label.
        private(81, labels=triaged, days_ago=5, state="closed"),
        # A maintainer said no: took the label back, or gave a 👎 or a 😕.
        private(82, labels=triaged, days_ago=5),
        private(83, labels=triaged, days_ago=5),
        private(87, labels=triaged, days_ago=5),
        # Never marked, and no more since an analysis by hand.
        private(84, labels=triaged, days_ago=5),
        private(85, labels=triaged, days_ago=5),
        # Marked before the 30 days.
        private(86, labels=triaged, days_ago=40),
    )
    for number in (63, 65, 66, 70, *range(71, 84), 87):
        github.comment_store[number] = [marked(number * 10, 3)]
    github.comment_store[60] = [marked(600, 8)]
    github.comment_store[61] = [marked(610, 5)]
    github.comment_store[62] = [marked(620, 5)]
    github.comment_store[64] = [notice(640, 7), marked(641, 6), said(642, "owner", 1)]
    github.comment_store[84] = [notice(840, 4)]
    github.comment_store[85] = [marked(850, 4), notice(851, 3)]
    github.comment_store[86] = [marked(860, 35)]
    # The two marked last.
    github.comment_store[71] = [marked(710, 2)]
    github.comment_store[81] = [marked(810, 1)]
    # The 👎 of someone who may not push counts for nothing.
    github.comment_store[65][0]["reactions"] = {"-1": 1}
    github.reaction_store[650] = [
        {"content": "-1", "user": {"login": "someone", "type": "User"}}
    ]
    github.comment_store[83][0]["reactions"] = {"-1": 1}
    github.reaction_store[830] = [
        {"content": "-1", "user": {"login": "owner", "type": "User"}}
    ]
    github.comment_store[87][0]["reactions"] = {"confused": 1}
    github.reaction_store[870] = [
        {"content": "confused", "user": {"login": "owner", "type": "User"}}
    ]
    github.permission_store["owner"] = ("admin", "admin")
    github.event_store[66] = [
        labeling("labeled", "good first issue", 2, {"login": "x[bot]", "type": "Bot"}),
        labeling(
            "unlabeled", "good first issue", 1, {"login": "x[bot]", "type": "Bot"}
        ),
        labeling("labeled", "area: cards", 2, OWNER),
        labeling("unlabeled", "area: cards", 1, OWNER),
    ]
    github.event_store[82] = [
        labeling("labeled", "help wanted", 2, OWNER),
        labeling("unlabeled", "help wanted", 1, OWNER),
    ]
    for number in github.comment_store:
        if number != 86:
            github.store[number]["updated_at"] = at(0)
    return github


def activity_of(github):
    return assistant.Activity.read(github, NOW - assistant.FEEDBACK_PERIOD)


def test_the_digest_names_the_candidates_for_the_maintainers_to_confirm(config):
    """Only issues that a maintainer has triaged, without a label to offer: links and
    numbers alone, and nothing that it writes."""
    offered = offering(config)
    github = candidates_github(offered)
    link = f"{WEB}/issues"
    part = assistant.candidates_for_newcomers(github, offered, activity_of(github), NOW)
    assert part == "\n".join(
        [
            "**Good first issue candidates: 7**",
            "",
            f"- [#60]({link}/60): analyzed 8 days ago",
            f"- [#64]({link}/64): analyzed 6 days ago",
            f"- [#61]({link}/61): analyzed 5 days ago, 👍 2",
            f"- [#62]({link}/62): analyzed 5 days ago",
            f"- [#63]({link}/63): analyzed 3 days ago",
            f"- [#65]({link}/65): analyzed 3 days ago",
            f"- [#66]({link}/66): analyzed 3 days ago",
            "",
            "The AI thinks that someone new to the project could take these; it sets "
            "no label. Add `good first issue` to those you confirm. A 😕 on the "
            "analysis takes one off this list.",
        ]
    )
    assert "Private" not in part
    assert github.writes == []


def test_the_digest_says_when_there_is_no_candidate(config):
    offered = offering(config)
    github = FakeGitHub(offered)
    assert (
        assistant.candidates_for_newcomers(github, offered, activity_of(github), NOW)
        == "**Good first issue candidates: 0**"
    )


def test_the_digest_has_the_candidates_only_where_there_are_labels_to_offer(config):
    offered = offering(config)
    github = candidates_github(offered)
    activity = activity_of(github)
    assert "Good first issue" not in assistant.digest(github, config, activity, NOW)
    both = assistant.digest(github, offered, activity, NOW)
    assert both.split("\n\n**")[-1].startswith("Good first issue candidates: 7**")


def test_a_candidate_reads_the_events_of_the_triaged_issues_alone(config):
    """An untriaged issue costs no request, so that a flood of issues that talk the
    AI into a `fit` makes the morning sweep read no more."""
    offered = offering(config)
    github = candidates_github(offered)
    assistant.newcomer_candidates(github, offered, activity_of(github), NOW)
    read = {int(call[1].split("/")[1]) for call in github.calls if "/events" in call[1]}
    assert read == {60, 61, 62, 63, 64, 65, 66, 82, 83, 87}


def test_the_quality_counts_what_became_of_the_candidates(config):
    offered = offering(config)
    github = candidates_github(offered)
    table = assistant.quality(github, offered, activity_of(github)).splitlines()
    assert table[-2:] == [
        "| Good first issue candidates | 22: kept 2, removed 3, closed without a "
        "label 1, waiting 16 |",
        "| Feedback on the analyses | 👍 0, 👎 2 |",
    ]
    assert "Good first issue" not in assistant.quality(
        github, config, activity_of(github)
    )


def test_the_quality_counts_the_candidates_marked_last_alone(monkeypatch, config):
    offered = offering(config)
    github = candidates_github(offered)
    replace_everywhere(monkeypatch, "MAX_CORRECTED", 2)
    assert assistant.newcomer_outcomes(github, offered, activity_of(github)) == (
        "22: kept 1, removed 0, closed without a label 1, waiting 0, of the 2 marked "
        "last"
    )


def test_github_failing_the_candidates_is_a_warning_of_the_digest(config, capsys):
    offered = offering(config)
    github = candidates_github(offered)
    github.fail(r"^GET issues/60/events")
    lines, sections = assistant.report(github, offered, NOW, "schedule")
    assert "#### Maintainer digest\n\nNot made: GitHub failed." in sections
    assert "::warning::Maintainer digest: gh api: API rate limit" in (
        capsys.readouterr().out
    )
    assert lines[0].startswith("Feedback of the last 30 days")


# The digest as an issue, which [digest] issue asks for.


def with_digest(config, **changes):
    return dataclasses.replace(config, digest_issue=True, **changes)


def digest_of(number, *, by=BOT_USER, **changes):
    """An issue with the marker of the digest, by default the assistant's own."""
    changes.setdefault("title", "Triage digest")
    changes.setdefault("labels", ("assistant-muted", "pinned"))
    changes.setdefault("body", f"{assistant.render_marker('digest')}\nOld lists")
    return make_issue(number, user=by, **changes)


def issue_link_of(number):
    return f"[#{number}](https://github.com/{REPOSITORY}/issues/{number})"


def writes_of(github):
    return [call for call in github.calls if call[0] != "GET"]


OPENED_LINE = (
    "Digest issue: opened {}. Pin it by hand, with Pin issue in the sidebar of the "
    "issue."
)


def test_without_the_setting_the_sweep_keeps_the_digest_in_its_summary_alone(config):
    """No issue appears unasked, and no request looks for one."""
    assert config.digest_issue is False
    github = digest_github(config)
    lines, _ = assistant.report(github, config, NOW, "schedule")
    assert len(lines) == 1
    assert writes_of(github) == []
    assert not [call for call in github.calls if "creator=" in call[1]]


def test_the_first_sweep_opens_the_digest_issue_and_later_ones_edit_it(config):
    config = with_digest(config)
    github = digest_github(config)
    before = set(github.store)
    lines, sections = assistant.report(github, config, NOW, "schedule")
    (number,) = set(github.store) - before
    opened = github.store[number]
    assert lines[1:] == [OPENED_LINE.format(issue_link_of(number))]
    assert opened["title"] == "Triage digest"
    assert assistant.label_names(opened) == {"assistant-muted", "pinned"}
    assert assistant.is_digest(opened)
    # It creates the labels that the repository doesn't have yet.
    assert [
        call[2]["name"] for call in github.calls if call[:2] == ("POST", "labels")
    ] == ["assistant-muted", "pinned"]
    # The content of the summary: numbers, links and days, no text of an issue.
    body = opened["body"]
    assert sections.replace(f"https://github.com/{REPOSITORY}/", "../") in body
    assert lines[0] in body
    assert body.endswith("Updated on 2026-10-07.")
    assert not re.search(r"Private|live card", body, re.IGNORECASE)
    # Links with the whole address would show as mentions on the issues.
    assert "- [#19](../issues/19): needs triage for 5 days, 👍 5" in body
    assert "- [#33](../issues/33): fixed by [#41](../pull/41) today" in body
    assert "https://github.com" not in body

    # The next morning finds it among the issues that changed, with no request of
    # its own, and it lists not itself.
    github.calls.clear()
    tomorrow = NOW + timedelta(days=1)
    lines, _ = assistant.report(github, config, tomorrow, "schedule")
    assert lines[1:] == [f"Digest issue: updated {issue_link_of(number)}."]
    assert set(github.store) - before == {number}
    (edit,) = writes_of(github)
    assert edit[:2] == ("PATCH", f"issues/{number}")
    assert set(edit[2]) == {"title", "body"}
    body = github.store[number]["body"]
    assert body.endswith("Updated on 2026-10-08.")
    assert f"#{number}" not in body
    assert not [call for call in github.calls if "creator=" in call[1]]

    # Another sweep of the same day has nothing to write.
    github.calls.clear()
    lines, _ = assistant.report(github, config, tomorrow, "schedule")
    assert lines[1:] == [f"Digest issue: {issue_link_of(number)} is current."]
    assert writes_of(github) == []


def test_after_a_long_pause_the_sweep_still_finds_its_digest_issue(config):
    """The issues of the activity are those of the last 30 days; never a second."""
    config = with_digest(config)
    github = FakeGitHub(config, make_issue(), digest_of(90, days_ago=60))
    lines, _ = assistant.report(github, config, NOW, "schedule")
    assert lines[1:] == [f"Digest issue: updated {issue_link_of(90)}."]
    assert set(github.store) == {12, 90}
    assert [call[1] for call in github.calls if "creator=" in call[1]] == [
        "issues?state=all&creator=github-actions%5Bbot%5D&per_page=100"
    ]


def test_of_two_digest_issues_the_sweep_keeps_the_first(config):
    """Only another workflow with the same token could open a second one."""
    config = with_digest(config)
    github = FakeGitHub(config, digest_of(91), digest_of(90))
    lines, _ = assistant.report(github, config, NOW, "schedule")
    assert lines[1:] == [f"Digest issue: updated {issue_link_of(90)}."]
    assert github.store[91]["body"].endswith("Old lists")


def test_nobody_else_can_make_an_issue_pass_for_the_digest_issue(config):
    """Anyone can write the marker into an issue; only the assistant's own counts."""
    config = with_digest(config)
    forged = digest_of(90, by={"login": "reporter", "type": "User"}, labels=("bug",))
    # Another issue of the assistant's account, such as one of a failing bot.
    failing = make_issue(91, user=BOT_USER, title="Flaky tests", body="Run 7 failed.")
    github = FakeGitHub(config, forged, failing)
    assert not assistant.is_digest(forged)
    assert not assistant.is_digest(failing)
    lines, _ = assistant.report(github, config, NOW, "schedule")
    assert lines[1:] == [OPENED_LINE.format(issue_link_of(92))]
    assert github.store[90]["body"] == forged["body"]
    assert github.store[91]["body"] == failing["body"]
    assert assistant.is_digest(github.store[92])
    plan = assistant.handle_event(github, "issues", event("opened", forged), config)
    assert plan.mode == "triage"


def test_a_closed_digest_issue_stays_closed_and_brings_no_second_one(config):
    config = with_digest(config)
    github = FakeGitHub(config, digest_of(90, state="closed", closed_at=at(2)))
    lines, _ = assistant.report(github, config, NOW, "schedule")
    assert lines[1:] == [
        f"Digest issue: updated {issue_link_of(90)}. It stays closed until you "
        "reopen it."
    ]
    assert github.store[90]["state"] == "closed"
    assert set(github.store) == {90}


def test_a_new_title_in_the_settings_reaches_the_digest_issue(config):
    github = FakeGitHub(config, make_issue())
    assistant.report(github, with_digest(config), NOW, "schedule")
    github.calls.clear()
    renamed = with_digest(config, digest_title="What waits")
    lines, _ = assistant.report(github, renamed, NOW, "schedule")
    assert lines[1:] == [f"Digest issue: updated {issue_link_of(13)}."]
    assert github.store[13]["title"] == "What waits"
    # Also the first time.
    github = FakeGitHub(config, make_issue())
    assistant.report(github, renamed, NOW, "schedule")
    assert github.store[13]["title"] == "What waits"


def test_the_digest_issue_keeps_the_quality_until_the_next_numbers(config):
    """The summary has the numbers on one day of a month: the issue, where people
    look on the other days too, holds them with the day they were counted."""
    config = with_digest(config)
    github = quality_github(config)
    assistant.report(github, config, NOW, "workflow_dispatch")
    (number,) = [
        item for item, issue in github.store.items() if assistant.is_digest(issue)
    ]
    body = github.store[number]["body"]
    assert "#### Assistant quality (last 30 days)\n\n| Number | Value |" in body
    assert "\n\nCounted on 2026-10-07.\n\n" in body

    _, sections = assistant.report(github, config, NOW + timedelta(days=1), "schedule")
    assert "Assistant quality" not in sections
    body = github.store[number]["body"]
    assert "#### Assistant quality (last 30 days)\n\n| Number | Value |" in body
    assert "\n\nCounted on 2026-10-07.\n\n" in body
    assert body.endswith("Updated on 2026-10-08.")

    # Saving in GitHub's web editor stores the body with CRLF line ends.
    github.store[number]["body"] = body.replace("\n", "\r\n")
    assistant.report(github, config, NOW + timedelta(days=1), "schedule")
    body = github.store[number]["body"]
    assert "#### Assistant quality (last 30 days)\n\n| Number | Value |" in body
    assert "\n\nCounted on 2026-10-07.\n\n" in body

    assistant.report(github, config, NOW + timedelta(days=2), "workflow_dispatch")
    body = github.store[number]["body"]
    assert body.count("#### Assistant quality") == 1
    assert "\n\nCounted on 2026-10-09.\n\n" in body


def test_the_digest_issue_keeps_the_last_quality_when_github_fails_the_new_one(config):
    github = FakeGitHub(config)
    digest = "#### Maintainer digest\n\n**Waiting on the maintainers: 0**"
    quality = "#### Assistant quality (last 30 days)"
    previous = assistant.digest_body(
        github, [digest, f"{quality}\n\n| Numbers |"], "Feedback.", "", NOW
    )
    failed = f"{quality}\n\n{assistant.NOT_MADE}"
    later = NOW + timedelta(days=1)
    body = assistant.digest_body(github, [digest, failed], "Feedback.", previous, later)
    assert assistant.NOT_MADE not in body
    assert f"{quality}\n\n| Numbers |\n\nCounted on 2026-10-07.\n\n" in body
    assert body.endswith("Updated on 2026-10-08.")


def test_github_failing_the_digest_leaves_the_digest_issue_as_it_was(config, capsys):
    config = with_digest(config)
    github = FakeGitHub(config, make_issue(), digest_of(90))
    github.fail(r"^GET issues\?state=open&labels=needs-triage")
    lines, _ = assistant.report(github, config, NOW, "schedule")
    assert lines[1:] == ["Digest issue not updated: GitHub failed."]
    assert writes_of(github) == []
    assert "::warning::Maintainer digest: gh api: API rate limit" in (
        capsys.readouterr().out
    )


def test_github_failing_the_digest_issue_is_no_failed_sweep(config, capsys):
    config = with_digest(config)
    github = FakeGitHub(config, make_issue())
    github.fail("^POST issues$")
    lines, sections = assistant.report(github, config, NOW, "schedule")
    assert lines[1:] == ["Digest issue not updated: GitHub failed."]
    assert "#### Maintainer digest" in sections
    assert "::warning::The issue of the digest: gh api: API rate limit" in (
        capsys.readouterr().out
    )
    # The next morning tries again.
    github.failures.clear()
    lines, _ = assistant.report(github, config, NOW, "schedule")
    assert lines[1:] == [OPENED_LINE.format(issue_link_of(13))]


def test_a_dry_run_shows_the_digest_issue_and_writes_nothing(config):
    config = with_digest(config)
    github = FakeGitHub(config, make_issue(), dry_run=True)
    lines, _ = assistant.report(github, config, NOW, "schedule")
    assert lines[1:] == [OPENED_LINE.format("a new issue")]
    assert set(github.store) == {12}
    (body,) = github.previews
    assert body.startswith("<!-- issue-assistant:digest -->\n")
    assert writes_of(github) == []
    github = FakeGitHub(config, digest_of(90), dry_run=True)
    assistant.report(github, config, NOW, "schedule")
    assert github.store[90]["body"].endswith("Old lists")
    assert writes_of(github) == []


def test_the_digest_issue_uses_the_labels_that_the_repository_has(config):
    own = assistant.Label("pinned", "000000", "Stays", "lifecycle")
    muted = assistant.Label("assistant-muted", "000000", "Quiet", "decision")
    labeled = with_digest(config, labels=(*config.labels, own, muted))
    assert assistant.pinned_label(labeled) is own
    github = FakeGitHub(labeled, make_issue())
    assistant.report(github, labeled, NOW, "schedule")
    assert not [call for call in github.calls if call[:2] == ("POST", "labels")]
    assert assistant.label_names(github.store[13]) == {"assistant-muted", "pinned"}


def test_the_sweep_after_a_merge_leaves_the_digest_issue_as_it_is(config):
    config = with_digest(config)
    github = FakeGitHub(config, digest_of(90))
    assert assistant.report(github, config, NOW, "pull_request_target") == ([], "")
    assert writes_of(github) == []


def test_the_event_job_leaves_the_digest_issue_alone(config):
    """A comment or a command there starts nothing, whoever writes it, also when a
    maintainer took its labels away; the issue is known by its marker."""
    issue = digest_of(12, labels=())
    github = FakeGitHub(config, issue)

    def said(number, text, author="owner", association="OWNER"):
        return make_comment(number, author, text, 0, association)

    for name, payload in (
        ("issues", event("opened", issue, "owner")),
        ("issues", event("edited", issue, "owner", changes={"body": {"from": "x"}})),
        ("issues", event("labeled", issue, "owner")),
        ("issue_comment", event("created", issue, "owner", said(5, "Thanks"))),
        (
            "issue_comment",
            event("created", issue, "reporter", said(6, "Mine?", "reporter", "NONE")),
        ),
        (
            "issue_comment",
            event("created", issue, "owner", said(7, "/assistant again")),
        ),
        ("issue_comment", event("created", issue, "owner", said(8, "/assistant mute"))),
        (
            "workflow_dispatch",
            {"inputs": {"issue": "12", "mode": "triage"}, "sender": OWNER},
        ),
    ):
        plan = assistant.handle_event(github, name, payload, config)
        assert plan.mode == "none", (name, payload)
        assert plan.notes == [assistant.DIGEST_NOTE]
    assert writes_of(github) == []


def test_the_ai_never_reads_the_digest_issue(config):
    """Not as the issue of a task, and not among the other issues of its context,
    from where it would turn up as a related issue or a duplicate."""
    new = make_issue(title="Live card stays empty", body="TypeError: x is undefined")
    digest = digest_of(90)
    forged = digest_of(91, by={"login": "reporter", "type": "User"})
    github = FakeGitHub(config, new, make_issue(20), digest, forged)
    query = "is:issue (typeerror OR live OR card OR stays OR empty)"
    github.search_store[f"repo:{REPOSITORY} {query}"] = [digest]
    others = assistant.related_issues(github, new, "triage", config)
    # The marker alone hides nothing: a reporter's issue stays in the context.
    assert [item["number"] for item in others] == [91, 20]


@pytest.mark.usefixtures("root")
def test_the_ai_reads_no_digest_issue_of_a_related_repository(config):
    config = related(config, SERVER)
    found = make_issue(31, title="Empty card", body="Same here.", labels=())
    digest = digest_of(32)
    github = with_server(config, found, digest)
    github.store[12] = make_issue(
        title="Live card stays empty", body="TypeError: x is undefined"
    )
    query = "is:issue (typeerror OR live OR card OR stays OR empty)"
    github.sibling_store[SERVER].search_store[f"repo:{SERVER} {query}"] = [
        found,
        digest,
    ]
    assistant.write_context(github, 12, "triage", config)
    folder = config.root / ".issue-assistant"
    (line,) = read_lines(folder / "related-issues.jsonl")
    assert line["number"] == 31
    assert not (folder / "related" / SERVER / "32.md").exists()


@pytest.mark.parametrize("title", ["", "   ", "One\nTwo", "x" * 257])
def test_check_names_a_title_of_the_digest_issue_that_github_refuses(config, title):
    assert assistant.check_config(dataclasses.replace(config, digest_title=title)) == [
        ".github/issue-assistant/config.toml: [digest] title must be one line of 1 "
        "to 256 characters"
    ]


def test_check_takes_a_long_title_of_the_digest_issue(config):
    long = dataclasses.replace(config, digest_issue=True, digest_title="x" * 256)
    assert assistant.check_config(long) == []


def test_check_names_a_mistake_in_the_section_of_the_digest(root):
    settings = root / ".github" / "issue-assistant" / "config.toml"
    settings.write_text("[digest]\nissues = true\ntitle = 3\n", "utf-8")
    problems = assistant.load_config(root, REPOSITORY, lenient=True).problems
    assert len(problems) == 2
    assert "[digest] title" in problems[0]
    assert "unknown key issues in [digest]; did you mean issue?" in problems[1]
