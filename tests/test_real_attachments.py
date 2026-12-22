"""The check of the attachments of a real issue, which outlives its files.

The Action test downloads a log and the screenshots that somebody attached to an issue
of another repository. scripts/real_attachments.py fails it when GitHub has a file that
didn't come, and only names a kind that is gone.
"""

import http.client
import importlib.util
import json
import runpy
import sys
from pathlib import Path

import pytest

import issue_assistant as assistant
from support import FakeGitHub, make_comment, make_issue, not_found, server_error

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "real_attachments.py"
_spec = importlib.util.spec_from_file_location("real_attachments", SCRIPT)
assert _spec and _spec.loader
real = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(real)

LOG = "https://github.com/user-attachments/files/101/home-assistant.log"
IMAGE = (
    "https://github.com/user-attachments/assets/0f9a7e1c-1111-2222-3333-444455556666"
)
TEXT_CAME = {"url": LOG, "status": "shortened", "file": "1.txt", "end": "1-end.txt"}
IMAGE_CAME = {"url": IMAGE, "status": "read", "file": "image-2.png"}
SENT_ELSEWHERE = {
    "url": "c",
    "status": "not downloaded",
    "reason": "GitHub sent the download on to storage.example, none of its hosts",
}
LINKED = [f"The log: [home-assistant.log]({LOG})", f"![shot]({IMAGE})"]


def lines_of(entries, texts=(), status=lambda url: 302):
    lines, code = real.judged(entries, lambda: list(texts), status)
    return [line for line in lines if line.startswith("::")], code


def missing(kind):
    return (
        [
            f"::error::No {kind} of the issue came from GitHub, which still has one; "
            "the lines above say why."
        ],
        1,
    )


def gone(kind):
    return (
        f"::notice::The issue has no {kind} any more, so none was checked: choose "
        "another issue with a log and a screenshot for this job in "
        ".github/workflows/action-test.yml."
    )


def test_a_file_of_each_kind_is_enough():
    entries = [
        TEXT_CAME,
        SENT_ELSEWHERE,
        IMAGE_CAME,
        {"url": "d", "status": "too many"},
    ]

    def unasked():
        raise AssertionError("Nothing is missing.")

    assert real.judged(entries, unasked) == (
        [
            "- shortened 1.txt",
            "- not downloaded GitHub sent the download on to storage.example, none of "
            "its hosts",
            "- read image-2.png",
            "- too many",
        ],
        0,
    )


@pytest.mark.parametrize("status", [302, 200, 401, 500, 0])
def test_a_file_that_github_may_still_have_fails_the_check(status):
    """Also one about which github.com gives no answer: only one that is surely gone
    passes, so that no outage or block passes for it."""
    assert lines_of([TEXT_CAME], LINKED, lambda url: status) == missing("image")
    assert lines_of([IMAGE_CAME], LINKED, lambda url: status) == missing("text file")


@pytest.mark.parametrize("status", [404, 410])
def test_files_that_are_gone_are_a_notice(status):
    asked = []

    def answer(url):
        asked.append(url)
        return status

    assert lines_of([], LINKED, answer) == ([gone("text file"), gone("image")], 0)
    assert asked == [LOG, IMAGE]
    # As are files that the reporter took out of their texts.
    assert lines_of([TEXT_CAME], ["The log is gone."]) == ([gone("image")], 0)


def test_one_file_that_github_still_has_is_enough_to_fail():
    other = f"{IMAGE[:-1]}7"
    texts = [f"{IMAGE}\n{other}"]
    assert lines_of(
        [TEXT_CAME], texts, lambda url: 302 if url == other else 404
    ) == missing("image")


def test_only_the_reporter_s_texts_count(config):
    """The action takes the files of the reporter alone."""
    github = FakeGitHub(config, make_issue(body=None))
    github.comment_store[12] = [
        make_comment(1, "reporter", LINKED[0], 2),
        make_comment(2, "someone", LINKED[1], 1),
    ]
    assert real.texts_of(github, 12) == ["", LINKED[0]]
    # An issue that is gone holds no file; an outage says nothing about them.
    assert real.texts_of(github, 13) == []
    github.fail("^GET issues/12", server_error())
    with pytest.raises(assistant.GitHubError):
        real.texts_of(github, 12)


class Connection:
    """GitHub's answer to one request, in place of http.client's connection."""

    asked: list[tuple[str, str]] = []
    answer: int | Exception = 302

    def __init__(self, host, timeout):
        assert (host, timeout) == ("github.com", real.TIMEOUT)
        self.status = 0

    def request(self, method, path, headers):
        self.asked.append((method, path))
        if isinstance(self.answer, Exception):
            raise self.answer

    def getresponse(self):
        self.status = self.answer
        return self

    def close(self):
        self.asked.append(("close", ""))


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (302, 302),
        (404, 404),
        (TimeoutError("slow"), 0),
        (http.client.RemoteDisconnected("gone"), 0),
    ],
)
def test_github_is_asked_for_the_file_alone(monkeypatch, answer, status):
    """A redirect to its storage says that github.com has the file; it isn't followed,
    and no token goes with the request."""
    asked = []
    monkeypatch.setattr(Connection, "asked", asked)
    monkeypatch.setattr(Connection, "answer", answer)
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    assert real.status_of(LOG) == status
    assert asked == [
        ("HEAD", "/user-attachments/files/101/home-assistant.log"),
        ("close", ""),
    ]


@pytest.mark.parametrize("written", [True, False])
def test_the_check_reads_what_the_action_wrote(
    monkeypatch, tmp_path, config, capsys, written
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GH_REPO", "owner/project")
    github = FakeGitHub(config)
    github.fail("^GET issues/909", not_found())
    monkeypatch.setattr(assistant, "GitHub", lambda repository, dry_run: github)
    if written:
        real.INDEX.parent.mkdir(parents=True)
        real.INDEX.write_text(json.dumps([TEXT_CAME, IMAGE_CAME]), "utf-8")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "909"])
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert ended.value.code == 0
    out = capsys.readouterr().out
    if written:
        assert out == "- shortened 1.txt\n- read image-2.png\n"
        assert github.calls == []
    else:
        assert out == f"{gone('text file')}\n{gone('image')}\n"
