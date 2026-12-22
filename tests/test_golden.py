"""Golden files: what the assistant writes, word for word.

Every comment in both languages, the files of the context of each task, the plan
and the requests of each event, and the job summaries of the commands. A change
of a text or of its Markdown fails here until the golden file in tests/golden/
shows it; `UPDATE_GOLDEN=1 pytest tests/test_golden.py` writes the files anew,
and the diff of the pull request shows what readers see differently.
"""

import dataclasses
import importlib.util
import json
import re
from pathlib import Path

import pytest

import issue_assistant as assistant
from support import (
    BOT_USER,
    BOX_TICKED,
    BOX_UNTICKED,
    BUG_BODY,
    BUG_HTML,
    OPENED,
    SHAPES,
    FakeGitHub,
    analysis,
    assert_golden,
    at,
    discussion_comment,
    discussion_event,
    discussion_reply,
    event,
    files_of,
    golden_files,
    make_alert,
    make_answer,
    make_comment,
    make_discussion,
    make_issue,
    make_release,
    run_main,
    shown,
)

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location(
    "mkdocs_hooks", ROOT / "scripts" / "mkdocs_hooks.py"
)
assert _spec and _spec.loader
hooks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hooks)


# The comments: every kind, in every language, as the website shows them


def comment_files():
    return {
        f"comments/{example.kind}.{language}.md.txt": text
        for example in hooks.examples()
        for language, text in example.texts.items()
    }


@pytest.mark.parametrize("name", sorted(comment_files()))
def test_every_comment_reads_as_its_golden_file(name):
    assert_golden(name, comment_files()[name])


# A repository that sets [transparency] credit = false: the comments of the AI, whose
# footers link the project in the files above, without that link.
CREDITED = ("analysis", "follow-up", "answer", "discussion-answer")


def comment_files_without_credit():
    return {
        f"comments/without-credit/{example.kind}.{language}.md.txt": example.texts[
            language
        ]
        for example in hooks.examples(credit=False)
        if example.kind in CREDITED
        for language in ("en", "de")
    }


@pytest.mark.parametrize("name", sorted(comment_files_without_credit()))
def test_a_comment_without_the_credit_reads_as_its_golden_file(name):
    text = comment_files_without_credit()[name]
    assert assistant.PROJECT not in text
    assert_golden(name, text)


@pytest.mark.parametrize("kind", CREDITED)
@pytest.mark.parametrize("language", ["en", "de"])
def test_every_comment_of_the_ai_links_the_project(kind, language):
    name = f"comments/{kind}.{language}.md.txt"
    assert f"]({assistant.PROJECT})</sub>" in comment_files()[name]


# The comments page shows the summary for the maintainers below an analysis in
# Portuguese, a language of the catalogs; here it is below one in Vietnamese, which
# has none, so the assistant's own words around the AI's are English.
OTHER = "comments/maintainers.other.md.txt"


def test_a_summary_below_an_answer_in_a_language_without_a_catalog(config):
    answer = make_answer(
        language="other",
        summary="Sau một lần ném, thẻ trực tiếp vẫn trống.",
        analysis="Thẻ không nhận được sự kiện `throw`.",
        next_steps=[],
        maintainer_summary="The reporter writes in Vietnamese: the live card stays "
        "empty after a throw. The card probably misses the `throw` event; the "
        "analysis asks for the version of the card.",
    )
    body = assistant.render_analysis(
        answer,
        "reporter",
        assistant.Findings(),
        ["Phiên bản của thẻ."],
        ["bug"],
        config,
    )
    assert_golden(OTHER, body)


# The context of each task


# The context is written into config.root, which is then a copy of the sample.
@pytest.mark.usefixtures("root")
@pytest.mark.parametrize("mode", assistant.MODES)
def test_the_context_of_each_task_reads_as_its_golden_file(config, mode):
    issue = make_issue(
        body="### What happened?\n\nThe card <!-- hidden --> is empty.\n"
        "\n### Version\n\n1.9.0\n"
    )
    older = make_issue(
        7, body="### What happened?\n\nOld\n\n### Area\n\n_No response_\n"
    )
    older.update(state="closed", state_reason="completed", closed_at=at(5))
    github = FakeGitHub(config, issue, older, make_issue(8, pull_request={"url": "x"}))
    github.discussion_store = [
        {
            "number": 104,
            "title": "Testers",
            "category": {"name": "Announcements"},
            "isAnswered": None,
            "closed": False,
            "body": "Please test",
            "answer": None,
        }
    ]
    if mode in assistant.DISCUSSION_MODES:
        # The discussion #12, with a comment, its reply and a deleted account.
        github.discussion_store.append(
            make_discussion(
                12,
                body="The card <!-- hidden --> is empty. Which setting fills it?",
                comments=[
                    discussion_comment(
                        "maintainer",
                        "Which version?",
                        association="OWNER",
                        replies=[discussion_reply("asker", "1.9.0")],
                    ),
                    discussion_comment(None, "Same here"),
                ],
            )
        )
    github.comment_store[12] = [
        analysis(questions=1, days_ago=2),
        make_comment(2, "maintainer", "Which version?", 1.5, "OWNER"),
        make_comment(3, "reporter", "Still broken in 1.9.0", 1),
        make_comment(
            4,
            "maintainer",
            "/assistant ask Which file reads the version?",
            0.5,
            "OWNER",
        ),
    ]
    judged = {"maintainer-reply": 2, "release-reply": 3, "maintainer-question": 4}
    written = assistant.write_context(github, 12, mode, config, judged.get(mode))
    folder = config.root / assistant.CONTEXT
    # The rules, the engine's system prompt, and its task; a template from before
    # the system prompt gets both in one prompt.
    rules = (folder / "rules.md").read_text("utf-8")
    assert (folder / "prompt.md").read_text("utf-8") == written["task"]
    assert written["prompt"] == f"{rules}\n\n{written['task']}"
    assert (folder / "schema.json").read_text("utf-8") == written["schema"]
    assert_golden(f"context/{mode}.txt", files_of(folder))


@pytest.mark.usefixtures("root")
def test_the_context_with_related_repositories_reads_as_its_golden_file(config):
    """A first analysis in a repository with a related one: its task, its schema and
    the issues that a search there finds."""
    config = dataclasses.replace(config, related_repositories=("owner/server",))
    issue = make_issue(title="Live card stays empty", body="The card is empty.")
    found = make_issue(31, title="Empty card after a reconnect", body="Same here.")
    server = FakeGitHub(config, found, repository="owner/server")
    server.search_store[
        "repo:owner/server is:issue (live OR card OR stays OR empty)"
    ] = [found]
    github = FakeGitHub(config, issue)
    github.sibling_store["owner/server"] = server
    assistant.write_context(github, 12, "triage", config)
    assert_golden(
        "context/triage-related.txt", files_of(config.root / assistant.CONTEXT)
    )


# A picture that the reporter uploaded, as its source and as a rendering hold it.
UPLOADED = (
    "https://github.com/user-attachments/assets/0123abcd-0123-4567-89ab-0123456789ab"
)
SIGNED = (
    "https://private-user-images.githubusercontent.com/1/2-0123abcd-0123-4567-89ab-"
    "0123456789ab.png?jwt=a.b.c"
)
LOG = "https://github.com/user-attachments/files/101/home-assistant.log"


@pytest.mark.usefixtures("root")
def test_the_context_on_the_reading_rendered_reads_as_its_golden_file(config):
    """A first analysis on the reading rendered (#521), the default (#585): each text that
    GitHub rendered is the converter's Markdown of it, the fields of a form as rows
    of `### label` and an uploaded picture at the address of its source, never the
    signed one of the rendering; a comment that GitHub shows collapsed is never
    asked for, and the text whose request failed alone is left out, with the note
    of the script in its file and its excerpt in place of its words (#585)."""
    issue = make_issue(
        body="### What happened?\n\nThe card <!-- hidden --> is empty.\n\n"
        f"![shot]({UPLOADED})\n\n### Version\n\n1.9.0\n",
        body_html='<h3 dir="auto">What happened?</h3>\n<p dir="auto">The card  is '
        'empty.</p>\n<p dir="auto"><a target="_blank" rel="noopener noreferrer" '
        f'href="{SIGNED}"><img src="{SIGNED}" alt="shot" style="max-width: 100%;">'
        '</a></p>\n<h3 dir="auto">Version</h3>\n<p dir="auto">1.9.0</p>',
    )
    older = make_issue(
        7,
        body="Old **bold** text with `code`",
        body_html='<p dir="auto">Old <strong>bold</strong> text with <code '
        'class="notranslate">code</code></p>',
    )
    older.update(state="closed", state_reason="completed", closed_at=at(5))
    failing = make_issue(9, body="Its request <!-- hidden --> fails.")
    github = FakeGitHub(config, issue, older, failing)
    github.discussion_store = [
        {
            "number": 104,
            "title": "Testers",
            "category": {"name": "Q&A"},
            "isAnswered": True,
            "closed": False,
            "body": "Please *test*",
            "body_html": '<p dir="auto">Please <em>test</em></p>',
            "answer": {
                "body": "Done in 1.9.0",
                "body_html": '<p dir="auto">Done in 1.9.0</p>',
                "createdAt": at(2),
                "isMinimized": False,
            },
        }
    ]
    github.comment_store[12] = [
        make_comment(2, "maintainer", "Which version?", 1.5, "OWNER"),
        make_comment(3, "reporter", "Buy now", 1.2, minimized={"reason": "SPAM"}),
        {
            **make_comment(4, "reporter", f"Still broken: [log]({LOG})", 1),
            "body_html": f'<p dir="auto">Still broken: <a href="{LOG}">log</a></p>',
        },
    ]
    github.rendering.failing = lambda aliases, request: (
        SHAPES["a 504 with an HTML page"] if "i9" in aliases else None
    )
    assistant.write_context(
        github, 12, "triage", config, reading=assistant.READING_RENDERED
    )
    written = files_of(config.root / assistant.CONTEXT)
    assert "private-user-images" not in written and "Buy now" not in written
    assert "Its request" not in written and "fails." not in written
    assert_golden("context/triage-rendered.txt", written)


# The events: what the event job plans, and what it asks of GitHub


def opened(config, author="reporter", association="NONE", **changes):
    issue = make_issue(labels=("bug",), author=author, association=association)
    issue.update(changes)
    return FakeGitHub(config, issue), "issues", event("opened", issue, author)


def edited(config, editor="reporter", before=BUG_BODY, **changes):
    github = FakeGitHub(
        config, make_issue(labels=("bug", "needs-info", "stale"), body=before)
    )
    github.comment_store[12] = [analysis(questions=1)]
    found = github.edit(12, editor, **changes)
    payload = event("edited", github.issue(12), editor, changes=found)
    return github, "issues", payload


def commented(config, author, text, *, labels=("bug", "needs-info"), **options):
    """The comment of `author` on #12, after an analysis with a question."""
    association = options.pop("association", "NONE")
    github = FakeGitHub(config, make_issue(labels=labels, **options))
    comment = make_comment(5, author, text, 0, association)
    github.comment_store[12] = [analysis(questions=1, days_ago=2), comment]
    payload = event("created", github.issue(12), author, comment)
    return github, "issue_comment", payload


def again_after_the_box(config):
    """The reporter of #12, muted by the box of its form, lets the AI in."""
    issue = make_issue(
        labels=("bug", "needs-triage", "assistant-muted"), body=BOX_TICKED
    )
    comment = make_comment(5, "reporter", "/assistant again", 0, "NONE")
    github = FakeGitHub(config, issue)
    github.comment_store[12] = [comment]
    payload = event("created", github.issue(12), "reporter", comment)
    return github, "issue_comment", payload


def closed_unanswered(config):
    """The reporter's answer on an issue that the sweep closed without one."""
    github, name, payload = commented(
        config,
        "reporter",
        "Sorry, here is the log",
        labels=("bug", "needs-info", "stale"),
        state="closed",
    )
    github.store[12]["state_reason"] = "not_planned"
    closing = assistant.render_closed_unanswered("reporter", "en")
    github.comment_store[12].insert(1, make_comment(2, "bot", closing, 0.5))
    github.event_store[12] = [
        {"event": "closed", "actor": BOT_USER, "created_at": at(0.5)}
    ]
    payload["issue"] = github.issue(12)
    return github, name, payload


def released(config, days_ago=2):
    """The reporter's comment, two days after the release that closed the issue."""
    github, name, payload = commented(
        config, "reporter", "Still broken in v1.10.0", labels=("bug",), state="closed"
    )
    notice = assistant.render_released("reporter", make_release(), [40], "en")
    github.comment_store[12].insert(1, make_comment(2, "bot", notice, days_ago))
    github.event_store[12] = [
        {"event": "closed", "actor": BOT_USER, "created_at": at(days_ago)}
    ]
    payload["issue"] = github.issue(12)
    return github, name, payload


def commanded(config, text, *labels, author="maintainer", association="OWNER"):
    """A command on #12, whose first analysis is in German, beside the older #7."""
    github, name, payload = commented(
        config, author, text, labels=("bug", *labels), association=association
    )
    marker = assistant.render_marker("analysis", lang="de", questions=1)
    github.comment_store[12][0]["body"] = marker
    github.store[7] = make_issue(7, labels=("bug",))
    return github, name, payload


def discussed(config, **options):
    """A new discussion in a category whose questions get a first answer."""
    discussion = make_discussion(12, **options)
    github = FakeGitHub(config)
    github.discussion_store = [discussion]
    return github, "discussion", discussion_event(discussion)


def by_hand(config):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    # The reporter answered the questions of the analysis: a follow-up is due.
    github.comment_store[12] = [
        analysis(questions=1, days_ago=1),
        make_comment(2, "reporter", "Here it is", 0),
    ]
    payload = {"inputs": {"issue": "12", "mode": "follow-up"}}
    payload["sender"] = {"login": "owner", "type": "User"}
    return github, "workflow_dispatch", payload


EVENTS = {
    "opened": opened,
    "opened with the box ticked": lambda config: opened(config, body=BOX_TICKED),
    "opened with the box unticked": lambda config: opened(config, body=BOX_UNTICKED),
    "box ticked by an edit": lambda config: edited(
        config, before=BOX_UNTICKED, body=BOX_TICKED
    ),
    "box unticked by an edit": lambda config: edited(
        config, before=BOX_TICKED, body=BOX_UNTICKED
    ),
    "again of the reporter who ticked the box": again_after_the_box,
    "opened by a maintainer": lambda config: opened(config, "maintainer", "OWNER"),
    "opened by a bot": lambda config: opened(config, "renovate[bot]"),
    "pull request": lambda config: opened(config, pull_request={"url": "x"}),
    "edited by the reporter": lambda config: edited(
        config, body=f"{BUG_BODY}\nVersion 1.9.0"
    ),
    "title edited": lambda config: edited(config, title="The live card stays empty"),
    "edited by someone else": lambda config: edited(
        config, "someone", body=f"{BUG_BODY}\nMe too"
    ),
    "answer of the reporter": lambda config: commented(
        config, "reporter", "Version 2.0.2"
    ),
    "comment of someone else": lambda config: commented(config, "someone", "Me too"),
    "objection to a duplicate": lambda config: commented(
        config,
        "someone",
        "Mine is different",
        labels=("bug", "possible-duplicate"),
    ),
    "question of a maintainer": lambda config: commented(
        config,
        "maintainer",
        "Can you send the log?",
        labels=("bug", "stale"),
        association="OWNER",
    ),
    "answer that reopens": closed_unanswered,
    "comment after the release": released,
    "comment long after the release": lambda config: released(config, 31),
    "command of a maintainer": lambda config: commented(
        config, "maintainer", "/assistant mute", labels=("bug",), association="OWNER"
    ),
    "command that ends a mute": lambda config: commanded(
        config, "/assistant unmute", "assistant-muted"
    ),
    "command that names the original": lambda config: commanded(
        config, "/assistant duplicate #7"
    ),
    "command that denies a duplicate": lambda config: commanded(
        config,
        "/assistant not-duplicate",
        "possible-duplicate",
        author="reporter",
        association="NONE",
    ),
    "command that waits for the reporter": lambda config: commanded(
        config, "/assistant waiting"
    ),
    "command on an issue that waits already": lambda config: commanded(
        config, "/assistant waiting", "needs-info"
    ),
    "discussion opened": discussed,
    "discussion of a maintainer": lambda config: discussed(config, association="OWNER"),
    "discussion of a bot": lambda config: discussed(config, author="bot"),
    "question to the assistant": lambda config: commented(
        config,
        "maintainer",
        "/assistant ask Which file reads the version?",
        labels=("bug",),
        association="OWNER",
    ),
    "command the reporter may not give": lambda config: commented(
        config, "reporter", "/assistant mute"
    ),
    "answer on a muted issue": lambda config: commented(
        config,
        "reporter",
        "Version 2.0.2",
        labels=("bug", "needs-info", "assistant-muted"),
    ),
    "run by hand": by_hand,
    "unknown event": lambda config: (
        FakeGitHub(config, make_issue()),
        "issues",
        event("labeled", make_issue()),
    ),
}


def request_of(call):
    """A write to GitHub as a golden file shows it: a mutation by its name, the
    document itself being pinned by tests/test_graphql_contract.py."""
    method, target, data = call
    if method == "GRAPHQL":
        target = re.search(r"mutation[^{]*\{\s*(\w+)", target)[1]
    return [method, target, data]


@pytest.mark.parametrize("case", EVENTS)
def test_each_event_plans_as_its_golden_file(config, case):
    # The discussions of this category get a first answer; the issues don't care.
    config = dataclasses.replace(config, answer_categories=("Q&A",))
    github, name, payload = EVENTS[case](config)
    plan = assistant.handle_event(github, name, payload, config)
    done = {
        "plan": dataclasses.asdict(plan),
        "writes": github.writes,
        "requests": [request_of(call) for call in github.writes_made()],
    }
    assert_golden(f"events/{case.replace(' ', '-')}.json.txt", shown(done))


# The job summaries of the commands


def waiting_since(config, days):
    github = FakeGitHub(
        config, make_issue(labels=("bug", "needs-info"), days_ago=days + 1)
    )
    github.event_store[12] = [
        {
            "event": "labeled",
            "label": {"name": "needs-info"},
            "actor": BOT_USER,
            "created_at": at(days),
        }
    ]
    github.comment_store[12] = [analysis(questions=1, days_ago=days)]
    return github


def labels_to_change(config):
    github = FakeGitHub(config)
    github.label_store = github.label_store[1:]
    github.label_store[0]["color"] = "000000"
    return github


def stopped_by_github(config):
    github = FakeGitHub(config, make_issue())
    github.fail("^POST issues/12/comments", assistant.GitHubError("gh api: HTTP 502"))
    return github


def sweep_stopped_by_github(config):
    github = waiting_since(config, 16)
    github.fail("^POST issues/12/comments", assistant.GitHubError("gh api: HTTP 502"))
    return github


def open_alert(config):
    github = FakeGitHub(config)
    github.alert_store = [make_alert(4, "CodeQL", "js/xss", "x.js")]
    return github


def with_no_record(root):
    """The findings write the record of the alerts that they report into the
    repository's checkout, so they get a copy of their own."""
    assert not (root / assistant.FINDINGS_RECORD).exists()


def with_alert_reported(root):
    """The record of an earlier run that reported the alert of open_alert."""
    path = root / assistant.FINDINGS_RECORD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"4": OPENED}), "utf-8")


def without_gitignore(root):
    (root / ".gitignore").unlink()


def with_digest_issue(root):
    settings = root / ".github" / "issue-assistant" / "config.toml"
    settings.write_text(
        settings.read_text("utf-8") + "\n[digest]\nissue = true\n", "utf-8"
    )


def with_labels_to_offer(root):
    labels = root / ".github" / "labels.toml"
    labels.write_text(
        labels.read_text("utf-8")
        + '\n[[label]]\nname = "good first issue"\ncolor = "7057ff"\n'
        + 'description = "Good for newcomers"\ngroup = "contribution"\n',
        "utf-8",
    )


def candidate(config):
    """A triaged issue that its analysis marks as one for newcomers."""
    github = FakeGitHub(config, make_issue(labels=("bug",), days_ago=6))
    github.comment_store[12] = [analysis(days_ago=5, newcomer=1)]
    return github


ANSWER = json.dumps(make_answer(missing_information=["Which version do you run?"]))
SUITED = json.dumps(
    make_answer(
        newcomer={"fit": True, "reason": "One sentence of the guide is wrong."},
        references=[{"path": "docs/troubleshooting.md", "reason": "It says so."}],
    )
)
DIGEST_ISSUE = "digest-issue.md.txt"
SUMMARIES = {
    "event": (
        lambda config: opened(config)[0],
        ["event"],
        {"GITHUB_EVENT_NAME": "issues"},
    ),
    "apply": (
        lambda config: FakeGitHub(config, make_issue()),
        ["apply", "--issue", "12", "--mode", "triage"],
        {"RESULT": ANSWER, "ENGINE": "claude", "GITHUB_SHA": "abc"},
    ),
    "apply-candidate": (
        lambda config: FakeGitHub(config, make_issue()),
        ["apply", "--issue", "12", "--mode", "triage"],
        {"RESULT": SUITED, "ENGINE": "claude", "GITHUB_SHA": "abc"},
    ),
    "apply-dry-run": (
        lambda config: FakeGitHub(config, make_issue(), dry_run=True),
        ["apply", "--issue", "12", "--mode", "triage"],
        {"RESULT": ANSWER, "ENGINE": "claude", "GITHUB_SHA": "abc", "DRY_RUN": "true"},
    ),
    "sweep": (lambda config: waiting_since(config, 16), ["sweep"], {}),
    "sweep-digest-issue": (lambda config: waiting_since(config, 16), ["sweep"], {}),
    "sweep-candidates": (candidate, ["sweep"], {}),
    "sync-labels": (labels_to_change, ["sync-labels"], {}),
    "stopped-by-github": (
        stopped_by_github,
        ["apply", "--issue", "12", "--mode", "triage"],
        {"RESULT": ANSWER, "ENGINE": "claude", "GITHUB_SHA": "abc"},
    ),
    "sweep-incomplete": (sweep_stopped_by_github, ["sweep"], {}),
    "findings": (open_alert, ["findings"], {}),
    "findings-reported": (open_alert, ["findings"], {}),
    "check": (lambda config: None, ["check"], {}),
}
# The cases that change the files of the repository, in a copy of their own.
CHANGED_ROOTS = {
    "apply-candidate": with_labels_to_offer,
    "check": without_gitignore,
    "findings": with_no_record,
    "findings-reported": with_alert_reported,
    "sweep-candidates": with_labels_to_offer,
    "sweep-digest-issue": with_digest_issue,
}


@pytest.mark.parametrize("case", SUMMARIES)
def test_each_job_summary_reads_as_its_golden_file(
    request, monkeypatch, tmp_path, sample_root, config, case
):
    build, argv, env = SUMMARIES[case]
    github = build(config)
    if case in CHANGED_ROOTS:
        sample_root = request.getfixturevalue("root")
        CHANGED_ROOTS[case](sample_root)
    if case == "event":
        # The event job takes the area of the form from its rendering.
        github.store[12]["body_html"] = BUG_HTML
        path = tmp_path / "event.json"
        path.write_text(json.dumps(event("opened", github.issue(12))), "utf-8")
        env = {**env, "GITHUB_EVENT_PATH": str(path)}
    _, _, summary = run_main(monkeypatch, tmp_path, sample_root, github, *argv, **env)
    assert_golden(f"summaries/{case}.md.txt", summary)


def test_the_digest_issue_reads_as_its_golden_file(monkeypatch, tmp_path, root, config):
    """What a sweep, here one with the quality, writes into the issue of the digest."""
    with_digest_issue(root)
    github = waiting_since(config, 16)
    run_main(monkeypatch, tmp_path, root, github, "sweep")
    (issue,) = [item for item in github.store.values() if assistant.is_digest(item)]
    assert_golden(DIGEST_ISSUE, issue["body"])


def test_every_golden_file_has_its_test():
    names = {
        *comment_files(),
        *comment_files_without_credit(),
        OTHER,
        *(f"context/{mode}.txt" for mode in assistant.MODES),
        "context/triage-related.txt",
        "context/triage-rendered.txt",
        *(f"events/{case.replace(' ', '-')}.json.txt" for case in EVENTS),
        *(f"summaries/{case}.md.txt" for case in SUMMARIES),
        DIGEST_ISSUE,
    }
    assert golden_files() == names
