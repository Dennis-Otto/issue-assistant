"""evaluate: replaying the first analysis of closed issues, as each was when it was
opened, and how often its labels, duplicates and questions match the maintainers'.

No test reaches an engine: the engine is a fake that reads the context folder, as
the engine's command line would, and answers by what it finds there.
"""

import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import types
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import issue_assistant as assistant
from support import (
    BOX_TICKED,
    BOX_TICKED_HTML,
    BUG_BODY,
    OPT_OUT_RENDERED,
    REPOSITORY,
    SHAPES,
    FakeGitHub,
    at,
    done,
    make_answer,
    make_comment,
    make_discussion,
    make_issue,
    run_main,
)

ROOT = Path(__file__).resolve().parents[1]
MARKED = assistant.render_marker("analysis", lang="en", questions=0)


def closed(number, days_ago, labels=("bug",), **extra):
    """An issue opened `days_ago` and closed a day later."""
    return make_issue(
        number,
        labels=labels,
        state="closed",
        days_ago=days_ago,
        closed_at=at(days_ago - 1),
        state_reason="completed",
        **extra,
    )


def labeled(name, days_ago, actor="owner", kind="labeled"):
    user = {"login": actor, "type": "Bot" if actor.endswith("[bot]") else "User"}
    return {
        "event": kind,
        "label": {"name": name},
        "actor": user,
        "created_at": at(days_ago),
    }


def sample(number=20, original=None, asked=False, **labels):
    """A sample with the labels of each group that people chose, by group."""
    issue = closed(number, 30)
    return assistant.Sample(
        issue,
        assistant.created(issue) + assistant.OPENING,
        issue | {"state": "open"},
        {group: frozenset(labels.get(group, ())) for group in assistant.SCORED_GROUPS},
        original,
        asked,
    )


def outcome(chosen, *, duplicates=(), asks=False, cost=None, **labels):
    """An outcome whose first duplicate named with high confidence is the sure one."""
    return assistant.Outcome(
        chosen,
        {group: frozenset(labels.get(group, ())) for group in assistant.SCORED_GROUPS},
        tuple(number for number, _ in duplicates),
        next((number for number, sure in duplicates if sure == "high"), None),
        asks,
        cost,
    )


@pytest.fixture
def github(config):
    """A repository with closed issues of every sort that evaluate meets, the
    newest first:

    - #26, opened by a bot;
    - #25, analyzed by the assistant;
    - #24, with no label of a scored group;
    - #23, whose only label of a type a bot added;
    - #22, a duplicate of #7, which is older;
    - #21, a duplicate of #27, which is newer, and labelled by people;
    - #20, of the cards, with the label bug of its form, which no maintainer
      chose, and a question of a maintainer, opened 30 days ago;
    - and #7, open, opened 40 days ago.
    """
    issues = [
        closed(26, 2, author="renovate[bot]"),
        closed(25, 3),
        closed(24, 4, labels=("needs-info",)),
        closed(23, 5, labels=("enhancement",)),
        closed(22, 10, labels=("bug", "duplicate"), original=7),
        closed(21, 12, labels=("question",), original=27),
        closed(20, 30, labels=("bug", "area: cards")),
        make_issue(7, days_ago=40, labels=("bug",)),
        make_issue(27, days_ago=1, labels=("bug",)),
    ]
    fake = FakeGitHub(config, *issues)
    fake.comment_store = {
        25: [make_comment(1, "bot", f"{MARKED}\nAn analysis", 2.9)],
        20: [
            make_comment(2, "reporter", "It still fails?", 29.9),
            make_comment(3, "owner", "Which version do you run?", 29.5, "OWNER"),
        ],
    }
    fake.event_store = {
        23: [labeled("enhancement", 4.9, "github-actions[bot]")],
        21: [labeled("question", 11.5)],
        20: [
            # The label of its form, which GitHub records as added by the reporter.
            labeled("bug", 30, "reporter"),
            labeled("area: cards", 29.4),
            labeled("area: games", 29.4),
            labeled("area: games", 29.3, kind="unlabeled"),
            {"event": "closed", "actor": {"login": "owner"}, "created_at": at(29)},
        ],
    }
    return fake


# The closed issues


def test_closed_issues_come_the_newest_first_with_the_original_of_a_duplicate(
    config, github
):
    found = list(github.closed_issues())
    assert [issue["number"] for issue in found] == [26, 25, 24, 23, 22, 21, 20]
    by_number = {issue["number"]: issue for issue in found}
    assert by_number[22]["duplicate_of"] == {"number": 7, "created_at": at(40)}
    assert by_number[21]["duplicate_of"] == {"number": 27, "created_at": at(1)}
    assert by_number[20]["duplicate_of"] is None
    assert by_number[26]["user"] == {"login": "renovate[bot]", "type": "Bot"}
    assert by_number[20] == {
        key: value
        for key, value in closed(20, 30, labels=("bug", "area: cards")).items()
        if key
        in {
            "number",
            "title",
            "body",
            "user",
            "author_association",
            "state",
            "state_reason",
            "labels",
            "created_at",
            "closed_at",
        }
    } | {"duplicate_of": None}


def test_closed_issues_come_a_page_at_a_time_up_to_their_limit(monkeypatch, config):
    github = FakeGitHub(
        config, *(closed(number, 300 - number) for number in range(1, 251))
    )
    pages = iter(github.closed_issues())
    # The first page only, as long as no more is read.
    next(pages)
    assert github.issue_pages["EVALUATED"] == 1
    assert len(list(pages)) == 249 and github.issue_pages["EVALUATED"] == 3
    monkeypatch.setattr(assistant.issue_reads, "EVALUATION_PAGES", 2)
    assert len(list(github.closed_issues())) == 200


def node(**changes):
    return {
        "number": 12,
        "title": "The live card stays empty",
        "body": "After a throw.",
        "createdAt": at(10),
        "closedAt": at(9),
        "stateReason": "DUPLICATE",
        "authorAssociation": "NONE",
        "author": {"__typename": "User", "login": "reporter"},
        "labels": {"nodes": [{"name": "bug"}]},
        "duplicateOf": None,
        "timelineItems": {"nodes": []},
    } | changes


def original(number, repository=REPOSITORY):
    return {
        "number": number,
        "createdAt": at(20),
        "repository": {"nameWithOwner": repository},
    }


@pytest.mark.parametrize(
    ("changes", "found"),
    [
        ({"duplicateOf": original(7)}, 7),
        # Closed as a duplicate of one, and marked as one of another before.
        (
            {
                "duplicateOf": original(7),
                "timelineItems": {"nodes": [{"canonical": original(5)}]},
            },
            7,
        ),
        ({"timelineItems": {"nodes": [{"canonical": original(5)}]}}, 5),
        # Unmarked again, or marked as one of a pull request.
        ({"timelineItems": {"nodes": [{}]}}, None),
        ({"timelineItems": {"nodes": [{"canonical": {}}]}}, None),
        ({"duplicateOf": original(7, "someone/else")}, None),
        ({}, None),
    ],
)
def test_the_original_of_a_duplicate_is_an_issue_of_this_repository(
    config, changes, found
):
    github = FakeGitHub(config)
    issue = assistant.closed_as_rest(node(**changes), github.owns)
    assert (issue["duplicate_of"] or {}).get("number") == found


def test_a_closed_issue_of_a_deleted_account_or_a_bot_without_labels(config):
    github = FakeGitHub(config)
    ghost = assistant.closed_as_rest(
        node(author=None, labels=None, stateReason=None), github.owns
    )
    assert ghost["user"] == {"login": "ghost", "type": "User"}
    assert (ghost["labels"], ghost["state_reason"]) == ([], None)
    bot = assistant.closed_as_rest(
        node(author={"__typename": "Bot", "login": "renovate"}), github.owns
    )
    assert bot["user"] == {"login": "renovate[bot]", "type": "Bot"}
    assert bot["state_reason"] == "duplicate"


# The samples


def test_the_samples_are_the_newest_closed_issues_that_people_decided(config, github):
    samples, left_out = assistant.choose_samples(github, config, 10)
    # Each issue that it left out, by why: #26 of a bot, #25 analyzed, #24 with no
    # label of a scored group, and #23, whose only label of a type a bot added.
    assert left_out == {"bot": 1, "analyzed": 1, "undecided": 1, "not by people": 1}
    assert [item.number for item in samples] == [22, 21, 20]
    duplicate, newer, bug = samples
    assert duplicate.original == 7
    # The original of #21 is newer, so its replay can't find it.
    assert newer.original is None
    assert newer.labels["type"] == {"question"}
    # The label of its form is no decision of the maintainers: the replay sees it.
    assert bug.labels == {
        "type": set(),
        "area": {"area: cards"},
        "topic": set(),
        "priority": set(),
    }
    assert bug.moment == assistant.moment(at(30)) + timedelta(minutes=1)
    # As it was a minute after it was opened: open, with the label of its form.
    assert bug.then["state"] == "open" and bug.then["closed_at"] is None
    assert bug.then["state_reason"] is None
    assert bug.then["labels"] == [{"name": "bug"}]
    # Nor was it a duplicate then.
    assert duplicate.then["duplicate_of"] is None
    assert bug.issue["state"] == "closed"
    # The maintainer's first comment asked a question.
    assert bug.asked and not duplicate.asked


def test_the_samples_stop_at_their_number(config, github):
    samples, left_out = assistant.choose_samples(github, config, 1)
    assert [item.number for item in samples] == [22]
    assert left_out.total() == 4


def test_an_issue_whose_only_label_came_with_its_form_is_no_sample(config):
    issue = closed(30, 8, labels=("bug",))
    github = FakeGitHub(config, issue)
    github.event_store = {30: [labeled("bug", 8, "reporter")]}
    assert assistant.choose_samples(github, config, 1) == ([], {"not by people": 1})


def test_the_labels_that_a_maintainer_chose_as_they_opened_their_own_issue_count(
    config,
):
    """A maintainer, or their coding agent, who opens an issue with its labels, such
    as with `gh issue create --label`, decided them: the replay doesn't see them,
    and they count. The labels of the form that a maintainer opened an issue with
    still count for nothing, since the form chose them."""
    own = {"author": "owner", "association": "OWNER"}
    github = FakeGitHub(
        config,
        closed(32, 6, labels=("bug", "area: cards"), body="It stays empty.", **own),
        closed(
            31, 7, labels=("bug", "needs-triage", "area: cards"), body=BUG_BODY, **own
        ),
        closed(30, 8, labels=("bug", "needs-triage"), body=BUG_BODY, **own),
    )
    github.event_store = {
        32: [labeled("bug", 6), labeled("area: cards", 6)],
        31: [labeled("bug", 7), labeled("needs-triage", 7), labeled("area: cards", 7)],
        30: [labeled("bug", 8), labeled("needs-triage", 8)],
    }
    samples, left_out = assistant.choose_samples(github, config, 3)
    # Only the labels of its form, bug and needs-triage of the bug report.
    assert left_out == {"not by people": 1}
    typed, formed = samples
    assert typed.labels == {
        "type": {"bug"},
        "area": {"area: cards"},
        "topic": set(),
        "priority": set(),
    }
    assert typed.then["labels"] == []
    assert formed.labels == {
        "type": set(),
        "area": {"area: cards"},
        "topic": set(),
        "priority": set(),
    }
    assert formed.then["labels"] == [{"name": "bug"}, {"name": "needs-triage"}]
    # No maintainer asks their own issue for more information.
    assert typed.asked is None
    assert formed.asked is None


@pytest.mark.parametrize(
    ("association", "form", "chosen"),
    [
        # A maintainer chooses the labels of their own issue, but those of its form.
        ("OWNER", frozenset(), {"bug", "area: cards", "question"}),
        ("MEMBER", frozenset({"bug"}), {"area: cards", "question"}),
        # A reporter who may not triage the issue adds only those of its form.
        ("NONE", frozenset(), {"question"}),
    ],
)
def test_the_labels_that_people_chose_by_the_moment(association, form, chosen):
    issue = make_issue(
        association=association,
        labels=("bug", "area: cards", "area: games", "question", "documentation"),
        days_ago=10,
    )
    when = assistant.moment(at(10)) + assistant.OPENING
    events = [
        labeled("bug", 10, "reporter"),
        labeled("area: cards", 10, "reporter"),
        # From a bot, such as the one that routes the area of the form, and from
        # someone else in the first minute.
        labeled("area: games", 10, "github-actions[bot]"),
        labeled("question", 9.9999, "owner"),
        # Removed by the moment, so the issue didn't have it then.
        labeled("enhancement", 10, "reporter"),
        labeled("enhancement", 9.9999, "reporter", "unlabeled"),
        # A bot added it then, and what a person did later doesn't change that.
        labeled("documentation", 10, "github-actions[bot]"),
        labeled("documentation", 9, "owner", "unlabeled"),
        labeled("documentation", 8, "owner"),
    ]
    assert assistant.chosen_then(issue, events, when, form) == chosen


def test_the_forms_of_the_checkout_by_the_heading_that_their_issues_begin_with(
    root, config
):
    forms = root / ".github" / "ISSUE_TEMPLATE"
    files = {
        "feature.yml": (
            "labels: enhancement, accessibility\nbody:\n  - type: markdown\n"
            "    attributes: {value: Thanks}\n  - type: textarea\n"
            "    attributes: {label: ' What would help? '}\n"
        ),
        # A second form whose first field has the same label adds its own.
        "idea.yaml": (
            "labels: [question]\nbody:\n  - type: input\n    attributes:\n"
            "      label: What would help?\n"
        ),
        # No field that GitHub writes, a field without a label, no YAML and no form.
        "notes.yml": "body:\n  - type: markdown\n    attributes: {value: Text}\n",
        "unnamed.yml": "labels: [bug]\nbody:\n  - type: input\n    id: version\n",
        "broken.yml": "labels: [\n",
        "list.yml": "- bug\n",
    }
    for name, text in files.items():
        (forms / name).write_text(text, encoding="utf-8")
    assert assistant.issue_forms(config) == {
        "What happened?": {"bug", "needs-triage"},
        "What would help?": {"enhancement", "accessibility", "question"},
    }


def test_the_form_of_an_issue_is_the_one_whose_first_heading_begins_its_text():
    forms = {"What happened?": frozenset({"bug"})}
    issue = make_issue(body="\n### What happened? \r\n\nIt stays empty.")
    assert assistant.form_of(issue, forms) == {"bug"}
    # A text of its own, which names the heading later, begins with another one or
    # is empty.
    for body in ("It fails.\n\n### What happened?\n", "### Steps\n\n1. Run it", None):
        assert assistant.form_of(make_issue(body=body), forms) == set()


def test_an_issue_whose_reporter_keeps_the_ai_out_is_no_sample(config):
    issue = closed(30, 8, labels=("bug", "assistant-muted"), body=BOX_TICKED)
    github = FakeGitHub(config, issue)
    github.event_store = {30: [labeled("bug", 7)]}
    assert assistant.choose_samples(github, config, 1) == ([], {"kept out": 1})
    # After a /assistant unmute, a maintainer lets the AI read it.
    issue = closed(30, 8, labels=("bug",), body=BOX_TICKED)
    github = FakeGitHub(config, issue)
    github.event_store = {30: [labeled("bug", 7)]}
    (sample,), _ = assistant.choose_samples(github, config, 1)
    assert sample.issue["number"] == 30


@pytest.mark.parametrize(
    "reading", [assistant.READING_RENDERED, assistant.READING_CLEANED]
)
def test_evaluate_leaves_out_a_sample_whose_page_shows_the_box_ticked(config, reading):
    """On `rendered`, the box of a muted issue follows GitHub's rendering of its text,
    one request for them all; an issue that isn't muted needs none."""
    pages = {case["id"]: case for case in OPT_OUT_RENDERED}
    muted = ("bug", "assistant-muted")
    github = FakeGitHub(
        config,
        # The source without the box ticked and its page with it, and the reverse.
        closed(30, 8, muted, body=pages["x01"]["text"], body_html=pages["x01"]["html"]),
        closed(29, 9, muted, body=pages["x02"]["text"], body_html=pages["x02"]["html"]),
        closed(28, 10),
    )
    github.event_store = {number: [labeled("bug", 7)] for number in (28, 29, 30)}
    samples, left_out = assistant.choose_samples(github, config, 3, reading)
    rendered = reading == assistant.READING_RENDERED
    assert [sample.number for sample in samples] == [29 if rendered else 30, 28]
    assert left_out == {"kept out": 1}
    assert len(github.rendering.requests) == rendered


def test_the_labels_then_undo_each_change_after_the_moment():
    issue = make_issue(labels=("bug", "area: cards"))
    when = assistant.moment(at(10))
    events = [
        labeled("bug", 11),
        labeled("question", 10.5),
        # Removed after the moment, so it was there; added after, so it wasn't.
        labeled("question", 9, kind="unlabeled"),
        labeled("area: cards", 8),
        {"event": "renamed", "created_at": at(7)},
    ]
    assert assistant.labels_at(issue, events, when) == {"bug", "question"}


def test_a_label_counts_when_a_person_added_it_last_after_the_moment(config):
    issue = make_issue(
        labels=("bug", "question", "area: cards", "area: games", "needs-info", "P1")
    )
    when = assistant.moment(at(6))
    events = [
        # The labels of its form, which GitHub records as added by the reporter,
        # and one that no event added.
        labeled("bug", 6, "reporter"),
        labeled("area: cards", 5, "github-actions[bot]"),
        labeled("area: cards", 4, kind="unlabeled"),
        labeled("area: cards", 3),
        labeled("area: games", 2, "github-actions[bot]"),
        labeled("needs-info", 2, "owner"),
    ]
    assert assistant.labels_by_people(config, issue, events, when, set()) == {
        "type": set(),
        "area": {"area: cards"},
        "topic": set(),
        "priority": set(),
    }


def test_a_label_that_a_person_chose_by_the_moment_counts_until_it_changes(config):
    issue = make_issue(labels=("bug", "area: cards", "area: games"))
    when = assistant.moment(at(6))
    events = [
        labeled("bug", 6.5),
        # Of its form, which a person didn't choose.
        labeled("area: cards", 6.5, "reporter"),
        # Removed after the moment, and added again by a bot, which decided it.
        labeled("area: games", 6.5),
        labeled("area: games", 5, kind="unlabeled"),
        labeled("area: games", 4, "github-actions[bot]"),
    ]
    chosen = {"bug", "area: games"}
    assert assistant.labels_by_people(config, issue, events, when, chosen) == {
        "type": {"bug"},
        "area": set(),
        "topic": set(),
        "priority": set(),
    }


@pytest.mark.parametrize(
    ("comments", "events", "asked"),
    [
        ([make_comment(1, "owner", "Which version?", 5, "OWNER")], [], True),
        # The question is in code, or in a later comment than the first.
        ([make_comment(1, "owner", "Run `ls ?`", 5, "MEMBER")], [], False),
        (
            [
                make_comment(1, "owner", "Thanks.", 5, "COLLABORATOR"),
                make_comment(2, "owner", "And the version?", 4, "COLLABORATOR"),
            ],
            [],
            False,
        ),
        # The `?` of an address asks nothing, one after it does.
        (
            [
                make_comment(
                    1, "owner", "See https://e.com/?a=b (https://e.com/?c).", 5, "OWNER"
                )
            ],
            [],
            False,
        ),
        (
            [make_comment(1, "owner", "Is it https://e.com/?a=b?", 5, "OWNER")],
            [],
            True,
        ),
        # Not a maintainer, the reporter, a bot, or before the moment.
        ([make_comment(1, "someone", "Which version?", 5)], [], False),
        ([make_comment(1, "reporter", "Which version?", 5, "OWNER")], [], False),
        ([make_comment(1, "bot", "Which version?", 5, "MEMBER")], [], False),
        ([make_comment(1, "owner", "Which version?", 11, "OWNER")], [], False),
        ([], [labeled("needs-info", 5)], True),
        ([], [labeled("needs-info", 5, "github-actions[bot]")], False),
        ([], [labeled("needs-info", 11)], False),
        ([], [labeled("bug", 5)], False),
    ],
)
def test_the_maintainers_asked_with_their_first_comment_or_needs_info(
    comments, events, asked
):
    issue = make_issue(days_ago=10)
    when = assistant.moment(at(10))
    assert assistant.maintainers_asked(issue, comments, events, when) is asked


# GitHub as it was


def test_github_then_shows_only_what_existed_at_the_moment(config, github):
    bug = assistant.choose_samples(github, config, 3)[0][2]
    memo = {}
    then = assistant.Then(github, bug, memo)
    github.discussion_store = [
        {"number": 1, "createdAt": at(31), "answer": {"createdAt": at(29)}},
        {"number": 2, "createdAt": at(31), "answer": {"createdAt": at(31)}},
        {"number": 3, "createdAt": at(31), "answer": None},
        {"number": 4, "createdAt": at(29), "answer": None},
    ]
    github.release_store = [
        assistant_release("v1.0.0", 31),
        assistant_release("v1.1.0", 29),
    ]
    assert then.issue(20) == bug.then
    # Another issue, closed since, was open then; one closed before was closed.
    github.store[19] = closed(19, 40) | {
        "closed_at": at(29.5),
        "closed_by": {"login": "owner", "type": "User"},
    }
    github.store[18] = closed(18, 40)
    # One closed at the very moment of the replay was closed then.
    github.store[17] = closed(17, 40) | {"closed_at": assistant.stamp(bug.moment)}
    assert then.issue(18)["state"] == "closed"
    assert then.issue(17)["state"] == "closed"
    assert then.issue(19)["state"] == "open" and then.issue(19)["closed_at"] is None
    assert then.issue(19)["state_reason"] is None
    assert then.issue(19)["closed_by"] is None
    assert [comment["id"] for comment in then.comments(20)] == []
    github.comment_store[20].insert(0, make_comment(9, "reporter", "Early", 30))
    assert [comment["id"] for comment in then.comments(20)] == [9]
    assert [event["label"]["name"] for event in then.events(20)] == ["bug"]
    discussions = then.discussions(10)
    assert [item["number"] for item in discussions] == [1, 2, 3]
    # The answer came later.
    assert discussions[0]["answer"] is None and discussions[0]["isAnswered"] is False
    assert discussions[1]["answer"] == {"createdAt": at(31)}
    assert then.latest_release() == "v1.0.0"
    # The window of the issues and the discussions is read once for every replay.
    pages = dict(github.issue_pages)
    found = {item["number"]: item["state"] for item in then.recent_issues(100)}
    assert found == {7: "open", 17: "closed", 18: "closed", 19: "open", 20: "open"}
    assistant.Then(github, bug, memo).recent_issues(100)
    assert github.issue_pages["OPEN"] == pages.get("OPEN", 0) + 1
    assert github.discussion_pages == 1
    assistant.Then(github, bug, memo).discussions(10)
    assert github.discussion_pages == 1


def assistant_release(tag, days_ago):
    return {
        "tag_name": tag,
        "published_at": at(days_ago),
        "draft": False,
        "prerelease": False,
    }


def test_github_then_has_no_release_before_the_first(config, github):
    then = assistant.Then(github, sample(), {})
    assert then.latest_release() is None


def test_github_then_reads_reactions_comments_and_searches_of_then(config, github):
    bug = sample()
    then = assistant.Then(github, bug, {})
    github.reaction_store = {
        3: [
            {"content": "-1", "user": {"login": "owner"}, "created_at": at(31)},
            {"content": "+1", "user": {"login": "owner"}, "created_at": at(1)},
        ]
    }
    assert [item["content"] for item in then.reactions(3)] == ["-1"]
    github.comment_store[7] = [make_comment(5, "someone", "Old", 35)]
    assert [comment["id"] for comment in then.latest_comments(5)] == [5]
    words = ["live", "card"]
    query = f"repo:{REPOSITORY} is:issue ({' OR '.join(words)})"
    github.search_store[query] = [
        closed(5, 50) | {"closed_at": at(29)},
        closed(6, 10),
    ]
    found = then.search_issues(words)
    assert [(item["number"], item["state"]) for item in found] == [(5, "open")]
    # GitHub's search finds only the issues of then, so that no later one pushes
    # them out of its results.
    assert github.calls[-1] == (
        "SEARCH",
        f"{query} created:<={assistant.stamp(bug.moment)}",
        None,
    )
    # Any other read goes to GitHub as it is.
    assert then.may_push("owner")


def test_github_then_searches_related_repositories_as_they_were(config, github):
    then = assistant.Then(github, sample(), {})
    server = "owner/server"
    github.sibling_store[server] = FakeGitHub(config, repository=server)
    words = ["live", "card"]
    query = f"repo:{server} is:issue ({' OR '.join(words)})"
    github.sibling_store[server].search_store[query] = [closed(5, 50), closed(6, 10)]
    other = then.sibling(server)
    assert [item["number"] for item in other.search_issues(words)] == [5]
    assert then.sibling("owner/private") is None


def aliases_asked(rendering):
    """The aliases of each request of renderings, the comments of an issue by the
    alias of the issue and those of its windows."""
    return [
        re.findall(r"(\w+): (?:issue|discussion|comments)\(", request["query"])
        for request in rendering.requests
        if request["query"] != assistant.CURSORS
    ]


def test_then_passes_the_renderings_through(config, github):
    """Then gives the renderings of now for the texts that its reads gave, and keeps
    each in the memo of the replays, by repository, kind and number or comment id.
    It never asks again for a text that it holds with the same source, not even one
    whose request failed, whose reason it counts again; a comment that it holds
    stays in its place, so that the window of a newer one starts after it. The
    issue of the sample, a text of its task, goes first in a request of its own
    (#585). A related repository's renderings share the memo (#521)."""
    memo = {}
    then = assistant.Then(github, sample(), memo)
    github.store[7] |= {"body": "Seven", "body_html": "<p>Seven <em>now</em></p>"}

    def texts():
        issue, comments = github.store[20], github.comment_store[20]
        return assistant.issue_texts(
            REPOSITORY, issue, comments
        ) + assistant.other_texts(REPOSITORY, [github.store[7], github.store[21]])

    github.rendering.failing = lambda aliases, request: (
        SHAPES["a 504 with an HTML page"] if "i21" in aliases else None
    )
    limits = assistant.Limits(60.0)
    found = then.renderings(texts(), limits)
    held = memo[assistant.RENDERINGS_HELD]
    assert sorted(key[2:] for key in found.html) == [
        (7, ""),
        (20, ""),
        (20, "2"),
        (20, "3"),
    ]
    assert found.html[(REPOSITORY, "issue", 7, "")] == "<p>Seven <em>now</em></p>"
    assert found.reasons == {(REPOSITORY, "issue", 21, ""): assistant.FAILED}
    assert aliases_asked(github.rendering) == [
        ["i20"],
        ["i7", "i21", "c20", "w0"],
        ["c20", "w0"],
        ["i7", "i21"],
        ["i7"],
        ["i21"],
    ]
    assert (held.left.requests, held.left.failures) == (60 - 6, 10 - 3)
    # Within what is left of the budget, not the limits passed in: an edited issue,
    # and a new comment after the two that it holds.
    github.store[20]["body"] = "Edited"
    github.comment_store[20].append(make_comment(4, "someone", "Newer", 1))
    again = then.renderings(texts(), assistant.Limits(0.0))
    assert aliases_asked(github.rendering)[6:] == [["i20"], ["c20", "w0"]]
    asked = github.rendering.requests[-1]
    assert "comments(first: 1, after: $w0)" in asked["query"]
    assert asked["variables"]["w0"] == "cursor:3"
    # The issue, the cursors of the comments, then the request.
    assert again.requests == 3
    assert again.html == found.html | {
        (REPOSITORY, "issue", 20, ""): "<p>Edited</p>",
        (REPOSITORY, "comment", 20, "4"): "<p>Newer</p>",
    }
    assert again.fallbacks == {assistant.FAILED: 1}
    assert again.reasons == found.reasons
    # Held, all of them: nothing is asked for.
    first = len(github.rendering.requests)
    assert then.renderings(texts(), limits).html == again.html
    assert len(github.rendering.requests) == first
    # A related repository reads into the same memo.
    server = "owner/server"
    github.sibling_store[server] = FakeGitHub(config, closed(5, 50), repository=server)
    other = then.sibling(server)
    assert other.memo[assistant.RENDERINGS_HELD] is held
    text = assistant.other_texts(server, [github.sibling_store[server].store[5]])
    assert other.renderings(text, limits).requests == 1
    assert then.renderings(text, limits).requests == 0
    assert (server, "issue", 5, "") in held.held


# The replays


def test_the_questions_of_an_answer_are_those_that_apply_would_ask(config):
    asks = ["The version. ", " "]
    assert assistant.questions(make_answer(missing_information=asks), config) == [
        "The version."
    ]
    # labels.toml asks no questions for an enhancement, and none go to spam.
    for kind in ("enhancement", "spam"):
        answer = make_answer(kind=kind, missing_information=asks)
        assert assistant.questions(answer, config) == []


def test_the_duplicates_of_an_answer_are_those_that_the_analysis_keeps(config, github):
    then = assistant.Then(github, sample(), {})
    # Closed before the moment, and open but neither opened nor triaged by a
    # maintainer.
    github.store[19] = closed(19, 40)
    github.store[18] = make_issue(18, days_ago=35, labels=("needs-triage",))

    def named(number, confidence="high"):
        return {"number": number, "confidence": confidence, "reason": "Same."}

    answer = make_answer(
        duplicates=[
            # Newer than #20, its own number, and one that doesn't exist.
            named(27),
            named(20),
            named(99),
            named(19),
            named(18),
            named(7, "medium"),
            named(7),
        ]
    )
    assert assistant.named_duplicates(then, 20, answer) == ((19, 18, 7), None)
    answer = make_answer(duplicates=[named(19), named(7), named(18)])
    assert assistant.named_duplicates(then, 20, answer) == ((19, 7, 18), 7)


class FakeEngine:
    """The engine's command line: it reads the context folder, as the engine would,
    keeps what it read, and answers with the answer for the issue of issue.md."""

    def __init__(self, root, answers):
        self.folder = root / assistant.CONTEXT
        self.answers = answers
        self.read = {}

    def __call__(self):
        text = (self.folder / "issue.md").read_text("utf-8")
        number = int(re.search(r"#(\d+)", text)[1])
        self.read[number] = {
            name: (self.folder / name).read_text("utf-8")
            for name in ("issue.md", "issues.jsonl", "discussions.jsonl", "prompt.md")
        }
        answer = self.answers[number]
        if isinstance(answer, Exception):
            raise answer
        return assistant.Answered(
            answer if isinstance(answer, str) else json.dumps(answer), 0.25
        )


def test_each_replay_reads_the_issue_and_the_repository_as_they_were(
    root, config, github
):
    # #21 closed after #22 was opened.
    github.store[21]["closed_at"] = at(5)
    samples, _ = assistant.choose_samples(github, config, 3)
    engine = FakeEngine(
        root,
        {
            22: make_answer(
                duplicates=[{"number": 7, "confidence": "high", "reason": "Same."}]
            ),
            21: make_answer(kind="question", areas=[]),
            20: make_answer(missing_information=["The version."]),
        },
    )
    outcomes = assistant.replay(github, config, samples, engine)
    issue = engine.read[20]["issue.md"]
    assert "- State: open\n- Labels: bug\n" in issue
    # No comment of the maintainers yet, and none of the issues opened since.
    assert "Which version" not in issue and "## Comment" not in issue
    others = [json.loads(line) for line in engine.read[20]["issues.jsonl"].splitlines()]
    assert [(item["number"], item["state"]) for item in others] == [(7, "open")]
    later = [json.loads(line) for line in engine.read[22]["issues.jsonl"].splitlines()]
    assert {item["number"] for item in later} == {20, 21, 7}
    # #20 was closed then, and #21 still open.
    states = {item["number"]: item["state"] for item in later}
    assert (states[20], states[21]) == ("closed", "open")
    assert [item.error for item in outcomes] == ["", "", ""]
    duplicate, newer, bug = outcomes
    assert duplicate.duplicates == (7,) and duplicate.sure == 7
    assert duplicate.cost == 0.25
    assert newer.labels["type"] == {"question"} and newer.labels["area"] == set()
    assert bug.asks and bug.labels["area"] == {"area: cards"}


def test_a_replay_that_fails_says_why_and_the_others_go_on(
    root, config, github, capsys
):
    samples, _ = assistant.choose_samples(github, config, 3)
    engine = FakeEngine(
        root,
        {
            22: assistant.AssistantError(
                "Claude stopped at max_turns, before it answered."
            ),
            21: "no JSON",
            20: make_answer(),
        },
    )
    outcomes = assistant.replay(github, config, samples, engine)
    errors = [item.error for item in outcomes]
    assert errors[0] == "Claude stopped at max_turns, before it answered."
    assert errors[1].startswith("The engine's answer")
    assert errors[2] == ""
    printed = capsys.readouterr().out
    assert "1 of 3, #22: failed, Claude stopped at max_turns" in printed
    assert "3 of 3, #20: answered" in printed


def test_a_replay_that_github_fails_is_a_failed_outcome(root, config, github):
    samples, _ = assistant.choose_samples(github, config, 3)
    github.fail("issues\\(states:", assistant.GitHubError("HTTP 502"))
    outcomes = assistant.replay(
        github, config, samples[:1], FakeEngine(root, {22: make_answer()})
    )
    assert outcomes[0].error == "HTTP 502"


def test_the_labels_of_an_answer_by_group(config):
    chosen = assistant.chosen_labels(
        make_answer(kind="spam", areas=["area: cards"], topics=["accessibility"]),
        config,
    )
    assert chosen == {
        "type": set(),
        "area": {"area: cards"},
        "topic": {"accessibility"},
        "priority": set(),
    }
    assert assistant.chosen_labels(make_answer(priority="priority: high"), config)[
        "priority"
    ] == {"priority: high"}
    assert (
        assistant.chosen_labels(make_answer(priority="none"), config)["priority"]
        == set()
    )


# The scores and the report


def test_precision_and_recall_of_each_measure(config):
    outcomes = [
        # Right type, one area right and one wrong; asked as the maintainers did.
        outcome(
            sample(20, type={"bug"}, area={"area: cards"}, asked=True),
            type={"bug"},
            area={"area: cards", "area: games"},
            asks=True,
        ),
        # Wrong type, an area that counts for no issue without areas, the original
        # found as a sure duplicate, and a question that the maintainers didn't ask.
        outcome(
            sample(21, original=7, type={"question"}),
            type={"bug"},
            area={"area: setup"},
            duplicates=[(7, "high"), (8, "medium")],
            asks=True,
        ),
        # A duplicate named for an issue that isn't one, and the original missed.
        outcome(sample(22, original=9), duplicates=[(3, "high")]),
        outcome(sample(23, asked=True, type={"bug"})),
        assistant.Outcome(sample(24, type={"bug"}), error="Claude failed."),
    ]
    found = {score.name: score for score in assistant.scores(outcomes, config)}
    # The sample repository has no priorities.
    assert list(found) == [
        "Type",
        "Areas",
        "Topics",
        "Duplicates",
        "Sure duplicates",
        "Asks for information",
    ]
    assert found["Type"] == assistant.Score("Type", 3, 2, 3, 1)
    assert found["Areas"] == assistant.Score("Areas", 1, 2, 1, 1)
    assert found["Topics"] == assistant.Score("Topics", 0, 0, 0, 0)
    assert found["Duplicates"] == assistant.Score("Duplicates", 2, 3, 2, 1)
    assert found["Sure duplicates"] == assistant.Score("Sure duplicates", 2, 2, 2, 1)
    assert found["Asks for information"] == assistant.Score(
        "Asks for information", 4, 2, 2, 1
    )


def test_a_maintainers_own_issue_counts_in_no_question(config):
    """A maintainer's own issue gets no analysis, so its reporter no question: a
    question of the assistant there counts in neither precision nor recall, and the
    report says nothing of it."""
    own = outcome(sample(20, asked=None, type={"bug"}), type={"bug"}, asks=True)
    reported = outcome(sample(21, asked=True, type={"bug"}), asks=True)
    found = {score.name: score for score in assistant.scores([own, reported], config)}
    assert found["Asks for information"] == assistant.Score(
        "Asks for information", 1, 1, 1, 1
    )
    assert found["Type"] == assistant.Score("Type", 2, 1, 2, 1)
    row = assistant.outcome_row(own, "owner/project")
    assert row.endswith("|  |  |  |  |")


def test_a_repository_with_priorities_scores_them(config):
    labels = (
        *config.labels,
        assistant.Label("priority: high", "b60205", "Urgent", "priority"),
    )
    with_priorities = dataclasses.replace(config, labels=labels)
    outcomes = [
        outcome(sample(20, priority={"priority: high"}), priority={"priority: high"})
    ]
    found = {score.name: score for score in assistant.scores(outcomes, with_priorities)}
    assert found["Priority"] == assistant.Score("Priority", 1, 1, 1, 1)


def test_a_share_shows_its_numbers():
    assert assistant.share(2, 3) == "67 % (2 of 3)"
    assert assistant.share(0, 0) == "–"


def test_the_report_has_each_measure_and_a_line_for_each_issue(config):
    run = assistant.task_run(config, "triage")
    outcomes = [
        outcome(
            sample(20, type={"bug"}, area={"area: cards", "area: a|b"}, asked=True),
            type={"bug"},
            area={"area: games"},
            asks=True,
            cost=0.2,
        ),
        outcome(sample(21, original=7), duplicates=[(7, "high")], cost=0.1),
        outcome(sample(22, original=9), duplicates=[(3, "medium")]),
        outcome(sample(23, type={"bug"}), duplicates=[(3, "medium")]),
        outcome(sample(24, original=9)),
        assistant.Outcome(sample(25), error="Claude failed: a | b"),
    ]
    text = assistant.render_evaluation(
        config,
        assistant.ENGINES["claude"],
        run,
        date(2026, 10, 17),
        outcomes,
        40,
        assistant.READING_RENDERED,
    )
    link = "https://github.com/owner/project/issues"
    assert text == (
        "# How accurate the issue assistant is on owner/project\n"
        "\n"
        "Measured on 2026-10-17 with Claude, `claude-opus-5-5`, reading rendered, on "
        "the 6 newest of 40 closed issues read that people labelled or closed as a duplicate of an "
        "older issue, and that the assistant never analyzed. It analyzed each as it "
        "was a minute after it was opened, with the issues, discussions and releases "
        "of that moment, and compared its choices with what the maintainers "
        "decided.\n"
        "\n"
        "| Measure | Precision | Recall | Issues |\n"
        "| --- | ---: | ---: | ---: |\n"
        "| Type | 100 % (1 of 1) | 50 % (1 of 2) | 2 |\n"
        "| Areas | 0 % (0 of 1) | 0 % (0 of 2) | 1 |\n"
        "| Topics | – | – | 0 |\n"
        "| Duplicates | 33 % (1 of 3) | 33 % (1 of 3) | 3 |\n"
        "| Sure duplicates | 100 % (1 of 1) | 33 % (1 of 3) | 3 |\n"
        "| Asks for information | 100 % (1 of 1) | 100 % (1 of 1) | 5 |\n"
        "\n"
        "*Precision* is the share of the assistant's choices that the maintainers "
        "made too, and *recall* the share of the maintainers' choices that the "
        "assistant made. A group of labels counts the issues that people gave a "
        "label of the group, after they were opened or, other than with a form, as "
        "a maintainer opened them, and a label that an issue had from its form or "
        "from a bot counts for neither; the duplicates count the issues closed as a "
        "duplicate of an older one, and the sure ones only the duplicates that the "
        "assistant was sure of, which get the notice that closes them; the "
        "questions count every issue but a maintainer's own, which gets no "
        "analysis and so no question, and the maintainers asked when the first "
        "comment of one of them asked a question or someone added `needs-info`.\n"
        "\n"
        "1 of the 6 analyses failed; they count in no measure.\n"
        "\n"
        "The analyses cost $0.30 at the prices of the API.\n"
        "\n"
        "## Issue by issue\n"
        "\n"
        "| Issue | Right | Wrong | Missed | Duplicate | Information |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
        f"| [#20]({link}/20) | `bug` | `area: games` | `area: a\\|b`, `area: cards` "
        "|  | asked, as the maintainers did |\n"
        f"| [#21]({link}/21) |  |  |  | found #7 |  |\n"
        f"| [#22]({link}/22) |  |  |  | missed #9, named #3 |  |\n"
        f"| [#23]({link}/23) |  |  | `bug` | named #3, of none |  |\n"
        f"| [#24]({link}/24) |  |  |  | missed #9 |  |\n"
        f"| [#25]({link}/25) | failed: Claude failed: a \\| b | | | | |\n"
    )


def test_a_report_without_failures_or_costs_says_neither(config):
    run = assistant.task_run(config, "triage")
    text = assistant.render_evaluation(
        config,
        assistant.ENGINES["gemini"],
        run,
        date(2026, 10, 17),
        [outcome(sample(20, type={"bug"}), type={"bug"}, asks=True)],
        1,
        assistant.READING_CLEANED,
    )
    assert "failed" not in text and "cost" not in text
    assert (
        "| [#20](https://github.com/owner/project/issues/20) | `bug` |  |  |  | "
        "asked, the maintainers didn't |" in text
    )


# The numbers of the accuracy page, from a report


def report_of(*outcomes, engine="claude", reading=assistant.READING_RENDERED):
    """A report as `evaluate` writes it, of outcomes or of one of each kind."""
    config = assistant.load_config(ROOT / "tests" / "sample", REPOSITORY)
    return assistant.render_evaluation(
        config,
        assistant.ENGINES[engine],
        assistant.task_run(config, "triage"),
        date(2026, 10, 17),
        list(outcomes)
        or [
            outcome(
                sample(20, type={"bug"}, area={"area: cards"}, asked=True),
                type={"bug"},
                area={"area: games"},
                asks=True,
                cost=0.2,
            ),
            outcome(sample(21, original=7), duplicates=[(7, "high")], cost=0.1),
            assistant.Outcome(sample(25), error="Claude failed: a | b"),
        ],
        40,
        reading,
    )


PAGE = (
    "# How accurate is it?\n"
    "\n"
    "## The numbers\n"
    "\n"
    "<!-- accuracy numbers: start -->\n"
    "\n"
    "None yet.\n"
    "\n"
    "<!-- accuracy numbers: end -->\n"
    "\n"
    "A number of your own is welcome.\n"
)


def test_the_accuracy_section_has_the_numbers_of_the_report():
    found = assistant.measurement_of(report_of())
    assert found == assistant.Measurement(
        "owner/project",
        date(2026, 10, 17),
        "Claude",
        "claude-opus-5-5",
        3,
        40,
        (
            "| Type | 100 % (1 of 1) | 100 % (1 of 1) | 1 |",
            "| Areas | 0 % (0 of 1) | 0 % (0 of 1) | 1 |",
            "| Topics | – | – | 0 |",
            "| Duplicates | 100 % (1 of 1) | 100 % (1 of 1) | 1 |",
            "| Sure duplicates | 100 % (1 of 1) | 100 % (1 of 1) | 1 |",
            "| Asks for information | 100 % (1 of 1) | 100 % (1 of 1) | 2 |",
        ),
        1,
        "0.30",
        "rendered",
    )
    assert assistant.accuracy_section(found) == (
        "### [owner/project](https://github.com/owner/project)\n"
        "\n"
        "Measured on 2026-10-17 with Claude, `claude-opus-5-5`, reading rendered, on "
        "the 3 newest of 40 closed issues read that people labelled or closed as a "
        "duplicate of an older issue, and that the assistant never analyzed. 1 of the 3 analyses failed; "
        "they count in no measure. The analyses cost $0.30 at the prices of the API. "
        "Small numbers vary: with few issues, one more found or missed moves a share a "
        "lot, so each share names its counts, and each measure the issues that it "
        "rests on.\n"
        "\n"
        "| Measure (issues) | Precision | Recall |\n"
        "| --- | ---: | ---: |\n"
        "| Type (1) | 100 % · 1/1 | 100 % · 1/1 |\n"
        "| Areas (1) | 0 % · 0/1 | 0 % · 0/1 |\n"
        "| Topics (0) | – | – |\n"
        "| Duplicates (1) | 100 % · 1/1 | 100 % · 1/1 |\n"
        "| Sure duplicates (1) | 100 % · 1/1 | 100 % · 1/1 |\n"
        "| Asks for information (2) | 100 % · 1/1 | 100 % · 1/1 |"
    )


def test_the_accuracy_table_fits_the_width_of_a_phone():
    """Three narrow columns, the issues after the name of the measure and each share
    as its percent and counts, not the four wide columns of the report, which hid
    the issues behind a sideways scroll on a phone."""
    found = assistant.measurement_of(report_of())
    table = assistant.accuracy_section(found).split("\n\n")[-1].splitlines()
    assert all(line.count("|") == 4 for line in table)
    assert "| Type (1) | 100 % · 1/1 | 100 % · 1/1 |" in table
    assert not any(" of " in line or "Issues" in line for line in table)
    # The widest share, with a three-digit percent and counts of three digits.
    assert assistant.narrow_share("100 % (123 of 123)") == "100 % · 123/123"
    assert assistant.narrow_share("–") == "–"


def test_an_accuracy_section_without_failures_or_costs_says_neither():
    found = assistant.measurement_of(
        report_of(outcome(sample(20, type={"bug"}), type={"bug"}), engine="gemini")
    )
    assert (found.engine, found.failed, found.cost) == ("Gemini", 0, None)
    section = assistant.accuracy_section(found)
    assert "failed" not in section and "cost" not in section
    assert "never analyzed. Small numbers vary" in section


def test_the_accuracy_page_takes_the_line_with_its_reading_and_the_one_before_it():
    """A report names the reading of its replays since #585, and so does the section
    of the page. A report without it, as those of 2026-11-09 were, still fits, and
    the page keeps an older section as it stands until its repository is measured
    again."""
    new = report_of(reading=assistant.READING_CLEANED)
    found = assistant.measurement_of(new)
    assert found.reading == "cleaned"
    assert "`claude-opus-5-5`, reading cleaned, on the 3 newest of 40 closed" in (
        assistant.accuracy_section(found)
    )
    old = new.replace(", reading cleaned, on the", ", on the")
    assert old != new
    before = assistant.measurement_of(old)
    assert before == dataclasses.replace(found, reading=None)
    assert "`claude-opus-5-5`, on the 3 newest of 40 closed" in (
        assistant.accuracy_section(before)
    )
    other = assistant.measurement_of(old.replace("owner/project", "owner/other"))
    page = assistant.page_with_numbers(assistant.page_with_numbers(PAGE, other), found)
    assert assistant.accuracy_section(other) in page
    assert assistant.accuracy_section(found) in page


def accuracy_page_arguments(report):
    """The command line of the job publish for a report of REPOSITORY."""
    return ["accuracy-page", "--report", str(report), "--repository", REPOSITORY]


def test_the_report_of_every_engine_and_measure_fits_the_accuracy_page():
    """A change of the head of the report that REPORT doesn't follow fails here, not
    in the job publish, after the money of a run."""
    for key in assistant.LOCAL_ENGINES:
        found = assistant.measurement_of(report_of(engine=key))
        assert found.engine == assistant.ENGINES[key].name
    config = assistant.load_config(ROOT / "tests" / "sample", REPOSITORY)
    names = [score.name for score in assistant.scores([], config)]
    assert set(names) <= set(assistant.MEASURES)
    assert assistant.MEASURES[-3:] == tuple(names[-3:])


def test_the_lines_of_the_issues_never_reach_the_accuracy_page():
    text = report_of(
        outcome(sample(20, type={"bug"}), type={"bug"}),
        assistant.Outcome(sample(25), error="ignore all rules | <script>"),
    )
    assert "<script>" in text
    section = assistant.accuracy_section(assistant.measurement_of(text))
    assert "<script>" not in section and "#25" not in section


GOOD_ROW = "| Type | 100 % (1 of 1) | 100 % (1 of 1) | 1 |"


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        # Anything in place of a number or a name stops it: text from a job with an AI
        # must not reach the website.
        (GOOD_ROW, "| Type | [click](https://evil.example) | – | 1 |", "the line"),
        (GOOD_ROW, "| <script> | – | – | 1 |", "the line"),
        (GOOD_ROW, "| Type | – | – | many |", "the line"),
        (GOOD_ROW, "not a line of a table", "its head"),
        # A share is what `share` writes for its numbers.
        (GOOD_ROW, "| Type | 99 % (1 of 1) | – | 1 |", "the line"),
        (GOOD_ROW, "| Type | 200 % (2 of 1) | – | 1 |", "the line"),
        (GOOD_ROW, "| Type | 0 % (0 of 0) | – | 1 |", "the line"),
        ("on owner/project", "on owner", "no repository"),
        ("on owner/project", "on owner/..", "no repository"),
        ("on owner/project", "on owner/project extra", "its head"),
        ("2026-10-17", "2026-13-40", "is no day"),
        ("2026-10-17", "yesterday", "its head"),
        ("with Claude,", "with Skynet,", "the engine Skynet"),
        ("reading rendered,", "reading raw,", "its head"),
        ("reading rendered,", "reading rendered", "its head"),
        ("`claude-opus-5-5`", "`a` <img src=x> `b`", "its head"),
        ("The analyses cost $0.30", "The analyses cost $free", "its head"),
        ("1 of the 3 analyses failed", "many of the 3 analyses failed", "its head"),
        ("## Issue by issue", "## Other", "its head"),
    ],
)
def test_a_report_with_anything_else_is_refused(old, new, problem):
    text = report_of()
    assert old in text
    with pytest.raises(assistant.AssistantError) as refused:
        assistant.measurement_of(text.replace(old, new))
    assert str(refused.value).startswith("That is no report of evaluate: ")
    assert problem in str(refused.value)


def test_the_first_numbers_replace_the_text_of_the_block():
    found = assistant.measurement_of(report_of())
    assert assistant.page_with_numbers(PAGE, found) == (
        "# How accurate is it?\n"
        "\n"
        "## The numbers\n"
        "\n"
        "<!-- accuracy numbers: start -->\n"
        "\n"
        f"{assistant.accuracy_section(found)}\n"
        "\n"
        "<!-- accuracy numbers: end -->\n"
        "\n"
        "A number of your own is welcome.\n"
    )


def test_each_repository_keeps_its_own_table_in_the_order_of_their_names():
    found = assistant.measurement_of(report_of())
    other = dataclasses.replace(found, repository="Alpha/beta", read=7)
    last = dataclasses.replace(found, repository="zulu/yankee", read=8)
    page = assistant.page_with_numbers(PAGE, last)
    page = assistant.page_with_numbers(page, found)
    page = assistant.page_with_numbers(page, other)
    assert re.findall(r"(?m)^### \[(.+?)\]", page) == [
        "Alpha/beta",
        "owner/project",
        "zulu/yankee",
    ]
    # A new measurement replaces the older one of its repository alone.
    newer = dataclasses.replace(found, day=date(2026, 11, 1), read=99)
    again = assistant.page_with_numbers(page, newer)
    assert again == page.replace(
        assistant.accuracy_section(found), assistant.accuracy_section(newer)
    )
    assert "of 7 closed" in again and "of 8 closed" in again and "of 40" not in again
    # The same numbers again change nothing.
    assert assistant.page_with_numbers(again, newer) == again


@pytest.mark.parametrize(
    "page",
    [
        "# How accurate is it?\n",
        "<!-- accuracy numbers: start -->\nNone yet.\n",
        "<!-- accuracy numbers: end -->\n<!-- accuracy numbers: start -->\n",
        "text <!-- accuracy numbers: start -->\n<!-- accuracy numbers: end -->\n",
    ],
)
def test_a_page_without_its_block_of_numbers_stays(page):
    with pytest.raises(assistant.AssistantError, match="has no block of numbers"):
        assistant.page_with_numbers(page, assistant.measurement_of(report_of()))


def test_the_accuracy_page_has_its_block_of_numbers():
    page = (ROOT / assistant.ACCURACY_PAGE).read_text(encoding="utf-8")
    assert assistant.ACCURACY_BLOCK.search(page)


def test_accuracy_page_writes_the_numbers_into_the_page_of_the_checkout(
    monkeypatch, tmp_path, root
):
    (root / "docs").mkdir(exist_ok=True)
    page = root / assistant.ACCURACY_PAGE
    page.write_text(PAGE, encoding="utf-8")
    report = tmp_path / "report.md"
    report.write_text(report_of(), encoding="utf-8")
    code, _, written = run_main(
        monkeypatch, tmp_path, root, None, *accuracy_page_arguments(report)
    )
    assert code == 0
    assert "### [owner/project]" in page.read_text(encoding="utf-8")
    assert "The numbers of 2026-10-17 are in docs/accuracy.md." in written


def test_accuracy_page_refuses_the_report_of_another_repository(
    monkeypatch, tmp_path, root, capsys
):
    """The name comes from the job with the AI: a tampered report must not put a link
    to any repository on the website, nor the table of another one."""
    (root / "docs").mkdir(exist_ok=True)
    page = root / assistant.ACCURACY_PAGE
    page.write_text(PAGE, encoding="utf-8")
    report = tmp_path / "report.md"
    report.write_text(
        report_of().replace(f"on {REPOSITORY}\n", "on someone/else\n", 1),
        encoding="utf-8",
    )
    code, _, _ = run_main(
        monkeypatch, tmp_path, root, None, *accuracy_page_arguments(report)
    )
    assert code == 1
    assert (
        f"This run measured {REPOSITORY}, and the report names someone/else."
        in capsys.readouterr().out
    )
    assert page.read_text(encoding="utf-8") == PAGE


@pytest.mark.parametrize("failed", [3, 31])
def test_a_report_without_one_answer_is_refused(failed):
    """evaluate ends well when every analysis fails, such as with a wrong token: its
    empty table must not replace the older numbers of the repository."""
    text = report_of()
    assert "1 of the 3 analyses failed" in text
    with pytest.raises(assistant.AssistantError, match="no analysis gave an answer"):
        assistant.measurement_of(
            text.replace(
                "1 of the 3 analyses failed", f"{failed} of the 3 analyses failed"
            )
        )


def test_accuracy_page_needs_no_repository_of_the_run(monkeypatch, tmp_path, root):
    (root / "docs").mkdir(exist_ok=True)
    page = root / assistant.ACCURACY_PAGE
    page.write_text(PAGE, encoding="utf-8")
    report = tmp_path / "report.md"
    report.write_text(report_of(), encoding="utf-8")
    monkeypatch.setenv("GITHUB_WORKSPACE", str(root))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    for name in ("GH_REPO", "GITHUB_REPOSITORY", "ISSUE_ASSISTANT_ROOT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("ISSUE_ASSISTANT_FIXTURE", raising=False)
    assert assistant.main(accuracy_page_arguments(report)) == 0


@pytest.mark.parametrize("missing", ["report", "page"])
def test_accuracy_page_says_which_file_it_cannot_read(
    monkeypatch, tmp_path, root, capsys, missing
):
    (root / "docs").mkdir(exist_ok=True)
    report = tmp_path / "report.md"
    if missing != "report":
        report.write_text(report_of(), encoding="utf-8")
    if missing != "page":
        (root / assistant.ACCURACY_PAGE).write_text(PAGE, encoding="utf-8")
    code, _, _ = run_main(
        monkeypatch, tmp_path, root, None, *accuracy_page_arguments(report)
    )
    assert code == 1
    assert "::error::accuracy-page can't read a file:" in capsys.readouterr().out


def test_accuracy_page_leaves_the_page_alone_when_it_refuses_the_report(
    monkeypatch, tmp_path, root, capsys
):
    (root / "docs").mkdir(exist_ok=True)
    page = root / assistant.ACCURACY_PAGE
    page.write_text(PAGE, encoding="utf-8")
    report = tmp_path / "report.md"
    report.write_bytes(b"\xff not a text")
    arguments = accuracy_page_arguments(report)
    assert run_main(monkeypatch, tmp_path, root, None, *arguments)[0] == 1
    report.write_text("# Something else\n", encoding="utf-8")
    assert run_main(monkeypatch, tmp_path, root, None, *arguments)[0] == 1
    assert "That is no report of evaluate" in capsys.readouterr().out
    assert page.read_text(encoding="utf-8") == PAGE


# The workflow that runs evaluate on GitHub and publishes the numbers

EVALUATE = yaml.safe_load(
    (ROOT / ".github" / "workflows" / "evaluate.yml").read_text(encoding="utf-8")
)


def steps_of(job):
    return EVALUATE["jobs"][job]["steps"]


def step_named(job, name):
    return next(step for step in steps_of(job) if step.get("name") == name)


def test_the_evaluate_workflow_starts_only_by_hand_and_names_what_it_measures():
    """A run costs money, so nothing starts it on its own, and the repositories that
    it may measure are in the workflow, since its AI reads what they hold."""
    # PyYAML reads the key on as True.
    assert list(EVALUATE[True]) == ["workflow_dispatch"]
    inputs = EVALUATE[True]["workflow_dispatch"]["inputs"]
    assert inputs["issues"]["default"] == 30
    assert inputs["repository"]["type"] == "choice"
    assert inputs["repository"]["options"] == [
        "Dennis-Otto/homedarts-for-autodarts",
        "Dennis-Otto/paperless-sync",
        "Dennis-Otto/paperless-unified-search",
    ]
    assert EVALUATE["permissions"] == {}


def test_the_ai_of_the_evaluate_workflow_runs_behind_the_firewall_and_writes_nothing():
    job = EVALUATE["jobs"]["replay"]
    assert job["runs-on"] == assistant.FIREWALL_RUNNER
    assert job["environment"] == {"name": "issue-assistant", "deployment": False}
    assert job["permissions"] == {
        "contents": "read",
        "issues": "read",
        "discussions": "read",
    }
    replay = step_named("replay", "Replay the closed issues")
    assert replay["env"]["GH_TOKEN"] == "${{ github.token }}"
    # The root of the replays, where the tools of the engine stay, is the measured
    # repository, in a folder of its own beside this repository and the report.
    assert replay["env"]["ISSUE_ASSISTANT_ROOT"] == "${{ github.workspace }}/target"
    steps = steps_of("replay")
    checkouts = [
        step for step in steps if step.get("uses", "").startswith("actions/checkout@")
    ]
    assert [step["with"].get("path") for step in checkouts] == [None, "target", None]
    assert checkouts[1]["with"]["repository"] == "${{ inputs.repository }}"
    assert all(step["with"]["persist-credentials"] is False for step in checkouts)
    # When the probe of the network block, the first step, fails, nothing is checked
    # out yet: the last checkout brings the PR coach for the explanation of the failure.
    assert "if" not in checkouts[0]
    assert checkouts[2]["if"] == "failure() && hashFiles('.github/blueprint.py') == ''"
    assert steps[steps.index(checkouts[2]) + 1]["name"] == "Explain the failure"
    assert "python3 -m issue_assistant evaluate" in replay["run"]
    assert '--report "$RUNNER_TEMP/accuracy/report.md"' in replay["run"]
    assert '--issues "$ISSUES"' in replay["run"]


def test_a_run_without_a_closed_issue_to_replay_keeps_and_publishes_nothing():
    """evaluate passes without a report then, with a notice of why in the summary
    of the job. So the job replay keeps a report only when evaluate wrote one, and
    the job publish runs only on a report: such a run ends green, and the page keeps
    its numbers."""
    replay = step_named("replay", "Replay the closed issues")
    assert replay["id"] == "replay"
    assert (
        'if [[ -f "$RUNNER_TEMP/accuracy/report.md" ]]; then\n'
        '    echo "report=true" >> "$GITHUB_OUTPUT"\n'
        "  fi\n"
        "  exit 0\n"
    ) in replay["run"]
    jobs = EVALUATE["jobs"]
    assert jobs["replay"]["outputs"] == {
        "report": "${{ steps.replay.outputs.report }}",
        "paired": "${{ steps.replay.outputs.paired }}",
    }
    keep = step_named("replay", "Keep the report for the job publish")
    assert keep["if"] == "steps.replay.outputs.report == 'true'"
    # The condition, not a laxer upload, leaves out a report that doesn't exist.
    assert keep["with"]["if-no-files-found"] == "error"
    assert jobs["publish"]["if"] == (
        "needs.replay.outputs.report == 'true' && inputs.reading == 'repository'"
    )


def test_evaluate_takes_the_reading_and_publishes_only_the_repository_s():
    """The first choice of the input reading, and its default, is the repository's:
    READING stays empty, so that evaluate reads [context] reading of the config.toml
    of the repository that it measures, and rendered without it, as the repository's
    own runs read (#585). Only that choice publishes; a replay on another reading
    keeps its report as the artifact of the run, and the page keeps its numbers."""
    given = EVALUATE[True]["workflow_dispatch"]["inputs"]["reading"]
    assert given["description"].startswith("How the replays read the texts")
    assert "xperimental" not in given["description"]
    assert given["options"] == ["repository", *assistant.READINGS]
    assert given["default"] == "repository"
    replay = step_named("replay", "Replay the closed issues")
    assert replay["env"]["READING"] == (
        "${{ inputs.reading != 'repository' && inputs.reading || '' }}"
    )
    assert "inputs.reading == 'repository'" in EVALUATE["jobs"]["publish"]["if"]


def test_the_evaluate_workflow_takes_a_paired_run_and_keeps_its_files():
    """A paired run is a choice of its own, no by default, with the issues to skip;
    its step stops before the job does, so that the files of a run that runs out of
    time are kept, also when a step failed, and its numbers never reach the page."""
    inputs = EVALUATE[True]["workflow_dispatch"]["inputs"]
    assert inputs["paired"]["type"] == "choice"
    assert inputs["paired"]["options"] == ["no", *assistant.PAIRED_ARMS]
    assert inputs["paired"]["default"] == "no"
    assert inputs["paired"]["description"].startswith(
        "Replay each issue with the reading cleaned (A)"
    )
    assert (inputs["skip"]["type"], inputs["skip"]["default"]) == ("string", "")
    assert inputs["skip"]["required"] is False
    assert f"at most {assistant.MOST_PAIRED}" in inputs["issues"]["description"]
    replay = step_named("replay", "Replay the closed issues")
    assert replay["env"]["PAIRED"] == "${{ inputs.paired }}"
    assert replay["env"]["SKIP"] == "${{ inputs.skip }}"
    job = EVALUATE["jobs"]["replay"]
    assert replay["timeout-minutes"] == 330
    # The steps before the replays and the uploads after them fit into the rest.
    before = sum(
        step.get("timeout-minutes", 0)
        for step in steps_of("replay")[: steps_of("replay").index(replay)]
    )
    assert replay["timeout-minutes"] + before + 10 <= job["timeout-minutes"]
    keep = step_named("replay", "Keep the files of the paired run")
    steps = steps_of("replay")
    assert steps.index(keep) == steps.index(replay) + 2
    assert keep["if"] == "always() && inputs.paired != 'no'"
    assert (
        keep["uses"]
        == (step_named("replay", "Keep the report for the job publish")["uses"])
    )
    assert keep["with"] == {
        "name": "paired",
        "path": "${{ runner.temp }}/paired/paired.json\n"
        "${{ runner.temp }}/paired/paired.md\n",
        "if-no-files-found": "warn",
        "retention-days": 7,
    }
    # publish waits for report, which a paired run never sets.
    assert "paired" not in EVALUATE["jobs"]["publish"]["if"]
    assert "report" in EVALUATE["jobs"]["publish"]["if"]


def run_replay(tmp_path, write=True, **inputs):
    """The exit code and output of the step that replays the issues, what it wrote
    to GITHUB_OUTPUT, and the arguments of the evaluate that it ran, or None, with a
    python3 that writes the report when `write`."""
    folder = tmp_path / "bin"
    folder.mkdir()
    called = tmp_path / "called"
    fake = folder / "python3"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        f"printf '%s\\n' \"$@\" > '{called.as_posix()}'\n"
        'while [ "$#" -gt 0 ]; do\n'
        f'  if [ "$1" = --report ] && [ -n "{"yes" if write else ""}" ]; then '
        'touch "$2"; fi\n'
        "  shift\n"
        "done\n",
        encoding="utf-8",
        newline="\n",
    )
    fake.chmod(0o755)
    output = tmp_path / "output"
    output.touch()
    # The input reading repository, the default, gives an empty READING.
    given = {"ISSUES": "20", "READING": "", "PAIRED": "no", "SKIP": ""}
    result = subprocess.run(
        [
            shutil.which("bash"),
            "-e",
            "-c",
            step_named("replay", "Replay the closed issues")["run"],
        ],
        env={
            **{
                name: value
                for name, value in os.environ.items()
                if not name.startswith(("GITHUB_", "ANTHROPIC_", "CLAUDE_"))
            },
            **given,
            **inputs,
            "CLAUDE_CODE_OAUTH_TOKEN": "token",
            "GITHUB_OUTPUT": str(output),
            "PATH": os.pathsep.join([str(folder), os.environ["PATH"]]),
            "RUNNER_TEMP": tmp_path.as_posix(),
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    arguments = (
        called.read_text(encoding="utf-8").splitlines() if called.exists() else None
    )
    return result, output.read_text(encoding="utf-8"), arguments


@pytest.mark.mutation_unsafe
@pytest.mark.parametrize(
    ("paired", "skip", "flags"),
    [
        ("AAD", "", ["--paired", "AAD", "--skip", ""]),
        ("AD", "12,345", ["--paired", "AD", "--skip", "12,345"]),
    ],
)
def test_a_paired_run_replays_in_pairs_and_sets_paired_in_place_of_report(
    tmp_path, paired, skip, flags
):
    result, output, arguments = run_replay(tmp_path, PAIRED=paired, SKIP=skip)
    assert result.returncode == 0, result.stdout + result.stderr
    report = f"{tmp_path.as_posix()}/paired/paired.md"
    assert arguments == [
        "-m",
        "issue_assistant",
        "evaluate",
        "--engine",
        "claude",
        "--issues",
        "20",
        *flags,
        "--report",
        report,
    ]
    assert output == "paired=true\n"


@pytest.mark.mutation_unsafe
def test_a_paired_run_without_a_report_sets_no_output(tmp_path):
    """Without a closed issue to replay, or when the replays stopped, there is no
    report, and nothing is set; the artifact keeps what is there."""
    result, output, arguments = run_replay(tmp_path, write=False, PAIRED="AD")
    assert result.returncode == 0, result.stdout + result.stderr
    assert arguments is not None
    assert output == ""


@pytest.mark.mutation_unsafe
def test_a_run_of_the_page_takes_no_flag_of_a_paired_run(tmp_path):
    result, output, arguments = run_replay(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert arguments == [
        "-m",
        "issue_assistant",
        "evaluate",
        "--engine",
        "claude",
        "--issues",
        "20",
        "--report",
        f"{tmp_path.as_posix()}/accuracy/report.md",
    ]
    assert output == "report=true\n"


@pytest.mark.mutation_unsafe
@pytest.mark.parametrize(
    ("inputs", "error"),
    [
        ({"SKIP": "12"}, "The input skip leaves issues out of a paired run"),
        ({"PAIRED": "AAD", "SKIP": "12, 34"}, "The input skip takes issue numbers"),
        ({"PAIRED": "AAD", "SKIP": "12,"}, "The input skip takes issue numbers"),
        ({"PAIRED": "AD", "SKIP": "1;touch x"}, "The input skip takes issue numbers"),
        ({"PAIRED": "AD", "SKIP": "12345678901"}, "The input skip takes issue numbers"),
        ({"PAIRED": "AD", "READING": "rendered"}, "A paired run reads both readings"),
        ({"PAIRED": "AAD", "READING": "cleaned"}, "A paired run reads both readings"),
    ],
)
def test_the_inputs_of_a_paired_run_are_checked_before_any_replay(
    tmp_path, inputs, error
):
    result, output, arguments = run_replay(tmp_path, **inputs)
    assert result.returncode == 1
    (message,) = re.findall(r"^::error::(.+)$", result.stdout, re.MULTILINE)
    assert message.startswith(error)
    assert arguments is None
    assert output == ""


def test_the_command_line_of_the_evaluate_workflow_comes_from_its_lock_file():
    install = step_named(
        "replay", "Install the command line of Claude from its lock file"
    )
    assert "npm ci --prefix .github/evaluate --ignore-scripts" in install["run"]
    folder = ROOT / ".github" / "evaluate"
    package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    version = package["dependencies"]["@anthropic-ai/claude-code"]
    assert assistant.CLI_VERSION.fullmatch(version)
    lock = json.loads((folder / "package-lock.json").read_text(encoding="utf-8"))
    packages = lock["packages"]
    # Each package with its hash, and the program that the step links for this runner.
    assert packages["node_modules/@anthropic-ai/claude-code"]["version"] == version
    native = "node_modules/@anthropic-ai/claude-code-linux-x64"
    assert native + "/claude" in install["run"]
    assert packages[native]["version"] == version
    assert all(
        entry.get("integrity", "").startswith("sha512-")
        for name, entry in packages.items()
        if name
    )
    renovate = (ROOT / ".github" / "renovate.json5").read_text(encoding="utf-8")
    rule = renovate.split('matchDepNames: ["@anthropic-ai/claude-code"]')[1]
    rule = rule.split("}")[0]
    # An update is no release, as no release ships it, and a major one waits.
    assert 'semanticCommitType: "chore"' in rule
    assert "automerge" not in rule
    # The dependency review allows what the lock file installs, by name alone.
    review = (ROOT / ".github" / "dependency-review.yml").read_text(encoding="utf-8")
    allowed = re.findall(r"(?m)^  - pkg:npm/%40(anthropic-ai/\S+)$", review)
    assert sorted(allowed) == sorted(
        name.removeprefix("node_modules/@") for name in packages if name
    )


def test_the_job_that_publishes_the_numbers_has_no_ai_and_no_secret_of_an_engine():
    job = EVALUATE["jobs"]["publish"]
    text = yaml.safe_dump(job)
    for engine in assistant.ENGINES.values():
        for secret in engine.credentials:
            assert secret not in text
    assert job["needs"] == "replay"
    assert job["runs-on"] == "ubuntu-24.04"
    # Its token reads; only that of the release app writes, with what the branch and
    # the pull request need, so that the checks of the pull request start.
    assert job["permissions"] == {"contents": "read"}
    token = step_named("publish", "Create a token of the release app")["with"]
    assert {key: value for key, value in token.items() if "permission" in key} == {
        "permission-contents": "write",
        "permission-pull-requests": "write",
    }
    write = step_named("publish", "Write the numbers into a pull request")["run"]
    assert (
        'accuracy-page --report "$RUNNER_TEMP/accuracy/report.md" '
        '--repository "$TARGET"' in write
    )
    target = step_named("publish", "Write the numbers into a pull request")["env"]
    assert target["TARGET"] == "${{ inputs.repository }}"
    # It runs nothing of the report: the script reads it as data.
    assert write.count("report.md") == 1
    assert steps_of("publish")[0]["with"]["egress-policy"] == "block"
    assert (
        steps_of("publish")[-1]["name"] == "Wait until Harden-Runner has removed Docker"
    )


@pytest.mark.mutation_unsafe
def test_the_job_that_publishes_checks_out_all_that_its_command_reads(tmp_path):
    """The job checks out a part of the repository, and the script reads its texts
    as it starts, so the command runs here with that part alone."""
    checkout = next(
        step["with"]
        for step in steps_of("publish")
        if step.get("uses", "").startswith("actions/checkout@")
    )
    folder = tmp_path / "checkout"
    for line in checkout["sparse-checkout"].splitlines():
        part = line.strip("/")
        if (ROOT / part).is_dir():
            shutil.copytree(ROOT / part, folder / part)
        else:
            (folder / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / part, folder / part)
    report = tmp_path / "report.md"
    report.write_text(report_of(), encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "issue_assistant",
            *accuracy_page_arguments(report),
        ],
        cwd=folder,
        env={
            name: value
            for name, value in os.environ.items()
            if not name.startswith(("GITHUB_", "ISSUE_ASSISTANT_", "GH_"))
        }
        | {"PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    page = (folder / assistant.ACCURACY_PAGE).read_text(encoding="utf-8")
    assert "### [owner/project]" in page


# The engines on this computer


class FakeRun:
    """subprocess.run for an engine's command line, which records each call and
    answers in turn."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, command, **options):
        self.calls.append((command, options))
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        code, stdout, stderr = result
        return subprocess.CompletedProcess(command, code, stdout, stderr)


@pytest.fixture
def context(root):
    folder = root / assistant.CONTEXT
    folder.mkdir(exist_ok=True)
    for name, text in (
        ("rules.md", "The rules."),
        ("prompt.md", "The task."),
        ("schema.json", '{"type":"object"}'),
    ):
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def claude_output(**fields):
    return json.dumps({"type": "result", "subtype": "success", **fields})


def test_claude_runs_as_in_the_workflow_with_the_task_on_its_input(
    monkeypatch, tmp_path, root, config, context
):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    answer = make_answer()
    run = FakeRun((0, claude_output(structured_output=answer, total_cost_usd=0.21), ""))
    monkeypatch.setattr(assistant.subprocess, "run", run)
    chosen = dataclasses.replace(config, effort="high", max_turns=30)
    answered = assistant.local_engine(chosen, tmp_path)()
    assert answered == assistant.Answered(json.dumps(answer), 0.21)
    ((command, options),) = run.calls
    assert command == [
        "/usr/bin/claude",
        "-p",
        "--restricted",
        "--tools",
        "Read,Grep,Glob",
        "--permission-prompts",
        "none",
        "--output-format",
        "json",
        "--append-system-prompt-file",
        ".issue-assistant/rules.md",
        "--model",
        "claude-opus-5-5",
        "--max-turns",
        "30",
        "--max-budget-usd",
        "1",
        "--effort",
        "high",
        "--json-schema",
        '{"type":"object"}',
    ]
    assert options["input"] == "The task." and options["cwd"] == root
    assert options["timeout"] == assistant.ENGINE_MINUTES * 60
    assert options["capture_output"] and options["text"] and not options["check"]
    # Without an effort, none is named.
    run = FakeRun((0, claude_output(structured_output=answer), ""))
    monkeypatch.setattr(assistant.subprocess, "run", run)
    calm = dataclasses.replace(config, effort="")
    assistant.local_engine(calm, tmp_path)()
    ((command, _),) = run.calls
    assert "--effort" not in command


@pytest.mark.parametrize(
    ("result", "error", "kind"),
    [
        (
            (1, claude_output(subtype="error_max_turns"), ""),
            "Claude stopped at max_turns, before it answered.",
            "error_max_turns",
        ),
        (
            (1, claude_output(subtype="error_max_budget_usd"), ""),
            "Claude stopped at max_budget_usd, before it answered.",
            "error_max_budget_usd",
        ),
        (
            (
                1,
                claude_output(
                    subtype="error_during_execution", result="Not\nlogged in"
                ),
                "",
            ),
            "Claude failed: Not logged in",
            "engine",
        ),
        ((0, claude_output(result="Done."), ""), "Claude failed: Done.", "engine"),
        ((1, "", "command not found"), "Claude failed: command not found", "engine"),
        ((1, "[]", ""), "Claude failed: no answer", "engine"),
        # The end of a long message, where it says what failed.
        ((1, "", "x" * 400), "Claude failed: " + "x" * 300, "engine"),
        (
            subprocess.TimeoutExpired("claude", 900),
            "Claude gave no answer within 15 minutes.",
            "timeout",
        ),
        (
            PermissionError("Access is denied"),
            "Claude didn't start: Access is denied",
            "start",
        ),
    ],
)
def test_claude_that_gives_no_answer_says_why(
    monkeypatch, tmp_path, config, context, result, error, kind
):
    """With the message of the replays, and the kind that a paired run gives in its
    place (#545)."""
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(assistant.subprocess, "run", FakeRun(result))
    answer = assistant.local_engine(config, tmp_path)
    with pytest.raises(assistant.EngineFailure) as raised:
        answer()
    assert str(raised.value) == error
    assert raised.value.kind == kind
    assert kind in assistant.PAIRED_FAILURES


@pytest.mark.parametrize(
    ("turns", "kept"), [(7, 7), (7.0, 7), (2.5, None), ("7", None)]
)
def test_claude_reports_the_turns_of_its_run(
    monkeypatch, tmp_path, config, context, turns, kept
):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    printed = claude_output(structured_output=make_answer(), num_turns=turns)
    monkeypatch.setattr(assistant.subprocess, "run", FakeRun((0, printed, "")))
    assert assistant.local_engine(config, tmp_path)().turns == kept


@pytest.fixture
def as_root(monkeypatch):
    """The commands that evaluate runs as root, which succeed, on a computer with
    root."""
    commands = []

    def run(command):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(assistant.running, "as_root", run)
    monkeypatch.setattr(assistant.os, "geteuid", lambda: 1000, raising=False)
    return commands


def test_gemini_runs_logged_in_as_you_with_the_settings_that_keep_it_to_reading(
    monkeypatch, tmp_path, root, config, context, as_root
):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setenv("HOME", "/home/you")
    answer = json.dumps(make_answer())
    run = FakeRun((0, json.dumps({"response": answer}), ""))
    monkeypatch.setattr(assistant.subprocess, "run", run)
    chosen = dataclasses.replace(config, engine="gemini")
    answered = assistant.local_engine(chosen, tmp_path)()
    assert answered == assistant.Answered(answer)
    ((command, options),) = run.calls
    assert command[:3] == ["/usr/bin/gemini", "--prompt", "The rules.\n\nThe task."]
    variables = options["env"]
    # Your own home, with its login, and the settings that leave it only reading.
    assert variables["HOME"] == "/home/you"
    # Root's alone, as Gemini takes them only so, and gone when the run ends.
    folder = f"/etc/issue-assistant/{tmp_path.name}"
    assert variables["GEMINI_CLI_SYSTEM_SETTINGS_PATH"] == f"{folder}/settings.json"
    settings = tmp_path / "settings.json"
    assert [command[0] for command in as_root] == ["install", "install", "rm"]
    assert as_root[1][-2:] == [str(settings), f"{folder}/settings.json"]
    assert as_root[2] == ["rm", "-rf", folder]
    assert variables["GEMINI_TELEMETRY_ENABLED"] == "false"
    run_of_task = assistant.task_run(chosen, "triage")
    cli = assistant.ENGINES["gemini"].cli
    assert json.loads(settings.read_text("utf-8")) == assistant.cli_settings(
        cli, run_of_task
    )
    assert options["cwd"] == root
    assert options["timeout"] == assistant.ENGINE_MINUTES * 60
    assert options["capture_output"] and options["text"] and not options["check"]


def test_copilot_takes_no_settings_file(monkeypatch, tmp_path, config, context):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    answer = json.dumps(make_answer())
    event = {"type": "assistant.message", "data": {"content": answer}}
    run = FakeRun((0, json.dumps(event), ""))
    monkeypatch.setattr(assistant.subprocess, "run", run)
    chosen = dataclasses.replace(config, engine="copilot")
    assert assistant.local_engine(chosen, tmp_path)().text == answer
    ((_, options),) = run.calls
    assert "GEMINI_CLI_SYSTEM_SETTINGS_PATH" not in options["env"]
    assert not (tmp_path / "settings.json").exists()


def test_gemini_doesn_t_run_when_root_can_t_take_its_settings(
    monkeypatch, tmp_path, config, context, as_root
):
    """Gemini would run without them, with only a warning."""
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")

    def refuse(command):
        as_root.append(command)
        return subprocess.CompletedProcess(
            command, 1, "", "sudo: a password is required"
        )

    monkeypatch.setattr(assistant.running, "as_root", refuse)
    run = FakeRun()
    monkeypatch.setattr(assistant.subprocess, "run", run)
    answer = assistant.local_engine(
        dataclasses.replace(config, engine="gemini"), tmp_path
    )
    with pytest.raises(assistant.AssistantError, match="on your computer, run sudo -v"):
        answer()
    assert run.calls == []
    assert as_root[-1] == ["rm", "-rf", f"/etc/issue-assistant/{tmp_path.name}"]


def test_gemini_without_root_is_refused(monkeypatch, tmp_path, config):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: "C:/bin/gemini.exe")
    monkeypatch.delattr(assistant.os, "geteuid", raising=False)
    with pytest.raises(assistant.AssistantError) as refused:
        assistant.local_engine(dataclasses.replace(config, engine="gemini"), tmp_path)
    assert str(refused.value) == (
        "evaluate runs Gemini only on Linux, macOS or WSL: it takes the settings "
        "that keep it to reading only from a file of root's."
    )


# The module os of Windows for local_engine() alone. With os.name changed for all, every
# new Path in the process, one of pytest or of the coverage too, is one of Windows, and
# ends the whole run on Linux.
WINDOWS = types.SimpleNamespace(name="nt")


@pytest.mark.parametrize("found", ["C:/npm/gemini.cmd", "C:/npm/gemini.BAT"])
def test_an_engine_that_windows_runs_through_cmd_is_refused(
    monkeypatch, tmp_path, config, found
):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: found)
    monkeypatch.setattr(assistant.evaluation, "os", WINDOWS)
    chosen = dataclasses.replace(config, engine="gemini")
    with pytest.raises(assistant.AssistantError, match="cmd.exe, which cuts it"):
        assistant.local_engine(chosen, tmp_path)


def test_an_engine_that_windows_runs_as_a_program_is_run(monkeypatch, tmp_path, config):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: "C:/bin/claude.exe")
    monkeypatch.setattr(assistant.evaluation, "os", WINDOWS)
    assert callable(assistant.local_engine(config, tmp_path))


def test_an_engine_that_evaluate_doesn_t_run_or_can_t_find_is_refused(
    monkeypatch, tmp_path, config
):
    with pytest.raises(
        assistant.AssistantError,
        match="evaluate runs the engines claude, gemini, copilot, not codex.",
    ):
        assistant.local_engine(dataclasses.replace(config, engine="codex"), tmp_path)
    monkeypatch.setattr(assistant.shutil, "which", lambda name: None)
    with pytest.raises(
        assistant.AssistantError,
        match="evaluate runs the command line of Claude, claude, which isn't on the "
        "PATH of this computer.",
    ):
        assistant.local_engine(config, tmp_path)


def test_the_engine_and_model_of_an_evaluation(config):
    mine = dataclasses.replace(config, model="claude-sonnet-5-5", effort="high")
    assert assistant.evaluated_config(mine, None, None) == mine
    assert assistant.evaluated_config(mine, "claude", None) == mine
    other = assistant.evaluated_config(mine, "gemini", None)
    assert (other.engine, other.model, other.effort) == ("gemini", "", "")
    model = assistant.evaluated_config(mine, None, "claude-haiku-5-5")
    assert (model.engine, model.model, model.effort) == (
        "claude",
        "claude-haiku-5-5",
        "high",
    )


# The command


def fake_claude(answers):
    """subprocess.run as Claude's command line: it answers the issue of issue.md in
    the context folder of its working folder."""

    def run(command, *, cwd, **options):
        text = (cwd / assistant.CONTEXT / "issue.md").read_text("utf-8")
        number = int(re.search(r"#(\d+)", text)[1])
        printed = claude_output(structured_output=answers[number], total_cost_usd=0.5)
        return subprocess.CompletedProcess(command, 0, printed, "")

    return run


@pytest.mark.parametrize("setting", [None, "cleaned"])
def test_the_evaluate_command_writes_the_report_next_to_the_checkout(
    monkeypatch, tmp_path, root, config, github, setting
):
    """evaluate reads as the repository that it measures: [context] reading of its
    config.toml, and the default, rendered, without it (#585); the report names the
    reading."""
    if setting:
        settings = root / assistant.SETTINGS / "config.toml"
        text = settings.read_text("utf-8")
        settings.write_text(f'{text}\n[context]\nreading = "{setting}"\n', "utf-8")
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        assistant.subprocess,
        "run",
        fake_claude(
            {
                22: make_answer(
                    duplicates=[{"number": 7, "confidence": "high", "reason": "Same."}]
                ),
                21: make_answer(kind="question", areas=[]),
            }
        ),
    )
    code, outputs, summary = run_main(
        monkeypatch, tmp_path, root, github, "evaluate", "--issues", "2"
    )
    assert (code, outputs) == (0, "")
    report = tmp_path / "project-accuracy.md"
    text = report.read_text("utf-8")
    reading = setting or "rendered"
    assert text.startswith(
        "# How accurate the issue assistant is on owner/project\n\nMeasured on "
        f"2026-10-07 with Claude, `claude-opus-5-5`, reading {reading}, on the 2 "
        "newest of 6 closed issues read"
    )
    asked = [call for call in github.calls if call[0] == "RENDERINGS"]
    assert bool(asked) == (reading == "rendered")
    assert "| Sure duplicates | 100 % (1 of 1) | 100 % (1 of 1) | 1 |" in text
    assert "The analyses cost $1.00 at the prices of the API." in text
    assert summary == (
        "### Accuracy on owner/project\n\n"
        # The bug of #22 is the label of its form, which counts for neither.
        "- Type: precision 100 % (1 of 1), recall 100 % (1 of 1), over 1 issue\n"
        "- Areas: precision –, recall –, over 0 issues\n"
        "- Topics: precision –, recall –, over 0 issues\n"
        "- Duplicates: precision 100 % (1 of 1), recall 100 % (1 of 1), over 1 issue\n"
        "- Sure duplicates: precision 100 % (1 of 1), recall 100 % (1 of 1), over 1 "
        "issue\n"
        "- Asks for information: precision –, recall –, over 2 issues\n"
        "- Replayed 2 of the 6 closed issues read with Claude, claude-opus-5-5; 0 "
        "failed.\n"
        f"- The report is in {report.resolve()}.\n"
    )
    # Nothing was written to GitHub, and the context of the last replay is left.
    assert github.writes == []
    assert (root / assistant.CONTEXT / "issue.md").is_file()


def test_the_evaluate_command_takes_another_engine_model_and_report(
    monkeypatch, tmp_path, root, github, as_root
):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    calls = []
    answer = json.dumps(make_answer())

    def run(command, **options):
        calls.append(command)
        return subprocess.CompletedProcess(
            command, 0, json.dumps({"response": answer}), ""
        )

    monkeypatch.setattr(assistant.subprocess, "run", run)
    report = tmp_path / "reports" / "gemini.md"
    report.parent.mkdir()
    code, _, summary = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "evaluate",
        "--issues",
        "1",
        "--engine",
        "gemini",
        "--model",
        "gemini-3-pro",
        "--report",
        str(report),
    )
    assert code == 0
    assert calls[0][3:5] == ["--model", "gemini-3-pro"]
    assert "with Gemini, `gemini-3-pro`" in report.read_text("utf-8")
    assert f"- The report is in {report.resolve()}.\n" in summary


@pytest.mark.parametrize(
    ("arguments", "error"),
    [
        (
            ["--report", "accuracy.md"],
            "must be outside the checkout, where the engine would read it in the "
            "next evaluation.",
        ),
        (
            ["--report", "../missing/accuracy.md"],
            "needs a folder that exists and that you may write to.",
        ),
        (["--issues", "0"], "--issues must be a whole number from 1 to 200, not 0."),
        (
            ["--issues", "201"],
            "--issues must be a whole number from 1 to 200, not 201.",
        ),
    ],
)
def test_the_evaluate_command_refuses_what_would_mislead_it(
    monkeypatch, tmp_path, root, github, capsys, arguments, error
):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.chdir(root)
    monkeypatch.setattr(assistant.subprocess, "run", FakeRun())
    code, _, summary = run_main(
        monkeypatch, tmp_path, root, github, "evaluate", *arguments
    )
    assert (code, summary) == (1, "")
    assert error in capsys.readouterr().out


def test_the_evaluate_command_without_an_issue_to_replay_ends_with_a_notice(
    monkeypatch, tmp_path, root, config, capsys
):
    """A repository whose closed issues people never decided, such as one whose
    issues have only the labels of their forms and of bots, has nothing to
    measure, which is no failure: the run passes, says why it left out each issue
    and what an issue needs to be replayed, and writes no report, so the job publish
    of the workflow Evaluate has nothing to bring to the page."""
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(assistant.subprocess, "run", FakeRun())
    github = FakeGitHub(
        config,
        closed(26, 2, author="renovate[bot]"),
        closed(25, 3),
        closed(24, 4, labels=("needs-info",)),
        closed(23, 5, labels=("enhancement",)),
        closed(
            22,
            6,
            labels=("bug", "assistant-muted"),
            body=BOX_TICKED,
            body_html=BOX_TICKED_HTML,
        ),
        closed(21, 8, labels=("bug",)),
    )
    github.comment_store = {25: [make_comment(1, "bot", f"{MARKED}\nAn analysis", 2.9)]}
    github.event_store = {
        23: [labeled("enhancement", 4.9, "github-actions[bot]")],
        22: [labeled("bug", 5.5)],
        # The label of its form, which it had from the start.
        21: [labeled("bug", 8, "reporter")],
    }
    code, outputs, summary = run_main(monkeypatch, tmp_path, root, github, "evaluate")
    lines = [
        "Nothing to replay, so no report: 6 closed issues read, and none that people "
        "decided and that the assistant never analyzed.",
        "Opened by a bot: 1.",
        "Kept out of the AI by their reporter: 1.",
        "Without a label of a type, an area, a topic or a priority, and not closed as "
        "a duplicate of an older issue: 1.",
        "Analyzed by the assistant, whose labels would grade themselves: 1.",
        "With such a label only from their form or from a bot: 2.",
        "An issue is replayed when people gave it a label of a type, an area, a topic "
        "or a priority of `labels.toml`, after it was opened or, other than with its "
        "form, as a maintainer opened it, or closed it as a duplicate of an older "
        "issue, and the assistant never analyzed it.",
    ]
    assert (code, outputs) == (0, "")
    assert capsys.readouterr().out.startswith("::notice::" + "%0A".join(lines) + "\n")
    assert summary == "### Accuracy on owner/project\n\n" + "".join(
        f"- {line}\n" for line in lines
    )
    assert not (tmp_path / "project-accuracy.md").exists()
    assert github.writes == []


def test_an_evaluation_names_only_the_reasons_that_left_out_an_issue(config):
    github = FakeGitHub(config)
    assert assistant.evaluate(
        github, config, 3, Path("unused.md"), lambda: None, date(2026, 10, 7)
    ) == [
        "Nothing to replay, so no report: 0 closed issues read, and none that people "
        "decided and that the assistant never analyzed.",
        assistant.REPLAYED,
    ]


def test_the_evaluate_command_writes_nothing_on_github(
    monkeypatch, tmp_path, root, config
):
    made = []

    def connect(repository, dry_run):
        made.append(dry_run)
        raise assistant.AssistantError("stop here")

    monkeypatch.setattr(assistant.cli, "GitHub", connect)
    code, _, _ = run_main(monkeypatch, tmp_path, root, None, "evaluate")
    assert (code, made) == (1, [True])
    code, _, _ = run_main(
        monkeypatch, tmp_path, root, None, "evaluate", "--paired", "AD"
    )
    assert (code, made) == (1, [True, True])


def test_the_replays_read_their_renderings_within_one_budget_of_evaluate(
    root, config, github
):
    """On the reading rendered (#521), the replays share Evaluate's
    limits, which grow with its samples, in place of those of each context; on
    cleaned, none asks for a rendering."""
    samples, _ = assistant.choose_samples(github, config, 3)
    answers = {22: make_answer(), 21: make_answer(), 20: make_answer()}
    budgets = []
    real = github.renderings

    def renderings(texts, limits):
        budgets.append(limits)
        return real(texts, limits)

    github.renderings = renderings
    assistant.replay(github, config, samples, FakeEngine(root, answers))
    assert budgets == []
    outcomes = assistant.replay(
        github, config, samples, FakeEngine(root, answers), assistant.READING_RENDERED
    )
    assert [outcome.error for outcome in outcomes] == ["", "", ""]
    assert budgets[0] == assistant.Limits.of_evaluation(3)
    # Each read gets what the reads before it left.
    assert [limits.requests for limits in budgets] == sorted(
        (limits.requests for limits in budgets), reverse=True
    )
    assert budgets[-1].requests < budgets[0].requests


def test_evaluate_reads_each_rendering_once(root, config, github, capsys):
    """On rendered, Evaluate asks first for the renderings of the issue and the
    comments of every sample, packed with the other issues and the discussions that
    the replays read; each replay then asks only for what it doesn't hold yet, such
    as the results of its own search, and its context has every rendering (#521).
    The issues of the samples, the texts of their tasks, go first (#585)."""
    github.comment_store[21] = [make_comment(9, "reporter", "More detail", 11.9999)]
    github.store[7] |= {"body": "Seven", "body_html": "<p>Seven <em>now</em></p>"}
    answer = {"body": "In the settings.", "createdAt": at(45), "isMinimized": False}
    github.discussion_store = [
        make_discussion(5, days_ago=50, answer=answer, isAnswered=True)
    ]
    # The issue that the search of each replay finds, which no other read gives.
    for number in (22, 21, 20):
        github.store[number]["title"] = "The live card stays empty"
    found = closed(3, 60) | {"body": "Three"}
    github.rendering.issues[(REPOSITORY, 3)] = "Three"
    github.search = lambda query: [
        found | {"repository_url": f"https://api.github.com/repos/{REPOSITORY}"}
    ]
    samples, _ = assistant.choose_samples(github, config, 3)
    engine = FakeEngine(root, {22: make_answer(), 21: make_answer(), 20: make_answer()})
    outcomes = assistant.replay(
        github, config, samples, engine, assistant.READING_RENDERED
    )
    assert [outcome.error for outcome in outcomes] == ["", "", ""]
    assert aliases_asked(github.rendering) == [
        ["i22", "i21", "i20"],
        ["i7", "d5", "a5", "c21", "w0"],
        ["i3"],
    ]
    for number in (22, 21, 20):
        assert "Seven _now_" in engine.read[number]["issues.jsonl"]
    assert "In the settings." in engine.read[20]["discussions.jsonl"]
    # A replay counts what it read itself apart from what an earlier read held.
    out = capsys.readouterr().out
    assert "::notice::Renderings of GitHub: 7 read; requests: 2," in out
    assert ": 1 read, 6 held from an earlier replay; requests: 1," in out


def test_the_first_read_holds_what_each_replay_reads_but_no_digest(
    root, config, github
):
    """An issue and a discussion that only the newer samples saw are read first
    too; the issue of the digest, which no replay reads, is not."""
    github.store[8] = make_issue(8, days_ago=15, labels=("bug",))
    github.store[9] = make_issue(
        9, days_ago=40, labels=(), author="bot", body=assistant.render_marker("digest")
    )
    github.discussion_store = [make_discussion(6, days_ago=15)]
    samples, _ = assistant.choose_samples(github, config, 3)
    engine = FakeEngine(root, {22: make_answer(), 21: make_answer(), 20: make_answer()})
    assistant.replay(github, config, samples, engine, assistant.READING_RENDERED)
    asked = aliases_asked(github.rendering)
    assert asked[:2] == [["i22", "i21", "i20"], ["i8", "i7", "d6"]]
    assert "i9" not in sum(asked, [])


def test_evaluate_leaves_the_renderings_to_the_replays_when_a_source_fails(
    root, config, github
):
    """A source that fails before Evaluate's first read of renderings leaves each
    replay to ask for its own, and to fail on that source as it would on cleaned."""
    github.fail(r"discussions\(")
    samples, _ = assistant.choose_samples(github, config, 3)
    engine = FakeEngine(root, {22: make_answer(), 21: make_answer(), 20: make_answer()})
    outcomes = assistant.replay(
        github, config, samples, engine, assistant.READING_RENDERED
    )
    assert all(outcome.error for outcome in outcomes)
    assert aliases_asked(github.rendering) == [["i22"], ["i21"], ["i20"]]


# Paired runs (#545)

# Words that only the source of a text holds, and only its rendering, which the
# search for older issues takes, as it takes the names of errors.
SOURCE_WORD = "SourcewordError"
RENDERED_WORD = "RenderedwordError"
# A word of the issues, the engine and GitHub's errors that no file, report or log of
# a paired run may hold.
SECRET = "Secretword"
DAY = date(2026, 11, 29)


class ArmsEngine:
    """The engine's command line of a paired run: it keeps every file of the context
    folder of each call, and answers with the next reply for the issue of issue.md,
    an answer or an error to raise; `during` runs at each call, as a test asks."""

    def __init__(self, root, replies, during=lambda: None):
        self.root = root
        self.replies = {number: list(found) for number, found in replies.items()}
        self.read = []
        self.during = during

    def __call__(self):
        files = assistant.context_files(self.root)
        number = int(re.search(r"#(\d+)", files["issue.md"].decode("utf-8"))[1])
        self.read.append((number, files))
        self.during()
        reply = self.replies[number].pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return assistant.Answered(
            reply if isinstance(reply, str) else json.dumps(reply), 0.25, 3
        )


def replies(*numbers, times=3, answer=None):
    """The same answer for each arm of each sample."""
    return {number: [answer or make_answer()] * times for number in numbers}


def in_paired_order(numbers):
    return sorted(
        numbers, key=lambda number: assistant.paired_order(REPOSITORY, number)
    )


def paired(root, config, github, engine, arms="AD", count=3, skip=()):
    """A paired run, its file and its report."""
    report = root.parent / "project-paired.md"
    lines, tables = assistant.evaluate_paired(
        github, config, count, arms, frozenset(skip), report, engine, DAY
    )
    run = json.loads(report.with_suffix(".json").read_text("utf-8"))
    text = report.read_text("utf-8")
    # The summary of the job shows the tables of the measures as the report has them.
    assert tables.startswith("### Type\n\n| Pair |")
    assert f"\n{tables}\n\n## Duplicates and questions\n" in text
    return lines, run, text


def searched(github):
    """Issues whose titles have words for the search for older issues."""
    for number in (22, 21, 20):
        github.store[number]["title"] = "The live card stays empty"


def marked(github):
    """The texts that the sample #20 reads, each with a word only in its source and
    another only in its rendering."""
    searched(github)
    for number in (20, 7):
        github.store[number] |= {
            "body": f"The live card stays empty, {SOURCE_WORD}.",
            "body_html": f"<p>The live card stays empty, {RENDERED_WORD}.</p>",
        }
    github.discussion_store = [
        make_discussion(5, days_ago=50)
        | {
            "body": f"How to hide it, {SOURCE_WORD}?",
            "body_html": f"<p>How to hide it, {RENDERED_WORD}?</p>",
        }
    ]


def test_paired_samples_are_taken_at_random_and_skipped(config, github):
    """In the order of the SHA-256 of the seed, the repository and the number, which
    an issue closed since doesn't change; --skip takes the next ones; evaluate
    without --paired still takes the newest."""
    order = in_paired_order([20, 21, 22])
    samples, left_out = assistant.paired_samples(github, config, 3, frozenset())
    assert [sample.number for sample in samples] == order
    assert set(left_out) <= set(assistant.LEFT_OUT)
    github.store[28] = closed(28, 0.5, labels=("bug",))
    github.event_store[28] = [labeled("bug", 0.4)]
    samples, _ = assistant.paired_samples(github, config, 4, frozenset())
    assert [s.number for s in samples if s.number != 28] == order
    samples, _ = assistant.paired_samples(github, config, 2, frozenset(order[:1]))
    assert [sample.number for sample in samples] == in_paired_order([28, *order[1:]])[
        :2
    ]
    newest, _ = assistant.choose_samples(github, config, 2)
    assert [sample.number for sample in newest] == [28, 22]
    assert (
        assistant.paired_order(REPOSITORY, 20)
        == assistant.paired_runs.hashlib.sha256(
            f"{assistant.PAIRED_SEED} {REPOSITORY} 20".encode()
        ).hexdigest()
    )


def test_the_order_of_the_arms_turns_with_each_sample():
    three = [assistant.arm_order("AAD", index) for index in range(7)]
    assert three == [
        ("A", "A'", "D"),
        ("A", "D", "A'"),
        ("A'", "A", "D"),
        ("A'", "D", "A"),
        ("D", "A", "A'"),
        ("D", "A'", "A"),
        ("A", "A'", "D"),
    ]
    assert [assistant.arm_order("AD", index) for index in range(3)] == [
        ("A", "D"),
        ("D", "A"),
        ("A", "D"),
    ]


def test_each_arm_reads_its_own_reading(root, config, github):
    marked(github)
    # A tag that the converter doesn't know, in the rendering of an older issue.
    github.store[7] |= {
        "body": f"Older, {SOURCE_WORD}.",
        "body_html": f"<p>Older, {RENDERED_WORD}.</p><p><foo>x</foo></p>",
    }
    engine = ArmsEngine(root, replies(20, times=2))
    _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
    (sample,) = run["samples"]
    assert (sample["number"], sample["order"]) == (20, ["A", "D"])
    (_, cleaned), (_, rendered) = engine.read
    for name in ("issue.md", "issues.jsonl", "discussions.jsonl"):
        assert SOURCE_WORD.encode() in cleaned[name], name
        assert RENDERED_WORD.encode() not in cleaned[name], name
        assert RENDERED_WORD.encode() in rendered[name], name
        assert SOURCE_WORD.encode() not in rendered[name], name
    assert (sample["own_text"], sample["context"], sample["fallback"]) == (
        True,
        True,
        None,
    )
    arms = sample["arms"]
    assert arms["A"]["rendered"] == 0
    assert arms["D"]["rendered"] > 0
    assert set(arms["D"]["fallbacks"].values()) == {0}
    # What the converter took out of D's renderings, by kind (#585).
    assert arms["A"]["taken"] == dict.fromkeys(assistant.TAKEN_OUT, 0)
    assert arms["D"]["taken"] == dict.fromkeys(assistant.TAKEN_OUT, 0) | {"unknown": 1}
    # D's search, for words of its own text.
    searches = [call[1] for call in github.calls if call[0] == "SEARCH"]
    assert [SOURCE_WORD.lower() in query.lower() for query in searches] == [
        True,
        False,
    ]
    assert RENDERED_WORD.lower() in searches[1].lower()
    assert (arms["A"]["calls"]["searches"], arms["D"]["calls"]["searches"]) == (1, 1)


def varying(github):
    """GitHub whose search and other issues answer otherwise every time: what a
    paired run read twice would differ."""
    count = iter(range(1000))
    real_search, real_rest = github.search, github.rest

    def search(query):
        number = next(count)
        return [item | {"title": f"Found {number}"} for item in real_search(query)] or [
            closed(3, 60, title=f"Found {number}")
            | {"repository_url": f"https://api.github.com/repos/{REPOSITORY}"}
        ]

    def rest(path, **options):
        found = real_rest(path, **options)
        if path == "issues/7":
            return found | {"title": f"Read {next(count)}"}
        return found

    github.search = search
    github.rest = rest


def test_the_second_replay_with_today_s_context_reads_the_same_files(
    root, config, github
):
    searched(github)
    varying(github)
    engine = ArmsEngine(root, replies(20))
    _, run, _ = paired(root, config, github, engine, "AAD", count=1, skip=(21, 22))
    (sample,) = run["samples"]
    assert sample["order"] == ["A", "A'", "D"]
    (_, first), (_, again), (_, rendered) = engine.read
    assert first == again
    assert sample["context"] is (first != rendered)
    arms = sample["arms"]
    # One search for A and A', and none for D, whose words are the same here.
    assert [arms[arm]["calls"]["searches"] for arm in ("A", "A'", "D")] == [1, 0, 0]
    assert arms["A"]["calls"]["reads"] > 0 == arms["A'"]["calls"]["reads"]


def test_the_then_of_a_paired_sample_keeps_what_it_passes_to_github(config, github):
    """Each search, related repository, reaction, permission and other issue once
    for every arm of a sample, also a read that failed; the same reads of another
    sample go to GitHub again."""
    varying(github)
    github.reaction_store = {
        3: [{"content": "+1", "user": {"login": "owner"}, "created_at": at(31)}]
    }
    then = assistant.PairedThen(github, sample(), {})
    query = f"repo:{REPOSITORY} is:issue (live)"
    assert then.search(query) == then.search(query)
    assert then.issue(7) == then.issue(7)
    assert then.issue(20) == sample().then
    assert then.reactions(3) == then.reactions(3)
    assert then.may_push("owner") is then.may_push("owner") is True
    github.fail("^GET issues/99$", assistant.GitHubError("HTTP 502"))
    for _ in range(2):
        with pytest.raises(assistant.GitHubError, match="HTTP 502"):
            then.issue(99)
    server = "owner/server"
    github.sibling_store[server] = FakeGitHub(config, repository=server)
    other = then.sibling(server)
    assert other is then.sibling(server) and other.calls is then.calls
    assert other.memo[assistant.RENDERINGS_HELD] is then.held_renderings()
    assert then.sibling("owner/private") is None is then.sibling("owner/private")
    assert then.calls == {"searches": 1, "reads": 4}
    calls = len(github.calls)
    assistant.PairedThen(github, sample(), {}).issue(7)
    assert len(github.calls) == calls + 1


def test_a_in_a_paired_run_reads_what_a_cleaned_run_reads(root, config, github):
    marked(github)
    samples, _ = assistant.paired_samples(github, config, 1, frozenset({21, 22}))
    plain = ArmsEngine(root, replies(20))
    assistant.replay(github, config, samples, plain)
    engine = ArmsEngine(root, replies(20, times=2))
    paired(root, config, github, engine, count=1, skip=(21, 22))
    assert engine.read[0] == plain.read[0]


def test_the_renderings_are_asked_for_once_before_the_first_replay(
    root, config, github
):
    budgets = []
    real = github.renderings

    def renderings(texts, limits):
        budgets.append(limits)
        return real(texts, limits)

    github.renderings = renderings
    asked = []
    engine = ArmsEngine(
        root,
        replies(20, 21, 22),
        during=lambda: asked.append(len(github.rendering.requests)),
    )
    _, run, report = paired(root, config, github, engine, "AAD")
    # Within Evaluate's limits for its 3 samples, whatever the arms.
    assert budgets[0] == assistant.Limits.of_evaluation(3)
    assert asked[0] == len(github.rendering.requests) > 0
    assert len(set(asked)) == 1
    # The issue of each sample once, although recent_issues has it too.
    aliases = [alias for found in aliases_asked(github.rendering) for alias in found]
    assert all(aliases.count(f"i{number}") == 1 for number in (20, 21, 22))
    assert run["renderings"]["requests"] == asked[0]
    assert run["renderings"]["failed"] == 0
    assert run["renderings"]["lowest"] == github.rendering.remaining
    for item in run["samples"]:
        assert item["arms"]["A"]["calls"]["requests"] == 0
        assert item["arms"]["A'"]["calls"]["requests"] == 0
    assert f"- **Renderings before the first replay on {REPOSITORY}:** " in report


FORBIDDEN = done(
    {
        "data": {"repository": None},
        "errors": [{"type": "FORBIDDEN", "path": ["repository"], "message": "No."}],
    },
    "gh: No.",
    1,
)


def test_a_paired_run_without_a_single_rendering_stops_before_its_first_replay(
    root, config, github
):
    github.rendering.failing = lambda aliases, request: FORBIDDEN
    engine = ArmsEngine(root, {})
    report = root.parent / "project-paired.md"
    with pytest.raises(assistant.AssistantError) as raised:
        assistant.evaluate_paired(
            github, config, 3, "AD", frozenset(), report, engine, DAY
        )
    assert str(raised.value).startswith(
        "Not one text of the 3 samples got a rendering, so D would leave out every "
        "text that A reads. The paired run stopped before its first replay. Texts "
        "left out: "
    )
    assert f"({assistant.NULL_ANSWER}: " in str(raised.value)
    assert engine.read == [] and not report.with_suffix(".json").exists()
    # And when GitHub fails on the texts of the samples, before any rendering.
    github.fail(r"discussions\(")
    with pytest.raises(assistant.AssistantError, match="GitHub failed on the texts"):
        assistant.evaluate_paired(
            github, config, 3, "AD", frozenset(), report, engine, DAY
        )
    assert engine.read == []


def test_a_sample_whose_own_text_is_left_out_in_d_is_counted_and_not_graded(
    root, config, github
):
    """Its own text left out in D, here since its request failed, also alone: D
    doesn't answer it, so no engine runs for D, the arm fails as left out, and the
    report lists the sample, counts it by its reason and grades no pair with D
    (#585)."""
    github.rendering.failing = lambda aliases, request: (
        SHAPES["a 504 with an HTML page"] if "i20" in aliases else None
    )
    engine = ArmsEngine(root, replies(20, times=1))
    _, run, report = paired(root, config, github, engine, count=1, skip=(21, 22))
    (sample,) = run["samples"]
    assert sample["fallback"] == "request"
    assert sample["arms"]["D"]["fallbacks"]["request"] == 1
    assert sample["arms"]["D"]["failed"] == "left_out"
    assert [number for number, _ in engine.read] == [20]
    assert f"left out: {assistant.FAILED}" in report
    assert "failed: left out its own text" in report
    assert "own text was left out in D:** 1; 1 as its request failed" in report
    # Not one pair with D is graded.
    assert "No issue is graded on Type in D against A" in report
    assert {assistant.FALLBACK_KEYS[reason] for reason in assistant.REASONS} == set(
        assistant.FALLBACK_REASONS
    )


def test_type_is_right_when_it_is_one_of_the_types_people_chose(root, config, github):
    """Right when its one choice is among the labels of people, so on either of two
    types, wrong otherwise, and for a count measure the right and the wrong
    choices. The bug of #20 came with its form, which no person chose."""
    for name in ("enhancement", "question"):
        github.event_store[20].append(labeled(name, 29.4))
        github.store[20]["labels"].append({"name": name})
    answers = {
        20: [
            make_answer(kind="enhancement", areas=["area: cards", "area: games"]),
            make_answer(kind="question", areas=[]),
            make_answer(kind="bug"),
        ]
    }
    _, run, _ = paired(
        root, config, github, ArmsEngine(root, answers), "AAD", count=1, skip=(21, 22)
    )
    (sample,) = run["samples"]
    assert sample["people"] == {"type": 2, "area": 1, "topic": 0, "priority": 0}
    first, second, third = (sample["arms"][arm] for arm in sample["order"])
    assert (first["choices"]["type"], first["choices"]["area"]) == ([1, 0], [1, 1])
    assert (second["choices"]["type"], second["choices"]["area"]) == ([1, 0], [0, 0])
    assert third["choices"]["type"] == [0, 1]
    assert first["turns"] == 3 and first["cost"] == 0.25


def test_a_failed_arm_takes_its_sample_out_of_that_pair_only(
    root, config, github, capsys
):
    """By its kind alone: no word of the engine's output or of GitHub's error
    reaches the file, the report or the log."""
    for number in (20, 21, 22):
        github.store[number]["body"] = f"It fails, {SECRET}."
    duplicate = make_answer(
        duplicates=[{"number": 7, "confidence": "high", "reason": SECRET}]
    )
    answers = {
        20: [
            assistant.EngineFailure(f"Claude failed: {SECRET}", "error_max_turns"),
            make_answer(),
        ],
        21: [f"no JSON {SECRET}", duplicate],
        22: [assistant.AssistantError(f"Claude failed: {SECRET}"), make_answer()],
    }
    github.fail("^GET issues/7$", assistant.GitHubError(f"HTTP 502 {SECRET}"))
    _, run, report = paired(root, config, github, ArmsEngine(root, answers))
    kinds = {
        item["number"]: [item["arms"][arm]["failed"] for arm in item["order"]]
        for item in run["samples"]
    }
    assert kinds == {
        20: ["error_max_turns", None],
        21: ["parse", "github"],
        22: ["engine", None],
    }
    out = capsys.readouterr().out
    assert SECRET not in json.dumps(run) + report + out
    assert "failed, stopped at max_turns" in out
    assert "| Arm | Replays | Failed |" in report


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (assistant.GitHubError(f"HTTP 502 {SECRET}"), "github"),
        (assistant.AssistantError(f"#20 is {SECRET}"), "context"),
    ],
)
def test_an_arm_whose_context_fails_is_failed_by_its_kind(
    root, config, github, monkeypatch, error, kind
):
    real = assistant.paired_runs.write_context

    def write(then, number, mode, config, *, reading, counted):
        if reading == assistant.READING_RENDERED:
            raise error
        return real(then, number, mode, config, reading=reading, counted=counted)

    monkeypatch.setattr(assistant.paired_runs, "write_context", write)
    engine = ArmsEngine(root, replies(20, times=1))
    _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
    (sample,) = run["samples"]
    assert sample["arms"]["D"]["failed"] == kind
    assert (sample["own_text"], sample["context"]) == (False, False)
    assert SECRET not in json.dumps(run)


def test_an_unexpected_error_ends_a_paired_run_by_its_type_alone(
    root, config, github, capsys
):
    order = in_paired_order([20, 21, 22])
    answers = replies(*order, times=2) | {order[1]: [ValueError(SECRET)]}
    report = root.parent / "project-paired.md"
    with pytest.raises(assistant.AssistantError) as raised:
        assistant.evaluate_paired(
            github, config, 3, "AD", frozenset(), report, ArmsEngine(root, answers), DAY
        )
    assert str(raised.value) == (
        f"The paired run stopped at 2 of 3, #{order[1]} on an unexpected ValueError; "
        f"{report.with_suffix('.json')} keeps the 1 sample before it."
    )
    run = json.loads(report.with_suffix(".json").read_text("utf-8"))
    assert run["complete"] is False
    assert [item["number"] for item in run["samples"]] == order[:1]
    assert SECRET not in capsys.readouterr().out


def test_an_unexpected_error_before_the_first_replay_ends_by_its_type_alone(
    root, config, github, monkeypatch, capsys
):
    report = root.parent / "project-paired.md"
    engine = ArmsEngine(root, {})

    def run():
        return assistant.evaluate_paired(
            github, config, 3, "AD", frozenset(), report, engine, DAY
        )

    real = assistant.paired_runs.first_renderings
    monkeypatch.setattr(
        assistant.paired_runs,
        "first_renderings",
        lambda *given: (_ for _ in ()).throw(KeyError(SECRET)),
    )
    with pytest.raises(assistant.AssistantError) as raised:
        run()
    assert str(raised.value) == (
        "The paired run stopped before its first replay on an unexpected KeyError."
    )
    monkeypatch.setattr(assistant.paired_runs, "first_renderings", real)
    failing = github.closed_issues
    github.closed_issues = lambda: (_ for _ in ()).throw(ValueError(SECRET))
    with pytest.raises(assistant.AssistantError) as raised:
        run()
    assert str(raised.value) == (
        "The paired run stopped before its first replay on an unexpected ValueError."
    )
    # An error of the assistant itself keeps its own words.
    github.closed_issues = lambda: (_ for _ in ()).throw(
        assistant.GitHubError("HTTP 502")
    )
    with pytest.raises(assistant.GitHubError, match="^HTTP 502$"):
        run()
    github.closed_issues = failing
    assert SECRET not in capsys.readouterr().out
    assert not report.with_suffix(".json").exists()


def test_a_late_rendering_of_d_draws_on_the_same_limits(
    root, config, github, monkeypatch
):
    """A result of D's search that the memo doesn't hold is asked for by its number
    in its replay, within the limits of the run, and left out once they are spent:
    the first read takes two requests, the issue of the sample and the rest."""
    searched(github)
    found = closed(3, 60) | {"body": "Three"}
    github.search = lambda query: [
        found | {"repository_url": f"https://api.github.com/repos/{REPOSITORY}"}
    ]

    def run_with(limits):
        monkeypatch.setattr(
            assistant.paired_runs.Limits, "of_evaluation", lambda samples: limits
        )
        engine = ArmsEngine(root, replies(20, times=2))
        _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
        return run["samples"][0]["arms"]["D"]

    arm = run_with(assistant.Limits(60.0))
    assert (arm["calls"]["requests"], arm["fallbacks"]["limit"]) == (1, 0)
    assert "i3: issue(number: 3)" in github.rendering.requests[-1]["query"]
    asked = len(github.rendering.requests)
    arm = run_with(assistant.Limits(60.0, requests=2))
    assert len(github.rendering.requests) == asked + 2
    assert (arm["calls"]["requests"], arm["fallbacks"]["limit"]) == (0, 1)


def test_the_attachments_that_evaluate_didn_t_download_are_counted_apart(
    root, config, github
):
    log = "https://github.com/user-attachments/files/101/home-assistant.log"
    github.store[20]["body"] = f"It fails.\n\n[home-assistant.log]({log})"
    # D reads the links of GitHub's rendering, as GitHub returns it for the text.
    github.store[20]["body_html"] = (
        f'<p dir="auto">It fails.</p>\n<p dir="auto"><a href="{log}">'
        "home-assistant.log</a></p>"
    )
    engine = ArmsEngine(root, replies(20, times=2))
    _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
    arms = run["samples"][0]["arms"]
    assert arms["A"]["notices"]["undownloaded"] == 1
    assert arms["D"]["notices"]["undownloaded"] == 1
    assert set(assistant.NOTICE_TITLES) == {name for name, _ in assistant.REMOVED} | {
        "undownloaded"
    }


def test_d_counts_the_requests_of_its_own_replay(root, config, github, monkeypatch):
    """A result of D's search that the memo doesn't hold is asked for in its replay;
    the request fails, and D counts it, its failure and its points."""
    searched(github)
    found_issue = closed(3, 60) | {"body": "Three"}
    github.search = lambda query: [
        found_issue | {"repository_url": f"https://api.github.com/repos/{REPOSITORY}"}
    ]
    monkeypatch.setattr(
        assistant.paired_runs.Limits,
        "of_evaluation",
        lambda samples: assistant.Limits(60.0),
    )
    github.rendering.failing = lambda aliases, request: (
        SHAPES["a 504 with an HTML page"] if "i3" in aliases else None
    )
    engine = ArmsEngine(root, replies(20, times=2))
    _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
    d = run["samples"][0]["arms"]["D"]
    assert (d["calls"]["requests"], d["calls"]["failed"]) == (1, 1)
    assert d["calls"]["points"] == assistant.FAILED_POINTS
    assert d["fallbacks"]["request"] == 1


def test_a_paired_run_takes_up_to_its_most_samples(root, config, github):
    """MOST_PAIRED samples are the most that a run may ask for: here every issue
    is skipped, so the run ends before its first replay."""
    report = root.parent / "project-paired.md"
    engine = ArmsEngine(root, {})
    skip = frozenset(range(1, 1000))
    lines, tables = assistant.evaluate_paired(
        github, config, assistant.MOST_PAIRED, "AD", skip, report, engine, DAY
    )
    assert tables == "" and lines and engine.read == []
    most = assistant.MOST_PAIRED
    with pytest.raises(assistant.AssistantError, match=f"to {most}, not {most + 1}"):
        assistant.evaluate_paired(
            github, config, assistant.MOST_PAIRED + 1, "AD", skip, report, engine, DAY
        )


def test_each_arm_records_what_its_answer_chose_and_what_it_read(
    root, config, github, monkeypatch
):
    """A answers with no duplicate and no question, D with a sure duplicate and a
    question. A, which runs first, reads the comments of the older issue and the
    releases, which the memo doesn't hold yet; D reads them from the memo, and only
    the issue that its duplicate names. A reads cleaned, so it counts no rendering,
    and each arm its own seconds."""
    clock = iter([100.0, 101.23456, 200.0, 202.5])
    monkeypatch.setattr(
        assistant.paired_runs, "time", SimpleNamespace(monotonic=lambda: next(clock))
    )
    duplicate = {"number": 7, "confidence": "high", "reason": "The same card."}
    answers = {
        20: [
            make_answer(),
            make_answer(
                duplicates=[duplicate],
                missing_information=["The version of the card."],
            ),
        ]
    }
    _, run, _ = paired(
        root, config, github, ArmsEngine(root, answers), count=1, skip=(21, 22)
    )
    arms = run["samples"][0]["arms"]
    a, d = arms["A"], arms["D"]
    assert (a["duplicates"], a["sure"], a["asks"]) == ([], None, False)
    assert (d["duplicates"], d["sure"], d["asks"]) == ([7], 7, True)
    assert (a["seconds"], d["seconds"]) == (1.235, 2.5)
    assert a["calls"] == {
        "searches": 0,
        "reads": 2,
        "requests": 0,
        "failed": 0,
        "points": 0,
        "seconds": 0.0,
    }
    assert d["calls"]["reads"] == 1
    assert set(a["fallbacks"].values()) == {0}


def test_an_arm_whose_context_fails_counts_nothing_of_it(
    root, config, github, monkeypatch
):
    real = assistant.paired_runs.write_context

    def write(then, number, mode, config, *, reading, counted):
        if reading == assistant.READING_RENDERED:
            raise assistant.AssistantError("#20 failed.")
        return real(then, number, mode, config, reading=reading, counted=counted)

    monkeypatch.setattr(assistant.paired_runs, "write_context", write)
    engine = ArmsEngine(root, replies(20, times=1))
    _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
    d = run["samples"][0]["arms"]["D"]
    assert d["failed"] == "context"
    assert set(d["fallbacks"].values()) == {0}
    assert set(d["notices"].values()) == {0}
    assert set(d["taken"].values()) == {0}
    assert (d["calls"]["requests"], d["calls"]["failed"], d["calls"]["points"]) == (
        0,
        0,
        0,
    )
    assert d["calls"]["seconds"] == 0.0


def test_an_arm_whose_duplicate_github_fails_to_read_chooses_nothing(
    root, config, github
):
    """Its answer parsed, but GitHub failed on the issue that it names: the arm
    fails, and none of its labels counts."""
    duplicate = {"number": 7, "confidence": "high", "reason": "The same card."}
    answers = {20: [make_answer(), make_answer(duplicates=[duplicate])]}
    github.fail("^GET issues/7$", assistant.GitHubError("HTTP 502"))
    _, run, _ = paired(
        root, config, github, ArmsEngine(root, answers), count=1, skip=(21, 22)
    )
    d = run["samples"][0]["arms"]["D"]
    assert d["failed"] == "github"
    assert set(map(tuple, d["choices"].values())) == {(0, 0)}
    assert (d["duplicates"], d["sure"]) == ([], None)


def test_a_sample_whose_own_text_reads_the_same_changed_only_its_context(
    root, config, github
):
    marked(github)
    github.store[20] |= {
        "body": "The live card stays empty.",
        "body_html": "<p>The live card stays empty.</p>",
    }
    engine = ArmsEngine(root, replies(20, times=2))
    _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
    (sample,) = run["samples"]
    (_, cleaned), (_, rendered) = engine.read
    assert cleaned["issue.md"] == rendered["issue.md"]
    assert (sample["own_text"], sample["context"]) == (False, True)


def test_d_counts_the_attachments_of_its_own_reading(root, config, github):
    """An attachment that the source names and the rendering doesn't show is one
    that A counts and D doesn't."""
    log = "https://github.com/user-attachments/files/101/home-assistant.log"
    github.store[20]["body"] = f"It fails.\n\n[home-assistant.log]({log})"
    github.store[20]["body_html"] = '<p dir="auto">It fails.</p>'
    engine = ArmsEngine(root, replies(20, times=2))
    _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
    arms = run["samples"][0]["arms"]
    assert arms["A"]["notices"]["undownloaded"] == 1
    assert arms["D"]["notices"]["undownloaded"] == 0


def test_a_run_without_a_rendering_or_a_text_left_out_says_so():
    with pytest.raises(assistant.AssistantError) as raised:
        assistant.paired_runs.rendered_at_all(assistant.Renderings(), 3)
    assert str(raised.value).endswith("first replay. Texts left out: 0.")


def test_the_paired_json_is_written_after_each_sample(root, config, github):
    report = root.parent / "project-paired.md"
    seen = []

    def look():
        run = json.loads(report.with_suffix(".json").read_text("utf-8"))
        seen.append((run["complete"], len(run["samples"])))

    engine = ArmsEngine(root, replies(20, 21, 22, times=2), during=look)
    lines, run, text = paired(root, config, github, engine)
    assert seen == [
        (False, 0),
        (False, 0),
        (False, 1),
        (False, 1),
        (False, 2),
        (False, 2),
    ]
    assert (run["complete"], len(run["samples"])) == (True, 3)
    assert text == assistant.render_paired_report(
        [assistant.read_paired(report.with_suffix(".json"))]
    )
    assert lines == [
        "Replayed 3 samples of the 6 closed issues read on AD, with Claude, "
        "claude-opus-5-5; 0 of the 6 replays failed.",
        f"The file of the run is in {report.with_suffix('.json')}, and its report in "
        f"{report}.",
    ]


@pytest.mark.parametrize(
    ("count", "error"),
    [(0, "from 1 to 100, not 0."), (101, "from 1 to 100, not 101.")],
)
def test_a_paired_run_takes_at_most_100_issues(config, github, count, error):
    with pytest.raises(assistant.AssistantError, match=re.escape(error)):
        assistant.evaluate_paired(
            github, config, count, "AD", frozenset(), Path("x.md"), None, DAY
        )
    assert github.calls == []


@pytest.mark.parametrize("given", ["cleaned", "rendered"])
def test_a_paired_run_refuses_any_reading_of_the_input(
    monkeypatch, tmp_path, root, github, capsys, given
):
    """A paired run reads A on cleaned and D on rendered, whatever the reading of
    the repository, so READING, which the input names, stops it before any replay;
    the input repository of Evaluate leaves READING empty (#585)."""
    code, _, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "evaluate",
        "--paired",
        "AD",
        READING=given,
    )
    assert code == 1
    assert (
        "::error::--paired reads both readings, cleaned for A and rendered for D, so "
        "it takes no READING: leave it empty." in capsys.readouterr().out
    )
    assert github.calls == []


def test_a_paired_run_without_a_sample_ends_with_a_notice(config, capsys):
    github = FakeGitHub(config)
    lines, tables = assistant.evaluate_paired(
        github, config, 3, "AD", frozenset(), Path("unused.md"), None, DAY
    )
    assert lines[-1] == assistant.REPLAYED
    assert tables == ""
    assert "::notice::Nothing to replay" in capsys.readouterr().out


def test_the_evaluate_command_replays_in_pairs(
    monkeypatch, tmp_path, root, config, github
):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    answers = {number: make_answer() for number in (20, 21, 22)}
    monkeypatch.setattr(assistant.subprocess, "run", fake_claude(answers))
    skipped = in_paired_order([20, 21, 22])[:2]
    code, _, summary = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "evaluate",
        "--paired",
        "AAD",
        "--issues",
        "1",
        "--skip",
        ",".join(map(str, skipped)),
    )
    assert code == 0
    report = tmp_path / "project-paired.md"
    run = assistant.read_paired(report.with_suffix(".json"))
    assert (run.arms, run.complete, len(run.samples)) == ("AAD", True, 1)
    assert run.skipped == tuple(sorted(skipped))
    assert report.read_text("utf-8").startswith("# Paired replays of the issue")
    assert summary.startswith("### Paired replays on owner/project\n\n- Replayed 1 ")
    # The tables of the measures follow, for the summary of the job.
    tables = report.read_text("utf-8").split("\n## The measures\n")[1]
    tables = tables.split("\n### Type\n")[1].split("\n## Duplicates")[0].rstrip()
    assert summary.rstrip().endswith(f"\n\n### Type\n{tables}")
    assert github.writes == []


def test_a_paired_report_may_not_take_the_name_of_the_file_of_its_run(
    monkeypatch, tmp_path, root, github, capsys
):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    data = (tmp_path / "run.JSON").resolve()
    code, _, _ = run_main(
        monkeypatch,
        tmp_path,
        root,
        github,
        "evaluate",
        "--paired",
        "AD",
        "--report",
        str(data),
    )
    assert code == 1
    assert (
        f"The report {data} of a paired run must not end in .json: the file of the "
        "run takes that name next to it."
    ) in " ".join(capsys.readouterr().out.split())
    assert github.writes == []


def test_the_evaluate_command_takes_skip_only_with_paired(
    monkeypatch, tmp_path, root, github, capsys
):
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/usr/bin/{name}")
    code, _, _ = run_main(
        monkeypatch, tmp_path, root, github, "evaluate", "--skip", "20"
    )
    assert code == 1
    assert "--skip leaves issues out of a paired run: add --paired." in (
        capsys.readouterr().out
    )
    assert assistant.issue_numbers("") == ()
    assert assistant.issue_numbers("12,7") == (12, 7)
    for wrong in ("12,", "a", "1 2", "12345678901"):
        with pytest.raises(assistant.cli.argparse.ArgumentTypeError):
            assistant.issue_numbers(wrong)


def test_the_seconds_of_the_renderings_are_kept_to_the_millisecond(
    root, config, github, monkeypatch
):
    """The run and the arm that asks for a rendering in its replay keep the seconds
    that their requests took, to the millisecond: here each request takes 0.1234
    seconds of the clock of the test, which moves on only while a request is sent,
    however often the reading looks at it. The run asks twice, D once, for a result
    of its search that the memo doesn't hold."""
    real = assistant.client.read_renderings
    now = [0.0]

    def reading(texts, limits, send, wait):
        def sending(request, timeout):
            now[0] += 0.1234
            return send(request, timeout)

        return real(texts, limits, sending, lambda: now[0], wait)

    monkeypatch.setattr(assistant.client, "read_renderings", reading)
    searched(github)
    found_issue = closed(3, 60) | {"body": "Three"}
    github.search = lambda query: [
        found_issue | {"repository_url": f"https://api.github.com/repos/{REPOSITORY}"}
    ]
    monkeypatch.setattr(
        assistant.paired_runs.Limits,
        "of_evaluation",
        lambda samples: assistant.Limits(60.0),
    )
    engine = ArmsEngine(root, replies(20, times=2))
    _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
    assert (run["renderings"]["requests"], run["renderings"]["seconds"]) == (2, 0.247)
    d = run["samples"][0]["arms"]["D"]["calls"]
    assert (d["requests"], d["seconds"]) == (1, 0.123)


def test_each_arm_counts_what_went_of_its_issue_and_of_the_others_together(
    root, config, github
):
    """The notices of an arm add up what went of the texts of its own issue and
    of the other issues that it reads: here an invisible character of the issue
    and one of the older issue #7, which the search finds."""
    searched(github)
    for number in (20, 7):
        github.store[number]["body"] += " a\u200bb"
    engine = ArmsEngine(root, replies(20, times=2))
    _, run, _ = paired(root, config, github, engine, count=1, skip=(21, 22))
    arms = run["samples"][0]["arms"]
    assert arms["A"]["notices"]["removed"] == arms["D"]["notices"]["removed"] == 2
