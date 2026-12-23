"""The events of an issue: what each starts, and what reopens a closed one."""

from datetime import timedelta

import pytest

import issue_assistant as assistant
from scenes import (
    LOCKING,
    OWNER,
    TICKED_NOTE,
    closed_by_release,
    closed_long_ago,
    closed_unanswered,
    comment_after_release,
    possible_duplicate,
    reminded,
    said,
)
from support import (
    BOT_USER,
    BOX_TICKED,
    BOX_UNTICKED,
    BUG_BODY,
    NOW,
    REPOSITORY,
    FakeGitHub,
    analysis,
    at,
    event,
    make_comment,
    make_issue,
    make_release,
)


def test_only_the_assistant_s_own_comments_carry_markers():
    body = assistant.render_marker("analysis", lang="en", questions=1)
    assert assistant.marker(make_comment(1, "bot", body, 0)) == (
        "analysis",
        {"lang": "en", "questions": "1"},
    )
    # A person who copies the marker does not speak for the assistant.
    assert assistant.marker(make_comment(2, "reporter", body, 0)) is None
    assert assistant.marker(make_comment(3, "bot", "No marker", 0)) is None


def test_only_the_assistant_s_marked_comments_are_its_own_in_the_context():
    """Another workflow posts as github-actions[bot] too: without the marker, its
    comment is no earlier word of the assistant."""
    assert (
        assistant.describe_author(analysis(), "reporter")
        == "the issue assistant (you, earlier)"
    )
    other = make_comment(3, "bot", "Deployed to the preview.", 0)
    assert assistant.describe_author(other, "reporter") == "@github-actions[bot]"


def test_the_json_of_an_answer_runs_from_its_first_brace_to_its_last():
    assert assistant.answer_json('Here: {"a": {"b": 1}}.') == {"a": {"b": 1}}


def test_a_made_up_key_of_40_characters_shows_whole():
    key = "X-" * 20
    assert assistant.key_path("answer", key) == f'answer["{key}"]'


def test_a_long_token_with_a_plus_or_an_equals_sign_mixes_like_a_key():
    token = "Abcdefghijklmnopqrstuvwxyz0123456789abcd"
    assert not assistant.mixes_like_a_key(token)
    assert assistant.mixes_like_a_key(token[:-1] + "+")
    assert assistant.mixes_like_a_key(token[:-1] + "=")


@pytest.mark.parametrize(
    ("token", "noise"),
    [
        # One change of case in five pairs of letters, and at most 3.5 letters in a
        # run of lower case on average.
        ("aaaAAA", True),
        ("aaaaaaAa", True),
        ("aaaAAAA", False),
        ("aaaaAA", False),
        ("aaaaaA", False),
    ],
)
def test_a_token_reads_like_noise_up_to_the_bounds_of_a_random_key(token, noise):
    assert assistant.reads_like_noise(token) is noise


def test_a_string_of_toml_escapes_each_control_character():
    assert assistant.toml_string("a\nb\tc\rd\x01") == '"a\\nb\\tc\\rd\\u0001"'


def test_an_excerpt_cuts_only_a_longer_text_and_ends_at_a_word():
    assert assistant.excerpt("abcde", 5) == "abcde"
    assert assistant.excerpt("abc defgh", 5) == "abc…"


def test_the_few_form_leaves_out_12_to_14_of_each_hundred():
    assert assistant.plural_form(22, "ru") == "few"
    assert assistant.plural_form(112, "ru") == "other"


def test_bots_and_maintainers_are_recognized():
    assert assistant.is_bot(BOT_USER)
    assert assistant.is_bot({"login": "renovate[bot]"})
    assert not assistant.is_bot({"login": "reporter", "type": "User"})
    assert not assistant.is_bot(None)
    # GitHub's type alone, as it spells it, makes a bot.
    assert assistant.is_bot({"login": "helper", "type": "Bot"})
    assert assistant.is_maintainer({"author_association": "OWNER"})
    assert assistant.is_maintainer({"author_association": "COLLABORATOR"})
    assert not assistant.is_maintainer({"author_association": "CONTRIBUTOR"})


def test_a_follow_up_is_due_only_after_the_assistant_s_own_questions():
    asked = analysis(questions=1)
    answer = make_comment(2, "reporter", "Here it is", 0)
    assert assistant.follow_up_due([asked, answer], "reporter") is asked
    assert not assistant.follow_up_due([analysis(questions=0), answer], "reporter")
    assert not assistant.follow_up_due([answer], "reporter")
    maintainer = make_comment(3, "maintainer", "Thanks, I'll look", 0.5, "OWNER")
    assert not assistant.follow_up_due([asked, maintainer, answer], "reporter")


def test_follow_ups_are_limited():
    asked = analysis(questions=1)
    follow = [
        make_comment(
            index,
            "bot",
            assistant.render_marker("follow-up", lang="en", questions=1),
            1,
        )
        for index in range(2, 2 + assistant.DEFAULT_LIFECYCLE.max_follow_ups)
    ]
    assert not assistant.follow_up_due([asked, *follow], "reporter")
    assert assistant.follow_up_due([asked, *follow[:-1]], "reporter") is follow[-2]


# Events


def test_a_new_issue_gets_its_area_and_an_analysis(config):
    issue = make_issue(labels=("bug",))
    github = FakeGitHub(config, issue)
    plan = assistant.handle_event(github, "issues", event("opened", issue), config)
    assert (plan.issue, plan.mode) == (12, "triage")
    assert github.labels_of(12) == {"bug", "area: cards", "needs-triage"}


def test_a_maintainer_s_issue_gets_labels_but_no_analysis(config):
    issue = make_issue(author="maintainer", association="OWNER")
    github = FakeGitHub(config, issue)
    plan = assistant.handle_event(
        github, "issues", event("opened", issue, "maintainer"), config
    )
    assert plan.mode == "none"
    assert "area: cards" in github.labels_of(12)


@pytest.mark.parametrize("kind", ["pull request", "bot"])
def test_pull_requests_and_bots_are_ignored(config, kind):
    issue = make_issue()
    if kind == "pull request":
        issue["pull_request"] = {"url": "x"}
    github = FakeGitHub(config, issue)
    sender = "dependabot[bot]" if kind == "bot" else "reporter"
    plan = assistant.handle_event(
        github, "issues", event("opened", issue, sender), config
    )
    assert plan.mode == "none"
    assert not github.writes_made()


@pytest.mark.parametrize("title", [None, "The live card stays empty"])
def test_an_edit_by_the_reporter_answers_the_assistant_s_questions(config, title):
    github = FakeGitHub(config, make_issue(labels=("bug", "needs-info", "stale")))
    github.comment_store[12] = [analysis(questions=1)]
    edited = {"title": title} if title else {}
    changes = github.edit(12, "reporter", body=f"{BUG_BODY}\nVersion 1.9.0", **edited)
    plan = assistant.handle_event(
        github, "issues", event("edited", github.issue(12), changes=changes), config
    )
    assert plan.mode == "follow-up"
    assert github.labels_of(12) == {"bug"}


def test_other_edits_change_nothing(config):
    issue = make_issue(labels=("bug", "needs-info"))
    github = FakeGitHub(config, issue)
    changes = {"body": {"from": BUG_BODY}}
    nothing = (12, "none", ["Edit without a pending question."])
    plan = assistant.handle_event(
        github, "issues", event("edited", issue, "someone", changes=changes), config
    )
    assert (plan.issue, plan.mode, plan.notes) == nothing
    plan = assistant.handle_event(
        github, "issues", event("edited", make_issue(), changes=changes), config
    )
    assert (plan.issue, plan.mode, plan.notes) == nothing
    assert not github.writes_made()


def test_a_new_title_answers_nothing(config):
    """A reporter who fixes a typo in the title answers no question, and gives the AI
    nothing new to read; the issue goes on waiting, and the reminder comes."""
    github = FakeGitHub(config, make_issue(labels=("bug", "needs-info", "stale")))
    github.comment_store[12] = [analysis(questions=1)]
    changes = github.edit(12, "reporter", title="The live card stays empty")
    assert changes == {"title": {"from": "Issue 12"}}
    plan = assistant.handle_event(
        github, "issues", event("edited", github.issue(12), changes=changes), config
    )
    assert (plan.issue, plan.mode, plan.notes) == (
        12,
        "none",
        ["A new title alone answers nothing."],
    )
    assert github.labels_of(12) == {"bug", "needs-info", "stale"}
    assert not github.writes_made()


def test_the_reporter_s_comment_ends_the_waiting(config):
    issue = make_issue(labels=("bug", "needs-info"))
    github = FakeGitHub(config, issue)
    answer = make_comment(5, "reporter", "Version 2.0.2", 0)
    github.comment_store[12] = [analysis(questions=1), answer]
    plan = assistant.handle_event(
        github, "issue_comment", event("created", issue, comment=answer), config
    )
    assert plan.mode == "follow-up"
    assert "needs-info" not in github.labels_of(12)


def test_the_answer_to_the_maintainer_needs_no_follow_up(config):
    issue = make_issue(labels=("bug", "needs-info"))
    github = FakeGitHub(config, issue)
    question = make_comment(4, "maintainer", "Which version?", 1, "OWNER")
    answer = make_comment(5, "reporter", "2.0.2", 0)
    github.comment_store[12] = [analysis(questions=1, days_ago=2), question, answer]
    plan = assistant.handle_event(
        github, "issue_comment", event("created", issue, comment=answer), config
    )
    assert plan.mode == "none"
    assert "needs-info" not in github.labels_of(12)


def test_a_comment_without_a_pending_question_changes_nothing(config):
    issue = make_issue()
    github = FakeGitHub(config, issue)
    comment = make_comment(5, "reporter", "Any news?", 0)
    plan = assistant.handle_event(
        github, "issue_comment", event("created", issue, comment=comment), config
    )
    assert (plan.issue, plan.mode, plan.notes) == (12, "none", [])
    assert not github.writes_made()


def test_any_comment_stops_the_duplicate_closing(config):
    issue = make_issue(labels=("bug", "possible-duplicate"))
    github = FakeGitHub(config, issue)
    comment = make_comment(5, "someone", "Mine is different", 0)
    plan = assistant.handle_event(
        github, "issue_comment", event("created", issue, "someone", comment), config
    )
    assert plan.mode == "none"
    assert "possible-duplicate" not in github.labels_of(12)


def test_a_maintainer_s_comment_is_checked_for_a_question(config):
    issue = make_issue(labels=("bug", "stale"))
    github = FakeGitHub(config, issue)
    comment = make_comment(5, "maintainer", "Can you send the log?", 0, "OWNER")
    github.comment_store[12] = [comment]
    plan = assistant.handle_event(
        github, "issue_comment", event("created", issue, "maintainer", comment), config
    )
    assert plan.mode == "maintainer-reply"
    # A new question starts a new waiting period.
    assert "stale" not in github.labels_of(12)


def test_a_maintainer_s_comment_on_a_waiting_or_own_issue_is_not_checked(config):
    comment = make_comment(5, "maintainer", "Any news?", 0, "OWNER")
    for issue in (
        make_issue(labels=("bug", "needs-info")),
        make_issue(author="maintainer", association="OWNER"),
    ):
        github = FakeGitHub(config, issue)
        # The questions of the analysis, which only the reporter's answer takes up.
        github.comment_store[12] = [analysis(questions=1), comment]
        plan = assistant.handle_event(
            github,
            "issue_comment",
            event("created", issue, "maintainer", comment),
            config,
        )
        assert (plan.issue, plan.mode, plan.notes) == (12, "none", [])
        assert not github.writes_made()


def test_other_people_s_comments_change_nothing(config):
    issue = make_issue(labels=("bug", "needs-info"))
    github = FakeGitHub(config, issue)
    comment = make_comment(5, "someone", "Same here", 0)
    # The questions of the analysis, which only the reporter's answer takes up.
    github.comment_store[12] = [analysis(questions=1), comment]
    plan = assistant.handle_event(
        github, "issue_comment", event("created", issue, "someone", comment), config
    )
    assert (plan.issue, plan.mode, plan.notes) == (12, "none", [])
    assert github.labels_of(12) == {"bug", "needs-info"}
    assert not github.writes_made()


def test_an_answer_reopens_an_issue_closed_without_one(config):
    github = closed_unanswered(config)
    answer = make_comment(9, "reporter", "Sorry, here is the log", 0)
    github.comment_store[12].append(answer)
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), comment=answer),
        config,
    )
    assert (plan.issue, plan.mode, plan.notes) == (
        12,
        "follow-up",
        ["Reopened after the reporter's answer."],
    )
    # The follow-up answers the questions of the analysis.
    assert plan.answers["id"] == 1
    assert github.store[12]["state"] == "open"
    assert github.labels_of(12) == {"bug", "needs-triage"}
    (reopened,) = github.posted(12)
    assert "I reopened the issue" in reopened and "@reporter" in reopened


def test_an_edit_reopens_an_issue_closed_without_an_answer(config):
    """The questions offer an answer by an edit of the issue, and the closing
    comment promises that an answer reopens it: an edit of the text does, as a
    comment does."""
    github = closed_unanswered(config)
    changes = github.edit(12, "reporter", body=f"{BUG_BODY}\nVersion 1.9.0")
    plan = assistant.handle_event(
        github, "issues", event("edited", github.issue(12), changes=changes), config
    )
    assert (plan.issue, plan.mode, plan.notes) == (
        12,
        "follow-up",
        ["Reopened after the reporter's answer."],
    )
    # The follow-up answers the questions of the analysis.
    assert plan.answers["id"] == 1
    assert github.store[12]["state"] == "open"
    assert github.labels_of(12) == {"bug", "needs-triage"}
    (reopened,) = github.posted(12)
    assert "I reopened the issue" in reopened and "@reporter" in reopened


def test_an_answer_saved_with_a_tick_reopens_the_issue_without_the_ai(config):
    """An edit that adds the answer and ticks the box of the form reopens the issue
    closed without an answer, and the mute stops its follow-up."""
    github = closed_unanswered(config)
    github.store[12]["body"] = BOX_UNTICKED
    changes = github.edit(12, "reporter", body=f"The log says this.\n\n{BOX_TICKED}")
    plan = assistant.handle_event(
        github, "issues", event("edited", github.issue(12), changes=changes), config
    )
    assert plan.mode == "none"
    assert plan.notes[:2] == [TICKED_NOTE, "Reopened after the reporter's answer."]
    assert github.store[12]["state"] == "open"
    assert github.labels_of(12) == {"bug", "needs-triage", "assistant-muted"}


@pytest.mark.parametrize(
    "case",
    [
        "other person",
        "closed by a person",
        "no marker",
        "released",
        "duplicate",
        "locked",
    ],
)
def test_other_edits_of_closed_issues_leave_them_closed(config, case):
    """Only the closing for a missing answer promises that an edit of the reporter
    reopens the issue; after a release or as a duplicate, a comment does."""
    github = closed_unanswered(config)
    editor = "someone" if case == "other person" else "reporter"
    if case == "closed by a person":
        github.event_store[12][-1]["actor"] = {"login": "maintainer", "type": "User"}
    if case == "no marker":
        github.comment_store[12] = github.comment_store[12][:1]
    for kind in ("released", "duplicate"):
        if case == kind:
            name = "closed-duplicate" if kind == "duplicate" else kind
            closing = f"{assistant.render_marker(name, lang='en')}\nClosed"
            github.comment_store[12][-1] = make_comment(2, "bot", closing, 0.5)
    if case == "locked":
        # The sweep locked it; its reporter may still edit its text.
        github.store[12]["locked"] = True
    changes = github.edit(12, editor, body=f"{BUG_BODY}\nVersion 1.9.0")
    plan = assistant.handle_event(
        github,
        "issues",
        event("edited", github.issue(12), editor, changes=changes),
        config,
    )
    why = {
        "other person": "Edit without a pending question.",
        "closed by a person": "Closed by a person: stays closed.",
        "locked": "Locked: stays closed.",
    }.get(case, "Not closed for a missing answer.")
    assert (plan.issue, plan.mode, plan.notes) == (12, "none", [why])
    assert github.store[12]["state"] == "closed"
    assert github.labels_of(12) == {"bug", "needs-info", "stale"}
    assert not github.writes_made()


def test_a_reopened_issue_without_the_assistant_s_questions_goes_to_the_maintainer(
    config,
):
    github = closed_unanswered(config, questions=0)
    answer = make_comment(9, "reporter", "Here is the log", 0)
    github.comment_store[12].append(answer)
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), comment=answer),
        config,
    )
    assert plan.mode == "none"
    assert github.store[12]["state"] == "open"


def test_an_answer_reopens_an_issue_that_the_sweep_closed_while_the_reporter_answered(
    config, monkeypatch
):
    """The sweep reads the comments, the reporter answers, the event job ends the
    waiting and removes its labels, and then the sweep closes the issue: the next
    comment of the reporter reopens it all the same, as the closing promises."""
    github = reminded(config, 30, 15)
    answer = make_comment(9, "reporter", "Here is the log", 0)
    read = github.comments

    def comments(number):
        found = read(number)
        if answer not in github.comment_store[12]:
            github.comment_store[12].append(answer)
            assistant.handle_event(
                github,
                "issue_comment",
                event("created", github.issue(12), comment=answer),
                config,
            )
        return found

    monkeypatch.setattr(github, "comments", comments)
    assert assistant.sweep(github, NOW) == [
        "#12: closed after 30 days without an answer."
    ]
    assert github.store[12]["state"] == "closed"
    assert github.labels_of(12) == {"bug"}
    again = make_comment(10, "reporter", "Did you see the log?", 0)
    github.comment_store[12].append(again)
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), comment=again),
        config,
    )
    assert github.store[12]["state"] == "open"
    assert "Reopened after the reporter's answer." in plan.notes


@pytest.mark.parametrize(
    "case",
    [
        "other person",
        "closed by a person",
        "no marker",
        "closed by another workflow since",
        "reopened at the moment of the closing comment",
    ],
)
def test_other_closed_issues_stay_closed(config, case):
    github = closed_unanswered(config)
    commenter = "someone" if case == "other person" else "reporter"
    if case == "closed by a person":
        github.event_store[12][-1]["actor"] = {"login": "maintainer", "type": "User"}
    if case == "no marker":
        github.comment_store[12] = github.comment_store[12][:1]
    if case == "closed by another workflow since":
        # An answer reopened it, and a workflow of the repository closed it again.
        github.event_store[12] += [
            {"event": "reopened", "actor": BOT_USER, "created_at": at(0.4)},
            {"event": "closed", "actor": BOT_USER, "created_at": at(0.1)},
        ]
    if case == "reopened at the moment of the closing comment":
        # The comment belongs to the closing before the reopening.
        github.event_store[12] += [
            {"event": "reopened", "actor": BOT_USER, "created_at": at(0.5)},
            {"event": "closed", "actor": BOT_USER, "created_at": at(0.1)},
        ]
    comment = make_comment(9, commenter, "Hello", 0)
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), commenter, comment),
        config,
    )
    why = {
        "other person": "Comment on a closed issue.",
        "closed by a person": "Closed by a person: stays closed.",
    }.get(case, "Not closed for a missing answer.")
    assert (plan.issue, plan.mode, plan.notes) == (12, "none", [why])
    assert github.store[12]["state"] == "closed"


OBJECTED = ["The reporter objected to the closing as a duplicate: needs triage."]


def object_to_the_closing(github, config, comment_id, days_later):
    """The event of a comment of the reporter on #12, `days_later` days after NOW."""
    github.clock = NOW + timedelta(days=days_later)
    comment = make_comment(comment_id, "reporter", "Not the same.", -days_later)
    github.comment_store[12].append(comment)
    return assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), comment=comment),
        config,
    )


def test_an_objection_to_a_duplicate_closing_waits_on_the_maintainers(config):
    """The closing comment tells the reporter that a comment is enough for the
    maintainers to reopen the issue: the comment gives it `needs-triage`, and the
    digest lists it until a maintainer answers."""
    github = possible_duplicate(config)
    assert assistant.sweep(github, NOW) == ["#12: closed as a duplicate of #7."]
    assert "needs-triage" not in github.labels_of(12)
    plan = object_to_the_closing(github, config, 60, 1)
    assert (plan.issue, plan.mode, plan.notes) == (12, "none", OBJECTED)
    # Whether it is a duplicate is the maintainers' call: it stays closed, and the
    # assistant says nothing.
    issue = github.store[12]
    assert (issue["state"], issue["state_reason"]) == ("closed", "duplicate")
    assert github.labels_of(12) == {"bug", "duplicate", "needs-triage"}
    assert github.posted(12) == []
    # A second comment adds nothing; the digest counts from the first.
    writes = len(github.writes_made())
    assert object_to_the_closing(github, config, 61, 2).notes == OBJECTED
    assert len(github.writes_made()) == writes
    _, sections = assistant.report(github, config, NOW + timedelta(days=4), "schedule")
    assert "**Waiting on the maintainers: 1**" in sections
    assert (
        f"- [#12](https://github.com/{REPOSITORY}/issues/12): the reporter objected"
        " to the closing as a duplicate 3 days ago"
    ) in sections
    # A maintainer's answer ends the waiting, though the label stays.
    github.comment_store[12].append(make_comment(62, "owner", "Same.", -3, "MEMBER"))
    _, sections = assistant.report(github, config, NOW + timedelta(days=4), "schedule")
    assert "**Waiting on the maintainers: 0**" in sections


@pytest.mark.parametrize("author", ["reporter", "maintainer"])
def test_a_missed_not_duplicate_keeps_the_issue_open(config, author):
    """The event job carries the command out and takes `possible-duplicate` away. Where
    it never ran, as in an outage, the sweep closed the issue against the very words of
    its reporter: no other command says anything about the duplicate."""
    association = "NONE" if author == "reporter" else "OWNER"
    said = make_comment(60, author, "/assistant not-duplicate", 2, association)
    github = possible_duplicate(config, 3, said)
    assert assistant.sweep(github, NOW) == [
        "#12: stays open, the duplicate notice was objected to or is outdated."
    ]
    assert github.store[12]["state"] == "open" and github.posted(12) == []
    # Any other command says nothing of it.
    said["body"] = "/assistant again"
    github = possible_duplicate(config, 3, said)
    assert assistant.sweep(github, NOW) == ["#12: closed as a duplicate of #7."]


def test_the_reporter_s_not_duplicate_after_the_closing_waits_on_the_maintainers(
    config,
):
    """The closing comment asks for a comment if it was a mistake, and the command is
    one: refused as a command on a closed issue, it reached nobody."""
    github = possible_duplicate(config)
    assistant.sweep(github, NOW)
    github.clock = NOW + timedelta(days=1)

    def said(author, association, number):
        comment = make_comment(
            number, author, "/assistant not-duplicate", -1, association
        )
        github.comment_store[12].append(comment)
        plan = assistant.handle_event(
            github,
            "issue_comment",
            event("created", github.issue(12), author, comment),
            config,
        )
        return plan.notes, [item["content"] for item in github.reaction_store[number]]

    refused = ["#12 is closed; only mute and unmute work on a closed issue."]
    # A maintainer reopens it by hand.
    assert said("maintainer", "OWNER", 60) == (refused, ["confused"])
    assert "needs-triage" not in github.labels_of(12)
    assert said("reporter", "NONE", 61) == (OBJECTED, ["eyes"])
    assert github.store[12]["state"] == "closed"
    assert "needs-triage" in github.labels_of(12)
    _, sections = assistant.report(github, config, NOW + timedelta(days=4), "schedule")
    assert "the reporter objected to the closing as a duplicate 3 days ago" in sections
    # The lock waits with it.
    locking = assistant.Lifecycle(lock_closed_after_days=30)
    assert assistant.lock_issue(github, github.issue(12), locking) == []
    # Not on a locked issue, nor on one that was closed as anything else.
    for change in ({"locked": True}, {"locked": False, "state_reason": "completed"}):
        github.store[12].update(change)
        assert said("reporter", "NONE", 62 + len(change)) == (refused, ["confused"])


def closed_duplicate(**changes):
    """#12, which the assistant closed as a duplicate of #7 three days ago; an
    objection gave it `needs-triage`."""
    changes.setdefault("labels", ("bug", "duplicate", "needs-triage"))
    changes.setdefault("state_reason", "duplicate")
    return make_issue(state="closed", days_ago=10, closed_at=at(3), **changes)


@pytest.mark.parametrize(
    "case",
    [
        "objected",
        "a maintainer answered",
        "a command",
        "before the closing",
        "only others wrote",
        "closed unanswered since",
        "closed as completed",
        "locked",
        "a maintainer's own issue",
    ],
)
def test_the_digest_lists_an_objection_to_a_duplicate_closing(config, case):
    changes = {
        "locked": {"locked": True},
        "a maintainer's own issue": {"author": "owner", "association": "OWNER"},
        "closed as completed": {"state_reason": "completed"},
    }.get(case, {})
    github = FakeGitHub(config, closed_duplicate(**changes))
    closing = assistant.render_closed_duplicate(7, "en")
    author = "owner" if case == "a maintainer's own issue" else "reporter"
    text = "/assistant again" if case == "a command" else "Not the same."
    objection = make_comment(52, author, text, 2)
    comments = {
        "a maintainer answered": [objection, said(53, "owner", 1, "MEMBER")],
        "before the closing": [said(49, "reporter", 4)],
        "only others wrote": [said(53, "someone", 2)],
        "closed unanswered since": [
            objection,
            make_comment(
                53, "bot", assistant.render_closed_unanswered("reporter", "en"), 1
            ),
        ],
    }.get(case, [objection])
    github.comment_store[12] = [
        make_comment(51, "bot", closing, 3),
        make_comment(54, "bot", "A comment of a bot", 1.5),
        *comments,
    ]
    found = assistant.objected_closings(github, NOW)
    if case == "objected":
        assert found == [
            assistant.Waiting(
                assistant.moment(at(2)),
                12,
                0,
                "the reporter objected to the closing as a duplicate 2 days ago",
            )
        ]
    else:
        assert found == []
    assert github.writes == []


@pytest.mark.parametrize(
    "case",
    [
        "wrote",
        "not muted",
        "without needs-triage",
        "closed as not planned since",
        "a maintainer answered",
        "closed as a duplicate since",
    ],
)
def test_the_digest_lists_a_comment_after_the_release_of_a_muted_issue(config, case):
    """The closing comment of a muted issue sends the reporter's comment to the
    maintainers: it waits on them, also long after the release."""
    labels = {
        "not muted": ("bug", "needs-triage"),
        "without needs-triage": ("bug", "assistant-muted"),
    }.get(case, ("bug", "assistant-muted", "needs-triage"))
    reason = "not_planned" if case == "closed as not planned since" else "completed"
    github = FakeGitHub(
        config,
        make_issue(
            state="closed",
            days_ago=90,
            closed_at=at(60),
            labels=labels,
            state_reason=reason,
        ),
    )
    closing = assistant.render_released(
        "reporter", make_release(), [40], "en", muted=True
    )
    comments = {
        "a maintainer answered": [said(53, "owner", 1, "MEMBER")],
        "closed as a duplicate since": [
            make_comment(54, "bot", assistant.render_closed_duplicate(7, "en"), 1)
        ],
    }.get(case, [])
    github.comment_store[12] = [
        make_comment(51, "bot", closing, 60),
        make_comment(52, "reporter", "Still broken.", 50),
        *comments,
    ]
    found = assistant.objected_closings(github, NOW)
    if case == "wrote":
        assert found == [
            assistant.Waiting(
                assistant.moment(at(50)),
                12,
                0,
                "the reporter wrote after the release, on a muted issue 50 days ago",
            )
        ]
    else:
        assert found == []


def test_the_digest_reads_no_comments_of_an_issue_that_a_person_closed(config):
    """Every new issue gets `needs-triage`, and one that a maintainer closes keeps it:
    the digest read the comments of each of them every morning, a request each, until
    the requests that a repository has for the hour were spent."""
    closed = [
        make_issue(number, state="closed", state_reason=reason, closed_at=at(2))
        for number, reason in ((20, "completed"), (21, "not_planned"), (22, None))
    ]
    github = FakeGitHub(config, closed_duplicate(), *closed)
    github.comment_store[12] = []
    github.calls.clear()
    assert assistant.objected_closings(github, NOW) == []
    comments = [path for _, path, *_ in github.calls if "/comments" in path]
    assert comments == ["issues/12/comments?per_page=100"]
    # Those that a person closed, which GitHub lists first, hide no objection.
    github.comment_store[12] = [
        make_comment(51, "bot", assistant.render_closed_duplicate(7, "en"), 3),
        said(52, "reporter", 2),
    ]
    assert [item.number for item in assistant.objected_closings(github, NOW)] == [12]


def test_a_comment_after_the_release_of_a_muted_issue_keeps_it_unlocked(config):
    github = FakeGitHub(
        config,
        closed_long_ago(
            labels=("bug", "assistant-muted", "needs-triage"),
            state_reason="completed",
        ),
    )
    closing = assistant.render_released(
        "reporter", make_release(), [40], "en", muted=True
    )
    github.comment_store[12] = [
        make_comment(1, "bot", closing, 91),
        make_comment(2, "reporter", "Still broken.", 80),
    ]
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == []
    assert not github.writes_made()
    github.comment_store[12].append(make_comment(3, "owner", "Thanks.", 70, "MEMBER"))
    assert assistant.sweep(github, NOW, lifecycle=LOCKING) == [
        "#12: locked, closed for more than 90 days."
    ]


def test_the_engine_decides_about_a_comment_after_the_release(config):
    github = closed_by_release(config)
    plan = comment_after_release(github, config)
    assert (plan.issue, plan.mode) == (12, "release-reply")
    # The event job only names the task; nothing is reopened yet.
    assert github.store[12]["state"] == "closed" and github.posted(12) == []


@pytest.mark.parametrize("case", ["other person", "too late"])
def test_other_comments_after_the_release_change_nothing(config, case):
    github = closed_by_release(config, days_ago=40 if case == "too late" else 2)
    author = "someone" if case == "other person" else "reporter"
    plan = comment_after_release(github, config, author)
    assert plan.mode == "none" and github.store[12]["state"] == "closed"
    if case == "too late":
        assert plan.notes == ["The release closed this issue long ago."]


@pytest.mark.parametrize("days_ago", [2, 40])
def test_a_comment_after_the_release_of_a_muted_issue_goes_to_the_maintainers(
    config, days_ago
):
    """No AI reads it, so its closing comment sent it to the maintainers, also
    after the window of the reopening: needs-triage puts it into the digest."""
    github = closed_by_release(config, days_ago=days_ago)
    github.store[12]["labels"].append({"name": "assistant-muted"})
    plan = comment_after_release(github, config)
    assert (plan.mode, plan.notes) == (
        "none",
        ["The reporter wrote after the release of a muted issue: needs triage."],
    )
    assert github.labels_of(12) == {"bug", "assistant-muted", "needs-triage"}
    assert github.store[12]["state"] == "closed" and github.posted(12) == []
    assert assistant.runs_of(github.comment_store[12][1]) == []
    # Another comment of the reporter adds nothing.
    writes = len(github.writes_made())
    comment_after_release(github, config)
    assert len(github.writes_made()) == writes
    # Someone else's comment changes nothing.
    github = closed_by_release(config)
    github.store[12]["labels"].append({"name": "assistant-muted"})
    plan = comment_after_release(github, config, "someone")
    assert plan.notes == ["Comment on a closed issue."]
    assert github.labels_of(12) == {"bug", "assistant-muted"}


def test_a_run_by_hand_starts_the_chosen_task(config):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    # The reporter answered the questions of the analysis: a follow-up is due.
    github.comment_store[12] = [
        analysis(questions=1, days_ago=1),
        make_comment(2, "reporter", "Here it is", 0),
    ]
    payload = {"inputs": {"issue": "12", "mode": "follow-up"}, "sender": OWNER}
    plan = assistant.handle_event(github, "workflow_dispatch", payload, config)
    assert (plan.issue, plan.mode) == (12, "follow-up")
    assert "area: cards" in github.labels_of(12)
    github.comment_store[12] = []
    payload = {"inputs": {"issue": "12"}, "sender": OWNER}
    plan = assistant.handle_event(github, "workflow_dispatch", payload, config)
    assert plan.mode == "triage"


@pytest.mark.parametrize("case", ["pull request", "unknown mode"])
def test_a_run_by_hand_refuses_pull_requests_and_unknown_tasks(config, case):
    issue = make_issue()
    if case == "pull request":
        issue["pull_request"] = {"url": "x"}
    github = FakeGitHub(config, issue)
    mode = "chat" if case == "unknown mode" else "triage"
    with pytest.raises(assistant.AssistantError):
        assistant.handle_event(
            github,
            "workflow_dispatch",
            {"inputs": {"issue": "12", "mode": mode}, "sender": OWNER},
            config,
        )


def test_unknown_events_are_noted(config):
    github = FakeGitHub(config, make_issue())
    plan = assistant.handle_event(
        github, "issues", event("labeled", make_issue()), config
    )
    assert plan.mode == "none" and "not handled" in plan.notes[0]
