"""What the assistant reads of the issues of a repository, and of the people, the labels,
the pull requests and the releases around them."""

from __future__ import annotations

from collections.abc import Iterator
from copy import deepcopy
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode

from .client import Client
from .constants import BOT, MOST_OPEN
from .errors import GitHubError, own_issue
from .rest_shapes import as_rest, closed_as_rest
from .values import command, login, moment, stamp

# GitHub's search returns at most 1000 results, 10 pages of 100.
SEARCH_PAGES = 10

# A first analysis also reads the issues that GitHub's search finds for the words of
# the new issue, so that an older duplicate is found beyond the closed issues above.
SEARCHED = 30

EVALUATION_PAGES = 10

# The roles of a repository from the highest down, each with its right in the
# permissions of a collaborator, which a custom role or a team grants as well.
ROLE_RIGHTS = (
    ("admin", "admin"),
    ("maintain", "maintain"),
    ("write", "push"),
    ("triage", "triage"),
    ("read", "pull"),
)


class IssueReads(Client):
    """The reads of the issues and of what belongs to them."""

    def issue(self, number: int) -> dict[str, Any]:
        if fixture := self.from_fixture("issue", number):
            # A copy, as GitHub sends a new one for every request.
            return deepcopy(fixture.issue or {})
        issue: dict[str, Any] = self.rest(f"issues/{number}")
        return own_issue(issue, number, self.repository, self.about)

    def comments(self, number: int) -> list[dict[str, Any]]:
        if fixture := self.from_fixture("issue", number):
            return deepcopy(fixture.comments)
        return self._remembered(f"issues/{number}/comments?per_page=100")

    def events(self, number: int) -> list[dict[str, Any]]:
        if self.from_fixture("issue", number):
            # The issue of a fixture has no history, and GitHub none to ask for.
            return []
        return self._remembered(f"issues/{number}/events?per_page=100")

    def reactions(self, comment_id: int) -> list[dict[str, Any]]:
        reactions: list[dict[str, Any]] = self.rest(
            f"issues/comments/{comment_id}/reactions?per_page=100", pages=True
        )
        return reactions

    def may_push(self, user: str) -> bool:
        """Whether the user may push to the repository, as a maintainer does.

        GitHub's permission is admin or write for the roles admin, maintain and
        write, also through a team or a custom role, and read or none for the rest.
        An account that GitHub doesn't know, such as a deleted one, may not push.
        """
        try:
            found = self.rest(f"collaborators/{quote(user, safe='')}/permission")
        except GitHubError as error:
            if not error.missing():
                raise
            return False
        permission: str = found.get("permission") or "none"
        return permission in {"admin", "write"}

    def role(self, user: str) -> str:
        """The highest role of the user in the repository: admin, maintain, write,
        triage or read, also through a team or a custom role that builds on one,
        and none for an account that GitHub doesn't know, such as the bot of an app.
        """
        try:
            found = self.rest(f"collaborators/{quote(user, safe='')}/permission")
        except GitHubError as error:
            if not error.missing():
                raise
            return "none"
        rights = (found.get("user") or {}).get("permissions") or {}
        for role, right in ROLE_RIGHTS:
            if rights.get(right):
                return role
        # Without the rights, the name of the role, or else GitHub's permission,
        # which names maintain as write and triage as read.
        named = found.get("role_name")
        if named in dict(ROLE_RIGHTS):
            return str(named)
        return str(found.get("permission") or "none")

    def open_issues(self, label: str) -> list[dict[str, Any]]:
        items = self.rest(
            f"issues?state=open&labels={quote(label, safe='')}&per_page=100", pages=True
        )
        return [item for item in items if "pull_request" not in item]

    def every_open_issue(self) -> list[dict[str, Any]]:
        """Every open issue, never a pull request, for the task backlog."""
        items = self.rest("issues?state=open&per_page=100", pages=True)
        return [item for item in items if "pull_request" not in item]

    def closed_issues_labeled(self, label: str) -> list[dict[str, Any]]:
        items = self.rest(
            f"issues?state=closed&labels={quote(label, safe='')}&per_page=100",
            pages=True,
        )
        return [item for item in items if "pull_request" not in item]

    def recent_issues(self, closed: int) -> list[dict[str, Any]]:
        """The MOST_OPEN open issues and the `closed` closed ones that changed last, in
        the form of the REST API, with the pull request that closed each, if one did.

        GraphQL's issues are issues alone, while REST lists pull requests among them,
        and its pages are as many as the repository has issues and pull requests.
        """
        found: list[dict[str, Any]] = []
        for state, most in (("OPEN", MOST_OPEN), ("CLOSED", closed)):
            cursor = None
            taken = 0
            while taken < most:
                data = self.graphql(
                    """
                    query($owner: String!, $name: String!, $states: [IssueState!],
                          $first: Int!, $cursor: String) {
                      repository(owner: $owner, name: $name) {
                        issues(states: $states, first: $first, after: $cursor,
                               orderBy: {field: UPDATED_AT, direction: DESC}) {
                          pageInfo { hasNextPage endCursor }
                          nodes {
                            number title body state stateReason(enableDuplicate: true)
                            createdAt closedAt
                            author { __typename login }
                            labels(first: 20) { nodes { name } }
                            comments { totalCount }
                            closedByPullRequestsReferences(first: 5, includeClosedPrs: true) {
                              nodes { number merged repository { nameWithOwner } }
                            }
                            timelineItems(itemTypes: [CLOSED_EVENT], last: 1) {
                              nodes {
                                ... on ClosedEvent {
                                  closer {
                                    ... on PullRequest {
                                      number repository { nameWithOwner }
                                    }
                                  }
                                }
                              }
                            }
                          }
                        }
                      }
                    }
                    """,
                    {
                        "owner": self.owner,
                        "name": self.name,
                        "states": [state],
                        "first": min(100, most - taken),
                        "cursor": cursor,
                    },
                )
                page = data["repository"]["issues"]
                found += [as_rest(node, self.owns) for node in page["nodes"]]
                taken += len(page["nodes"])
                if not page["pageInfo"]["hasNextPage"]:
                    break
                cursor = page["pageInfo"]["endCursor"]
        return found

    def closed_issues(self) -> Iterator[dict[str, Any]]:
        """The closed issues, the newest first, in the form of the REST API with
        `duplicate_of`: the issue of this repository that each was closed or marked
        as a duplicate of, with its number and when it was opened, or None.

        The pages come one by one as `evaluate` reads on, up to EVALUATION_PAGES.
        """
        cursor = None
        for _ in range(EVALUATION_PAGES):
            data = self.graphql(
                """
                query($owner: String!, $name: String!, $cursor: String) {
                  repository(owner: $owner, name: $name) {
                    issues(first: 100, after: $cursor, states: [CLOSED],
                           orderBy: {field: CREATED_AT, direction: DESC}) {
                      pageInfo { hasNextPage endCursor }
                      nodes {
                        number title body createdAt closedAt
                        stateReason(enableDuplicate: true) authorAssociation
                        author { __typename login }
                        labels(first: 20) { nodes { name } }
                        duplicateOf {
                          number createdAt repository { nameWithOwner }
                        }
                        timelineItems(
                          itemTypes: [MARKED_AS_DUPLICATE_EVENT,
                                      UNMARKED_AS_DUPLICATE_EVENT],
                          last: 1
                        ) {
                          nodes {
                            ... on MarkedAsDuplicateEvent {
                              canonical {
                                ... on Issue {
                                  number createdAt repository { nameWithOwner }
                                }
                              }
                            }
                          }
                        }
                      }
                    }
                  }
                }
                """,
                {"owner": self.owner, "name": self.name, "cursor": cursor},
            )
            page = data["repository"]["issues"]
            yield from (closed_as_rest(node, self.owns) for node in page["nodes"])
            if not page["pageInfo"]["hasNextPage"]:
                return
            cursor = page["pageInfo"]["endCursor"]

    def search_issues(self, terms: list[str]) -> list[dict[str, Any]]:
        """The issues of the repository that GitHub's search finds best for any of
        the words, at most SEARCHED."""
        # The parentheses keep `repo:` on every word, also where AND binds closer
        # than OR, as in GitHub's advanced search.
        found = self.search(f"repo:{self.repository} is:issue ({' OR '.join(terms)})")
        own = f"/repos/{self.repository}".lower()
        return [
            item
            for item in found
            if "pull_request" not in item
            and str(item.get("repository_url", "")).lower().endswith(own)
        ]

    def search(self, query: str) -> list[dict[str, Any]]:
        """The SEARCHED issues and pull requests that GitHub's search finds best for
        the query, in the form of the REST API."""
        found = self._gh(
            [
                "api",
                "search/issues",
                "--method",
                "GET",
                "-f",
                f"q={query}",
                "-F",
                f"per_page={SEARCHED}",
            ]
        )
        items: list[dict[str, Any]] = found["items"]
        return items

    def search_issues_where(self, qualifiers: str) -> Iterator[dict[str, Any]]:
        """The issues of the repository, no pull requests, that GitHub's search
        finds with the qualifiers, such as is:closed, the oldest first.

        The pages come one by one as the caller reads on, up to the 1000 results
        that the search returns at most: issues that the caller skips, such as
        those that someone unlocked, never hide the ones after them.
        """
        query = f"repo:{self.repository} is:issue {qualifiers}"
        for page in range(1, SEARCH_PAGES + 1):
            found = self._gh(
                [
                    "api",
                    "search/issues?"
                    + urlencode({"q": query, "sort": "created", "order": "asc"})
                    + f"&per_page=100&page={page}",
                ]
            )
            items: list[dict[str, Any]] = found["items"]
            yield from items
            if len(items) < 100:
                return

    def issues_since(self, since: datetime) -> list[dict[str, Any]]:
        """The issues opened or changed at or after the moment."""
        items = self.rest(
            f"issues?state=all&since={stamp(since)}&per_page=100", pages=True
        )
        return [item for item in items if "pull_request" not in item]

    def issues_of_the_assistant(self) -> list[dict[str, Any]]:
        """Every issue that the assistant's account opened, also a closed one."""
        items: list[dict[str, Any]] = self.rest(
            f"issues?state=all&creator={quote(BOT, safe='')}&per_page=100", pages=True
        )
        return items

    def comments_since(self, since: datetime) -> list[dict[str, Any]]:
        """The comments on issues and pull requests written or changed at or after
        the moment."""
        comments: list[dict[str, Any]] = self.rest(
            f"issues/comments?since={stamp(since)}&per_page=100", pages=True
        )
        return comments

    def latest_comments(self, pages: int) -> list[dict[str, Any]]:
        """The comments on issues and pull requests written last, the newest first:
        at most `pages` pages of a hundred, so that a busy repository costs no more
        calls than a quiet one."""
        found: list[dict[str, Any]] = []
        for page in range(1, pages + 1):
            items: list[dict[str, Any]] = self.rest(
                f"issues/comments?sort=created&direction=desc&per_page=100&page={page}"
            )
            found += items
            if len(items) < 100:
                break
        return found

    def labels(self) -> list[dict[str, Any]]:
        if self._labels is None:
            self._labels = self.rest("labels?per_page=100", pages=True)
        return self._labels

    def latest_release(self) -> str | None:
        try:
            release = self.rest("releases/latest")
        except GitHubError as error:
            if not error.missing():
                raise
            return None
        tag: str = release["tag_name"]
        return tag

    def releases(self) -> list[dict[str, Any]]:
        """The published final releases, oldest first; no drafts or pre-releases.

        Of the newest hundred: a repository with a beta channel publishes a
        pre-release for each fix, and a late label closes with a release up to
        MERGE_LOOKBACK older than it.
        """
        items = self.rest("releases?per_page=100")
        return sorted(
            (
                item
                for item in items
                if not item.get("draft")
                and not item.get("prerelease")
                and item.get("published_at")
            ),
            key=lambda item: item["published_at"],
        )

    def contains(self, sha: str, tag: str) -> bool:
        """Whether the commit `sha` is part of the release `tag`."""
        try:
            compared = self.rest(f"compare/{sha}...{quote(tag)}?per_page=1")
        except GitHubError as error:
            # A commit or a tag that the repository doesn't have.
            if not error.missing():
                raise
            return False
        return compared["status"] in {"ahead", "identical"}

    def merged_pulls(self, since: datetime) -> tuple[str, list[dict[str, Any]]]:
        """The default branch, and the pull requests merged since `since`.

        Each with its description and the issues that it fixes, with their state:
        the first 100, the most that one page holds, and their `totalCount`, by
        which mark_fixed names the rest. GitHub lists them by their last update,
        which a merge is, so the pages end with one that nobody updated since then;
        a busy repository merges far more than one page in MERGE_LOOKBACK.
        """
        pulls: list[dict[str, Any]] = []
        cursor = None
        while True:
            data = self.graphql(
                """
                query($owner: String!, $name: String!, $cursor: String) {
                  repository(owner: $owner, name: $name) {
                    defaultBranchRef { name }
                    pullRequests(states: MERGED, first: 100, after: $cursor,
                                 orderBy: {field: UPDATED_AT, direction: DESC}) {
                      pageInfo { hasNextPage endCursor }
                      nodes {
                        number mergedAt updatedAt baseRefName body
                        mergeCommit { oid }
                        closingIssuesReferences(first: 100) {
                          totalCount
                          nodes { number state repository { nameWithOwner } }
                        }
                      }
                    }
                  }
                }
                """,
                {"owner": self.owner, "name": self.name, "cursor": cursor},
            )
            repository = data["repository"]
            page = repository["pullRequests"]
            pulls += [
                pull for pull in page["nodes"] if moment(pull["mergedAt"]) >= since
            ]
            if (
                not page["pageInfo"]["hasNextPage"]
                or moment(page["nodes"][-1]["updatedAt"]) < since
            ):
                return repository["defaultBranchRef"]["name"], pulls
            cursor = page["pageInfo"]["endCursor"]

    def fixing_pulls(self, number: int) -> list[dict[str, Any]]:
        """This repository's merged pull requests into the default branch that fix the issue.

        Each with its description, whose words can deny the fix that GitHub lists.
        A pull request of another repository can name the issue too, as
        `Fixes owner/project#12`; its commit isn't here, and no release here ships it.
        The first 100 that name the issue, the most that one page holds; a notice
        says when more do, whose fixes no release waits for.
        """
        data = self.graphql(
            """
            query($owner: String!, $name: String!, $number: Int!) {
              repository(owner: $owner, name: $name) {
                defaultBranchRef { name }
                issue(number: $number) {
                  closedByPullRequestsReferences(first: 100, includeClosedPrs: true) {
                    totalCount
                    nodes {
                      number merged mergedAt baseRefName body mergeCommit { oid }
                      repository { nameWithOwner }
                    }
                  }
                }
              }
            }
            """,
            {"owner": self.owner, "name": self.name, "number": number},
        )
        repository = data["repository"]
        branch = repository["defaultBranchRef"]["name"]
        references = repository["issue"]["closedByPullRequestsReferences"]
        unread = references["totalCount"] - len(references["nodes"])
        if unread > 0:
            command(
                "notice",
                f"#{number}: {references['totalCount']} pull requests name it; the"
                f" release waits only for the fixes of the first"
                f" {len(references['nodes'])}, not for the other {unread}.",
            )
        return [
            pull
            for pull in references["nodes"]
            if self.owns(pull)
            and pull["merged"]
            and pull["baseRefName"] == branch
            and pull["mergeCommit"]
        ]

    def last_edit(self, number: int) -> tuple[str, datetime] | None:
        """Who changed the text of the issue last, and when; None while nobody did.

        GitHub keeps the history of the text alone, so a new title is no edit. The
        issue of a fixture has no history.
        """
        if self.from_fixture("issue", number):
            return None
        data = self.graphql(
            """
            query($owner: String!, $name: String!, $number: Int!) {
              repository(owner: $owner, name: $name) {
                issue(number: $number) { lastEditedAt editor { login } }
              }
            }
            """,
            {"owner": self.owner, "name": self.name, "number": number},
        )
        issue = data["repository"]["issue"]
        if not issue["lastEditedAt"]:
            return None
        return login(issue["editor"]), moment(issue["lastEditedAt"])

    def assignable(self, user: str) -> bool:
        """Whether issues of the repository can be assigned to the person."""
        try:
            self.rest(f"assignees/{quote(user, safe='')}")
        except GitHubError as error:
            if not error.missing():
                raise
            return False
        return True

    def issue_types(self) -> list[str] | None:
        """The names of the issue types that the repository's issues can have; None
        where it has none, as a repository of a person."""
        data = self.graphql(
            """
            query($owner: String!, $name: String!) {
              repository(owner: $owner, name: $name) {
                issueTypes(first: 100) { nodes { name isEnabled } }
              }
            }
            """,
            {"owner": self.owner, "name": self.name},
        )
        found = (data["repository"] or {}).get("issueTypes")
        if found is None:
            return None
        return [node["name"] for node in found["nodes"] if node["isEnabled"]]

    def issue_type_id(self, name: str) -> str | None:
        """The ID of the repository's issue type of that name; None where the
        repository has no such type, or has it turned off."""
        data = self.graphql(
            """
            query($owner: String!, $name: String!, $type: String!) {
              repository(owner: $owner, name: $name) {
                issueType(name: $type) { id isEnabled }
              }
            }
            """,
            {"owner": self.owner, "name": self.name, "type": name},
        )
        found = (data["repository"] or {}).get("issueType")
        return str(found["id"]) if found and found["isEnabled"] else None

    def open_alerts(self, pull_request: int = 0) -> list[dict[str, Any]] | None:
        """The open alerts of code scanning on the default branch, or those of the
        scans of a pull request, by its number; None where it isn't set up."""
        alerts: list[dict[str, Any]]
        try:
            if pull_request:
                alerts = self.rest(
                    f"code-scanning/alerts?state=open&pr={pull_request}&per_page=100",
                    pages=True,
                )
            else:
                alerts = self.rest(
                    "code-scanning/alerts?state=open&per_page=100", pages=True
                )
        except GitHubError as error:
            text = str(error).casefold()
            if "no analysis found" in text or "not enabled" in text:
                return None
            raise
        return list(alerts)
