"""A thread of comments too long to read whole: what the AI reads of it, and how its
comment says so."""

import json

import pytest

import issue_assistant as assistant
from support import (
    BUG_BODY,
    FakeGitHub,
    analysis,
    make_answer,
    make_comment,
    make_follow_up,
    make_issue,
    run_main,
)


def thread(count, size, *, author="someone"):
    """`count` comments of `size` characters each, one every minute."""
    return [
        make_comment(
            100 + index,
            author,
            f"Comment {index + 1} ".ljust(size, "."),
            (count - index) / 24 / 60,
        )
        for index in range(count)
    ]


def places(comments):
    """The numbers of the comments that the AI reads."""
    return [
        number
        for number, comment in enumerate(comments, start=1)
        if assistant.NOT_READ not in comment
    ]


def test_a_thread_within_its_limit_is_read_whole():
    comments = thread(10, 1000)
    assert assistant.shortened(comments, 10_000) is comments


def test_a_longer_thread_keeps_the_newest_and_the_first():
    """Three quarters go to the newest, the rest to the first."""
    comments = thread(100, 1000)
    read = assistant.shortened(comments, 20_000)
    assert places(read) == [*range(1, 6), *range(86, 101)]
    # The others keep their places, so that the numbers stay those of the page.
    assert [item["id"] for item in read] == [item["id"] for item in comments]
    assert all(assistant.NOT_READ not in item for item in comments)
    # What a task is about stays, wherever it stands, at the cost of the others.
    read = assistant.shortened(comments, 20_000, [49])
    assert places(read) == [*range(1, 6), 50, *range(87, 101)]


def test_a_comment_counts_as_long_as_the_ai_reads_it():
    """One longer than MAX_RENDERED_TEXT is cut off anyway, and one that GitHub shows
    collapsed is a line."""
    most = assistant.MAX_RENDERED_TEXT
    long = thread(3, 3 * most)
    assert assistant.shortened(long, 3 * most) is long
    long[1]["minimized"] = {"reason": "spam"}
    assert assistant.shortened(long, 2 * most) is long
    # One that is needed and longer than the limit leaves no room for another.
    assert places(assistant.shortened(thread(3, 1000), 500, [1])) == [2]
    assert places(assistant.shortened(thread(3, 1000), 500, [0, 1, 2])) == [1, 2, 3]


def test_a_task_always_reads_what_it_is_about(config):
    """A question on comment 50 of a long thread, the questions of the assistant that
    a follow-up takes up, and the release that a reply is about."""
    comments = thread(400, 1000)
    comments[49] = make_comment(
        7, "maintainer", "/assistant ask Why?", 0.2, association="OWNER"
    )
    comments[59] = analysis(comment_id=8, questions=1)
    issue = make_issue()
    read = assistant.read_of_thread(issue, comments, "maintainer-question", 7)
    assert {50, 60} < set(places(read)) and len(places(read)) < 210
    # A reply has few turns, and so reads less than an analysis.
    reply = assistant.read_of_thread(issue, comments, "maintainer-reply", 399)
    assert 45 < len(places(reply)) < 55


def test_issue_md_says_which_comments_the_ai_does_not_read(
    monkeypatch, tmp_path, root, config, capsys
):
    """The renderings of those aren't asked for either, and none of their files."""
    log = "[log.txt](https://github.com/user-attachments/files/1/log.txt)"
    comments = thread(300, 1000, author="reporter")
    comments[149]["body"] = f"{log} ".ljust(1000, ".")
    github = FakeGitHub(config, make_issue())
    github.comment_store[12] = comments
    asked = github.rendering
    run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        *("context", "--issue", "12", "--mode", "triage"),
        READING="rendered",
    )
    folder = root / ".issue-assistant"
    text = (folder / "issue.md").read_text("utf-8")
    note = "(Comments 51 to 150 of 300 aren't shown, since the thread is too long"
    assert f"\n\n{note} to read whole: what you look for may stand there, so don't say"
    assert note in text and "## Comment 50 by" in text and "## Comment 151 by" in text
    assert "Comment 51 .." not in text and "## Comment 51 by" not in text
    assert not (folder / "attachments.md").exists()
    assert "the AI reads 200 of its 300 comments, the" in capsys.readouterr().out
    assert asked.requests and "Comment 100 .." not in str(asked.requests)


def test_a_single_comment_that_is_left_out_reads_as_one():
    line = assistant.context.left_out_line(3, 3, 9)
    assert line.startswith("(Comment 3 of 9 isn't shown, since")


@pytest.mark.parametrize("language", sorted(assistant.TEXT))
def test_the_comment_says_how_much_of_a_long_thread_the_ai_read(
    monkeypatch, tmp_path, root, config, language
):
    """Counted from the comments themselves, never from the job of the AI."""
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    asked = analysis(questions=1, days_ago=3)
    comments = [asked, *thread(299, 1000), make_comment(9, "reporter", "Here", 0)]
    said = assistant.say(language, "thread", read=201, count=301)
    answers = {"triage": make_answer, "follow-up": make_follow_up}
    for mode, answer in answers.items():
        github.comment_store[12] = comments if mode == "follow-up" else comments[1:]
        run_main(
            monkeypatch,
            tmp_path,
            root,
            github,
            *("apply", "--issue", "12", "--mode", mode),
            RESULT=json.dumps(answer(language=language)),
        )
        body = github.posted(12)[-1]
        if mode == "triage":
            said_here = assistant.say(language, "thread", read=200, count=300)
        else:
            said_here = said
        assert f"\n\n{said_here}\n\n" in body


def test_a_question_on_a_long_thread_says_so_too(config):
    ask = make_comment(9, "maintainer", "/assistant ask Why?", 0, "OWNER")
    github = FakeGitHub(config, make_issue())
    answer = {"language": "en", "answer": "Because.", "references": []}
    for count, long in ((3, False), (400, True)):
        github.comment_store[12] = [*thread(count, 1000), ask]
        assistant.apply_answer(
            github,
            "maintainer-question",
            12,
            json.dumps(answer),
            config,
            "HEAD",
            comment_id=9,
        )
        body = github.posted(12)[-1]
        assert ("This conversation is long: I read 200 of its 401" in body) is long
    assert BUG_BODY not in body
