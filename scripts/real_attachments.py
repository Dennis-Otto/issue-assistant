"""Whether the attachments of a real issue came from GitHub, or are gone from it.

The job "the attachments of a real issue" of .github/workflows/action-test.yml
downloads a log and the screenshots of an issue of a public repository, as the job
attachments does for every new issue, and fails when no text file or no image came:
a download that fails only leaves its file out of an analysis, so nothing else would
tell that GitHub moved its storage to another host.

The files belong to the reporter of that issue, who may take them out again, and
GitHub may delete them with the account. Then nothing is wrong with the action, and
the check of a change must not fail for it. So this script asks GitHub about each kind
that didn't come, past the code that it checks: a kind that no text of the issue links
any more, or whose every link github.com answers with 404 or 410 without a token, is
gone, which is a notice to choose another issue. A file that github.com still has
fails the check.

    GH_REPO=owner/name python3 -m issue_assistant attachments --issue 909
    GH_REPO=owner/name python3 scripts/real_attachments.py 909
"""

from __future__ import annotations

import http.client
import json
import os
import re
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import issue_assistant as assistant  # noqa: E402

INDEX = Path(assistant.attachments.ATTACHMENTS, assistant.attachments.INDEX)
START = "https://github.com"
# Each kind of file that the check needs: how its links start, and how the names end
# that the action gives the files that came.
KINDS = {
    "text file": (
        re.compile(rf"{START}/user-attachments/files/[^\s\"'<>)\]]+"),
        (".txt",),
    ),
    "image": (
        re.compile(rf"{START}/user-attachments/assets/[0-9A-Fa-f-]+"),
        (".png", ".jpg", ".gif", ".webp"),
    ),
}
GONE = frozenset({404, 410})
# Seconds for the answer of github.com about one file.
TIMEOUT = 20


def texts_of(github: assistant.GitHub, number: int) -> list[str]:
    """The texts of the reporter, whose files alone the action takes: the issue and
    their comments; none of an issue that is gone."""
    try:
        issue = github.issue(number)
        comments = github.comments(number)
    except assistant.GitHubError as error:
        if not error.missing():
            raise
        return []
    reporter = assistant.login(issue.get("user"))
    return [
        str(item.get("body") or "")
        for item in [issue, *comments]
        if assistant.login(item.get("user")) == reporter
    ]


def status_of(url: str) -> int:
    """What github.com answers about an attached file: a redirect to its storage for
    one that it has, which isn't followed; 0 when it doesn't answer."""
    connection = http.client.HTTPSConnection("github.com", timeout=TIMEOUT)
    try:
        connection.request(
            "HEAD", url.removeprefix(START), headers={"User-Agent": "issue-assistant"}
        )
        return connection.getresponse().status
    except (OSError, http.client.HTTPException):
        return 0
    finally:
        connection.close()


def judged(
    entries: Iterable[dict[str, Any]],
    texts: Callable[[], list[str]],
    status: Callable[[str], int] = status_of,
) -> tuple[list[str], int]:
    """The lines of the check about the files of the index, and its exit code: 1 when
    a kind didn't come that GitHub still has. `texts` reads the texts of the issue,
    which only a kind that didn't come needs."""
    entries = list(entries)
    # Each file by its name here, or why it didn't come.
    lines = [
        f"- {entry['status']} {entry.get('file') or entry.get('reason', '')}".rstrip()
        for entry in entries
    ]
    code = 0
    for kind, (link, ends) in KINDS.items():
        if any(entry.get("file", "").endswith(ends) for entry in entries):
            continue
        links = sorted({url for text in texts() for url in link.findall(text)})
        if all(status(url) in GONE for url in links):
            lines.append(
                f"::notice::The issue has no {kind} any more, so none was checked: "
                "choose another issue with a log and a screenshot for this job in "
                ".github/workflows/action-test.yml."
            )
        else:
            lines.append(
                f"::error::No {kind} of the issue came from GitHub, which still has "
                "one; the lines above say why."
            )
            code = 1
    return lines, code


def main(arguments: list[str]) -> int:
    (number,) = arguments
    github = assistant.GitHub(os.environ["GH_REPO"], dry_run=True)
    # Without the issue, the action writes no index.
    entries = json.loads(INDEX.read_text("utf-8")) if INDEX.is_file() else []
    lines, code = judged(entries, lambda: texts_of(github, int(number)))
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
