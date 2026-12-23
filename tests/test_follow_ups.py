"""Follow-ups, replies after a release and the questions of maintainers."""

import json
from datetime import timedelta

import pytest

import issue_assistant as assistant
from scenes import closed_by_release, release_reply
from support import (
    BUG_BODY,
    NOW,
    WEB,
    FakeGitHub,
    analysis,
    at,
    event,
    make_answer,
    make_comment,
    make_follow_up,
    make_issue,
    run_main,
    stray_problems,
)

# Follow-ups and the maintainer's questions


def asked_while_reading(config, *, read, days_ago=0.02, questions=1):
    """An issue whose analysis asked its reporter for the log just now, after the AI
    had read the issue `read` days ago, and the issue as an event from before the
    questions gives it, without `needs-info`."""
    before = make_issue(labels=("bug", "needs-triage"), days_ago=days_ago)
    github = FakeGitHub(config, before)
    moment = int((NOW - timedelta(days=read)).timestamp())
    asked = {"questions": questions} | ({"read": moment} if questions else {})
    github.comment_store[12] = [analysis(days_ago=0, **asked)]
    github.add_labels(12, ["needs-info"] if questions else [])
    return github, before


def test_what_the_reporter_adds_while_the_ai_reads_answers_its_questions(config):
    """Reporters add the forgotten log within a minute. The run of that comment waits
    for the analysis, which then asks for the log, and its event has the labels from
    before: the comment was dropped, and the issue closed for a missing answer."""
    github, before = asked_while_reading(config, read=0.01)
    log = make_comment(2, "reporter", "I forgot the log: boom", 0.005)
    github.comment_store[12].insert(0, log)
    plan = assistant.handle_event(
        github, "issue_comment", event("created", before, comment=log), config
    )
    assert (plan.mode, plan.notes) == ("follow-up", ["The reporter answered."])
    assert github.labels_of(12) == {"bug", "needs-triage"}


def test_an_edit_while_the_ai_reads_answers_its_questions(config):
    github, before = asked_while_reading(config, read=0.01)
    text = f"{BUG_BODY}\n\nThe log: boom"
    changes = github.edit(12, "reporter", body=text)
    edited = {**before, "body": text, "updated_at": at(0.005)}
    payload = event("edited", edited, changes=changes)
    plan = assistant.handle_event(github, "issues", payload, config)
    assert plan.mode == "follow-up"
    assert "needs-info" not in github.labels_of(12)


@pytest.mark.parametrize("labels", [(), ("needs-info",)])
def test_what_the_ai_had_read_before_it_asked_answers_nothing(config, labels):
    """Such as the first of two comments in a row: the follow-up read both and still
    asks for the version, so the issue goes on waiting."""
    github, before = asked_while_reading(config, read=0.004)
    before["labels"] += [{"name": name} for name in labels]
    log = make_comment(2, "reporter", "The log: boom", 0.005)
    github.comment_store[12].insert(0, log)
    plan = assistant.handle_event(
        github, "issue_comment", event("created", before, comment=log), config
    )
    assert plan.mode == "none"
    assert plan.notes == ["The assistant had read this before it asked."]
    assert "needs-info" in github.labels_of(12)


@pytest.mark.parametrize("questions", [0, 1])
def test_a_comment_answers_nothing_once_the_issue_doesn_t_wait(config, questions):
    """The analysis asked nothing, or a maintainer took `needs-info` away since."""
    github, before = asked_while_reading(config, read=0.01, questions=questions)
    github.store[12]["labels"] = [{"name": "bug"}]
    more = make_comment(2, "reporter", "By the way", 0.005)
    github.comment_store[12].insert(0, more)
    plan = assistant.handle_event(
        github, "issue_comment", event("created", before, comment=more), config
    )
    assert (plan.mode, plan.notes) == ("none", [])


def test_a_comment_with_questions_records_when_the_ai_read_the_issue(
    config, monkeypatch, tmp_path, root
):
    """`context` says when it began to read, the workflow hands it on, and the marker
    of the comment keeps it; without a question, or with a moment that can't be, the
    marker stays as it was."""
    answer = make_answer(missing_information=["The log."])
    for given, asks, kept in (
        (str(int(NOW.timestamp()) - 60), answer, True),
        (str(int(NOW.timestamp()) - 60), make_answer(), False),
        (str(int(NOW.timestamp()) + 60), answer, False),
        ("1; rm", answer, False),
        ("", answer, False),
    ):
        github = FakeGitHub(config, make_issue())
        run_main(
            monkeypatch,
            tmp_path,
            root,
            github,
            *("apply", "--issue", "12", "--mode", "triage"),
            RESULT=json.dumps(asks),
            READ_AT=given,
        )
        (body,) = github.posted(12)
        assert (f"questions=1 read={given} engine=claude -->" in body) is kept
        assert ("read=" in body) is kept


def test_a_follow_up_thanks_and_asks_what_is_still_missing(config):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    github.comment_store[12] = [
        analysis(questions=1, days_ago=2),
        make_comment(2, "reporter", "Log", 1),
    ]
    answer = make_follow_up(
        missing_information=["The diagnostics, please."],
        references=[{"path": "docs/troubleshooting.md", "reason": "Diagnostics."}],
        sensitive_data="secret",
        areas=["area: setup"],
    )
    assistant.apply_answer(github, "follow-up", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert body.startswith(
        "<!-- issue-assistant:follow-up lang=en questions=1 engine=claude -->"
    )
    assert "Thanks for your answer, @reporter!" in body
    assert "The log shows that the event arrives." in body
    assert "### Still needed\n\nPlease also add:\n\n- The diagnostics, please." in body
    assert "### Where to look" in body and "> [!WARNING]" in body
    assert "Automated follow-up by Claude." in body
    assert github.labels_of(12) == {"bug", "area: setup", "needs-info"}


def test_a_follow_up_without_open_questions_leaves_the_issue_to_the_maintainer(config):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    github.comment_store[12] = [
        analysis(questions=1, days_ago=2),
        make_comment(2, "reporter", "Log", 1),
    ]
    answer = json.dumps(make_follow_up(language="de"))
    assistant.apply_answer(github, "follow-up", 12, answer, config, "abc")
    (body,) = github.posted(12)
    assert "Danke für deine Antwort" in body and "Noch offen" not in body
    assert github.labels_of(12) == {"bug"}


def test_a_follow_up_waits_for_no_maintainer_who_joined_while_the_engine_wrote(
    config,
):
    """The analyze job takes a minute or two; a maintainer who answers meanwhile
    has the conversation, and only a follow-up by hand still posts."""
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    github.comment_store[12] = [
        analysis(questions=1, days_ago=2),
        make_comment(2, "reporter", "Log", 0.002),
        make_comment(3, "maintainer", "Thanks, I'll look into it.", 0.001, "OWNER"),
    ]
    answer = json.dumps(make_follow_up())
    done = assistant.apply_answer(github, "follow-up", 12, answer, config, "abc")
    assert done == [
        "#12 needs no follow-up: a maintainer joined the conversation, the assistant "
        "asked no questions, or it followed up as often as it may; nothing posted."
    ]
    assert not github.writes_made()
    assistant.apply_answer(github, "follow-up", 12, answer, config, "abc", repeat=True)
    assert len(github.posted(12)) == 1


@pytest.mark.parametrize("by", ["comment", "edit"])
def test_every_answer_gets_a_follow_up_of_its_own_up_to_the_limit(config, by):
    """A conversation as it happens: the analysis asks, the reporter answers, a
    follow-up asks again, the reporter answers again and gets a second follow-up,
    and a run again of the same event never posts one more."""
    github = FakeGitHub(config, make_issue(labels=("bug",), days_ago=3))
    github.clock = NOW - timedelta(days=3)
    asks = make_answer(missing_information=["Which version?"])
    assistant.apply_answer(github, "triage", 12, json.dumps(asks), config, "abc")

    def answer(text):
        github.clock += timedelta(hours=5)
        if by == "comment":
            comment = make_comment(500 + len(github.calls), "reporter", text, 0)
            comment["created_at"] = github.time()
            github.comment_store[12].append(comment)
            payload = event("created", github.issue(12), comment=comment)
            plan = assistant.handle_event(github, "issue_comment", payload, config)
        else:
            changes = github.edit(12, "reporter", body=f"{BUG_BODY}\n{text}")
            payload = event("edited", github.issue(12), changes=changes)
            plan = assistant.handle_event(github, "issues", payload, config)
        # The engine writes for two minutes.
        github.clock += timedelta(minutes=2)
        return plan.mode

    def follow_up(*missing):
        reply = json.dumps(make_follow_up(missing_information=list(missing)))
        return assistant.apply_answer(github, "follow-up", 12, reply, config, "abc")

    assert answer("Version 1.9.0.") == "follow-up"
    assert follow_up("And the log?") == ["Follow-up on #12; labels added: none."]
    assert follow_up("And the log?") == [
        "#12 already has this follow-up; nothing posted."
    ]
    assert answer("The log: the event arrives.") == "follow-up"
    assert follow_up("And the version of Home Assistant?") == [
        "Follow-up on #12; labels added: none."
    ]
    assert follow_up("And the version of Home Assistant?") == [
        "#12 already has this follow-up; nothing posted."
    ]
    assert "needs-info" in github.labels_of(12)
    # Two follow-ups are the most; the third answer goes to the maintainer.
    assert answer("2026.10.1") == "none"
    kinds = [assistant.kind_of(comment) for comment in github.comment_store[12]]
    assert [kind for kind in kinds if kind] == ["analysis", "follow-up", "follow-up"]


def test_a_follow_up_is_posted_once_per_answer(config):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    follow = make_comment(
        3, "bot", assistant.render_marker("follow-up", lang="en", questions=0), 0.5
    )
    github.comment_store[12] = [
        analysis(questions=1, days_ago=2),
        make_comment(2, "reporter", "Log", 1),
        follow,
    ]
    done = assistant.apply_answer(
        github, "follow-up", 12, json.dumps(make_follow_up()), config, "abc"
    )
    assert done == ["#12 already has this follow-up; nothing posted."]


def test_a_question_of_the_maintainer_marks_the_issue_as_waiting(config):
    github = FakeGitHub(config, make_issue())
    github.comment_store[12] = [
        make_comment(1, "maintainer", "Which version?", 0, "OWNER")
    ]
    answer = {"waiting_for_reporter": True, "reason": "Asked for the version."}
    done = assistant.apply_answer(
        github, "maintainer-reply", 12, json.dumps(answer), config, "abc"
    )
    assert "needs-info" in github.labels_of(12)
    assert done == ["#12 waits for the reporter: Asked for the version."]
    assert not github.posted(12)


def test_an_edit_while_the_ai_reads_the_question_answers_it(config):
    """The event of the edit came before needs-info, so nothing else would take the
    label away, and the issue would close as unanswered."""
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    github.comment_store[12] = [
        make_comment(1, "maintainer", "Which version?", 1, "OWNER")
    ]
    answer = json.dumps({"waiting_for_reporter": True, "reason": "Asked."})

    def apply():
        return assistant.apply_answer(
            github, "maintainer-reply", 12, answer, config, "abc"
        )

    github.clock = NOW - timedelta(days=0.5)
    github.edit(12, "reporter", body=f"{BUG_BODY}\nVersion 1.9.0")
    assert apply() == ["The reporter of #12 already answered."]
    assert github.labels_of(12) == {"bug"}
    # An edit before the question answers nothing.
    github.clock = NOW - timedelta(days=2)
    github.edit(12, "reporter", body=BUG_BODY)
    assert apply() == ["#12 waits for the reporter: Asked."]


@pytest.mark.parametrize("case", ["no question", "already waiting", "already answered"])
def test_a_maintainer_s_comment_that_needs_no_answer_changes_nothing(config, case):
    labels = ("bug", "needs-info") if case == "already waiting" else ("bug",)
    github = FakeGitHub(config, make_issue(labels=labels))
    github.comment_store[12] = [
        make_comment(1, "maintainer", "Which version?", 1, "OWNER")
    ]
    if case == "already answered":
        github.comment_store[12].append(make_comment(2, "reporter", "1.9.0", 0))
    answer = {"waiting_for_reporter": case != "no question", "reason": "Because."}
    assistant.apply_answer(
        github, "maintainer-reply", 12, json.dumps(answer), config, "abc"
    )
    assert github.labels_of(12) == set(labels)


def replied_after_release(config):
    """An issue that a release closed, and the reporter's comment 9 after it."""
    github = closed_by_release(config)
    github.comment_store[12].append(
        make_comment(9, "reporter", "Still broken in v1.10.0", 0.5)
    )
    return github


def test_a_problem_that_persists_after_the_release_reopens_the_issue(config):
    github = replied_after_release(config)
    done = assistant.apply_answer(
        github, "release-reply", 12, release_reply(), config, "abc"
    )
    assert done == ["#12 reopened: Still broken."]
    assert github.store[12]["state"] == "open"
    assert github.labels_of(12) == {"bug", "needs-triage"}
    (comment,) = github.posted(12)
    assert comment.startswith("<!-- issue-assistant:reopened -->\n")
    assert "@reporter, and sorry that it isn't solved yet. I reopened" in comment


def test_a_german_reporter_hears_of_the_reopening_in_german(config):
    github = replied_after_release(config)
    answer = release_reply(language="de")
    assistant.apply_answer(github, "release-reply", 12, answer, config, "abc")
    assert "schade, dass es noch nicht gelöst ist" in github.posted(12)[0]


def test_thanks_after_the_release_keep_the_issue_closed(config):
    github = closed_by_release(config)
    answer = release_reply(problem_persists=False, reason="Says thanks.")
    done = assistant.apply_answer(github, "release-reply", 12, answer, config, "abc")
    assert done == ["#12 stays closed: Says thanks."]
    assert github.store[12]["state"] == "closed" and github.posted(12) == []
    github.store[12]["state"] = "open"
    done = assistant.apply_answer(
        github, "release-reply", 12, release_reply(), config, "abc"
    )
    assert done == ["#12 is open or locked; nothing to reopen."]


@pytest.mark.parametrize("change", [{"state": "open"}, {"locked": True}])
def test_a_dry_run_of_a_release_reply_shows_the_reopening_on_an_open_or_locked_issue(
    config, change
):
    """A real run reopens nothing there; a dry run by hand shows what it would do
    on a closed issue, and writes nothing."""
    github = replied_after_release(config)
    github.store[12].update(change)
    done = assistant.apply_answer(
        github, "release-reply", 12, release_reply(), config, "abc"
    )
    assert done == ["#12 is open or locked; nothing to reopen."]
    assert not github.writes_made()
    github.dry_run = True
    done = assistant.apply_answer(
        github, "release-reply", 12, release_reply(), config, "abc"
    )
    assert done == [
        "#12 is open or locked: a real run reopens nothing there; this dry run "
        "shows what it would do on a closed issue.",
        "#12 reopened: Still broken.",
    ]
    assert "reopen #12" in github.writes and "comment on #12" in github.writes
    (preview,) = github.previews
    assert preview.startswith("<!-- issue-assistant:reopened")
    assert not github.writes_made()


def test_the_engine_s_reasons_in_the_log_are_one_cleaned_line(config):
    reason = "Thanks\n::add-mask::x @octocat\r\n<img src=x>"
    answer = json.dumps({"waiting_for_reporter": False, "reason": reason})
    github = FakeGitHub(config, make_issue())
    github.comment_store[12] = [make_comment(1, "maintainer", "Log?", 0, "OWNER")]
    done = assistant.apply_answer(github, "maintainer-reply", 12, answer, config, "a")
    assert done == [
        "#12 does not wait for the reporter: Thanks ::add-mask::x `@octocat`"
    ]
    answer = json.dumps({"waiting_for_reporter": True, "reason": reason})
    done = assistant.apply_answer(github, "maintainer-reply", 12, answer, config, "a")
    assert done == ["#12 waits for the reporter: Thanks ::add-mask::x `@octocat`"]
    github = replied_after_release(config)
    answer = release_reply(problem_persists=False, reason=reason)
    done = assistant.apply_answer(github, "release-reply", 12, answer, config, "a")
    assert done == ["#12 stays closed: Thanks ::add-mask::x `@octocat`"]
    done = assistant.apply_answer(
        github, "release-reply", 12, release_reply(reason=reason), config, "a"
    )
    assert done == ["#12 reopened: Thanks ::add-mask::x `@octocat`"]


def test_a_release_reply_acts_only_on_the_reporter_s_comment_that_it_judged(config):
    """Another person's "still broken for me too", which came in while the run
    waited, never reopens the issue for the reporter's thanks."""
    github = replied_after_release(config)
    github.comment_store[12].append(
        make_comment(10, "someone", "Still broken for me too!", 0.2)
    )
    for comment_id, done in (
        (10, "The comment judged on #12 is not the reporter's; nothing done."),
        (99, "The comment judged on #12 is gone; nothing done."),
    ):
        assert assistant.apply_answer(
            github,
            "release-reply",
            12,
            release_reply(),
            config,
            "a",
            comment_id=comment_id,
        ) == [done]
        assert github.store[12]["state"] == "closed" and github.posted(12) == []
    done = assistant.apply_answer(
        github, "release-reply", 12, release_reply(), config, "a", comment_id=9
    )
    assert done == ["#12 reopened: Still broken."]
    # Started by hand, the newest comment of the reporter counts.
    github.store[12]["state"] = "closed"
    done = assistant.apply_answer(
        github, "release-reply", 12, release_reply(), config, "a"
    )
    assert done == ["#12 reopened: Still broken."]


def test_a_maintainer_reply_acts_only_on_the_maintainer_s_comment_that_it_judged(
    config,
):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    github.comment_store[12] = [
        make_comment(2, "maintainer", "Which version do you run?", 2, "OWNER"),
        make_comment(3, "reporter", "1.9.0", 1),
        make_comment(4, "maintainer", "Does 1.10.0 fix it?", 0.5, "MEMBER"),
        make_comment(5, "someone", "Same here", 0.2),
    ]
    answer = json.dumps({"waiting_for_reporter": True, "reason": "Asked."})

    def apply(comment_id=None):
        github.store[12]["labels"] = [{"name": "bug"}]
        return assistant.apply_answer(
            github, "maintainer-reply", 12, answer, config, "a", comment_id=comment_id
        )

    # The reporter answered the first question, not the second one.
    assert apply(2) == ["The reporter of #12 already answered."]
    assert apply(4) == ["#12 waits for the reporter: Asked."]
    assert "needs-info" in github.labels_of(12)
    for comment_id in (3, 5):
        assert apply(comment_id) == [
            "The comment judged on #12 is not a maintainer's; nothing done."
        ]
        assert github.labels_of(12) == {"bug"}
    assert apply(99) == ["The comment judged on #12 is gone; nothing done."]
    # Started by hand, the newest comment of a maintainer counts.
    assert apply() == ["#12 waits for the reporter: Asked."]
    github.comment_store[12] = [make_comment(3, "reporter", "1.9.0", 1)]
    assert apply() == ["The comment judged on #12 is gone; nothing done."]


# Questions of maintainers

QUESTION = "/assistant ask Why does the card stay empty?"


def asked(config, *comments):
    """Issue #12 with a maintainer's question, comment 4, and the comments after it."""
    github = FakeGitHub(config, make_issue(), make_issue(7, labels=("bug",)))
    github.comment_store[12] = [
        make_comment(4, "maintainer", QUESTION, 0.5, "OWNER"),
        *comments,
    ]
    return github


def question_answer(**changes):
    return json.dumps(
        {
            "language": "en",
            "answer": "The card misses the `throw` event; see #7.",
            "references": [],
        }
        | changes
    )


# The context is written into config.root, which is then a copy of the sample.
@pytest.mark.usefixtures("root")
def test_a_question_reads_the_issue_and_the_maintainer_s_question(config):
    github = asked(config, make_comment(5, "reporter", "Any news?", 0.2))
    folder = config.root / ".issue-assistant"
    # The comment of the event, or, by hand, the newest question.
    for comment_id in (4, None):
        written = assistant.write_context(
            github, 12, "maintainer-question", config, comment_id
        )
        comment = (folder / "comment.md").read_text("utf-8")
        assert "Why does the card stay empty?" in comment
        assert "Any news?" not in comment
    assert "answer a maintainer's question about issue #12" in written["prompt"]
    assert not (folder / "issues.jsonl").exists()
    assert json.loads(written["schema"])["required"] == [
        "language",
        "answer",
        "references",
    ]


@pytest.mark.parametrize("answer", ["", " \n", "<!-- nothing to say -->"])
def test_an_answer_that_shows_nothing_is_not_posted(config, answer):
    github = asked(config)
    raw = question_answer(answer=answer, references=[])
    with pytest.raises(assistant.AssistantError, match="has no text; nothing was"):
        assistant.apply_answer(
            github, "maintainer-question", 12, raw, config, "abc", comment_id=4
        )
    assert github.posted(12) == []


def test_no_heading_stands_above_a_text_that_the_ai_left_empty(config):
    def posted(mode, answer):
        github = FakeGitHub(config, make_issue())
        assistant.apply_answer(
            github, mode, 12, json.dumps(answer), config, "abc", repeat=True
        )
        (body,) = github.posted(12)
        return body

    body = posted("triage", make_answer(summary="", analysis="It misses the event."))
    assert "### Summary" not in body and "### First analysis\n\nIt misses" in body
    body = posted("triage", make_answer(analysis=" "))
    assert "### Summary\n\nThe live card" in body and "### First analysis" not in body
    body = posted("follow-up", make_follow_up(reply=""))
    assert "\n\n\n" not in body


def test_the_answer_to_a_maintainer_s_question_is_checked_and_posted_once(config):
    github = asked(config)
    raw = question_answer(
        answer="@octocat, the card misses the event, as in #7 and #8. <img src=x>",
        references=[{"path": "docs/troubleshooting.md", "reason": "The log."}],
    )

    def apply(**options):
        return assistant.apply_answer(
            github, "maintainer-question", 12, raw, config, "abc", **options
        )

    assert apply(comment_id=4) == ["Answer on #12 to the question of maintainer."]
    (body,) = github.posted(12)
    question = f"{WEB}/issues/12#issuecomment-4"
    assert body.startswith(
        "<!-- issue-assistant:answer lang=en to=4 engine=claude -->\n\n"
        f"@maintainer, here is my answer to [your question]({question}):\n\n"
    )
    assert "### Where to look" in body
    # Only #7 exists, and the engine's text mentions, links and shows nothing.
    assert stray_problems(body, {7}, config, "maintainer") == []
    # One answer for each question, and a run by hand answers the newest again.
    assert apply(comment_id=4) == [
        "The question on #12 has its answer already; nothing posted."
    ]
    assert apply(repeat=True) == ["Answer on #12 to the question of maintainer."]


def test_a_german_answer_names_its_files_in_german_and_links_what_exists(config):
    github = asked(config)
    raw = question_answer(
        language="de",
        references=[
            {"path": "src/app.py", "line": 5, "reason": "Wie in #7, nicht #8."}
        ],
    )
    assistant.apply_answer(
        github, "maintainer-question", 12, raw, config, "abc", comment_id=4
    )
    (body,) = github.posted(12)
    assert "### Zum Nachlesen\n\n- [`src/app.py`, Zeile 5](" in body
    assert "#L5): Wie in #7, nicht `#8`." in body


def test_an_answer_goes_only_to_a_maintainer_s_question(config):
    github = asked(
        config,
        make_comment(5, "maintainer", "Which version?", 0.3, "OWNER"),
        make_comment(6, "reporter", QUESTION, 0.2),
    )
    for comment_id in (5, 6):
        assert assistant.apply_answer(
            github,
            "maintainer-question",
            12,
            question_answer(),
            config,
            "abc",
            comment_id=comment_id,
        ) == ["The comment judged on #12 is not a maintainer's question; nothing done."]
    assert not github.posted(12)


def test_again_posts_a_new_analysis_after_the_first(
    monkeypatch, tmp_path, sample_root, config
):
    issue = make_issue(labels=("bug", "needs-triage"))
    github = FakeGitHub(config, issue)
    github.comment_store[12] = [analysis(1, days_ago=1)]

    def run(command, body, **environment):
        comment = make_comment(5, "maintainer", body, 0, "OWNER")
        path = tmp_path / "event.json"
        payload = event("created", issue, "maintainer", comment)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return run_main(
            monkeypatch,
            tmp_path,
            sample_root,
            github,
            command,
            GITHUB_EVENT_NAME="issue_comment",
            GITHUB_EVENT_PATH=str(path),
            **environment,
        )

    code, outputs, _ = run("event", "/assistant again")
    assert (code, outputs) == (0, "issue=12\nmode=triage\nattachments=false\n")
    answer = {"ISSUE": "12", "MODE": "triage", "RESULT": json.dumps(make_answer())}
    code, _, summary = run("apply", "/assistant again", **answer)
    assert code == 0 and "Analysis on #12" in summary
    # Another comment repeats nothing.
    code, _, summary = run("apply", "Thanks!", **answer)
    assert "#12 already has this triage; nothing posted." in summary
