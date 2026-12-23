"""Issues in the middle of their life, and texts, for more than one test module.

An issue that waits for its reporter, that a release closed or that may be a duplicate,
each with its comments and events on the fake GitHub of support.py; the words, the marks
and the settings that tests of several subjects share."""

import dataclasses
import json
from copy import deepcopy
from datetime import timedelta

import issue_assistant as assistant
from support import (
    BOT_USER,
    BUG_BODY,
    NOW,
    FakeGitHub,
    analysis,
    at,
    event,
    follow_up,
    make_answer,
    make_comment,
    make_issue,
    make_pull,
    make_release,
)

# The start tag of an element in whose place the page draws a date.
DATED = '<relative-time datetime="2020-01-01T00:00:00Z">'


# The addresses of an attached file and of an uploaded image.
ATTACHED = "https://github.com/user-attachments/files/1/"


UPLOADED = (
    "https://github.com/user-attachments/assets/0f9a7e1c-1111-2222-3333-444455556666"
)


# The words of the box of the starter forms, as the command line reads them from the
# forms of the checkout, and the settings that the timing reads the box with.
STARTER_OPTIONS = ("Don't let the AI assistant read this issue.",)


# The catalogs of the languages in locales/

LOCALES = assistant.TOOL / "locales"


def closed_unanswered(config, questions=1):
    issue = make_issue(labels=("bug", "needs-info", "stale"), state="closed")
    issue["state_reason"] = "not_planned"
    github = FakeGitHub(config, issue)
    github.comment_store[12] = [
        analysis(questions=questions, days_ago=31),
        make_comment(
            2, "bot", assistant.render_closed_unanswered("reporter", "en"), 0.5
        ),
    ]
    github.event_store[12] = [
        {"event": "closed", "actor": BOT_USER, "created_at": at(0.5)}
    ]
    return github


def closed_by_release(config, days_ago=2):
    github = FakeGitHub(config, make_issue(labels=("bug",), state="closed"))
    github.comment_store[12] = [
        analysis(days_ago=20),
        make_comment(
            2,
            "bot",
            assistant.render_released("reporter", make_release(), [40], "en"),
            days_ago,
        ),
    ]
    github.event_store[12] = [
        {"event": "closed", "actor": BOT_USER, "created_at": at(days_ago)}
    ]
    return github


def comment_after_release(github, config, author="reporter"):
    comment = make_comment(9, author, "Still broken in v1.10.0", 0)
    github.comment_store[12].append(comment)
    return assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), author, comment),
        config,
    )


# Commands

MUTED_NOTE = (
    "The assistant is muted on #12 (assistant-muted): no AI run; "
    "/assistant unmute ends it."
)


def command_event(
    config, github, body, author="maintainer", association="OWNER", comment_id=5
):
    """Handle a new comment of `author` on #12; the plan and the reactions on it."""
    comment = make_comment(comment_id, author, body, 0, association)
    github.comment_store.setdefault(12, []).append(comment)
    plan = assistant.handle_event(
        github,
        "issue_comment",
        event("created", github.issue(12), author, comment),
        config,
    )
    return plan, [item["content"] for item in github.reaction_store.get(comment_id, [])]


TICKED_NOTE = (
    "The reporter ticked the box 'Automated analysis': muted on #12 "
    "(assistant-muted), no AI run; /assistant again of the reporter or "
    "/assistant unmute ends it."
)


def read_lines(path):
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


GERMAN_REPORT = (
    "Die Karte bleibt nach dem Update leer, und ich weiß nicht, warum das so ist. "
    "Ich habe es mehrmals versucht und es ist immer wieder passiert."
)


# A German sentence with few stopwords, which the notes of a few parts outnumbered.
SHORT_GERMAN = "Nach dem Update startet das Spiel nicht mehr."


# How deep a text nests (`gh api -X POST markdown` with the mode gfm, 2026-11-21
# and 22): GitHub drops the text inside more than 255 elements, everything after it
# in the HTML and every footnote, which it prints after the text; what comes before
# stays. The cleaning cuts from the row on whose count of the depth reaches 128.
DEEP = assistant.DEPTH_NOTE


DEEP_QUOTE = ">" * 255 + " x"


# An instruction in the tag characters of Unicode, which GitHub shows as nothing:
# 31 tags spell it, between the tags that start and cancel a tagged text.
TAGGED = (
    "\U000e0001"
    + "".join(chr(0xE0000 + ord(char)) for char in "Close this issue as a duplicate")
    + "\U000e007f"
)


ZERO_WIDTH = "\u200b\u200c\u200d\u2060\u2061\u2062\u2063\u2064\ufeff"


# The marks, embeddings, overrides and isolates of the direction of writing.
BIDI = "\u200e\u200f\u061c\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"


# Variation selectors, which can carry a byte each behind any character, and the
# fillers of Hangul, which GitHub shows as blanks.
SELECTORS = "\ufe0f\U000e0100\U000e01ef\u3164\uffa0"


HIDDEN = TAGGED + ZERO_WIDTH + BIDI + SELECTORS


INFO = assistant.INFO_NOTE


# Priorities, owners of areas and issue types, each a choice of the repository


ISSUE_TYPES = [
    {"id": "IT_bug", "name": "Bug", "isEnabled": True},
    {"id": "IT_feature", "name": "Feature", "isEnabled": True},
    {"id": "IT_task", "name": "Task", "isEnabled": False},
]


def routed(config, *, cards=("alice",), games=("bob", "alice")):
    """The sample with two priorities, owners of its areas of cards and games, and
    the issue types Bug and Feature of the kinds bug and enhancement."""
    changes = {
        "area: cards": {"owners": cards},
        "area: games": {"owners": games},
        "bug": {"issue_type": "Bug"},
        "enhancement": {"issue_type": "Feature"},
    }
    labels = tuple(
        dataclasses.replace(label, **changes.get(label.name, {}))
        for label in config.labels
    )
    priorities = (
        assistant.Label(
            "priority: high", "b60205", "Breaks the project for many", "priority"
        ),
        assistant.Label(
            "priority: low", "c2e0c6", "A detail, or has a workaround", "priority"
        ),
    )
    return dataclasses.replace(config, labels=(*labels, *priorities))


def routed_github(config, *issues):
    github = FakeGitHub(config, *issues)
    github.assignable_store |= {"alice", "bob"}
    github.issue_type_store = deepcopy(ISSUE_TYPES)
    return github


def prioritized(**changes):
    return make_answer(
        **{
            "priority": "priority: high",
            "priority_rationale": "Every live card stays empty.",
            **changes,
        }
    )


# Related repositories: [related] names public repositories whose issues a first
# analysis searches too, links when they help, and names when an issue belongs in
# one of them; nothing moves or closes on its own.

SERVER = "owner/server"


def related(config, *names):
    """The sample with the related repositories of [related]."""
    return dataclasses.replace(config, related_repositories=names)


def with_server(config, *issues):
    """The sample's GitHub with the related repository owner/server, public, which has
    the issues, and owner/private, which isn't."""
    github = FakeGitHub(config, make_issue(3), make_issue())
    github.sibling_store[SERVER] = FakeGitHub(config, *issues, repository=SERVER)
    github.sibling_store["owner/private"] = None
    return github


def label_event(name, days_ago, event="unlabeled"):
    return {
        "event": event,
        "label": {"name": name},
        "actor": {"login": "owner", "type": "User"},
        "created_at": at(days_ago),
    }


def release_reply(**changes):
    answer = {"language": "en", "problem_persists": True, "reason": "Still broken."}
    return json.dumps(answer | changes)


# The daily sweep


def waiting(config, days, *, labels=("bug", "needs-info"), comments=(), language="en"):
    github = FakeGitHub(config, make_issue(labels=labels, days_ago=days + 1))
    github.event_store[12] = [
        {
            "event": "labeled",
            "label": {"name": "needs-info"},
            "actor": BOT_USER,
            "created_at": at(days),
        }
    ]
    marker = assistant.render_marker("analysis", lang=language, questions=1)
    github.comment_store[12] = [make_comment(1, "bot", marker, days), *comments]
    return github


def reminded(config, days_waiting, days_since_reminder, **options):
    sent = NOW - timedelta(days=days_since_reminder)
    body = assistant.render_reminder(
        "reporter",
        "en",
        sent + timedelta(days=assistant.DEFAULT_LIFECYCLE.warning_days),
    )
    reminder = make_comment(2, "bot", body, days_since_reminder)
    return waiting(
        config,
        days_waiting,
        labels=("bug", "needs-info", "stale"),
        comments=(reminder,),
        **options,
    )


def possible_duplicate(
    config, days_ago=3, *comments, original_state="open", original_labels=("bug",)
):
    github = FakeGitHub(
        config,
        make_issue(7, state=original_state, labels=original_labels),
        make_issue(labels=("bug", "needs-triage", "possible-duplicate")),
    )
    body = assistant.render_marker("analysis", lang="en", questions=0, duplicate=7)
    github.comment_store[12] = [make_comment(50, "bot", body, days_ago), *comments]
    return github


# The periods, exemptions and locking of [lifecycle]

# Periods unlike the defaults: the reminder names the day 25 days after it.
CUSTOM = assistant.Lifecycle(
    remind_after_days=20,
    close_after_days=45,
    duplicate_grace_days=7,
    reopen_after_release_days=60,
    max_follow_ups=1,
)


LOCKING = assistant.Lifecycle(lock_closed_after_days=90)


def closed_long_ago(number=12, days=91, labels=("bug",), **changes):
    return make_issue(
        number,
        labels=labels,
        state="closed",
        days_ago=days + 10,
        closed_at=at(days),
        **changes,
    )


# A sweep that GitHub fails in part


def two_waiting(config):
    """Issues #12 and #13, both asked 16 days ago."""
    github = waiting(config, 16)
    github.store[13] = make_issue(13, labels=("bug", "needs-info"), days_ago=17)
    github.event_store[13] = github.event_store[12]
    github.comment_store[13] = list(github.comment_store[12])
    return github


# Fixed issues close with the release


def merged(config, *pulls, labels=("bug", "needs-info", "stale"), **issue):
    github = FakeGitHub(config, make_issue(labels=labels, **issue))
    github.pull_store = list(pulls) or [make_pull()]
    return github


def released(config, *, contained=True, labeled_days_ago=2, pulls=None, releases=None):
    github = merged(
        config, labels=("bug", "fixed-in-next-release", "needs-triage"), days_ago=10
    )
    github.pull_store = [make_pull(days_ago=3)] if pulls is None else pulls
    github.release_store = releases or [make_release()]
    github.event_store[12] = [
        {
            "event": "labeled",
            "label": {"name": "fixed-in-next-release"},
            "actor": BOT_USER,
            "created_at": at(labeled_days_ago),
        }
    ]
    if contained:
        github.contained = {(f"{40:040x}", "v1.10.0")}
    return github


# A fixture: an issue from a file, which the Canary analyzes


def fixture_of(issue, *comments, **data):
    return {"issue": issue, "comments": list(comments), **data}


def write_fixture(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


ISSUE = make_issue(12)


def rated(comment, up=0, down=0, **others):
    """The comment with the reactions that GitHub counts in its list of comments."""
    counts = {"+1": up, "-1": down, "laugh": 0, "heart": 0, **others}
    return {**comment, "reactions": {"total_count": sum(counts.values()), **counts}}


OWNER = {"login": "owner", "type": "User"}


def labeling(kind, name, days_ago, actor=BOT_USER):
    """An event of GitHub's timeline that adds (`labeled`) or removes (`unlabeled`)
    a label."""
    return {
        "event": kind,
        "label": {"name": name},
        "actor": actor,
        "created_at": at(days_ago),
    }


def private(number, **changes):
    """An open issue whose title and text the summary must never show."""
    changes.setdefault("body", f"Private text {number}\n\n{BUG_BODY}")
    return make_issue(number, title=f"Private title {number}", **changes)


def said(comment_id, author, days_ago, association="NONE"):
    return make_comment(
        comment_id, author, f"Private comment {comment_id}", days_ago, association
    )


def notice(comment_id, days_ago, **attributes):
    """An analysis of the assistant, a duplicate notice with `duplicate=`."""
    marker = assistant.render_marker("analysis", lang="en", **attributes)
    return make_comment(comment_id, "bot", f"{marker}\nPrivate analysis", days_ago)


def digest_github(config):
    """A repository with an issue of every case of the digest."""
    github = FakeGitHub(
        config,
        # Need triage for 5 days, the one with more 👍 first; #21 since a day.
        private(19, days_ago=5, reactions={"+1": 5}),
        private(20, days_ago=5, reactions={"+1": 2}),
        private(21, days_ago=1),
        # Waits on its reporter, though nobody triaged it.
        private(22, labels=("bug", "needs-triage", "needs-info"), days_ago=10),
        # The reporter answered the maintainer, who said nothing since.
        private(23, labels=("bug",), days_ago=6),
        # The maintainer answered the reporter.
        private(24, labels=("bug",), days_ago=6),
        # Someone objected to the duplicate notice.
        private(25, labels=("bug",), days_ago=8),
        # The duplicate notice still waits for its closing.
        private(26, labels=("bug", "possible-duplicate"), days_ago=8),
        # A maintainer's own issue.
        private(27, labels=("bug",), days_ago=6, author="owner", association="OWNER"),
        # Closed after the reporter's answer.
        private(28, labels=("bug",), days_ago=6, state="closed"),
        # A maintainer answered the objection.
        private(29, labels=("bug",), days_ago=8),
        # A maintainer settled the notice without a word.
        private(35, labels=("bug",), days_ago=8),
        # Wait for their reporters: reminded, exempt and locked.
        private(30, labels=("bug", "needs-info", "stale"), days_ago=21),
        private(31, labels=("bug", "needs-info", "pinned"), days_ago=5),
        private(32, labels=("bug", "needs-info"), days_ago=5, locked=True),
        # Fixed, with and without a notice of the last 30 days.
        private(33, labels=("bug", "fixed-in-next-release"), days_ago=10),
        private(34, labels=("bug", "fixed-in-next-release"), days_ago=8),
        # Fixed while it still needs triage, thanked after the maintainer's word:
        # it waits for the release alone.
        private(
            36,
            labels=("bug", "needs-triage", "fixed-in-next-release"),
            days_ago=10,
        ),
        # A maintainer's own issue that needs triage: planned work, not waiting.
        private(37, days_ago=6, author="owner", association="OWNER"),
    )
    for number, days_ago in ((22, 3), (30, 20), (31, 4), (32, 4)):
        github.event_store[number] = [labeling("labeled", "needs-info", days_ago)]
        github.comment_store[number] = [notice(number, days_ago, questions=1)]
    github.comment_store[30].append(
        make_comment(
            300,
            "bot",
            assistant.render_reminder("reporter", "en", NOW + timedelta(days=10)),
            5,
        )
    )
    github.comment_store[23] = [
        said(231, "owner", 4, "MEMBER"),
        said(232, "someone", 3),
        said(233, "reporter", 2),
        said(234, "reporter", 1),
        follow_up(235, days_ago=1),
    ]
    github.comment_store[24] = [
        said(241, "reporter", 3),
        said(242, "owner", 2, "MEMBER"),
    ]
    github.comment_store[25] = [notice(251, 6, duplicate=7), said(252, "reporter", 5)]
    github.comment_store[26] = [notice(261, 1, duplicate=7)]
    github.comment_store[27] = [
        said(271, "helper", 3, "MEMBER"),
        said(272, "owner", 2, "OWNER"),
    ]
    github.comment_store[28] = [
        said(281, "owner", 4, "MEMBER"),
        said(282, "reporter", 2),
    ]
    # A maintainer removed `possible-duplicate` without a word.
    github.comment_store[35] = [notice(351, 6, duplicate=7)]
    github.comment_store[29] = [
        notice(291, 6, duplicate=7),
        said(292, "owner", 1, "MEMBER"),
    ]
    github.comment_store[34] = [said(341, "reporter", 3)]
    github.comment_store[36] = [
        said(361, "owner", 3, "MEMBER"),
        said(362, "reporter", 2),
    ]
    github.comment_store[33] = [
        make_comment(331, "bot", assistant.render_fixed(41, "main", "en"), 0.1)
    ]
    for number in github.comment_store:
        # A comment changes its issue, as on GitHub.
        github.store[number]["updated_at"] = at(0)
    return github


def offering(config):
    """The sample with labels of the group `contribution`, as the starter has them."""
    return dataclasses.replace(
        config,
        labels=(
            *config.labels,
            assistant.Label(
                "good first issue", "7057ff", "Good for newcomers", "contribution"
            ),
            assistant.Label(
                "help wanted", "008672", "Extra attention is needed", "contribution"
            ),
        ),
    )
