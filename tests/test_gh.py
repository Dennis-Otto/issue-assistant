"""The calls of gh: the commands, the errors, and what runs again."""

import json
import re
import subprocess
from types import SimpleNamespace

import pytest

import issue_assistant as assistant
from scenes import SERVER
from support import (
    REPOSITORY,
    FakeGitHub,
    fake_gh,
    make_issue,
    rate_limited,
    server_error,
)

# The gh calls: the real subprocess.run starts tests/fake_gh.py in place of gh


class Completed:
    """What gh gives back: its output, its errors and its exit status."""

    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


def gh_answers(monkeypatch, folder, *results):
    """Let gh give the results in turn; the calls, each as the command and the text
    that gh read, and the waits are recorded."""
    waits = []
    calls = fake_gh(
        monkeypatch,
        folder,
        *(
            {"stdout": item.stdout, "stderr": item.stderr, "status": item.returncode}
            for item in results
        ),
    )
    # The waits of github.py alone: on Linux and macOS, subprocess.run with a time limit
    # sleeps as well, for milliseconds, while the program ends.
    monkeypatch.setattr(assistant.github, "time", SimpleNamespace(sleep=waits.append))
    return calls, waits


def test_rest_calls_build_the_gh_command(monkeypatch, tmp_path):
    calls, _ = gh_answers(
        monkeypatch,
        tmp_path,
        Completed(json.dumps([[{"number": 1}], [{"number": 2}]])),
        Completed(""),
    )
    github = assistant.GitHub(REPOSITORY)
    assert github.rest("issues?state=all", pages=True) == [{"number": 1}, {"number": 2}]
    assert (
        github.rest("issues/1/labels", method="POST", data={"labels": ["bug"]}) is None
    )
    assert calls == [
        (
            [
                "gh",
                "api",
                f"repos/{REPOSITORY}/issues?state=all",
                "--paginate",
                "--slurp",
            ],
            None,
        ),
        (
            [
                "gh",
                "api",
                f"repos/{REPOSITORY}/issues/1/labels",
                "--method",
                "POST",
                "--input",
                "-",
            ],
            '{"labels": ["bug"]}',
        ),
    ]


def test_gh_is_read_in_utf_8(monkeypatch, tmp_path):
    # gh writes UTF-8 whatever the code page of the computer, unescaped.
    reply = {"title": "Grüße 👋"}
    gh_answers(monkeypatch, tmp_path, Completed(json.dumps(reply, ensure_ascii=False)))
    assert assistant.GitHub(REPOSITORY).rest("issues/1") == reply


def test_a_write_sends_its_text_as_json(monkeypatch, tmp_path):
    reply = {"id": 7, "body": "Grüße 👋"}
    calls, _ = gh_answers(monkeypatch, tmp_path, Completed(json.dumps(reply)))
    github = assistant.GitHub(REPOSITORY)
    github.comment(12, "Grüße 👋\n```\ncode\n```")
    command, text = calls[0]
    assert command == [
        "gh",
        "api",
        f"repos/{REPOSITORY}/issues/12/comments",
        "--method",
        "POST",
        "--input",
        "-",
    ]
    assert json.loads(text) == {"body": "Grüße 👋\n```\ncode\n```"}
    assert github.writes == ["comment on #12"]


def test_graphql_sends_the_query_and_its_variables(monkeypatch, tmp_path):
    calls, _ = gh_answers(
        monkeypatch, tmp_path, Completed(json.dumps({"data": {"viewer": {}}}))
    )
    query = "query($login: String!) { user(login: $login) { name } }"
    data = assistant.GitHub(REPOSITORY).graphql(query, {"login": "José"})
    assert data == {"viewer": {}}
    assert calls == [
        (
            ["gh", "api", "graphql", "--input", "-"],
            json.dumps({"query": query, "variables": {"login": "José"}}),
        )
    ]


def test_the_default_branch_comes_from_the_repository(monkeypatch, tmp_path):
    calls, _ = gh_answers(
        monkeypatch, tmp_path, Completed(json.dumps({"default_branch": "trunk"}))
    )
    assert assistant.GitHub(REPOSITORY).default_branch() == "trunk"
    assert calls == [(["gh", "api", f"repos/{REPOSITORY}"], None)]


def test_the_search_for_issues_builds_the_gh_command(monkeypatch, tmp_path):
    own = f"https://api.github.com/repos/{REPOSITORY}"
    items = [
        {"number": 3, "repository_url": own},
        {"number": 4, "repository_url": own, "pull_request": {"url": "x"}},
        {"number": 5, "repository_url": "https://api.github.com/repos/a/b"},
        {"number": 6},
    ]
    calls, _ = gh_answers(
        monkeypatch,
        tmp_path,
        Completed(json.dumps({"total_count": 4, "items": items})),
    )
    github = assistant.GitHub(REPOSITORY)
    found = github.search_issues(["live", "card"])
    assert [item["number"] for item in found] == [3]
    assert calls == [
        (
            [
                "gh",
                "api",
                "search/issues",
                "--method",
                "GET",
                "-f",
                f"q=repo:{REPOSITORY} is:issue (live OR card)",
                "-F",
                "per_page=30",
            ],
            None,
        )
    ]


def test_a_related_repository_is_read_only_once_it_is_public(monkeypatch, tmp_path):
    calls, _ = gh_answers(
        monkeypatch,
        tmp_path,
        Completed(json.dumps({"visibility": "public", "private": False})),
        Completed(json.dumps({"visibility": "private", "private": True})),
        Completed(stderr="gh: Not Found (HTTP 404)", returncode=1),
        Completed(stderr="gh: Bad credentials (HTTP 401)", returncode=1),
    )
    github = assistant.GitHub(REPOSITORY)
    server = github.sibling(SERVER)
    assert server is not None and server.repository == SERVER and server.dry_run
    # Asked once in a run.
    assert github.sibling(SERVER) is server
    assert github.sibling("owner/private") is None
    assert github.sibling("owner/gone") is None
    with pytest.raises(assistant.GitHubError, match="HTTP 401"):
        github.sibling("owner/failing")
    names = (SERVER, "owner/private", "owner/gone", "owner/failing")
    assert [call[0] for call in calls] == [
        ["gh", "api", f"repos/{name}"] for name in names
    ]


def test_the_search_with_qualifiers_reads_page_after_page(monkeypatch, tmp_path):
    # A full page of 100, and a last one that has fewer.
    first = [{"number": number} for number in range(100)]
    last = [{"number": number} for number in range(100, 199)]
    calls, _ = gh_answers(
        monkeypatch,
        tmp_path,
        Completed(json.dumps({"total_count": 199, "items": first})),
        Completed(json.dumps({"total_count": 199, "items": last})),
    )
    found = assistant.GitHub(REPOSITORY).search_issues_where("is:closed no:assignee")
    assert [item["number"] for item in found] == list(range(199))
    query = "q=repo%3Aowner%2Fproject+is%3Aissue+is%3Aclosed+no%3Aassignee"
    assert calls == [
        (
            [
                "gh",
                "api",
                f"search/issues?{query}&sort=created&order=asc&per_page=100&page={page}",
            ],
            None,
        )
        for page in (1, 2)
    ]


def test_failed_gh_calls_raise(monkeypatch, tmp_path):
    # A GitHubError that the callers handle, never the CalledProcessError of a
    # check that subprocess.run would make.
    gh_answers(monkeypatch, tmp_path, Completed(stderr="gh: HTTP 404", returncode=1))
    github = assistant.GitHub(REPOSITORY)
    with pytest.raises(assistant.GitHubError, match="HTTP 404"):
        github.issue(1)
    assert github.latest_release() is None
    assert github.discussion_exists(3) is False
    assert github.discussions(100) == []


def test_graphql_errors_raise(monkeypatch, tmp_path):
    calls, _ = gh_answers(
        monkeypatch,
        tmp_path,
        Completed(
            json.dumps({"errors": [{"message": "Bad field", "type": "INVALID"}]})
        ),
        Completed(json.dumps({"data": {"ok": True}})),
        Completed(""),
    )
    github = assistant.GitHub(REPOSITORY)
    with pytest.raises(assistant.GitHubError, match="Bad field") as caught:
        github.graphql("query", {})
    assert caught.value.types == {"INVALID"} and not caught.value.missing()
    assert github.graphql("query", {}) == {"ok": True}
    assert github.rest("issues/1/labels/bug", method="DELETE") is None
    assert calls[-1] == (
        ["gh", "api", f"repos/{REPOSITORY}/issues/1/labels/bug", "--method", "DELETE"],
        None,
    )


NOT_FOUND = Completed(
    json.dumps({"message": "Not Found", "status": "404"}),
    "gh: Not Found (HTTP 404)\n",
    1,
)


NO_DISCUSSION = Completed(
    json.dumps(
        {
            "data": {"repository": {"discussion": None}},
            "errors": [
                {
                    "type": "NOT_FOUND",
                    "message": "Could not resolve to a Discussion with the number of 3.",
                }
            ],
        }
    ),
    "gh: Could not resolve to a Discussion with the number of 3.\n",
    1,
)


RATE_LIMIT = Completed(
    json.dumps({"message": "API rate limit exceeded for installation ID 1."}),
    "gh: API rate limit exceeded for installation ID 1. (HTTP 403)\n",
    1,
)


SECONDARY_RATE_LIMIT = Completed(
    json.dumps({"message": "You have exceeded a secondary rate limit."}),
    "gh: You have exceeded a secondary rate limit. (HTTP 403)\n",
    1,
)


BAD_GATEWAY = Completed("<html>Bad gateway</html>", "gh: HTTP 502\n", 1)


RESET = Completed(
    "", 'gh: Get "https://api.github.com/x": read: connection reset by peer\n', 1
)


# An issue as GitHub gives it, with the repository that it is in.
ISSUE = {"number": 1, "repository_url": f"https://api.github.com/repos/{REPOSITORY}"}
DONE = Completed(json.dumps(ISSUE))


@pytest.mark.parametrize(
    ("result", "status", "types", "missing"),
    [
        (NOT_FOUND, 404, set(), True),
        (
            Completed('[{"message": "Not Found"}]', "gh: Not Found (HTTP 404)", 1),
            404,
            set(),
            True,
        ),
        (Completed("", "gh: Gone (HTTP 410)", 1), 410, set(), True),
        (NO_DISCUSSION, None, {"NOT_FOUND"}, True),
        (RATE_LIMIT, 403, set(), False),
        (BAD_GATEWAY, 502, set(), False),
        (
            Completed('{"errors": ["text", {"message": "?"}]}', "", 1),
            None,
            set(),
            False,
        ),
    ],
)
def test_a_gh_error_knows_github_s_status_and_error_types(
    monkeypatch, tmp_path, result, status, types, missing
):
    gh_answers(monkeypatch, tmp_path, result)
    with pytest.raises(assistant.GitHubError) as caught:
        # A write, which runs once whatever the error.
        assistant.GitHub(REPOSITORY).rest("issues/1", method="PATCH", data={})
    error = caught.value
    assert (error.status, set(error.types), error.missing()) == (status, types, missing)
    assert str(error).startswith(f"gh repos/{REPOSITORY}/issues/1: ")


def refused(code):
    """GitHub's answer to a write whose fields it refused, as gh prints it."""
    body = {
        "message": "Validation Failed",
        "errors": [{"resource": "Label", "code": code, "field": "name"}, "text"],
        "documentation_url": "https://docs.github.com/rest/issues/labels",
        "status": "422",
    }
    return Completed(json.dumps(body), "gh: Validation Failed (HTTP 422)\n", 1)


@pytest.mark.parametrize(
    ("result", "codes", "exists"),
    [
        (refused("already_exists"), {"already_exists"}, True),
        (refused("invalid"), {"invalid"}, False),
        (NOT_FOUND, set(), False),
        # A GraphQL error has a type, and no code of REST.
        (NO_DISCUSSION, set(), False),
    ],
)
def test_a_gh_error_knows_the_codes_of_a_refused_write(
    monkeypatch, tmp_path, result, codes, exists
):
    gh_answers(monkeypatch, tmp_path, result)
    with pytest.raises(assistant.GitHubError) as caught:
        assistant.GitHub(REPOSITORY).rest("labels", method="POST", data={})
    assert (set(caught.value.codes), caught.value.already_exists()) == (codes, exists)


def test_a_read_that_github_failed_runs_again_after_2_4_and_8_seconds(
    monkeypatch, tmp_path, capsys
):
    commands, waits = gh_answers(monkeypatch, tmp_path, BAD_GATEWAY, RESET, DONE)
    assert assistant.GitHub(REPOSITORY).issue(1) == ISSUE
    assert len(commands) == 3 and waits == [2, 4]
    assert (
        "::notice::gh repos/owner/project/issues/1: gh: HTTP 502; trying again in 2 s"
        in (capsys.readouterr().out)
    )
    commands, waits = gh_answers(monkeypatch, tmp_path, *[BAD_GATEWAY] * 4)
    with pytest.raises(assistant.GitHubError, match="HTTP 502"):
        assistant.GitHub(REPOSITORY).graphql("query { viewer { login } }", {})
    assert len(commands) == 4 and waits == [2, 4, 8]


def test_the_error_of_gh_reads_its_command_its_pages_and_its_kind():
    """The message names the command, also without one; the errors of a paginated
    answer come from each of its pages; a server error and an abuse detection
    run again, a primary rate limit of the hour doesn't."""
    error = assistant.GitHubError.of(["gh"], "", "gh: failed\n")
    assert str(error) == "gh : gh: failed"
    pages = json.dumps([{"errors": [{"type": "NOT_FOUND"}]}])
    assert assistant.GitHubError.of(["api", "graphql"], pages, "").missing()
    assert assistant.GitHubError("gh api: x", status=500).transient()
    abuse = assistant.GitHubError(
        "gh api: You have triggered an abuse detection mechanism", status=403
    )
    assert abuse.rate_limited()
    hourly = assistant.GitHubError("gh api: API rate limit exceeded", status=429)
    assert not hourly.rate_limited()
    assert assistant.GitHubError("gh api: slow down", status=429).rate_limited()


@pytest.mark.parametrize(
    ("message", "again"),
    [
        # The words of gh, from Go's net/http, when the connection broke off.
        ('Get "https://api.github.com/x": read: connection reset by peer', True),
        ('Get "https://api.github.com/x": EOF', True),
        ('Post "https://api.github.com/graphql": unexpected EOF', True),
        ("dial tcp 140.82.121.6:443: connect: connection refused", True),
        ("dial tcp 140.82.121.6:443: connect: connection timed out", True),
        ("dial tcp: lookup api.github.com: no such host", True),
        ("dial tcp: lookup api.github.com on 127.0.0.53:53: server misbehaving", True),
        ("lookup api.github.com: i/o timeout", True),
        ("net/http: TLS handshake timeout", True),
        ("net/http: timeout awaiting response headers", True),
        (
            'Get "https://api.github.com/x": context deadline exceeded'
            " (Client.Timeout exceeded while awaiting headers)",
            True,
        ),
        ("http2: server sent GOAWAY and closed the connection", True),
        # The words of GraphQL for a query that GitHub gave up on, with status 200.
        (
            "Something went wrong while executing your query. This may be the result of "
            "a timeout, or it could be a GitHub bug. Please include `0400:1A` when "
            "reporting this issue.",
            True,
        ),
        ("We couldn't respond to your request in time. Sorry about that.", True),
        # No moment of GitHub: the same read would fail again.
        ("To get started with GitHub CLI, please run:  gh auth login", False),
        ("no EOFs here, as a word of its own", False),
    ],
)
def test_a_read_runs_again_after_each_kind_of_broken_connection(
    monkeypatch, tmp_path, message, again
):
    error = assistant.GitHubError.of(["api", "x"], "", f"gh: {message}\n")
    assert (error.status, error.transient()) == (None, again)
    # Whether a write happened is open, so it never runs again.
    assert error.wait(1, False) is None
    broken = Completed("", f"gh: {message}\n", 1)
    commands, waits = gh_answers(monkeypatch, tmp_path, broken, DONE)
    if again:
        assert assistant.GitHub(REPOSITORY).issue(1) == ISSUE
        assert len(commands) == 2 and waits == [2]
    else:
        with pytest.raises(assistant.GitHubError, match=re.escape(message)):
            assistant.GitHub(REPOSITORY).issue(1)
        assert len(commands) == 1 and waits == []


def test_a_call_that_stalls_ends_and_a_read_runs_once_more(monkeypatch, capsys):
    """gh has no time limit of its own: a connection that stalls would hold the job up
    to its timeout. A paginated read gets the time of its many pages."""
    limits, answers = [], []

    def run(command, timeout, **options):
        limits.append(timeout)
        answer = answers.pop(0)
        if answer is None:
            raise subprocess.TimeoutExpired(command, timeout)
        return Completed(json.dumps(answer))

    waits = []
    monkeypatch.setattr(assistant.subprocess, "run", run)
    monkeypatch.setattr(assistant.time, "sleep", waits.append)
    github = assistant.GitHub(REPOSITORY)
    one, pages = assistant.REQUEST_SECONDS, assistant.PAGES_SECONDS
    answers[:] = [None, ISSUE]
    assert github.issue(1) == ISSUE
    assert limits == [one, one] and waits == [2]
    assert capsys.readouterr().out == (
        f"::notice::gh repos/{REPOSITORY}/issues/1: no answer within {one} s; trying "
        "again in 2 s\n"
    )
    answers[:] = [[[{"id": 1}], [{"id": 2}]]]
    assert github.comments(1) == [{"id": 1}, {"id": 2}]
    assert limits[2:] == [pages] and pages > one
    # Only once more, and never a write, which GitHub may have done.
    for call, tries in (
        (lambda: github.issue(1), 2),
        (lambda: github.react(1, "x"), 1),
    ):
        limits.clear()
        answers[:] = [None] * tries
        with pytest.raises(assistant.GitHubError, match="no answer within") as stopped:
            call()
        assert len(limits) == tries and not stopped.value.missing()


def test_a_write_runs_again_only_when_github_refused_it(monkeypatch, tmp_path):
    github = assistant.GitHub(REPOSITORY)
    # After a server error, GitHub may have posted the comment all the same.
    for write in (
        lambda: github.comment(12, "Hello"),
        lambda: github.graphql("mutation { addLabelsToLabelable }", {}),
    ):
        commands, waits = gh_answers(monkeypatch, tmp_path, BAD_GATEWAY)
        with pytest.raises(assistant.GitHubError, match="HTTP 502"):
            write()
        assert len(commands) == 1 and waits == []
    # A secondary rate limit refused it, so it runs again after a minute.
    too_many = Completed("", "gh: Too Many Requests (HTTP 429)", 1)
    commands, waits = gh_answers(
        monkeypatch, tmp_path, SECONDARY_RATE_LIMIT, too_many, DONE
    )
    github.comment(12, "Hello")
    assert len(commands) == 3 and waits == [60, 60]
    commands, waits = gh_answers(monkeypatch, tmp_path, *[SECONDARY_RATE_LIMIT] * 4)
    with pytest.raises(assistant.GitHubError, match="secondary rate limit"):
        github.comment(12, "Hello")
    assert len(commands) == 4 and waits == [60, 60, 60]


@pytest.mark.parametrize("result", [RATE_LIMIT, NOT_FOUND, NO_DISCUSSION])
def test_a_rate_limit_of_the_hour_or_a_missing_thing_runs_once(
    monkeypatch, tmp_path, result
):
    commands, waits = gh_answers(monkeypatch, tmp_path, result)
    with pytest.raises(assistant.GitHubError):
        assistant.GitHub(REPOSITORY).graphql("query { viewer { login } }", {})
    assert len(commands) == 1 and waits == []


@pytest.mark.parametrize(
    ("pattern", "read"),
    [
        ("^GET issues/7$", lambda github: assistant.other_issue(github, 7, 12)),
        ("discussion\\(number", lambda github: github.discussion_exists(3)),
        ("^GET releases/latest", lambda github: github.latest_release()),
        ("^GET compare/", lambda github: github.contains("a" * 40, "v1.9.0")),
        ("discussions\\(", lambda github: github.discussions(100)),
    ],
)
@pytest.mark.parametrize("error", [rate_limited(), server_error()])
def test_a_rate_limit_or_a_server_error_never_reads_as_missing(
    config, pattern, read, error
):
    github = FakeGitHub(config, make_issue(7), make_issue())
    github.fail(pattern, error)
    with pytest.raises(assistant.GitHubError) as caught:
        read(github)
    assert caught.value is error


def test_only_a_missing_thing_reads_as_missing(config):
    github = FakeGitHub(config, make_issue())
    github.release = None
    github.discussion_store = None
    assert assistant.other_issue(github, 7, 12) is None
    assert github.discussion_exists(3) is False
    assert github.discussions(100) == []
    assert github.latest_release() is None
    assert github.contains("a" * 40, "v9.9.9") is False


def test_labels_fall_back_to_plain_labels_without_rationale(config):
    github = FakeGitHub(config, make_issue())
    github.graphql_error = "Field 'labels' doesn't exist"
    github.add_explained_labels(github.issue(12), ["area: cards"], "Because.")
    assert "area: cards" in github.labels_of(12)
    assert ("POST", "issues/12/labels", {"labels": ["area: cards"]}) in github.calls
    github.add_explained_labels(github.issue(12), [], "Nothing.")


def test_closing_falls_back_to_rest(config):
    github = FakeGitHub(config, make_issue(7), make_issue())
    github.graphql_error = "Field 'rationale' doesn't exist"
    github.close(github.issue(12), "DUPLICATE", "Same.", duplicate_of=github.issue(7))
    assert (github.store[12]["state"], github.store[12]["state_reason"]) == (
        "closed",
        "duplicate",
    )


def test_a_failed_suggestion_is_only_noted(config, capsys):
    github = FakeGitHub(config, make_issue(7), make_issue())
    github.graphql_error = "Suggestions are not available"
    github.suggest_duplicate(github.issue(12), github.issue(7), "Similar.")
    assert "No duplicate suggestion on #12" in capsys.readouterr().out


def test_removing_a_missing_label_is_fine_but_other_errors_are_not(config):
    github = FakeGitHub(config, make_issue())
    github.remove_label(12, "stale")
    with pytest.raises(assistant.GitHubError):
        github.remove_label(99, "stale")


def test_the_label_list_is_read_once(config):
    github = FakeGitHub(config)
    github.labels()
    github.labels()
    assert sum(call[1].startswith("labels") for call in github.calls) == 1
