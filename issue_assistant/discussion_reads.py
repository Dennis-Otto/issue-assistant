"""What the assistant reads of the discussions of a repository, over GraphQL."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any

from .client import Client
from .errors import GitHubError
from .rest_shapes import discussion_as_rest, post_as_rest
from .values import moment


class DiscussionReads(Client):
    """The reads of the discussions."""

    def discussions(self, most: int) -> list[dict[str, Any]]:
        """The `most` discussions that changed last, with the moments when each
        and its answer were written, for `evaluate`."""
        nodes: list[dict[str, Any]] = []
        cursor = None
        while len(nodes) < most:
            try:
                data = self.graphql(
                    """
                    query($owner: String!, $name: String!, $first: Int!,
                          $cursor: String) {
                      repository(owner: $owner, name: $name) {
                        discussions(first: $first, after: $cursor,
                                    orderBy: {field: UPDATED_AT, direction: DESC}) {
                          pageInfo { hasNextPage endCursor }
                          nodes {
                            number title closed isAnswered body createdAt
                            category { name }
                            answer { body createdAt isMinimized }
                          }
                        }
                      }
                    }
                    """,
                    {
                        "owner": self.owner,
                        "name": self.name,
                        "first": min(100, most - len(nodes)),
                        "cursor": cursor,
                    },
                )
            except GitHubError as error:
                # A repository without discussions has none; GitHub says so only
                # when the repository itself is gone.
                if not error.missing():
                    raise
                return []
            page = data["repository"]["discussions"]
            nodes += page["nodes"]
            if not page["pageInfo"]["hasNextPage"]:
                break
            cursor = page["pageInfo"]["endCursor"]
        return nodes

    def discussion_exists(self, number: int) -> bool:
        if self.from_fixture("discussion", number):
            return True
        try:
            data = self.graphql(
                """
                query($owner: String!, $name: String!, $number: Int!) {
                  repository(owner: $owner, name: $name) {
                    discussion(number: $number) { number }
                  }
                }
                """,
                {"owner": self.owner, "name": self.name, "number": number},
            )
        except GitHubError as error:
            if not error.missing():
                raise
            return False
        return bool(data["repository"]["discussion"])

    def discussion(self, number: int) -> dict[str, Any] | None:
        """The discussion with its comments and their replies, in the form of the
        REST API, as the assistant reads issues; None when there is none.

        The first 50 comments, each with its first 20 replies, and the number of
        all: the first answer comes within minutes of the question, among the
        first comments. The discussion of a fixture comes from its file, a copy, as
        GitHub sends a new one for every request.
        """
        if fixture := self.from_fixture("discussion", number):
            return discussion_as_rest(deepcopy(fixture.discussion or {}))
        try:
            data = self.graphql(
                """
                query($owner: String!, $name: String!, $number: Int!) {
                  repository(owner: $owner, name: $name) {
                    discussion(number: $number) {
                      id number title body createdAt closed locked isAnswered
                      authorAssociation
                      author { __typename login }
                      category { name isAnswerable }
                      comments(first: 50) {
                        totalCount
                        nodes {
                          body createdAt authorAssociation
                          isMinimized minimizedReason
                          author { __typename login }
                          replies(first: 20) {
                            nodes {
                              body createdAt authorAssociation
                              isMinimized minimizedReason
                              author { __typename login }
                            }
                          }
                        }
                      }
                    }
                  }
                }
                """,
                {"owner": self.owner, "name": self.name, "number": number},
            )
        except GitHubError as error:
            if not error.missing():
                raise
            return None
        node = data["repository"]["discussion"]
        return discussion_as_rest(node) if node else None

    def discussions_since(self, since: datetime) -> list[dict[str, Any]]:
        """The discussions opened at or after the moment, the newest first, with
        their author, its role and their category, in the form of the REST API."""
        found: list[dict[str, Any]] = []
        cursor = None
        while True:
            try:
                data = self.graphql(
                    """
                    query($owner: String!, $name: String!, $first: Int!,
                          $cursor: String) {
                      repository(owner: $owner, name: $name) {
                        discussions(first: $first, after: $cursor,
                                    orderBy: {field: CREATED_AT, direction: DESC}) {
                          pageInfo { hasNextPage endCursor }
                          nodes {
                            number createdAt authorAssociation
                            author { __typename login }
                            category { name }
                          }
                        }
                      }
                    }
                    """,
                    {
                        "owner": self.owner,
                        "name": self.name,
                        "first": 100,
                        "cursor": cursor,
                    },
                )
            except GitHubError as error:
                # A repository without discussions has none, as in discussions().
                if not error.missing():
                    raise
                return found
            page = data["repository"]["discussions"]
            for node in page["nodes"]:
                if moment(node["createdAt"]) < since:
                    return found
                found.append(
                    {
                        "number": node["number"],
                        "category": {"name": node["category"]["name"]},
                        **post_as_rest(node),
                    }
                )
            if not page["pageInfo"]["hasNextPage"]:
                return found
            cursor = page["pageInfo"]["endCursor"]

    def open_questions(self) -> list[dict[str, Any]]:
        """The open discussions, the last changed first, in the form of the REST
        API: who wrote each, in which role and when, its category, whether it has a
        marked answer, and the same of its last ten comments and of the last ten
        replies of each, and of its first comment, without their text, for the digest.

        What was written last says whom a question waits on, and a reply comes
        late in a thread; the ten last of each are plenty for the last word. The
        first comment, mostly the first answer, keeps the asker's replies to it.
        """
        found: list[dict[str, Any]] = []
        cursor = None
        while True:
            try:
                data = self.graphql(
                    """
                    query($owner: String!, $name: String!, $first: Int!,
                          $cursor: String) {
                      repository(owner: $owner, name: $name) {
                        discussions(first: $first, after: $cursor, states: [OPEN],
                                    orderBy: {field: UPDATED_AT, direction: DESC}) {
                          pageInfo { hasNextPage endCursor }
                          nodes {
                            number createdAt isAnswered authorAssociation
                            author { __typename login }
                            category { name }
                            comments(last: 10) { nodes { ...lastWords } }
                            opening: comments(first: 1) { nodes { ...lastWords } }
                          }
                        }
                      }
                    }
                    fragment lastWords on DiscussionComment {
                      createdAt authorAssociation author { __typename login }
                      replies(last: 10) {
                        nodes { createdAt authorAssociation author { __typename login } }
                      }
                    }
                    """,
                    {
                        "owner": self.owner,
                        "name": self.name,
                        "first": 100,
                        "cursor": cursor,
                    },
                )
            except GitHubError as error:
                # A repository without discussions has none, as in discussions().
                if not error.missing():
                    raise
                return found
            page = data["repository"]["discussions"]
            found += [
                {
                    "number": node["number"],
                    "category": {"name": node["category"]["name"]},
                    "answered": bool(node["isAnswered"]),
                    **post_as_rest(node),
                    "comments": [
                        {
                            **post_as_rest(comment),
                            "replies": [
                                post_as_rest(reply)
                                for reply in comment["replies"]["nodes"]
                            ],
                        }
                        for comment in [
                            *node["comments"]["nodes"],
                            *node["opening"]["nodes"],
                        ]
                    ],
                }
                for node in page["nodes"]
            ]
            if not page["pageInfo"]["hasNextPage"]:
                return found
            cursor = page["pageInfo"]["endCursor"]

    def questions_since(self, since: datetime) -> list[dict[str, Any]]:
        """The discussions opened at or after the moment, the newest first, each
        with its first ten comments in the form of the REST API: who wrote them,
        their text, whether the asker marked one as the answer and their 👍 and 👎,
        for the quality. The assistant's first answer comes within minutes of the
        question, among the first comments."""
        found: list[dict[str, Any]] = []
        cursor = None
        while True:
            try:
                data = self.graphql(
                    """
                    query($owner: String!, $name: String!, $first: Int!,
                          $cursor: String) {
                      repository(owner: $owner, name: $name) {
                        discussions(first: $first, after: $cursor,
                                    orderBy: {field: CREATED_AT, direction: DESC}) {
                          pageInfo { hasNextPage endCursor }
                          nodes {
                            number createdAt
                            comments(first: 10) {
                              nodes {
                                body createdAt authorAssociation isAnswer
                                author { __typename login }
                                up: reactions(content: THUMBS_UP) { totalCount }
                                down: reactions(content: THUMBS_DOWN) { totalCount }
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
                        "first": 100,
                        "cursor": cursor,
                    },
                )
            except GitHubError as error:
                # A repository without discussions has none, as in discussions().
                if not error.missing():
                    raise
                return found
            page = data["repository"]["discussions"]
            for node in page["nodes"]:
                if moment(node["createdAt"]) < since:
                    return found
                found.append(
                    {
                        "number": node["number"],
                        "created_at": node["createdAt"],
                        "comments": [
                            {
                                **post_as_rest(comment),
                                "is_answer": bool(comment["isAnswer"]),
                                "reactions": {
                                    "+1": comment["up"]["totalCount"],
                                    "-1": comment["down"]["totalCount"],
                                },
                            }
                            for comment in node["comments"]["nodes"]
                        ],
                    }
                )
            if not page["pageInfo"]["hasNextPage"]:
                return found
            cursor = page["pageInfo"]["endCursor"]
