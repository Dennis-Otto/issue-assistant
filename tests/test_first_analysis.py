"""The first analysis: its comment, its duplicates and its runs again."""

import dataclasses
import json
from datetime import timedelta
from urllib.parse import urlsplit

import pytest
from markdown_it import MarkdownIt

import issue_assistant as assistant
from oracle import problems
from scenes import LOCALES, label_event, prioritized, routed, routed_github
from support import (
    BOT_USER,
    BUG_BODY,
    NOW,
    FakeGitHub,
    analysis,
    make_answer,
    make_comment,
    make_discussion,
    make_follow_up,
    make_issue,
    server_error,
    stray_problems,
)

# The first analysis


def test_the_first_analysis_is_posted_with_labels_and_a_rationale(config):
    github = FakeGitHub(config, make_issue())
    answer = make_answer(areas=["area: cards", "area: games"])
    done = assistant.apply_answer(
        github, "triage", 12, json.dumps(answer), config, "abc"
    )
    (body,) = github.posted(12)
    assert body.startswith(
        "<!-- issue-assistant:analysis lang=en questions=0 engine=claude -->"
    )
    assert "Thanks for the report, @reporter!" in body
    assert "### Summary\n\nThe live card stays empty after a throw." in body
    assert "### Worth trying\n\n- Reload the dashboard." in body
    assert "### Information needed" not in body
    assert "Automated first analysis by Claude," in body
    assert "Labels: `area: cards`, `area: games`." in body
    assert github.labels_of(12) == {"bug", "needs-triage", "area: cards", "area: games"}
    assert github.rationales[(12, "L_area: games")] == (
        "The live card shows nothing after a throw."
    )
    assert done[0] == "Analysis on #12; labels added: area: cards, area: games."


def test_what_the_reporter_can_do_comes_before_the_reasons(config):
    """On a phone, the analysis fills two screens: the steps and the questions, which
    are for the reporter, stand above it."""
    github = FakeGitHub(config, make_issue())
    answer = make_answer(
        missing_information=["The log."],
        references=[{"path": "docs/troubleshooting.md", "reason": "Diagnostics."}],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    headings = [
        line.removeprefix("### ")
        for line in body.splitlines()
        if line.startswith("### ")
    ]
    assert headings == [
        "Summary",
        "Worth trying",
        "Information needed",
        "First analysis",
        "Where to look",
    ]


def test_a_reply_to_a_word_of_thanks_stands_without_a_heading(config):
    """An issue that only says thanks has nothing to sum up and nothing to try."""
    github = FakeGitHub(config, make_issue(labels=("needs-triage",)))
    answer = make_answer(
        kind="feedback",
        summary=" ",
        analysis="Good to hear that the cards work for you.",
        next_steps=[],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "###" not in body
    assert "every issue as well.\n\nGood to hear that the cards work for you." in body


NOTICE = "https://github.com/owner/project/blob/HEAD/SUPPORT.md"


@pytest.mark.parametrize(
    ("language", "words"),
    [
        (
            "en",
            "It can be wrong; the maintainers decide. Labels: `area: cards`. "
            f"[How the assistant works]({NOTICE}#what-happens-with-your-issue) · A 👍 "
            "or 👎 on this comment tells the maintainers whether it helped. · "
            f"[issue assistant]({assistant.PROJECT})</sub>\n",
        ),
        (
            "de",
            "Sie kann falsch sein; die Maintainer entscheiden. Labels: `area: cards`. "
            f"[So arbeitet der Assistent]({NOTICE}#what-happens-with-your-issue) · Ein "
            "👍 oder 👎 auf diesen Kommentar zeigt den Maintainern, ob er geholfen "
            f"hat. · [Issue-Assistent]({assistant.PROJECT})</sub>\n",
        ),
    ],
)
def test_the_footer_explains_the_assistant_and_asks_whether_it_helped(
    config, language, words
):
    """A reporter who meets the assistant finds out what it is, and the maintainers,
    by the reactions, whether its analyses help."""
    github = FakeGitHub(config, make_issue())
    answer = make_answer(language=language)
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert body.endswith(words)
    # A link into the repository, as the cleaning keeps them, and nothing else.
    link = f"{NOTICE}#what-happens-with-your-issue"
    assert assistant.allowed_url(link, config)
    assert assistant.sanitize(f"[x]({link})", config) == f"[x]({link})"
    assert stray_problems(body, set(), config) == []


def test_the_footer_of_a_follow_up_asks_too(config):
    github = FakeGitHub(config, make_issue())
    github.comment_store[12] = [
        analysis(questions=1),
        make_comment(2, "reporter", "Log", 0),
    ]
    answer = json.dumps(make_follow_up())
    assistant.apply_answer(github, "follow-up", 12, answer, config, "abc")
    (body,) = github.posted(12)
    assert body.endswith(
        "<sub>🤖 Automated follow-up by Claude. It can be wrong; the maintainers "
        f"decide. [How the assistant works]({NOTICE}#what-happens-with-your-issue) · "
        "A 👍 or 👎 on this comment tells the maintainers whether it helped. · "
        f"[issue assistant]({assistant.PROJECT})</sub>\n"
    )


def test_the_footer_of_a_duplicate_notice_says_that_a_thumbs_down_objects(config):
    # A 👎 on the notice keeps the issue open, so the footer says so.
    github = FakeGitHub(config, make_issue(7, labels=("bug",)), make_issue())
    answer = make_answer(
        duplicates=[{"number": 7, "confidence": "high", "reason": "The same."}]
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert (
        "whether it helped; a 👎 also keeps the issue open. · "
        f"[issue assistant]({assistant.PROJECT})</sub>"
    ) in body


@pytest.mark.parametrize(
    ("notices", "support", "link"),
    [
        # A notice without the part on what happens with an issue: the whole file.
        (("SUPPORT.md",), "# Support\n\nClaude by Anthropic reads issues.\n", NOTICE),
        (("./SUPPORT.md",), None, f"{NOTICE}#what-happens-with-your-issue"),
        (
            ("docs/troubleshooting.md", "SUPPORT.md"),
            None,
            "https://github.com/owner/project/blob/HEAD/docs/troubleshooting.md",
        ),
        # A file that isn't there, which check reports, or outside the repository.
        (("docs/missing.md",), None, None),
        (("../SUPPORT.md",), None, None),
        (("/etc/SUPPORT.md",), None, None),
        ((), None, None),
    ],
)
def test_the_footer_links_the_first_notice_to_reporters(
    config, root, notices, support, link
):
    if support is not None:
        (root / "SUPPORT.md").write_text(support, encoding="utf-8")
    settings = dataclasses.replace(config, notices=notices)
    assert assistant.notice_link(settings) == link
    ask = "A 👍 or 👎 on this comment tells the maintainers whether it helped."
    credit = f"[issue assistant]({assistant.PROJECT})"
    expected = f"[How the assistant works]({link}) · {ask}" if link else ask
    assert assistant.invitation("en", settings) == f"{expected} · {credit}"
    # Without the credit, the footer ends with what it asks.
    settings = dataclasses.replace(settings, credit=False)
    assert assistant.invitation("en", settings) == expected


def test_the_footer_links_no_file_outside_the_repository_that_exists(config, root):
    """Not even one that is there: a file above the checkout, or one of the system,
    such as /etc/passwd on Linux, is no notice of the repository."""
    (root.parent / "outside.md").write_text("# Outside\n", encoding="utf-8")
    for name in ("../outside.md", "/etc/passwd"):
        settings = dataclasses.replace(config, notices=(name,))
        assert assistant.notice_link(settings) is None


def test_an_english_comment_links_the_first_notice_before_one_named_en(config, root):
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs/SUPPORT.en.md").write_text("# Help\n", encoding="utf-8")
    settings = dataclasses.replace(config, notices=("SUPPORT.md", "docs/SUPPORT.en.md"))
    assert assistant.notice_link(settings) == f"{NOTICE}#what-happens-with-your-issue"


def test_the_anchors_of_the_notice_are_those_of_its_templates():
    # install writes the notices from these templates, in English and in German.
    for language, anchor in [("en", assistant.NOTICE_ANCHOR)] + sorted(
        assistant.NOTICE_ANCHORS.items()
    ):
        suffix = "" if language == "en" else f".{language}"
        template = assistant.TEMPLATES / f"SUPPORT-notice{suffix}.md"
        assert next(iter(assistant.headings(template))) == anchor


GERMAN_NOTICE = "## Was mit deinem Issue geschieht\n\nClaude von Anthropic liest.\n"


@pytest.mark.parametrize(
    ("notices", "german", "language", "link"),
    [
        # A German comment links the German notice, at its German heading, as
        # homedarts-for-autodarts lists docs/troubleshooting.de.md.
        (
            ("SUPPORT.md", "docs/SUPPORT.de.md"),
            GERMAN_NOTICE,
            "de",
            f"{NOTICE.removesuffix('SUPPORT.md')}docs/SUPPORT.de.md"
            "#was-mit-deinem-issue-geschieht",
        ),
        # A German notice with the English heading still links that part.
        (
            ("SUPPORT.md", "./docs/SUPPORT.DE.md"),
            "## What happens with your issue\n",
            "de",
            f"{NOTICE.removesuffix('SUPPORT.md')}docs/SUPPORT.DE.md"
            "#what-happens-with-your-issue",
        ),
        # One without that part, such as a German troubleshooting guide that only names
        # the AI: the first file, whose part says how the assistant works.
        (
            ("SUPPORT.md", "docs/SUPPORT.de.md"),
            "# Hilfe\n",
            "de",
            f"{NOTICE}#what-happens-with-your-issue",
        ),
        # Without that part anywhere, the whole file in the language.
        (
            ("docs/missing.md", "docs/SUPPORT.de.md"),
            "# Hilfe\n",
            "de",
            f"{NOTICE.removesuffix('SUPPORT.md')}docs/SUPPORT.de.md",
        ),
        # An English comment, or one in a language without a notice, links the first
        # file, as does a German one whose notice is missing or outside the repository.
        (
            ("SUPPORT.md", "docs/SUPPORT.de.md"),
            GERMAN_NOTICE,
            "en",
            f"{NOTICE}#what-happens-with-your-issue",
        ),
        (
            ("SUPPORT.md", "docs/SUPPORT.de.md"),
            GERMAN_NOTICE,
            "fr",
            f"{NOTICE}#what-happens-with-your-issue",
        ),
        (
            ("SUPPORT.md", "docs/missing.de.md", "../SUPPORT.de.md"),
            None,
            "de",
            f"{NOTICE}#what-happens-with-your-issue",
        ),
        # A notice that isn't Markdown: the whole file.
        (
            ("docs/SUPPORT.txt",),
            GERMAN_NOTICE,
            "de",
            f"{NOTICE.removesuffix('SUPPORT.md')}docs/SUPPORT.txt",
        ),
        # Without the first file, which check reports, the German one still helps.
        (
            ("docs/missing.md", "docs/SUPPORT.de.md"),
            GERMAN_NOTICE,
            "de",
            f"{NOTICE.removesuffix('SUPPORT.md')}docs/SUPPORT.de.md"
            "#was-mit-deinem-issue-geschieht",
        ),
    ],
)
def test_a_comment_links_the_notice_in_its_language(
    config, root, notices, german, language, link
):
    if german is not None:
        (root / "docs").mkdir(exist_ok=True)
        (root / notices[-1].removeprefix("./")).write_text(german, encoding="utf-8")
    settings = dataclasses.replace(config, notices=notices)
    assert assistant.notice_link(settings, language) == link
    assert link in assistant.invitation(language, settings)
    duplicate = assistant.render_duplicate(7, "maintainer", language, settings)
    assert f"]({link})" in duplicate


@pytest.mark.parametrize("path", sorted(LOCALES.glob("*.toml")), ids=lambda p: p.stem)
def test_the_credit_of_every_catalog_links_the_project_and_nothing_else(path, config):
    credit = assistant.say(path.stem, "credit", project=assistant.PROJECT)
    # One link, to the address of the project, with no mention, reference or HTML:
    # the oracle of tests/oracle.py judges it, as it judges all the comments.
    assert problems(credit, set(), config) == [f"link to {assistant.PROJECT}"]
    parts = urlsplit(assistant.PROJECT)
    assert (parts.scheme, parts.netloc) == ("https", "github.com")
    assert parts.path == f"/{assistant.ACTION}"


@pytest.mark.parametrize("credit", [True, False])
def test_the_credit_reaches_the_analysis_that_is_posted_unless_it_is_off(
    config, credit
):
    settings = dataclasses.replace(config, credit=credit)
    github = FakeGitHub(settings, make_issue())
    answer = json.dumps(make_answer())
    assistant.apply_answer(github, "triage", 12, answer, settings, "abc")
    (body,) = github.posted(12)
    assert (f"[issue assistant]({assistant.PROJECT})</sub>" in body) is credit
    assert (assistant.PROJECT in body) is credit
    assert stray_problems(body, set(), settings) == []


def test_the_kind_is_corrected_while_nobody_triaged_the_issue(config):
    github = FakeGitHub(config, make_issue())
    answer = json.dumps(make_answer(kind="question", areas=[]))
    assistant.apply_answer(github, "triage", 12, answer, config, "abc")
    assert github.labels_of(12) == {"question", "needs-triage"}
    triaged = FakeGitHub(config, make_issue(labels=("bug",)))
    assistant.apply_answer(triaged, "triage", 12, answer, config, "abc")
    assert triaged.labels_of(12) == {"bug", "question"}


def person_event(name, change, *, actor="owner", days_ago=0.5):
    return label_event(name, days_ago, change) | {"actor": {"login": actor}}


@pytest.mark.parametrize("mode", ["triage", "follow-up"])
def test_a_label_that_a_maintainer_changed_stays_as_they_left_it(config, mode):
    """A new analysis and a follow-up bring back neither the area that the maintainer
    took away nor the kind that they replaced, whether the issue still needs triage or
    not."""
    for labels in (("enhancement", "needs-triage"), ("enhancement",)):
        github = FakeGitHub(config, make_issue(labels=labels))
        github.comment_store[12] = [
            analysis(questions=1, days_ago=1),
            make_comment(2, "reporter", "Version 1.9.0.", 0.1),
        ]
        github.event_store[12] = [
            person_event("area: cards", "unlabeled"),
            person_event("bug", "unlabeled"),
            person_event("enhancement", "labeled"),
        ]
        answer = make_answer() if mode == "triage" else make_follow_up()
        answer["areas"] = ["area: cards", "area: setup"]
        assistant.apply_answer(
            github, mode, 12, json.dumps(answer), config, "abc", repeat=True
        )
        assert github.labels_of(12) >= {*labels, "area: setup"}
        assert github.labels_of(12).isdisjoint({"area: cards", "bug"})


def test_a_kind_that_a_maintainer_gave_stays_the_only_one(config):
    """Also before the first analysis, which would take it for the choice of the form,
    and with its issue type."""
    config = routed(config, cards=())
    issue = make_issue(
        labels=("enhancement", "needs-triage"), type={"id": "IT_x", "name": "Feature"}
    )
    github = routed_github(config, issue)
    github.event_store[12] = [person_event("enhancement", "labeled")]
    answer = json.dumps(prioritized(kind="bug", priority="none"))
    assistant.apply_answer(github, "triage", 12, answer, config, "abc")
    assert github.labels_of(12) == {"enhancement", "needs-triage", "area: cards"}
    assert github.store[12]["type"]["name"] == "Feature"


def test_a_kind_that_a_maintainer_took_away_makes_room_for_another(config):
    github = FakeGitHub(config, make_issue(labels=("needs-triage",)))
    github.event_store[12] = [person_event("bug", "unlabeled")]
    answer = json.dumps(make_answer(kind="question", areas=[]))
    assistant.apply_answer(github, "triage", 12, answer, config, "abc")
    assert github.labels_of(12) == {"needs-triage", "question"}


def test_an_issue_that_a_maintainer_cleared_of_spam_stays_clear(config):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    github.event_store[12] = [person_event("invalid", "unlabeled")]
    answer = json.dumps(make_follow_up(kind="spam"))
    done = assistant.apply_answer(
        github, "follow-up", 12, answer, config, "abc", repeat=True
    )
    assert done == [
        "#12 looks like spam, but a maintainer decided on invalid already: nothing "
        "done."
    ]
    assert github.labels_of(12) == {"bug"} and not github.writes_made()


def test_the_labels_of_the_form_and_of_a_bot_are_no_choice_of_a_person(config):
    """GitHub names the reporter as the one who added the labels of the form, within
    seconds of the opening; a label that they changed later, as a maintainer who
    reports an issue may, is one."""
    issue = make_issue()
    opened = assistant.created(issue)
    form = label_event("bug", 0, "labeled") | {"actor": issue["user"]}

    def at_second(seconds):
        moment = opened + timedelta(seconds=seconds)
        return {**form, "created_at": moment.isoformat()}

    github = FakeGitHub(config, issue)
    for event_, changed in (
        (at_second(2), set()),
        (at_second(60), set()),
        (at_second(61), {"bug"}),
        ({**at_second(2), "actor": {"login": "owner"}}, {"bug"}),
        ({**at_second(90), "actor": BOT_USER}, set()),
        ({**at_second(90), "actor": None}, {"bug"}),
        ({**at_second(90), "event": "assigned"}, set()),
        ({**at_second(90), "event": "unlabeled", "label": None}, {""}),
    ):
        github.event_store[12] = [event_]
        assert assistant.changed_by_people(github, issue) == changed, event_
    # So the first analysis corrects the kind of the form.
    github.event_store[12] = [at_second(2)]
    answer = json.dumps(make_answer(kind="question", areas=[]))
    assistant.apply_answer(github, "triage", 12, answer, config, "abc")
    assert github.labels_of(12) == {"question", "needs-triage"}


def test_questions_mark_the_issue_as_waiting(config):
    github = FakeGitHub(config, make_issue())
    answer = make_answer(missing_information=["Which version runs?", " "])
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "questions=1" in body
    assert "### Information needed" in body
    assert "- Which version runs?\n\nWithout an answer" in body
    assert "needs-info" in github.labels_of(12)


@pytest.mark.parametrize("kind", ["enhancement", "feedback"])
def test_kinds_marked_not_to_ask_are_never_asked(config, kind):
    github = FakeGitHub(config, make_issue(labels=(kind, "needs-triage")))
    answer = make_answer(kind=kind, missing_information=["Why?"])
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "questions=0" in body and "Information needed" not in body
    assert "needs-info" not in github.labels_of(12)


def test_every_kind_gets_thanks(config):
    github = FakeGitHub(config, make_issue())
    assistant.apply_answer(
        github, "triage", 12, json.dumps(make_answer(kind="feedback")), config, "abc"
    )
    assert "Thanks for testing and for the feedback" in github.posted(12)[0]
    assert assistant.thanks("en", "chore", "x") == "Thanks for opening this issue, @x!"
    assert assistant.thanks("de", "chore", "x") == "Danke für dein Issue, @x!"


def test_a_german_issue_gets_a_german_analysis(config):
    github = FakeGitHub(config, make_issue())
    github.discussion_store = [make_discussion(104)]
    answer = make_answer(
        language="de",
        missing_information=["Welche Version?"],
        related=[{"kind": "discussion", "number": 104, "reason": "Der Aufruf."}],
        references=[{"path": "src/app.py", "line": 4, "reason": "Der Wurf."}],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "- #104 (Diskussion): Der Aufruf.\n" in body
    assert "- [`src/app.py`, Zeile 4](" in body
    assert "Danke für deine Meldung, @reporter!" in body
    assert "### Fehlende Informationen" in body
    assert "Automatische Erstanalyse von Claude" in body


@pytest.mark.parametrize(
    "original",
    [
        make_issue(7, labels=("bug",)),
        make_issue(7, association="MEMBER"),
    ],
    ids=["triaged", "opened by a maintainer"],
)
def test_a_sure_duplicate_of_an_open_older_issue_gets_the_notice(config, original):
    github = FakeGitHub(config, original, make_issue())
    answer = make_answer(
        duplicates=[{"number": 7, "confidence": "high", "reason": "Same card as @x."}]
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "duplicate=7" in body.splitlines()[0]
    assert (
        "### Possible duplicate\n\nThis looks like a duplicate of #7: Same card as `@x`."
        in body
    )
    assert "closes as a duplicate of #7 in 3 days" in body
    assert "possible-duplicate" in github.labels_of(12)
    assert not github.suggestions


def test_a_sure_duplicate_of_an_untriaged_issue_is_only_suggested(config):
    """Anyone can open an issue whose text steers every later analysis, which reads
    it in issues.jsonl; only an original that a maintainer opened or triaged can
    close another reporter's issue."""
    github = FakeGitHub(config, make_issue(7), make_issue(12))
    answer = make_answer(
        duplicates=[{"number": 7, "confidence": "high", "reason": "Same card."}]
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "Possible duplicate" not in body and "duplicate=" not in body
    assert "- #7: Same card." in body
    assert [item["duplicate"] for item in github.suggestions] == ["I_7"]
    assert "possible-duplicate" not in github.labels_of(12)


def test_other_duplicate_candidates_become_one_suggestion_and_related_issues(config):
    closed = make_issue(5, state="closed")
    closed["state_reason"] = "completed"
    unplanned = make_issue(6, state="closed")
    unplanned["state_reason"] = "not_planned"
    github = FakeGitHub(config, closed, unplanned, make_issue(7), make_issue(12))
    answer = make_answer(
        duplicates=[
            {"number": 6, "confidence": "high", "reason": "Closed as not planned."},
            {"number": 5, "confidence": "high", "reason": "Fixed before."},
            {"number": 7, "confidence": "medium", "reason": "Similar."},
        ]
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "Possible duplicate" not in body
    assert "- #6: Closed as not planned.\n- #5: Fixed before.\n- #7: Similar." in body
    # The first candidate that may become a duplicate is suggested to the maintainer.
    assert [item["duplicate"] for item in github.suggestions] == ["I_5"]
    assert "possible-duplicate" not in github.labels_of(12)


def test_a_candidate_that_does_not_count_hides_none_after_it(config):
    """An issue that doesn't exist, a newer one, the issue itself and one named twice
    are skipped, each before one that counts."""
    triaged = ("bug",)
    github = FakeGitHub(
        config,
        *(make_issue(number, labels=triaged) for number in (5, 6, 7)),
        make_issue(12),
        make_issue(14, labels=triaged),
    )
    github.discussion_store = [make_discussion(104)]

    def named(number, **more):
        return {"number": number, "reason": f"Reason {number}.", **more}

    answer = make_answer(
        duplicates=[
            named(99, confidence="high"),
            named(14, confidence="high"),
            named(5, confidence="medium"),
        ],
        related=[
            named(5, kind="issue"),
            named(12, kind="issue"),
            named(6, kind="issue"),
            named(6, kind="issue"),
            named(104, kind="discussion"),
        ],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert (
        "### Related\n\n- #5: Reason 5.\n- #6: Reason 6.\n"
        "- #104 (discussion): Reason 104.\n"
    ) in body
    assert [item["duplicate"] for item in github.suggestions] == ["I_5"]
    answer = make_answer(
        duplicates=[
            named(5, confidence="medium"),
            named(5, confidence="medium"),
            named(7, confidence="high"),
        ]
    )
    github.comment_store.clear()
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    assert "duplicate=7" in github.posted(12)[0].splitlines()[0]


def test_the_reasons_on_the_timeline_are_cleaned_like_comments(config):
    """GitHub shows the rationale of labels and of a suggested duplicate on the
    timeline of the issue, where the engine's words mention nobody either."""
    github = FakeGitHub(config, make_issue(5), make_issue(12))
    answer = make_answer(
        label_rationale="Like #5, ask\n@octocat <b>now</b>.",
        duplicates=[
            {
                "number": 5,
                "confidence": "medium",
                "reason": "Same as @octocat's\n\n![x](https://evil.example/x.png)",
            }
        ],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    assert github.rationales[(12, "L_area: cards")] == "Like `#5`, ask `@octocat` now."
    assert [item["rationale"] for item in github.suggestions] == [
        "Same as `@octocat`'s x"
    ]
    spam = FakeGitHub(config, make_issue(12))
    answer = make_answer(kind="spam", label_rationale="Buy at\nhttps://evil.example")
    assistant.apply_answer(spam, "triage", 12, json.dumps(answer), config, "abc")
    assert spam.rationales[(12, "L_invalid")] == "Buy at `https://evil.example`"


def test_a_candidate_named_twice_is_listed_once(config):
    github = FakeGitHub(config, make_issue(7), make_issue(12))
    answer = make_answer(
        next_steps=[],
        duplicates=[
            {"number": 7, "confidence": "medium", "reason": "Similar."},
            {"number": 7, "confidence": "medium", "reason": "Again."},
        ],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert body.count("- #7:") == 1 and "Again" not in body
    assert "Worth trying" not in body


def test_the_original_after_newer_and_unknown_candidates_gets_the_notice(config):
    """The engine lists its candidates in any order."""
    github = FakeGitHub(
        config, make_issue(7, labels=("bug",)), make_issue(12), make_issue(20)
    )
    answer = make_answer(
        duplicates=[
            {"number": 20, "confidence": "high", "reason": "Newer issue."},
            {"number": 99, "confidence": "high", "reason": "Does not exist."},
            {"number": 7, "confidence": "high", "reason": "Same card."},
        ]
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "duplicate=7" in body.splitlines()[0]
    assert "possible-duplicate" in github.labels_of(12)


def test_every_candidate_counts_whatever_comes_before_it(config):
    """A candidate named twice, the sure duplicate, and the issue itself among the
    related ones end no list: the candidates and related issues after them count."""
    github = FakeGitHub(
        config,
        make_issue(3),
        make_issue(5),
        make_issue(7, labels=("bug",)),
        make_issue(12),
    )
    answer = make_answer(
        duplicates=[
            {"number": 7, "confidence": "high", "reason": "Same card."},
            {"number": 7, "confidence": "high", "reason": "Again."},
            {"number": 5, "confidence": "medium", "reason": "Similar."},
        ],
        related=[
            {"kind": "issue", "number": 12, "reason": "Itself."},
            {"kind": "issue", "number": 3, "reason": "The same card."},
        ],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "duplicate=7" in body.splitlines()[0]
    assert "- #5: Similar.\n- #3: The same card." in body
    assert [item["duplicate"] for item in github.suggestions] == ["I_5"]


def test_newer_unknown_and_the_same_issue_are_no_duplicates(config):
    github = FakeGitHub(config, make_issue(12), make_issue(20))
    answer = make_answer(
        duplicates=[
            {"number": 20, "confidence": "high", "reason": "Newer issue."},
            {"number": 12, "confidence": "high", "reason": "Itself."},
            {"number": 99, "confidence": "high", "reason": "Does not exist."},
        ]
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "Possible duplicate" not in body and "Related" not in body
    assert not github.suggestions


def test_related_issues_and_discussions_are_checked(config):
    github = FakeGitHub(
        config, make_issue(3), make_issue(12), make_issue(4, pull_request={"url": "x"})
    )
    github.discussion_store = [{"number": 104}]
    answer = make_answer(
        related=[
            {"kind": "issue", "number": 3, "reason": "Same card, see #3 and #104."},
            {"kind": "discussion", "number": 104, "reason": "The call for testers."},
            {"kind": "discussion", "number": 105, "reason": "Missing."},
            {"kind": "issue", "number": 4, "reason": "A pull request."},
            {"kind": "issue", "number": 3, "reason": "Twice."},
        ]
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert (
        "### Related\n\n- #3: Same card, see #3 and #104.\n"
        "- #104 (discussion): The call for testers.\n\n"
    ) in body
    assert "#105" not in body and "#4" not in body and "Twice" not in body


def test_references_are_listed_once(config):
    github = FakeGitHub(config, make_issue())
    answer = make_answer(
        references=[
            {
                "path": "docs/troubleshooting.md",
                "anchor": "no-realtime-updates",
                "reason": "A.",
            },
            {
                "path": "docs/troubleshooting.md",
                "anchor": "no-realtime-updates",
                "reason": "B.",
            },
            {"path": "nowhere.md", "reason": "Missing."},
        ]
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert body.count("troubleshooting.md#no-realtime-updates") == 1
    assert "### Where to look" in body and "nowhere" not in body


# Five files to look at, each a link of its own.
FIVE_REFERENCES = [
    {"path": "src/app.py", "line": line, "reason": f"Line {line}."}
    for line in range(1, 4)
] + [
    {"path": "docs/troubleshooting.md", "anchor": "setup", "reason": "Set-up."},
    {"path": "SUPPORT.md", "reason": "Support."},
]


def test_many_links_fold_into_one_line_below_the_questions(config):
    """A first analysis with five links buried its questions: more than three fold,
    so that the questions for the reporter stay in view."""
    github = FakeGitHub(config, make_issue(3), make_issue(7), make_issue())
    answer = make_answer(
        missing_information=["Which version?"],
        related=[
            {"kind": "issue", "number": 3, "reason": "The same card."},
            {"kind": "issue", "number": 7, "reason": "The same throw."},
        ],
        references=FIVE_REFERENCES[:2],
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    fold = body.index("<details><summary>Where to look: 4 links</summary>\n\n")
    assert body.index("### Information needed") < fold
    assert body.index("### Related") > fold and body.index("### Where to look") > fold
    assert "Line 2.\n\n</details>\n\n<sub>" in body
    assert stray_problems(body, {3, 7}, config) == []


def test_three_links_stay_open(config):
    github = FakeGitHub(config, make_issue())
    answer = make_answer(references=FIVE_REFERENCES[:3])
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "<details>" not in body and "### Where to look\n\n- [`src/app.py`" in body


def test_many_files_of_a_follow_up_fold_in_german(config):
    github = FakeGitHub(config, make_issue())
    github.comment_store[12] = [
        analysis(questions=1),
        make_comment(2, "reporter", "Log", 0),
    ]
    answer = make_follow_up(language="de", references=FIVE_REFERENCES)
    assistant.apply_answer(github, "follow-up", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "<details><summary>Zum Nachlesen: 5 Links</summary>\n\n" in body
    assert "### Zum Nachlesen\n\n- [`src/app.py`, Zeile 1]" in body
    assert stray_problems(body, set(), config) == []


def test_the_fold_shows_as_github_reads_it():
    """GitHub reads the Markdown inside the fold, between the blank lines."""
    body = assistant.link_sections("en", ["#3: A.", "#7: B."], ["`a`: C.", "`b`: D."])
    tokens = MarkdownIt("commonmark").parse(body)
    kinds = [token.type for token in tokens]
    assert kinds[0] == "html_block" and kinds[-1] == "html_block"
    assert kinds.count("heading_open") == 2 and kinds.count("list_item_open") == 4
    assert assistant.link_sections("en", [], []) == ""


@pytest.mark.parametrize(
    ("sensitive", "language", "notice"),
    [
        ("secret", "en", "> [!WARNING]\n> This issue seems to show a secret"),
        ("secret", "de", "> [!WARNING]\n> Dieses Issue scheint ein Geheimnis"),
        ("personal", "en", "> [!NOTE]\n> This issue seems to show personal data"),
        ("personal", "de", "> [!NOTE]\n> Dieses Issue scheint persönliche Daten"),
    ],
)
def test_sensitive_data_gets_a_notice_that_fits(config, sensitive, language, notice):
    github = FakeGitHub(config, make_issue())
    answer = json.dumps(make_answer(sensitive_data=sensitive, language=language))
    assistant.apply_answer(github, "triage", 12, answer, config, "abc")
    (body,) = github.posted(12)
    assert notice in body and body.count("> [!") == 1
    replace = {"en": "replace the secret", "de": "ersetze das Geheimnis"}[language]
    assert (replace in body) == (sensitive == "secret")


@pytest.mark.parametrize(
    ("sensitive", "notice"),
    [
        ("secret", "> [!WARNING]\n> Dieses Issue scheint ein Geheimnis"),
        ("personal", "> [!NOTE]\n> Dieses Issue scheint persönliche Daten"),
    ],
)
def test_a_follow_up_warns_of_sensitive_data_in_its_language(config, sensitive, notice):
    github = FakeGitHub(config, make_issue())
    github.comment_store[12] = [
        analysis(questions=1),
        make_comment(2, "reporter", "Das Log", 0),
    ]
    answer = json.dumps(make_follow_up(sensitive_data=sensitive, language="de"))
    assistant.apply_answer(github, "follow-up", 12, answer, config, "abc")
    (body,) = github.posted(12)
    assert notice in body and body.count("> [!") == 1


def test_an_issue_without_sensitive_data_gets_no_notice(config):
    github = FakeGitHub(config, make_issue())
    answer = json.dumps(make_answer())
    assistant.apply_answer(github, "triage", 12, answer, config, "abc")
    assert "> [!" not in github.posted(12)[0]


def test_a_possible_vulnerability_is_not_discussed_in_public(config):
    github = FakeGitHub(config, make_issue(7), make_issue())
    answer = make_answer(
        security_report=True,
        missing_information=["Which endpoint?"],
        duplicates=[{"number": 7, "confidence": "high", "reason": "Same."}],
        label_rationale="An SQL injection in the id parameter of /login.",
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert "> [!CAUTION]" in body
    assert "(https://github.com/owner/project/security/policy)" in body
    assert "Summary" not in body and "First analysis" not in body
    assert github.labels_of(12) & {"needs-info", "possible-duplicate"} == set()
    # The timeline shows a fixed rationale, not the engine's words about it.
    assert set(github.rationales.values()) == {
        "Possible security report; see the security policy."
    }
    assert not github.suggestions


def test_spam_is_marked_without_a_comment(config):
    github = FakeGitHub(config, make_issue())
    done = assistant.apply_answer(
        github, "triage", 12, json.dumps(make_answer(kind="spam")), config, "abc"
    )
    assert not github.posted(12)
    assert "invalid" in github.labels_of(12)
    assert "spam" in done[0]


def test_an_issue_is_analyzed_once_unless_started_by_hand(config):
    github = FakeGitHub(
        config, make_issue(labels=("bug", "needs-triage", "area: cards"))
    )
    github.comment_store[12] = [analysis()]
    answer = json.dumps(make_answer())
    done = assistant.apply_answer(github, "triage", 12, answer, config, "abc")
    assert done == ["#12 already has this triage; nothing posted."]
    assistant.apply_answer(github, "triage", 12, answer, config, "abc", repeat=True)
    assert len(github.posted(12)) == 1


@pytest.mark.parametrize("change", [{"state": "closed"}, {"locked": True}])
def test_closed_and_locked_issues_get_nothing(config, change):
    github = FakeGitHub(config, make_issue(**change))
    done = assistant.apply_answer(
        github, "triage", 12, json.dumps(make_answer()), config, "abc"
    )
    assert done == ["#12 is closed or locked; nothing posted."]
    assert not github.writes_made()


CLOSED_DRY_RUN = (
    "#12 is closed or locked: a real run posts nothing there; this dry run shows "
    "what it would post on an open issue."
)


@pytest.mark.parametrize("change", [{"state": "closed"}, {"locked": True}])
def test_a_dry_run_shows_what_it_would_post_on_a_closed_or_locked_issue(config, change):
    """The check of a release on a closed issue of another person: the summary
    shows the comment and the labels, and nothing reaches the issue."""
    github = FakeGitHub(config, make_issue(**change), dry_run=True)
    answer = json.dumps(make_answer(missing_information=["Log?"]))
    done = assistant.apply_answer(github, "triage", 12, answer, config, "abc")
    assert done[0] == CLOSED_DRY_RUN
    assert done[1].startswith("Analysis on #12; labels added: area: cards")
    assert github.writes == [
        "add area: cards to #12",
        "comment on #12",
        "add needs-info to #12",
    ]
    assert github.previews[0].startswith("<!-- issue-assistant:analysis")
    assert not github.writes_made()


def test_a_dry_run_on_a_closed_issue_keeps_the_one_comment_rule(config):
    """Without the override, a closed issue that has its analysis gets no second
    one in the summary either, as an open one would."""
    github = FakeGitHub(config, make_issue(state="closed"), dry_run=True)
    github.comment_store[12] = [analysis(1, days_ago=1)]
    done = assistant.apply_answer(
        github, "triage", 12, json.dumps(make_answer()), config, "abc"
    )
    assert done[0] == CLOSED_DRY_RUN
    assert done[1].startswith("#12 already has this triage")
    assert github.previews == []
    assert not github.writes_made()


def test_a_dry_run_on_a_closed_issue_shows_no_refused_answer(config):
    """What the checks refuse never reaches the summary, closed issue or not."""
    github = FakeGitHub(config, make_issue(state="closed"), dry_run=True)
    with pytest.raises(assistant.AssistantError):
        assistant.apply_answer(github, "triage", 12, "not json", config, "abc")
    assert github.previews == []
    assert not github.writes_made()


def test_an_answer_for_a_pull_request_is_refused(config):
    github = FakeGitHub(config, make_issue(pull_request={"url": "x"}))
    with pytest.raises(assistant.AssistantError, match="pull request"):
        assistant.apply_answer(
            github, "triage", 12, json.dumps(make_answer()), config, "abc"
        )


def test_the_engine_signs_its_comments(config):
    github = FakeGitHub(config, make_issue())
    assistant.apply_answer(
        github, "triage", 12, json.dumps(make_answer()), config, "abc", engine=""
    )
    assert "engine=claude" in github.posted(12)[0].splitlines()[0]
    with pytest.raises(assistant.AssistantError, match="Unknown engine llama"):
        assistant.apply_answer(
            github,
            "triage",
            12,
            json.dumps(make_answer()),
            config,
            "abc",
            engine="llama",
        )


@pytest.mark.parametrize("engine", ["codex", "gemini", "copilot"])
def test_every_engine_signs_its_comments_with_its_name(config, engine):
    github = FakeGitHub(config, make_issue())
    answer = json.dumps(make_answer())
    assistant.apply_answer(github, "triage", 12, answer, config, "abc", engine=engine)
    (comment,) = github.posted(12)
    assert f"engine={engine}" in comment.splitlines()[0]
    assert assistant.ENGINES[engine].name in comment


def test_a_dry_run_only_previews_the_comment(config):
    github = FakeGitHub(config, make_issue(), dry_run=True)
    answer = json.dumps(make_answer(missing_information=["Log?"]))
    assistant.apply_answer(github, "triage", 12, answer, config, "abc")
    assert not github.writes_made()
    # The labels come before the comment, so it is never left without them; only
    # needs-info waits for the question that it is about.
    assert github.writes == [
        "add area: cards to #12",
        "comment on #12",
        "add needs-info to #12",
    ]
    assert github.previews[0].startswith("<!-- issue-assistant:analysis")


# The summary for the maintainers: an answer in a language that they don't read,
# [maintainers] language, folds one in theirs below its text.

VIETNAMESE = make_answer(
    language="other",
    summary="Sau một lần ném, thẻ trực tiếp vẫn trống.",
    analysis="Có lẽ thẻ không nhận được sự kiện `throw`.",
    missing_information=["Bạn đang dùng phiên bản nào?"],
    maintainer_summary="The reporter writes in Vietnamese: the live card stays empty "
    "after a throw, as @octocat saw in #3. The card probably misses the `throw` "
    "event; the analysis asks for the version.",
)


def test_an_issue_in_vietnamese_gets_a_folded_summary_in_english(config):
    """Vietnamese has no catalog: the AI answers with other, and the fold is the
    same as below an answer in a language of the catalogs."""
    github = FakeGitHub(config, make_issue(3), make_issue())
    assistant.apply_answer(github, "triage", 12, json.dumps(VIETNAMESE), config, "abc")
    (body,) = github.posted(12)
    assert body.startswith(
        "<!-- issue-assistant:analysis lang=other maint=en questions=1 engine=claude"
    )
    fold = body.index("<details><summary>For the maintainers, in English</summary>\n\n")
    assert body.index("### Information needed") < fold
    # Its text is cleaned as every text of the AI, and the issue that it names, and
    # that exists, stays a link.
    assert (
        "after a throw, as `@octocat` saw in #3. The card probably misses the "
        "`throw` event; the analysis asks for the version.\n\n</details>\n\n<sub>"
    ) in body
    assert stray_problems(body, {3}, config) == []


def test_the_summary_for_the_maintainers_is_in_their_language(config):
    """Maintainers who read German get the fold in German, also below an analysis
    in English, and the marker records their language."""
    german = dataclasses.replace(config, maintainer_language="de")
    answer = make_answer(maintainer_summary="Die Karte bleibt nach einem Wurf leer.")
    body = assistant.render_analysis(
        answer, "reporter", assistant.Findings(), [], ["bug"], german
    )
    assert body.startswith("<!-- issue-assistant:analysis lang=en maint=de ")
    assert "### Summary\n\n" in body
    assert (
        "<details><summary>Für die Maintainer, auf Deutsch</summary>\n\n"
        "Die Karte bleibt nach einem Wurf leer.\n\n</details>\n\n<sub>"
    ) in body


def test_an_answer_in_the_maintainers_language_gets_no_summary(config, capsys):
    """A German issue in a repository whose maintainers read German: the summary
    would only repeat the analysis, so the apply job leaves it out and says so."""
    german = dataclasses.replace(config, maintainer_language="de")
    github = FakeGitHub(german, make_issue())
    answer = make_answer(
        language="de",
        summary="Die Karte bleibt leer.",
        maintainer_summary="Die Karte bleibt nach einem Wurf leer.",
    )
    assistant.apply_answer(github, "triage", 12, json.dumps(answer), german, "abc")
    (body,) = github.posted(12)
    assert "<details>" not in body and "Wurf" not in body
    assert "maint=" not in body.partition("\n")[0]
    assert (
        "::notice::Left out the engine's summary for the maintainers: its answer is "
        "in their language, German, already.\n"
    ) in capsys.readouterr().out
    # Nor does a comment rendered from such an answer without the checks fold it.
    assert assistant.for_maintainers(answer, german) == ""
    parsed = assistant.parse_answer("triage", json.dumps(answer), german)
    assert parsed["maintainer_summary"] == ""


@pytest.mark.parametrize("language", ["pt", "other"])
def test_an_empty_summary_for_the_maintainers_folds_nothing(config, capsys, language):
    answer = make_answer(language=language, maintainer_summary=" \n ")
    assert assistant.parse_answer("triage", json.dumps(answer), config) == answer
    body = assistant.render_analysis(
        answer, "reporter", assistant.Findings(), [], [], config
    )
    assert "<details>" not in body and "maint=" not in body
    assert capsys.readouterr().out == ""


def test_a_possible_vulnerability_gets_no_summary_for_the_maintainers(config):
    answer = make_answer(
        language="pt",
        security_report=True,
        maintainer_summary="The token leaks in the log of the hub.",
    )
    body = assistant.render_analysis(
        answer, "reporter", assistant.Findings(), [], ["bug"], config
    )
    assert "[!CAUTION]" in body and "leaks" not in body
    assert "maint=" not in body.partition("\n")[0]


def test_a_follow_up_in_another_language_folds_the_summary_too(config):
    github = FakeGitHub(config, make_issue())
    github.comment_store[12] = [
        analysis(questions=1),
        make_comment(2, "reporter", "O log está abaixo.", 0),
    ]
    answer = make_follow_up(
        language="pt",
        reply="O log mostra que o evento chega.",
        references=FIVE_REFERENCES,
        maintainer_summary="The reporter sent the log, which shows that the event "
        "arrives.",
    )
    assistant.apply_answer(github, "follow-up", 12, json.dumps(answer), config, "abc")
    (body,) = github.posted(12)
    assert body.startswith(
        "<!-- issue-assistant:follow-up lang=pt maint=en questions=0 engine=claude"
    )
    links = body.index("<details><summary>Onde olhar: 5 links</summary>")
    fold = body.index("<details><summary>For the maintainers, in English</summary>")
    assert links < fold
    assert "which shows that the event arrives.\n\n</details>\n\n<sub>" in body
    assert stray_problems(body, set(), config) == []


def test_the_fold_of_the_summary_shows_as_github_reads_it(config):
    """GitHub reads the Markdown inside the fold, between the blank lines."""
    answer = make_answer(language="fr", maintainer_summary="See `chart.refresh`.")
    tokens = MarkdownIt("commonmark").parse(assistant.for_maintainers(answer, config))
    assert [token.type for token in tokens] == [
        "html_block",
        "paragraph_open",
        "inline",
        "paragraph_close",
        "html_block",
    ]


@pytest.mark.parametrize("mode", assistant.MODES)
def test_the_answers_that_reporters_read_have_a_summary_for_the_maintainers(
    config, mode
):
    """Only the answers that the assistant posts in the reporter's language: an
    analysis, a follow-up and a first answer in Discussions. A maintainer's question
    gets its answer in the language of the question."""
    schema = assistant.answer_schema(mode, config)
    if mode in {"triage", "follow-up", "discussion-answer"}:
        assert schema["properties"]["maintainer_summary"] == {
            "type": "string",
            "maxLength": 700,
        }
        assert "maintainer_summary" in schema["required"]
    else:
        assert "maintainer_summary" not in schema["properties"]


def test_a_summary_for_the_maintainers_of_more_than_700_characters_is_refused(config):
    answer = make_answer(language="pt", maintainer_summary="x" * 701)
    with pytest.raises(assistant.AssistantError, match="maintainer_summary"):
        assistant.parse_answer("triage", json.dumps(answer), config)


@pytest.mark.parametrize(
    ("code", "hint"),
    [
        ("pt-BR", 'did you mean "pt"?'),
        ("de_CH", 'did you mean "de"?'),
        ("EN", 'did you mean "en"?'),
        ("zh-CN", 'did you mean "zh"?'),
        ("zh-TW", 'did you mean "zh-Hant"?'),
        ("zh_hk", 'did you mean "zh-Hant"?'),
        ("tw-zh", "known: " + ", ".join(f'"{c}"' for c in assistant.LANGUAGES)),
        ("sv", "known: " + ", ".join(f'"{c}"' for c in assistant.LANGUAGES)),
    ],
)
def test_check_names_a_language_of_the_maintainers_without_a_catalog(
    config, code, hint
):
    custom = dataclasses.replace(config, maintainer_language=code)
    assert assistant.check_config(custom) == [
        f".github/issue-assistant/config.toml: [maintainers] language {code!r} is "
        f"no code of a catalog in locales/; {hint}"
    ]
    # Until it is fixed, the other commands write for maintainers who read English.
    assert assistant.maintainers(custom) == "en"
    german = dataclasses.replace(config, maintainer_language="de")
    assert assistant.maintainers(german) == "de"
    assert assistant.check_config(german) == []


def test_the_prompt_names_the_language_of_the_maintainers(config, root):
    german = dataclasses.replace(config, maintainer_language="de")
    assistant.write_context(FakeGitHub(german, make_issue()), 12, "triage", german)
    rules = (german.root / ".issue-assistant" / "rules.md").read_text("utf-8")
    assert "The maintainers read German, which may not be" in rules
    assert 'and `language` is not `"de"`, write it in German, for' in rules
    assert "{maintainers" not in rules


# Runs again after GitHub failed


def sure_duplicate(**changes):
    return json.dumps(
        make_answer(
            missing_information=["Which version?"],
            duplicates=[{"number": 7, "confidence": "high", "reason": "Same."}],
            **changes,
        )
    )


@pytest.mark.parametrize(
    "failing",
    ["addLabelsToLabelable|^POST issues/12/labels", "^POST issues/12/comments"],
)
def test_an_analysis_that_github_stopped_is_completed_by_a_run_again(config, failing):
    # A maintainer triaged the original, so that the duplicate is announced.
    github = FakeGitHub(config, make_issue(7, labels=("bug",)), make_issue())
    github.fail(failing, server_error())
    with pytest.raises(assistant.GitHubError, match="HTTP 502"):
        assistant.apply_answer(github, "triage", 12, sure_duplicate(), config, "abc")
    assert not github.posted(12)
    github.failures.clear()
    assistant.apply_answer(github, "triage", 12, sure_duplicate(), config, "abc")
    (body,) = github.posted(12)
    assert body.startswith(
        "<!-- issue-assistant:analysis lang=en questions=1 engine=claude duplicate=7 -->"
    )
    assert github.labels_of(12) == {
        "bug",
        "needs-triage",
        "area: cards",
        "needs-info",
        "possible-duplicate",
    }


@pytest.mark.parametrize("mode", ["triage", "follow-up"])
def test_a_question_that_github_failed_to_post_never_waits_for_an_answer(config, mode):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    if mode == "follow-up":
        github.comment_store[12] = [
            analysis(questions=1, days_ago=2),
            make_comment(2, "reporter", "Log", 1),
        ]
        answer = make_follow_up(missing_information=["Which version?"])
    else:
        answer = make_answer(missing_information=["Which version?"])
    github.fail("^POST issues/12/comments", server_error())
    with pytest.raises(assistant.GitHubError, match="HTTP 502"):
        assistant.apply_answer(github, mode, 12, json.dumps(answer), config, "abc")
    assert "needs-info" not in github.labels_of(12)
    github.failures.clear()
    # Nobody runs the job again: the sweep neither reminds nor closes.
    assert assistant.sweep(github, NOW + timedelta(days=40)) == []
    assert not github.posted(12)
    assert github.store[12]["state"] == "open"


def test_a_run_again_adds_the_labels_of_the_analysis_without_a_second_comment(config):
    # GitHub failed the labels after the comment: needs-info, which follows the
    # question, or, in an earlier version, all of them.
    github = FakeGitHub(config, make_issue(7), make_issue())
    github.comment_store[12] = [analysis(questions=1, duplicate=7, days_ago=1)]
    # Only a change after the analysis is someone's decision.
    github.event_store[12] = [label_event("needs-info", 2)]
    done = assistant.apply_answer(github, "triage", 12, sure_duplicate(), config, "abc")
    assert done == [
        "#12 already has this triage; no second comment, labels added: "
        "area: cards, needs-info, possible-duplicate."
    ]
    assert not github.posted(12)
    assert github.labels_of(12) == {
        "bug",
        "needs-triage",
        "area: cards",
        "needs-info",
        "possible-duplicate",
    }
    # The rationale of the labels is the one of the new answer.
    assert github.rationales[(12, "L_area: cards")] == (
        "The live card shows nothing after a throw."
    )
    done = assistant.apply_answer(github, "triage", 12, sure_duplicate(), config, "abc")
    assert done == ["#12 already has this triage; nothing posted."]


def test_a_run_again_follows_the_analysis_not_the_new_answer(config):
    # The analysis asked nothing and found no duplicate; the new answer does both.
    github = FakeGitHub(config, make_issue(7), make_issue())
    github.comment_store[12] = [analysis(questions=0)]
    assistant.apply_answer(github, "triage", 12, sure_duplicate(), config, "abc")
    assert github.labels_of(12) == {"bug", "needs-triage", "area: cards"}
    assert not github.suggestions


def test_a_run_again_keeps_the_labels_that_someone_changed_since_the_analysis(
    config,
):
    github = FakeGitHub(
        config, make_issue(7), make_issue(labels=("question", "needs-triage"))
    )
    github.comment_store[12] = [analysis(questions=1, duplicate=7, days_ago=2)]
    github.event_store[12] = [
        label_event("bug", 1),
        label_event("question", 1, "labeled"),
        label_event("area: cards", 1),
        label_event("needs-info", 1),
        label_event("possible-duplicate", 1),
    ]
    done = assistant.apply_answer(github, "triage", 12, sure_duplicate(), config, "abc")
    assert done == ["#12 already has this triage; nothing posted."]
    assert github.labels_of(12) == {"question", "needs-triage"}
    assert not github.writes_made()


@pytest.mark.parametrize("by", ["comment", "edit"])
def test_a_run_again_doesn_t_wait_for_a_reporter_who_answered(config, by):
    github = FakeGitHub(config, make_issue(labels=("bug", "needs-triage")))
    github.comment_store[12] = [analysis(questions=1, days_ago=2)]
    github.clock = NOW - timedelta(days=1)
    if by == "comment":
        github.comment_store[12].append(
            make_comment(2, "reporter", "Version 1.9.0.", 1)
        )
    else:
        github.edit(12, "reporter", body=f"{BUG_BODY}\nVersion 1.9.0")
    github.clock = NOW
    assistant.apply_answer(
        github, "triage", 12, json.dumps(make_answer()), config, "abc"
    )
    assert github.labels_of(12) == {"bug", "needs-triage", "area: cards"}


def test_a_run_again_completes_the_labels_of_a_follow_up(config):
    github = FakeGitHub(config, make_issue(labels=("bug",)))
    follow = assistant.render_marker("follow-up", lang="en", questions=1)
    github.comment_store[12] = [
        analysis(questions=1, days_ago=2),
        make_comment(2, "reporter", "Log", 1),
        make_comment(3, "bot", follow, 0.5),
    ]
    answer = make_follow_up(areas=["area: setup"])
    done = assistant.apply_answer(
        github, "follow-up", 12, json.dumps(answer), config, "abc"
    )
    assert done == [
        "#12 already has this follow-up; no second comment, labels added: "
        "area: setup, needs-info."
    ]
    assert not github.posted(12)
    assert github.labels_of(12) == {"bug", "area: setup", "needs-info"}


def test_a_run_again_that_reads_spam_changes_nothing(config):
    github = FakeGitHub(config, make_issue())
    github.comment_store[12] = [analysis()]
    done = assistant.apply_answer(
        github, "triage", 12, json.dumps(make_answer(kind="spam")), config, "abc"
    )
    assert done == ["#12 already has this triage; nothing posted."]
    assert not github.writes_made()
