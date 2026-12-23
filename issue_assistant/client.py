"""The client of GitHub: one call of gh for each request, with its waits, its dry run and
what it remembers. The modules after it have the requests themselves."""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable, Iterable
from copy import deepcopy
from typing import Any

from .errors import GitHubError
from .fixture import Fixture
from .renderings import (
    ARRIVED_TOO_LARGE,
    CAP,
    COMMENT,
    ISSUE,
    NULL_ANSWER,
    Limits,
    RenderingKey,
    Renderings,
    Text,
    comment_id,
    read_renderings,
    size_of,
)
from .values import command

# The version of GitHub's REST API that every call of gh asks for, so that an answer
# doesn't follow whatever version GitHub serves by default. tests/test_rest_contract.py
# checks every request against GitHub's description of this version.
API_VERSION = "2022-11-28"
API_VERSION_HEADER = f"X-GitHub-Api-Version: {API_VERSION}"

# The seconds that one call of gh may take, which has no limit of its own. GitHub ends
# a request after 10 s; 38 pages took 1.2 s each (2026-12-22).
REQUEST_SECONDS = 60
PAGES_SECONDS = 480

# The call of gh that sends a request of renderings, with its GraphQL on stdin.
RENDERING_CALL = ("api", "graphql", "--input", "-")


def run_gh(
    args: Iterable[str], data: object, seconds: float
) -> subprocess.CompletedProcess[str]:
    """One call of gh, with the version of the API, that ends after `seconds`; an
    answer that breaks off within a character is a failed call, not a traceback."""
    return subprocess.run(
        ["gh", *args, "--header", API_VERSION_HEADER],
        input=None if data is None else json.dumps(data),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
        timeout=seconds,
    )


class Client:
    """`gh api` calls for one repository; in a dry run, writes are only reported."""

    def __init__(self, repository: str, *, dry_run: bool = False) -> None:
        self.repository = repository
        self.owner, self.name = repository.split("/")
        self.dry_run = dry_run
        self.writes: list[str] = []
        # The comments a dry run would post, for the job summary.
        self.previews: list[str] = []
        self._labels: list[dict[str, Any]] | None = None
        # The comments and events read in this run, by their path, once remember()
        # turned it on: a sweep reads them for its steps and again for its digest.
        self._memo: dict[str, list[dict[str, Any]]] | None = None
        # The issue or the discussion that a file holds in place of GitHub.
        self.fixture: Fixture | None = None

    def use_fixture(self, fixture: Fixture) -> None:
        """Read the issue of the fixture and its comments, or its discussion, from
        it, not from GitHub, and from now on write nothing, as in a dry run: the
        issue or the discussion exists nowhere."""
        self.fixture = fixture
        self.dry_run = True

    def _gh(self, args: list[str], data: object = None, *, read: bool = True) -> Any:
        """Run gh, and run it again when GitHub failed or refused it for a moment.

        A secondary rate limit runs it again after a minute, up to 3 times. After a
        server error only a read runs again, after 2, 4 and 8 seconds: GitHub may
        have done a write anyway, and the next run completes what is missing. So does
        a read without an answer in its time (REQUEST_SECONDS), once.
        """
        limit = PAGES_SECONDS if "--paginate" in args else REQUEST_SECONDS
        tries = 1
        while True:
            try:
                result = run_gh(args, data, limit)
            except subprocess.TimeoutExpired:
                error = GitHubError(
                    f"gh {args[1]}: no answer within {limit} s", timed_out=True
                )
            else:
                if result.returncode == 0:
                    return json.loads(result.stdout) if result.stdout.strip() else None
                error = GitHubError.of(args, result.stdout, result.stderr)
            wait = error.wait(tries, read)
            if wait is None:
                raise error
            command("notice", f"{error}; trying again in {wait} s")
            time.sleep(wait)
            tries += 1

    def rest(
        self,
        path: str,
        *,
        method: str = "GET",
        data: object = None,
        pages: bool = False,
    ) -> Any:
        args = ["api", f"repos/{self.repository}/{path}"]
        if method != "GET":
            args += ["--method", method]
        if pages:
            args += ["--paginate", "--slurp"]
        if data is not None:
            args += ["--input", "-"]
        response = self._gh(args, data, read=method == "GET")
        if pages:
            return [item for page in response for item in page]
        return response

    def about(self) -> dict[str, Any]:
        """The repository as GitHub describes it, such as its features."""
        found: dict[str, Any] = self._gh(["api", f"repos/{self.repository}"])
        return found

    def default_branch(self) -> str:
        return str(self.about()["default_branch"])

    def public(self) -> bool:
        """Whether the repository is public; not one that the token can't see."""
        try:
            repository = self.about()
        except GitHubError as error:
            if not error.missing():
                raise
            return False
        return bool(repository.get("visibility") == "public")

    def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        response = self._gh(
            ["api", "graphql", "--input", "-"],
            {"query": query, "variables": variables},
            read=not query.lstrip().startswith("mutation"),
        )
        if response.get("errors"):
            raise GitHubError(
                "; ".join(error["message"] for error in response["errors"]),
                types=(
                    error["type"] for error in response["errors"] if "type" in error
                ),
            )
        data: dict[str, Any] = response["data"]
        return data

    def renderings(self, texts: Iterable[Text], limits: Limits) -> Renderings:
        """GitHub's HTML of each text of the first step, read by its number in a
        second step within the limits of the command (#521). No failure of it fails
        the run: a text without a rendering is left out (#585).

        The texts of a fixture exist nowhere on GitHub: they are never asked for, and
        each takes the `body_html` that the fixture records for it. One without it
        is left out and counted, as a text that GitHub answered null for, so that no
        text of a fixture reads its cleaned source on `rendered`."""
        texts = list(texts)
        recorded = self.recorded_renderings()
        found = read_renderings(
            [text for text in texts if text.key not in recorded],
            limits,
            self._render,
            wait=self._pause,
        )
        for text in texts:
            if text.key not in recorded:
                continue
            html = recorded[text.key]
            if html is None:
                found.fall(text.key, NULL_ANSWER)
            elif size_of(html) > CAP:
                found.fall(text.key, ARRIVED_TOO_LARGE)
            else:
                found.html[text.key] = html
        return found

    def recorded_renderings(self) -> dict[RenderingKey, str | None]:
        """The renderings that the fixture records, `body_html` beside each `body`,
        by the keys of its texts; None for a text without one."""
        fixture = self.fixture
        if fixture is None or fixture.issue is None:
            return {}
        number = fixture.number
        found = {(self.repository, ISSUE, number, ""): fixture.issue.get("body_html")}
        for comment in fixture.comments:
            key = (self.repository, COMMENT, number, comment_id(comment))
            found[key] = comment.get("body_html")
        return found

    def _render(
        self, request: dict[str, Any], timeout: float
    ) -> subprocess.CompletedProcess[str]:
        """One request of renderings, once: never through _gh, whose waits and
        errors are those of the sources, and with gh's answer also when it fails."""
        return run_gh(RENDERING_CALL, request, timeout)

    def _pause(self, seconds: float) -> None:
        """A wait of the renderings, never one of the waits of _gh."""
        time.sleep(seconds)

    def remember(self) -> None:
        """Read the comments and the events of an issue once, until a write of this
        run changes the issue: for a sweep, whose digest reads what its steps read."""
        self._memo = {}

    def _remembered(self, path: str) -> list[dict[str, Any]]:
        if self._memo is None:
            found: list[dict[str, Any]] = self.rest(path, pages=True)
            return found
        if path not in self._memo:
            self._memo[path] = self.rest(path, pages=True)
        return deepcopy(self._memo[path])

    def _forget(self, description: str) -> None:
        """Forget what was read of the issues that a write names; of all, when it
        names none, as an edit of a comment."""
        if self._memo is None:
            return
        numbers = re.findall(r"#(\d+)", description)
        if not numbers:
            self._memo.clear()
        for number in numbers:
            for kind in ("comments", "events"):
                self._memo.pop(f"issues/{number}/{kind}?per_page=100", None)

    def _write(self, description: str, action: Callable[[], object]) -> None:
        print(("Would " if self.dry_run else "") + description)
        if not self.dry_run:
            self._forget(description)
            try:
                action()
            except GitHubError:
                # The summary of a failed run says what it wrote, and what failed.
                self.writes.append(f"Failed: {description}")
                raise
        self.writes.append(description)

    def from_fixture(self, kind: str, number: int) -> Fixture | None:
        """The fixture when it holds the issue or the discussion `number`, which
        GitHub then isn't asked for; issues and discussions share their numbers."""
        fixture = self.fixture
        if fixture and fixture.kind == kind and fixture.number == number:
            return fixture
        return None

    def owns(self, node: dict[str, Any]) -> bool:
        """Whether a pull request or an issue of GraphQL belongs to this repository."""
        name: str = node["repository"]["nameWithOwner"]
        return name.lower() == self.repository.lower()
