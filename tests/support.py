"""Builders for issues, comments and answers, a fake of the GitHub API, a fake gh,
the golden files of what the assistant writes and the timing of a reading.

The fake answers the REST and GraphQL calls of the script, so the real request code
runs; only `gh` itself is replaced. tests/README.md explains all three.
"""

import ast
import dataclasses
import difflib
import functools
import gc
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from markdown_it import MarkdownIt

import issue_assistant as assistant
from oracle import problems

_spec = importlib.util.spec_from_file_location(
    "github_schemas",
    Path(__file__).resolve().parent.parent / "scripts/github_schemas.py",
)
assert _spec and _spec.loader
schemas = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = schemas
_spec.loader.exec_module(schemas)

# The variables that pointed Git at a repository when the run began, which conftest.py
# takes from every test: they may be what finds this checkout, as in a container.
OWN_REPOSITORY: dict[str, str] = {}
# The folder of the package, whose code package_source() reads.
PACKAGE = Path(assistant.__file__).parent
REPOSITORY = "owner/project"
# When the alerts of make_alert opened.
OPENED = "2026-11-08T04:08:48Z"
# The commit hash that the sample repository installs the assistant with, and that
# the tests analyze.
REF = "0123456789abcdef0123456789abcdef01234567"
# A commit that the repository's checkout doesn't have, such as one of a fork.
FORK_COMMIT = "fedcba9876543210fedcba9876543210fedcba98"
# The settings that the property tests and the fuzzers clean with: a repository, a
# kind of issue, one site besides GitHub that links may lead to, and the refs of the
# checkout that a link into the repository may name.
CONFIG = assistant.Config(
    root=Path("."),
    repository=REPOSITORY,
    labels=(assistant.Label("bug", "d73a4a", "Bug", "type"),),
    project="A project.",
    hosts=frozenset({"docs.example.com"}),
    refs=frozenset({"main", "release/1.x", "v1.0.0", REF}),
)
NOW = datetime(2026, 10, 7, 12, tzinfo=UTC)
BOT_USER = {"login": "github-actions[bot]", "type": "Bot"}
BUG_BODY = """### What happened?

The live card stays empty after a throw.

### Area

Live card

### Version

1.9.0

### Last version that worked

_No response_
"""
# GitHub's rendering of BUG_BODY, from which the event job takes the area of its form
# on the reading rendered.
BUG_HTML = next(
    text["html"]
    for text in json.loads(
        (Path(__file__).with_name("fixtures") / "rendered-decisions.json").read_text(
            "utf-8"
        )
    )["texts"]
    if text["text"] == BUG_BODY
)
# The text of an issue with the box of [forms] opt_out_field, as GitHub writes it.
BOX = "\n### Automated analysis\n\n- [{}] Don't let the AI assistant read this issue.\n"
BOX_TICKED = BUG_BODY + BOX.format("X")
BOX_UNTICKED = BUG_BODY + BOX.format(" ")
# Forms of the field of the opt-out with GitHub's HTML of each and what the page
# shows, and texts whose HTML is GitHub's rendering of another text, to test which of
# the two a decision reads.
OPT_OUT_RENDERED = json.loads(
    (Path(__file__).with_name("fixtures") / "opt-out-rendered.json").read_text("utf-8")
)
# GitHub's rendering of BOX_TICKED and of BOX_UNTICKED, which the box of the opt-out
# reads on the reading rendered.
BOX_TICKED_HTML = next(case["html"] for case in OPT_OUT_RENDERED if case["id"] == "x01")
BOX_UNTICKED_HTML = next(
    case["html"] for case in OPT_OUT_RENDERED if case["id"] == "x02"
)
# How the assistant read forms and HTML before its patterns took linear time, for
# the tests to compare with. Their quantifiers overlap, so that some texts took the
# form pattern hours and the HTML pattern seconds; give them short texts only.
EARLIER_FORM_FIELD = re.compile(
    r"^###[ \t]+(.+?)[ \t]*\n(.*?)(?=^###[ \t]|\Z)", re.MULTILINE | re.DOTALL
)
EARLIER_HTML = re.compile(r"<!--.*?-->|</?[A-Za-z][^>\n]*>", re.DOTALL)


def earlier_form_fields(body):
    fields = {}
    for match in EARLIER_FORM_FIELD.finditer(body):
        value = match[2].strip()
        fields[match[1].strip()] = "" if value == "_No response_" else value
    return fields


def earlier_form_fields_outside_code(body):
    """The earlier reading of a form, with the headings in fenced code as text: a
    NUL before each keeps the earlier pattern from taking it for one, and goes again
    from the answers. The body must hold no NUL of its own."""
    rows = body.split("\n")
    code = assistant.fenced([row.removesuffix("\r") for row in rows])
    masked = "\n".join(
        "\0" + row if in_code and row.startswith("###") else row
        for row, in_code in zip(rows, code, strict=True)
    )
    return {
        label: value.replace("\0", "")
        for label, value in earlier_form_fields(masked).items()
    }


def at(days_ago: float = 0) -> str:
    return (NOW - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")


class Frozen(datetime):
    """The clock of every command that run_main runs, NOW in place of the real one,
    unless a test moves `moment` on. With the real clock, a test of a sweep would
    change its result as the days pass, and at the turn of a month."""

    moment = NOW

    @classmethod
    def now(cls, tz=None):
        return cls.moment.astimezone(tz)


API = f"https://api.github.com/repos/{REPOSITORY}"
# The repository on GitHub, where the addresses of its comments start.
WEB = f"https://github.com/{REPOSITORY}"


def changed_since(item, query):
    """Whether an issue or a comment changed at or after the `since` of the query,
    as GitHub filters its lists of issues and of comments."""
    if "since" not in query:
        return True
    changed = item.get("updated_at") or item["created_at"]
    return assistant.moment(changed) >= assistant.moment(query["since"][0])


def account(name):
    """An account as the REST API gives it: an app, whose login ends in [bot], is of
    the type Bot."""
    return {"login": name, "type": "Bot" if name.endswith("[bot]") else "User"}


def make_issue(
    number=12,
    *,
    author="reporter",
    association="NONE",
    labels=("bug", "needs-triage"),
    state="open",
    body=BUG_BODY,
    days_ago=1,
    **extra,
):
    return {
        "number": number,
        "node_id": f"I_{number}",
        "title": f"Issue {number}",
        "user": account(author),
        "author_association": association,
        "labels": [{"name": name} for name in labels],
        "state": state,
        "state_reason": None,
        "locked": False,
        "body": body,
        "created_at": at(days_ago),
        "updated_at": at(days_ago),
        "closed_at": None,
        "comments": 0,
        **extra,
    }


def make_comment(
    comment_id, author, body, days_ago, association="NONE", *, minimized=...
):
    """A comment of an issue as the REST API gives it; `minimized` as it sends it for
    a comment that GitHub shows collapsed, such as {"reason": "spam"} or null, and
    without it, the comment has no such key, as an older fixture."""
    comment = {
        "id": comment_id,
        "user": BOT_USER if author == "bot" else account(author),
        "body": body,
        "created_at": at(days_ago),
        "author_association": association,
    }
    if minimized is not ...:
        comment["minimized"] = minimized
    return comment


def make_comments(count, *, first=1, author="someone", oldest=10.0, newest=0.0):
    """`count` comments of `author` with the ids from `first` on, written one after
    the other from `oldest` to `newest` days ago: a long thread, which GitHub gives
    in more than one page."""
    step = (oldest - newest) / max(count - 1, 1)
    return [
        make_comment(
            first + index, author, f"Comment {first + index}", oldest - index * step
        )
        for index in range(count)
    ]


def event(action, issue, sender="reporter", comment=None, changes=None):
    """The payload of an event; `changes` are those of an edit, as GitHub sends them."""
    payload = {
        "action": action,
        "issue": issue,
        "sender": account(sender),
    }
    if comment:
        payload["comment"] = comment
    if changes is not None:
        payload["changes"] = changes
    return payload


def author_node(name):
    """An author as GitHub's GraphQL gives it: the bot github-actions for "bot", an
    app, whose login has no [bot] there, for a name with it, a deleted account for
    None, and otherwise a person."""
    if name is None:
        return None
    if name == "bot":
        name = BOT_USER["login"]
    if name.endswith("[bot]"):
        return {"__typename": "Bot", "login": name.removesuffix("[bot]")}
    return {"__typename": "User", "login": name}


def make_discussion(
    number=5,
    *,
    author="asker",
    association="NONE",
    category="Q&A",
    answerable=True,
    comments=(),
    days_ago=0.01,
    **extra,
):
    """A discussion as GitHub's GraphQL gives it, with every field that the
    assistant reads of one, in a list or alone, and its comments."""
    return {
        "id": f"D_{number}",
        "number": number,
        "title": "How do I hide the live card?",
        "body": "The live card shows in every view. Can I hide it in some of them?",
        "createdAt": at(days_ago),
        "closed": False,
        "locked": False,
        "isAnswered": False,
        "authorAssociation": association,
        "author": author_node(author),
        "category": {"name": category, "isAnswerable": answerable},
        "answer": None,
        "comments": {"totalCount": len(comments), "nodes": list(comments)},
        **extra,
    }


def discussion_comment(
    author,
    body,
    days_ago=0.0,
    association="NONE",
    replies=(),
    *,
    answer=False,
    up=0,
    down=0,
    minimized=False,
):
    """A comment of a discussion as GraphQL gives it, with its replies, which are
    comments without replies of their own, whether it is the marked answer, its
    👍 and 👎 by the names that the documents give them, and whether GitHub shows
    it collapsed: `minimized` is True for no reason, or the reason as GraphQL spells
    it, such as SPAM, spam or OFF_TOPIC."""
    return {
        "author": author_node(author),
        "authorAssociation": association,
        "createdAt": at(days_ago),
        "body": body,
        "isMinimized": bool(minimized),
        "minimizedReason": minimized if isinstance(minimized, str) else None,
        "isAnswer": answer,
        "up": {"totalCount": up},
        "down": {"totalCount": down},
        "replies": {"nodes": list(replies)},
    }


def discussion_reply(author, body, days_ago=0.0, association="NONE", minimized=False):
    reply = discussion_comment(author, body, days_ago, association, minimized=minimized)
    del reply["replies"]
    return reply


def discussion_event(discussion, action="created", sender=None):
    """The payload of GitHub's event discussion for a discussion of make_discussion,
    sent by its author unless `sender` names someone else."""
    rest = assistant.discussion_as_rest(discussion)
    name = sender or rest["user"]["login"]
    return {
        "action": action,
        "discussion": {
            "number": rest["number"],
            "title": rest["title"],
            "body": rest["body"],
            "user": rest["user"],
            "author_association": rest["author_association"],
            "created_at": rest["created_at"],
            "state": rest["state"],
            "locked": rest["locked"],
            "category": rest["category"],
        },
        "sender": account(name),
    }


def make_discussion_answer(**changes):
    """An answer of the engine to a discussion that fits its schema."""
    return {
        "language": "en",
        "kind": "question",
        "answer": "Turn off `live.everywhere` in the options of the card; see #7.",
        "maintainer_summary": "",
        "missing_information": [],
        "references": [
            {
                "path": "README.md",
                "anchor": "configuration",
                "reason": "The options of the card.",
            }
        ],
        "sensitive_data": "none",
        "security_report": False,
    } | changes


def make_answer(**changes):
    answer = {
        "language": "en",
        "kind": "bug",
        "areas": ["area: cards"],
        "topics": [],
        "label_rationale": "The live card shows nothing after a throw.",
        "summary": "The live card stays empty after a throw.",
        "maintainer_summary": "",
        "analysis": "The card probably misses the `throw` event.",
        "next_steps": ["Reload the dashboard."],
        "missing_information": [],
        "duplicates": [],
        "related": [],
        "references": [],
        "sensitive_data": "none",
        "security_report": False,
    }
    answer.update(changes)
    return answer


def make_follow_up(**changes):
    answer = {
        "language": "en",
        "kind": "bug",
        "areas": [],
        "topics": [],
        "label_rationale": "Still a bug of the live card.",
        "reply": "The log shows that the event arrives.",
        "maintainer_summary": "",
        "missing_information": [],
        "references": [],
        "sensitive_data": "none",
    }
    answer.update(changes)
    return answer


# The keywords of each type of schema that answer_of follows. additionalProperties
# needs nothing: its answers hold the properties of the schema alone.
FOLLOWED = {
    "object": {"type", "properties", "required", "additionalProperties"},
    "array": {"type", "items", "maxItems"},
    "string": {"type", "enum", "maxLength"},
    "integer": {"type", "minimum"},
    "boolean": {"type"},
}


def answer_of(schema: dict[str, Any], choose: Any, key: str = "answer") -> Any:
    """A value that fits the schema of the engine's answer, each choice made by
    `choose`.

    The property tests and the fuzzers build their answers from answer_schema itself,
    so that they try what the engine may answer, and nothing else. `choose` has a
    method for each choice, which gets the name of the field: `text` with its most
    characters, `count` of items with their most, `one_of` the values, `number`
    with its least, `boolean`, and `present` for a field that may be left out.

    A schema that it can't follow fails here, rather than in answers that the
    checks refuse, which the tests and the fuzzers would skip without a word.
    """
    kind = schema.get("type")
    if not isinstance(kind, str) or set(schema) - FOLLOWED.get(kind, set()):
        raise ValueError(f"answer_of can't build the {key} of {schema!r}")
    if kind == "object":
        return {
            name: answer_of(item, choose, name)
            for name, item in schema["properties"].items()
            if name in schema["required"] or choose.present(name)
        }
    if kind == "array":
        # An array without items, such as the areas of a project that has none.
        if "items" not in schema:
            return []
        return [
            answer_of(schema["items"], choose, key)
            for _ in range(choose.count(key, schema["maxItems"]))
        ]
    if kind == "string":
        if "enum" in schema:
            return choose.one_of(key, schema["enum"])
        return choose.text(key, schema["maxLength"])
    if kind == "integer":
        return choose.number(key, schema["minimum"])
    return choose.boolean(key)


def make_pull(
    number=40,
    fixes=(12,),
    *,
    days_ago=1,
    base="main",
    merged=True,
    repository=REPOSITORY,
    **extra,
):
    """A merged pull request with the issues that it fixes, last updated at its merge.

    `fixes` holds numbers of this repository's issues, or `owner/name#number`, which
    its description names with `Fixes`, as GitHub links them; a test that passes a
    `body` gives the words that GitHub found the links in.
    """
    references = []
    for issue in fixes:
        where, _, number_ = str(issue).rpartition("#")
        references.append(
            {
                "number": int(number_),
                "repository": {"nameWithOwner": where or REPOSITORY},
            }
        )
    return {
        "number": number,
        "merged": merged,
        "mergedAt": at(days_ago),
        "updatedAt": at(days_ago),
        "baseRefName": base,
        "mergeCommit": {"oid": f"{number:040x}"},
        "repository": {"nameWithOwner": repository},
        "body": "\n".join(
            f"Fixes {issue if '#' in str(issue) else f'#{issue}'}" for issue in fixes
        ),
        "closingIssuesReferences": {"nodes": references},
        **extra,
    }


def make_release(tag="v1.10.0", days_ago=0.5, **extra):
    return {
        "tag_name": tag,
        "html_url": f"https://github.com/{REPOSITORY}/releases/tag/{tag}",
        "published_at": at(days_ago),
        "draft": False,
        "prerelease": False,
        **extra,
    }


def release_history(*ages, **changes):
    """Final releases published the given days ago, oldest first, up to v1.10.0.

    `changes` change the release of a tag, such as `{"v1.9.0": {"prerelease": True}}`
    passed as `**{"v1.9.0": ...}`.
    """
    first = 11 - len(ages)
    releases = []
    for offset, days_ago in enumerate(ages):
        tag = f"v1.{first + offset}.0"
        releases.append(make_release(tag, days_ago, **changes.get(tag, {})))
    return releases


def make_alert(
    number=1,
    tool="Scorecard",
    rule="CodeReviewID",
    path="no file",
    opened=OPENED,
    pull_request=0,
):
    """An open alert of code scanning, which opened at the time `opened`: GitHub
    sets updated_at when an alert opens, opens again, is fixed or is dismissed, and
    leaves it as it is while every scan finds the alert open again. With
    `pull_request`, the scan of that pull request alone found it, on its merge ref."""
    ref = f"refs/pull/{pull_request}/merge" if pull_request else "refs/heads/main"
    return {
        "number": number,
        "state": "open",
        "created_at": opened,
        "updated_at": opened,
        "tool": {"name": tool},
        "rule": {"id": rule},
        "most_recent_instance": {"ref": ref, "location": {"path": path}},
        "html_url": f"https://github.com/{REPOSITORY}/security/code-scanning/{number}",
    }


def not_found(message="Not Found"):
    """The error of gh for a thing that doesn't exist."""
    return assistant.GitHubError(f"gh api: {message} (HTTP 404)", status=404)


def rate_limited():
    """The error of gh when the token used up its requests of the hour."""
    return assistant.GitHubError(
        "gh api: API rate limit exceeded for installation ID 1. (HTTP 403)", status=403
    )


def server_error():
    """The error of gh when GitHub fails, as in an incident."""
    return assistant.GitHubError("gh api: HTTP 502", status=502)


def analysis(comment_id=1, days_ago=1, **attributes):
    marker = assistant.render_marker("analysis", lang="en", **attributes)
    return make_comment(comment_id, "bot", f"{marker}\nFirst analysis", days_ago)


def follow_up(comment_id=1, days_ago=1, author="bot"):
    marker = assistant.render_marker("follow-up", lang="en", questions=0)
    return make_comment(comment_id, author, f"{marker}\nThanks for the log", days_ago)


def page_of(items, variables):
    """The page of a GraphQL connection after the cursor, which is the place in the
    list, with its pageInfo."""
    assert 1 <= variables["first"] <= 100, "GitHub gives 1 to 100 nodes a page"
    start = int(variables["cursor"] or 0)
    end = start + variables["first"]
    info = {"hasNextPage": end < len(items), "endCursor": str(end)}
    return deepcopy(items[start:end]), info


def paged(items, query, pages):
    """A list as GitHub's REST API gives it: in pages of per_page items, 30 unless
    the path asks for up to 100. With `pages`, gh reads every page, which a reader
    asks for 100 at a time; without, the call gets the one page that the path
    names, the first unless it names another. A reader that forgets to page so
    misses the rest of a long list, as it would on GitHub."""
    size = int(query.get("per_page", ["30"])[0])
    assert 1 <= size <= 100, "GitHub gives 1 to 100 items a page"
    if pages:
        assert size == 100, "a reader of every page asks for the largest ones"
        assert "page" not in query, "gh --paginate starts at the first page"
        return deepcopy(items)
    page = int(query.get("page", ["1"])[0])
    return deepcopy(items[(page - 1) * size : page * size])


# The most characters that GitHub takes of the text of an issue or a comment, of the
# rationale of a label or a closing, as its GraphQL schema says of each, and of the
# comment on a dismissed alert, as its OpenAPI description says, and of the title of
# an issue.
MOST_OF_A_BODY = 65_536
MOST_OF_A_RATIONALE = 280
MOST_OF_A_TITLE = 256

# The reactions that GitHub knows.
REACTIONS = {"+1", "-1", "laugh", "confused", "heart", "hooray", "rocket", "eyes"}


def has_keys(data, required, optional=()):
    """Whether the body of a request has the keys that GitHub needs, and no others
    than those it reads."""
    assert isinstance(data, dict), data
    assert set(required) <= set(data) <= {*required, *optional}, data
    return data


def issue_author(issue):
    """The author of an issue of the fake as GitHub's GraphQL gives it."""
    return author_node(issue["user"]["login"])


def as_graphql(issue):
    """An issue of the fake as GitHub's GraphQL gives it. Its `closer`, if it has
    one, is that of its last closing: {"number": 31} for a pull request of the
    repository, {} for a commit and None for a person. Its `fixes` are the pull
    requests that name it, as GraphQL gives them."""
    closer = issue.get("closer")
    if closer:
        closer = {"repository": {"nameWithOwner": REPOSITORY}, **closer}
    closings = [{"closer": closer}] if "closer" in issue else []
    return {
        "number": issue["number"],
        "title": issue["title"],
        "body": issue["body"],
        "state": issue["state"].upper(),
        "stateReason": (issue["state_reason"] or "").upper() or None,
        "createdAt": issue["created_at"],
        "closedAt": issue["closed_at"],
        "author": issue_author(issue),
        "labels": {"nodes": [{"name": label["name"]} for label in issue["labels"]]},
        "comments": {"totalCount": issue["comments"]},
        "closedByPullRequestsReferences": {"nodes": issue.get("fixes", [])},
        "timelineItems": {"nodes": closings},
    }


def described(method, request):
    """Fail the test for a REST request that GitHub's OpenAPI description doesn't have
    in this form: an unknown path or query parameter, or a deprecated operation. An
    AssertionError passes every fallback of the script, which would turn the error of
    GitHub into a notice."""
    __tracebackhide__ = True
    found = schemas.pinned().problems(method, request)
    assert not found, " ".join(found)


class FakeGitHub(assistant.GitHub):
    """The REST and GraphQL endpoints the script uses, in memory."""

    def __init__(self, config, *issues, dry_run=False, repository=REPOSITORY):
        super().__init__(repository, dry_run=dry_run)
        self.store = {issue["number"]: deepcopy(issue) for issue in issues}
        # The related repositories of [related] that GitHub shows, each a fake of
        # its own, or None for one that isn't public; any other doesn't exist.
        self.sibling_store: dict[str, FakeGitHub | None] = {}
        self.comment_store: dict[int, list] = {}
        self.event_store: dict[int, list] = {}
        self.reaction_store: dict[int, list] = {}
        # The permission and the role of the people who may do more than read, as
        # GitHub names them: permission is admin, write, read or none, the role also
        # maintain, triage or the name of a custom role.
        self.permission_store: dict[str, tuple[str, str]] = {
            "owner": ("admin", "admin")
        }
        self.discussion_store: list[dict] | None = []
        # The issues that a maintainer transferred to another repository, as GitHub
        # answers with them for their old number.
        self.moved: dict[int, dict] = {}
        # The pages of discussions and, by their state, of issues read.
        self.discussion_pages = 0
        self.issue_pages: Counter[str] = Counter()
        # What GitHub's search finds, by the query; nothing for any other query.
        self.search_store: dict[str, list[dict]] = {}
        self.label_store = [
            {
                "name": label.name,
                "color": label.color,
                "description": label.description,
                "node_id": f"L_{label.name}",
            }
            for label in config.labels
        ]
        self.release = "v1.9.0"
        self.branch = "main"
        self.pull_store: list[dict] = []
        # The pages of merged pull requests read, which no test needs many of.
        self.pages = 0
        self.release_store: list[dict] = []
        # Pairs of a merge commit and the tag of a release that contains it, and of
        # one and the tag of a release that was made of that very commit.
        self.contained: set[tuple[str, str]] = set()
        self.released: set[tuple[str, str]] = set()
        self.milestone_store: list[dict] = []
        # The open code scanning alerts; None where code scanning isn't set up.
        self.alert_store: list[dict] | None = []
        self.alert_error: str | None = None
        self.calls: list[tuple] = []
        self.suggestions: list[dict] = []
        self.rationales: dict[tuple[int, str], str] = {}
        self.graphql_error: str | None = None
        # Who can be assigned to issues: people with access to the repository.
        self.assignable_store: set[str] = {"owner"}
        # The issue types of the repository, each with its name, ID and whether it
        # is turned on; None for a repository of a person, which has none.
        self.issue_type_store: list[dict] | None = None
        # Patterns of the calls that fail, such as "^GET issues/7$", with their error.
        self.failures: list[tuple[str, assistant.GitHubError]] = []
        # Who changed the text of an issue last, and when, by its number, as
        # GitHub's lastEditedAt and editor.
        self.edit_store: dict[int, dict] = {}
        # What the fake writes happens at this moment, which a test can move on.
        self.clock = NOW
        # GitHub as its requests of renderings see it (#521), which _render fills
        # from the stores at each request: an item's `body_html` is its rendering,
        # and a paragraph of its text without one. A test sets `failing` there.
        self.rendering = GitHubOfRenderings()

    def time(self):
        """The moment of the clock, as GitHub writes it."""
        return self.clock.isoformat().replace("+00:00", "Z")

    def edit(self, number, editor, **changes):
        """Change the title or the text of an issue, now, as `editor`, and return the
        `changes` of GitHub's `edited` event. GitHub keeps the history of the text
        alone: a new title is no edit."""
        issue = self._issue(number)
        found = {key: {"from": issue[key]} for key in changes}
        issue.update(changes, updated_at=self.time())
        if "body" in changes:
            self.edit_store[number] = {
                "lastEditedAt": self.time(),
                "editor": {"login": editor},
            }
        return found

    def transfer(self, number, repository, new):
        """Transfer an issue to another repository, where it has the number `new`:
        GitHub answers for its old number with the issue there and has none of its
        comments, events and labels here."""
        self.moved[number] = self.store.pop(number) | {
            "number": new,
            "repository_url": f"https://api.github.com/repos/{repository}",
        }

    def fail(self, pattern, error=None):
        """Let every call whose method and path or query match the pattern fail."""
        self.failures.append((pattern, error or server_error()))

    def _failing(self, call):
        for pattern, error in self.failures:
            if re.search(pattern, call):
                raise error

    def _issue(self, number):
        if number not in self.store:
            raise not_found()
        return self.store[number]

    def _label(self, name):
        """The label of that name, in any case, as GitHub finds it; None without one."""
        return next(
            (
                label
                for label in self.label_store
                if label["name"].casefold() == name.casefold()
            ),
            None,
        )

    def _happened(self, number, event, **details):
        """A write of the assistant to an issue: GitHub adds its event to the
        timeline and moves `updated_at` on."""
        self._issue(number)["updated_at"] = self.time()
        self.event_store.setdefault(number, []).append(
            {
                "event": event,
                **details,
                "actor": BOT_USER,
                "created_at": self.time(),
            }
        )

    def _add(self, number, names):
        issue = self._issue(number)
        for name in names:
            if name not in assistant.label_names(issue):
                issue["labels"].append({"name": name})
                self._happened(number, "labeled", label={"name": name})

    def _gh(self, args, data=None, *, read=True):
        """GitHub's search of issues, the one call that the script sends to gh
        outside the repository: is:issue, is:closed, is:unlocked, closed:<DAY,
        -label:"NAME" and no:assignee, the oldest first."""
        parts = urlsplit(args[1])
        assert parts.path == "search/issues", args
        described("GET", args[1])
        query = parse_qs(parts.query)
        assert (query["sort"], query["order"]) == (["created"], ["asc"])
        self.calls.append(("SEARCH", query["q"][0], None))
        self._failing(f"SEARCH {query['q'][0]}")
        words = re.findall(r'(?:[^\s"]+|"[^"]*")+', query["q"][0])
        assert words[:2] == [f"repo:{REPOSITORY}", "is:issue"], words
        found = []
        for issue in sorted(self.store.values(), key=lambda item: item["number"]):
            fits = True
            for word in words[2:]:
                if word == "is:closed":
                    fits &= issue["state"] == "closed"
                elif word == "is:unlocked":
                    fits &= not issue["locked"]
                elif word == "no:assignee":
                    fits &= not issue.get("assignees")
                elif word.startswith("closed:<"):
                    day = datetime.fromisoformat(word.removeprefix("closed:<"))
                    fits &= bool(issue["closed_at"]) and assistant.moment(
                        issue["closed_at"]
                    ) < day.replace(tzinfo=UTC)
                else:
                    name = re.fullmatch(r'-label:"(.+)"', word)
                    assert name, word
                    fits &= name[1].casefold() not in {
                        label.casefold() for label in assistant.label_names(issue)
                    }
            if fits:
                found.append(deepcopy(issue))
        page = int(query["page"][0])
        return {
            "total_count": len(found),
            "items": found[(page - 1) * 100 : page * 100],
        }

    def rest(self, path, *, method="GET", data=None, pages=False):
        described(method, f"repos/{self.repository}/{path}")
        self.calls.append((method, path, deepcopy(data)))
        self._failing(f"{method} {path}")
        parts = urlsplit(path)
        route, query = parts.path, parse_qs(parts.query)
        assert method in {"GET", "POST", "PATCH", "PUT", "DELETE"}, method
        if method in {"GET", "DELETE"}:
            assert data is None, f"{method} {path} sends no body"
        if method == "GET":
            if match := re.fullmatch(r"issues/(\d+)", route):
                number = int(match[1])
                if number in self.moved:
                    return deepcopy(self.moved[number])
                issue = deepcopy(self._issue(number))
                count = len(self.comment_store.get(number, []))
                return issue | {
                    "repository_url": f"https://api.github.com/repos/{self.repository}",
                    "comments": max(issue["comments"], count),
                }
            if match := re.fullmatch(r"issues/(\d+)/comments", route):
                # Those of an issue that is gone are, and those of one that a
                # maintainer transferred: only the issue itself leads to the other
                # repository (tried on a public repository, 2026-12-23).
                if int(match[1]) in self.moved:
                    raise not_found()
                # With the address that GitHub gives each comment.
                return paged(
                    [
                        {
                            "html_url": f"{WEB}/issues/{match[1]}"
                            f"#issuecomment-{item['id']}"
                        }
                        | item
                        for item in self.comment_store.get(int(match[1]), [])
                    ],
                    query,
                    pages,
                )
            if match := re.fullmatch(r"issues/(\d+)/events", route):
                return paged(self.event_store.get(int(match[1]), []), query, pages)
            if match := re.fullmatch(r"issues/comments/(\d+)/reactions", route):
                return paged(self.reaction_store.get(int(match[1]), []), query, pages)
            if match := re.fullmatch(r"assignees/([^/]+)", route):
                # No Content for a person who can be assigned, Not Found otherwise.
                if unquote(match[1]) not in self.assignable_store:
                    raise not_found()
                return None
            if match := re.fullmatch(r"collaborators/([^/]+)/permission", route):
                user = unquote(match[1])
                # Anyone else can read a public repository.
                permission, role = self.permission_store.get(user, ("read", "read"))
                return {
                    "permission": permission,
                    "role_name": role,
                    "user": {"login": user, "type": "User"},
                }
            if route == "issues":
                items = [
                    issue
                    for issue in self.store.values()
                    if query["state"][0] in ("all", issue["state"])
                    and (
                        "labels" not in query
                        or query["labels"][0] in assistant.label_names(issue)
                    )
                    and (
                        "creator" not in query
                        or query["creator"][0] == issue["user"]["login"]
                    )
                    and changed_since(issue, query)
                ]
                return paged(
                    sorted(items, key=lambda item: -item["number"]), query, pages
                )
            if route == "issues/comments":
                # Every comment of the repository, with the address of its issue;
                # sorted, the newest first, as GitHub sorts them by their creation
                # and ignores the direction without a sort.
                found = [
                    {**comment, "issue_url": f"{API}/issues/{number}"}
                    for number, comments in sorted(self.comment_store.items())
                    for comment in comments
                    if changed_since(comment, query)
                ]
                if "sort" in query:
                    assert query["sort"] == ["created"], query
                    assert query["direction"] == ["desc"], query
                    found.sort(
                        key=lambda item: (item["created_at"], item["id"]), reverse=True
                    )
                return paged(found, query, pages)
            if route == "labels":
                return paged(self.label_store, query, pages)
            if route == "releases/latest":
                if not self.release:
                    raise not_found()
                return {"tag_name": self.release}
            if route == "releases":
                # GitHub lists the newest first, and a page of them.
                newest = sorted(
                    self.release_store,
                    key=lambda item: item["published_at"],
                    reverse=True,
                )
                return paged(newest, query, pages)
            if route == "milestones":
                return paged(self.milestone_store, query, pages)
            if route == "code-scanning/alerts":
                if self.alert_error:
                    raise assistant.GitHubError(self.alert_error)
                if self.alert_store is None:
                    raise not_found("no analysis found")
                # Those of the default branch, or of the scans of one pull request.
                number = query.get("pr", ["0"])[0]
                ref = (
                    f"refs/pull/{number}/merge" if number != "0" else "refs/heads/main"
                )
                found = [
                    alert
                    for alert in self.alert_store
                    if alert["most_recent_instance"].get("ref", ref) == ref
                ]
                return paged(found, query, pages)
            if match := re.fullmatch(r"compare/([0-9a-f]+)\.\.\.(.+)", route):
                tag = unquote(match[2])
                if tag not in {item["tag_name"] for item in self.release_store}:
                    raise not_found()
                if (match[1], tag) in self.released:
                    return {"status": "identical"}
                inside = (match[1], tag) in self.contained
                return {"status": "ahead" if inside else "diverged"}
        if method == "POST":
            if route == "issues":
                has_keys(data, {"title", "body", "labels"})
                assert 0 < len(data["title"]) <= MOST_OF_A_TITLE, data
                assert len(data["body"]) <= MOST_OF_A_BODY, len(data["body"])
                number = max(self.store, default=99) + 1
                self.store[number] = make_issue(
                    number,
                    title=data["title"],
                    body=data["body"],
                    labels=data["labels"],
                    created_at=self.time(),
                    updated_at=self.time(),
                ) | {"user": deepcopy(BOT_USER)}
                return deepcopy(self.store[number])
            if match := re.fullmatch(r"issues/(\d+)/comments", route):
                issue = self._issue(int(match[1]))
                has_keys(data, {"body"})
                assert 0 < len(data["body"]) <= MOST_OF_A_BODY, len(data["body"])
                comment = make_comment(1000 + len(self.calls), "bot", data["body"], 0)
                comment["created_at"] = self.time()
                self.comment_store.setdefault(int(match[1]), []).append(comment)
                issue.update(updated_at=self.time(), comments=issue["comments"] + 1)
                return comment
            if match := re.fullmatch(r"issues/(\d+)/assignees", route):
                has_keys(data, {"assignees"})
                assert 0 < len(data["assignees"]) <= 10, data
                issue = self._issue(int(match[1]))
                assignees = issue.setdefault("assignees", [])
                # GitHub leaves out, without an error, whom it can't assign.
                for user in data["assignees"]:
                    if user in self.assignable_store and {"login": user} not in (
                        assignees
                    ):
                        assignees.append({"login": user})
                        self._happened(
                            int(match[1]), "assigned", assignee={"login": user}
                        )
                return issue
            if match := re.fullmatch(r"issues/(\d+)/labels", route):
                has_keys(data, {"labels"})
                assert all(isinstance(name, str) for name in data["labels"]), data
                self._add(int(match[1]), data["labels"])
                return []
            if match := re.fullmatch(r"issues/comments/(\d+)/reactions", route):
                assert has_keys(data, {"content"})["content"] in REACTIONS, data
                # The same reaction of the same person again changes nothing.
                reaction = {"content": data["content"], "user": BOT_USER}
                reactions = self.reaction_store.setdefault(int(match[1]), [])
                if reaction not in reactions:
                    reactions.append(reaction)
                return reaction
            if route == "labels":
                has_keys(data, {"name", "color"}, {"description"})
                assert re.fullmatch(r"[0-9a-f]{6}", data["color"]), data
                # GitHub ignores the case of label names.
                if self._label(data["name"]):
                    raise assistant.GitHubError(
                        "gh api: Validation Failed (HTTP 422)",
                        status=422,
                        codes={"already_exists"},
                    )
                self.label_store.append({**data, "node_id": f"L_{data['name']}"})
                return data
            if route == "milestones":
                has_keys(data, {"title"}, {"state", "description", "due_on"})
                milestone = {**data, "number": len(self.milestone_store) + 1}
                self.milestone_store.append(milestone)
                return milestone
        if method == "PUT" and (match := re.fullmatch(r"issues/(\d+)/lock", route)):
            issue = self._issue(int(match[1]))
            assert data == {"lock_reason": "resolved"}
            issue.update(locked=True, active_lock_reason="resolved")
            self._happened(int(match[1]), "locked")
            return None
        if method == "DELETE" and (
            match := re.fullmatch(r"issues/(\d+)/labels/(.+)", route)
        ):
            issue = self._issue(int(match[1]))
            # A name is one segment of the path: GitHub reads an unencoded slash
            # as the start of another.
            if "/" in match[2]:
                raise not_found()
            name = unquote(match[2])
            if name not in assistant.label_names(issue):
                raise not_found("Label does not exist")
            issue["labels"] = [
                label for label in issue["labels"] if label["name"] != name
            ]
            self._happened(int(match[1]), "unlabeled", label={"name": name})
            return None
        if method == "PATCH":
            if match := re.fullmatch(r"issues/(\d+)", route):
                has_keys(
                    data,
                    (),
                    {"state", "state_reason", "milestone", "labels", "title", "body"},
                )
                assert data, "a change of an issue changes something"
                assert len(data.get("title", "")) <= MOST_OF_A_TITLE, data
                assert len(data.get("body", "")) <= MOST_OF_A_BODY, len(data["body"])
                assert data.get("state", "open") in {"open", "closed"}, data
                assert data.get("state_reason", "completed") in {
                    "completed",
                    "not_planned",
                    "reopened",
                    "duplicate",
                }, data
                issue = self._issue(int(match[1]))
                before = issue["state"]
                issue.update(data, updated_at=self.time())
                if data.get("state") == "closed" != before:
                    issue["closed_at"] = self.time()
                    self._happened(int(match[1]), "closed")
                if data.get("state") == "open" != before:
                    issue.update(state_reason="reopened", closed_at=None)
                    self._happened(int(match[1]), "reopened")
                return issue
            if match := re.fullmatch(r"issues/comments/(\d+)", route):
                has_keys(data, {"body"})
                assert 0 < len(data["body"]) <= MOST_OF_A_BODY, len(data["body"])
                comment = next(
                    item
                    for comments in self.comment_store.values()
                    for item in comments
                    if item["id"] == int(match[1])
                )
                comment.update(data, updated_at=self.time())
                return comment
            if match := re.fullmatch(r"code-scanning/alerts/(\d+)", route):
                has_keys(data, {"state"}, {"dismissed_reason", "dismissed_comment"})
                assert len(data.get("dismissed_comment", "")) <= MOST_OF_A_RATIONALE
                alert = next(
                    item
                    for item in self.alert_store or []
                    if item["number"] == int(match[1])
                )
                alert.update(data)
                return alert
            if match := re.fullmatch(r"labels/(.+)", route):
                has_keys(data, (), {"new_name", "color", "description"})
                label = self._label(unquote(match[1]))
                if "/" in match[1] or label is None:
                    raise not_found()
                changes = dict(data)
                if "new_name" in changes:
                    changes["name"] = changes.pop("new_name")
                label.update(changes)
                return label
        raise AssertionError(f"unexpected call {method} {path}")

    def graphql(self, query, variables):
        self.calls.append(("GRAPHQL", query, deepcopy(variables)))
        self._failing(f"GRAPHQL {query}")
        if self.graphql_error:
            raise assistant.GitHubError(self.graphql_error)
        if "discussions(" in query:
            # A repository without discussions has none, as GitHub answers; a page
            # of them after the cursor, by their last update, as the store holds
            # them, or the newest first.
            created = "orderBy: {field: CREATED_AT, direction: DESC}" in query
            assert created or "orderBy: {field: UPDATED_AT, direction: DESC}" in query
            self.discussion_pages += 1
            assert self.discussion_pages <= 50, "endless paging of the discussions"
            items = self.discussion_store or []
            if "states: [OPEN]" in query:
                items = [item for item in items if not item["closed"]]
            if created:
                items = sorted(items, key=lambda item: item["createdAt"], reverse=True)
            nodes, info = page_of(items, variables)
            # The comments and replies that the document asks for: the last ten
            # of each for the digest, the first ten for the quality.
            for node in nodes:
                comments = (node.get("comments") or {}).get("nodes", [])
                if "comments(last: 10)" in query:
                    # The first comment as well, by the alias of the document.
                    node["opening"] = {"nodes": comments[:1]}
                    comments[:] = comments[-10:]
                    for comment in comments + node["opening"]["nodes"]:
                        replies = comment["replies"]["nodes"]
                        replies[:] = replies[-10:]
                elif "comments(first: 10)" in query:
                    comments[:] = comments[:10]
            return {"repository": {"discussions": {"pageInfo": info, "nodes": nodes}}}
        if "duplicateOf" in query:
            # The closed issues of evaluate, the newest first, a page of a hundred.
            assert "orderBy: {field: CREATED_AT, direction: DESC}" in query
            assert "states: [CLOSED]" in query and "first: 100" in query
            self.issue_pages["EVALUATED"] += 1
            assert self.issue_pages["EVALUATED"] <= 50, "endless paging of the issues"
            issues = sorted(
                (
                    issue
                    for issue in self.store.values()
                    if "pull_request" not in issue and issue["state"] == "closed"
                ),
                key=lambda issue: issue["created_at"],
                reverse=True,
            )
            nodes, info = page_of(
                [self.as_closed_graphql(issue) for issue in issues],
                {"first": 100, "cursor": variables["cursor"]},
            )
            return {"repository": {"issues": {"pageInfo": info, "nodes": nodes}}}
        if "issues(states:" in query:
            # The issues alone, never a pull request, by their last update.
            assert "orderBy: {field: UPDATED_AT, direction: DESC}" in query
            (state,) = variables["states"]
            self.issue_pages[state] += 1
            assert self.issue_pages[state] <= 50, "endless paging of the issues"
            issues = sorted(
                (
                    issue
                    for issue in self.store.values()
                    if "pull_request" not in issue and issue["state"].upper() == state
                ),
                key=lambda issue: issue["updated_at"],
                reverse=True,
            )
            nodes, info = page_of([as_graphql(issue) for issue in issues], variables)
            return {"repository": {"issues": {"pageInfo": info, "nodes": nodes}}}
        if "discussion(number" in query:
            found = [
                item
                for item in self.discussion_store or []
                if item["number"] == variables["number"]
            ]
            if not found:
                raise assistant.GitHubError(
                    "Could not resolve to a Discussion with the number of "
                    f"{variables['number']}.",
                    types={"NOT_FOUND"},
                )
            node = deepcopy(found[0])
            if "comments(first: 50)" in query:
                # The first 50 comments, each with its first 20 replies, as the
                # document asks.
                node["comments"]["nodes"] = node["comments"]["nodes"][:50]
                for comment in node["comments"]["nodes"]:
                    comment["replies"]["nodes"] = comment["replies"]["nodes"][:20]
            return {"repository": {"discussion": node}}
        if "addDiscussionComment" in query:
            (found,) = [
                item
                for item in self.discussion_store or []
                if item["id"] == variables["discussion"]
            ]
            assert set(variables) == {"discussion", "body"}, variables
            assert 0 < len(variables["body"]) <= MOST_OF_A_BODY, variables
            comment = discussion_comment("bot", variables["body"])
            comment["createdAt"] = self.time()
            found["comments"]["nodes"].append(comment)
            found["comments"]["totalCount"] += 1
            return {"addDiscussionComment": {"comment": {"id": "DC_1"}}}
        if "pullRequests(states: MERGED" in query:
            # This repository's merged pull requests, by their last update, a page of
            # them after the cursor, which is the place in the list.
            assert "orderBy: {field: UPDATED_AT, direction: DESC}" in query
            # Paging that never ends fails the test instead of filling the memory.
            self.pages += 1
            assert self.pages <= 50, "endless paging of the merged pull requests"
            size = int(re.search(r"pullRequests\([^)]*first: (\d+)", query)[1])
            pulls = sorted(
                (
                    pull
                    for pull in self.pull_store
                    if pull["merged"]
                    and pull["repository"]["nameWithOwner"] == REPOSITORY
                ),
                key=lambda pull: pull["updatedAt"],
                reverse=True,
            )
            start = int(variables["cursor"] or 0)
            end = start + size
            nodes = deepcopy(pulls[start:end])
            # The first issues that each fixes, as many as the query asks for, with
            # the state of each at the time of the query, unless a test pins the one
            # that GitHub reported before the issue changed.
            fixed = int(re.search(r"closingIssuesReferences\(first: (\d+)", query)[1])
            for pull in nodes:
                references = pull["closingIssuesReferences"]["nodes"]
                pull["closingIssuesReferences"] = {
                    "totalCount": len(references),
                    "nodes": references[:fixed],
                }
                for ref in pull["closingIssuesReferences"]["nodes"]:
                    here = ref["repository"]["nameWithOwner"] == REPOSITORY
                    issue = self.store.get(ref["number"]) if here else None
                    ref.setdefault(
                        "state", (issue or {"state": "open"})["state"].upper()
                    )
            return {
                "repository": {
                    "defaultBranchRef": {"name": self.branch},
                    "pullRequests": {
                        "pageInfo": {
                            "hasNextPage": end < len(pulls),
                            "endCursor": str(end),
                        },
                        "nodes": nodes,
                    },
                }
            }
        if "closedByPullRequestsReferences" in query:
            # Every pull request that names the issue, of any repository.
            nodes = [
                {
                    key: pull[key]
                    for key in (
                        "number",
                        "merged",
                        "mergedAt",
                        "baseRefName",
                        "body",
                        "repository",
                    )
                }
                | {"mergeCommit": pull["mergeCommit"] if pull["merged"] else None}
                for pull in self.pull_store
                if (variables["number"], REPOSITORY)
                in {
                    (ref["number"], ref["repository"]["nameWithOwner"])
                    for ref in pull["closingIssuesReferences"]["nodes"]
                }
            ]
            first = int(
                re.search(r"closedByPullRequestsReferences\(first: (\d+)", query)[1]
            )
            return {
                "repository": {
                    "defaultBranchRef": {"name": self.branch},
                    "issue": {
                        "closedByPullRequestsReferences": {
                            "totalCount": len(nodes),
                            "nodes": nodes[:first],
                        }
                    },
                }
            }
        if "lastEditedAt" in query:
            self._issue(variables["number"])
            edit = self.edit_store.get(
                variables["number"], {"lastEditedAt": None, "editor": None}
            )
            return {"repository": {"issue": deepcopy(edit)}}
        if "issueTypes(" in query:
            types = self.issue_type_store
            nodes = None if types is None else {"nodes": deepcopy(types)}
            return {"repository": {"issueTypes": nodes}}
        if "issueType(name:" in query:
            found = [
                {"id": item["id"], "isEnabled": item["isEnabled"]}
                for item in self.issue_type_store or []
                if item["name"] == variables["type"]
            ]
            return {"repository": {"issueType": found[0] if found else None}}
        number = int(variables["issue"].removeprefix("I_"))
        if "updateIssueIssueType" in query:
            if variables["type"] is None:
                self._issue(number)["type"] = None
                return {"updateIssueIssueType": {"clientMutationId": None}}
            (found,) = [
                item
                for item in self.issue_type_store or []
                if item["id"] == variables["type"] and item["isEnabled"]
            ]
            self._issue(number)["type"] = {"id": found["id"], "name": found["name"]}
            return {"updateIssueIssueType": {"clientMutationId": None}}
        if "addLabelsToLabelable" in query:
            names = [item["labelId"].removeprefix("L_") for item in variables["labels"]]
            for item in variables["labels"]:
                assert len(item["rationale"]) <= MOST_OF_A_RATIONALE, item
            self._add(number, names)
            for item in variables["labels"]:
                self.rationales[(number, item["labelId"])] = item["rationale"]
            return {"addLabelsToLabelable": {"clientMutationId": None}}
        assert len(variables["rationale"]) <= MOST_OF_A_RATIONALE, variables
        if "isSuggestion: true" in query:
            self.suggestions.append(variables)
            return {"closeIssue": {"issue": {"number": number}}}
        if "closeIssue" in query:
            # The values of GitHub's IssueClosedStateReason.
            assert variables["reason"] in {"COMPLETED", "NOT_PLANNED", "DUPLICATE"}
            issue = self._issue(number)
            issue["state"] = "closed"
            issue["closed_at"] = self.time()
            issue["state_reason"] = variables["reason"].lower()
            issue["duplicate_of"] = variables["duplicate"]
            issue["rationale"] = variables["rationale"]
            self._happened(number, "closed")
            return {"closeIssue": {"issue": {"number": number}}}
        raise AssertionError(f"unexpected query {query}")

    def as_closed_graphql(self, issue):
        """A closed issue as the GraphQL of evaluate gives it. Its `original` is the
        number of the issue it was closed as a duplicate of, as `duplicateOf`; its
        `marked`, that of the last MarkedAsDuplicateEvent, or 0 for an unmarking;
        either may be (repository, number) for an issue of another repository."""

        def reference(number):
            here, number = number if isinstance(number, tuple) else (REPOSITORY, number)
            original = self.store.get(number, {"created_at": issue["created_at"]})
            return {
                "number": number,
                "createdAt": original["created_at"],
                "repository": {"nameWithOwner": here},
            }

        marked = issue.get("marked")
        events = (
            []
            if marked is None
            else [{"canonical": reference(marked)} if marked else {}]
        )
        return {
            "number": issue["number"],
            "title": issue["title"],
            "body": issue["body"],
            "createdAt": issue["created_at"],
            "closedAt": issue["closed_at"],
            "stateReason": (issue["state_reason"] or "").upper() or None,
            "authorAssociation": issue["author_association"],
            "author": issue_author(issue),
            "labels": {"nodes": [{"name": label["name"]} for label in issue["labels"]]},
            "duplicateOf": reference(issue["original"])
            if "original" in issue
            else None,
            "timelineItems": {"nodes": events},
        }

    def _render(self, request, timeout):
        """A request of renderings, which GitHub.renderings sends as it sends gh's:
        answered from the texts of the stores and of the related repositories, as
        they are at the moment of the request."""
        self.calls.append(("RENDERINGS", request["query"], request["variables"]))
        for github in (self, *filter(None, self.sibling_store.values())):
            github.hold_renderings(self.rendering)
        return self.rendering.send(request, timeout)

    def _pause(self, seconds):
        """The pause before one more try of a text of the task, which waits no
        real time: a step of the clock of the fake of the renderings."""
        self.rendering.wait(seconds)

    def hold_renderings(self, fake):
        """Give the fake of the renderings the texts of this repository."""
        repository = self.repository

        def held(item):
            body = item.get("body") or ""
            if "body_html" in item:
                fake.html[body] = item["body_html"]
            return body

        searched = (item for found in self.search_store.values() for item in found)
        for item in [*self.store.values(), *searched]:
            fake.issues[(repository, item["number"])] = held(item)
        for number, comments in self.comment_store.items():
            fake.comments[(repository, number)] = [
                (str(comment["id"]), held(comment)) for comment in comments
            ]
        for item in self.discussion_store or []:
            fake.discussions[(repository, item["number"])] = held(item)
            if item.get("answer"):
                fake.answers[(repository, item["number"])] = held(item["answer"])
        for item in self.pull_store:
            if item["repository"]["nameWithOwner"] == repository:
                fake.pulls[(repository, item["number"])] = held(item)

    def sibling(self, repository):
        """The fake of a related repository, which GitHub.sibling reads once it is
        public; tests/test_gh.py tests that with gh itself."""
        self.calls.append(("SIBLING", repository, None))
        self._failing(f"SIBLING {repository}")
        return self.sibling_store.get(repository)

    def search(self, query):
        self.calls.append(("SEARCH", query, None))
        self._failing(f"SEARCH {query}")
        # The qualifier of evaluate's replays, which GitHub doesn't count in the
        # length of the query: only issues opened at or before the moment.
        query, _, before = query.partition(" created:<=")
        scope = f"repo:{self.repository} is:issue ("
        assert query.startswith(scope) and query.endswith(")"), query
        words = query.removeprefix(scope).removesuffix(")").split(" OR ")
        # GitHub's search takes at most five operators and 256 characters.
        assert len(words) <= assistant.SEARCH_TERMS, query
        assert len(query) <= 256, query
        found = [
            item
            for item in self.search_store.get(query, [])
            if not before
            or assistant.moment(item["created_at"]) <= assistant.moment(before)
        ]
        found = deepcopy(found[: assistant.SEARCHED])
        for item in found:
            item.setdefault(
                "repository_url", f"https://api.github.com/repos/{self.repository}"
            )
        return found

    # Helpers for the tests

    def labels_of(self, number):
        return assistant.label_names(self.store[number])

    def posted(self, number):
        return [
            comment["body"]
            for comment in self.comment_store.get(number, [])
            if comment["user"] == BOT_USER and comment["created_at"] == self.time()
        ]

    def answers_posted(self, number):
        """The comments that the assistant posted on the discussion now."""
        (found,) = [item for item in self.discussion_store if item["number"] == number]
        return [
            comment["body"]
            for comment in found["comments"]["nodes"]
            if comment["author"] == author_node("bot")
            and comment["createdAt"] == self.time()
        ]

    def writes_made(self):
        return [
            call
            for call in self.calls
            if call[0] not in {"GET", "SEARCH", "SIBLING", "RENDERINGS"}
            and not (call[0] == "GRAPHQL" and "mutation" not in call[1])
        ]


# The issues of the repository in which the tests and the fuzzers post whole
# comments: open, triaged and older or newer than #12, the issue they comment on.
ISSUES = range(1, 21)


def posted_comments(config, mode, answer, sha=REF):
    """What the assistant posts on #12 for the answer, and the issue numbers that it
    may reference there: the other issues that it looked up and found, as duplicates,
    related issues or numbers that its texts name, and those of the related
    repositories, as owner/name#123. Nothing for an answer that the checks refuse as
    a whole.

    A follow-up answers the reporter, who answered the questions of the analysis,
    and an answer the question of a maintainer, comment 2. The first answer to a
    discussion goes to #12 as a discussion of the reporter, in a category that gets
    answers. The first related repository is public, with the same issues, and any
    other private.
    """
    github = FakeGitHub(
        config,
        *(make_issue(number, labels=("bug",)) for number in ISSUES if number != 12),
        make_issue(),
    )
    names = assistant.siblings(config)
    for index, name in enumerate(names):
        github.sibling_store[name] = (
            None
            if index
            else FakeGitHub(
                config, *(make_issue(number) for number in ISSUES), repository=name
            )
        )
    if mode == "follow-up":
        github.comment_store[12] = [
            analysis(questions=1, days_ago=1),
            make_comment(2, "reporter", "Version 1.9.0.", 0.5),
        ]
    if mode == "maintainer-question":
        github.comment_store[12] = [
            make_comment(2, "maintainer", "/assistant ask Why?", 0.5, "OWNER")
        ]
    discussion = mode in assistant.DISCUSSION_MODES
    if discussion:
        github.discussion_store = [make_discussion(12, author="reporter")]
        config = dataclasses.replace(config, answer_categories=("Q&A",))
    try:
        assistant.apply_answer(github, mode, 12, json.dumps(answer), config, sha)
    except assistant.AssistantError:
        return [], set()
    looked_up = {
        int(match[1])
        for method, path, _ in github.calls
        if method == "GET" and (match := re.fullmatch(r"issues/(\d+)", path))
    }
    elsewhere = {
        f"{names[0]}#{match[1]}"
        for method, path, _ in (github.sibling_store[names[0]].calls if names else [])
        if method == "GET" and (match := re.fullmatch(r"issues/(\d+)", path))
    }
    posted = github.answers_posted(12) if discussion else github.posted(12)
    return posted, ((looked_up & set(ISSUES)) - {12}) | elsewhere


def own_details(body):
    """The HTML that folds the links of a comment and the one that folds its summary
    for the maintainers, each once at most, as the assistant writes them."""
    found = []
    for key in ("links", "maintainers"):
        folds = "|".join(
            re.escape(texts[key]).replace(r"\{count\}", r"\d+")
            for texts in assistant.TEXT.values()
        )
        opening = re.search(rf"^<details><summary>(?:{folds})</summary>$", body, re.M)
        if opening:
            found += [f"HTML {opening[0]!r}", "HTML '</details>'"]
    return found


def stray_problems(body, numbers, config, author="reporter", *, security=False):
    """What the oracle finds in a comment of the assistant beyond its own words, each
    of which stands there once at most: its marker, the thanks that mention the
    reporter, its footer with the link to the project, and the folds of its links and
    of its summary for the maintainers; in the comment on a possible security report,
    the link to the security policy; in an answer, the link to the question of #12
    that it answers; and in the first answer to a bug or a feature request in
    Discussions, the link to the form of an issue."""
    marker = body.partition("\n")[0]
    question = re.match(r"<!-- issue-assistant:answer .*?\bto=(\d+)", marker)
    # The first answer to a bug or a feature request in Discussions links the form
    # of an issue.
    asked = re.match(
        r"<!-- issue-assistant:discussion-answer .*?\btype=(bug|feature)\b", marker
    )
    own = Counter(
        [
            f"HTML {marker!r}",
            f"mention @{author}",
            "HTML '<sub>'",
            "HTML '</sub>'",
            f"link to {assistant.PROJECT}",
            *own_details(body),
            *([f"link to {config.policy}"] if security else []),
            *(
                [f"link to {assistant.issue_form(config, asked[1])}"]
                if asked and not security
                else []
            ),
            *(
                [f"link to {WEB}/issues/12#issuecomment-{question[1]}"]
                if question
                else []
            ),
        ]
    )
    return list((Counter(problems(body, numbers, config)) - own).elements())


def run_main(monkeypatch, tmp_path, root, github, *argv, **env):
    outputs = tmp_path / "output"
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_WORKSPACE", str(root))
    monkeypatch.setenv("GH_REPO", REPOSITORY)
    for key in (
        "DRY_RUN",
        # The keys of the records of the findings, which the Findings workflow sets.
        "RECORD_KEY",
        "NEWEST_RECORD_KEY",
        "ISSUE",
        "MODE",
        "RESULT",
        "ENGINE",
        "READY_ENGINES",
        "EXECUTION_FILE",
        "READ_AT",
        "ISSUE_ASSISTANT_ROOT",
        "ISSUE_ASSISTANT_FIXTURE",
        "ISSUE_ASSISTANT_AI_RUNNER",
        "ISSUE_ASSISTANT_BACKLOG_ISSUE",
        "GITHUB_EVENT_NAME",
        # The person who started the CI run that runs the tests.
        "GITHUB_TRIGGERING_ACTOR",
        # The event of the CI run that runs the tests, which names no issue here.
        "GITHUB_EVENT_PATH",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(assistant.cli, "datetime", Frozen)
    if github is not None:
        monkeypatch.setattr(assistant.cli, "GitHub", lambda repository, dry_run: github)
    code = assistant.main(list(argv))
    text = outputs.read_text("utf-8") if outputs.exists() else ""
    return code, text, summary.read_text("utf-8") if summary.exists() else ""


# gh itself, for the tests of the GitHub class

# The subprocess.run of Python, which the tests of the GitHub class let start the
# fake gh; fake_gh replaces it for the assistant.
REAL_RUN = subprocess.run
FAKE_GH = Path(__file__).with_name("fake_gh.py")


def fake_gh(monkeypatch, folder, *answers):
    """Let gh give the answers in turn, each a dict with its stdout, stderr and exit
    status; the last one repeats. Returns the calls so far, each as the command and
    the text that gh read from its standard input, None when it read none.

    The assistant runs gh with Python's real subprocess.run and its own options,
    such as check=False; only the program is tests/fake_gh.py in place of gh, so
    that a test never reaches GitHub, also on a computer that has gh.

    Every `gh api` has to end with the header of the version of GitHub's API, which
    the calls leave out, and a REST request has to be in GitHub's description.
    """
    log = folder / "gh-calls.jsonl"
    log.unlink(missing_ok=True)
    replies = folder / "gh-answers.json"
    replies.write_text(json.dumps(list(answers)), encoding="utf-8")
    monkeypatch.setenv("FAKE_GH_LOG", str(log))
    monkeypatch.setenv("FAKE_GH_ANSWERS", str(replies))
    calls: list[tuple[list[str], str | None]] = []

    def run(command, **options):
        assert command[0] == "gh", command
        arguments = command[1:]
        if arguments[0] == "api":
            assert arguments[-2:] == ["--header", assistant.API_VERSION_HEADER], command
            arguments = arguments[:-2]
            if request := schemas.request_of(arguments[1:]):
                described(*request)
        result = REAL_RUN([sys.executable, "-I", str(FAKE_GH), *command[1:]], **options)
        call = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
        calls.append((["gh", *arguments], call["input"]))
        return result

    monkeypatch.setattr(assistant.subprocess, "run", run)
    return calls


# GitHub's renderings, read by number in a second step (#521)

ISSUE_ALIAS = re.compile(r"(\w+): issue\(number: (\d+)\) \{ body bodyHTML \}")
DISCUSSION_ALIAS = re.compile(r"(\w+): discussion\(number: (\d+)\) \{ body bodyHTML \}")
ANSWER_ALIAS = re.compile(r"(\w+): discussion\(number: (\d+)\) \{ answer \{")
PULL_ALIAS = re.compile(r"(\w+): pullRequest\(number: (\d+)\) \{ body bodyHTML \}")
WINDOW_ALIAS = re.compile(r"(w\d+): comments\(first: (\d+)(?:, after: \$(w\d+))?\)")
# The issue of the comments, or one of its windows, in the order of the document.
COMMENTS_PART = re.compile(r"(c\d+): issue\(number: (\d+)\)|" + WINDOW_ALIAS.pattern)


def html_of(body: str) -> str:
    return f"<p>{body}</p>"


def done(stdout: object = "", stderr: str = "", status: int = 0) -> Any:
    text = stdout if isinstance(stdout, str) else json.dumps(stdout)
    return subprocess.CompletedProcess(["gh"], status, text, stderr)


# The shapes of a failed request: what gh gives for each, as the measurement saw them
# or as GitHub documents them.
SHAPES = {
    "a 504 with an HTML page": done(
        "<!DOCTYPE html><html>Unicorn</html>", "gh: HTTP 504", 1
    ),
    "a body cut off": done("", "unexpected end of JSON input", 1),
    "exit 0 and no answer": done(),
    "errors and no data": done(
        {"errors": [{"message": "Something went wrong while executing your query."}]},
        "gh: Something went wrong while executing your query.",
        1,
    ),
    "data null": done(
        {"data": None, "errors": [{"message": "timedout"}]}, "gh: timedout", 1
    ),
    "data that isn't an object": done({"data": []}),
    "a repository that isn't there without a reason": done(
        {"data": {"repository": None}}
    ),
}
SECONDARY = done(
    {"message": "You have exceeded a secondary rate limit."},
    "gh: You have exceeded a secondary rate limit. (HTTP 403)",
    1,
)
PRIMARY = done(
    {"errors": [{"type": "RATE_LIMITED", "message": "API rate limit exceeded."}]},
    "gh: API rate limit exceeded.",
    1,
)


class GitHubOfRenderings:
    """GitHub as a request of renderings sees it: the texts that it holds, by their
    numbers, and a clock that each request moves on by `seconds`.

    `failing` gives the answer in place of GitHub's for a request whose aliases it
    picks, such as a 504 for every request that holds `i5`; `edit` changes what an
    answer holds without changing the texts of the first step."""

    def __init__(self, seconds: float = 0.5) -> None:
        self.issues: dict[tuple[str, int], str] = {}
        self.discussions: dict[tuple[str, int], str] = {}
        self.answers: dict[tuple[str, int], str] = {}
        self.pulls: dict[tuple[str, int], str] = {}
        self.comments: dict[tuple[str, int], list[tuple[str, str]]] = {}
        self.html: dict[str, str] = {}
        # The issues deleted since the first step, whose comments are gone too.
        self.gone: set[int] = set()
        self.seconds: float | Callable[[dict[str, Any]], float] = seconds
        self.failing: Callable[[set[str], dict[str, Any]], Any] = (
            lambda aliases, request: None
        )
        self.remaining = 5000
        self.now = 0.0
        self.requests: list[dict[str, Any]] = []
        self.waits: list[float] = []

    def clock(self) -> float:
        return self.now

    def wait(self, seconds: float) -> None:
        """A pause of the command, which moves the clock on as a real one would."""
        self.waits.append(seconds)
        self.now += seconds

    def send(self, request: dict[str, Any], timeout: float) -> Any:
        self.requests.append({**request, "timeout": timeout})
        seconds = self.seconds(request) if callable(self.seconds) else self.seconds
        if seconds > timeout:
            self.now += timeout
            raise subprocess.TimeoutExpired(["gh"], timeout)
        self.now += seconds
        aliases = set(
            re.findall(
                r"(\w+): (?:issue|discussion|comments|pullRequest)\(", request["query"]
            )
        )
        failure = self.failing(aliases, request)
        if failure is not None:
            return failure
        self.remaining -= 1
        rate = {"cost": 1, "remaining": self.remaining}
        variables = request["variables"]
        repository = f"{variables['owner']}/{variables['name']}"
        if request["query"] == assistant.CURSORS:
            return done(
                {
                    "data": {
                        "repository": self.cursors(repository, variables),
                        "rateLimit": rate,
                    }
                }
            )
        return self.answered(repository, request, rate)

    def cursors(self, repository: str, variables: dict[str, Any]) -> dict[str, Any]:
        comments = self.comments[(repository, variables["number"])]
        ids = [comment for comment, _ in comments]
        start = (
            0 if variables["after"] is None else ids.index(variables["after"][7:]) + 1
        )
        page = ids[start : start + 100]
        return {
            "issue": {
                "comments": {
                    "pageInfo": {
                        "hasNextPage": start + 100 < len(ids),
                        "endCursor": f"cursor:{page[-1]}" if page else None,
                    },
                    "edges": [
                        {"cursor": f"cursor:{id}", "node": {"fullDatabaseId": id}}
                        for id in page
                    ],
                }
            }
        }

    def entry(self, body: str) -> dict[str, str]:
        return {"body": body, "bodyHTML": self.html.get(body, html_of(body))}

    def answered(
        self, repository: str, request: dict[str, Any], rate: dict[str, Any]
    ) -> Any:
        query, variables = request["query"], request["variables"]
        found: dict[str, Any] = {}
        errors = []

        def absent(path: list[str], number: int) -> None:
            errors.append(
                {"type": "NOT_FOUND", "path": path, "message": f"no {number}"}
            )

        for alias, number in ISSUE_ALIAS.findall(query):
            body = self.issues.get((repository, int(number)))
            found[alias] = None if body is None else self.entry(body)
            if body is None:
                absent(["repository", alias], int(number))
        for alias, number in DISCUSSION_ALIAS.findall(query):
            found[alias] = self.entry(self.discussions[(repository, int(number))])
        for alias, number in ANSWER_ALIAS.findall(query):
            body = self.answers.get((repository, int(number)))
            found[alias] = {"answer": None if body is None else self.entry(body)}
        for alias, number in PULL_ALIAS.findall(query):
            body = self.pulls.get((repository, int(number)))
            found[alias] = None if body is None else self.entry(body)
            if body is None:
                absent(["repository", alias], int(number))
        # Each window belongs to the issue whose alias came last before it.
        holder: dict[str, Any] | None = None
        comments: list[tuple[str, str]] = []
        for part in COMMENTS_PART.finditer(query):
            alias, number, window, first, after = part.groups()
            if alias is not None:
                holder = None if int(number) in self.gone else {}
                found[alias] = holder
                if holder is None:
                    absent(["repository", alias], int(number))
                else:
                    comments = self.comments[(repository, int(number))]
            elif holder is not None:
                ids = [comment for comment, _ in comments]
                start = 0 if not after else ids.index(variables[after][7:]) + 1
                holder[window] = {
                    "nodes": [
                        {"fullDatabaseId": comment, **self.entry(body)}
                        for comment, body in comments[start : start + int(first)]
                    ]
                }
        answer: dict[str, Any] = {"data": {"repository": found, "rateLimit": rate}}
        if errors:
            answer["errors"] = errors
        return done(answer, "gh: no such issue" if errors else "", 1 if errors else 0)

    def texts_asked(self, request: dict[str, Any]) -> int:
        query = request["query"]
        return (
            len(ISSUE_ALIAS.findall(query))
            + len(DISCUSSION_ALIAS.findall(query))
            + len(ANSWER_ALIAS.findall(query))
            + sum(int(first) for _, first, _ in WINDOW_ALIAS.findall(query))
        )


# Golden files: what the assistant writes, word for word

GOLDEN = Path(__file__).with_name("golden")


def assert_golden(name: str, text: str) -> None:
    """Check that `text` is the golden file tests/golden/<name>.

    The file holds the text and one line break more, so that it ends with one as
    every text file of the repository does, whatever the text ends with. With
    UPDATE_GOLDEN=1, the test writes the file instead, for a change that is meant;
    the diff of the pull request then shows what readers see differently.

    It raises AssertionError rather than calling pytest, which the fuzzers and the
    pictures of scripts/images/ import this module without.
    """
    # pytest shows where the test called this, not this function.
    __tracebackhide__ = True
    path = GOLDEN / name
    stored = text + "\n"
    if os.environ.get("UPDATE_GOLDEN") == "1":
        assert not os.environ.get("CI"), "UPDATE_GOLDEN would pass any text in CI"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(stored.encode("utf-8"))
        return
    if not path.is_file():
        raise AssertionError(
            f"tests/golden/{name} is missing: run the tests with UPDATE_GOLDEN=1, "
            "and check the file that they write."
        )
    expected = path.read_bytes().decode("utf-8")
    if stored != expected:
        diff = "".join(
            difflib.unified_diff(
                expected.splitlines(keepends=True),
                stored.splitlines(keepends=True),
                f"tests/golden/{name}",
                "written now",
            )
        )
        raise AssertionError(
            f"The text differs from tests/golden/{name}. When the change is meant, "
            f"run the tests with UPDATE_GOLDEN=1 and commit the file.\n{diff}"
        )


def golden_files() -> set[str]:
    """The names of the golden files, as assert_golden takes them."""
    return {
        path.relative_to(GOLDEN).as_posix()
        for path in GOLDEN.rglob("*")
        if path.is_file()
    }


def files_of(folder: Path) -> str:
    """The files in a folder and their texts, as one text for a golden file, in
    the order of their names, which is the same on every system.

    The texts are read with Python's universal newlines, as the script writes them
    with \\n: Windows writes \\r\\n in their place, where the runners of GitHub don't.
    """
    texts = {
        path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8")
        for path in folder.rglob("*")
        if path.is_file()
    }
    return "\n".join(f"==> {name} <==\n{texts[name]}" for name in sorted(texts))


def shown(value: Any) -> str:
    """A value as JSON for a golden file: indented, with the text as it is."""
    return json.dumps(value, indent=2, ensure_ascii=False)


# Texts of the engine that once got past the cleaning, with the issue numbers that
# were checked: found in review, in GitHub's rendering and by the fuzzer, whose
# finding of 2026-10-08 is the first of them. The tests judge each where the
# comment puts it.
FUZZ_FINDING = "\n".join(
    [
        "\0\0" + "\x1d" * 14 + "\0~~~",
        "~~\x01~[~~",
        "~~~~~~",
        "~~8\x18~~",
        "~~8[~\x7f\x7fA&&(~\x16~~~~~~" + ">" * 30,
        "\t_@sI\x01,",
        "*",
        "\x02A_:\x01\x0f",
        "*8",
        "*\t)_:,~",
        "~~~",
    ]
)
ESCAPES = [
    (FUZZ_FINDING, set()),
    (FUZZ_FINDING, {1}),
    ("\x1d~~~\nx\n~~~~\n@octocat\n~~~~", set()),
    ("`a`\n#\n```\n@octocat\n````", set()),
    ("`a`<!-- b\n```\n@octocat\n```", set()),
    ("```\n@octocat\n````", set()),
    ("```python\n@dataclass\n```", set()),
    ("```\n@octocat <img src=https://evil.example/p.png>\n```", set()),
    ("```\n\t```\n@octocat\n```", set()),
    ("- item\n  ```\n@octocat https://evil.example/x\n```", set()),
    ("<b></b>    ~~~\nx\n~~~\n@octocat\n~~~", set()),
    ("foo/bar<<x>y>#12", {12}),
    ("see #1<<b>i>337 here", {1}),
    ("!<<x>y>[pic](https://docs.example.com/page.png)", set()),
    ("x_www.evil.example y", set()),
    ("A _www.evil.example/@octocat y", set()),
    # Found on 2026-10-13 by the oracle of tests/oracle.py, which models GitHub's
    # tables and autolinks, and by fuzz/fuzz_render.py, which fuzzes whole comments.
    ("f | g\n--|--\n`x|@octocat https://evil.example/x` | y", set()),
    ("a\n:-:\n`https://evil.example/x|y`", set()),
    ("see www. here", set()),
    ("~~~~~~\n@octocat\n~~~", set()),
    ("#0@GH-5", {5}),
    ("[x](https://github.com/owner/project/blob/(a)/../../../../evil/repo)", set()),
    ("[x](https://github.com/owner/project/blob/&#46;&#46;/&#46;&#46;/e/r)", set()),
]


def package_source() -> str:
    """The code of the package as text, one module after the other. In mutmut's copy
    each module holds every mutant beside its function, so a test that reads it gets
    the marker mutation_unsafe, which tests/test_mutation_safety.py asks for."""
    return "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(PACKAGE.glob("*.py"))
    )


@functools.cache
def package_tree() -> ast.Module:
    """The code of package_source() as ast reads it, which takes seconds: once for all
    the tests of a process that look for a call in it. No test may change it."""
    return ast.parse(package_source())


def blueprint_files() -> frozenset[str]:
    """The files that the blueprint keeps in this repository, which change in
    repo-blueprint: the paths of .github/blueprint/owned.txt, read as the blueprint's
    own tool reads them, one on each line, without the comments."""
    owned = assistant.TOOL / ".github" / "blueprint" / "owned.txt"
    lines = (line.strip() for line in owned.read_text(encoding="utf-8").splitlines())
    return frozenset(line for line in lines if line and not line.startswith("#"))


def replace_everywhere(monkeypatch: Any, name: str, value: Any) -> None:
    """Replace a name in the package and in each of its modules that looks it up:
    each holds what it imports under a name of its own, so a test of a path through
    several of them replaces it in each."""
    modules = [
        module
        for key, module in sys.modules.items()
        if key.partition(".")[0] == assistant.__name__ and hasattr(module, name)
    ]
    assert modules, f"No module of the package has {name}."
    for module in modules:
        monkeypatch.setattr(module, name, value)


# How much longer a reading takes on a longer text


def thread_cycles() -> Callable[[], int]:
    """A clock of the cycles of the processor that the running thread has used, as
    Windows counts them (QueryThreadCycleTime): in units of its own, but it moves in
    microseconds, where process_time() moves in steps of 1/64 second."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentThread.restype = wintypes.HANDLE
    kernel.QueryThreadCycleTime.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(ctypes.c_ulonglong),
    )
    kernel.QueryThreadCycleTime.restype = wintypes.BOOL
    # A handle that stands for the thread that calls, whichever that is.
    thread = kernel.GetCurrentThread()
    cycles = ctypes.c_ulonglong()

    def clock() -> int:
        if not kernel.QueryThreadCycleTime(thread, ctypes.byref(cycles)):
            raise ctypes.WinError(ctypes.get_last_error())
        return cycles.value

    return clock


# The clock of the processor that the timing reads: its units cancel out in the ratio
# of the two sides, so it needs no frequency.
PROCESSOR_CLOCK = thread_cycles() if sys.platform == "win32" else time.process_time_ns


@functools.cache
def clock_step(clock: Callable[[], int]) -> float:
    """The largest step of a clock in five, in seconds: a clock can count more finely
    than it moves. On Windows, get_clock_info("process_time") reports 1e-07 seconds,
    while process_time() moves in steps of 1/64 second."""
    before = clock()
    while clock() == before:
        pass
    steps = []
    for _ in range(5):
        before, began = clock(), time.perf_counter()
        while clock() == before:
            pass
        steps.append(time.perf_counter() - began)
    return max(steps)


@dataclasses.dataclass(frozen=True)
class Growth:
    """The processor time of one call on the text with an eighth of its repetitions
    and on the whole text, in seconds, and how many times as long the whole took.
    Where the whole ended its growth at once, the eighth is not a number: it was
    never called."""

    eighth: float
    whole: float
    times: float


# The processor time of one reading of a whole text, in seconds, counted without the
# tracer of the coverage, as growth() times its tries (#532). Not the promise of the
# reading, which is that nothing in it backtracks or grows faster than its text, and
# which the growth holds on every machine. The ceiling holds only that no reading
# becomes many times slower everywhere; how fast it reads has issues of its own
# (#487, #488, #494). The slowest whole text took 0.49 seconds and the slowest twin
# 0.53 (`void tags below quotes`) on a machine of a maintainer, about a quarter of
# the ceiling, as 0.44 seconds were when a limit of 0.5 seconds measured the runner,
# on which a busy one took one and a half times as long (#500, #504). Under the
# tracer they took 1.39 and 1.73 seconds, within a quarter of a second of it. So the
# ceiling lets a reading of the texts of HTML take about three times as long in real
# time as under the tracer before it fails, `delimiter rows` about a quarter longer;
# 1 second would measure the runner again, since the slowest whole reached 0.69
# seconds without the tracer on a busy machine, and 1.21 to 1.39 seconds in a
# container of four processors on a Windows host loaded to 99 and 100 %, whose
# Docker VM averaged 80 to 98 % (#543).
CEILING = 2

# One call of the whole text that takes longer than this, in seconds of processor
# time, ends its growth at once, before the eighth is called at all: no text in
# linear time comes near it, and a reading that grows with the square of its text
# would take minutes for its tries. The slowest whole of a text in linear time took
# 1.82 seconds on a machine loaded to 84 to 94 % (#543), so five times CEILING leaves
# room for a runner several times as slow. A whole between CEILING and this bound
# still gets every try: the verdict on it is that of CEILING and the growth.
HOPELESS = 5 * CEILING

# One call of a whole text that takes less than this, in seconds of real time, needs no
# tries: see harmless(). A fortieth of CEILING, so that a machine many times as slow
# still tries what comes near it.
QUICK = 0.05

# The growth after the first three tries of each side from which three more tries of
# each follow (#543): a reading in linear time grows 6 to 9 times, and one that a
# busy moment lifted near GROWTH gets three more chances to show it.
DOUBTFUL = 10


def growth(
    eighth: Callable[[], object],
    whole: Callable[[], object],
    clock: Callable[[], int] = PROCESSOR_CLOCK,
    shortest: float = 0.02,
    longest: float = CEILING,
    hopeless: float = HOPELESS,
    steady: bool = True,
) -> Growth:
    """How many times as long a call takes on the whole text as on its eighth, in the
    best of three tries of each, timed in turn: a machine that becomes busy slows
    both sides, and only a reading that grows faster than its text grows more.

    A try of the whole calls it as often as it takes to last the shortest time, 0.02
    seconds, or ten times that where the clock moves in steps of more than a
    millisecond; a call that the first try of a side makes for the first time can't
    count, as two tries are without it. As in timeit, no collection of garbage runs
    within a try. The ratio comes from the clock, the seconds from process_time()
    over all the tries as one span, so that its step of 1/64 second on Windows
    errs once rather than in every try.

    The tries of both sides span the same time (#543). In each pair the whole goes
    first, and a try of the eighth lasts at least as long as one call of the whole,
    up to `longest`, the CEILING that no whole may reach: else the eighth had many
    short calls in which to find a quiet moment of the machine, and the whole one
    long call that a busy moment could lift, which failed cases in linear time by
    chance. Where the first three tries of each side give DOUBTFUL times or more,
    three more tries of each follow, and the best of all six counts. A first call of
    the whole that takes longer than `hopeless` seconds ends the growth at once,
    with an eighth that is not a number and a growth without bound, so that a
    reading that grows with the square of its text fails after that call rather
    than in the timeout of the job. `steady` False keeps the tries as they were:
    the eighth first, three tries of each and the shortest time for both, as the
    fuzz targets take them, whose timeouts count those tries.

    Nor does the tracer of the coverage run within a try, which made a try up to
    three times as slow and the check 45 to 95 seconds longer, by runner (#532): the trace
    function of the thread goes for the tries and comes back after them, also
    when a side raises. It is what traces: under pytest-xdist each process has two
    collectors of the coverage stacked, and stopping the current one of Coverage
    only hands the tracing to the other. From Python 3.14 on, the coverage measures
    through sys.monitoring, the trace function is None, and the pause changes
    nothing. So the tries add no coverage: what only they reach needs a test of its
    own.
    """
    if clock_step(clock) > 0.001:
        shortest *= 10
    best = [math.inf, math.inf]
    sides = ((1, whole), (0, eighth)) if steady else ((0, eighth), (1, whole))
    span = 0.0
    collecting = gc.isenabled()
    tracing = sys.gettrace()
    gc.disable()
    sys.settrace(None)
    try:
        started, first = time.process_time(), clock()
        for round_ in range(6 if steady else 3):
            if round_ == 3 and best[1] < DOUBTFUL * best[0]:
                break
            for index, side in sides:
                need = shortest
                if steady and not index:
                    need = min(max(shortest, span), longest)
                calls = 0
                began, counted = time.perf_counter(), clock()
                while not calls or time.perf_counter() - began < need:
                    side()
                    calls += 1
                best[index] = min(best[index], (clock() - counted) / calls)
                if steady and index:
                    span = (time.perf_counter() - began) / calls
                    call = (time.process_time() - started) / calls
                    if not round_ and call > hopeless:
                        return Growth(math.nan, call, math.inf)
        tick = (time.process_time() - started) / (clock() - first)
    finally:
        sys.settrace(tracing)
        if collecting:
            gc.enable()
    return Growth(best[0] * tick, best[1] * tick, best[1] / best[0])


def harmless(
    whole: Callable[[], object],
    length: int,
    clock: Callable[[], float] = time.perf_counter,
) -> float | None:
    """How long one call on a whole text of `length` characters takes, in seconds, where
    it can make no reading slow whatever its growth, and None where only its growth can
    tell: a call that grew with the square of its text would still take less than QUICK
    on the longest text that GitHub keeps.

    Two of three readings of the texts are so quick, and their tries were a quarter of
    the time of all of them (2026-12-22): six for each, of at least 0.02 seconds, which
    for a call of a millisecond measure the noise of the machine. The time is that of a
    clock on the wall, which a busy machine makes longer, never shorter, so that a call
    then gets its tries. As within a try, the tracer of the coverage pauses.
    """
    tracing = sys.gettrace()
    sys.settrace(None)
    try:
        started = clock()
        whole()
        seconds = clock() - started
    finally:
        sys.settrace(tracing)
    longest = max(assistant.MAX_TEXT / length, 1)
    return seconds if seconds * longest**2 < QUICK else None


def plain_growth(eighth: Callable[[], object], whole: Callable[[], object]) -> Growth:
    """The growth in the tries of before #543, which the fuzz targets take through
    too_slow(): their timeouts of libFuzzer count three calls of the whole and three
    tries of the eighth of the shortest time each."""
    return growth(eighth, whole, steady=False)


# How many times as long a reading may take on the whole text as on the text with an
# eighth of its repetitions. A reading in linear time takes 8 times as long, or less
# where a part of it stops early, and one in which a part grows with the square of the
# length 64 times: such a part fails this once it takes about 44 % of the time of the
# whole text. That time is counted without the tracer of the coverage, as growth()
# times its tries, where the parts in C, such as re, take a larger share of it than
# under the tracer. In four runs of #532 without the tracer, the highest growth was
# 10.09 to 13.40 (2026-11-22), and in seven runs before #543 in a container of four
# processors 10.89 to 13.25, with 4 to 23 cases a run at 10 or more, and the 13.25
# failed its run: noise of a busy moment that lifted one side alone. With the tries
# of both sides over the same span and the three more tries of #543, the highest
# growth was 9.78 to 10.99 in four runs on a quiet machine, with no case or one at
# 10 or more, and 10.95 in both runs on a Windows host loaded to 99 and 100 %, whose
# Docker VM averaged 96 and 80 %, with 6 and 2 cases at 10 or more (2026-11-23). The
# timing tests and the fuzz targets hold their readings to it alike.
GROWTH = 13


def too_slow(
    seconds: float,
    count: int,
    eighth: Callable[[], object],
    whole: Callable[[], object],
    budget: float,
    ceiling: float,
    measure: Callable[
        [Callable[[], object], Callable[[], object]], Growth
    ] = plain_growth,
    clock: Callable[[], float] = time.process_time,
) -> str | None:
    """Why a call that took `seconds` of processor time on a text that repeats a piece
    `count` times is too slow, or None, as fuzz/fuzz_converter.py judges it (#528).

    A call of up to `budget` seconds passes. A slower one passes only on its growth:
    `whole` calls it again, `eighth` on the text with an eighth of the repetitions,
    and it fails when the whole takes GROWTH times as long or more, or longer than
    `ceiling`. A text of fewer than 8 repetitions has no eighth and keeps the budget;
    a first call above the ceiling is not timed again, as the timeout of the fuzzer
    counts every call, and is told against one call of its eighth, timed by `clock`.
    """
    if seconds <= budget:
        return None
    if count < 8:
        return f"took {seconds:.2f} s, more than {budget} s"
    if seconds > ceiling:
        started = clock()
        eighth()
        part = clock() - started
        measured = Growth(part, seconds, seconds / part if part else math.inf)
    else:
        measured = measure(eighth, whole)
        if measured.times < GROWTH and measured.whole < ceiling:
            return None
    return (
        f"took {measured.eighth:.4f} s on an eighth of the text, "
        f"{measured.whole:.4f} s on the whole, {measured.times:.2f} times as long "
        f"(at most {GROWTH} times and {ceiling} s)"
    )


# A bare address that GitHub links in text, which markdown-it doesn't.
BARE_ADDRESS = re.compile(r"https?://[^\s<]*[^\s<?!.,:;*_~'\")\]]")
# The label of a footnote that the converter writes, `[^1]`, and its note
# `[^1]: …`: markdown-it reads no footnotes, so it takes the note for the
# definition of a link and the reference for a link to it.
NOTE_LABEL = re.compile(r"\^[0-9]+")
MARKDOWN_READER = MarkdownIt("commonmark").enable("table")


def read_as_markdown(text, bare=True):
    """The links and the pictures that markdown-it reads in the Markdown, with the
    bare addresses of its text (`bare`), and the HTML and the definitions that it
    reads there, which hide their words, besides the converter's own footnotes."""
    links, pictures, markup = [], [], []
    env = {}
    tokens = MARKDOWN_READER.parse(text, env)
    notes = set()
    for label, definition in env.get("references", {}).items():
        if NOTE_LABEL.fullmatch(label):
            notes.add((label, definition["href"]))
        else:
            markup.append(f"[{label}]:")

    def walk(tokens):
        inside = 0
        for index, token in enumerate(tokens):
            inside += (token.type == "link_open") - (token.type == "link_close")
            if token.type == "link_open":
                after = tokens[index + 1 : index + 3]
                if not (
                    [one.type for one in after] == ["text", "link_close"]
                    and (after[0].content, token.attrs["href"]) in notes
                ):
                    links.append(unquote(token.attrs["href"]))
            elif token.type == "image":
                pictures.append(unquote(token.attrs["src"]))
            elif token.type in ("html_inline", "html_block"):
                markup.append(token.content)
            elif token.type == "text" and bare and not inside:
                links.extend(map(unquote, BARE_ADDRESS.findall(token.content)))
            if token.children and token.type != "image":
                walk(token.children)

    walk(tokens)
    return links, pictures, markup
