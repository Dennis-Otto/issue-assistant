"""A run of the AI whose task has gone by its turn, while it waited for a runner: the
event job names no task then, `context` has the AI skip the run, and nothing is posted.
"""

import json

import pytest

import issue_assistant as assistant
from scenes import closed_by_release, closed_unanswered
from support import (
    BOX_TICKED,
    BOX_TICKED_HTML,
    BOX_UNTICKED,
    BOX_UNTICKED_HTML,
    BUG_BODY,
    REPOSITORY,
    FakeGitHub,
    analysis,
    at,
    discussion_comment,
    discussion_event,
    event,
    make_answer,
    make_comment,
    make_discussion,
    make_issue,
    run_main,
)

OWNER = {"association": "OWNER"}


def by_maintainer(comment_id, body, days_ago=0.0, **changes):
    return make_comment(comment_id, "maintainer", body, days_ago, **OWNER, **changes)


def said(why):
    """The reason as the start of a sentence."""
    return why[0].upper() + why[1:]


def minutes(count):
    return count / 24 / 60


def context(monkeypatch, tmp_path, root, github, mode, payload, **env):
    """The outputs of `context` in the run of the event, and what its log says."""
    path = tmp_path / "event.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    (tmp_path / "output").unlink(missing_ok=True)
    code, outputs, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        *("context", "--issue", "12", "--mode", mode),
        GITHUB_EVENT_PATH=str(path),
        **env,
    )
    assert code == 0
    return outputs


def new_issue(github, **changes):
    """The event of the issue 12 as it was opened, a while before the AI's turn."""
    return event("opened", make_issue(days_ago=minutes(30), **changes))


# The first analysis


@pytest.mark.parametrize(
    ("comments", "changes", "why"),
    [
        (
            [by_maintainer(1, "Thanks, that is fixed on main.", minutes(5))],
            {},
            "a maintainer answered on #12",
        ),
        ([], {"state": "closed"}, "#12 is closed"),
        ([], {"locked": True}, "#12 is locked"),
        ([], {"labels": ("bug", "assistant-muted")}, "the assistant is muted on #12"),
        (
            [by_maintainer(1, "/assistant mute", minutes(5))],
            {},
            "the assistant is muted on #12",
        ),
        ([analysis(days_ago=40)], {}, "#12 has a first analysis"),
    ],
)
def test_no_first_analysis_starts_once_the_conversation_moved_on(
    monkeypatch, tmp_path, root, config, capsys, comments, changes, why
):
    github = FakeGitHub(config, make_issue(days_ago=minutes(30), **changes))
    github.comment_store[12] = comments
    outputs = context(monkeypatch, tmp_path, root, github, "triage", new_issue(github))
    assert outputs == ""
    assert (
        f"::notice::{said(why)}, so the AI skips this run; nothing is posted and nothing "
        "spent.\n"
    ) in capsys.readouterr().out
    assert not (root / ".issue-assistant" / "issue.md").exists()


@pytest.mark.parametrize(
    "comments",
    [
        [],
        # Another reader, a bot, a command of a maintainer, a comment that GitHub shows
        # collapsed, and one from before the issue came to this repository.
        [make_comment(1, "someone", "Same here", minutes(5))],
        [make_comment(1, "app[bot]", "Thanks!", minutes(5), "MEMBER")],
        [by_maintainer(1, "/assistant waiting", minutes(5))],
        [by_maintainer(1, "Oops", minutes(5), minimized={"reason": "outdated"})],
        [by_maintainer(1, "This belongs there.", 3)],
        # A mute that a maintainer ended again.
        [
            by_maintainer(1, "/assistant mute", minutes(6)),
            by_maintainer(2, "/assistant unmute", minutes(5)),
        ],
    ],
)
def test_the_first_analysis_starts_whatever_else_was_written(
    monkeypatch, tmp_path, root, config, comments
):
    github = FakeGitHub(config, make_issue(days_ago=minutes(30)))
    github.comment_store[12] = comments
    outputs = context(monkeypatch, tmp_path, root, github, "triage", new_issue(github))
    assert "\nread-at=" in outputs


def test_the_event_job_names_no_task_on_an_issue_that_a_maintainer_answered(config):
    """The run of a new issue can wait for the one of an edit before it."""
    issue = make_issue(days_ago=minutes(30))
    github = FakeGitHub(config, issue)
    github.comment_store[12] = [by_maintainer(1, "Fixed on main.", minutes(5))]
    plan = assistant.handle_event(github, "issues", event("opened", issue), config)
    assert plan.mode == "none"
    assert plan.notes == ["A maintainer answered on #12: no AI run."]


def test_a_maintainer_who_answers_while_the_ai_reads_gets_no_comment_after_theirs(
    monkeypatch, tmp_path, root, config
):
    """The labels still help, and what the AI found stands in the summary of the run,
    but neither needs-info nor possible-duplicate, which belong to the comment."""
    github = FakeGitHub(config, make_issue(days_ago=minutes(30)))
    github.comment_store[12] = [by_maintainer(1, "Fixed on main.", minutes(1))]
    path = tmp_path / "event.json"
    path.write_text(json.dumps(new_issue(github)), encoding="utf-8")
    answer = make_answer(areas=["area: cards"], missing_information=["The log."])
    apply = ("apply", "--issue", "12", "--mode", "triage")
    given = {"RESULT": json.dumps(answer), "GITHUB_EVENT_PATH": str(path)}
    code, _, summary = run_main(monkeypatch, tmp_path, root, github, *apply, **given)
    assert code == 0 and github.posted(12) == []
    assert github.labels_of(12) == {"bug", "needs-triage", "area: cards"}
    assert "A maintainer answered on #12 while the AI read it: no comment" in summary
    assert "- The log." in summary and "issue-assistant:analysis" in summary
    # Asked for by hand, it is posted all the same.
    path.write_text(json.dumps({"inputs": {"issue": "12"}}), encoding="utf-8")
    run_main(monkeypatch, tmp_path, root, github, *apply, **given)
    assert len(github.posted(12)) == 1


# The box of the opt-out


@pytest.mark.parametrize("reading", ["rendered", "cleaned"])
def test_a_box_that_the_reporter_ticked_while_the_run_waited_keeps_the_ai_out(
    monkeypatch, tmp_path, root, config, capsys, reading
):
    """The run of the edit, which mutes the issue, waits for this one to end."""
    ticked = make_issue(
        body=BOX_TICKED, body_html=BOX_TICKED_HTML, days_ago=minutes(30)
    )
    github = FakeGitHub(config, ticked)
    payload = new_issue(github, body=BOX_UNTICKED)
    given = {"READING": reading}
    out = context(monkeypatch, tmp_path, root, github, "triage", payload, **given)
    assert out == ""
    assert "::notice::The reporter of #12 keeps the AI out" in capsys.readouterr().out
    # By hand, a maintainer decides, as before.
    by_hand = {"inputs": {"issue": "12"}}
    out = context(monkeypatch, tmp_path, root, github, "triage", by_hand, **given)
    assert "\nread-at=" in out


def edits_between_the_readings(github, monkeypatch, *texts):
    """Let the reporter change the text of #12 after each reading of its source and
    before the one of its rendering, to each of `texts` with its HTML in turn."""
    texts = list(texts)
    render = github._render

    def rendered(request, timeout):
        if texts and "issue(number: 12) { body " in request["query"]:
            body, html = texts.pop(0)
            github.store[12].update(body=body, body_html=html)
        return render(request, timeout)

    monkeypatch.setattr(github, "_render", rendered)


def test_an_issue_that_its_reporter_corrects_in_the_very_moment_is_read_again(
    monkeypatch, tmp_path, root, config
):
    """An edit starts no analysis, so the run would have been the only one."""
    github = FakeGitHub(config, make_issue(days_ago=minutes(30)))
    html = "<p>The card stays empty after a throw.</p>"
    text = "The card stays empty after a throw."
    edits_between_the_readings(github, monkeypatch, (text, html))
    given = {"READING": "rendered"}
    payload = new_issue(github)
    out = context(monkeypatch, tmp_path, root, github, "triage", payload, **given)
    assert "\nread-at=" in out
    issue = (root / ".issue-assistant" / "issue.md").read_text("utf-8")
    assert text in issue and "couldn't be read" not in issue


@pytest.mark.parametrize("mode", ["triage", "follow-up"])
def test_a_text_that_changes_again_or_ticks_the_box_leaves_the_ai_out(
    monkeypatch, tmp_path, root, config, capsys, mode
):
    for texts, why in (
        ([("One", "<p>One</p>"), ("Two", "<p>Two</p>")], "it changed between the two"),
        ([(BOX_TICKED, BOX_TICKED_HTML)], "the reporter of #12 keeps the AI out"),
    ):
        issue = make_issue(body=BUG_BODY, days_ago=minutes(30))
        github = FakeGitHub(config, issue)
        github.comment_store[12] = [analysis(questions=1)] * (mode == "follow-up")
        edits_between_the_readings(github, monkeypatch, *texts)
        action = "opened" if mode == "triage" else "edited"
        payload = event(action, issue)
        given = {"READING": "rendered"}
        out = context(monkeypatch, tmp_path, root, github, mode, payload, **given)
        assert out == "" and why in capsys.readouterr().out.replace(
            "The rep", "the rep"
        )


def test_a_box_that_was_ticked_before_keeps_out_no_run_that_its_reporter_asked_for(
    monkeypatch, tmp_path, root, config
):
    """The reporter let the AI in with /assistant again, with the box still ticked,
    and corrects the text in the very moment."""
    issue = make_issue(body=BOX_TICKED, body_html=BOX_TICKED_HTML, days_ago=minutes(30))
    github = FakeGitHub(config, issue)
    again = make_comment(4, "reporter", "/assistant again", minutes(10))
    github.comment_store[12] = [again]
    longer = f"{BOX_TICKED}\nMore."
    changed = (longer, f"{BOX_TICKED_HTML}\n<p>More.</p>")
    edits_between_the_readings(github, monkeypatch, changed)
    payload = event("created", issue, comment=again)
    given = {"READING": "rendered"}
    out = context(monkeypatch, tmp_path, root, github, "triage", payload, **given)
    assert "\nread-at=" in out
    assert BOX_UNTICKED_HTML != BOX_TICKED_HTML


# The replies to one comment


def replying(config, *comments, labels=("bug",), judged=0, **changes):
    """A fake GitHub with the comments on #12, and the event of the one at `judged`."""
    issue = make_issue(labels=labels, **changes)
    github = FakeGitHub(config, issue)
    github.comment_store[12] = list(comments)
    payload = event("created", make_issue(), "maintainer", comments[judged])
    return github, payload


QUESTION = by_maintainer(1, "Which version is it?", minutes(20))
MORE = by_maintainer(2, "And please send the log.", minutes(10))


@pytest.mark.parametrize(
    ("others", "changes", "why"),
    [
        (
            [make_comment(3, "reporter", "1.9.0", minutes(10))],
            {},
            "the reporter of #12 answered",
        ),
        ([], {"labels": ("needs-info",)}, "#12 waits for its reporter already"),
        ([], {"state": "closed"}, "#12 is closed"),
        (
            [MORE],
            {},
            "the author of the comment on #12 wrote another one, whose own run reads "
            "both",
        ),
    ],
)
def test_a_maintainer_s_comment_is_judged_only_while_that_can_change_anything(
    monkeypatch, tmp_path, root, config, capsys, others, changes, why
):
    """Of 22 of these runs in two months, 8 came too late or had nobody to wait for."""
    github, payload = replying(config, QUESTION, *others, **changes)
    outputs = context(monkeypatch, tmp_path, root, github, "maintainer-reply", payload)
    assert outputs == ""
    assert f"::notice::{said(why)}, so the AI skips" in capsys.readouterr().out
    # The event job sees it as well, once the run before it has ended.
    if "state" not in changes:
        plan = assistant.handle_event(github, "issue_comment", payload, config)
        assert (plan.mode, plan.notes) == ("none", [f"{said(why)}: no AI run."])


def test_a_comment_that_was_deleted_meanwhile_is_judged_by_nobody(
    monkeypatch, tmp_path, root, config, capsys
):
    github, payload = replying(config, QUESTION)
    github.comment_store[12] = []
    outputs = context(monkeypatch, tmp_path, root, github, "maintainer-reply", payload)
    assert outputs == ""
    assert "::notice::The comment on #12 is gone" in capsys.readouterr().out


@pytest.mark.parametrize(
    "later",
    [
        # None starts a run of its own that would read the first as well.
        by_maintainer(2, "/assistant waiting", minutes(10)),
        make_comment(2, "helper[bot]", "Merged.", minutes(10), "MEMBER"),
        make_comment(2, "someone", "Same here", minutes(10)),
        by_maintainer(2, "Oops", minutes(10), minimized={"reason": "outdated"}),
        by_maintainer(2, "And the log?", -minutes(41)),
    ],
)
def test_a_comment_is_left_to_no_later_one_that_starts_no_run(config, later):
    github, payload = replying(config, QUESTION, later)
    plan = assistant.handle_event(github, "issue_comment", payload, config)
    assert plan.mode == "maintainer-reply"


def test_a_comment_that_the_list_of_github_lacks_yet_starts_its_run(config):
    github, payload = replying(config, QUESTION)
    github.comment_store[12] = []
    plan = assistant.handle_event(github, "issue_comment", payload, config)
    assert plan.mode == "maintainer-reply"


def test_an_edit_of_the_reporter_answers_a_maintainer_s_question_too(config):
    github, payload = replying(config, QUESTION)
    github.edit(12, "reporter", body="With the version now: 1.9.0")
    plan = assistant.handle_event(github, "issue_comment", payload, config)
    assert plan.notes == ["The reporter of #12 answered: no AI run."]


def test_the_comments_of_an_hour_are_judged_as_one(monkeypatch, tmp_path, root, config):
    """The run of the last reads them all, in their order, with the words of others
    left out; a comment of the reporter, or a longer pause, ends them."""
    long_ago = by_maintainer(7, "I look at it tomorrow.", minutes(200))
    other = make_comment(8, "someone", "Same here", minutes(15))
    github, payload = replying(config, long_ago, QUESTION, other, MORE, judged=3)
    context(monkeypatch, tmp_path, root, github, "maintainer-reply", payload)
    comment = (root / ".issue-assistant" / "comment.md").read_text("utf-8")
    assert comment.index("Which version") < comment.index("send the log")
    assert comment.startswith("# Comment 2 of issue #12 by @maintainer (maintainer)")
    assert "\n# Comment 4 of issue #12 by @maintainer (maintainer)" in comment
    assert "tomorrow" not in comment and "Same here" not in comment
    answered = make_comment(8, "reporter", "1.9.0", minutes(15))
    github, payload = replying(config, QUESTION, answered, MORE, judged=2)
    context(monkeypatch, tmp_path, root, github, "maintainer-reply", payload)
    comment = (root / ".issue-assistant" / "comment.md").read_text("utf-8")
    assert "Which version" not in comment and "send the log" in comment


def test_a_question_to_the_assistant_stands_alone(monkeypatch, tmp_path, root, config):
    ask = by_maintainer(3, "/assistant ask Where is it?", minutes(5))
    github, payload = replying(config, QUESTION, ask, judged=1)
    context(monkeypatch, tmp_path, root, github, "maintainer-question", payload)
    comment = (root / ".issue-assistant" / "comment.md").read_text("utf-8")
    assert "Where is it?" in comment and "Which version" not in comment
    # A second question, or an answer of the reporter, stops none.
    answer = make_comment(4, "reporter", "In the card", minutes(4))
    github.comment_store[12] += [answer]
    assert context(monkeypatch, tmp_path, root, github, "maintainer-question", payload)


@pytest.mark.parametrize(
    ("comments", "why"),
    [
        ([], "the question on #12 is gone"),
        (
            [
                by_maintainer(3, "/assistant ask Where?", minutes(5)),
                make_comment(
                    4, "bot", "<!-- issue-assistant:answer to=3 -->", minutes(1)
                ),
            ],
            "the question on #12 has its answer",
        ),
    ],
)
def test_a_question_that_is_gone_or_answered_starts_no_run(
    monkeypatch, tmp_path, root, config, capsys, comments, why
):
    ask = by_maintainer(3, "/assistant ask Where?", minutes(5))
    github, payload = replying(config, ask)
    github.comment_store[12] = comments
    outputs = context(
        monkeypatch, tmp_path, root, github, "maintainer-question", payload
    )
    assert outputs == "" and said(why) in capsys.readouterr().out


def test_a_label_that_a_maintainer_took_away_stays_away(config):
    """The run of a second comment within the hour judges the first once more."""
    github, _ = replying(config, QUESTION, MORE)
    github.event_store[12] = [
        {
            "event": "unlabeled",
            "label": {"name": "needs-info"},
            "actor": {"login": "maintainer", "type": "User"},
            "created_at": at(minutes(12)),
        }
    ]
    answer = {"waiting_for_reporter": True, "reason": "It asks."}
    done = assistant.apply_answer(
        github, "maintainer-reply", 12, json.dumps(answer), config, "HEAD", comment_id=2
    )
    assert done == ["A maintainer took needs-info away from #12: it stays away."]
    assert "needs-info" not in github.labels_of(12)
    # One from before the comments counts for nothing.
    github.event_store[12][0]["created_at"] = at(1)
    assistant.apply_answer(
        github, "maintainer-reply", 12, json.dumps(answer), config, "HEAD", comment_id=2
    )
    assert "needs-info" in github.labels_of(12)


def test_an_issue_of_a_bot_waits_for_nobody(config):
    """Nobody answers there, so only the closing would end the waiting."""
    issue = make_issue(author="renovate[bot]", labels=())
    github = FakeGitHub(config, issue)
    comment = by_maintainer(1, "Which of them is safe?")
    github.comment_store[12] = [comment]
    payload = event("created", issue, "maintainer", comment)
    plan = assistant.handle_event(github, "issue_comment", payload, config)
    assert (plan.mode, plan.notes) == ("none", [])


# After a release


def test_two_comments_after_a_release_start_one_run(config):
    """The first of them starts none and counts for nothing, the second reads both."""
    github = closed_by_release(config, days_ago=minutes(50))
    first = make_comment(8, "reporter", "Still broken!", minutes(40))
    second = make_comment(9, "reporter", "Here is the log: boom", minutes(30))
    github.comment_store[12] += [first, second]
    payload = event("created", github.issue(12), comment=first)
    plan = assistant.handle_event(github, "issue_comment", payload, config)
    assert plan.mode == "none" and "whose own run reads both" in plan.notes[-1]
    payload = event("created", github.issue(12), comment=second)
    plan = assistant.handle_event(github, "issue_comment", payload, config)
    assert plan.mode == "release-reply"
    released = github.comment_store[12][1]
    assert len(assistant.runs_of(released)) == 1


def test_a_command_after_a_comment_takes_no_run_from_it(config):
    """It is refused on a closed issue, so nothing would read the words before it."""
    github = closed_by_release(config, days_ago=minutes(50))
    first = make_comment(8, "reporter", "Still broken!", minutes(40))
    second = make_comment(9, "reporter", "/assistant again", minutes(30))
    github.comment_store[12] += [first, second]
    payload = event("created", github.issue(12), comment=first)
    plan = assistant.handle_event(github, "issue_comment", payload, config)
    assert plan.mode == "release-reply"


def test_a_run_that_counts_already_reads_its_comment_whatever_comes_after(
    monkeypatch, tmp_path, root, config
):
    """The next comment may find no run left of `release_replies`. What the reporter
    wrote before the release is no part of it."""
    github = closed_by_release(config, days_ago=minutes(50))
    before = make_comment(7, "reporter", "Any news?", minutes(55))
    github.comment_store[12].insert(1, before)
    first = make_comment(8, "reporter", "Still broken!", minutes(40))
    second = make_comment(9, "reporter", "Here is the log: boom", minutes(30))
    github.comment_store[12] += [first, second]
    payload = event("created", github.issue(12), comment=first)
    assert context(monkeypatch, tmp_path, root, github, "release-reply", payload)
    comment = (root / ".issue-assistant" / "comment.md").read_text("utf-8")
    assert "Still broken!" in comment
    assert "Any news?" not in comment and "boom" not in comment


def test_an_issue_that_is_open_again_needs_no_reply_after_its_release(
    monkeypatch, tmp_path, root, config, capsys
):
    github = closed_by_release(config)
    comment = make_comment(8, "reporter", "Still broken!", minutes(40))
    github.comment_store[12] += [comment]
    payload = event("created", github.issue(12), comment=comment)
    github.store[12]["state"] = "open"
    assert not context(monkeypatch, tmp_path, root, github, "release-reply", payload)
    assert "::notice::#12 is open again" in capsys.readouterr().out


# Follow-ups


def test_a_follow_up_starts_on_an_issue_that_its_answer_reopened(config, monkeypatch):
    """GitHub may still give the issue closed a moment after the reopening."""
    github = closed_unanswered(config)
    issue = github.issue

    def late(number):
        return issue(number) | {"state": "closed"}

    monkeypatch.setattr(github, "issue", late)
    comment = make_comment(9, "reporter", "Here is the log", 0)
    github.comment_store[12].append(comment)
    payload = event("created", late(12), comment=comment)
    plan = assistant.handle_event(github, "issue_comment", payload, config)
    assert plan.mode == "follow-up"


def test_a_follow_up_leaves_the_word_to_a_maintainer_who_joined(
    monkeypatch, tmp_path, root, config, capsys
):
    issue = make_issue(labels=("bug",))
    github = FakeGitHub(config, issue)
    answer = make_comment(2, "reporter", "1.9.0", minutes(30))
    github.comment_store[12] = [analysis(questions=1, days_ago=1), answer]
    payload = event("created", issue, comment=answer)
    assert context(monkeypatch, tmp_path, root, github, "follow-up", payload)
    github.comment_store[12].append(by_maintainer(3, "Thanks, got it.", minutes(5)))
    assert not context(monkeypatch, tmp_path, root, github, "follow-up", payload)
    assert "::notice::#12 needs no follow-up" in capsys.readouterr().out


# What goes on


def test_a_task_that_no_event_of_a_conversation_starts_always_has_its_turn(config):
    """Such as a first analysis that is neither that of a new issue nor asked for."""
    issue = make_issue()
    github = FakeGitHub(config, issue)
    comments = [by_maintainer(1, "Fixed on main."), analysis(comment_id=2)]
    turn = assistant.Turn("triage")
    assert assistant.nothing_left(github, issue, comments, turn, config) == ""


@pytest.mark.parametrize("dry_run", ["true", "false"])
def test_a_dry_run_goes_on_with_a_closed_issue(
    monkeypatch, tmp_path, root, config, dry_run
):
    github = FakeGitHub(config, make_issue(state="closed"), dry_run=dry_run == "true")
    by_hand = {"inputs": {"issue": "12", "dry_run": dry_run}}
    out = context(monkeypatch, tmp_path, root, github, "triage", by_hand)
    assert bool(out) is (dry_run == "true")
    # So does one that only the workflow knows of, as the Workflow test calls it.
    called = {"inputs": {"issue": "12"}}
    given = {"DRY_RUN": dry_run}
    out = context(monkeypatch, tmp_path, root, github, "triage", called, **given)
    assert bool(out) is (dry_run == "true")


@pytest.mark.parametrize(
    "payload",
    [
        {"action": "synchronize", "number": 7, "pull_request": {"number": 7}},
        {"schedule": "0 5 * * *"},
        # A run by hand of a workflow of one's own, whose inputs name no issue.
        {"inputs": {"since": "2026-10-01"}},
        {"inputs": None},
        event("opened", make_issue(13)),
        discussion_event(make_discussion(13)),
    ],
)
def test_a_workflow_of_another_event_reads_the_issue_that_it_names(
    monkeypatch, tmp_path, root, config, payload
):
    """Such as the Action test, which reads a closed issue in a pull request: the
    event started no task of the issue, so nothing of it can have gone by."""
    github = FakeGitHub(config, make_issue(state="closed", locked=True))
    github.comment_store[12] = [by_maintainer(1, "Fixed on main.", minutes(5))]
    assert context(monkeypatch, tmp_path, root, github, "triage", payload)


def test_a_prompt_that_someone_tries_on_their_computer_reads_every_issue(
    monkeypatch, tmp_path, root, config
):
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    github = FakeGitHub(config, make_issue(state="closed", locked=True))
    code, outputs, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        *("context", "--issue", "12", "--mode", "triage"),
    )
    assert code == 0 and "\nread-at=" in outputs


# Discussions


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"closed": True}, "Discussion #12 is closed or locked"),
        ({"locked": True}, "Discussion #12 is closed or locked"),
        (
            {
                "comments": {
                    "totalCount": 1,
                    "nodes": [
                        discussion_comment("maintainer", "Yes.", association="OWNER")
                    ],
                }
            },
            "Discussion #12 has an answer or a maintainer's comment already",
        ),
        ({}, ""),
    ],
)
def test_a_discussion_that_has_its_answer_starts_no_run(
    monkeypatch, tmp_path, root, config, capsys, changes, why
):
    github = FakeGitHub(config)
    discussion = make_discussion(12)
    github.discussion_store = [discussion | changes]
    settings = root / ".github" / "issue-assistant" / "config.toml"
    text = settings.read_text("utf-8")
    settings.write_text(
        f'{text}\n[discussions]\nanswer_categories = ["Q&A"]\n', encoding="utf-8"
    )
    mode = "discussion-answer"
    payload = discussion_event(discussion)
    outputs = context(monkeypatch, tmp_path, root, github, mode, payload)
    assert bool(outputs) is not bool(why)
    assert why in capsys.readouterr().out
    # By hand, only its state is in the way.
    by_hand = {"inputs": {"discussion": "12"}}
    outputs = context(monkeypatch, tmp_path, root, github, mode, by_hand)
    assert bool(outputs) is not ("closed or locked" in why)


# An issue that is gone


@pytest.mark.parametrize("gone", ["transferred", "deleted"])
@pytest.mark.parametrize("name", ["event", "attachments", "context", "apply"])
def test_an_issue_that_is_gone_ends_its_run_without_a_failure(
    monkeypatch, tmp_path, root, config, capsys, gone, name
):
    """The run failed, mailed the maintainer who had just transferred the issue, and
    opened an issue about itself."""
    issue = make_issue(days_ago=minutes(30))
    github = FakeGitHub(config, issue, make_issue(5))
    if gone == "transferred":
        github.transfer(12, "owner/other", 5)
    else:
        del github.store[12]
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event("opened", issue)), encoding="utf-8")
    code, outputs, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        name,
        ISSUE="12",
        MODE="triage",
        RESULT=json.dumps(make_answer()),
        GITHUB_EVENT_PATH=str(path),
        GITHUB_EVENT_NAME="issues",
    )
    log = capsys.readouterr().out
    assert code == 0 and "::error::" not in log and "owner/other" not in log
    assert "mode=" not in outputs and "prompt" not in outputs
    if name != "attachments":
        why = "::notice::#12 was transferred or deleted while the run waited."
        assert why in log
    # Never on the issue that has here the number which it got there.
    assert github.posted(5) == [] and github.labels_of(5) == {"bug", "needs-triage"}


def test_a_number_that_a_person_mistyped_still_fails_the_run(
    monkeypatch, tmp_path, root, config, capsys
):
    for payload in ({"inputs": {"issue": "99"}}, event("opened", make_issue())):
        path = tmp_path / "event.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        github = FakeGitHub(config, make_issue())
        code, _, _ = run_main(
            monkeypatch,
            tmp_path,
            root,
            github,
            *("context", "--issue", "99", "--mode", "triage"),
            GITHUB_EVENT_PATH=str(path),
        )
        assert code == 1
        assert "::error::GitHub failed" in capsys.readouterr().out


def test_an_outage_on_an_issue_that_is_there_still_fails_the_run(
    monkeypatch, tmp_path, root, config, capsys
):
    issue = make_issue(days_ago=minutes(30))
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event("opened", issue)), encoding="utf-8")
    for pattern, error in (
        ("^GET issues/12/comments", None),
        ("^GET issues/12/comments", assistant.GitHubError("gh: x", status=404)),
        ("^GET issues/12", assistant.GitHubError("gh: x", status=500)),
    ):
        github = FakeGitHub(config, issue)
        github.fail(pattern, error)
        code, _, _ = run_main(
            monkeypatch,
            tmp_path,
            root,
            github,
            *("context", "--issue", "12", "--mode", "triage"),
            GITHUB_EVENT_PATH=str(path),
        )
        assert code == 1
        assert "::error::GitHub failed" in capsys.readouterr().out


def test_an_issue_is_gone_only_when_github_says_so(monkeypatch, config):
    """Asked once more, GitHub may fail in its turn, which says nothing."""
    monkeypatch.setattr(assistant.cli, "run_event", lambda: {"issue": {"number": 12}})
    missing = assistant.GitHubError("gh: x", status=404)
    gone = "#12 was transferred or deleted while the run waited."
    for error, why in ((missing, gone), (assistant.GitHubError("gh: y"), "")):
        github = FakeGitHub(config, make_issue())
        github.fail("^GET issues/12$", error)
        assert assistant.gone_meanwhile(github, "apply", missing) == why


def test_a_failure_of_another_command_is_no_issue_that_is_gone(
    monkeypatch, tmp_path, root, config, capsys
):
    github = FakeGitHub(config)
    github.fail("^GET labels", assistant.GitHubError("gh: x", status=404))
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event("opened", make_issue())), encoding="utf-8")
    code, _, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "sync-labels",
        GITHUB_EVENT_PATH=str(path),
    )
    assert code == 1 and "::error::GitHub failed" in capsys.readouterr().out


def test_an_issue_is_this_repository_s_own_also_under_a_new_name():
    here = f"https://api.github.com/repos/{REPOSITORY}"
    issue = {"number": 1, "repository_url": here.upper().replace("/REPOS/", "/repos/")}

    def about():
        return {"full_name": "owner/renamed"}

    assert assistant.own_issue(issue, 1, REPOSITORY, about) is issue
    renamed = {"number": 1, "repository_url": here.replace("project", "renamed")}
    assert assistant.own_issue(renamed, 1, REPOSITORY, about) is renamed
    for number, url in ((2, here), (1, here.replace("project", "other"))):
        with pytest.raises(assistant.GitHubError, match="#1 was transferred") as caught:
            assistant.own_issue(
                {"number": number, "repository_url": url}, 1, REPOSITORY, about
            )
        assert caught.value.missing()


def test_an_issue_from_another_repository_counts_on_the_day_that_it_came(config):
    """It keeps the day on which it was opened there: the limits of that day read
    every issue and comment since, on a large repository for longer than the job has."""
    issue = make_issue(days_ago=400, updated_at=at(0))
    github = FakeGitHub(config, issue)
    plan = assistant.handle_event(github, "issues", event("opened", issue), config)
    assert plan.mode == "triage"
    since = [path for _, path, _ in github.calls if "since=" in str(path)]
    assert since and all("since=2026-10-06" in path for path in since)
