"""The daily sweep: reminders, closings, duplicates, locks and long lists."""

import dataclasses
import json
import re
from datetime import UTC, datetime, timedelta

import pytest

import issue_assistant as assistant
from scenes import (
    CUSTOM,
    LOCKING,
    closed_by_release,
    closed_long_ago,
    closed_unanswered,
    command_event,
    comment_after_release,
    merged,
    possible_duplicate,
    released,
    reminded,
    two_waiting,
    waiting,
)
from support import (
    BOT_USER,
    BUG_BODY,
    NOW,
    REPOSITORY,
    FakeGitHub,
    analysis,
    at,
    event,
    make_alert,
    make_answer,
    make_comment,
    make_comments,
    make_follow_up,
    make_issue,
    make_pull,
    rate_limited,
    release_history,
    server_error,
    stray_problems,
)


def test_nothing_happens_in_the_first_15_days(config):
    # Asked at midnight, 14.5 days ago: the 15th day is tomorrow.
    github = waiting(config, 14.5)
    assert assistant.sweep(github, NOW) == []
    assert not github.writes_made()


def test_the_reporter_is_reminded_after_15_days(config):
    github = waiting(config, 15)
    assert assistant.sweep(github, NOW) == ["#12: reminded the reporter after 15 days."]
    (body,) = github.posted(12)
    assert body.startswith("<!-- issue-assistant:reminder closes=2026-10-22 -->\n")
    assert "@reporter" in body and "October 22, 2026" in body
    assert "stale" in github.labels_of(12)


def test_the_reminder_comes_on_the_15th_day_whatever_its_minute(config):
    """The waiting counts days of the calendar: the sweep of the 15th day reminds,
    also when it starts some minutes earlier than the question came."""
    github = waiting(config, 14.99)
    assert assistant.sweep(github, NOW) == ["#12: reminded the reporter after 15 days."]


def test_a_german_reporter_is_reminded_in_german(config):
    github = waiting(config, 16, language="de")
    assistant.sweep(github, NOW)
    (body,) = github.posted(12)
    assert "eine freundliche Erinnerung" in body and "22. Oktober 2026" in body
    assert (
        "deine Antwort auf [die Fragen oben]"
        "(https://github.com/owner/project/issues/12#issuecomment-1)."
    ) in body


def test_a_german_reporter_reads_every_closing_in_german(config):
    body = assistant.render_reminder("reporter", "de", NOW)
    github = waiting(
        config,
        30,
        labels=("bug", "needs-info", "stale"),
        comments=(make_comment(2, "bot", body, 15),),
        language="de",
    )
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 30 days without an answer."
    ]
    assert "Ich schließe dieses Issue" in github.posted(12)[0]
    github = possible_duplicate(config)
    marker = assistant.render_marker("analysis", lang="de", questions=0, duplicate=7)
    github.comment_store[12][0]["body"] = marker
    assert assistant.sweep(github, NOW) == ["#12: closed as a duplicate of #7."]
    assert "Als Duplikat von #7 geschlossen" in github.posted(12)[0]


def test_a_german_reporter_who_answers_a_closed_issue_reads_german(config):
    github = closed_unanswered(config)
    marker = assistant.render_marker("analysis", lang="de", questions=1)
    answer = make_comment(9, "reporter", "Hier ist das Log", 0)
    github.comment_store[12] = [
        make_comment(1, "bot", marker, 31),
        github.comment_store[12][1],
        answer,
    ]
    payload = event("created", github.issue(12), comment=answer)
    assistant.handle_event(github, "issue_comment", payload, config)
    assert "Ich habe das Issue wieder geöffnet" in github.posted(12)[0]


def test_a_chinese_issue_without_an_analysis_gets_a_chinese_reminder(config):
    """Before any analysis, such as on an issue whose questions a maintainer asked,
    the reporter's words decide, also in Chinese, which leaves no space between its
    words, and with an English log beside them."""
    body = (
        "### What happened?\n\n每次投镖之后，实时卡片都是空的，刷新页面也没有用。\n\n"
        "### Logs\n\n```shell\nError: the card is not connected to the board\n```\n"
    )
    github = FakeGitHub(
        config, make_issue(body=body, labels=("bug", "needs-info"), days_ago=17)
    )
    github.event_store[12] = [
        {
            "event": "labeled",
            "label": {"name": "needs-info"},
            "actor": {"login": "owner", "type": "User"},
            "created_at": at(16),
        }
    ]
    asked = make_comment(7, "owner", "Which version?", 16, association="OWNER")
    github.comment_store[12] = [asked]
    assert assistant.sweep(github, NOW) == ["#12: reminded the reporter after 16 days."]
    (body,) = github.posted(12)
    assert body.startswith("<!-- issue-assistant:reminder closes=2026-10-22 -->\n")
    assert "@reporter，友情提醒：本议题仍在等待您对[上面的问题](" in body
    assert "它将于2026年10月22日自动关闭。" in body


def test_the_reminder_links_the_comment_with_the_questions(config):
    """Below a long conversation, "the questions above" are hard to find."""
    github = waiting(config, 16, comments=[make_comment(5, "reporter", "Hm.", 20)])
    assistant.sweep(github, NOW)
    (body,) = github.posted(12)
    assert (
        "your answer to [the questions above]"
        "(https://github.com/owner/project/issues/12#issuecomment-1). Without"
    ) in body
    # The script's own link, to a comment, which the engine's words never get.
    assert stray_problems(body, set(), config) == [
        "link to https://github.com/owner/project/issues/12#issuecomment-1"
    ]


def test_the_reminder_links_the_last_question_of_a_maintainer(config):
    asked = make_comment(7, "owner", "Which version?", 16, association="OWNER")
    github = waiting(config, 16, comments=[asked])
    assistant.sweep(github, NOW)
    (body,) = github.posted(12)
    assert "[the questions above](https://github.com/owner/project/issues/12" in body
    assert body.count("#issuecomment-7)") == 1


@pytest.mark.parametrize(
    "change",
    [
        # The last comment of the assistant asked nothing; the label came by hand.
        {"body": assistant.render_marker("analysis", lang="en", questions=0)},
        # An address that GitHub would never give a comment of this issue.
        {"html_url": "https://github.com/owner/project/issues/13#issuecomment-1"},
        {"html_url": "https://evil.example/owner/project/issues/12#issuecomment-1"},
        {"html_url": "https://github.com/owner/project/issues/12#issuecomment-1)x"},
        # A comment that GitHub shows collapsed, whose questions the page hides;
        # the reminder still comes, as the issue still waits.
        {"minimized": {"reason": "outdated"}},
        {"minimized": {"reason": None}},
    ],
)
def test_the_reminder_links_no_comment_that_asked_nothing_here(config, change):
    github = waiting(config, 16)
    github.comment_store[12][0].update(change)
    assistant.sweep(github, NOW)
    (body,) = github.posted(12)
    assert "your answer to the questions above. Without" in body
    assert "](" not in body


def test_the_reminder_links_the_comment_whatever_case_github_gives_the_name(config):
    github = waiting(config, 16)
    address = "https://github.com/Owner/Project/issues/12#issuecomment-1"
    github.comment_store[12][0]["html_url"] = address
    assistant.sweep(github, NOW)
    (body,) = github.posted(12)
    assert f"[the questions above]({address})" in body


def test_the_issue_closes_30_days_after_the_question(config):
    github = reminded(config, 30, 15)
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 30 days without an answer."
    ]
    issue = github.store[12]
    assert (issue["state"], issue["state_reason"]) == ("closed", "not_planned")
    assert issue["rationale"].startswith("No answer to the questions for 30 days")
    (body,) = github.posted(12)
    assert body.startswith("<!-- issue-assistant:closed-unanswered -->")
    assert "@reporter, as soon as you answer here, it reopens" in body
    # The labels stay, so that an answer can reopen the issue.
    assert {"needs-info", "stale"} <= github.labels_of(12)


def test_the_issue_closes_on_the_day_that_the_reminder_named(config):
    """A minute before 15 whole days after the reminder, the sweep of that day
    closes the issue, as the reminder promised."""
    github = reminded(config, 29.99, 14.99)
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 30 days without an answer."
    ]
    assert github.store[12]["rationale"] == (
        "No answer to the questions for 30 days; reminded on 2026-09-22."
    )


def test_a_reminder_posted_after_midnight_keeps_the_day_that_it_named(config):
    """A sweep that starts seconds before midnight names the 15th day after its
    start, and GitHub dates its comment the next day."""
    started = datetime(2026, 9, 22, 23, 59, 50, tzinfo=UTC)
    body = assistant.render_reminder(
        "reporter",
        "en",
        started + timedelta(days=assistant.DEFAULT_LIFECYCLE.warning_days),
    )
    reminder = make_comment(2, "bot", body, 0) | {"created_at": "2026-09-23T00:00:10Z"}
    github = waiting(
        config, 31, labels=("bug", "needs-info", "stale"), comments=(reminder,)
    )
    assert "October 7, 2026" in body
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 31 days without an answer."
    ]


def test_a_reminder_of_an_earlier_version_closes_the_issue_15_days_after_it(config):
    # Its marker doesn't name the day.
    github = reminded(config, 40, 14.99)
    github.comment_store[12][-1]["body"] = assistant.render_marker("reminder")
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 40 days without an answer."
    ]
    github = reminded(config, 40, 14.5)
    github.comment_store[12][-1]["body"] = assistant.render_marker("reminder")
    assert assistant.sweep(github, NOW) == []


def test_a_late_reminder_still_gives_15_days(config):
    github = reminded(config, 40, 10)
    assert assistant.sweep(github, NOW) == []
    assert github.store[12]["state"] == "open"


def reopened_by_hand(config, actor=None, *, reopened=0.2):
    """An issue that the sweep closed 5 days ago for a missing answer, with its
    labels, and that the actor, a maintainer by default, reopened since."""
    github = reminded(config, 35, 20)
    github.comment_store[12].append(
        make_comment(3, "bot", assistant.render_closed_unanswered("reporter", "en"), 5)
    )
    github.event_store[12] += [
        {"event": "closed", "actor": BOT_USER, "created_at": at(5)},
        {
            "event": "reopened",
            "actor": actor or {"login": "maintainer", "type": "User"},
            "created_at": at(reopened),
        },
    ]
    return github


@pytest.mark.parametrize("stale", [True, False])
def test_a_reopening_by_hand_ends_the_waiting(config, stale):
    """A maintainer who reopens an issue that the sweep closed for a missing answer
    takes it over: the next sweep doesn't close it again without a word, also when
    they took away `stale` but not `needs-info`."""
    github = reopened_by_hand(config)
    if not stale:
        github.remove_label(12, "stale")
    assert assistant.sweep(github, NOW) == ["#12: reopened by hand; no longer waiting."]
    assert github.store[12]["state"] == "open"
    assert github.labels_of(12) == {"bug", "needs-triage"}
    assert not github.posted(12)
    # The labels are gone, so the next sweep doesn't see the issue.
    assert assistant.sweep(github, NOW) == []


def test_a_new_question_after_a_reopening_by_hand_starts_a_new_waiting(config):
    """The maintainer reopens the issue and asks again, or labels it needs-info,
    as `/assistant waiting` does: it waits anew, from that question."""
    github = reopened_by_hand(config, reopened=0.3)
    github.event_store[12].append(
        {
            "event": "labeled",
            "label": {"name": "needs-info"},
            "actor": {"login": "maintainer", "type": "User"},
            "created_at": at(0.1),
        }
    )
    assert assistant.sweep(github, NOW) == []
    assert github.store[12]["state"] == "open"
    # The reminder of the earlier waiting no longer counts.
    assert github.labels_of(12) == {"bug", "needs-info"}
    assert not github.posted(12)


def test_a_reopening_by_the_assistant_itself_ends_no_waiting(config):
    """The assistant reopens an issue only for the reporter's answer, which ends the
    waiting by itself; its own reopening is no maintainer's."""
    github = reopened_by_hand(config, BOT_USER)
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 35 days without an answer."
    ]
    assert github.store[12]["state"] == "closed"


def test_a_reopening_without_a_closing_since_the_question_ends_no_waiting(config):
    """Only a reopening after the sweep's closing comment of this waiting counts,
    not one after its other comments, nor one at the moment of the closing."""
    github = reminded(config, 35, 20)
    github.event_store[12].append(
        {
            "event": "reopened",
            "actor": {"login": "maintainer", "type": "User"},
            "created_at": at(10),
        }
    )
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 35 days without an answer."
    ]
    github = reopened_by_hand(config, reopened=5)
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 35 days without an answer."
    ]


def test_a_comment_of_the_reporter_at_the_moment_of_the_question_ends_no_waiting(
    config,
):
    github = reminded(config, 35, 20)
    github.comment_store[12].insert(1, make_comment(5, "reporter", "Hello", 35))
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 35 days without an answer."
    ]


def test_a_reopening_before_the_closing_ends_no_waiting(config):
    """A reopening after an earlier closing, before the question of this waiting,
    leaves it as it is."""
    github = reminded(config, 35, 20)
    github.event_store[12].insert(
        0,
        {
            "event": "reopened",
            "actor": {"login": "maintainer", "type": "User"},
            "created_at": at(50),
        },
    )
    github.comment_store[12].insert(
        0,
        make_comment(
            9, "bot", assistant.render_closed_unanswered("reporter", "en"), 60
        ),
    )
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 35 days without an answer."
    ]


def test_one_issue_waits_from_the_question_to_the_day_that_the_reminder_named(
    config,
):
    """Every morning the sweep starts at 06:41, often some minutes later, and sees
    what the sweeps before wrote, its own label `stale` among it."""
    asked = datetime(2026, 9, 1, 6, 50, tzinfo=UTC)
    github = FakeGitHub(
        config, make_issue(labels=("bug",), created_at=assistant.stamp(asked))
    )
    github.clock = asked
    marker = assistant.render_marker("analysis", lang="en", questions=1)
    github.comment(12, f"{marker}\nWhich version?")
    github.add_labels(12, ["needs-info"])
    done = {}
    for day in range(1, 40):
        # The morning of the reminder starts late, that of the closing on time.
        late = {15: 9, 30: 0}.get(day, day % 7)
        start = datetime.combine(
            asked.date() + timedelta(days=day), datetime.min.time(), UTC
        ) + timedelta(hours=6, minutes=41 + late)
        github.clock = start + timedelta(seconds=20)
        for line in assistant.sweep(github, start):
            done[f"{start:%Y-%m-%d %H:%M}"] = line
    assert done == {
        "2026-09-16 06:50": "#12: reminded the reporter after 15 days.",
        "2026-10-01 06:41": "#12: closed after 30 days without an answer.",
    }
    reminder = github.comment_store[12][1]["body"]
    assert "it closes automatically on October 1, 2026." in reminder
    assert [
        (event["event"], event.get("label", {}).get("name"))
        for event in github.event_store[12]
    ] == [("labeled", "needs-info"), ("labeled", "stale"), ("closed", None)]


def test_the_stale_label_is_restored_while_the_reminder_runs(config):
    github = reminded(config, 20, 5)
    github.store[12]["labels"] = [{"name": "bug"}, {"name": "needs-info"}]
    assistant.sweep(github, NOW)
    assert "stale" in github.labels_of(12)


def test_a_new_question_of_the_maintainer_starts_a_new_period(config):
    github = reminded(config, 20, 5)
    github.comment_store[12].append(
        make_comment(3, "maintainer", "And the log?", 2, "OWNER")
    )
    assert assistant.sweep(github, NOW) == []
    assert "stale" not in github.labels_of(12)


def test_an_answer_the_event_missed_ends_the_waiting(config):
    github = reminded(config, 20, 5)
    github.comment_store[12].append(make_comment(3, "reporter", "Here", 1))
    assert assistant.sweep(github, NOW) == [
        "#12: the reporter answered; no longer waiting."
    ]
    assert github.labels_of(12) == {"bug"}


def test_an_answer_before_the_reminder_ends_the_waiting_too(config):
    github = waiting(config, 10, comments=(make_comment(3, "reporter", "Here", 1),))
    assistant.sweep(github, NOW)
    assert github.labels_of(12) == {"bug"}


@pytest.mark.parametrize(
    ("read", "labeled", "waits"),
    [
        # Written after the AI had read the issue, and before its questions came in.
        (16.01, 16, False),
        # The AI had read it and asks all the same.
        (16.001, 16, True),
        # A maintainer asked anew by hand, a day after.
        (16.01, 15, True),
    ],
)
def test_what_came_in_while_the_ai_read_ends_the_waiting(config, read, labeled, waits):
    github = waiting(config, labeled)
    moment = int((NOW - timedelta(days=read)).timestamp())
    github.comment_store[12] = [
        make_comment(1, "reporter", "I forgot the log: boom", 16.005),
        analysis(2, days_ago=16, questions=1, read=moment),
    ]
    done = assistant.sweep(github, NOW)
    answered = "#12: the reporter answered; no longer waiting."
    assert (answered in done) is not waits
    assert ("needs-info" in github.labels_of(12)) is waits


def test_an_edit_of_the_text_that_the_event_missed_ends_the_waiting(config):
    """The questions ask for an answer in a comment or by an edit of the issue."""
    github = reminded(config, 20, 5)
    github.clock = NOW - timedelta(days=1)
    github.edit(12, "reporter", body=f"{BUG_BODY}\nVersion 1.9.0")
    github.clock = NOW
    assert assistant.sweep(github, NOW) == [
        "#12: the reporter answered; no longer waiting."
    ]
    assert github.labels_of(12) == {"bug"}


@pytest.mark.parametrize(
    "case", ["new title", "someone else", "before the question", "with the question"]
)
def test_other_edits_leave_the_issue_waiting(config, case):
    github = waiting(config, 20)
    github.clock = NOW - timedelta(
        days={"before the question": 20.5, "with the question": 20}.get(case, 1)
    )
    if case == "new title":
        github.edit(12, "reporter", title="The live card stays empty")
    else:
        editor = "maintainer" if case == "someone else" else "reporter"
        github.edit(12, editor, body=f"{BUG_BODY}\nVersion 1.9.0")
    github.clock = NOW
    assert assistant.sweep(github, NOW) == ["#12: reminded the reporter after 20 days."]


def test_a_label_set_by_hand_counts_from_the_label(config):
    # The analysis asked nothing; the maintainer added needs-info 10 days ago.
    github = waiting(config, 10)
    github.store[12]["created_at"] = at(30)
    github.event_store[12][0]["actor"] = {"login": "owner", "type": "User"}
    github.comment_store[12] = [analysis(questions=0, days_ago=29)]
    assert assistant.sweep(github, NOW) == []
    assert not github.writes_made()


@pytest.mark.parametrize("asker", ["analysis", "follow-up", "maintainer"])
def test_the_last_question_starts_the_waiting_whoever_asked_it(config, asker):
    """The reporter answered the first question while the event job was off, so
    the label stayed; a new question 10 days ago waits for a new answer."""
    github = waiting(config, 25)
    asked = assistant.render_marker(asker, lang="en", questions=1)
    question = {
        "analysis": make_comment(4, "bot", asked, 10),
        "follow-up": make_comment(4, "bot", asked, 10),
        "maintainer": make_comment(4, "maintainer", "And the log?", 10, "OWNER"),
    }[asker]
    github.comment_store[12] += [
        make_comment(3, "reporter", "Version 1.9.0", 20),
        question,
    ]
    assert assistant.sweep(github, NOW) == []
    assert github.labels_of(12) == {"bug", "needs-info"}


def test_a_reporter_who_maintains_the_repository_answers_too(config):
    github = waiting(config, 20)
    github.store[12]["author_association"] = "OWNER"
    github.comment_store[12].append(
        make_comment(3, "reporter", "Version 1.9.0", 1, "OWNER")
    )
    assert assistant.sweep(github, NOW) == [
        "#12: the reporter answered; no longer waiting."
    ]


def test_a_label_set_by_hand_counts_from_the_issue(config):
    github = waiting(config, 20)
    github.event_store[12] = []
    github.comment_store[12] = []
    assert assistant.sweep(github, NOW) == ["#12: reminded the reporter after 21 days."]


def test_locked_issues_are_left_alone(config):
    github = waiting(config, 40)
    github.store[12]["locked"] = True
    assert assistant.sweep(github, NOW) == []


def test_a_comment_at_the_moment_of_the_duplicate_notice_objects_to_nothing(config):
    github = possible_duplicate(config, 3, make_comment(51, "reporter", "Hello", 3))
    assert assistant.sweep(github, NOW) == ["#12: closed as a duplicate of #7."]


def test_a_duplicate_closes_three_days_after_the_notice(config):
    github = possible_duplicate(config)
    assert assistant.sweep(github, NOW) == ["#12: closed as a duplicate of #7."]
    issue = github.store[12]
    assert (issue["state"], issue["state_reason"], issue["duplicate_of"]) == (
        "closed",
        "duplicate",
        "I_7",
    )
    assert github.labels_of(12) == {"bug", "duplicate"}
    (body,) = github.posted(12)
    assert body.startswith("<!-- issue-assistant:closed-duplicate of=7 -->")


def test_two_duplicates_that_name_each_other_close_only_one(config):
    github = FakeGitHub(
        config,
        make_issue(7, labels=("bug", "possible-duplicate")),
        make_issue(labels=("bug", "possible-duplicate")),
    )
    for number, other in ((7, 12), (12, 7)):
        body = assistant.render_marker("duplicate", lang="en", duplicate=other)
        github.comment_store[number] = [make_comment(50 + number, "bot", body, 3)]
    lines = assistant.sweep(github, NOW)
    states = {number: github.store[number]["state"] for number in (7, 12)}
    assert sorted(states.values()) == ["closed", "open"]
    (closed,) = [number for number, state in states.items() if state == "closed"]
    (kept,) = [number for number, state in states.items() if state == "open"]
    assert lines == [
        f"#{closed}: closed as a duplicate of #{kept}.",
        f"#{kept}: stays open, the duplicate notice was objected to or is outdated.",
    ]
    assert github.labels_of(kept) == {"bug"}
    assert not github.posted(kept)


def test_a_duplicate_waits_for_the_three_days(config):
    github = possible_duplicate(config, 2.9)
    assert assistant.sweep(github, NOW) == []
    assert github.store[12]["state"] == "open"


@pytest.mark.parametrize(
    ("who", "permission", "role"),
    [
        ("reporter", "read", "read"),
        ("owner", "admin", "admin"),
        ("maintainer", "write", "maintain"),
        ("developer", "write", "write"),
        ("release-manager", "write", "release-manager"),
    ],
    ids=["reporter", "owner", "maintain", "write", "custom role on write"],
)
def test_a_thumbs_down_of_the_reporter_or_a_maintainer_keeps_the_issue_open(
    config, who, permission, role
):
    """Maintainers are the people who may push to the repository; in the repository
    of an organization, its owner is the organization, which never reacts."""
    github = possible_duplicate(config)
    github.permission_store[who] = (permission, role)
    github.reaction_store[50] = [{"content": "-1", "user": {"login": who}}]
    assert assistant.sweep(github, NOW) == [
        "#12: stays open, the duplicate notice was objected to or is outdated."
    ]
    assert github.store[12]["state"] == "open"
    assert "possible-duplicate" not in github.labels_of(12)


def test_other_reactions_do_not_object(config):
    github = possible_duplicate(config)
    github.permission_store["triager"] = ("read", "triage")
    github.reaction_store[50] = [
        {"content": "-1", "user": {"login": "someone"}},
        {"content": "-1", "user": {"login": "triager"}},
        {"content": "+1", "user": {"login": "reporter"}},
        {"content": "+1", "user": {"login": "owner"}},
    ]
    assistant.sweep(github, NOW)
    assert github.store[12]["state"] == "closed"
    # Only a thumbs down of someone other than the reporter needs their permission.
    asked = [call[1] for call in github.calls if "/permission" in call[1]]
    assert asked == [
        "collaborators/someone/permission",
        "collaborators/triager/permission",
    ]


@pytest.mark.parametrize("reporter", ["reporter", None], ids=["reporter", "deleted"])
def test_a_thumbs_down_of_a_deleted_account_objects_to_nothing(config, reporter):
    """GitHub gives the reaction of an account that no longer exists without a
    user, and has no permission for an empty login. Such a reaction neither fails
    the sweep of the issue, every day again, nor stops the closing, also when the
    reporter's account is gone as well."""
    github = possible_duplicate(config)
    github.store[12]["user"] = reporter and {"login": reporter, "type": "User"}
    github.reaction_store[50] = [{"content": "-1", "user": None}]
    assert assistant.sweep(github, NOW) == ["#12: closed as a duplicate of #7."]
    assert github.store[12]["state"] == "closed"
    assert not [call for call in github.calls if "/permission" in call[1]]


def test_a_notice_against_an_untriaged_original_closes_nothing(config):
    """A notice posted before an original had to be triaged or a maintainer's."""
    github = possible_duplicate(config, original_labels=("bug", "needs-triage"))
    assert assistant.sweep(github, NOW) == [
        "#12: stays open, the duplicate notice was objected to or is outdated."
    ]
    assert github.store[12]["state"] == "open"
    assert "possible-duplicate" not in github.labels_of(12)
    github = possible_duplicate(config, original_labels=("bug", "needs-triage"))
    github.store[7]["author_association"] = "COLLABORATOR"
    assert assistant.sweep(github, NOW) == ["#12: closed as a duplicate of #7."]


def test_a_comment_after_the_notice_keeps_the_issue_open(config):
    github = possible_duplicate(config, 3, make_comment(51, "someone", "Different", 1))
    assistant.sweep(github, NOW)
    assert github.store[12]["state"] == "open"


def test_comments_before_the_notice_and_those_of_bots_object_to_nothing(config):
    github = possible_duplicate(
        config, 3, make_comment(51, "renovate[bot]", "Dependency dashboard", 1)
    )
    github.comment_store[12].insert(0, make_comment(49, "someone", "Same here", 4))
    assert assistant.sweep(github, NOW) == ["#12: closed as a duplicate of #7."]


def test_a_closed_original_keeps_the_issue_open(config):
    github = possible_duplicate(config, original_state="closed")
    assistant.sweep(github, NOW)
    assert github.store[12]["state"] == "open"
    assert "possible-duplicate" not in github.labels_of(12)


def test_a_label_without_a_notice_is_left_to_the_maintainer(config):
    github = possible_duplicate(config)
    github.comment_store[12] = []
    assert assistant.sweep(github, NOW) == []
    assert "possible-duplicate" in github.labels_of(12)


def test_a_locked_possible_duplicate_stays_open(config):
    # Its notice is three days old, which closes an unlocked one.
    github = possible_duplicate(config)
    github.store[12]["locked"] = True
    assert assistant.sweep(github, NOW) == []
    assert github.store[12]["state"] == "open"
    assert "possible-duplicate" in github.labels_of(12)
    assert not github.writes_made()


def test_a_duplicate_that_a_maintainer_named_closes_after_the_configured_days(config):
    """The notice, the note of the run and the closing name the same days."""
    config = dataclasses.replace(config, lifecycle=CUSTOM)
    github = FakeGitHub(config, make_issue(7), make_issue())
    plan, _ = command_event(config, github, "/assistant duplicate #7")
    assert plan.notes == [
        "Marked as a duplicate of #7; it closes in 7 days unless someone objects."
    ]
    (notice,) = github.posted(12)
    assert "closes as a duplicate of #7 in 7 days" in notice
    due = NOW + timedelta(days=7)
    assert assistant.sweep(github, due - timedelta(hours=1), lifecycle=CUSTOM) == []
    assert assistant.sweep(github, due, lifecycle=CUSTOM) == [
        "#12: closed as a duplicate of #7."
    ]


def test_an_issue_that_a_setting_exempts_is_not_marked_as_a_duplicate(config):
    lifecycle = assistant.Lifecycle(exempt_assignees=True)
    config = dataclasses.replace(config, lifecycle=lifecycle)
    issue = make_issue(assignees=[{"login": "owner"}])
    github = FakeGitHub(config, make_issue(7), issue)
    plan, _ = command_event(config, github, "/assistant duplicate #7")
    assert plan.notes == ["#12 is exempt (assigned) and never closes as a duplicate."]


def test_the_configured_periods_time_the_reminder(config):
    assert assistant.sweep(waiting(config, 19.5), NOW, lifecycle=CUSTOM) == []
    github = waiting(config, 20)
    assert assistant.sweep(github, NOW, lifecycle=CUSTOM) == [
        "#12: reminded the reporter after 20 days."
    ]
    (body,) = github.posted(12)
    assert body.startswith("<!-- issue-assistant:reminder closes=2026-11-01 -->\n")
    assert "November 1, 2026" in body


def test_the_configured_periods_time_the_closing(config):
    sent = NOW - timedelta(days=25)
    body = assistant.render_reminder("reporter", "en", sent + timedelta(days=25))
    reminder = make_comment(2, "bot", body, 25)
    labels = ("bug", "needs-info", "stale")
    github = waiting(config, 44, labels=labels, comments=(reminder,))
    assert assistant.sweep(github, NOW, lifecycle=CUSTOM) == []
    github = waiting(config, 45, labels=labels, comments=(reminder,))
    assert assistant.sweep(github, NOW, lifecycle=CUSTOM) == [
        "#12: closed after 45 days without an answer."
    ]
    (closing,) = github.posted(12)
    assert "has been missing for 45 days." in closing


def test_a_reminder_without_its_day_closes_after_the_configured_warning():
    reminder = make_comment(2, "bot", assistant.render_marker("reminder"), 0)
    assert assistant.closing_day(reminder, CUSTOM) == (NOW + timedelta(days=25)).date()


def test_a_duplicate_closes_after_the_configured_grace(config):
    assert assistant.sweep(possible_duplicate(config, 6.9), NOW, lifecycle=CUSTOM) == []
    github = possible_duplicate(config, 7)
    assert assistant.sweep(github, NOW, lifecycle=CUSTOM) == [
        "#12: closed as a duplicate of #7."
    ]
    (body,) = github.posted(12)
    assert "as announced 7 days ago." in body


@pytest.mark.parametrize(
    ("days_ago", "mode"), [(59, "release-reply"), (60, "release-reply"), (61, "none")]
)
def test_the_reopen_window_after_a_release_is_configurable(config, days_ago, mode):
    config = dataclasses.replace(config, lifecycle=CUSTOM)
    github = closed_by_release(config, days_ago=days_ago)
    assert comment_after_release(github, config).mode == mode


@pytest.mark.parametrize(("most", "mode"), [(2, "follow-up"), (0, "none")])
def test_the_follow_ups_are_limited_as_configured(config, most, mode):
    config = dataclasses.replace(
        config, lifecycle=assistant.Lifecycle(max_follow_ups=most)
    )
    github = FakeGitHub(config, make_issue(labels=("bug", "needs-info")))
    answer = make_comment(2, "reporter", "Version 2.1", 0)
    github.comment_store[12] = [analysis(questions=1), answer]
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), comment=answer),
        config,
    )
    assert plan.mode == mode
    asked = analysis(questions=1)
    marker = assistant.render_marker("follow-up", lang="en", questions=1)
    follow = make_comment(2, "bot", marker, 1)
    assert assistant.follow_up_due([asked, follow], "reporter", most) == (
        follow if most == 2 else None
    )


def followed_up_once(config, state="open"):
    """An issue whose reporter answered the questions of the first follow-up."""
    github = FakeGitHub(config, make_issue(labels=("bug",), state=state))
    asked = assistant.render_marker("follow-up", lang="en", questions=1)
    github.comment_store[12] = [
        analysis(1, questions=1, days_ago=4),
        make_comment(2, "reporter", "Version 2.1", 3),
        make_comment(3, "bot", asked, 2),
        make_comment(4, "reporter", "Here is the log", 0.1),
    ]
    return github


@pytest.mark.parametrize(("most", "due"), [(1, False), (2, True)])
def test_every_job_keeps_to_the_configured_follow_ups(config, most, due):
    """The apply job, which looks again after the AI wrote, a run by hand, and the
    answer that reopens an issue: each counts up to the configured number."""
    config = dataclasses.replace(
        config, lifecycle=assistant.Lifecycle(max_follow_ups=most)
    )
    github = followed_up_once(config)
    answer = json.dumps(make_follow_up())
    assistant.apply_answer(github, "follow-up", 12, answer, config, "abc")
    assert bool(github.posted(12)) is due
    github = followed_up_once(config)
    payload = {"inputs": {"issue": "12", "mode": "follow-up"}}
    payload["sender"] = {"login": "owner", "type": "User"}
    plan = assistant.handle_event(github, "workflow_dispatch", payload, config, "owner")
    assert (plan.mode == "follow-up") is due
    github = followed_up_once(config, state="closed")
    closing = assistant.render_closed_unanswered("reporter", "en")
    github.comment_store[12].insert(3, make_comment(5, "bot", closing, 0.5))
    github.event_store[12] = [
        {"event": "closed", "actor": BOT_USER, "created_at": at(0.5)}
    ]
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), comment=github.comment_store[12][-1]),
        config,
    )
    assert github.store[12]["state"] == "open"
    assert (plan.mode == "follow-up") is due


def test_a_maintainer_who_reports_an_issue_joins_no_conversation_of_their_own(config):
    """Their answer to the questions of a run by hand is the reporter's, not that of
    a maintainer who takes over."""
    github = followed_up_once(config)
    github.store[12]["author_association"] = "MEMBER"
    for comment in github.comment_store[12]:
        if comment["user"]["login"] == "reporter":
            comment["author_association"] = "MEMBER"
    payload = {"inputs": {"issue": "12", "mode": "follow-up"}}
    payload["sender"] = {"login": "owner", "type": "User"}
    plan = assistant.handle_event(github, "workflow_dispatch", payload, config, "owner")
    assert plan.mode == "follow-up"
    answer = json.dumps(make_follow_up())
    assistant.apply_answer(github, "follow-up", 12, answer, config, "abc")
    assert len(github.posted(12)) == 1


@pytest.mark.parametrize(
    ("language", "phrases"),
    [
        (
            "en",
            (
                "a reminder follows after 20 days and the issue closes after 45 days.",
                "a duplicate of #7 in 7 days,",
                "has been missing for 45 days.",
                "as announced 7 days ago.",
                "closed for more than 90 days,",
            ),
        ),
        (
            "de",
            (
                "Ohne Antwort folgt nach 20 Tagen eine Erinnerung, nach 45 Tagen wird",
                "Das Issue wird in 7 Tagen als Duplikat",
                "Informationen seit 45 Tagen fehlen.",
                "wie vor 7 Tagen angekündigt.",
                "seit mehr als 90 Tagen geschlossen,",
            ),
        ),
        (
            "ru",
            (
                "через 20 дней придёт напоминание, а через 45 дней issue закроется.",
                "через 7 дней issue закроется как дубликат #7,",
                "информации нет уже 45 дней.",
                "как и было объявлено 7 дней назад.",
                "Этот issue закрыт уже 90 дней,",
            ),
        ),
        (
            "zh",
            (
                "如果没有回复，20 天后会发送提醒，45 天后议题将被关闭。",
                "本议题将在 7 天后作为 #7 的重复项关闭。",
                "已经 45 天没有提供",
                "按照 7 天前的通知",
                "本议题已关闭超过 90 天，",
            ),
        ),
    ],
)
def test_the_comments_name_the_configured_days(config, language, phrases):
    lifecycle = dataclasses.replace(CUSTOM, lock_closed_after_days=90)
    config = dataclasses.replace(config, lifecycle=lifecycle)
    analysis_ = assistant.render_analysis(
        make_answer(language=language),
        "reporter",
        assistant.Findings(
            duplicate={"number": 7}, duplicate_reason="The same.", numbers={7}
        ),
        ["The version"],
        [],
        config,
    )
    follow = assistant.render_follow_up(
        make_follow_up(language=language), "reporter", [], ["The log"], config
    )
    texts = [
        analysis_,
        assistant.render_closed_unanswered("reporter", language, lifecycle),
        assistant.render_closed_duplicate(7, language, lifecycle),
        assistant.render_locked(language, lifecycle),
    ]
    for phrase in phrases:
        assert any(phrase in text for text in texts), phrase
    assert phrases[0] in follow


@pytest.mark.parametrize(
    ("language", "named"),
    [
        ("de", ["1 Tag", "2 Tagen"]),
        ("en", ["1 day", "2 days"]),
        ("es", ["1 día", "2 días"]),
        ("fr", ["1 jour", "2 jours"]),
        ("it", ["1 giorno", "2 giorni"]),
        ("nl", ["1 dag", "2 dagen"]),
        ("pt", ["1 dia", "2 dias"]),
        ("ja", ["1 日", "2 日"]),
        ("ko", ["1일", "2일"]),
        ("pl", ["1 dzień", "2 dni"]),
        ("ru", ["1 день", "2 дня"]),
        ("tr", ["1 gün", "2 gün"]),
        ("uk", ["1 день", "2 дні"]),
        ("zh", ["1 天", "2 天"]),
        ("other", ["1 day", "2 days"]),
    ],
)
def test_one_day_is_singular(language, named):
    assert [assistant.days(count, language) for count in (1, 2)] == named


@pytest.mark.parametrize(
    ("language", "named"),
    [
        # Russian and Ukrainian take a third form after 2, 3 and 4 and after the
        # numbers that end in them, but not after 12, 13 and 14.
        (
            "ru",
            "1 день, 2 дня, 4 дня, 5 дней, 11 дней, 12 дней, 14 дней, 21 день, 22 дня, "
            "25 дней, 104 дня, 111 дней, 0 дней",
        ),
        (
            "uk",
            "1 день, 2 дні, 4 дні, 5 днів, 11 днів, 12 днів, 14 днів, 21 день, 22 дні, "
            "25 днів, 104 дні, 111 днів, 0 днів",
        ),
        # Polish says dni after every number but 1, and English days.
        (
            "pl",
            "1 dzień, 2 dni, 4 dni, 5 dni, 11 dni, 12 dni, 14 dni, 21 dni, 22 dni, "
            "25 dni, 104 dni, 111 dni, 0 dni",
        ),
        (
            "en",
            "1 day, 2 days, 4 days, 5 days, 11 days, 12 days, 14 days, 21 days, "
            "22 days, 25 days, 104 days, 111 days, 0 days",
        ),
    ],
)
def test_a_number_of_days_takes_the_form_that_the_number_asks_for(language, named):
    counts = (1, 2, 4, 5, 11, 12, 14, 21, 22, 25, 104, 111, 0)
    assert ", ".join(assistant.days(count, language) for count in counts) == named


def test_no_text_names_a_period_of_its_own():
    """The periods are settings: a number of days in a text would contradict a
    repository that changed them."""
    units = {
        re.sub(r"^\d+\s*", "", assistant.days(count, language))
        for language in assistant.LANGUAGES
        for count in (1, 2, 5)
    }
    alternatives = "|".join(map(re.escape, sorted(units, key=len, reverse=True)))
    # A digit before a unit, also without a space as in 30天 or 30일, and the
    # English and German number words with a space, as those languages write them.
    period = re.compile(
        rf"\d\s*(?:{alternatives})"
        r"|\b(?:one|two|three|four|five|ein|einem|zwei|drei|vier|fünf) "
        rf"(?:Tage|{alternatives})\b"
    )
    for language, texts in assistant.TEXT.items():
        for key, text in texts.items():
            assert not period.search(text), (language, key)


def exempt(issue, case):
    """The issue, made exempt in the way of the case, and the lifecycle with it."""
    if case == "label":
        issue["labels"].append({"name": "Pinned"})
        return assistant.DEFAULT_LIFECYCLE, "labeled Pinned"
    if case == "assignee":
        issue["assignees"] = [{"login": "maintainer"}]
        return assistant.Lifecycle(exempt_assignees=True), "assigned"
    issue["reactions"] = {"+1": 5, "-1": 0}
    return assistant.Lifecycle(exempt_upvotes=5), "5 👍"


@pytest.mark.parametrize("case", ["label", "assignee", "upvotes"])
def test_an_exempt_issue_is_neither_reminded_nor_closed(config, case):
    github = waiting(config, 40)
    lifecycle, _ = exempt(github.store[12], case)
    assert assistant.sweep(github, NOW, lifecycle=lifecycle) == []
    assert not github.writes_made()
    # Exempted after its reminder, it no longer closes, and loses stale.
    github = reminded(config, 40, 25)
    lifecycle, why = exempt(github.store[12], case)
    assert assistant.sweep(github, NOW, lifecycle=lifecycle) == [
        f"#12: exempt ({why}); it no longer closes."
    ]
    assert github.store[12]["state"] == "open"
    assert github.labels_of(12) >= {"needs-info"} and "stale" not in github.labels_of(
        12
    )


def test_assignees_and_upvotes_exempt_only_when_configured():
    issue = make_issue(assignees=[{"login": "maintainer"}], reactions={"+1": 4})
    assert assistant.exemption(issue, assistant.DEFAULT_LIFECYCLE) == ""
    assert assistant.exemption(issue, assistant.Lifecycle(exempt_upvotes=5)) == ""
    assert (
        assistant.exemption(make_issue(), assistant.Lifecycle(exempt_assignees=True))
        == ""
    )
    assert assistant.exemption(make_issue(reactions=None), CUSTOM) == ""


@pytest.mark.parametrize("case", ["label", "assignee", "upvotes"])
def test_an_exempt_duplicate_stays_open(config, case):
    github = possible_duplicate(config)
    lifecycle, why = exempt(github.store[12], case)
    assert assistant.sweep(github, NOW, lifecycle=lifecycle) == [
        f"#12: stays open, exempt ({why})."
    ]
    assert github.store[12]["state"] == "open"
    assert "possible-duplicate" not in github.labels_of(12)
    assert github.posted(12) == []


SEARCH_FOR_LOCKING = (
    "SEARCH",
    f'repo:{REPOSITORY} is:issue is:closed is:unlocked closed:<2026-07-09 -label:"pinned" '
    '-label:"security"',
    None,
)


def test_issues_closed_long_ago_are_locked_with_one_line(config):
    github = FakeGitHub(
        config, closed_long_ago(), closed_long_ago(13, days=90), make_issue(14)
    )
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == [
        "#12: locked, closed for more than 90 days."
    ]
    assert SEARCH_FOR_LOCKING in github.calls
    issue = github.store[12]
    assert (issue["locked"], issue["active_lock_reason"]) == (True, "resolved")
    (body,) = github.posted(12)
    assert body.startswith("<!-- issue-assistant:locked -->\n")
    assert "closed for more than 90 days, so I locked it." in body
    assert not github.store[13]["locked"] and not github.store[14]["locked"]
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == []


def test_a_german_issue_gets_the_line_in_german(config):
    github = FakeGitHub(config, closed_long_ago())
    marker = assistant.render_marker("analysis", lang="de", questions=0)
    github.comment_store[12] = [make_comment(1, "bot", marker, 100)]
    assistant.sweep(github, NOW, lifecycle=LOCKING)
    assert "seit mehr als 90 Tagen geschlossen" in github.posted(12)[-1]


def test_nothing_is_locked_by_default(config):
    github = FakeGitHub(config, closed_long_ago(days=4000))
    assert assistant.sweep(github, NOW) == []
    assert not any(call[0] == "SEARCH" for call in github.calls)


@pytest.mark.parametrize("case", ["label", "assignee", "upvotes"])
def test_exempt_issues_stay_unlocked(config, case):
    github = FakeGitHub(config, closed_long_ago())
    lifecycle, _ = exempt(github.store[12], case)
    lifecycle = dataclasses.replace(lifecycle, lock_closed_after_days=90)
    assert assistant.sweep(github, NOW, lifecycle=lifecycle) == []
    assert not github.writes_made()


def test_the_search_leaves_out_the_exempt_issues_that_it_can(config):
    lifecycle = assistant.Lifecycle(
        exempt_labels=("keep", 'say "hi"'),
        exempt_assignees=True,
        lock_closed_after_days=90,
    )
    github = FakeGitHub(config, closed_long_ago(labels=('say "hi"',)))
    assert assistant.sweep(github, NOW, lifecycle=lifecycle) == []
    (search,) = [call[1] for call in github.calls if call[0] == "SEARCH"]
    assert search.endswith('closed:<2026-07-09 -label:"keep" no:assignee')


def test_an_issue_that_someone_unlocked_stays_unlocked(config):
    github = FakeGitHub(config, closed_long_ago())
    github.event_store[12] = [
        {"event": "locked", "actor": BOT_USER, "created_at": at(50)},
        {"event": "unlocked", "actor": {"login": "owner"}, "created_at": at(40)},
    ]
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == []
    assert not github.writes_made()


def objected_duplicate(**changes):
    """An issue closed long ago as a duplicate, whose reporter objected since."""
    issue = closed_long_ago(
        labels=("bug", "duplicate", "needs-triage"), state_reason="duplicate"
    )
    return {**issue, **changes}


def objection_comments():
    return [
        make_comment(1, "bot", assistant.render_closed_duplicate(7, "en"), 91),
        make_comment(2, "reporter", "This is another bug.", 80),
    ]


def test_an_objection_to_a_duplicate_closing_keeps_the_issue_unlocked(config):
    """The reporter was told that a comment is enough: the issue stays open to the
    conversation until a maintainer answered it."""
    github = FakeGitHub(config, objected_duplicate())
    github.comment_store[12] = objection_comments()
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == []
    assert not github.writes_made()
    github.comment_store[12].append(make_comment(3, "owner", "Same.", 70, "MEMBER"))
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == [
        "#12: locked, closed for more than 90 days."
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"labels": [{"name": "bug"}, {"name": "duplicate"}]},
        {"state_reason": "completed"},
    ],
    ids=["needs-triage removed", "closed again as completed"],
)
def test_a_maintainers_decision_on_an_objection_lets_the_lock_come(config, changes):
    """A maintainer who removed `needs-triage`, or reopened the issue and closed it
    for another reason, decided without a comment: the issue locks as any other."""
    github = FakeGitHub(config, objected_duplicate(**changes))
    github.comment_store[12] = objection_comments()
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == [
        "#12: locked, closed for more than 90 days."
    ]


def test_a_locked_issue_that_the_search_still_finds_is_left_alone(config, monkeypatch):
    github = FakeGitHub(config)
    monkeypatch.setattr(
        github, "search_issues_where", lambda _: [closed_long_ago(locked=True)]
    )
    assert assistant.lock_closed(github, NOW, LOCKING) == []


def test_a_failed_lock_gets_its_line_once(config):
    github = FakeGitHub(config, closed_long_ago())
    github.fail(r"^PUT issues/12/lock$")
    with pytest.raises(assistant.SweepIncomplete):
        assistant.sweep(github, NOW, lifecycle=LOCKING)
    github.failures.clear()
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == [
        "#12: locked, closed for more than 90 days."
    ]
    assert len(github.posted(12)) == 1 and github.store[12]["locked"]


def test_a_sweep_locks_at_most_25_issues(config):
    issues = [closed_long_ago(number) for number in range(1, 28)]
    github = FakeGitHub(config, *issues)
    # Someone unlocked the oldest; it takes none of the 25.
    github.event_store[1] = [{"event": "unlocked", "created_at": at(5)}]
    assert len(assistant.sweep(github, NOW, lifecycle=LOCKING)) == 25
    assert not github.store[27]["locked"]
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == [
        "#27: locked, closed for more than 90 days."
    ]
    assert not github.store[1]["locked"]


def test_more_than_a_page_of_skipped_issues_hides_none_after_them(config):
    issues = [closed_long_ago(number) for number in range(1, 103)]
    github = FakeGitHub(config, *issues)
    for number in range(1, 102):
        github.event_store[number] = [{"event": "unlocked", "created_at": at(5)}]
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == [
        "#102: locked, closed for more than 90 days."
    ]
    searches = [call for call in github.calls if call[0] == "SEARCH"]
    assert len(searches) == 2


def test_the_search_stops_at_the_1000_results_that_github_returns(monkeypatch):
    github = assistant.GitHub(REPOSITORY)
    pages = []

    def full_page(args):
        pages.append(args[1])
        return {"items": [{"number": len(pages)}] * 100}

    monkeypatch.setattr(github, "_gh", full_page)
    assert len(list(github.search_issues_where("is:closed"))) == 1000
    assert pages[-1].endswith("&per_page=100&page=10") and len(pages) == 10


# Long lists, which GitHub gives in pages of at most 100


def test_the_fake_gives_a_reader_that_does_not_page_one_page(config):
    github = FakeGitHub(config)
    github.comment_store[12] = make_comments(150)
    assert len(github.rest("issues/12/comments")) == 30
    second = github.rest("issues/12/comments?per_page=100&page=2")
    assert [comment["id"] for comment in second] == list(range(101, 151))
    assert len(github.rest("issues/12/comments?per_page=100", pages=True)) == 150


def long_lists(github):
    """Each reader of a list of the REST API, and its 150 items, which take two
    pages of 100: a reader that read only the first would miss 50."""
    numbers = range(1, 151)
    github.comment_store[12] = make_comments(150)
    github.event_store[12] = [
        {"event": "mentioned", "actor": BOT_USER, "created_at": at(1)} for _ in numbers
    ]
    github.reaction_store[1] = [
        {"content": "+1", "user": {"login": f"fan{number}"}} for number in numbers
    ]
    for number in numbers:
        github.store[number] = make_issue(number, labels=("stale",), user=BOT_USER)
    github.label_store = [
        {"name": f"topic {number}", "color": "ededed", "node_id": f"L_{number}"}
        for number in numbers
    ]
    github.alert_store = [make_alert(number) for number in numbers]
    since = NOW - timedelta(days=30)
    return {
        "comments": lambda: github.comments(12),
        "events": lambda: github.events(12),
        "reactions": lambda: github.reactions(1),
        "open issues": lambda: github.open_issues("stale"),
        "every open issue": github.every_open_issue,
        "issues of the assistant": github.issues_of_the_assistant,
        "issues since": lambda: github.issues_since(since),
        # Those of #12 and those of the issue that the reactions are on.
        "comments since": lambda: github.comments_since(since),
        "labels": github.labels,
        "alerts": github.open_alerts,
    }


@pytest.mark.parametrize(
    "reader",
    [
        "comments",
        "events",
        "reactions",
        "open issues",
        "every open issue",
        "issues of the assistant",
        "issues since",
        "comments since",
        "labels",
        "alerts",
    ],
)
def test_every_list_is_read_to_its_last_page(config, reader):
    github = FakeGitHub(config)
    assert len(long_lists(github)[reader]()) == 150


@pytest.mark.parametrize("reader", ["comments", "events"])
def test_a_sweep_that_remembers_an_issue_remembers_its_last_page(config, reader):
    """The morning sweep keeps the comments and events of an issue for its digest.
    With the first page alone, it would miss a late answer, and close the issue."""
    github = FakeGitHub(config)
    read = long_lists(github)[reader]
    github.remember()
    assert len(read()) == 150
    assert len(read()) == 150


def test_the_closed_issues_of_a_label_are_read_to_the_last_page_without_pulls(config):
    github = FakeGitHub(config)
    for number in range(1, 152):
        github.store[number] = make_issue(
            number, labels=("needs-triage",), state="closed"
        )
    # REST lists the pull requests among the issues.
    github.store[151]["pull_request"] = {"number": 151}
    found = github.closed_issues_labeled("needs-triage")
    assert [issue["number"] for issue in found] == list(range(150, 0, -1))


def test_the_alerts_of_a_pull_request_are_read_to_the_last_page(config):
    github = FakeGitHub(config)
    github.alert_store = [make_alert(number, pull_request=7) for number in range(150)]
    assert len(github.open_alerts(7)) == 150
    # Code scanning that isn't set up has no alerts to read.
    github.alert_error = "gh api: Code scanning is not enabled for this repository"
    assert github.open_alerts() is None


def test_the_milestone_is_found_on_any_page(config):
    github = FakeGitHub(config, make_issue())
    github.milestone_store = [
        {"number": number, "title": f"v1.{number}.0", "state": "closed"}
        for number in range(1, 151)
    ]
    github.set_milestone(12, "v1.140.0", "2026-10-07T00:00:00Z")
    assert github.store[12]["milestone"] == 140
    assert len(github.milestone_store) == 150


def long_thread(config):
    """An issue that waits for its reporter, with 150 comments, more than a page
    holds: the analysis with its question is comment 120, the reporter answered in
    comment 140, five days ago, and others wrote the rest."""
    github = waiting(config, 20)
    github.store[12]["created_at"] = at(41)
    github.comment_store[12] = [
        *make_comments(119, oldest=40, newest=21),
        analysis(120, 20, questions=1),
        *make_comments(19, first=121, oldest=19, newest=6),
        make_comment(140, "reporter", "Version 1.9.0", 5),
        *make_comments(10, first=141, oldest=4, newest=0.5),
    ]
    return github


def test_the_sweep_reads_the_answer_on_the_second_page_of_comments(config):
    github = long_thread(config)
    assert assistant.sweep(github, NOW) == [
        "#12: the reporter answered; no longer waiting."
    ]
    assert github.labels_of(12) == {"bug"}


def test_an_answer_on_the_second_page_of_comments_gets_its_follow_up(config):
    github = long_thread(config)
    answer = github.comment_store[12][139]
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), comment=answer),
        config,
    )
    assert (plan.issue, plan.mode, plan.answers["id"]) == (12, "follow-up", 120)


def test_the_sweep_finds_the_label_after_a_page_of_other_events(config):
    # A busy issue: the label that the waiting counts from comes after 120 other
    # events, ten days ago; the issue is 60 days old.
    github = FakeGitHub(config, make_issue(labels=("bug", "needs-info"), days_ago=60))
    github.event_store[12] = [
        {
            "event": "mentioned",
            "actor": {"login": "someone", "type": "User"},
            "created_at": at(60 - index * 0.4),
        }
        for index in range(120)
    ] + [
        {
            "event": "labeled",
            "label": {"name": "needs-info"},
            "actor": BOT_USER,
            "created_at": at(10),
        }
    ]
    assert assistant.sweep(github, NOW) == []
    assert not github.writes_made()


def test_an_objection_after_a_page_of_other_reactions_counts(config):
    github = possible_duplicate(config)
    github.reaction_store[50] = [
        {"content": "+1", "user": {"login": f"fan{number}"}} for number in range(120)
    ] + [{"content": "-1", "user": {"login": "reporter"}}]
    assert assistant.sweep(github, NOW) == [
        "#12: stays open, the duplicate notice was objected to or is outdated."
    ]
    assert github.store[12]["state"] == "open"


@pytest.mark.parametrize("label", ["needs-info", "possible-duplicate"])
def test_the_sweep_never_takes_a_pull_request_for_an_issue(config, label):
    """REST lists the pull requests among the issues, so one that a maintainer gave
    a label of the sweep comes with them: it gets no reminder, and the sweep doesn't
    close it, as it would close the issue of the same age."""
    for pull_request in (False, True):
        github = waiting(config, 40, labels=("bug", label))
        github.store[7] = make_issue(7, labels=("bug",))
        marker = assistant.render_marker(
            "analysis", lang="en", questions=1, duplicate=7
        )
        github.comment_store[12] = [make_comment(1, "bot", marker, 40)]
        if pull_request:
            github.store[12]["pull_request"] = {"url": "x"}
        assert (assistant.sweep(github, NOW) == []) is pull_request
        assert (github.writes_made() == []) is pull_request


def test_a_sweep_names_what_each_of_its_steps_did(config):
    github = two_waiting(config)
    github.store[14] = make_issue(14, labels=("bug",))
    github.pull_store = [make_pull(fixes=(14,))]
    github.store[7] = make_issue(7, labels=("bug",))
    github.store[15] = make_issue(15, labels=("bug", "possible-duplicate"))
    marker = assistant.render_marker("analysis", lang="en", questions=0, duplicate=7)
    github.comment_store[15] = [make_comment(50, "bot", marker, 3)]
    github.store[16] = closed_long_ago(16)
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == [
        "#14: fixed by #40; closes with the next release.",
        "#13: reminded the reporter after 16 days.",
        "#12: reminded the reporter after 16 days.",
        "#15: closed as a duplicate of #7.",
        "#16: locked, closed for more than 90 days.",
    ]


def test_a_locked_or_exempt_issue_keeps_the_sweep_from_no_other(config):
    """The sweep reads #13 before #12, and #11 before #12 where it locks."""
    github = two_waiting(config)
    github.store[13]["locked"] = True
    assert assistant.sweep(github, NOW) == ["#12: reminded the reporter after 16 days."]
    github = FakeGitHub(
        config, closed_long_ago(11, reactions={"+1": 5}), closed_long_ago(12)
    )
    lifecycle = dataclasses.replace(LOCKING, exempt_upvotes=5)
    assert assistant.sweep(github, NOW, lifecycle=lifecycle) == [
        "#12: locked, closed for more than 90 days."
    ]


def test_one_issue_that_github_fails_stops_no_other(config, capsys):
    github = two_waiting(config)
    # The sweep handles #13 first.
    github.fail("^GET issues/13/comments")
    with pytest.raises(assistant.SweepIncomplete) as caught:
        assistant.sweep(github, NOW)
    assert caught.value.done == ["#12: reminded the reporter after 16 days."]
    (failure,) = caught.value.failed
    assert failure.startswith("#13: gh api: HTTP 502")
    assert f"::warning::{failure}" in capsys.readouterr().out
    assert "stale" in github.labels_of(12) and "stale" not in github.labels_of(13)


def test_a_step_of_the_sweep_that_github_fails_stops_no_other(config):
    github = two_waiting(config)
    github.fail("pullRequests\\(states: MERGED")
    github.fail("^GET issues\\?state=open&labels=fixed-in-next-release")
    github.fail("^GET issues\\?state=open&labels=possible-duplicate")
    with pytest.raises(assistant.SweepIncomplete) as caught:
        assistant.sweep(github, NOW)
    assert caught.value.done == [
        "#13: reminded the reporter after 16 days.",
        "#12: reminded the reporter after 16 days.",
    ]
    assert [line.split(":")[0] for line in caught.value.failed] == [
        "Marking the fixed issues",
        "Closing the released issues",
        "The issues labeled possible-duplicate",
    ]


def test_a_fix_marks_every_issue_but_the_one_that_github_fails(config):
    github = FakeGitHub(
        config, make_issue(13, labels=("bug",)), make_issue(labels=("bug",))
    )
    # #99 doesn't exist (any more): nothing to mark, and no failure.
    github.pull_store = [make_pull(fixes=(12, 13, 99))]
    github.fail("^GET issues/12$")
    with pytest.raises(assistant.SweepIncomplete) as caught:
        assistant.sweep(github, NOW)
    assert caught.value.done == ["#13: fixed by #40; closes with the next release."]
    assert [line.split(":")[0] for line in caught.value.failed] == ["#12"]


def test_the_labels_of_a_fix_come_before_its_notice(config):
    github = merged(config)
    github.fail("^POST issues/12/comments", server_error())
    with pytest.raises(assistant.SweepIncomplete) as caught:
        assistant.sweep(github, NOW)
    # The summary names what the step wrote before GitHub stopped it.
    assert caught.value.done == [
        "remove needs-info from #12",
        "remove stale from #12",
        "add fixed-in-next-release to #12",
        "Failed: comment on #12",
    ]
    # The label, which closes the issue with the release, is never lost, and the
    # fixed issue no longer waits for its reporter.
    assert github.labels_of(12) == {"bug", "fixed-in-next-release"}
    github.failures.clear()
    assert assistant.sweep(github, NOW) == []
    assert assistant.sweep(github, NOW + timedelta(days=40)) == []
    assert not github.posted(12)
    assert github.store[12]["state"] == "open"


@pytest.mark.parametrize("read", [r"^GET releases\?per_page=100", r"^GET compare/"])
def test_the_labels_of_a_fix_come_before_its_releases_are_read(config, read):
    # The run of the merge failed, and the sweep asks whether a release ships the fix.
    github = merged(config, make_pull(days_ago=3), days_ago=10)
    github.release_store = release_history(10, 2)
    github.contained = {(f"{40:040x}", "v1.10.0")}
    github.fail(read, server_error())
    with pytest.raises(assistant.SweepIncomplete) as caught:
        assistant.sweep(github, NOW)
    assert caught.value.done == [
        "remove needs-info from #12",
        "remove stale from #12",
        "add fixed-in-next-release to #12",
    ]
    # The fixed issue no longer waits for its reporter, while GitHub still fails.
    assert github.labels_of(12) == {"bug", "fixed-in-next-release"}
    with pytest.raises(assistant.SweepIncomplete):
        assistant.sweep(github, NOW + timedelta(days=40))
    assert not github.posted(12)
    assert github.store[12]["state"] == "open"
    # Only the notice is lost: the release closes the issue once GitHub reads again.
    github.failures.clear()
    assert assistant.sweep(github, NOW + timedelta(days=40)) == [
        "#12: closed, released in v1.10.0."
    ]


def test_a_release_closes_every_issue_but_the_one_that_github_fails(config):
    github = released(config, pulls=[make_pull(fixes=(12, 13), days_ago=3)])
    github.store[13] = make_issue(
        13, labels=("bug", "fixed-in-next-release"), days_ago=10
    )
    github.event_store[13] = github.event_store[12]
    github.fail("^GET issues/13/events")
    with pytest.raises(assistant.SweepIncomplete) as caught:
        assistant.sweep(github, NOW)
    assert caught.value.done == ["#12: closed, released in v1.10.0."]
    assert [line.split(":")[0] for line in caught.value.failed] == ["#13"]
    assert github.store[12]["state"] == "closed"


def test_a_closing_that_github_stopped_is_completed_without_a_second_comment(config):
    github = released(config)
    github.fail("closeIssue|^PATCH issues/12$", server_error())
    with pytest.raises(assistant.SweepIncomplete):
        assistant.sweep(github, NOW)
    # The label stays until the issue is closed, so the next sweep finds it.
    assert "fixed-in-next-release" in github.labels_of(12)
    github.failures.clear()
    assert assistant.sweep(github, NOW) == ["#12: closed, released in v1.10.0."]
    assert github.store[12]["state"] == "closed"
    assert len(github.posted(12)) == 1


def test_a_closing_of_an_unanswered_issue_is_never_posted_twice(config):
    github = reminded(config, 30, 15)
    github.fail("closeIssue|^PATCH issues/12$", server_error())
    with pytest.raises(assistant.SweepIncomplete):
        assistant.sweep(github, NOW)
    github.failures.clear()
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 30 days without an answer."
    ]
    assert len(github.posted(12)) == 1


def test_a_closing_of_a_duplicate_is_never_posted_twice(config):
    github = possible_duplicate(config)
    github.fail("closeIssue|^PATCH issues/12$", server_error())
    with pytest.raises(assistant.SweepIncomplete):
        assistant.sweep(github, NOW)
    github.failures.clear()
    assert assistant.sweep(github, NOW) == ["#12: closed as a duplicate of #7."]
    assert len(github.posted(12)) == 1


def test_one_sweep_marks_a_fix_reminds_and_closes_a_duplicate_at_once(config):
    """A repository on a morning: #12 waited 30 days, but a pull request fixed it
    yesterday, #13 waits for its reminder, and #14 is a duplicate of #7."""
    github = waiting(config, 30, labels=("bug", "needs-info", "stale"))
    github.comment_store[12].append(
        make_comment(2, "bot", assistant.render_reminder("reporter", "en", NOW), 15)
    )
    github.store[13] = make_issue(
        13, author="other", labels=("bug", "needs-info"), days_ago=17
    )
    github.event_store[13] = [
        {
            "event": "labeled",
            "label": {"name": "needs-info"},
            "actor": BOT_USER,
            "created_at": at(16),
        }
    ]
    github.comment_store[13] = [analysis(3, days_ago=16, questions=1)]
    github.store[7] = make_issue(7, labels=("bug",), days_ago=60)
    github.store[14] = make_issue(
        14, author="third", labels=("bug", "needs-triage", "possible-duplicate")
    )
    notice = assistant.render_marker("analysis", lang="en", questions=0, duplicate=7)
    github.comment_store[14] = [make_comment(50, "bot", notice, 3)]
    github.pull_store = [make_pull()]
    assert assistant.sweep(github, NOW) == [
        "#12: fixed by #40; closes with the next release.",
        "#13: reminded the reporter after 16 days.",
        "#14: closed as a duplicate of #7.",
    ]
    assert github.store[12]["state"] == "open"
    assert github.labels_of(12) == {"bug", "fixed-in-next-release"}
    assert github.labels_of(13) == {"bug", "needs-info", "stale"}
    assert (github.store[14]["state"], github.store[7]["state"]) == ("closed", "open")


# A large repository


def waiting_issues(config, count):
    """`count` issues whose question is old enough for the reminder, the newest of them
    asked the longest ago, and before them one that is exempt."""
    exempt = make_issue(
        1, labels=("needs-info",), days_ago=90, assignees=[{"login": "owner"}]
    )
    issues = [
        make_issue(10 + index, labels=("needs-info",), days_ago=20 + index / 100)
        for index in range(count)
    ]
    github = FakeGitHub(config, exempt, *issues)
    for issue in github.store.values():
        asked = analysis(issue["number"] * 10, days_ago=days_since(issue), questions=1)
        github.comment_store[issue["number"]] = [asked]
    return github


def days_since(issue):
    return (NOW - assistant.moment(issue["created_at"])).total_seconds() / 86400


def spend(github, monkeypatch, requests):
    """Let the hourly limit end after so many requests over REST."""
    rest = github.rest
    left = [requests]

    def limited(path, **options):
        if not left[0]:
            raise rate_limited()
        left[0] -= 1
        return rest(path, **options)

    monkeypatch.setattr(github, "rest", limited)
    return left


def test_a_sweep_without_requests_left_ends_and_the_next_goes_on(
    config, monkeypatch, capsys
):
    """It decided for every issue before it wrote anything, so in a repository where
    more waited than an hour has requests, no sweep ever reminded anyone."""
    lifecycle = dataclasses.replace(config.lifecycle, exempt_assignees=True)
    github = waiting_issues(config, 250)
    reminded = []
    for _ in range(4):
        before = {number for number in github.store if github.posted(number)}
        with monkeypatch.context() as patched:
            left = spend(github, patched, 500)
            done = assistant.sweep(github, NOW, False, lifecycle)
        after = {number for number in github.store if github.posted(number)}
        reminded.append(sorted(after - before))
        said = capsys.readouterr().out
        if left[0]:
            break
        note = (
            "The issues labeled needs-info: the hourly limit of requests to GitHub is "
            "used up; the next sweep goes on where this one stopped."
        )
        assert done[-1] == note and f"::notice::{note} gh api: API rate" in said
        assert "::warning::" not in said
    # Those that waited longest came first, and each got one reminder.
    assert reminded[0] == list(range(160, 260))
    numbers = [number for sweep in reminded for number in sweep]
    assert sorted(numbers) == list(range(10, 260))
    assert all(len(github.posted(number)) == 1 for number in numbers)
    # What an issue needs a person for costs its requests last.
    assert "stale" not in github.labels_of(1)


def test_an_exempt_issue_is_read_after_all_others(config):
    github = waiting_issues(config, 3)
    lifecycle = dataclasses.replace(config.lifecycle, exempt_assignees=True)
    assistant.sweep(github, NOW, False, lifecycle)
    read = [
        int(path.split("/")[1])
        for method, path, _ in github.calls
        if method == "GET" and re.fullmatch(r"issues/\d+/comments\?per_page=100", path)
    ]
    assert list(dict.fromkeys(read)) == [12, 11, 10, 1]


def test_what_a_step_wrote_before_the_limit_stands_in_the_summary(config):
    github = waiting(config, 15)
    github.fail("^POST issues/12/labels", rate_limited())
    *written, note = assistant.sweep(github, NOW, False, config.lifecycle)
    assert written == ["comment on #12", "Failed: add stale to #12"]
    assert note.startswith("The issues labeled needs-info: the hourly limit of")
