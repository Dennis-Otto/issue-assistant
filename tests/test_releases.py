"""Fixed issues, which close with the release that ships the fix."""

import json
from datetime import timedelta

import pytest

import issue_assistant as assistant
from scenes import label_event, merged, released
from support import (
    BOT_USER,
    NOW,
    REPOSITORY,
    FakeGitHub,
    at,
    fake_gh,
    make_comment,
    make_issue,
    make_pull,
    make_release,
    release_history,
)


def test_a_merged_fix_marks_the_issue_until_the_release(config):
    github = merged(config)
    assert assistant.sweep(github, NOW) == [
        "#12: fixed by #40; closes with the next release."
    ]
    (notice,) = github.posted(12)
    assert notice.startswith("<!-- issue-assistant:fixed pull=40 -->\n")
    assert "Fixed by #40, which is now on `main`. The fix ships with the next" in notice
    assert github.labels_of(12) == {"bug", "fixed-in-next-release"}
    assert github.store[12]["state"] == "open"
    # The next run finds the label and says nothing again.
    assert assistant.sweep(github, NOW) == []


def test_a_feature_request_hears_what_was_implemented_not_fixed(config):
    """A feature request had no problem to fix: the notice of the merge says what
    a pull request implemented, under the same marker, which the sweeps and the
    digest read for either kind."""
    github = merged(config, labels=("enhancement", "needs-triage"))
    assert assistant.sweep(github, NOW) == [
        "#12: fixed by #40; closes with the next release."
    ]
    (notice,) = github.posted(12)
    assert notice == (
        "<!-- issue-assistant:fixed pull=40 -->\n"
        "Implemented by #40, which is now on `main`. It ships with the next "
        "release; this issue closes then, with a link to it.\n"
    )
    assert assistant.sweep(github, NOW) == []


@pytest.mark.parametrize("muted", [False, True])
def test_the_release_tells_a_feature_request_how_to_use_it(config, muted):
    github = released(config)
    kinds = ["enhancement", "fixed-in-next-release"] + ["assistant-muted"] * muted
    github.store[12]["labels"] = [{"name": name} for name in kinds]
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    (comment,) = github.posted(12)
    assert comment.startswith("<!-- issue-assistant:released tag=v1.10.0 -->\n")
    where = "for the maintainers," if muted else "within 30 days and the issue reopens,"
    assert comment.endswith(
        "v1.10.0) with #40. @reporter, update to this version to use it. If something "
        f"is missing, write a comment here {where} or open a new issue.\n"
    )


@pytest.mark.parametrize(
    ("labels", "issue_type", "feature"),
    [
        (("enhancement",), None, True),
        (("enhancement", "needs-triage"), {"name": "Task"}, True),
        ((), {"name": "Feature"}, True),
        # A tester's report, which praises as often as it asks for something.
        (("feedback",), None, True),
        (("bug", "feedback"), None, False),
        (("bug", "enhancement"), None, False),
        (("bug",), {"name": "Feature"}, False),
        (("documentation",), None, False),
        ((), None, False),
        ((), {"name": "Task"}, False),
    ],
)
def test_only_a_request_for_a_feature_without_the_kind_of_a_bug_is_one(
    labels, issue_type, feature
):
    """The words of a fix stay the default: they fit a bug, a gap in the
    documentation or an issue without a kind; the label `bug` wins over the rest."""
    issue = make_issue(labels=labels, type=issue_type)
    assert assistant.requests_a_feature(issue) is feature


@pytest.mark.parametrize("language", assistant.LANGUAGES)
def test_every_language_tells_a_feature_request_other_words(language):
    release = make_release()
    for muted in (False, True):
        problem = assistant.render_released(
            "reporter", release, [40], language, muted=muted
        )
        feature = assistant.render_released(
            "reporter", release, [40], language, muted=muted, feature=True
        )
        assert problem.split("\n")[0] == feature.split("\n")[0]
        assert problem != feature and "#40" in feature
    fixed = assistant.render_fixed(40, "main", language)
    implemented = assistant.render_fixed(40, "main", language, feature=True)
    assert fixed.split("\n")[0] == implemented.split("\n")[0]
    assert fixed != implemented and "#40" in implemented and "`main`" in implemented


def test_the_notice_of_a_fix_speaks_the_reporter_s_language(config):
    github = merged(config, labels=("bug",))
    german = assistant.render_marker("analysis", lang="de")
    github.comment_store[12] = [make_comment(1, "bot", german, 2)]
    assistant.mark_fixed(github, NOW)
    assert "Behoben durch #40, jetzt auf `main`." in github.posted(12)[0]


@pytest.mark.parametrize(
    "case",
    [
        "other branch",
        "too old",
        "other repository",
        "closed",
        "closed since the query",
        "locked",
        "removed",
    ],
)
def test_some_merged_fixes_mark_nothing(config, case):
    pull = make_pull(
        base="release" if case == "other branch" else "main",
        days_ago=15 if case == "too old" else 1,
    )
    if case == "other repository":
        pull["closingIssuesReferences"]["nodes"][0]["repository"] = {
            "nameWithOwner": "someone/else"
        }
    if case == "closed since the query":
        # GitHub listed the issue as open, and it closed before its read.
        pull["closingIssuesReferences"]["nodes"][0]["state"] = "OPEN"
    github = merged(
        config,
        pull,
        state="closed" if case.startswith("closed") else "open",
        locked=case == "locked",
    )
    if case == "removed":
        # The maintainer removed the label after the notice of this pull request.
        github.comment_store[12] = [
            make_comment(5, "bot", assistant.render_fixed(40, "main", "en"), 1)
        ]
    assert assistant.mark_fixed(github, NOW) == []
    assert github.posted(12) == []


def test_only_this_repository_s_recent_fixes_on_the_default_branch_mark(config):
    # An old fix that someone commented on lately, one into another branch, and
    # one that names an issue of another repository first.
    old = make_pull(38, days_ago=20, updatedAt=at(0.5))
    other_branch = make_pull(39, days_ago=2, base="release")
    new = make_pull(41, fixes=("someone/else#12", 12), days_ago=1)
    github = merged(config, old, other_branch, new, labels=("bug",), days_ago=30)
    assert assistant.mark_fixed(github, NOW) == [
        "#12: fixed by #41; closes with the next release."
    ]
    (notice,) = github.posted(12)
    assert notice.startswith("<!-- issue-assistant:fixed pull=41 -->\n")


def test_a_closed_issue_that_a_fix_names_costs_no_request(config):
    # GitHub closed #12 at the merge, and #13 is still open.
    github = merged(config, make_pull(fixes=(12, 13)), labels=("bug",), state="closed")
    github.store[13] = make_issue(13, labels=("bug",))
    assert assistant.mark_fixed(github, NOW) == [
        "#13: fixed by #40; closes with the next release."
    ]
    reads = [path for method, path, _ in github.calls if method == "GET"]
    assert "issues/13" in reads
    assert not any(path.startswith("issues/12") for path in reads)


def test_a_fix_merged_exactly_14_days_ago_still_marks(config):
    github = merged(config, make_pull(days_ago=14), labels=("bug",), days_ago=30)
    assert assistant.mark_fixed(github, NOW) == [
        "#12: fixed by #40; closes with the next release."
    ]


def test_a_fix_at_the_edge_of_the_lookback_closes_with_the_release_that_ships_it(
    config,
):
    # The sweep began a minute before it labeled the issue, and the fix was merged
    # a second within the lookback of that beginning; v1.9.0 shipped it since.
    began = NOW - timedelta(minutes=1)
    pull = make_pull(days_ago=14)
    pull["mergedAt"] = pull["updatedAt"] = assistant.stamp(
        began - assistant.MERGE_LOOKBACK + timedelta(seconds=1)
    )
    github = merged(config, pull, labels=("bug",), days_ago=30)
    github.release_store = release_history(10, 2)
    github.contained = {(f"{40:040x}", "v1.9.0"), (f"{40:040x}", "v1.10.0")}
    assert assistant.mark_fixed(github, began) == ["#12: closed, released in v1.9.0."]
    (comment,) = github.posted(12)
    assert "with the fix from #40." in comment


def test_the_notice_of_an_earlier_fix_doesn_t_stop_the_next_one(config):
    # #39 didn't fix it all, and the maintainer removed the label after its notice.
    github = merged(config, make_pull(days_ago=1), labels=("bug",), days_ago=30)
    github.comment_store[12] = [
        make_comment(5, "reporter", "Still broken with #39.", 3),
        make_comment(6, "bot", assistant.render_fixed(39, "main", "en"), 4),
    ]
    assert assistant.mark_fixed(github, NOW) == [
        "#12: fixed by #40; closes with the next release."
    ]


def test_a_busy_repository_marks_a_fix_on_a_later_page(config):
    # 199 pull requests merged in the last 13 days, and 51 before the lookback.
    pulls = [make_pull(400 - age, (), days_ago=age * 0.065) for age in range(199)]
    pulls += [make_pull(150 - age, (), days_ago=15 + age * 0.05) for age in range(51)]
    # The 140th newest fixes #12, on the second page, and the 5th newest #13.
    pulls[139]["closingIssuesReferences"] = make_pull()["closingIssuesReferences"]
    pulls[4]["closingIssuesReferences"] = make_pull(fixes=(13,))[
        "closingIssuesReferences"
    ]
    github = merged(config, *pulls, labels=("bug",), days_ago=30)
    github.store[13] = make_issue(13, labels=("bug",), days_ago=30)
    assert assistant.mark_fixed(github, NOW) == [
        "#12: fixed by #261; closes with the next release.",
        "#13: fixed by #396; closes with the next release.",
    ]
    # Two pages of 100: the second ends with the first one before the lookback, so
    # there is no third.
    pages = [call for call in github.calls if "pullRequests(states: MERGED" in call[1]]
    assert [call[2]["cursor"] for call in pages] == [None, "100"]


def test_a_fix_of_eleven_issues_marks_the_eleventh(config):
    github = merged(config, make_pull(fixes=range(12, 23)), labels=("bug",))
    for number in range(13, 23):
        github.store[number] = make_issue(number, labels=("bug",))
    assert assistant.mark_fixed(github, NOW) == [
        f"#{number}: fixed by #40; closes with the next release."
        for number in range(12, 23)
    ]
    assert github.labels_of(22) == {"bug", "fixed-in-next-release"}


def test_a_fix_of_more_issues_than_one_page_names_the_rest(config, capsys):
    # A hundred closed ones come first, which cost no request, and #12 after them.
    pull = make_pull(fixes=(*range(1000, 1100), 12))
    for reference in pull["closingIssuesReferences"]["nodes"][:100]:
        reference["state"] = "CLOSED"
    github = merged(config, pull, labels=("bug",))
    skipped = "#40 fixes 101 issues; the 1 after the first 100 get no label."
    assert assistant.mark_fixed(github, NOW) == [skipped]
    assert f"::notice::{skipped}" in capsys.readouterr().out
    assert github.labels_of(12) == {"bug"}


def test_a_fix_that_a_release_already_ships_closes_the_issue_at_once(config):
    # The run of the merge failed, and the release came before the next sweep.
    github = merged(config, make_pull(days_ago=3), days_ago=10)
    github.release_store = release_history(10, 2)
    github.contained = {(f"{40:040x}", "v1.10.0")}
    assert assistant.sweep(github, NOW) == ["#12: closed, released in v1.10.0."]
    (comment,) = github.posted(12)
    assert comment.startswith("<!-- issue-assistant:released tag=v1.10.0 -->\n")
    assert "with the fix from #40. @reporter, please update" in comment
    assert github.store[12]["state"] == "closed"
    assert github.labels_of(12) == {"bug"}
    assert [item["title"] for item in github.milestone_store] == ["v1.10.0"]
    # The notice of the fix isn't posted later either.
    assert assistant.sweep(github, NOW) == []


def test_a_fix_that_closed_the_issue_at_once_isn_t_announced_after_a_reopening(
    config,
):
    github = merged(config, make_pull(days_ago=3), days_ago=10)
    github.release_store = release_history(10, 2)
    github.contained = {(f"{40:040x}", "v1.10.0")}
    assert assistant.sweep(github, NOW) == ["#12: closed, released in v1.10.0."]
    # Its reporter said that the problem persists, and the issue reopened while
    # the merge is still within the lookback.
    github.store[12]["state"] = "open"
    github.event_store[12].append(
        {"event": "reopened", "actor": BOT_USER, "created_at": at()}
    )
    assert assistant.sweep(github, NOW) == []
    assert github.labels_of(12) == {"bug"}
    assert len(github.posted(12)) == 1
    # Nor does the next release that contains it close the issue again.
    github.release_store.append(make_release("v1.11.0", 0))
    github.contained.add((f"{40:040x}", "v1.11.0"))
    assert assistant.sweep(github, NOW) == []
    assert github.store[12]["state"] == "open"


def test_a_later_fix_of_a_reopened_issue_is_announced(config):
    # v1.9.0 shipped #39 and closed the issue, which reopened; #40 fixes the rest.
    github = merged(config, make_pull(days_ago=1), labels=("bug",), days_ago=30)
    closing = assistant.render_released(
        "reporter", make_release("v1.9.0", 3), [39], "en"
    )
    github.comment_store[12] = [make_comment(5, "bot", closing, 3)]
    assert assistant.mark_fixed(github, NOW) == [
        "#12: fixed by #40; closes with the next release."
    ]


def test_a_sweep_marks_each_open_issue_after_those_that_a_fix_leaves_alone(config):
    """An issue of another repository, a closed one, one that the words deny and one
    that an earlier pull request marks leave the next issue of the same description
    to be marked."""
    github = merged(config, make_pull(fixes=("other/repo#5", 13, 12)), labels=("bug",))
    github.store[13] = make_issue(13, labels=("bug",), state="closed")
    github.store[14] = make_issue(14, labels=("bug",))
    github.store[15] = make_issue(15, labels=("bug",))
    github.pull_store.append(
        make_pull(41, (12, 15, 14), body="Fixes #12, #14\n\nThis does not fix #15.")
    )
    assert assistant.mark_fixed(github, NOW) == [
        "#12: fixed by #40; closes with the next release.",
        "#15: #41 names it after words against the fix; it stays open.",
        "#14: fixed by #41; closes with the next release.",
    ]


@pytest.mark.parametrize(
    "case", ["other fix unreleased", "pre-release", "draft", "no merge commit"]
)
def test_a_fix_without_a_final_release_of_every_fix_gets_the_notice(config, case):
    github = merged(config, make_pull(days_ago=3), labels=("bug",), days_ago=10)
    if case == "other fix unreleased":
        github.pull_store.append(make_pull(41, days_ago=1))
    if case == "no merge commit":
        github.pull_store[0]["mergeCommit"] = None
    github.release_store = [
        make_release(
            "v1.10.0", 2, prerelease=case == "pre-release", draft=case == "draft"
        )
    ]
    github.contained = {(f"{40:040x}", "v1.10.0")}
    assert assistant.mark_fixed(github, NOW)[0] == (
        "#12: fixed by #40; closes with the next release."
    )
    assert github.posted(12)[0].startswith("<!-- issue-assistant:fixed pull=40 -->")
    assert github.store[12]["state"] == "open"


def test_the_releases_are_read_once_and_only_to_mark_an_issue(config):
    github = merged(config, make_pull(fixes=(12, 13)), labels=("bug",))
    github.store[13] = make_issue(13, labels=("bug",))
    assistant.mark_fixed(github, NOW)
    reads = [call for call in github.calls if call[1].startswith("releases")]
    assert reads == [("GET", "releases?per_page=100", None)]
    github.calls.clear()
    assert assistant.mark_fixed(github, NOW) == []
    assert not any(call[1].startswith("releases") for call in github.calls)


@pytest.mark.parametrize(
    ("status", "inside"),
    [("ahead", True), ("identical", True), ("behind", False), ("diverged", False)],
)
def test_a_release_holds_a_commit_at_its_tag_or_before_it(
    monkeypatch, tmp_path, status, inside
):
    """What GitHub says of the tag of the release beside the merge commit."""
    fake_gh(monkeypatch, tmp_path, {"stdout": json.dumps({"status": status})})
    assert assistant.GitHub(REPOSITORY).contains("abc", "v1.0.0") is inside


def test_a_release_of_the_very_merge_of_a_fix_closes_its_issue(config):
    github = released(config, contained=False)
    github.released = {(f"{40:040x}", "v1.10.0")}
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]


def test_the_release_closes_the_fixed_issue_with_its_link(config):
    github = released(config)
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    (comment,) = github.posted(12)
    assert comment.startswith("<!-- issue-assistant:released tag=v1.10.0 -->\n")
    assert (
        "🎉 Released in [v1.10.0](https://github.com/owner/project/releases/tag/v1.10.0)"
        " with the fix from #40. @reporter, please update to this version." in comment
    )
    assert "write a comment here within 30 days and the issue reopens" in comment
    issue = github.store[12]
    assert issue["state"] == "closed" and issue["state_reason"] == "completed"
    day = make_release()["published_at"][:10]
    assert issue["rationale"] == f"Fixed and released in v1.10.0 on {day}."
    assert github.labels_of(12) == {"bug"}
    # The issue is filed under the release's milestone, made closed for it.
    (milestone,) = github.milestone_store
    assert milestone["title"] == "v1.10.0" and milestone["state"] == "closed"
    assert milestone["due_on"] == make_release()["published_at"]
    assert issue["milestone"] == milestone["number"]


def test_the_release_comment_names_the_window_of_the_repository(config):
    github = released(config)
    lifecycle = assistant.Lifecycle(reopen_after_release_days=14)
    assert assistant.sweep(github, NOW, lifecycle=lifecycle) == [
        "#12: closed, released in v1.10.0."
    ]
    (comment,) = github.posted(12)
    assert "write a comment here within 14 days and the issue reopens" in comment


def test_the_release_comment_of_a_muted_issue_promises_no_reopening(config):
    """No AI reads a comment after the release there: it goes to the
    maintainers, at any time."""
    github = released(config)
    github.store[12]["labels"].append({"name": "assistant-muted"})
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    (comment,) = github.posted(12)
    assert comment.startswith("<!-- issue-assistant:released tag=v1.10.0 -->\n")
    assert comment.endswith(
        "@reporter, please update to this version. If the problem persists, write a "
        "comment here for the maintainers, or open a new issue.\n"
    )
    assert github.labels_of(12) == {"bug", "assistant-muted"}


@pytest.mark.parametrize("language", assistant.LANGUAGES)
def test_only_the_usual_release_comment_names_the_window(language):
    release = make_release()
    lifecycle = assistant.Lifecycle(reopen_after_release_days=17)
    usual = assistant.render_released("reporter", release, [40], language, lifecycle)
    muted = assistant.render_released(
        "reporter", release, [40], language, lifecycle, muted=True
    )
    window = assistant.days(17, language)
    assert window in usual and window not in muted
    # The same thanks and link come first in both.
    head = usual.split("@reporter")[0]
    assert muted.startswith(head) and usual != muted


def test_a_fix_that_a_release_already_shipped_closes_a_muted_issue_as_muted(config):
    github = merged(config, labels=("bug", "assistant-muted"), days_ago=10)
    github.release_store = [make_release()]
    github.contained = {(f"{40:040x}", "v1.10.0")}
    assert assistant.sweep(github, NOW) == ["#12: closed, released in v1.10.0."]
    (comment,) = github.posted(12)
    assert "for the maintainers" in comment and "reopens" not in comment


def test_issues_of_one_release_share_its_milestone(config):
    github = released(config)
    github.milestone_store = [{"title": "v1.10.0", "number": 4}]
    assistant.close_released(github)
    assert github.store[12]["milestone"] == 4
    assert len(github.milestone_store) == 1


def test_a_milestone_that_fails_doesn_t_stop_the_closing(config, capsys):
    github = released(config)
    original = github.rest

    def rest(path, **options):
        if path.startswith("milestones"):
            raise assistant.GitHubError("gh api: Validation Failed (HTTP 422)")
        return original(path, **options)

    github.rest = rest
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    assert github.store[12]["state"] == "closed"
    assert "::notice::No milestone v1.10.0 on #12" in capsys.readouterr().out


def test_a_german_issue_hears_of_the_release_in_german(config):
    github = released(config)
    german = assistant.render_marker("analysis", lang="de")
    github.comment_store[12] = [make_comment(5, "bot", german, 2)]
    assistant.close_released(github)
    (comment,) = github.posted(12)
    assert "🎉 Veröffentlicht in [v1.10.0]" in comment
    assert "mit dem Fix aus #40. @reporter, bitte aktualisiere" in comment


def test_a_release_closes_every_issue_that_it_fixes(config):
    github = released(config, pulls=[make_pull(fixes=(12, 13), days_ago=3)])
    github.store[13] = make_issue(
        13, labels=("bug", "fixed-in-next-release"), days_ago=10
    )
    github.event_store[13] = github.event_store[12]
    assert sorted(assistant.close_released(github)) == [
        "#12: closed, released in v1.10.0.",
        "#13: closed, released in v1.10.0.",
    ]


def test_a_locked_fixed_issue_is_left_alone(config):
    github = released(config)
    github.store[12]["locked"] = True
    assert assistant.close_released(github) == []
    assert github.store[12]["state"] == "open"


def test_a_label_that_github_lists_no_event_of_counts_from_the_report(config):
    # Without the event, the label counts as set when the issue was opened.
    github = released(config, pulls=[], contained=False)
    github.event_store[12] = []
    github.store[12]["created_at"] = at(1)
    github.release_store = release_history(2, 0.5)
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]


def test_a_release_without_the_fix_keeps_the_issue_open(config):
    github = released(config, contained=False)
    assert assistant.close_released(github) == []
    assert github.store[12]["state"] == "open"


def test_the_release_waits_for_the_eleventh_fix_of_an_issue(config):
    github = released(
        config,
        pulls=[make_pull(30 + index, days_ago=3) for index in range(11)],
        contained=False,
    )
    # The release ships the first ten fixes, but not the eleventh.
    github.contained = {(f"{30 + index:040x}", "v1.10.0") for index in range(10)}
    assert assistant.close_released(github) == []
    assert github.store[12]["state"] == "open"


def test_more_fixes_of_an_issue_than_one_page_are_named(config, capsys):
    pulls = [make_pull(100 + index, days_ago=3) for index in range(101)]
    github = released(config, pulls=pulls, contained=False)
    github.contained = {(f"{100 + index:040x}", "v1.10.0") for index in range(101)}
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    assert (
        "::notice::#12: 101 pull requests name it; the release waits only for the"
        " fixes of the first 100, not for the other 1." in capsys.readouterr().out
    )


def test_the_first_release_with_every_fix_closes_the_issue(config):
    pulls = [make_pull(40, days_ago=3), make_pull(41, days_ago=1)]
    releases = [
        make_release("v1.10.0", days_ago=1.5),
        make_release("v1.10.1-beta", days_ago=0.8, prerelease=True),
        make_release("v1.10.1", days_ago=0.5),
        make_release("v1.11.0", days_ago=0.2, draft=True),
    ]
    github = released(config, pulls=pulls, releases=releases, contained=False)
    github.contained = {
        (f"{40:040x}", "v1.10.0"),
        (f"{40:040x}", "v1.10.1"),
        (f"{41:040x}", "v1.10.1"),
    }
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.1."]
    assert "with the fix from #40, #41." in github.posted(12)[0]


def test_a_release_before_the_merge_doesn_t_count(config):
    # Even one that GitHub says contains the fix, as a tag moved later would.
    github = released(config, pulls=[make_pull(days_ago=0.3)], labeled_days_ago=0.2)
    assert assistant.close_released(github) == []
    assert not any(call[1].startswith("compare/") for call in github.calls)


def test_a_release_between_the_merge_and_a_late_label_closes_the_issue(config):
    # The sweep labeled the issue after the release, as the run of the merge failed.
    github = released(config, labeled_days_ago=0.2)
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    assert "with the fix from #40." in github.posted(12)[0]


def test_a_late_label_closes_with_the_release_that_shipped_the_fix(config):
    github = released(config, releases=release_history(10, 2.5, 0.5))
    github.contained = {(f"{40:040x}", "v1.9.0"), (f"{40:040x}", "v1.10.0")}
    assert assistant.close_released(github) == ["#12: closed, released in v1.9.0."]
    assert [item["title"] for item in github.milestone_store] == ["v1.9.0"]


@pytest.mark.parametrize(
    ("before", "tag"),
    [(timedelta(0), "v1.9.0"), (timedelta(seconds=1), "v1.10.0")],
    ids=["14 days and an hour", "older"],
)
def test_a_fix_merged_long_before_the_label_isn_t_awaited(config, before, tag):
    # The label came 2 days ago; a sweep sets it at most 14 days after a merge, in
    # a run of less than an hour, so an older fix is one that the label, set by
    # hand, doesn't wait for.
    pull = make_pull()
    pull["mergedAt"] = pull["updatedAt"] = assistant.stamp(
        NOW
        - timedelta(days=2)
        - assistant.MERGE_LOOKBACK
        - assistant.LABEL_SLACK
        - before
    )
    github = released(config, pulls=[pull], releases=release_history(15, 0.5))
    github.store[12]["created_at"] = at(30)
    github.contained = {(f"{40:040x}", "v1.9.0"), (f"{40:040x}", "v1.10.0")}
    assert assistant.close_released(github) == [f"#12: closed, released in {tag}."]
    assert ("with the fix from #40." in github.posted(12)[0]) == (tag == "v1.9.0")


def test_the_first_release_after_a_fix_among_many_closes_the_issue(config):
    github = released(config, releases=release_history(30, 10, 0.5))
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]


@pytest.mark.parametrize("change", [{"prerelease": True}, {"draft": True}])
def test_only_a_final_release_with_the_fix_closes_the_issue(config, change):
    github = released(config, releases=release_history(1, 0.5, **{"v1.9.0": change}))
    github.contained = {(f"{40:040x}", "v1.9.0"), (f"{40:040x}", "v1.10.0")}
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]


def foreign_fix():
    """A pull request of another repository that says `Fixes owner/project#12`."""
    return make_pull(7, ("owner/project#12",), days_ago=3, repository="someone/else")


def test_a_fix_from_another_repository_is_neither_awaited_nor_named(config):
    github = released(config, pulls=[make_pull(days_ago=3), foreign_fix()])
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    assert "with the fix from #40. @reporter" in github.posted(12)[0]


def test_a_fix_from_another_repository_alone_waits_for_the_next_release(config):
    github = released(config, pulls=[foreign_fix()], contained=False)
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    assert "with the fix" not in github.posted(12)[0]


# GitHub links an issue to a pull request whose description says that it doesn't
# close it, as in "doesn't close #13": its parser reads only "close #13".
DENIED = "Refs #13. This doesn't close #13: a test of the cause still waits."


@pytest.mark.parametrize(
    ("body", "linked"),
    [("Refs #13.", ()), (DENIED, (13,))],
    ids=["only a reference", "a denied keyword"],
)
def test_a_release_closes_only_the_issue_that_a_pull_request_closes(
    config, capsys, body, linked
):
    """One release ships two pull requests: #40 says `Fixes #12`, and #41 only
    refers to #13, which GitHub lists among the issues that #41 closes when its
    description denies a closing keyword."""
    github = merged(config, labels=("bug",), days_ago=10)
    github.store[13] = make_issue(13, labels=("bug",), days_ago=10)
    github.pull_store = [make_pull(), make_pull(41, linked, body=body)]
    # The summary and the log of the sweep say why a listed fix left the issue
    # alone.
    note = "#13: #41 names it after words against the fix; it stays open."
    assert assistant.mark_fixed(github, NOW) == [
        "#12: fixed by #40; closes with the next release.",
        *([note] if linked else []),
    ]
    assert (f"::notice::{note}" in capsys.readouterr().out) is bool(linked)
    github.release_store = [make_release()]
    github.contained = {(f"{pull:040x}", "v1.10.0") for pull in (40, 41)}
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    assert "Released in [v1.10.0](" in github.posted(12)[-1]
    assert github.store[12]["state"] == "closed"
    assert github.store[13]["state"] == "open"
    assert github.posted(13) == [] and github.labels_of(13) == {"bug"}


def test_a_pull_request_that_denies_the_fix_is_neither_awaited_nor_named(config):
    # GitHub lists #41 as a fix of #12 for its words "partly fixes #12", and the
    # release ships only #40.
    partly = make_pull(41, days_ago=3, body="This partly fixes #12.")
    github = released(config, pulls=[make_pull(days_ago=3), partly])
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    assert "with the fix from #40. @reporter" in github.posted(12)[0]


@pytest.mark.parametrize(
    ("text", "denies"),
    [
        ("Fixes #12", False),
        ("fixed: #12, closes #13", False),
        (DENIED.replace("13", "12"), True),
        ("This does not yet fully resolve #12.", True),
        ("It does not on its own close #12", True),
        ("Partly fixes #12", True),
        ("It won’t close owner/project#12", True),
        ("Never closes https://github.com/owner/project/issues/12", True),
        ("Cannot fix #12 alone", True),
        ("It doesn't really fix #12", True),
        ("Does not by itself close #12", True),
        ("This won't completely – fix #12", False),
        # A negation that governs the keyword through an infinitive.
        ("Not meant to fix #12", True),
        ("This is not intended to close #12", True),
        ("It does not attempt to resolve #12", True),
        ("This PR will not be able to close #12", True),
        ("Isn't supposed to close #12", True),
        ("Doesn't try to fix #12", True),
        ("It is not really going to fully fix #12", True),
        ("Remember not to close #12", True),
        # Other words of a negation, as of a pull request whose scope changed.
        ("This no longer fixes #12", True),
        ("It no longer fully resolves #12", True),
        ("No longer meant to close #12", True),
        ("This neither fixes #12 nor closes #13", True),
        ("It changes no text, nor fixes #12", True),
        ("The card stays empty no longer: fixes #12", False),
        ("No fix #12", False),
        ("Any longer fix #12", False),
        ("The job didn't start and this is meant to fix #12", False),
        ("It didn't work, so this tries to fix #12", False),
        ("Nothing is to close #12", False),
        ("to fix #12", False),
        # One denial decides, wherever it is.
        ("Fixes #12.\n\nThis doesn't fix #12 on Windows.", True),
        # Another issue or repository, another clause, words too far before.
        ("Doesn't close #120, fixes #12", False),
        ("Doesn't close someone/else#12. Fixes #12", False),
        ("Not a breaking change, fixes #12", False),
        ("Not a refactor but also fixes #12", False),
        # A negation in the description of the bug doesn't deny the fix after it.
        ("So it doesn't crash anymore - fixes #12", False),
        ("The cache didn't refresh and this fixes #12", False),
        ("Makes sure the sync never hangs and closes #12", False),
        ("The button wasn't shown on phones – fixes #12", False),
        ("Now the retry is not skipped which fixes #12", False),
        ("Never — closes #12", False),
        ("Never - closes #12", False),
        ("The sync did not start. Fixes #12", False),
        # A negation as an emphasis doesn't deny the fix.
        ("Not only fixes #12, but also speeds up the sweep.", False),
        ("This not only closes #12 but also #13", False),
        ("Doesn't just fix #12", False),
        ("Not just a test: not fixes #12", True),
        ("not" + " " * 77 + "fixes #12", True),
        ("not" + " " * 78 + "fixes #12", False),
        # No closing keyword of GitHub: it links nothing.
        ("Doesn't refer to #12 and unfixes #12", False),
        ("", False),
    ],
)
def test_words_against_a_closing_keyword_deny_the_fix(text, denies):
    # The name of the repository, as GitHub gives it, in any case.
    assert assistant.denies_closing(text, "Owner/Project", 12) is denies


# The words of a denial in each of its places, spelled out here: a word that goes from
# the lists of sweeps.py would close an issue that a pull request says it leaves open.
DENIAL_WORDS = {
    "{} fixes #12": "Not Never Neither Nor Cannot Partially Partly Doesn't isn’t WON'T",
    "It doesn't {} fix #12": "actually alone by_itself completely entirely fully "
    "necessarily on_its_own quite really totally yet",
    "It isn't {} to fix #12": "able aim aims attempt attempting attempts designed "
    "expected going intended meant planned supposed try trying",
    "It isn't {} able to fix #12": "being be",
    "It doesn't {} #12": "close closes closed CLOSE fix fixes fixed Fix resolve "
    "resolves resolved close: fix:\t",
    "It doesn't fix {}": "#12 owner/project#12 https://github.com/owner/project/issues/12",
}


@pytest.mark.parametrize(
    "text",
    [
        place.format(word.replace("_", " "))
        for place, words in DENIAL_WORDS.items()
        for word in words.split(" ")
    ],
)
def test_each_word_of_a_denial_keeps_the_issue_open(text):
    assert assistant.denies_closing(text, "owner/project", 12)


@pytest.mark.parametrize("mark", [*".,;:!?()[]\n–—", " - "])
def test_each_mark_that_ends_a_clause_ends_its_denial(mark):
    assert not assistant.denies_closing(f"Not{mark}fixes #12", "owner/project", 12)


@pytest.mark.parametrize(
    "text",
    [
        # A part of a longer word, of another repository or of a longer number.
        "Not prefix #12",
        "The branch not-fix #12",
        "The branch not_fix #12",
        "Not re-fix #12",
        "Not hotfix #12",
        "Not fix my-owner/project#12",
        "Not fix owner/project.js#12",
        "Not fix owner/my-project#12",
        "Not fix my.owner/project#12",
        "Not fix https://github.com/my-owner/project/issues/12",
        "Not fix https://github.com/owner/project.js/issues/12",
        "Not fix #12a",
        "Not fix #12-3",
    ],
)
def test_only_a_closing_keyword_for_the_issue_can_be_denied(text):
    assert not assistant.denies_closing(text, "owner/project", 12)


@pytest.mark.parametrize("repository", ["my-owner/my-project.js", "o_1.x/P_2"])
def test_a_denial_names_a_repository_of_any_name(repository):
    for issue in (f"{repository}#12", f"https://github.com/{repository}/issues/12"):
        assert assistant.denies_closing(f"Doesn't fix {issue}", repository, 12)


@pytest.mark.parametrize(
    ("text", "github_shows", "denies"),
    [
        ("Fixes #12\n\n<!-- This does not close #12 -->", "Fixes #12", False),
        ("Fixes #12 <span title='not fixes #12'>x</span>", "Fixes #12 x", False),
        # The title of a link shows only on hover.
        (
            'Fixes #12 and [notes](https://example.com/a "This does not fix #12")',
            "Fixes #12 and [notes](https://example.com/a)",
            False,
        ),
        # Words against the fix that GitHub shows still deny it.
        (
            "This does not close #12 <!-- or does it -->",
            "This does not close #12",
            True,
        ),
    ],
)
def test_only_words_that_github_shows_deny_the_fix(text, github_shows, denies):
    for read in (text, github_shows):
        assert assistant.denies_closing(read, "owner/project", 12) is denies


def test_an_unreleased_fix_of_one_issue_doesn_t_stop_the_next(config):
    github = released(config, pulls=[make_pull(days_ago=3), make_pull(41, (13,))])
    github.store[13] = make_issue(
        13, labels=("bug", "fixed-in-next-release"), days_ago=10
    )
    github.event_store[13] = github.event_store[12]
    # GitHub lists the newest issue first: #13, whose fix isn't released yet.
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    assert github.store[13]["state"] == "open"


@pytest.mark.parametrize(
    ("label", "closes"), [(2, True), (0.5, False)], ids=["before", "at the release"]
)
def test_a_label_set_by_hand_closes_with_the_next_release(config, label, closes):
    unmerged = make_pull(merged=False)
    github = released(config, pulls=[unmerged], contained=False, labeled_days_ago=label)
    # A label of another kind, after the release, doesn't move it.
    github.event_store[12].append(label_event("question", 0.1, "labeled"))
    done = ["#12: closed, released in v1.10.0."] if closes else []
    assert assistant.close_released(github) == done
    if closes:
        comment = github.posted(12)[0]
        assert "Released in [v1.10.0](" in comment and "with the fix" not in comment


def test_a_fix_that_the_reporter_reopened_the_issue_after_isn_t_awaited(config):
    # v1.9.0 shipped #40 and closed the issue; its reporter said that the problem
    # persists, and the maintainer set the label again by hand, for a fix without a
    # pull request.
    history = release_history(5, 0.5)
    github = released(config, pulls=[make_pull(days_ago=6)], releases=history[:1])
    github.contained = {(f"{40:040x}", "v1.9.0")}
    closing = assistant.render_released("reporter", history[0], [40], "en")
    github.comment_store[12] = [make_comment(5, "bot", closing, 5)]
    github.event_store[12].insert(
        0, {"event": "reopened", "actor": {"login": "reporter"}, "created_at": at(4)}
    )
    assert assistant.close_released(github) == []
    # The next release closes it, with a comment of its own.
    github.release_store = history
    github.contained.add((f"{40:040x}", "v1.10.0"))
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    (comment,) = github.posted(12)
    assert "Released in [v1.10.0](" in comment and "with the fix" not in comment


def test_a_later_fix_of_a_reopened_issue_is_awaited_alone(config):
    # v1.9.0 shipped #40 and closed the issue, which reopened; #41 fixes the rest.
    history = release_history(5, 0.5)
    pulls = [make_pull(days_ago=6), make_pull(41, days_ago=3)]
    github = released(config, pulls=pulls, releases=history, contained=False)
    github.contained = {(f"{41:040x}", "v1.10.0")}
    closing = assistant.render_released("reporter", history[0], [40], "en")
    github.comment_store[12] = [make_comment(5, "bot", closing, 5)]
    github.event_store[12].insert(
        0, {"event": "reopened", "actor": {"login": "reporter"}, "created_at": at(4)}
    )
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    (comment,) = github.posted(12)
    assert "with the fix from #41. @reporter" in comment


@pytest.mark.parametrize(
    ("merged", "published", "comment", "reopened"),
    [(6, 5, 5, 5), (5, 4.9, 5, 4)],
    ids=["closed at the reopening", "merged at the closing"],
)
def test_a_fix_up_to_the_release_that_closed_the_reopened_issue_isn_t_awaited(
    config, merged, published, comment, reopened
):
    """The release that closed the issue counts as spent also at the very moment of
    the reopening, and so does a fix merged at the moment of its comment."""
    history = release_history(published, 0.5)
    github = released(config, pulls=[make_pull(days_ago=merged)], releases=history[:1])
    github.contained = {(f"{40:040x}", "v1.9.0")}
    closing = assistant.render_released("reporter", history[0], [40], "en")
    github.comment_store[12] = [make_comment(5, "bot", closing, comment)]
    github.event_store[12].insert(
        0,
        {
            "event": "reopened",
            "actor": {"login": "reporter"},
            "created_at": at(reopened),
        },
    )
    assert assistant.close_released(github) == []


def test_a_release_comment_without_a_reopening_spends_no_fix(config):
    """Only a reopening makes the release before it spent: GitHub stopped this
    closing after its comment, and the issue waits for the same fix."""
    history = release_history(5, 0.5)
    github = released(config, pulls=[make_pull(days_ago=6)], releases=history)
    github.contained = {(f"{40:040x}", "v1.9.0"), (f"{40:040x}", "v1.10.0")}
    closing = assistant.render_released("reporter", history[0], [40], "en")
    github.comment_store[12] = [make_comment(5, "bot", closing, 5)]
    assert assistant.close_released(github) == ["#12: closed, released in v1.9.0."]


@pytest.mark.parametrize("closing", [None, 0.1], ids=["closed at the merge", "stopped"])
def test_a_reopening_without_a_release_before_it_keeps_the_fix(config, closing):
    # GitHub closed the issue at the merge and the maintainer reopened it, and the
    # sweep labeled it after the release; or GitHub stopped the closing after its
    # comment, after a reopening for another reason.
    github = released(config, labeled_days_ago=0.2)
    owner = {"login": "owner", "type": "User"}
    github.event_store[12][:0] = [
        {"event": "closed", "actor": owner, "created_at": at(3)},
        {"event": "reopened", "actor": owner, "created_at": at(2.9)},
    ]
    if closing:
        comment = assistant.render_released("reporter", make_release(), [40], "en")
        github.comment_store[12] = [make_comment(5, "bot", comment, closing)]
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    # One comment of the release, which names the fix.
    (comment,) = github.comment_store[12]
    assert "with the fix from #40." in comment["body"]


def test_a_label_set_by_hand_after_a_fix_fell_short_waits_for_the_next_release(
    config,
):
    # #40 got its notice, and the maintainer removed the label, as the fix fell
    # short. v1.9.0 shipped #40, and the maintainer set the label again by hand,
    # for the rest of the fix, which has no pull request.
    history = release_history(3, 0.5)
    github = released(
        config,
        pulls=[make_pull(days_ago=5)],
        releases=history[:1],
        labeled_days_ago=5,
        contained=False,
    )
    github.event_store[12] += [
        label_event("fixed-in-next-release", 4),
        label_event("fixed-in-next-release", 1, "labeled"),
    ]
    github.contained = {(f"{40:040x}", "v1.9.0")}
    assert assistant.close_released(github) == []
    # The next release closes it.
    github.release_store = history
    github.contained.add((f"{40:040x}", "v1.10.0"))
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]


def test_a_late_label_finds_its_release_behind_many_pre_releases(config):
    # A beta channel published a pre-release for each of 40 merges since v1.9.0.
    betas = [
        make_release(f"v1.10.0-beta.{n}", 10 - n * 0.2, prerelease=True)
        for n in range(40)
    ]
    github = released(
        config,
        pulls=[make_pull(days_ago=12)],
        releases=[make_release("v1.9.0", 11), *betas],
        labeled_days_ago=0.2,
        contained=False,
    )
    github.contained = {(f"{40:040x}", "v1.9.0")}
    assert assistant.close_released(github) == ["#12: closed, released in v1.9.0."]


def test_a_fix_merged_before_the_report_closes_it_with_its_release(config):
    # Someone reported a bug that main had fixed already, the fix names the issue,
    # and the sweep labeled it after the release that shipped the fix.
    github = released(config, pulls=[make_pull(days_ago=3)], labeled_days_ago=0.2)
    github.store[12]["created_at"] = at(1)
    assert assistant.close_released(github) == ["#12: closed, released in v1.10.0."]
    assert "with the fix from #40." in github.posted(12)[0]


def test_without_fixed_issues_the_releases_are_not_read(config):
    github = FakeGitHub(config, make_issue())
    assert assistant.close_released(github) == []
    assert not any(call[1].startswith("releases") for call in github.calls)


def test_an_unknown_tag_contains_nothing(config):
    github = released(config)
    assert not github.contains("ab" * 20, "v9.9.9")


def test_a_tag_that_doesn_t_fit_a_marker_is_left_out_of_it():
    release = make_release("release one")
    assert assistant.render_released("reporter", release, [], "en").startswith(
        "<!-- issue-assistant:released -->\n"
    )


QUIET = assistant.Lifecycle(comment_on_own_issues=False)
OWN = {"author": "owner", "association": "OWNER"}


def test_an_issue_of_the_maintainers_alone_goes_its_way_without_comments(config):
    """The maintainer who opened the issue merged its fix and published the release:
    the label, the milestone and the closing say it, without three mails."""
    github = merged(config, make_pull(days_ago=1), **OWN)
    github.comment_store[12] = [
        make_comment(1, "colleague", "I'll take it.", 1, "MEMBER"),
        make_comment(2, "renovate[bot]", "Updated.", 1),
    ]
    marked = ["#12: fixed by #40; closes with the next release."]
    assert assistant.sweep(github, NOW, lifecycle=QUIET) == marked
    assert github.labels_of(12) == {"bug", "fixed-in-next-release"}
    # The next sweep finds the label, and the release closes the issue.
    assert assistant.sweep(github, NOW, lifecycle=QUIET) == []
    github.release_store = [make_release(days_ago=0.5)]
    github.contained = {(f"{40:040x}", "v1.10.0")}
    closed = ["#12: closed, released in v1.10.0."]
    assert assistant.sweep(github, NOW, lifecycle=QUIET) == closed
    assert github.store[12]["state"] == "closed"
    assert [found["title"] for found in github.milestone_store] == ["v1.10.0"]
    assert github.posted(12) == []


@pytest.mark.parametrize(
    ("issue", "comments", "quiet"),
    [
        (OWN, [], True),
        ({"author": "found-it[bot]"}, [], True),
        # Someone who doesn't maintain the repository opened it, wrote or waits.
        ({}, [], False),
        (OWN, [("reporter", "Same here.", "NONE")], False),
        (OWN | {"reactions": {"+1": 1}}, [], False),
        # The person who reported it elsewhere, whom GitHub tells of each comment.
        (OWN | {"body": "Found by @tester-7 in #7."}, [], False),
        (OWN, [("owner", "cc @tester-7", "OWNER")], False),
        # No mention: the author, code, an address and a package.
        (
            OWN | {"body": "`@fixture` of @owner, a@example.com\n```\n@once\n```\n"},
            [("owner", "Needs @scope/package 2.", "OWNER")],
            True,
        ),
    ],
)
def test_only_an_issue_among_maintainers_is_quiet(config, issue, comments, quiet):
    github = merged(config, make_pull(days_ago=1), **issue)
    github.comment_store[12] = [
        make_comment(number, author, body, 1, association)
        for number, (author, body, association) in enumerate(comments, 1)
    ]
    assistant.sweep(github, NOW, lifecycle=QUIET)
    assert "fixed-in-next-release" in github.labels_of(12)
    assert github.posted(12) == [] if quiet else len(github.posted(12)) == 1


def test_the_maintainers_own_issue_hears_of_its_fix_by_default(config):
    github = merged(config, make_pull(days_ago=1), **OWN)
    assistant.sweep(github, NOW)
    assert len(github.posted(12)) == 1


def test_a_label_that_a_maintainer_removed_from_a_quiet_issue_stays_away(config):
    """Without a notice that names the pull request, the history of the label tells
    the sweep that it marked the fix before."""
    github = merged(config, make_pull(days_ago=1), **OWN)
    assistant.sweep(github, NOW, lifecycle=QUIET)
    github.remove_label(12, "fixed-in-next-release")
    assert assistant.sweep(github, NOW, lifecycle=QUIET) == []
    assert "fixed-in-next-release" not in github.labels_of(12)


def test_a_fix_that_closed_a_quiet_issue_before_its_reopening_isn_t_awaited(config):
    """No comment of the release says which fix fell short, but the assistant took
    the label away when it closed the issue. A maintainer's removal says nothing."""
    history = release_history(5, 0.5)
    github = released(config, pulls=[make_pull(days_ago=6)], releases=history[:1])
    github.store[12] |= {"user": {"login": "owner"}, "author_association": "OWNER"}
    github.contained = {(f"{40:040x}", "v1.9.0")}
    reopening = {"event": "reopened", "actor": BOT_USER, "created_at": at(4)}
    taken = label_event("fixed-in-next-release", 5) | {"actor": BOT_USER}
    github.event_store[12] = [taken, reopening, *github.event_store[12]]
    assert assistant.close_released(github, lifecycle=QUIET) == []
    github.event_store[12][0] = label_event("fixed-in-next-release", 5)
    closed = ["#12: closed, released in v1.9.0."]
    assert assistant.close_released(github, lifecycle=QUIET) == closed
    assert github.posted(12) == []


def test_repositories_without_releases_skip_the_fixed_issues(config):
    github = merged(config)
    assert assistant.sweep(github, NOW, releases=False) == []
    assert github.posted(12) == []
