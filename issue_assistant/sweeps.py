"""The daily sweep: reminders, closing, locking, and what a merge or a release settles."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache, partial
from typing import Any

from .applying import other_issue, vouched_for
from .comments import (
    render_closed_duplicate,
    render_closed_unanswered,
    render_fixed,
    render_locked,
    render_released,
    render_reminder,
)
from .constants import (
    BOT,
    DUPLICATE,
    FIXED,
    MUTED,
    NEEDS_INFO,
    NEEDS_TRIAGE,
    POSSIBLE_DUPLICATE,
    STALE,
)
from .decisions import issue_language, language_texts, shown_by
from .digests import answers_since, asked_since, asking, awaits_reopening, closing_day
from .errors import GitHubError, SweepIncomplete
from .github import GitHub
from .issues import (
    among_maintainers,
    as_shown,
    collapsed,
    conversing,
    edited_since,
    exemption,
    is_bot,
    is_duplicate_notice,
    kind_of,
    marker,
    objecting,
)
from .reading import CLEANED_READER, LeftOut, TextReader
from .renderings import ARRIVED_TOO_LARGE, ESTIMATED_TOO_LARGE, REQUEST_TEXTS, Text
from .settings import DEFAULT_LIFECYCLE, Lifecycle, label_names, requests_a_feature
from .values import command, created, day_of, days_between, login, moment, over

# The most issues that one sweep locks; the next sweep goes on with the rest, so
# that turning locking on in a repository with many old issues stays within the
# limits of GitHub for writes.
LOCKS_PER_SWEEP = 25
# Why the rendering of a text never comes, however often a sweep asks for it.
TOO_LARGE = (ESTIMATED_TOO_LARGE, ARRIVED_TOO_LARGE)

# Pull requests merged this long ago still mark the issues they fix, in case the
# event of the merge was missed.
MERGE_LOOKBACK = timedelta(days=14)
# A sweep reads the merges of MERGE_LOOKBACK before its start and labels their
# issues later in its run, which the workflows stop after 20 minutes at most. So a
# fix counts for its label for this much longer, or one merged at the edge of the
# lookback would lose the release that ships it.
LABEL_SLACK = timedelta(hours=1)

# A closing keyword of GitHub and the issue after it, as GitHub links a pull request
# to the issues that it closes: close, fix or resolve in any of their forms and of
# any case, a colon or not, and the issue as #12, owner/project#12 or its address.
# A keyword starts after no word character or hyphen, as GitHub's does, so that
# the pattern reads each character of a text a bounded number of times.
CLOSING_KEYWORD = re.compile(
    r"(?<![\w-])(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?[ \t]+"
    r"(?:https://github\.com/([\w.-]+/[\w.-]+)/issues/|([\w.-]+/[\w.-]+)?#)"
    r"(\d+)(?![\w-])",
    re.IGNORECASE,
)
# GitHub links the issue also where the words before the keyword say the opposite,
# as in "This doesn't close #12" or "Partly fixes #12": a negation or a part that
# governs the keyword, right before it or with only fillers of DENIAL_FILLERS in
# between, as in "does not yet fully resolve #12", or through an infinitive, as in
# "is not meant to close #12" or "will not be able to fix #12" (DENIAL_INFINITIVES),
# within the clause before it, which a mark such as a comma or a dash ends, and the
# DENIAL_REACH characters
# before the keyword. Any other word in between, such as "and", "which", "this" or
# the "only" of "Not only fixes #12", belongs to another thought: "The cache didn't
# refresh and this fixes #12" describes the bug and fixes it.
DENIAL = re.compile(
    r"not|never|neither|nor|cannot|partially|partly|\w+n['’]t", re.IGNORECASE
)
# A negation of two words, as in "This no longer fixes #12".
NO_LONGER = ["no", "longer"]
DENIAL_FILLERS = tuple(
    tuple(filler.split())
    for filler in (
        "actually",
        "alone",
        "by itself",
        "completely",
        "entirely",
        "fully",
        "necessarily",
        "on its own",
        "quite",
        "really",
        "totally",
        "yet",
    )
)
# The verbs of an intent or an ability before the "to" of an infinitive through
# which a negation governs the keyword, as in "doesn't try to fix #12".
DENIAL_INFINITIVES = frozenset(
    (
        "able",
        "aim",
        "aims",
        "attempt",
        "attempting",
        "attempts",
        "designed",
        "expected",
        "going",
        "intended",
        "meant",
        "planned",
        "supposed",
        "try",
        "trying",
    )
)
CLAUSE_END = re.compile(r"[.,;:!?()\[\]\n–—]|\s-\s")
CLAUSE_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
DENIAL_REACH = 80

# Runs a step of the sweep, named for the log, and returns what it did.
Isolate = Callable[[str, Callable[[], list[str]]], list[str]]


def directly(name: str, step: Callable[[], list[str]]) -> list[str]:
    """Run the step; an error of GitHub stops everything."""
    return step()


def sweep(
    github: GitHub,
    now: datetime,
    releases: bool = True,
    lifecycle: Lifecycle = DEFAULT_LIFECYCLE,
    reader: TextReader = CLEANED_READER,
) -> list[str]:
    """The whole lifecycle; every run does all of it, so a missed run loses nothing.

    Every step and every issue runs on its own: one that GitHub fails becomes a
    warning, the others go on, and SweepIncomplete names it at the end. Each step
    can run twice, so the next sweep completes what one stopped. When the hourly
    limit of requests is used up, as in a repository where hundreds of issues wait,
    the sweep ends there and is no failure: the next one goes on. `reader` reads the
    texts of what the sweep decides by itself, the denial of a fix and the language
    of its comments: on `rendered`, GitHub's renderings, within the limits of the
    command.
    """
    failed: list[str] = []

    def isolate(name: str, step: Callable[[], list[str]]) -> list[str]:
        start = len(github.writes)
        try:
            return step()
        except GitHubError as error:
            if error.exhausted():
                raise
            failure = f"{name}: {error}"
            command("warning", failure)
            failed.append(failure)
            # What the step wrote before GitHub stopped it, and the write that failed.
            return github.writes[start:]

    steps: list[tuple[str, Callable[[], list[str]]]] = []
    if releases:
        steps += [
            (
                "Marking the fixed issues",
                partial(mark_fixed, github, now, isolate, lifecycle, reader),
            ),
            (
                "Closing the released issues",
                partial(close_released, github, isolate, lifecycle, reader),
            ),
        ]
    for label, step in (
        (NEEDS_INFO, sweep_waiting),
        (POSSIBLE_DUPLICATE, sweep_duplicate),
    ):
        steps.append(
            (
                f"The issues labeled {label}",
                partial(
                    sweep_labeled, github, label, step, now, lifecycle, isolate, reader
                ),
            )
        )
    if lifecycle.lock_closed_after_days:
        steps.append(
            (
                "Locking the issues closed long ago",
                partial(lock_closed, github, now, lifecycle, isolate, reader),
            )
        )
    done = []
    for name, run in steps:
        start = len(github.writes)
        try:
            done += isolate(name, run)
        except GitHubError as error:
            note = (
                f"{name}: the hourly limit of requests to GitHub is used up; the next "
                "sweep goes on where this one stopped."
            )
            command("notice", f"{note} {error}")
            done += [*github.writes[start:], note]
            break
    if failed:
        raise SweepIncomplete(done, failed)
    return done


@dataclass(frozen=True)
class Decided:
    """What a step of the sweep decided for one issue from its reads alone: the
    texts that the language of its comment reads, none without a comment, and its
    writes, which find those texts held."""

    texts: list[Text]
    write: Callable[[], list[str]]


# A line of the summary, or the writes of an issue with the name of its step.
Entry = str | tuple[str, Decided]


def decided[T](isolate: Isolate, name: str, decide: Callable[[], T | None]) -> T | None:
    """What `decide` found for one issue; None for nothing to do, or when GitHub
    failed one of its reads, which stops only that issue."""
    found: list[T] = []

    def step() -> list[str]:
        decision = decide()
        if decision is not None:
            found.append(decision)
        return []

    isolate(name, step)
    return found[0] if found else None


def written(
    github: GitHub, reader: TextReader, isolate: Isolate, entries: list[Entry]
) -> list[str]:
    """Read the texts of every decision of a step in one go, a hundred to a request,
    then write each in its order, on its own; a line goes into the summary as it is.

    A step that read the language of each comment by itself would spend a request
    on each, and a busy sweep would run out of its limits before its later
    comments, which then would come in English for good."""
    reader.read(
        github,
        [
            text
            for entry in entries
            if isinstance(entry, tuple)
            for text in entry[1].texts
        ],
    )
    done = []
    for entry in entries:
        if isinstance(entry, str):
            done.append(entry)
        else:
            name, decision = entry
            done += isolate(name, decision.write)
    return done


def relabeled(
    github: GitHub,
    number: int,
    removed: list[str],
    added: tuple[str, ...] = (),
    line: str = "",
) -> Decided:
    """The writes of an issue that gets no comment: labels alone, and a line."""

    def write() -> list[str]:
        for name in removed:
            github.remove_label(number, name)
        if added:
            github.add_labels(number, list(added))
        return [line] if line else []

    return Decided([], write)


def sweep_labeled(
    github: GitHub,
    label: str,
    step: Callable[
        [GitHub, dict[str, Any], datetime, Lifecycle, TextReader], Decided | None
    ],
    now: datetime,
    lifecycle: Lifecycle,
    isolate: Isolate,
    reader: TextReader = CLEANED_READER,
) -> list[str]:
    """Decide for each open, unlocked issue with the label, read the language of
    the comments, then write: for REQUEST_TEXTS issues after the other, those that
    changed the longest ago first, which are the first to be due, and the exempt ones
    last. So a sweep that runs out of requests has done the most urgent ones, and the
    next, on which these have changed, goes on with the others."""
    issues = sorted(
        (issue for issue in github.open_issues(label) if not issue.get("locked")),
        key=lambda issue: (bool(exemption(issue, lifecycle)), issue["updated_at"]),
    )
    done = []
    for start in range(0, len(issues), REQUEST_TEXTS):
        entries: list[Entry] = []
        for issue in issues[start : start + REQUEST_TEXTS]:
            name = f"#{issue['number']}"
            decision = decided(
                isolate, name, partial(step, github, issue, now, lifecycle, reader)
            )
            if decision is not None:
                entries.append((name, decision))
        done += written(github, reader, isolate, entries)
    return done


def label_events(
    events: list[dict[str, Any]], action: str, name: str
) -> list[dict[str, Any]]:
    """The events in which someone gave the issue the label, or took it away."""
    return [
        event
        for event in events
        if event["event"] == action and (event.get("label") or {}).get("name") == name
    ]


def posted_since(comments: list[dict[str, Any]], kind: str, since: datetime) -> bool:
    """Whether the assistant posted a comment of the kind since the moment.

    It did when GitHub stopped an earlier sweep after the comment; this one
    completes the step without a second comment.
    """
    return any(
        kind_of(comment) == kind and created(comment) >= since for comment in comments
    )


def first_release(
    github: GitHub,
    releases: list[dict[str, Any]],
    shas: list[str],
    since: datetime,
) -> dict[str, Any] | None:
    """The first release after `since` that contains every merge commit in `shas`."""
    for release in releases:
        if moment(release["published_at"]) <= since:
            continue
        if all(github.contains(sha, release["tag_name"]) for sha in shas):
            return release
    return None


def denies_closing(text: str, repository: str, number: int) -> bool:
    """Whether the text, cleaned by `as_shown`, says that it doesn't close the issue
    of the repository (denies), as the reading `cleaned` reads it."""
    return denies(as_shown(text), repository, number)


def description_denies(
    pull: dict[str, Any], repository: str, number: int, reader: TextReader
) -> bool | LeftOut:
    """Whether the description of the pull request says that it doesn't close the
    issue of the repository (denies), as `reader` gives it: on `rendered` from the
    converter's Markdown of GitHub's rendering, which the reader read before and
    which nothing cleans a second time; the description left out, which decides
    nothing. On `cleaned`, as denies_closing reads it."""
    shown = shown_by(reader.pull(pull), str(pull.get("body") or ""))
    return denies(shown, repository, number) if isinstance(shown, str) else shown


def denies(text: str, repository: str, number: int) -> bool:
    """Whether the text, already as GitHub shows it, says that it doesn't close the
    issue of the repository.

    GitHub links a pull request to each issue that a closing keyword of its
    description names, also after words that say the opposite, as in "This doesn't
    close #12" or "Partly fixes #12". Such a pull request doesn't fix the issue,
    although GitHub lists it so. One denial anywhere in the text decides, so an
    issue stays open when a description says both; a link that a maintainer made
    by hand, with no keyword in the text, still counts.
    """
    for match in CLOSING_KEYWORD.finditer(text):
        named = (match[1] or match[2] or repository).lower()
        if named != repository.lower() or int(match[3]) != number:
            continue
        start = match.start()
        clause = CLAUSE_END.split(text[max(0, start - DENIAL_REACH) : start])[-1]
        if governs(CLAUSE_WORD.findall(clause)):
            return True
    return False


def governs(words: list[str]) -> bool:
    """Whether the words before a keyword end with a negation of it.

    That is a negation or a part, followed by nothing but the fillers of
    DENIAL_FILLERS, such as "yet" and "fully" in "does not yet fully resolve", or
    by an infinitive, such as "meant to" or "be able to", with fillers in between.
    """
    words = without_fillers([word.lower() for word in words])
    if words[-1:] == ["to"]:
        words = without_fillers(words[:-1])
        if words and words[-1] in DENIAL_INFINITIVES:
            words = without_fillers(words[:-1])
            if words and words[-1] in ("be", "being"):
                words = without_fillers(words[:-1])
    if words[-2:] == NO_LONGER:
        return True
    return bool(words) and bool(DENIAL.fullmatch(words[-1]))


def without_fillers(words: list[str]) -> list[str]:
    """The words without the fillers of DENIAL_FILLERS at their end."""
    while filler := next(
        (filler for filler in DENIAL_FILLERS if tuple(words[-len(filler) :]) == filler),
        None,
    ):
        words = words[: -len(filler)]
    return words


def mark_fixed(
    github: GitHub,
    now: datetime,
    isolate: Isolate = directly,
    lifecycle: Lifecycle = DEFAULT_LIFECYCLE,
    reader: TextReader = CLEANED_READER,
) -> list[str]:
    """Label the open issues that a recently merged pull request fixes.

    The issue stays open until a release ships the fix. A maintainer who removes the
    label keeps it removed: the notice of a pull request is never repeated. On
    `rendered`, the descriptions of the pull requests that name an open issue of the
    repository are read in one go; one without a rendering labels nothing in this
    sweep and is read again in the next. So is the language of the issues that it
    labels, before the first label.
    """
    branch, pulls = github.merged_pulls(now - MERGE_LOOKBACK)
    reader.read_pulls(
        github,
        [
            pull
            for pull in pulls
            if pull["baseRefName"] == branch
            and any(
                github.owns(reference) and reference["state"] != "CLOSED"
                for reference in pull["closingIssuesReferences"]["nodes"]
            )
        ],
    )
    # Read once, by the first issue to mark.
    releases = cache(github.releases)
    entries: list[Entry] = []
    # The issues that an earlier pull request of this sweep marks: a later one
    # leaves them alone, and a mark that GitHub failed waits for the next sweep.
    marking: set[int] = set()
    for pull in sorted(pulls, key=lambda item: item["mergedAt"]):
        if pull["baseRefName"] != branch:
            continue
        references = pull["closingIssuesReferences"]
        unread = references["totalCount"] - len(references["nodes"])
        if unread > 0:
            # GitHub gives one page of them; the rest a maintainer labels by hand.
            # Unlike the notice on an issue, this line comes back in every sweep
            # while the pull request is inside MERGE_LOOKBACK: a rare case.
            skipped = (
                f"#{pull['number']} fixes {references['totalCount']} issues; the"
                f" {unread} after the first {len(references['nodes'])} get no label."
            )
            command("notice", skipped)
            entries.append(skipped)
        for reference in references["nodes"]:
            # Most issues that a merge names are closed by the time of a sweep, and
            # each one read would spend the requests that the token has in an
            # hour; the read of an open one decides. A pull request whose words
            # deny the fix only refers to the issue, which stays as it is.
            number = reference["number"]
            if not github.owns(reference) or reference["state"] == "CLOSED":
                continue
            denial = description_denies(pull, github.repository, number, reader)
            if isinstance(denial, LeftOut) and denial.reason in TOO_LARGE:
                # Its rendering never fits: GitHub's link decides, as the release
                # reads such a fix, so that the issue doesn't wait for good.
                large = (
                    f"#{number}: the description of #{pull['number']} is too large "
                    f"to render ({denial.reason}); GitHub's link counts as the fix."
                )
                command("notice", large)
                entries.append(large)
                denial = False
            if isinstance(denial, LeftOut):
                unread = (
                    f"#{number}: GitHub's rendering of the description of "
                    f"#{pull['number']} couldn't be read ({denial.reason}); it stays "
                    "as it is, and the next sweep reads it again."
                )
                command("notice", unread)
                entries.append(unread)
                continue
            if denial:
                # In the summary of the sweep as well, where a maintainer sees an
                # issue that a reworded description would label.
                denied = (
                    f"#{number}: #{pull['number']} names it after words against"
                    " the fix; it stays open."
                )
                command("notice", denied)
                entries.append(denied)
                continue
            if number in marking:
                # An earlier pull request of the sweep labels it already.
                continue
            decision = decided(
                isolate,
                f"#{number}",
                partial(
                    mark_issue_fixed,
                    github,
                    number,
                    pull,
                    branch,
                    releases,
                    lifecycle,
                    reader,
                ),
            )
            if decision is not None:
                marking.add(number)
                entries.append((f"#{number}", decision))
    return written(github, reader, isolate, entries)


def mark_issue_fixed(
    github: GitHub,
    number: int,
    pull: dict[str, Any],
    branch: str,
    releases: Callable[[], list[dict[str, Any]]],
    lifecycle: Lifecycle,
    reader: TextReader = CLEANED_READER,
) -> Decided | None:
    """Whether the merged pull request labels the open issue as fixed, from its
    reads alone, and the writes that do it."""
    try:
        issue = github.issue(number)
    except GitHubError as error:
        # An issue that was deleted or moved to another repository.
        if not error.missing():
            raise
        return None
    if issue["state"] != "open" or issue.get("locked"):
        return None
    current = label_names(issue)
    comments = github.comments(number)
    # Nor is a fix announced again that a release has shipped and closed the issue
    # with since its merge, such as at once, without the notice: an issue reopened
    # after it says that the fix didn't help.
    if (
        FIXED in current
        or any(
            (found := marker(comment))
            and found[0] == "fixed"
            and found[1].get("pull") == str(pull["number"])
            for comment in comments
        )
        or posted_since(comments, "released", moment(pull["mergedAt"]))
    ):
        return None
    quiet = not lifecycle.comment_on_own_issues and among_maintainers(issue, comments)
    if quiet and any(
        created(event) >= moment(pull["mergedAt"])
        for event in label_events(github.events(number), "labeled", FIXED)
    ):
        # Without a notice, the history of the label says that the fix was marked.
        return None

    def mark() -> list[str]:
        # The labels before anything else: the label closes the issue with the
        # release, and every later sweep skips an issue that has it or the notice.
        # So the issue stops waiting for its reporter first, or the sweep would
        # remind the reporter of a fixed issue and close it unanswered. The notice
        # is the only thing a run can lose, when GitHub fails it or the releases
        # read before it; the release closes the issue anyway.
        for name in (NEEDS_INFO, STALE):
            if name in current:
                github.remove_label(number, name)
        github.add_labels(number, [FIXED])
        # A sweep that sees the merge late, as the run of the merge failed, may
        # find a release that ships the fix already: then the issue closes with it
        # at once, without a notice that promises the next release.
        shipped = pull["mergeCommit"] and first_release(
            github, releases(), [pull["mergeCommit"]["oid"]], moment(pull["mergedAt"])
        )
        marked = {
            **issue,
            "labels": [
                {"name": name}
                for name in sorted(current - {NEEDS_INFO, STALE} | {FIXED})
            ],
        }
        # Unless another pull request that fixes the issue waits for its release.
        if shipped and (
            closed := close_issue_released(
                github, marked, releases(), lifecycle, reader
            )
        ):
            return closed
        if not quiet:
            github.comment(
                number,
                render_fixed(
                    pull["number"],
                    branch,
                    issue_language(issue, comments, reader, github),
                    feature=requests_a_feature(issue),
                ),
            )
        return [f"#{number}: fixed by #{pull['number']}; closes with the next release."]

    # The notice, or the comment of a release that shipped the fix already.
    return Decided([] if quiet else language_texts(reader, issue, comments), mark)


@dataclass(frozen=True)
class Fixes:
    """What the release of a fixed issue reads of it first: its events, its
    comments when they are needed, and the pull requests that GitHub lists as its
    fixes."""

    events: list[dict[str, Any]]
    comments: Callable[[], list[dict[str, Any]]]
    pulls: list[dict[str, Any]]


def fixes_of(github: GitHub, issue: dict[str, Any]) -> Fixes:
    """The reads of the release of the fixed issue before its descriptions."""
    number = issue["number"]
    return Fixes(
        github.events(number),
        cache(partial(github.comments, number)),
        github.fixing_pulls(number),
    )


def close_released(
    github: GitHub,
    isolate: Isolate = directly,
    lifecycle: Lifecycle = DEFAULT_LIFECYCLE,
    reader: TextReader = CLEANED_READER,
) -> list[str]:
    """Close the fixed issues whose fix a published release ships, with its link.

    The descriptions of the fixing pull requests of all its issues are read in one
    go, and so is the language of those that the release closes, before the first
    comment; an issue that GitHub fails stops only itself.
    """
    issues = [issue for issue in github.open_issues(FIXED) if not issue.get("locked")]
    if not issues:
        return []
    releases = github.releases()
    found = [
        (issue, fixes)
        for issue in issues
        if (
            fixes := decided(
                isolate, f"#{issue['number']}", partial(fixes_of, github, issue)
            )
        )
        is not None
    ]
    reader.read_pulls(github, [pull for _, fixes in found for pull in fixes.pulls])
    entries: list[Entry] = []
    for issue, fixes in found:
        name = f"#{issue['number']}"
        decision = decided(
            isolate,
            name,
            partial(closing_release, github, issue, fixes, releases, lifecycle, reader),
        )
        if decision is not None:
            entries.append((name, decision))
    return written(github, reader, isolate, entries)


def close_issue_released(
    github: GitHub,
    issue: dict[str, Any],
    releases: list[dict[str, Any]],
    lifecycle: Lifecycle,
    reader: TextReader = CLEANED_READER,
) -> list[str]:
    """Close the fixed issue if a published release ships its fixes, with its link:
    the reads, the decision and the writes of one issue in a row."""
    fixes = fixes_of(github, issue)
    reader.read_pulls(github, fixes.pulls)
    decision = closing_release(github, issue, fixes, releases, lifecycle, reader)
    return [] if decision is None else decision.write()


def closing_release(
    github: GitHub,
    issue: dict[str, Any],
    fixes: Fixes,
    releases: list[dict[str, Any]],
    lifecycle: Lifecycle,
    reader: TextReader = CLEANED_READER,
) -> Decided | None:
    """Whether a published release ships the fixes of the issue, and the writes
    that close it; the reader holds the descriptions of its fixes."""
    number = issue["number"]
    events = fixes.events
    label = max(label_events(events, "labeled", FIXED), key=created, default=None)
    labeled = created(label or issue)
    comments = fixes.comments
    # A fix that a release closed the issue with before it was last reopened
    # didn't help. Any other reopening, such as of an issue that GitHub closed at
    # the merge, leaves the fixes as they are.
    reopened = max(
        (created(event) for event in events if event["event"] == "reopened"),
        default=None,
    )
    spent = None
    if reopened:
        closings = [created(item) for item in comments() if kind_of(item) == "released"]
        if not lifecycle.comment_on_own_issues:
            # A release closes an issue of the maintainers alone without a comment, and
            # takes the label away, which the assistant does nowhere else.
            closings += [
                created(event)
                for event in label_events(events, "unlabeled", FIXED)
                if login(event.get("actor")) == BOT
            ]
        spent = max((at for at in closings if at <= reopened), default=None)
    # The fixes that the label waits for: merged after that release, and at most
    # MERGE_LOOKBACK before the label, the latest that a sweep sets it, with the
    # time of its run. One whose words deny the fix, which GitHub lists all the
    # same, is neither awaited nor named; one whose description has no rendering
    # on `rendered` stays awaited, so that the release waits for it.
    pulls = []
    for pull in fixes.pulls:
        denied = description_denies(pull, github.repository, number, reader)
        if isinstance(denied, LeftOut):
            command(
                "notice",
                f"#{number}: GitHub's rendering of the description of "
                f"#{pull['number']} couldn't be read ({denied.reason}); the "
                "release waits for it as a fix.",
            )
        if (
            denied is not True
            and not (spent and moment(pull["mergedAt"]) <= spent)
            and labeled - moment(pull["mergedAt"]) <= MERGE_LOOKBACK + LABEL_SLACK
        ):
            pulls.append(pull)
    # The first release that ships them all, published after the last of them was
    # merged: also before the label, when a sweep set it late. Without one, the
    # label promises the next release after it, and so does a label that someone
    # set by hand, such as after a fix that fell short: never a release before it.
    since = max((moment(pull["mergedAt"]) for pull in pulls), default=labeled)
    if label and login(label.get("actor")) != BOT:
        since = max(since, labeled)
    release = first_release(
        github, releases, [pull["mergeCommit"]["oid"] for pull in pulls], since
    )
    if not release:
        return None
    silent = posted_since(comments(), "released", since) or (
        not lifecycle.comment_on_own_issues and among_maintainers(issue, comments())
    )

    def close() -> list[str]:
        if not silent:
            github.comment(
                number,
                render_released(
                    login(issue.get("user")),
                    release,
                    sorted(pull["number"] for pull in pulls),
                    issue_language(issue, comments(), reader, github),
                    lifecycle,
                    muted=MUTED in label_names(issue),
                    feature=requests_a_feature(issue),
                ),
            )
        # Closed first: with the label, the next sweep finds an issue that GitHub
        # didn't close.
        github.close(
            issue,
            "COMPLETED",
            f"Fixed and released in {release['tag_name']} on "
            f"{release['published_at'][:10]}.",
        )
        for name in (FIXED, NEEDS_TRIAGE, NEEDS_INFO, STALE):
            if name in label_names(issue):
                github.remove_label(number, name)
        try:
            github.set_milestone(number, release["tag_name"], release["published_at"])
        except GitHubError as error:
            # The milestone only files the issue; the release closed it in any case.
            command(
                "notice", f"No milestone {release['tag_name']} on #{number}: {error}"
            )
        return [f"#{number}: closed, released in {release['tag_name']}."]

    return Decided([] if silent else language_texts(reader, issue, comments()), close)


def reopened_by_hand(
    github: GitHub, number: int, comments: list[dict[str, Any]], since: datetime
) -> bool:
    """Whether someone other than the assistant reopened the issue after the sweep
    closed it for a missing answer, since the waiting began.

    Such an issue keeps its labels, which only the reporter's answer takes away, and
    a reopening is no question that starts a new waiting.
    """
    closings = [
        created(comment)
        for comment in comments
        if kind_of(comment) == "closed-unanswered" and created(comment) >= since
    ]
    return bool(closings) and any(
        event["event"] == "reopened"
        and login(event.get("actor")) != BOT
        and created(event) > closings[-1]
        for event in github.events(number)
    )


def sweep_waiting(
    github: GitHub,
    issue: dict[str, Any],
    now: datetime,
    lifecycle: Lifecycle,
    reader: TextReader = CLEANED_READER,
) -> Decided | None:
    """Remind the reporter after remind_after_days, 15 by default, and close after
    close_after_days, 30, without an answer.

    An answer is a comment or an edit of the text by the reporter after the last
    question. The closing comes on the day that the reminder named. An exempt issue
    goes on waiting without a reminder and never closes, and one that someone
    reopened by hand after its closing waits no longer. The texts of the language
    are asked for only for a comment that it posts.
    """
    number = issue["number"]
    author = login(issue.get("user"))
    comments = github.comments(number)
    since = asked_since(github, issue, comments)
    heard = answers_since(issue, comments, since)
    current = label_names(issue)
    waiting = [name for name in (NEEDS_INFO, STALE) if name in current]
    if any(
        login(comment.get("user")) == author
        and created(comment) > heard
        and conversing(issue, comment)
        for comment in comments
    ) or edited_since(github, issue, heard):
        # The event workflow missed the answer, for example while it was switched off.
        return relabeled(
            github,
            number,
            waiting,
            line=f"#{number}: the reporter answered; no longer waiting.",
        )
    if reopened_by_hand(github, number, comments, since):
        # Whoever reopened it takes it over; their next question waits anew.
        return relabeled(
            github,
            number,
            waiting,
            (NEEDS_TRIAGE,),
            f"#{number}: reopened by hand; no longer waiting.",
        )
    exempt = exemption(issue, lifecycle)
    if exempt:
        if STALE not in current:
            return None
        # Exempted after its reminder: it no longer closes.
        return relabeled(
            github,
            number,
            [STALE],
            line=f"#{number}: exempt ({exempt}); it no longer closes.",
        )
    reminders = [
        comment
        for comment in comments
        if kind_of(comment) == "reminder" and created(comment) >= since
    ]
    language = partial(issue_language, issue, comments, reader, github)
    waited = days_between(since, now)
    if reminders:
        reminded = created(reminders[-1])
        close_after = timedelta(days=lifecycle.close_after_days)
        if not (
            over(since, close_after, now)
            and day_of(now) >= closing_day(reminders[-1], lifecycle)
        ):
            return None if STALE in current else relabeled(github, number, [], (STALE,))
        posted = posted_since(comments, "closed-unanswered", reminded)

        def close() -> list[str]:
            if not posted:
                github.comment(
                    number, render_closed_unanswered(author, language(), lifecycle)
                )
            github.close(
                issue,
                "NOT_PLANNED",
                f"No answer to the questions for {waited} days; "
                f"reminded on {day_of(reminded)}.",
            )
            return [f"#{number}: closed after {waited} days without an answer."]

        return Decided([] if posted else language_texts(reader, issue, comments), close)
    # A new question started a new waiting period.
    renewed = relabeled(github, number, [STALE] if STALE in current else [])
    if not over(since, timedelta(days=lifecycle.remind_after_days), now):
        return renewed
    questions = questions_address(github, issue, comments)
    closes = now + timedelta(days=lifecycle.warning_days)

    def remind() -> list[str]:
        renewed.write()
        github.comment(number, render_reminder(author, language(), closes, questions))
        github.add_labels(number, [STALE])
        return [f"#{number}: reminded the reporter after {waited} days."]

    return Decided(language_texts(reader, issue, comments), remind)


def questions_address(
    github: GitHub, issue: dict[str, Any], comments: list[dict[str, Any]]
) -> str:
    """The address of the comment with the questions that the reporter is to answer.

    That is the last comment that asked, of a maintainer or the assistant's analysis
    or follow-up; empty when that one asked the reporter nothing, GitHub shows it
    collapsed, or GitHub gave it no address on this issue.
    """
    asked = asking(issue, comments)
    if not asked:
        return ""
    found = marker(asked[-1])
    address = str(asked[-1].get("html_url") or "")
    expected = (
        rf"https://github\.com/{re.escape(github.repository)}"
        rf"/issues/{issue['number']}#issuecomment-\d+"
    )
    if (
        (found and found[1].get("questions") != "1")
        or collapsed(asked[-1])
        or not re.fullmatch(expected, address, re.IGNORECASE)
    ):
        return ""
    return address


def sweep_duplicate(
    github: GitHub,
    issue: dict[str, Any],
    now: datetime,
    lifecycle: Lifecycle,
    reader: TextReader = CLEANED_READER,
) -> Decided | None:
    """Close a possible duplicate duplicate_grace_days after the notice, 3 by
    default, unless someone objected or the issue is exempt.

    The notice is the analysis that found the duplicate, or the comment that a
    maintainer's /assistant duplicate posted.
    """
    number = issue["number"]
    author = login(issue.get("user"))
    comments = github.comments(number)
    notices = [comment for comment in comments if is_duplicate_notice(comment)]
    if not notices:
        return None
    notice = notices[-1]
    if now - created(notice) < timedelta(days=lifecycle.duplicate_grace_days):
        return None
    exempt = exemption(issue, lifecycle)
    if exempt:
        return relabeled(
            github,
            number,
            [POSSIBLE_DUPLICATE],
            line=f"#{number}: stays open, exempt ({exempt}).",
        )
    # A comment of anyone objects, other than a command, of which only a missed
    # /assistant not-duplicate does (objecting), and a thumbs down of the reporter or
    # of anyone who may push to the repository: in the repository of an organization,
    # the owner is the organization, which never reacts. The thumbs down of an account
    # that no longer exists has no user and objects to nothing, as in learning.py.
    objected = any(
        created(comment) > created(notice)
        and not is_bot(comment.get("user"))
        and objecting(issue, comment)
        for comment in comments
    ) or any(
        user and (user == author or github.may_push(user))
        for user in (
            login(reaction.get("user"))
            for reaction in github.reactions(notice["id"])
            if reaction["content"] == "-1"
        )
    )
    kind, said = marker(notice)  # type: ignore[misc]
    original = other_issue(github, int(said["duplicate"]), number)
    outdated = relabeled(
        github,
        number,
        [POSSIBLE_DUPLICATE],
        line=(
            f"#{number}: stays open, the duplicate notice was objected to or"
            " is outdated."
        ),
    )
    # A notice from before an original had to be vouched for closes nothing; a
    # maintainer who names the original vouches for it.
    if (
        objected
        or not original
        or original["state"] != "open"
        or (kind == "analysis" and not vouched_for(original))
    ):
        return outdated
    posted = posted_since(comments, "closed-duplicate", created(notice))

    def close() -> list[str]:
        # The step decides for every issue before it writes, so an earlier write of
        # this sweep may have closed the original since: of two notices that name
        # each other, one issue closes and the other stays open.
        current = other_issue(github, original["number"], number)
        if not current or current["state"] != "open":
            return outdated.write()
        if not posted:
            language = issue_language(issue, comments, reader, github)
            github.comment(
                number, render_closed_duplicate(original["number"], language, lifecycle)
            )
        github.close(
            issue,
            "DUPLICATE",
            f"Duplicate of #{original['number']}, announced on "
            f"{created(notice):%Y-%m-%d} without objection.",
            duplicate_of=original,
        )
        github.remove_label(number, POSSIBLE_DUPLICATE)
        for name in (NEEDS_TRIAGE, NEEDS_INFO, STALE):
            if name in label_names(issue):
                github.remove_label(number, name)
        github.add_labels(number, [DUPLICATE])
        return [f"#{number}: closed as a duplicate of #{original['number']}."]

    return Decided([] if posted else language_texts(reader, issue, comments), close)


def lock_closed(
    github: GitHub,
    now: datetime,
    lifecycle: Lifecycle,
    isolate: Isolate = directly,
    reader: TextReader = CLEANED_READER,
) -> list[str]:
    """Lock the issues closed for more than lock_closed_after_days, the oldest
    first and at most LOCKS_PER_SWEEP of them; the next sweep locks the rest.

    lifecycle_problems() keeps the period at least as long as the reopen window of
    a release. Exempt issues stay unlocked; GitHub's search leaves out those with an
    exempt label, and those assigned to someone when assignees exempt. It collects
    the issues to lock first, then reads the language of their comments in one go,
    then locks them.
    """
    days_ago = timedelta(days=lifecycle.lock_closed_after_days)
    qualifiers = [f"is:closed is:unlocked closed:<{day_of(now) - days_ago}"]
    # A quote would end the name in the query; exemption() leaves such a label out.
    qualifiers += [
        f'-label:"{name}"' for name in lifecycle.exempt_labels if '"' not in name
    ]
    if lifecycle.exempt_assignees:
        qualifiers.append("no:assignee")
    entries: list[Entry] = []
    for issue in github.search_issues_where(" ".join(qualifiers)):
        if len(entries) == LOCKS_PER_SWEEP:
            break
        if issue.get("locked") or exemption(issue, lifecycle):
            continue
        name = f"#{issue['number']}"
        decision = decided(
            isolate, name, partial(lockable, github, issue, lifecycle, reader)
        )
        if decision is not None:
            entries.append((name, decision))
    return written(github, reader, isolate, entries)


def lock_issue(
    github: GitHub,
    issue: dict[str, Any],
    lifecycle: Lifecycle,
    reader: TextReader = CLEANED_READER,
) -> list[str]:
    """Lock an issue closed long ago as resolved, with one line that points to a new
    issue (lockable)."""
    decision = lockable(github, issue, lifecycle, reader)
    return [] if decision is None else decision.write()


def lockable(
    github: GitHub,
    issue: dict[str, Any],
    lifecycle: Lifecycle,
    reader: TextReader = CLEANED_READER,
) -> Decided | None:
    """Whether to lock an issue closed long ago, and the writes that lock it.

    The line comes once, also when GitHub failed the lock after it. An issue that
    someone unlocked stays unlocked: they want its conversation to go on. So does
    one whose reporter objected to its closing as a duplicate, or wrote after the
    release of a muted issue, until a maintainer answered or decided otherwise: the
    closing comment promised them that a comment is enough.
    """
    number = issue["number"]
    if any(event["event"] == "unlocked" for event in github.events(number)):
        return None
    comments = github.comments(number)
    if awaits_reopening(issue, comments):
        return None
    posted = any(kind_of(comment) == "locked" for comment in comments)

    def lock() -> list[str]:
        if not posted:
            language = issue_language(issue, comments, reader, github)
            github.comment(number, render_locked(language, lifecycle))
        github.lock(number)
        return [
            f"#{number}: locked, closed for more than "
            f"{lifecycle.lock_closed_after_days} days."
        ]

    return Decided([] if posted else language_texts(reader, issue, comments), lock)
