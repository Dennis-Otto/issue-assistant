"""The renderings of GitHub, read by their numbers in a second step (#521).

`read_renderings` runs here against GitHubOfRenderings, which answers the requests
as GitHub does, from the texts that it holds, and fails them in each shape that the
measurement of #521 saw, on a clock of its own; the GraphQL contract test checks the
documents against GitHub's schema, and the tests of GitHub.renderings run gh's
stand-in on the answers that GitHub gave to two real requests.
"""

import dataclasses
import itertools
import json
import re
import string
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

import issue_assistant as assistant
from support import (
    PRIMARY,
    REAL_RUN,
    SECONDARY,
    SHAPES,
    GitHubOfRenderings,
    done,
    fake_gh,
    html_of,
)

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "renderings-by-number.json").read_text("utf-8"))
REPOSITORY = "owner/project"
OTHER = "owner/other"
LIMITS = assistant.CONTEXT_RENDERING_LIMITS
FOOTNOTES = "[^1]" * 2200


def issue(
    github: GitHubOfRenderings,
    number: int,
    body: str = "",
    repository: str = REPOSITORY,
) -> Any:
    body = body or f"Issue {number}."
    github.issues[(repository, number)] = body
    return assistant.Text(repository, assistant.ISSUE, number, body)


def comments(
    github: GitHubOfRenderings,
    number: int,
    bodies: list[str],
    hidden: frozenset[int] = frozenset(),
) -> list[Any]:
    held = [
        (str(7_000_000_000 + number * 1000 + index), body)
        for index, body in enumerate(bodies)
    ]
    github.comments[(REPOSITORY, number)] = held
    return [
        assistant.Text(
            REPOSITORY, assistant.COMMENT, number, body, comment, index in hidden
        )
        for index, (comment, body) in enumerate(held)
    ]


def read(github: GitHubOfRenderings, texts: list[Any], limits: Any = LIMITS) -> Any:
    return assistant.read_renderings(
        texts, limits, github.send, github.clock, github.wait
    )


def rendered(renderings: Any, texts: list[Any]) -> list[str | None]:
    return [renderings.of(text) for text in texts]


def asked(github: GitHubOfRenderings) -> list[int]:
    """How many texts each request of renderings asked for, in their order."""
    return [
        github.texts_asked(request)
        for request in github.requests
        if request["query"] != assistant.CURSORS
    ]


def test_the_renderings_of_issues_comments_and_discussions_are_read():
    github = GitHubOfRenderings()
    texts = [
        issue(github, 12),
        *comments(github, 12, ["First.", "Second."]),
        issue(github, 7),
    ]
    github.discussions[(REPOSITORY, 3)] = "A discussion."
    github.answers[(REPOSITORY, 3)] = "Its answer."
    texts += [
        assistant.Text(REPOSITORY, assistant.DISCUSSION, 3, "A discussion."),
        assistant.Text(REPOSITORY, assistant.ANSWER, 3, "Its answer."),
    ]
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [html_of(text.body) for text in texts]
    # One request, and no cursors: the comments are one window from the first.
    assert len(github.requests) == 1
    assert (
        renderings.requests == 1
        and renderings.points == 1
        and renderings.lowest == 4999
    )
    assert not renderings.fallbacks


def pattern_of(template: str, **parts: str) -> str:
    """A pattern of the documents that a template of the module makes."""
    pattern = ""
    for literal, name, _, _ in string.Formatter().parse(template):
        pattern += re.escape(literal)
        if name is not None:
            pattern += parts[name]
    return pattern


WINDOW = pattern_of(
    assistant.WINDOW_FIELD, alias=r"w\d+", first=r"\d+", after=r"(?:, after: \$w\d+)?"
)
# Each field under an alias of the number that it reads.
FIELDS = [
    pattern_of(assistant.ISSUE_FIELD, alias=r"i(\d+)", number=r"\1"),
    pattern_of(assistant.DISCUSSION_FIELD, alias=r"d(\d+)", number=r"\1"),
    pattern_of(assistant.ANSWER_FIELD, alias=r"a(\d+)", number=r"\1"),
    pattern_of(assistant.PULL_FIELD, alias=r"p(\d+)", number=r"\1"),
    pattern_of(
        assistant.COMMENTS_FIELD,
        alias=r"c(\d+)",
        number=r"\1",
        windows=f"{WINDOW}(?: {WINDOW})*",
    ),
]
DOCUMENT = pattern_of(
    assistant.RENDERINGS, variables=r"(?:, \$w\d+: String!)*", fields="(.+)"
)


def test_renderings_are_read_by_number():
    """Every request is built from the closed list of documents, each of which reads
    its texts by the number of their issue, discussion or pull request, under an alias
    of that number, and asks for nothing else."""
    github = GitHubOfRenderings()
    texts = [
        issue(github, 12),
        *comments(github, 12, ["a", "b", "c"], hidden=frozenset({1})),
    ]
    github.discussions[(REPOSITORY, 3)] = "A discussion."
    github.answers[(REPOSITORY, 3)] = "Its answer."
    texts += [
        assistant.Text(REPOSITORY, assistant.DISCUSSION, 3, "A discussion."),
        assistant.Text(REPOSITORY, assistant.ANSWER, 3, "Its answer."),
        assistant.Text(REPOSITORY, assistant.PULL, 9, "A description."),
        issue(github, 5, repository=OTHER),
    ]
    github.pulls[(REPOSITORY, 9)] = "A description."
    renderings = read(github, texts)
    assert len(renderings.html) == len(texts) - 1
    assert github.requests[0]["query"] == assistant.CURSORS
    assert set(github.requests[0]["variables"]) == {"owner", "name", "number", "after"}
    for request in github.requests[1:]:
        document = re.fullmatch(DOCUMENT, request["query"])
        assert document, request["query"]
        for part in re.split(r" (?=[icdap]\d+: )", document[1]):
            assert any(re.fullmatch(field, part) for field in FIELDS), part
        assert set(request["variables"]) - {"owner", "name"} <= {
            f"w{n}" for n in range(100)
        }
    assert [request["variables"]["name"] for request in github.requests] == [
        "project",
        "project",
        "other",
    ]


def test_renderings_come_in_requests_of_the_budget():
    github = GitHubOfRenderings()
    # About 0.95 MB of estimate each: 16 of them fill the bytes of a request.
    footnotes = "[^1]" * 2200
    by_bytes = [
        issue(github, number, f"{number} {footnotes}") for number in range(1, 21)
    ]
    read(github, by_bytes)
    assert asked(github) == [16, 4]
    # 84,000 padded cells each: four fill the cells of a request.
    github = GitHubOfRenderings()
    table = "|" + "h|" * 280 + "\n|" + "-|" * 280 + "\n" + "|x\n" * 299
    assert assistant.rendering_estimate(table, REPOSITORY).cells == 84_000
    by_cells = [issue(github, number, f"{number}\n\n{table}") for number in range(1, 7)]
    read(github, by_cells)
    assert asked(github) == [4, 2]
    # A hundred texts at most, and the texts of one repository in a request.
    github = GitHubOfRenderings()
    many = [issue(github, number) for number in range(1, 102)]
    others = [issue(github, number, repository=OTHER) for number in (1, 2)]
    renderings = read(github, [*many[:50], *others, *many[50:]])
    assert asked(github) == [50, 2, 51]
    assert renderings.of(others[0]) == html_of("Issue 1.")
    github = GitHubOfRenderings()
    read(github, many)
    assert asked(github) == [100, 1]


def test_a_window_ends_before_a_text_left_out():
    """A collapsed comment, an empty one and one above the cap aren't asked for; the
    windows end before each and start after it, at the cursor of the comment
    before them, which is read once."""
    github = GitHubOfRenderings()
    too_large = "[^1]" * 3000
    texts = comments(
        github, 12, ["a", "b", "c", too_large, "d", "", "e"], hidden=frozenset({1})
    )
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [
        html_of("a"),
        None,
        html_of("c"),
        None,
        html_of("d"),
        None,
        html_of("e"),
    ]
    cursors, request = github.requests
    assert (
        cursors["query"] == assistant.CURSORS and cursors["variables"]["after"] is None
    )
    assert re.findall(
        r"w\d+: comments\(first: \d+(?:, after: \$w\d+)?\)", request["query"]
    ) == [
        "w0: comments(first: 1)",
        "w1: comments(first: 1, after: $w1)",
        "w2: comments(first: 1, after: $w2)",
        "w3: comments(first: 1, after: $w3)",
    ]
    ids = [text.comment for text in texts]
    assert [request["variables"][f"w{index}"] for index in (1, 2, 3)] == [
        f"cursor:{ids[1]}",
        f"cursor:{ids[3]}",
        f"cursor:{ids[5]}",
    ]
    assert renderings.fallbacks == {assistant.ESTIMATED_TOO_LARGE: 1}
    assert renderings.requests == 2


def test_the_cursors_are_read_only_when_a_window_needs_them():
    github = GitHubOfRenderings()
    texts = comments(github, 12, ["a", "b"], hidden=frozenset({1}))
    read(github, texts)
    assert [request["query"] for request in github.requests] != [assistant.CURSORS]
    assert all(request["query"] != assistant.CURSORS for request in github.requests)
    # More than a request of comments: the second window starts after the cursor of
    # the 100th comment, which the first page of the cursors holds.
    github = GitHubOfRenderings()
    texts = comments(github, 12, [f"c{index}" for index in range(250)])
    renderings = read(github, texts)
    assert asked(github) == [100, 100, 50]
    cursors = [
        request for request in github.requests if request["query"] == assistant.CURSORS
    ]
    assert [request["variables"]["after"] for request in cursors] == [
        None,
        f"cursor:{texts[99].comment}",
    ]
    assert all(renderings.of(text) == html_of(text.body) for text in texts)


def test_the_cursors_are_read_after_a_window_failed():
    github = GitHubOfRenderings()
    texts = comments(github, 12, ["a", "b", "c", "d"])
    github.failing = lambda aliases, request: (
        SHAPES["a 504 with an HTML page"] if github.texts_asked(request) == 4 else None
    )
    renderings = read(github, texts)
    # The window of four failed whole, before its cursors were known; its second
    # half needs the cursor of the second comment, read when it goes.
    queries = [request["query"] == assistant.CURSORS for request in github.requests]
    assert queries == [False, False, True, False]
    assert asked(github) == [4, 2, 2]
    assert rendered(renderings, texts) == [html_of(body) for body in "abcd"]
    assert renderings.failed == 1 and not renderings.fallbacks


def test_a_failed_cursor_read_leaves_its_windows_out():
    github = GitHubOfRenderings()
    texts = [
        issue(github, 12),
        *comments(github, 12, ["a", "b", "c"], hidden=frozenset({1})),
    ]
    github.failing = lambda aliases, request: (
        SHAPES["a body cut off"] if request["query"] == assistant.CURSORS else None
    )
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [
        html_of("Issue 12."),
        html_of("a"),
        None,
        None,
    ]
    assert renderings.fallbacks == {assistant.FAILED: 1}
    assert renderings.failed == 1 and renderings.points == 1 + assistant.FAILED_POINTS


def test_a_comment_that_its_cursors_do_not_know_changed():
    github = GitHubOfRenderings()
    texts = comments(github, 12, ["a", "b", "c"], hidden=frozenset({1}))
    # The comment before the window was deleted between the two steps.
    del github.comments[(REPOSITORY, 12)][1]
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [html_of("a"), None, None]
    assert renderings.fallbacks == {assistant.CHANGED: 1}


def test_a_text_estimated_or_rendered_too_large_is_left_out():
    github = GitHubOfRenderings()
    small, large = issue(github, 1), issue(github, 2, "[^1]" * 3000)
    arriving = issue(github, 3, "Short, but rendered large.")
    github.html["Short, but rendered large."] = "<p>" + "x" * assistant.CAP + "</p>"
    renderings = read(github, [small, large, arriving])
    assert rendered(renderings, [small, large, arriving]) == [
        html_of("Issue 1."),
        None,
        None,
    ]
    assert asked(github) == [2]
    assert renderings.fallbacks == {
        assistant.ESTIMATED_TOO_LARGE: 1,
        assistant.ARRIVED_TOO_LARGE: 1,
    }


@pytest.mark.parametrize("shape", SHAPES)
def test_a_failed_request_is_split_in_halves(shape):
    """One text that fails in a request of eight: the request and the halves that
    hold it fail, each sent once, and never whole again."""
    github = GitHubOfRenderings()
    texts = [issue(github, number) for number in range(1, 9)]
    github.failing = lambda aliases, request: SHAPES[shape] if "i6" in aliases else None
    renderings = read(github, texts)
    assert asked(github) == [8, 4, 4, 2, 1, 1, 2]
    assert rendered(renderings, texts) == [
        html_of(text.body) if text.number != 6 else None for text in texts
    ]
    assert renderings.fallbacks == {assistant.FAILED: 1}
    assert renderings.failed == 4
    assert renderings.points == 3 + 4 * assistant.FAILED_POINTS


def test_a_call_that_runs_past_its_time_is_split_too():
    github = GitHubOfRenderings()
    texts = [issue(github, number) for number in range(1, 3)]
    github.seconds = lambda request: 40.0 if "i2: issue" in request["query"] else 0.5
    renderings = read(github, texts)
    assert [request["timeout"] for request in github.requests] == [30.0, 30.0, 30.0]
    assert rendered(renderings, texts) == [html_of("Issue 1."), None]
    assert renderings.fallbacks == {assistant.FAILED: 1}


def test_a_window_is_split_at_its_middle_comment():
    github = GitHubOfRenderings()
    texts = comments(github, 12, ["a", "b", "c", "bad", "e"])

    def failing(aliases, request):
        if request["query"] == assistant.CURSORS:
            return None
        nodes = github.answered(REPOSITORY, request, {"cost": 1, "remaining": 5000})
        return SHAPES["a body cut off"] if '"bad"' in nodes.stdout else None

    github.failing = failing
    renderings = read(github, texts)
    assert asked(github) == [5, 3, 2, 1, 1]
    assert rendered(renderings, texts) == [
        html_of("a"),
        html_of("b"),
        html_of("c"),
        None,
        html_of("e"),
    ]


def test_a_text_that_fails_alone_is_left_out():
    github = GitHubOfRenderings()
    text = issue(github, 1)
    github.failing = lambda aliases, request: SHAPES["errors and no data"]
    renderings = read(github, [text])
    assert renderings.of(text) is None and len(github.requests) == 1
    assert renderings.fallbacks == {assistant.FAILED: 1}


# One more try for a text of the task (#598)


def task(text: Any) -> Any:
    """The text as one of the task: the issue, or the comment that started it."""
    return dataclasses.replace(text, first=True)


def failing_once(answer: Any, picked: Any = lambda request: True) -> Any:
    """A `failing` of GitHubOfRenderings that gives the answer to the first request
    that `picked` picks, and GitHub's own to every other."""
    left = [answer]

    def failing(aliases: set[str], request: dict[str, Any]) -> Any:
        return left.pop() if left and picked(request) else None

    return failing


def is_cursors(request: dict[str, Any]) -> bool:
    return bool(request["query"] == assistant.CURSORS)


@pytest.mark.parametrize("shape", SHAPES)
def test_a_text_of_the_task_that_fails_alone_goes_once_more(shape):
    """The issue of a new issue, alone in its request: one failure in any shape
    that isn't a rate limit, then GitHub's answer after the pause, which the clock
    of the command counts."""
    github = GitHubOfRenderings()
    text = task(issue(github, 12))
    github.failing = failing_once(SHAPES[shape])
    renderings = read(github, [text])
    assert renderings.of(text) == html_of("Issue 12.")
    assert (renderings.requests, renderings.failed) == (2, 1)
    assert not renderings.fallbacks
    assert renderings.points == 1 + assistant.FAILED_POINTS
    assert github.waits == [assistant.RETRY_SECONDS]
    assert github.now == 0.5 + assistant.RETRY_SECONDS + 0.5


def test_a_text_of_the_task_that_fails_twice_is_left_out():
    github = GitHubOfRenderings()
    text = task(issue(github, 12))
    github.failing = lambda aliases, request: SHAPES["a 504 with an HTML page"]
    renderings = read(github, [text])
    assert renderings.of(text) is None
    assert renderings.fallbacks == {assistant.FAILED: 1}
    assert (renderings.requests, renderings.failed) == (2, 2)
    assert renderings.points == 2 * assistant.FAILED_POINTS
    assert github.waits == [assistant.RETRY_SECONDS]


def test_the_split_of_a_request_of_the_task_is_its_one_more_try():
    """The issue and the comment of the task fail together, then the issue fails
    alone: the split already tried it again, so it doesn't go a third time. Texts
    of the task packed many to a request, as Evaluate's samples, get the tries of
    their splits, and no more."""
    github = GitHubOfRenderings()
    texts = [task(issue(github, 12)), task(comments(github, 12, ["a"])[0])]
    github.failing = lambda aliases, request: (
        SHAPES["a 504 with an HTML page"] if "i12" in aliases else None
    )
    renderings = read(github, texts)
    assert asked(github) == [2, 1, 1]
    assert rendered(renderings, texts) == [None, html_of("a")]
    assert renderings.fallbacks == {assistant.FAILED: 1} and not github.waits
    github = GitHubOfRenderings()
    texts = [task(issue(github, number)) for number in range(1, 9)]
    github.failing = lambda aliases, request: (
        SHAPES["a body cut off"] if "i6" in aliases else None
    )
    renderings = read(github, texts)
    assert asked(github) == [8, 4, 4, 2, 1, 1, 2]
    assert renderings.fallbacks == {assistant.FAILED: 1} and not github.waits


def reply_task(github: GitHubOfRenderings, count: int, place: int) -> list[Any]:
    """The issue and its comments in the order of the first step, with the issue
    and the comment at `place` (from 1) as the texts of the task."""
    held = comments(github, 12, [f"c{index}" for index in range(count)])
    held[place - 1] = task(held[place - 1])
    return [task(issue(github, 12)), *held]


@pytest.mark.parametrize(
    ("count", "place", "after"),
    [(3, 3, None), (151, 150, None), (151, 150, 99)],
    ids=["third", "on the second page, its first fails", "its second fails"],
)
def test_the_cursors_of_a_comment_of_the_task_go_once_more(count, place, after):
    """The window of the comment of the task needs the cursor of the comment before
    it; the page of the cursors that fails once goes once more after the pause."""
    github = GitHubOfRenderings()
    texts = reply_task(github, count, place)
    wanted = None if after is None else f"cursor:{texts[1 + after].comment}"
    github.failing = failing_once(
        SHAPES["errors and no data"],
        lambda request: is_cursors(request) and request["variables"]["after"] == wanted,
    )
    renderings = read(github, texts)
    pages = [
        request["variables"]["after"]
        for request in github.requests
        if is_cursors(request)
    ]
    assert pages.count(wanted) == 2 and len(pages) == (count - 1) // 100 + 2
    assert all(renderings.of(text) == html_of(text.body) for text in texts[1:])
    assert renderings.of(texts[0]) == html_of("Issue 12.")
    assert renderings.failed == 1 and not renderings.fallbacks
    assert github.waits == [assistant.RETRY_SECONDS]


def test_the_cursors_of_a_comment_of_the_task_that_fail_twice_leave_it_out():
    """Both reads of the cursors fail: the comment of the task is left out as
    before the second try, and the issue is read."""
    github = GitHubOfRenderings()
    texts = reply_task(github, 3, 3)
    github.failing = lambda aliases, request: (
        SHAPES["a body cut off"] if is_cursors(request) else None
    )
    renderings = read(github, texts)
    assert [is_cursors(request) for request in github.requests[:2]] == [True, True]
    assert renderings.of(texts[0]) == html_of("Issue 12.")
    assert renderings.of(texts[3]) is None
    assert renderings.fallbacks == {assistant.FAILED: 1}
    assert renderings.failed == 2 and github.waits == [assistant.RETRY_SECONDS]


def test_no_other_text_goes_once_more():
    """A lone other issue, and the cursors of a later comment that isn't of the
    task, each fail once and are each sent once."""
    github = GitHubOfRenderings()
    text = issue(github, 7)
    github.failing = failing_once(SHAPES["a 504 with an HTML page"])
    renderings = read(github, [text])
    assert renderings.fallbacks == {assistant.FAILED: 1}
    assert len(github.requests) == 1 and not github.waits
    github = GitHubOfRenderings()
    texts = [
        task(issue(github, 12)),
        *comments(github, 12, ["a", "b", "c"], hidden=frozenset({1})),
    ]
    github.failing = failing_once(SHAPES["a body cut off"], is_cursors)
    renderings = read(github, texts)
    assert [is_cursors(request) for request in github.requests].count(True) == 1
    assert rendered(renderings, texts) == [
        html_of("Issue 12."),
        html_of("a"),
        None,
        None,
    ]
    assert renderings.fallbacks == {assistant.FAILED: 1} and not github.waits


def test_no_text_of_the_task_goes_once_more_after_an_answer_that_was_taken():
    """The rate limit of the hour ends the renderings; a rendering above the cap and
    a null for NOT_FOUND are answers, which a second try wouldn't change."""
    github = GitHubOfRenderings()
    texts = reply_task(github, 3, 3)
    github.failing = lambda aliases, request: PRIMARY
    renderings = read(github, texts)
    assert len(github.requests) == 1 and not github.waits
    assert renderings.fallbacks == {assistant.OTHER_LIMIT: 4}
    github = GitHubOfRenderings()
    text = task(issue(github, 12))
    github.failing = lambda aliases, request: PRIMARY
    renderings = read(github, [text])
    assert len(github.requests) == 1 and not github.waits
    assert renderings.fallbacks == {assistant.OTHER_LIMIT: 1}
    github = GitHubOfRenderings()
    large = task(issue(github, 12, "Short, but rendered large."))
    github.html[large.body] = "<p>" + "x" * assistant.CAP + "</p>"
    gone = task(assistant.Text(REPOSITORY, assistant.ISSUE, 13, "Gone."))
    for text, reason in (
        (large, assistant.ARRIVED_TOO_LARGE),
        (gone, assistant.NULL_ANSWER),
    ):
        github.requests.clear()
        renderings = read(github, [text])
        assert len(github.requests) == 1 and renderings.fallbacks == {reason: 1}
    assert not github.waits


@pytest.mark.parametrize("first", [True, False])
def test_a_secondary_rate_limit_is_waited_for_once_in_a_command(first, capsys):
    """The minute that GitHub asks for, then the same request once more, also for a
    text that is none of the task, as the event job reads a new issue."""
    github = GitHubOfRenderings()
    text = issue(github, 12)
    text = task(text) if first else text
    github.failing = failing_once(SECONDARY)
    renderings = read(github, [text], assistant.CONTEXT_RENDERING_LIMITS)
    assert renderings.of(text) == html_of("Issue 12.")
    assert github.waits == [60] and renderings.waited and renderings.stopped is None
    assert github.requests[0]["query"] == github.requests[1]["query"]
    # The refused request counts as a failed one.
    assert (renderings.requests, renderings.failed) == (2, 1)
    assert renderings.points == assistant.FAILED_POINTS + 1
    assert capsys.readouterr().out == (
        "::notice::GitHub's secondary rate limit refused the renderings; trying once "
        "more in 60 s\n"
    )
    # A later read of the same command waits no more, and so does this one, when
    # GitHub refuses the second try as well.
    later = assistant.CONTEXT_RENDERING_LIMITS.after(renderings, 61.0)
    github.failing = lambda aliases, request: SECONDARY
    for limits, waits in ((later, []), (assistant.CONTEXT_RENDERING_LIMITS, [60])):
        github.waits.clear()
        renderings = read(github, [text], limits)
        assert github.waits == waits and renderings.waited is bool(waits)
        assert renderings.fallbacks == {assistant.OTHER_LIMIT: 1}
        assert renderings.stopped == assistant.OTHER_LIMIT


def test_the_cursors_of_a_comment_wait_for_a_secondary_rate_limit_too():
    github = GitHubOfRenderings()
    texts = reply_task(github, 3, 3)
    github.failing = failing_once(SECONDARY, is_cursors)
    renderings = read(github, texts)
    assert all(rendered(renderings, texts)) and github.waits == [60]


@pytest.mark.parametrize(
    ("seconds", "waits"),
    [(60 + assistant.CALL_SECONDS, [60]), (59.5 + assistant.CALL_SECONDS, [])],
)
def test_a_command_waits_only_while_its_time_holds_the_wait_and_a_call(seconds, waits):
    """The job of the attachments, with a minute in all, waits for none."""
    github = GitHubOfRenderings(seconds=0.0)
    text = task(issue(github, 12))
    github.failing = failing_once(SECONDARY)
    renderings = read(github, [text], assistant.Limits(seconds))
    assert github.waits == waits and bool(renderings.html) is bool(waits)
    assert assistant.ATTACHMENTS_SECONDS < 60 + assistant.CALL_SECONDS


def test_the_wait_leaves_no_request_that_a_limit_of_the_command_refuses():
    """The refused request counts: with it, the command is at its failed requests."""
    github = GitHubOfRenderings()
    text = task(issue(github, 12))
    github.failing = failing_once(SECONDARY)
    renderings = read(github, [text], assistant.Limits(180.0, failures=1))
    assert len(github.requests) == 1 and github.waits == [60]
    assert renderings.fallbacks == {assistant.OTHER_LIMIT: 1}


def test_the_reads_of_a_command_remember_that_one_of_them_waited():
    waited, other = assistant.Renderings(waited=True), assistant.Renderings()
    for first, second in ((waited, other), (other, waited)):
        first.add(second)
        assert first.waited


def test_one_more_try_stays_inside_the_limits_of_the_command():
    """The pause ends with the time of the command, and the try with the time that
    is left; a limit that refuses the try leaves the text out with its reason; the
    reserve doesn't hold the try back."""
    github = GitHubOfRenderings(seconds=8.0)
    text = task(issue(github, 12))
    github.failing = failing_once(SHAPES["a 504 with an HTML page"])
    renderings = read(github, [text], assistant.Limits(20.0))
    assert [request["timeout"] for request in github.requests] == [20.0, 10.0]
    assert renderings.of(text) == html_of("Issue 12.") and github.now == 18.0
    github = GitHubOfRenderings(seconds=9.0)
    github.failing = lambda aliases, request: SHAPES["a body cut off"]
    renderings = read(github, [text], assistant.Limits(10.0))
    assert len(github.requests) == 1 and github.waits == [1.0]
    assert renderings.fallbacks == {assistant.OUT_OF_TIME: 1}
    for limits in (
        assistant.Limits(60.0, points=2 * assistant.FAILED_POINTS - 1),
        assistant.Limits(60.0, failures=1),
    ):
        github = GitHubOfRenderings()
        github.failing = lambda aliases, request: SHAPES["a body cut off"]
        renderings = read(github, [text], limits)
        assert len(github.requests) == 1 and not github.waits
        assert renderings.fallbacks == {assistant.OTHER_LIMIT: 1}
    github = GitHubOfRenderings()
    text = task(issue(github, 12))
    github.failing = failing_once(SHAPES["exit 0 and no answer"])
    renderings = read(github, [text], assistant.Limits(60.0, lowest=100))
    assert renderings.of(text) == html_of("Issue 12.") and len(github.requests) == 2


def test_github_pauses_in_real_time_before_one_more_try(monkeypatch):
    """GitHub.renderings pauses with time.sleep, never through the waits of _gh."""
    slept = []
    monkeypatch.setattr(assistant.time, "sleep", slept.append)

    def run(command, **options):
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(assistant.subprocess, "run", run)
    text = assistant.Text(REPOSITORY, assistant.ISSUE, 1, "x", first=True)
    renderings = assistant.GitHub(REPOSITORY).renderings([text], LIMITS)
    assert slept == [assistant.RETRY_SECONDS]
    assert renderings.fallbacks == {assistant.FAILED: 1} and renderings.failed == 2


def test_a_partial_answer_keeps_the_other_renderings():
    """An alias or a repository that GitHub answers null, with NOT_FOUND or FORBIDDEN
    on its path, leaves only its texts out."""
    github = GitHubOfRenderings()
    texts = [
        issue(github, 1),
        assistant.Text(REPOSITORY, assistant.ISSUE, 2, "Gone."),
        issue(github, 3),
    ]
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [
        html_of("Issue 1."),
        None,
        html_of("Issue 3."),
    ]
    assert (
        renderings.fallbacks == {assistant.NULL_ANSWER: 1} and len(github.requests) == 1
    )
    private = [issue(github, number, repository=OTHER) for number in (1, 2)]
    github.failing = lambda aliases, request: (
        done(
            {
                "data": {"repository": None},
                "errors": [{"type": "FORBIDDEN", "path": ["repository"]}],
            },
            "gh: forbidden",
            1,
        )
        if request["variables"]["name"] == "other"
        else None
    )
    renderings = read(github, [*private, texts[0]])
    assert rendered(renderings, [*private, texts[0]]) == [
        None,
        None,
        html_of("Issue 1."),
    ]
    assert renderings.fallbacks == {assistant.NULL_ANSWER: 2} and renderings.failed == 0


def test_a_null_without_a_reason_or_a_missing_alias_fails_the_request():
    github = GitHubOfRenderings()
    texts = [issue(github, 1), issue(github, 2)]

    def without(alias, value):
        def failing(aliases, request):
            answer = json.loads(
                github.answered(
                    REPOSITORY, request, {"cost": 1, "remaining": 5000}
                ).stdout
            )
            repository = answer["data"]["repository"]
            if alias in repository and len(repository) > 1:
                if value is ...:
                    del repository[alias]
                else:
                    repository[alias] = value
            return done(answer)

        return failing

    for alias, value in [("i2", ...), ("i2", None), ("i2", {"body": "Issue 2."})]:
        github.requests.clear()
        github.failing = without(alias, value)
        renderings = read(github, texts)
        assert asked(github) == [2, 1, 1]
        assert rendered(renderings, texts) == [html_of("Issue 1."), html_of("Issue 2.")]


def test_an_answer_is_taken_by_its_alias_or_its_comment():
    github = GitHubOfRenderings()
    texts = [issue(github, 2), issue(github, 1), *comments(github, 1, ["x", "y"])]

    def shuffled(aliases, request):
        answer = json.loads(
            github.answered(REPOSITORY, request, {"cost": 1, "remaining": 5000}).stdout
        )
        repository = answer["data"]["repository"]
        answer["data"]["repository"] = dict(reversed(list(repository.items())))
        repository["c1"]["w0"]["nodes"].reverse()
        return done(answer)

    github.failing = shuffled
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [html_of(text.body) for text in texts]


def test_a_text_edited_between_the_two_readings_is_left_out():
    github = GitHubOfRenderings()
    texts = [issue(github, 1), *comments(github, 1, ["x", "y"])]
    github.discussions[(REPOSITORY, 4)] = "A discussion."
    texts += [
        assistant.Text(REPOSITORY, assistant.DISCUSSION, 4, "An earlier discussion."),
        assistant.Text(REPOSITORY, assistant.ANSWER, 4, "An answer that went."),
    ]
    github.issues[(REPOSITORY, 1)] = "Issue 1, edited."
    held = github.comments[(REPOSITORY, 1)]
    held[1] = ("1", held[1][1])
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [None, html_of("x"), None, None, None]
    assert renderings.fallbacks == {assistant.CHANGED: 4}


def test_a_rendering_failure_never_fails_the_run(monkeypatch, tmp_path):
    """GitHub.renderings raises on no shape that gh gives, and runs gh itself."""
    texts = [assistant.Text(REPOSITORY, assistant.ISSUE, 1, "Issue 1.")]
    for answer in SHAPES.values():
        calls = fake_gh(
            monkeypatch,
            tmp_path,
            {
                "stdout": answer.stdout,
                "stderr": answer.stderr,
                "status": answer.returncode,
            },
        )
        renderings = assistant.GitHub(REPOSITORY).renderings(texts, LIMITS)
        assert renderings.of(texts[0]) is None and renderings.fallbacks == {
            assistant.FAILED: 1
        }
        assert [command for command, _ in calls] == [
            ["gh", "api", "graphql", "--input", "-"]
        ]


def test_an_answer_cut_within_a_character_is_a_failed_call(monkeypatch):
    """An answer whose connection breaks off can end within the bytes of a character:
    its request fails like any other that is cut off, and so does a read of the
    sources, never with an error of the decoding."""
    cut = 'import sys; sys.stdout.buffer.write(b\'{"data": "Gr\\xc3\'); sys.exit(1)'

    def run(command, **options):
        return REAL_RUN([sys.executable, "-I", "-c", cut], **options)

    monkeypatch.setattr(assistant.subprocess, "run", run)
    github = assistant.GitHub(REPOSITORY)
    text = assistant.Text(REPOSITORY, assistant.ISSUE, 1, "Issue 1.")
    assert github.renderings([text], LIMITS).fallbacks == {assistant.FAILED: 1}
    with pytest.raises(assistant.GitHubError):
        github.issue(1)


def test_github_s_answers_to_requests_by_number(monkeypatch, tmp_path):
    """The answers that GitHub gave to two requests of the test repository of #521:
    the cursors of an issue's comments, then two issues, an answer and two windows
    of comments, with gh exiting 1 for the issue that doesn't exist."""
    repository = RECORDED["repository"]
    cursors, answer = RECORDED["exchanges"]
    data = json.loads(answer["stdout"])["data"]["repository"]
    edges = json.loads(cursors["stdout"])["data"]["repository"]["issue"]["comments"][
        "edges"
    ]
    shown = {
        node["fullDatabaseId"]: node["body"]
        for window in data["c6"].values()
        for node in window["nodes"]
    }
    texts = [
        assistant.Text(repository, assistant.ISSUE, 1, data["i1"]["body"]),
        *(
            assistant.Text(
                repository,
                assistant.COMMENT,
                6,
                shown.get(edge["node"]["fullDatabaseId"], ""),
                edge["node"]["fullDatabaseId"],
                edge["node"]["fullDatabaseId"] not in shown,
            )
            for edge in edges
        ),
        assistant.Text(repository, assistant.ISSUE, 35, "Never there."),
        assistant.Text(repository, assistant.ANSWER, 38, "Never given."),
    ]
    calls = fake_gh(
        monkeypatch,
        tmp_path,
        *(
            {"stdout": e["stdout"], "stderr": e["stderr"], "status": e["status"]}
            for e in (cursors, answer)
        ),
    )
    renderings = assistant.GitHub(repository).renderings(texts, LIMITS)
    assert [json.loads(sent) for _, sent in calls] == [
        {"query": exchange["query"], "variables": exchange["variables"]}
        for exchange in (cursors, answer)
    ]
    assert (
        renderings.of(texts[0]) == data["i1"]["bodyHTML"] and len(renderings.html) == 3
    )
    assert renderings.fallbacks == {assistant.NULL_ANSWER: 1, assistant.CHANGED: 1}
    assert renderings.lowest == 4879 and renderings.failed == 0


def test_a_call_of_gh_ends_after_its_seconds(monkeypatch):
    """gh runs with a timeout of CALL_SECONDS, or less when the command has less
    left; a call that runs past it is a failed request."""
    timeouts = []

    def run(command, **options):
        timeouts.append(options["timeout"])
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(assistant.subprocess, "run", run)
    texts = [assistant.Text(REPOSITORY, assistant.ISSUE, 1, "x")]
    renderings = assistant.GitHub(REPOSITORY).renderings(texts, LIMITS)
    assert timeouts == [assistant.CALL_SECONDS]
    assert renderings.fallbacks == {assistant.FAILED: 1} and renderings.failed == 1
    renderings = assistant.GitHub(REPOSITORY).renderings(texts, assistant.Limits(0.0))
    assert len(timeouts) == 1 and renderings.fallbacks == {assistant.OUT_OF_TIME: 1}


@pytest.mark.parametrize("spent", [LIMITS.seconds, 200.0])
def test_a_request_that_the_time_spent_keeps_back_is_not_counted(spent):
    """The time can run out between the look at the limits and the request, which
    then doesn't go: also where it ends right then, with no second left."""
    github = GitHubOfRenderings()
    # The start, the two looks at the limits, then the time left to the request.
    times = iter([0.0, 0.0, 0.0, spent])
    texts = [issue(github, 1)]
    renderings = assistant.read_renderings(
        texts, LIMITS, github.send, lambda: next(times, spent)
    )
    assert not github.requests and renderings.requests == 0
    assert renderings.fallbacks == {assistant.OUT_OF_TIME: 1}


def test_the_time_of_the_command_ends_between_two_requests():
    github = GitHubOfRenderings(seconds=2.0)
    texts = [issue(github, number, FOOTNOTES) for number in range(1, 40)]
    renderings = read(github, texts, assistant.Limits(4.0))
    assert renderings.requests == 2 and renderings.fallbacks == {
        assistant.OUT_OF_TIME: 39 - 32
    }


def test_the_limits_can_end_while_the_cursors_are_read():
    """The comment before a window lies on the second page of the cursors, and the
    limit of requests ends the reading after the first."""
    github = GitHubOfRenderings()
    texts = comments(
        github, 12, [f"c{n}" for n in range(150)], hidden=frozenset(range(120))
    )
    renderings = read(github, texts, assistant.Limits(60.0, requests=1))
    assert [request["query"] for request in github.requests] == [assistant.CURSORS]
    assert renderings.fallbacks == {assistant.OTHER_LIMIT: 30}


def test_a_limit_while_the_cursors_are_read_counts_each_text_once():
    """The cursors of the first issue fail and its window is left out; the limit of
    requests then ends the cursors of the second: only its window is left."""
    github = GitHubOfRenderings()
    texts = [
        *comments(github, 12, ["a", "b"], hidden=frozenset({0})),
        *comments(github, 13, ["c", "d"], hidden=frozenset({0})),
    ]
    github.failing = lambda aliases, request: SHAPES["a 504 with an HTML page"]
    renderings = read(github, texts, assistant.Limits(60.0, requests=2))
    assert renderings.fallbacks == {assistant.FAILED: 1, assistant.OTHER_LIMIT: 1}


def test_a_request_of_windows_that_all_lack_their_cursors_is_not_sent():
    github = GitHubOfRenderings()
    texts = comments(github, 12, ["a", "b"], hidden=frozenset({0}))
    github.failing = lambda aliases, request: SHAPES["a body cut off"]
    renderings = read(github, texts)
    assert [request["query"] for request in github.requests] == [assistant.CURSORS]
    assert renderings.fallbacks == {assistant.FAILED: 1}


def test_a_text_given_twice_is_asked_for_once():
    github = GitHubOfRenderings()
    text = issue(github, 1)
    renderings = read(github, [text, text])
    assert asked(github) == [1] and renderings.of(text) == html_of("Issue 1.")


def test_the_comments_of_an_issue_that_went_are_left_out():
    github = GitHubOfRenderings()
    texts = [issue(github, 1), *comments(github, 12, ["a", "b"])]
    github.gone.add(12)
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [html_of("Issue 1."), None, None]
    assert renderings.fallbacks == {assistant.NULL_ANSWER: 2}


@pytest.mark.parametrize(
    "change",
    [
        lambda window: window.clear(),
        lambda window: window.update(nodes=None),
        lambda window: window["nodes"][0].pop("fullDatabaseId"),
        lambda window: window["nodes"][0].pop("bodyHTML"),
    ],
)
def test_a_window_of_another_shape_fails_its_request(change):
    github = GitHubOfRenderings()
    texts = comments(github, 12, ["a", "b"])

    def failing(aliases, request):
        if request["query"] == assistant.CURSORS:
            return None
        answer = json.loads(
            github.answered(REPOSITORY, request, {"cost": 1, "remaining": 5000}).stdout
        )
        change(answer["data"]["repository"]["c12"]["w0"])
        return done(answer)

    github.failing = failing
    renderings = read(github, texts)
    assert renderings.fallbacks == {assistant.FAILED: 2} and renderings.failed == 3


@pytest.mark.parametrize(
    "page",
    [
        {"pageInfo": None, "edges": []},
        {"pageInfo": {"hasNextPage": "yes", "endCursor": "x"}, "edges": []},
        {"pageInfo": {"hasNextPage": True, "endCursor": None}, "edges": []},
        {
            "pageInfo": {"hasNextPage": False},
            "edges": [{"node": {"fullDatabaseId": "1"}}],
        },
        {"pageInfo": {"hasNextPage": False}, "edges": [{"cursor": "x", "node": None}]},
        {"pageInfo": {"hasNextPage": False}, "edges": ["x"]},
    ],
)
def test_a_page_of_cursors_of_another_shape_is_a_failed_read(page):
    body = {"data": {"repository": {"issue": {"comments": page}}}}
    assert assistant.page_of(body) is None
    assert assistant.page_of(None) is None
    assert assistant.page_of({"data": {"repository": None}}) is None


def test_the_renderings_stop_at_the_limits_of_the_command():
    """Each limit ends the renderings of the command; the issue and its comments
    come first, so they keep theirs."""

    def run(limits=LIMITS, seconds=0.5, failing=None, remaining=5000):
        github = GitHubOfRenderings(seconds)
        github.remaining = remaining
        texts = [issue(github, 1), *comments(github, 1, ["x"])]
        texts += [issue(github, number, FOOTNOTES) for number in range(2, 80)]
        if failing:
            github.failing = failing
        renderings = read(github, texts, limits)
        assert renderings.of(texts[0]) and renderings.of(texts[1])
        assert len(renderings.html) + sum(renderings.fallbacks.values()) == 80
        return renderings

    # The first request holds the issue, its comment and 16 other issues, each
    # later one 16 others.
    time = run(assistant.Limits(5.0), seconds=2.0)
    assert time.requests == 3 and time.fallbacks == {assistant.OUT_OF_TIME: 80 - 34}
    requests = run(assistant.Limits(60.0, requests=2))
    assert requests.requests == 2
    assert requests.fallbacks == {assistant.OTHER_LIMIT: 80 - 34}
    points = run(assistant.Limits(60.0, points=24), seconds=9.5)
    assert points.points == 24 and points.requests == 2
    assert points.fallbacks == {assistant.OTHER_LIMIT: 80 - 34}
    low = run(remaining=assistant.RESERVE + 1)
    assert low.lowest == assistant.RESERVE - 1 and low.requests == 2
    assert low.fallbacks == {assistant.OTHER_LIMIT: 80 - 34}
    failures = run(
        assistant.Limits(60.0, failures=2),
        failing=lambda aliases, request: (
            SHAPES["a body cut off"] if "i1" not in aliases else None
        ),
    )
    assert failures.failed == 2 and failures.requests == 3
    assert failures.fallbacks == {assistant.OTHER_LIMIT: 80 - 18}
    # A secondary rate limit is waited for once, and then ends them as well.
    for limit, tries in ((SECONDARY, 2), (PRIMARY, 1)):
        limited = run(
            failing=lambda aliases, request, limit=limit: (
                limit if "i1" not in aliases else None
            )
        )
        assert limited.requests == 1 + tries and limited.failed == tries
        assert limited.fallbacks == {assistant.OTHER_LIMIT: 80 - 18}


def test_the_time_of_a_call_ends_with_the_time_of_the_command():
    github = GitHubOfRenderings(seconds=8.0)
    texts = [issue(github, number, FOOTNOTES) for number in range(1, 40)]
    renderings = read(github, texts, assistant.Limits(20.0))
    assert [request["timeout"] for request in github.requests] == [20.0, 12.0, 4.0]
    assert renderings.requests == 3
    assert renderings.fallbacks == {assistant.OUT_OF_TIME: 39 - 32}


def test_the_limits_of_evaluate_grow_with_its_samples():
    assert assistant.Limits.of_evaluation(200) == assistant.Limits(2180.0, 260, 10, 550)
    assert assistant.Limits(60.0, 60, 10, 150) == assistant.ATTACHMENTS_RENDERING_LIMITS


def test_the_notice_counts_each_reason(capsys):
    renderings = assistant.Renderings()
    renderings.notice()
    assert capsys.readouterr().out == ""
    github = GitHubOfRenderings()
    texts = [
        issue(github, 1),
        issue(github, 2, "[^1]" * 3000),
        assistant.Text(REPOSITORY, assistant.ISSUE, 3, "Gone."),
    ]
    read(github, texts).notice()
    assert capsys.readouterr().out == (
        "::notice::Renderings of GitHub: 1 read; requests: 1, failed: 0; counted "
        "points: 1; seconds: 0.5; lowest remaining points: 4999. Texts left out: 2 "
        "(its estimate is above the cap: 1; GitHub answered null for it: 1).\n"
    )
    read(github, texts[:1]).notice()
    assert capsys.readouterr().out.endswith("Texts left out: 0.\n")
    # A text above the cap alone sends no request, so GitHub reports no points.
    read(GitHubOfRenderings(), texts[1:2]).notice()
    assert "lowest remaining points: none reported." in capsys.readouterr().out


# The estimate: what a text may render to, held against what GitHub rendered.


def planted(head: str, pieces: Iterable[str], tail: str, length: int = 65_536) -> str:
    """A text in the shape of a planted text of #521: a head, as many of the pieces as
    fit, blanks and a tail, of the length of the planted one."""
    text = head
    for piece in pieces:
        if len(text) + len(piece) + len(tail) > length:
            break
        text += piece
    return text + " " * (length - len(text) - len(tail)) + tail


GREEK = [
    "alpha",
    "beta",
    "gamma",
    "delta",
    "epsilon",
    "zeta",
    "eta",
    "theta",
    "iota",
    "kappa",
    "lambda",
    "mu",
    "nu",
    "xi",
    "omicron",
    "pi",
    "rho",
    "sigma",
    "tau",
    "upsilon",
    "phi",
    "chi",
    "psi",
    "omega",
]
KINDS = ["NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION"]
FUNCTION = (
    "// zq comment line about the filler values\nfunction zqStep(count, label) {\n"
    '  const items = ["alpha", "beta", \'gamma\'];\n  let total = 0;\n'
    "  for (let i = 0; i < count; i++) {\n    total += items.length * i + 3.5;\n  }\n"
    "  return `${label}: ${total}`;\n}\n"
)


def tables(columns: int, count: int, rows: int) -> list[str]:
    table = "|" + "h|" * columns + "\n|" + "-|" * columns + "\n" + "|Zq\n" * rows
    return [table + "\n"] * count


def alert(number: int, words: int = 0) -> str:
    text = f"> [!{KINDS[number % 5]}]\n> Zq{number % 10}"
    if words:
        text += " " + " ".join((GREEK * 3)[number % 3 : number % 3 + words])
    return text + "\n\n"


# The planted texts of the measurement of #521, rebuilt in their shape, each with the
# bytes of GitHub's rendering of the planted one.
PLANTED = {
    "footnotes, one definition": (
        planted(
            "Zqfoot1 footnote references.\n\n",
            itertools.repeat("[^1]"),
            "\n\n[^1]: Zqfoot1note alpha beta gamma",
        ),
        6_289_910,
    ),
    "footnotes, distinct": (
        planted(
            "Zqfoot5 distinct footnotes.\n\n",
            [*(f"[^{n}]" for n in range(1, 2993)), "\n\n"],
            "\n".join(f"[^{n}]: Zq{n}" for n in range(1, 2993)),
        ),
        1_377_755,
    ),
    "alerts, short": (
        planted("Zqalert1 alerts.\n\n", map(alert, itertools.count()), ""),
        2_475_137,
    ),
    "alerts, long": (
        planted(
            "Zqalert5 alerts with longer text.\n\n",
            (alert(number, 40) for number in itertools.count()),
            "",
        ),
        268_147,
    ),
    "js, dense": (
        planted(
            "Zqcode1 dense code.\n\n```js\n",
            itertools.repeat("v=" + "+".join("1" * 30) + ";\n"),
            "\n```\n",
        ),
        1_871_545,
    ),
    "js, ordinary": (
        planted(
            "Zqcode5 ordinary code.\n\n```js\n", itertools.repeat(FUNCTION), "\n```\n"
        ),
        594_083,
    ),
    "100-column tables": (
        planted("Zqtable1 padded tables.\n\n", tables(100, 4, 897), "", 16_004),
        3_639_621,
    ),
    "200-column tables": (
        planted("Zqwide1 padded tables.\n\n", tables(200, 16, 310), "", 32_768),
        10_021_864,
    ),
}

# Small cases rendered once through `gh api -X POST markdown`, mode gfm, with the
# test repository of #521 as their context, which wraps each table as bodyHTML does.
ROWS = "|" + "h|" * 20 + "\n|" + "-|" * 20 + "\n" + "|Zq\n" * 20
MEASURED = {
    "a table of 20 columns and 20 rows": (ROWS, 4_613),
    "the same, aligned to the center": (ROWS.replace("-|", ":-:|"), 10_913),
    "the same in a quote": ("".join(f"> {row}\n" for row in ROWS.splitlines()), 4_640),
    "the same in an alert": (
        "> [!NOTE]\n" + "".join(f"> {row}\n" for row in ROWS.splitlines()),
        5_083,
    ),
    "the same in a list": (
        "- item\n\n" + "".join(f"  {row}\n" for row in ROWS.splitlines()),
        4_669,
    ),
    "the same without pipes at the margins": (
        "|".join(["h"] * 20) + "\n" + "|".join(["-"] * 20) + "\n" + "Zq|\n" * 20,
        4_613,
    ),
    "the same with escaped pipes in its cells": (ROWS.replace("|Zq", "|a\\|b"), 4_633),
    "fifty tables of one header cell and no rows": ("|a|\n|-|\n\n" * 50, 6_399),
    "fifty references": ("#6 " * 50, 19_267),
    "fifty words of hex digits": (" ".join(f"{n:07x}abc" for n in range(50)), 567),
    "emoji and shortcodes": (
        "\u26a0\ufe0f \U0001f389 :warning: :tada: :+1: " * 20,
        2_637,
    ),
}
MEASURED_IN = "Dennis-Otto/reading-measurements"
# A body of 3,450 B with three permalinks of 32 lines each rendered to 41,722 B on
# GitHub (rust-lang/rust#165478); this one has the same length and ranges.
PERMALINK = (
    "See https://github.com/o/r/blob/0123456789abcdef0123456789abcdef01234567/"
    "src/compile.rs#L2359-L2390 here.\n"
)
PERMALINKS = planted("", [PERMALINK] * 3, "", 3_450)


@pytest.mark.parametrize("name", PLANTED)
def test_the_estimate_is_above_each_planted_rendering(name):
    source, size = PLANTED[name]
    assert len(source) in (65_536, 16_004, 32_768)
    assert assistant.rendering_estimate(source, MEASURED_IN).size > size


def test_the_estimate_is_above_each_recorded_rendering():
    recorded = json.loads((FIXTURES / "renderings.json").read_text("utf-8"))["texts"]
    for text in recorded:
        repository = (
            "/".join(text["address"].split("/")[3:5]) or "Dennis-Otto/issue-assistant"
        )
        estimate = assistant.rendering_estimate(text["source"], repository)
        assert estimate.size > len(text["html"].encode()), text["name"]
    for name, (source, size) in MEASURED.items():
        assert assistant.rendering_estimate(source, MEASURED_IN).size > size, name
    assert assistant.rendering_estimate(PERMALINKS, "o/r").size > 41_722
    control = json.loads(RECORDED["exchanges"][1]["stdout"])["data"]["repository"]["i1"]
    assert assistant.rendering_estimate(control["body"], MEASURED_IN).size > len(
        control["bodyHTML"].encode()
    )


@pytest.mark.parametrize(
    ("source", "cells"),
    [
        # Quotes, alerts and lists hide no table, nor do missing pipes at the margins.
        ("> a | b\n> --- | ---\n> 1 | 2\n> 3 | 4\n", 6),
        ("> [!NOTE]\n> |a|b|c|\n> |-|-|-|\n> |1|\n", 6),
        ("- item\n\n  |a|b|\n  |-|-|\n  |1|\n", 4),
        # The larger reading of a header counts: with its list marker, 3 cells.
        ("1. |a|b|\n   |-|-|\n   |1|\n", 6),
        # The columns are the larger of the header and the delimiter row.
        ("|a|\n|-|-|-|\n|1|\n", 6),
        ("|a|b|c|d|\n|-|-|\n", 4),
        # An escaped pipe separates no cells.
        ("|a\\|b|\n|-|\n|1\\|2|\n", 2),
        # A blank row ends a table, a row in a quote ends at an empty quote.
        ("|a|b|\n|-|-|\n|1|\n\nlater\n", 4),
        ("|a|b|\n|-|-|\n|1|\n```\n|2|\n```\n", 4),
        ("> |a|b|\n> |-|-|\n> |1|\n>\n> later\n", 4),
        # No table: no header, a blank header, no pipe, a cell that isn't of `-`, a fence.
        ("|-|-|\n", 0),
        ("\n|-|-|\n", 0),
        ("a\n---\n", 0),
        ("|a|b|\n|-|x|\n", 0),
        ("|a|b|\n|\n", 0),
        ("```\n|a|b|\n|-|-|\n```\n", 0),
        # A delimiter row whose list marker is all it starts with.
        ("a | b\n- | -\n", 2),
    ],
)
def test_the_estimate_counts_the_cells_of_each_table(source, cells):
    assert assistant.rendering_estimate(source, REPOSITORY).cells == cells


def test_aligned_cells_and_tables_weigh_more():
    plain = assistant.rendering_estimate("|a|b|\n|-|-|\n", REPOSITORY)
    aligned = assistant.rendering_estimate("|a|b|\n|:-|-:|\n", REPOSITORY)
    assert plain.size == 8 * 12 + assistant.TABLE_BYTES + 2 * assistant.CELL_BYTES
    assert (
        aligned.size
        == 8 * 14
        + assistant.TABLE_BYTES
        + 2 * assistant.ALIGNED_CELL_BYTES
        + 2 * assistant.COLON_BYTES
    )


@pytest.mark.parametrize(
    ("source", "weight"),
    [
        ("[^1]", assistant.FOOTNOTE_BYTES),
        ("[!", assistant.ALERT_BYTES),
        ("#6", assistant.REFERENCE_BYTES + 3 * len(REPOSITORY)),
        ("GH-6", assistant.REFERENCE_BYTES + 3 * len(REPOSITORY)),
        ("deadbeef", assistant.REFERENCE_BYTES + 3 * len(REPOSITORY)),
        ("@a", assistant.MENTION_BYTES),
        ("$", assistant.DOLLAR_BYTES),
        ("[x]", assistant.TASK_BYTES),
        ("www.", assistant.ADDRESS_BYTES),
        ("🎉", assistant.EMOJI_BYTES),
        ("user-attachments/assets/", assistant.PICTURE_BYTES),
        (
            "/blob/main/a.py#L3-L5",
            assistant.PERMALINK_BYTES + 3 * assistant.PERMALINK_LINE_BYTES,
        ),
        (
            "/blob/main/a.py#L5-L3",
            assistant.PERMALINK_BYTES + assistant.PERMALINK_LINE_BYTES,
        ),
        (
            "/blob/main/a.py#L5",
            assistant.PERMALINK_BYTES + assistant.PERMALINK_LINE_BYTES,
        ),
    ],
)
def test_each_mark_weighs_what_it_renders_to(source, weight):
    size = len(source.encode()) * assistant.TEXT_BYTE
    assert assistant.rendering_estimate(source, REPOSITORY).size == size + weight


def test_nothing_in_a_fence_is_a_mark():
    for fence, weight in (
        ("```", assistant.FENCED_BYTE),
        ("~~~~ js", assistant.HIGHLIGHTED_BYTE),
        ("> ```py", 40),
    ):
        source = f"{fence}\n#1 [^1]\n{re.match('[`~]+', fence.lstrip('> '))[0]}\nafter"
        inside = len("#1 [^1]") + 1
        expected = 8 * len(source.encode()) + (weight - 8) * inside
        assert assistant.rendering_estimate(source, REPOSITORY).size == expected, fence
    # A row of backticks with a backtick in its info string opens no fence.
    assert assistant.rendering_estimate("``` a`b\n#1", REPOSITORY).size > 8 * 10 + 400
    # A fence that never closes runs to the end of the text.
    assert (
        assistant.rendering_estimate("```\n#1\n", REPOSITORY).size
        == 8 * 7 + 4 * 3 + 4 * 1
    )


def test_a_later_read_of_a_command_gets_what_the_earlier_left():
    """A command that reads its renderings in two steps, as the context does, keeps
    one budget: the second read gets what the first left, and nothing of what it
    ran out of."""
    limits = assistant.Limits(60.0)
    spent = assistant.Renderings(requests=3, failed=1, points=14, lowest=900)
    assert limits.after(spent, 12.5) == assistant.Limits(47.5, 57, 9, 136, 900)
    assert limits.after(spent, 99.0).seconds == 0.0
    spent.stopped = assistant.OUT_OF_TIME
    assert limits.after(spent, 1.0).seconds == 0.0
    spent.stopped = assistant.OTHER_LIMIT
    assert limits.after(spent, 1.0).requests == 0
    # The second read stops at once, for the reason of the first.
    github = GitHubOfRenderings()
    texts = [issue(github, 1)]
    for stopped, reason in (
        (assistant.OUT_OF_TIME, assistant.OUT_OF_TIME),
        (assistant.OTHER_LIMIT, assistant.OTHER_LIMIT),
    ):
        spent.stopped = stopped
        renderings = read(github, texts, limits.after(spent, 1.0))
        assert renderings.fallbacks == {reason: 1} and not github.requests
    # The lowest remaining of the first read keeps the reserve.
    renderings = read(github, texts, assistant.Limits(60.0, lowest=100))
    assert renderings.fallbacks == {assistant.OTHER_LIMIT: 1}


def test_the_reads_of_a_command_come_together_for_one_notice():
    first = assistant.Renderings(
        html={"a": "x"}, requests=1, points=1, seconds=1.0, lowest=900
    )
    first.fallbacks[assistant.FAILED] = 1
    second = assistant.Renderings(
        html={"b": "y"}, requests=2, failed=1, points=13, seconds=2.0, lowest=800
    )
    second.fallbacks[assistant.FAILED] = 2
    second.stopped = assistant.OUT_OF_TIME
    first.add(second)
    assert first.html == {"a": "x", "b": "y"}
    assert (first.requests, first.failed, first.points, first.seconds) == (
        3,
        1,
        14,
        3.0,
    )
    assert first.fallbacks == {assistant.FAILED: 3}
    assert (first.lowest, first.stopped) == (800, assistant.OUT_OF_TIME)
    # A read that saw no remaining keeps the lowest of the others, and the reason.
    first.add(assistant.Renderings())
    assert (first.lowest, first.stopped) == (800, assistant.OUT_OF_TIME)
    empty = assistant.Renderings()
    empty.add(assistant.Renderings(lowest=700))
    assert empty.lowest == 700


# The decisions of the renderings at their edges (#636)

RENDERINGS = assistant.renderings


def test_the_bare_rows_of_a_row_lose_the_blanks_at_their_end_alone():
    assert RENDERINGS.bare_rows("> a | b  ") == ("a | b", "a | b")
    assert RENDERINGS.bare_rows("> - a | b \t") == ("- a | b", "a | b")


@pytest.mark.parametrize(
    ("row", "cells"),
    [
        ("a|b", 2),
        ("|a|b|", 2),
        ("a|", 1),
        ("|", 1),
        ("||", 1),
        ("a\\|", 1),
        ("a\\||", 1),
    ],
)
def test_the_cells_of_a_row_without_its_outer_pipes(row, cells):
    """A `|` at either end of a row separates no cells, and a row of one `|` is one
    cell; an escaped `|` at the end is text."""
    assert RENDERINGS.cells_of(row) == cells


@pytest.mark.parametrize(
    ("source", "cells"),
    [
        # A delimiter row counts only right below the row of its header.
        ("|a|b|\n```\nx\n```\n|-|-|\n", 0),
        # A delimiter row after the marker of an ordered list, read without it.
        ("|a|\n1. |-|\n", 1),
        # A header that is a list marker alone without its quote markers.
        ("- \n|-|-|\n", 2),
        # A delimiter row that is none, then a table further down.
        ("|a|b|\n|-|x|\n|c|\n|-|\n", 1),
        # A table at the very end of the text, without a line break after it.
        ("|a|b|\n|-|-|", 2),
    ],
)
def test_the_estimate_finds_each_table_where_it_can_start(source, cells):
    assert assistant.rendering_estimate(source, REPOSITORY).cells == cells


def test_the_aligned_cells_of_every_table_weigh_more():
    """Each table whose delimiter row aligns a column weighs ALIGNED_CELL_BYTES for
    each of its cells, the second as the first."""
    source = "|a|\n|:-|\n\n|b|\n|:-|\n"
    assert assistant.rendering_estimate(source, REPOSITORY).size == (
        8 * len(source)
        + 2 * assistant.TABLE_BYTES
        + 2 * assistant.ALIGNED_CELL_BYTES
        + 2 * assistant.COLON_BYTES
    )


# A log as a reporter pastes it, of 100 bytes a row, and the largest text of an issue.
LOG_ROW = (
    f"{'2026-12-01 10:00:00.123 ERROR (MainThread) [demo.sensor] KeyError: value':99}\n"
)
LARGEST = 65_536


@pytest.mark.parametrize("language", ["text", "log", "python", "js"])
def test_a_log_of_any_length_in_a_fence_with_a_language_is_asked_for(language):
    """GitHub renders 65 kB of a log to 65 kB in `text` and `log`, and to 281 and 366 kB
    in `python` and `js`: the cap takes its bytes as ordinary code, while a request
    still counts each as dense code."""
    head, tail = f"It crashes:\n\n```{language}\n", "```\n"
    body = head + LOG_ROW * ((LARGEST - len(head + tail)) // len(LOG_ROW)) + tail
    estimate = assistant.rendering_estimate(body, REPOSITORY)
    assert estimate.size > 2 * assistant.CAP and estimate.likely <= assistant.CAP
    github = GitHubOfRenderings()
    text = task(issue(github, 12, body))
    renderings = read(github, [text])
    assert renderings.of(text) == html_of(body) and not renderings.fallbacks


def test_dense_code_that_arrives_above_the_cap_is_not_taken():
    github = GitHubOfRenderings()
    body = "```js\n" + "v=1+1+1;\n" * 7000 + "```\n"
    github.html[body] = "<p>" + "x" * assistant.CAP + "</p>"
    renderings = read(github, [issue(github, 12, body)])
    assert renderings.fallbacks == {assistant.ARRIVED_TOO_LARGE: 1}


def test_only_the_code_of_a_fence_with_a_language_is_likely_smaller():
    """A byte of highlighted code weighs ORDINARY_BYTE for the cap, one of any other
    text what it weighs for the requests."""
    code = "a = 1\n" * 3
    for source, highlighted in (
        (f"```py\n{code}```\nafter", len(code)),
        (f"```\n{code}```\nafter", 0),
        (f"{code}#1 [^1]", 0),
        (f"~~~js\n{code}~~~\n\n```py\n{code}```", 2 * len(code)),
    ):
        estimate = assistant.rendering_estimate(source, REPOSITORY)
        assert estimate.highlighted == highlighted, source
        assert estimate.size - estimate.likely == highlighted * (
            assistant.HIGHLIGHTED_BYTE - assistant.ORDINARY_BYTE
        )


def test_the_likely_size_is_above_each_rendering_of_ordinary_code():
    """The planted code of #521 that is as dense as people write it renders below its
    likely size, and the cap still takes a text of any length of it."""
    source, size = PLANTED["js, ordinary"]
    estimate = assistant.rendering_estimate(source, MEASURED_IN)
    assert size < estimate.likely <= assistant.CAP


def test_a_shortcode_weighs_an_emoji_besides_its_colons():
    size = 8 * len(":tada:")
    assert assistant.rendering_estimate(":tada:", REPOSITORY).size == (
        size + assistant.EMOJI_BYTES + 2 * assistant.COLON_BYTES
    )


def test_a_comment_without_an_id_has_none():
    assert assistant.comment_id({}) == ""
    assert assistant.comment_id({"id": 7}) == "7"


def estimated(number, size, cells=0):
    text = assistant.Text(REPOSITORY, assistant.ISSUE, number, f"Issue {number}.")
    return text, RENDERINGS.Estimate(size, cells)


def numbers(requests):
    return [[text.number for text in request] for request in requests]


def test_a_request_takes_texts_up_to_its_budget_exactly():
    """A request holds texts up to REQUEST_BYTES and REQUEST_CELLS, both included;
    the next request counts from nothing."""
    whole, half = assistant.REQUEST_BYTES, assistant.REQUEST_BYTES // 2
    assert numbers(RENDERINGS.packed([estimated(1, half), estimated(2, half)])) == [
        [1, 2]
    ]
    asked = [estimated(1, whole), estimated(2, half), estimated(3, half)]
    assert numbers(RENDERINGS.packed(asked)) == [[1], [2, 3]]
    whole, half = assistant.REQUEST_CELLS, assistant.REQUEST_CELLS // 2
    asked = [estimated(1, 0, half), estimated(2, 0, half)]
    assert numbers(RENDERINGS.packed(asked)) == [[1, 2]]
    asked = [estimated(1, 0, whole), estimated(2, 0, half), estimated(3, 0, half)]
    assert numbers(RENDERINGS.packed(asked)) == [[1], [2, 3]]


def test_a_later_read_gets_no_failure_or_point_below_none():
    limits = assistant.Limits(60.0, failures=10, points=150)
    spent = assistant.Renderings(failed=12, points=200)
    left = limits.after(spent, 1.0)
    assert (left.failures, left.points) == (0, 0)


def test_the_reads_of_a_command_add_up_their_failures_and_keep_the_lowest():
    first = assistant.Renderings(failed=1, lowest=700)
    first.add(assistant.Renderings(failed=2, lowest=800))
    assert (first.failed, first.lowest) == (3, 700)


def test_a_rendering_of_the_cap_exactly_is_kept():
    text = assistant.Text(REPOSITORY, assistant.ISSUE, 1, "Issue 1.")
    taken = RENDERINGS.Taken()
    taken.keep(text, "Issue 1.", "x" * assistant.CAP)
    assert text.key in taken.html and not taken.fallen


def test_a_text_estimated_at_the_cap_exactly_is_asked_for():
    github = GitHubOfRenderings()
    body = "a" * (assistant.CAP // assistant.TEXT_BYTE)
    assert assistant.rendering_estimate(body, REPOSITORY).size == assistant.CAP
    text = issue(github, 1, body)
    assert read(github, [text]).of(text) == html_of(body)


@pytest.mark.parametrize(
    ("error", "limited"),
    [
        # The primary rate limit, by its words alone or by its type alone.
        (
            assistant.GitHubError("gh graphql: API rate limit exceeded", status=403),
            True,
        ),
        (assistant.GitHubError("gh graphql: x", types={"RATE_LIMITED"}), True),
        (assistant.GitHubError("gh graphql: x", types={"rate_limited"}), False),
        (assistant.GitHubError("gh graphql: x", status=502), False),
    ],
)
def test_a_rate_limit_is_read_from_the_words_or_the_type_of_the_error(error, limited):
    assert RENDERINGS.rate_limited(error) is limited


@pytest.mark.parametrize(
    ("error", "found"),
    [
        ({"type": "NOT_FOUND", "path": ["repository", "i1"]}, True),
        ({"type": "FORBIDDEN", "path": ["repository", "i1"]}, True),
        ({"type": "INTERNAL", "path": ["repository", "i1"]}, False),
        ({"type": "NOT_FOUND", "path": ["repository", "i2"]}, False),
        ("NOT_FOUND", False),
    ],
)
def test_a_null_is_refused_only_by_a_null_type_on_its_very_path(error, found):
    assert RENDERINGS.refused({"errors": [error]}, ["repository", "i1"]) is found


def test_a_last_page_of_cursors_ends_at_no_cursor_of_another_shape():
    page = {"pageInfo": {"hasNextPage": False, "endCursor": 5}, "edges": []}
    body = {"data": {"repository": {"issue": {"comments": page}}}}
    assert assistant.page_of(body) == ([], None, False)


def test_a_request_counts_its_seconds_and_a_point_up_to_the_slow_bound():
    """A request that takes SLOW_SECONDS exactly costs one point; the seconds of the
    requests add up."""
    github = GitHubOfRenderings(seconds=assistant.SLOW_SECONDS)
    texts = [issue(github, 1), issue(github, 2, repository=OTHER)]
    renderings = read(github, texts, assistant.Limits(60.0))
    assert renderings.requests == 2
    assert renderings.points == 2
    assert renderings.seconds == 2 * assistant.SLOW_SECONDS


def test_the_lowest_remaining_of_an_earlier_read_stays_the_lowest():
    github = GitHubOfRenderings()
    renderings = read(github, [issue(github, 1)], assistant.Limits(60.0, lowest=900))
    assert renderings.lowest == 900


def test_errors_of_a_rate_limit_in_an_answer_that_gh_passed_stop_the_renderings():
    github = GitHubOfRenderings()
    github.failing = lambda aliases, request: done(
        {"data": None, "errors": [{"type": "RATE_LIMITED", "message": "Limited."}]}
    )
    renderings = read(github, [issue(github, 1), issue(github, 2)])
    assert renderings.fallbacks == {assistant.OTHER_LIMIT: 2}
    assert len(github.requests) == 1


def test_each_window_that_starts_later_gets_its_cursor():
    """Two windows of one request start after a comment that GitHub shows
    collapsed: each gets the cursor of the comment before it, the second too."""
    github = GitHubOfRenderings()
    first = comments(github, 1, ["a", "b"], hidden=frozenset({0}))
    second = comments(github, 2, ["x", "y"], hidden=frozenset({0}))
    renderings = read(github, [*first, *second])
    assert rendered(renderings, [first[1], second[1]]) == [html_of("b"), html_of("y")]
    assert (
        sum(request["query"] == assistant.CURSORS for request in github.requests) == 2
    )


def test_a_request_that_loses_all_its_texts_leaves_the_next_to_go():
    github = GitHubOfRenderings()
    held = comments(github, 12, ["c0", "c1"])
    other = issue(github, 13)
    github.failing = lambda aliases, request: (
        SHAPES["a body cut off"] if is_cursors(request) else None
    )
    renderings = read(github, [held[0], task(held[1]), other])
    assert renderings.of(held[1]) is None
    assert renderings.of(other) == html_of("Issue 13.")


def changed_answer(github, change):
    """A `failing` that changes the repository of each answer to a request of
    renderings, and leaves the reads of cursors alone."""

    def failing(aliases, request):
        if request["query"] == assistant.CURSORS:
            return None
        answer = json.loads(
            github.answered(REPOSITORY, request, {"cost": 1, "remaining": 5000}).stdout
        )
        change(answer)
        return done(answer)

    return failing


def answer_text(github, number, body=None):
    if body is not None:
        github.answers[(REPOSITORY, number)] = body
    return assistant.Text(REPOSITORY, assistant.ANSWER, number, body or "Gone.")


def test_an_answer_that_went_leaves_the_next_answer_to_be_taken():
    github = GitHubOfRenderings()
    texts = [answer_text(github, 1), answer_text(github, 2, "Answer 2.")]
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [None, html_of("Answer 2.")]
    assert renderings.fallbacks == {assistant.CHANGED: 1}


def test_an_answer_whose_discussion_is_null_without_a_reason_fails():
    github = GitHubOfRenderings()
    text = answer_text(github, 1, "Answer 1.")
    github.failing = changed_answer(
        github, lambda answer: answer["data"]["repository"].update(a1=None)
    )
    renderings = read(github, [text])
    assert renderings.fallbacks == {assistant.FAILED: 1}


@pytest.mark.parametrize("entry", [None, "x", {"w0": ["x"]}])
def test_a_window_of_an_issue_of_another_shape_fails_its_request(entry):
    github = GitHubOfRenderings()
    texts = comments(github, 12, ["a"])
    github.failing = changed_answer(
        github, lambda answer: answer["data"]["repository"].update(c12=entry)
    )
    renderings = read(github, texts)
    assert renderings.fallbacks == {assistant.FAILED: 1}


def test_the_comments_of_an_issue_that_went_leave_those_of_the_next_issue():
    github = GitHubOfRenderings()
    texts = [*comments(github, 1, ["a"]), *comments(github, 2, ["b"])]
    github.gone = {1}
    renderings = read(github, texts)
    assert rendered(renderings, texts) == [None, html_of("b")]
    assert renderings.fallbacks == {assistant.NULL_ANSWER: 1}
