"""The promises of the lifecycle, for any course of events.

The comments of the assistant promise a reporter whose answer it waits for a
reminder, a closing on the day that the reminder names, and a reopening by an
answer. A state machine of Hypothesis plays the life of one issue on the fake of
GitHub, in any order: time passes with the sweep of every morning, which starts
some minutes late, and a sweep by hand now and then; the reporter answers in a
comment or by an edit of the text, or only changes the title, and the event job
sometimes misses it; a maintainer comments, also while the engine writes a
follow-up; someone collapses a comment, which the page then shows only after a
click. After every step, the checks below hold, each in its own words rather than
the code's.

A second machine plays the life of an issue with the notice of a duplicate, whose
comment promises that it closes after three days, and stays open once anyone
objects, in a comment, with a command or with a thumbs down, also where the event job
missed it. A third plays the way from the fix to the release, whose comments promise
that the issue closes with the first release that has its fixes, and that its reporter
reopens it where they fell short.
"""

import json
import re
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta

import hypothesis
import pytest
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

import issue_assistant as assistant
from support import (
    BUG_BODY,
    CONFIG,
    REF,
    FakeGitHub,
    make_answer,
    make_comment,
    make_follow_up,
    make_issue,
    make_pull,
    make_release,
    replace_everywhere,
)

REPORTER = "reporter"
OPENED = datetime(2026, 9, 1, 6, 50, tzinfo=UTC)
# The schedule of issue-lifecycle.yml, which GitHub starts up to an hour late.
MORNING = time(6, 41)
# The comments of the machine, whose numbers no comment of the fake reaches.
FIRST_ID = 10**6


# What happens in most of the examples.
MOSTLY = st.sampled_from([True, True, True, False])


def day_of(moment: datetime) -> date:
    return moment.astimezone(UTC).date()


def days(start: datetime, end: datetime) -> int:
    """The days of the calendar from one moment to the other, in UTC."""
    return (day_of(end) - day_of(start)).days


def payload(action, issue, sender, **more):
    return {
        "action": action,
        "issue": issue,
        "sender": {"login": sender, "type": "User"},
        **more,
    }


class Life(RuleBasedStateMachine):
    """The issue #12 on the fake of GitHub, whose clock moves on with the sweep of
    every morning."""

    # Whether the sweeps look for merged fixes and releases.
    RELEASES = False

    def __init__(self):
        super().__init__()
        opened = assistant.stamp(OPENED)
        issue = make_issue(labels=("bug",), created_at=opened, updated_at=opened)
        self.github = FakeGitHub(CONFIG, issue)
        self.github.clock = OPENED
        self.ids = FIRST_ID

    @property
    def issue(self):
        return self.github.store[12]

    @property
    def comments(self):
        return self.github.comment_store.get(12, [])

    def wait(self, period, late=0):
        """Let the period pass, with the sweep of every morning in it."""
        end = self.github.clock + period
        while True:
            morning = datetime.combine(day_of(self.github.clock), MORNING, UTC)
            if morning <= self.github.clock:
                morning += timedelta(days=1)
            if morning > end:
                break
            # How late GitHub starts the schedule changes from day to day.
            self.sweep(morning + timedelta(minutes=(late + 17 * morning.day) % 60))
        self.github.clock = max(self.github.clock, end)

    def sweep(self, start):
        # What the sweep writes comes some seconds after its start.
        self.github.clock = start + timedelta(seconds=20)
        # The fake counts the pages of one command; here are as many as mornings.
        self.github.pages = 0
        assistant.sweep(self.github, start, releases=self.RELEASES)

    def write(self, author, body, association="NONE"):
        self.ids += 1
        comment = make_comment(self.ids, author, body, 0, association)
        comment["created_at"] = self.github.time()
        self.github.comment_store.setdefault(12, []).append(comment)
        return comment

    def reopen_by_hand(self):
        self.issue.update(state="open", closed_at=None, state_reason="reopened")
        self.github.event_store[12].append(
            {
                "event": "reopened",
                "actor": {"login": "maintainer", "type": "User"},
                "created_at": self.github.time(),
            }
        )

    def event(self, name, action, sender, **more):
        """What the event job does with an event of the issue."""
        return assistant.handle_event(
            self.github,
            name,
            payload(action, self.github.issue(12), sender, **more),
            CONFIG,
        )

    def of_kind(self, *kinds):
        return [
            comment for comment in self.comments if assistant.kind_of(comment) in kinds
        ]


class Lifecycle(Life):
    def __init__(self):
        super().__init__()
        # The reporter's edits of the text while the issue is open; the fake keeps
        # only the last one, as GitHub's lastEditedAt does.
        self.edits: list[datetime] = []

    # What happens

    @initialize(asks=st.booleans())
    def the_analysis(self, asks):
        missing = ["Which version?"] if asks else []
        answer = make_answer(areas=[], missing_information=missing)
        assistant.apply_answer(
            self.github, "triage", 12, json.dumps(answer), CONFIG, REF
        )

    @rule(
        days=st.integers(min_value=0, max_value=20),
        hours=st.integers(min_value=0, max_value=23),
        late=st.integers(min_value=0, max_value=59),
    )
    def time_passes(self, days, hours, late):
        self.wait(timedelta(days=days, hours=hours, minutes=1), late)

    @rule()
    def a_sweep_by_hand(self):
        self.sweep(self.github.clock)

    @rule(missed=st.booleans(), data=st.data())
    def the_reporter_comments(self, missed, data):
        self.wait(timedelta(minutes=1))
        closed = self.issue["state"] == "closed"
        comment = self.write(REPORTER, "Here is the log.")
        if missed:
            # The event job didn't run, for example while it was switched off.
            return
        plan = self.event("issue_comment", "created", REPORTER, comment=comment)
        if closed:
            # Only the sweep closes the issue here: "as soon as you answer here,
            # it reopens automatically".
            assert self.issue["state"] == "open"
        self.follow_up(plan, data)

    @rule(
        part=st.sampled_from(["title", "text", "both"]),
        missed=st.booleans(),
        data=st.data(),
    )
    def the_reporter_edits(self, part, missed, data):
        self.wait(timedelta(minutes=1))
        before = assistant.label_names(self.issue)
        changes = {}
        if part != "text":
            changes["title"] = f"The live card stays empty ({len(self.github.calls)})"
        if part != "title":
            changes["body"] = f"{BUG_BODY}\nVersion 1.9.{len(self.github.calls)}"
            if self.issue["state"] == "open":
                self.edits.append(self.github.clock)
        changed = self.github.edit(12, REPORTER, **changes)
        if missed:
            return
        plan = self.event("issues", "edited", REPORTER, changes=changed)
        if part == "title":
            # A new title answers nothing: the issue goes on as it was.
            assert plan.mode == "none"
            assert assistant.label_names(self.issue) == before
        self.follow_up(plan, data)

    @precondition(lambda self: self.issue["state"] == "open")
    @rule(data=st.data())
    def a_maintainer_comments(self, data):
        self.wait(timedelta(minutes=1))
        self.maintainer(
            self.write("maintainer", "Can you send the log?", "OWNER"), data
        )

    @precondition(lambda self: self.comments)
    @rule(
        data=st.data(),
        reason=st.sampled_from(["spam", "off-topic", "outdated", "resolved", None]),
    )
    def a_moderator_collapses_a_comment(self, data, reason):
        """Someone who may hide comments but neither close nor label the issue, such
        as a moderator of the organization, collapses any comment: the reporter's
        answer, a maintainer's question or one of the assistant. The promises below
        count it as before."""
        comment = data.draw(st.sampled_from(self.comments), label="the comment")
        comment["minimized"] = {"reason": reason}

    # How it happens

    def follow_up(self, plan, data):
        """The run of the engine that the event job started, which takes a minute
        or two, in which a maintainer may join the conversation."""
        if plan.mode != "follow-up":
            return
        self.wait(timedelta(minutes=1))
        joined = None
        if data.draw(st.booleans(), label="a maintainer joins while the engine writes"):
            joined = self.write("maintainer", "Thanks, I'll look into it.", "OWNER")
        self.wait(timedelta(minutes=1))
        asks = data.draw(st.booleans(), label="the follow-up asks again")
        answer = make_follow_up(missing_information=["And the log?"] if asks else [])
        assistant.apply_answer(
            self.github, "follow-up", 12, json.dumps(answer), CONFIG, REF
        )
        if joined:
            # The event of the maintainer's comment waited for this run.
            self.maintainer(joined, data)

    def maintainer(self, comment, data):
        plan = self.event("issue_comment", "created", "maintainer", comment=comment)
        if plan.mode == "maintainer-reply":
            waits = data.draw(st.booleans(), label="the maintainer asked the reporter")
            reply = {"waiting_for_reporter": waits, "reason": "Asked for the log."}
            assistant.apply_answer(
                self.github, "maintainer-reply", 12, json.dumps(reply), CONFIG, REF
            )

    # What the comments promise

    def questions(self):
        """The moments that start a waiting: every analysis and follow-up of the
        assistant, every comment of a maintainer, and the label needs-info."""
        labeled = [
            assistant.created(event)
            for event in self.github.event_store.get(12, [])
            if event["event"] == "labeled" and event["label"]["name"] == "needs-info"
        ]
        return labeled + [
            assistant.created(comment)
            for comment in self.comments
            if assistant.kind_of(comment) in {"analysis", "follow-up"}
            or comment["author_association"] == "OWNER"
        ]

    def answers(self):
        """The reporter's comments, and edits of the text while the issue was open."""
        return self.edits + [
            assistant.created(comment)
            for comment in self.comments
            if comment["user"]["login"] == REPORTER
        ]

    def asked_before(self, moment):
        return max(question for question in self.questions() if question < moment)

    def answered_between(self, start, end):
        return any(start < answer < end for answer in self.answers())

    @invariant()
    def a_stale_issue_waits_for_its_reporter(self):
        labels = assistant.label_names(self.issue)
        assert "stale" not in labels or "needs-info" in labels

    @invariant()
    def one_reminder_per_question_and_none_after_an_answer(self):
        reminders = [assistant.created(item) for item in self.of_kind("reminder")]
        asked = [self.asked_before(reminder) for reminder in reminders]
        assert max(Counter(asked).values(), default=0) <= 1
        for question, reminder in zip(asked, reminders, strict=True):
            assert days(question, reminder) >= 15
            assert not self.answered_between(question, reminder)

    @invariant()
    def a_closing_comes_on_the_named_day_and_never_after_an_answer(self):
        for closing in map(assistant.created, self.of_kind("closed-unanswered")):
            question = self.asked_before(closing)
            assert not self.answered_between(question, closing)
            assert days(question, closing) >= 30
            reminders = [
                comment
                for comment in reversed(self.of_kind("reminder"))
                if question < assistant.created(comment) < closing
            ]
            assert reminders, "closed without a reminder"
            reminder = reminders[0]
            named = date.fromisoformat(assistant.marker(reminder)[1]["closes"])
            moment = datetime.combine(named, MORNING, UTC)
            assert assistant.format_date(moment, "en") in reminder["body"]
            assert day_of(closing) >= named

    @invariant()
    def an_unanswered_issue_closes_on_the_named_day_at_the_latest(self):
        """With a sweep every morning, the day that a reminder names is day 30, and
        its sweep closes the issue."""
        if self.issue["state"] != "open":
            return
        if "needs-info" not in assistant.label_names(self.issue):
            return
        question = max(self.questions())
        if any(answer > question for answer in self.answers()):
            return
        assert days(question, self.github.clock) <= 30

    @invariant()
    def a_follow_up_stays_out_of_a_conversation_that_a_maintainer_joined(self):
        asks = [
            assistant.created(comment)
            for comment in self.comments
            if assistant.kind_of(comment) in {"analysis", "follow-up"}
        ]
        follow_ups = [assistant.created(item) for item in self.of_kind("follow-up")]
        assert len(follow_ups) <= assistant.DEFAULT_LIFECYCLE.max_follow_ups
        maintainers = [
            assistant.created(comment)
            for comment in self.comments
            if comment["author_association"] == "OWNER"
        ]
        for posted in follow_ups:
            before = max(ask for ask in asks if ask < posted)
            assert not any(before < joined < posted for joined in maintainers)


class Duplicate(Life):
    """#12 with the notice that it looks like a duplicate of the older #7."""

    GRACE = timedelta(days=3)
    # Long enough for the sweep to close the issue, or to have kept it open.
    AFTERWARDS = GRACE + timedelta(days=2)
    # The words of the notice: a comment, or a thumbs down on the notice of the
    # reporter or of a maintainer. A command is none, but the one that says so.
    SAID = {
        "It is something else.": True,
        "/assistant not-duplicate": True,
        "/assistant mute": False,
    }

    def __init__(self):
        super().__init__()
        self.github.store[7] = make_issue(7, labels=("bug",), days_ago=90)
        # When someone objected, and when #7 was closed.
        self.objections: list[datetime] = []
        self.original_closed: list[datetime] = []

    # What happens

    @initialize()
    def the_analysis(self):
        sure = {"number": 7, "confidence": "high", "reason": "The same card."}
        answer = make_answer(areas=[], duplicates=[sure])
        assistant.apply_answer(
            self.github, "triage", 12, json.dumps(answer), CONFIG, REF
        )
        assert len(self.notices()) == 1

    @rule(
        days=st.integers(min_value=0, max_value=4),
        hours=st.integers(min_value=0, max_value=23),
        late=st.integers(min_value=0, max_value=59),
    )
    def time_passes(self, days, hours, late):
        self.wait(timedelta(days=days, hours=hours, minutes=1), late)

    # The event job takes the label away at once, and with it all that the sweep has to
    # judge: so most of the comments are those that it missed. And mostly the grace
    # passes after each event, before another one says the same.
    @rule(
        who=st.sampled_from([REPORTER, "stranger", "maintainer", "helper[bot]"]),
        text=st.sampled_from(sorted(SAID)),
        missed=MOSTLY,
        last=MOSTLY,
    )
    def someone_comments(self, who, text, missed, last):
        self.wait(timedelta(minutes=1))
        closed = self.issue["state"] == "closed"
        role = "OWNER" if who == "maintainer" else "NONE"
        comment = self.write(who, text, role)
        # Only the reporter and the maintainers may give these commands: a refused one
        # is a comment as any other. An app says nothing.
        refused = who == "stranger" or (who == REPORTER and text == "/assistant mute")
        if who != "helper[bot]" and (self.SAID[text] or refused):
            self.objections.append(self.github.clock)
        if not missed:
            self.event("issue_comment", "created", who, comment=comment)
        if closed:
            assert self.issue["state"] == "closed"
            if not missed and who == REPORTER:
                # "write a comment and the maintainers will reopen it"
                assert assistant.NEEDS_TRIAGE in assistant.label_names(self.issue)
        if last:
            self.wait(self.AFTERWARDS)

    @rule(
        who=st.sampled_from([REPORTER, "stranger", "owner", None]),
        content=st.sampled_from(["-1", "-1", "+1", "confused"]),
        last=MOSTLY,
    )
    def someone_reacts_to_the_notice(self, who, content, last):
        self.wait(timedelta(minutes=1))
        notice = self.notices()[-1]
        self.github.reaction_store.setdefault(notice["id"], []).append(
            {"content": content, "user": who and {"login": who, "type": "User"}}
        )
        if content == "-1" and who in (REPORTER, "owner"):
            self.objections.append(self.github.clock)
        if last:
            self.wait(self.AFTERWARDS)

    @precondition(lambda self: self.issue["state"] == "open")
    @rule()
    def the_reporter_edits(self):
        self.wait(timedelta(minutes=1))
        body = f"{BUG_BODY}\nVersion 1.9.{len(self.github.calls)}"
        changed = self.github.edit(12, REPORTER, body=body)
        self.event("issues", "edited", REPORTER, changes=changed)

    @rule(last=MOSTLY)
    def the_original_closes_or_reopens(self, last):
        self.wait(timedelta(minutes=1))
        original = self.github.store[7]
        if original["state"] == "open":
            original["state"] = "closed"
            self.original_closed.append(self.github.clock)
        else:
            original["state"] = "open"
        if last:
            self.wait(self.AFTERWARDS)

    @rule()
    def a_maintainer_names_the_original(self):
        """A new notice, on an issue and an original that are open again."""
        self.wait(timedelta(minutes=1))
        self.github.store[7]["state"] = "open"
        if self.issue["state"] == "closed":
            self.a_maintainer_reopens_the_issue()
        comment = self.write("maintainer", "/assistant duplicate #7", "OWNER")
        before = len(self.notices())
        self.event("issue_comment", "created", "maintainer", comment=comment)
        assert len(self.notices()) == before + 1

    @precondition(lambda self: self.issue["state"] == "closed")
    @rule()
    def a_maintainer_reopens_the_issue(self):
        self.wait(timedelta(minutes=1))
        self.reopen_by_hand()
        self.objections.append(self.github.clock)

    @rule(data=st.data())
    def a_moderator_collapses_a_comment(self, data):
        comment = data.draw(st.sampled_from(self.comments), label="the comment")
        comment["minimized"] = {"reason": "off-topic"}

    # What the notice promises

    def notices(self):
        return [
            comment
            for comment in self.of_kind("analysis", "duplicate")
            if assistant.marker(comment)[1].get("duplicate") == "7"
        ]

    def noticed_before(self, moment):
        return max(
            noticed
            for noticed in map(assistant.created, self.notices())
            if noticed < moment
        )

    @invariant()
    def a_closing_comes_after_the_grace_and_never_after_an_objection(self):
        closings = [
            assistant.created(comment) for comment in self.of_kind("closed-duplicate")
        ]
        noticed = [self.noticed_before(closing) for closing in closings]
        assert max(Counter(noticed).values(), default=0) <= 1
        for notice, closing in zip(noticed, closings, strict=True):
            assert closing - notice >= self.GRACE
            assert not any(notice < said < closing for said in self.objections)

    @invariant()
    def a_closed_issue_is_a_duplicate_of_an_original_that_was_open(self):
        if self.issue["state"] == "open":
            return
        labels = assistant.label_names(self.issue)
        assert "duplicate" in labels and "possible-duplicate" not in labels
        assert self.issue["duplicate_of"] == "I_7"
        closing = assistant.moment(self.issue["closed_at"])
        if self.github.store[7]["state"] == "closed":
            assert self.original_closed[-1] >= closing

    @invariant()
    def an_issue_that_nobody_objects_to_closes_the_morning_after_the_grace(self):
        if self.issue["state"] == "closed" or not self.notices():
            return
        notice = assistant.created(self.notices()[-1])
        if any(moment > notice for moment in self.objections + self.original_closed):
            return
        # A notice minutes after the sweep of a morning waits for that of the day after
        # its grace, which GitHub starts up to an hour late.
        most = self.GRACE + timedelta(days=1, hours=1)
        assert self.github.clock - notice <= most


class Fixed(Life):
    """#12, open, while pull requests fix it and releases ship them."""

    RELEASES = True

    def __init__(self):
        super().__init__()
        # When each pull request merged, by its number; and of each final release, by
        # its tag, when it came and which of them it has.
        self.merged: dict[int, datetime] = {}
        self.released: dict[str, tuple[datetime, set[int]]] = {}
        self.releases = 0
        # Whether a maintainer took the label away since the last merge.
        self.withdrawn = False
        # When the issue was opened, or last reopened.
        self.since = OPENED

    # What happens

    @initialize(released=st.booleans())
    def the_first_fix(self, released):
        self.a_pull_request_merges(False, True)
        if released:
            self.a_release_comes_out(True, False, False)

    @rule(
        days=st.integers(min_value=0, max_value=6),
        hours=st.integers(min_value=0, max_value=23),
        late=st.integers(min_value=0, max_value=59),
    )
    def time_passes(self, days, hours, late):
        self.wait(timedelta(days=days, hours=hours, minutes=1), late)

    @precondition(lambda self: self.issue["state"] == "open")
    @rule(missed=st.booleans(), closes=MOSTLY)
    def a_pull_request_merges(self, missed, closes):
        self.wait(timedelta(minutes=1))
        number = 40 + len(self.github.pull_store)
        now = self.github.time()
        pull = make_pull(number, mergedAt=now, updatedAt=now)
        if closes:
            self.merged[number] = self.github.clock
            self.withdrawn = False
        else:
            # GitHub links it all the same.
            pull["body"] = "This does not fix #12, only the words around it."
        self.github.pull_store.append(pull)
        if not missed:
            self.sweep(self.github.clock)

    @rule(final=MOSTLY, missed=st.booleans(), behind=MOSTLY.map(lambda it: not it))
    def a_release_comes_out(self, final, missed, behind):
        """With every merge so far or, `behind`, from a branch without the last one."""
        self.wait(timedelta(minutes=1))
        self.releases += 1
        tag = f"v1.{self.releases}.0"
        pulls = self.github.pull_store[: -1 if behind else None]
        self.github.contained |= {(pull["mergeCommit"]["oid"], tag) for pull in pulls}
        self.github.release_store.append(
            make_release(tag, published_at=self.github.time(), prerelease=not final)
        )
        if final:
            ships = {pull["number"] for pull in pulls}
            self.released[tag] = (self.github.clock, ships)
        if not missed:
            self.sweep(self.github.clock)

    @precondition(lambda self: self.issue["state"] == "closed")
    @rule(persists=MOSTLY)
    def the_reporter_comments(self, persists):
        self.wait(timedelta(minutes=1))
        comment = self.write(REPORTER, "I updated to it.")
        plan = self.event("issue_comment", "created", REPORTER, comment=comment)
        closed = assistant.created(self.of_kind("released")[-1])
        if plan.mode == "none":
            # Too late, or too many comments since that release.
            said = [
                note for note in plan.notes if "long ago" in note or "Limit" in note
            ]
            assert said, plan.notes
            return
        assert plan.mode == "release-reply"
        assert self.github.clock - closed <= timedelta(days=30)
        answer = {
            "problem_persists": persists,
            "reason": "As before.",
            "language": "en",
        }
        assistant.apply_answer(
            self.github, plan.mode, 12, json.dumps(answer), CONFIG, REF
        )
        assert self.issue["state"] == ("open" if persists else "closed")
        self.since = self.github.clock if persists else self.since

    @precondition(lambda self: self.issue["state"] == "closed")
    @rule()
    def a_maintainer_reopens_the_issue(self):
        self.wait(timedelta(minutes=1))
        self.reopen_by_hand()
        self.since = self.github.clock

    @precondition(lambda self: assistant.FIXED in assistant.label_names(self.issue))
    @rule()
    def a_maintainer_takes_the_label_away(self):
        """The fix fell short: its notice never comes back, nor does its label."""
        self.github.rest(f"issues/12/labels/{assistant.FIXED}", method="DELETE")
        self.withdrawn = True

    # What the comments promise

    def closings(self):
        """The release that each closing comment names, the pull requests that it names,
        and when it came."""
        return [
            (
                re.search(r"Released in \[([^\]]+)\]", comment["body"])[1],
                {int(number) for number in re.findall(r"#(\d+)", comment["body"])},
                assistant.created(comment),
            )
            for comment in self.of_kind("released")
        ]

    @invariant()
    def a_closing_names_a_final_release_that_has_the_fixes(self):
        before = OPENED
        for tag, named, at in self.closings():
            assert tag in self.released, "a pre-release"
            published, ships = self.released[tag]
            assert named and named <= ships & set(self.merged)
            assert max(self.merged[number] for number in named) < published <= at
            # After a reopening, only fixes since the release that fell short.
            assert min(self.merged[number] for number in named) > before
            before = at

    @invariant()
    def only_a_release_closes_the_issue(self):
        labels = assistant.label_names(self.issue)
        if self.issue["state"] == "closed":
            *_, at = self.closings()[-1]
            assert abs(assistant.moment(self.issue["closed_at"]) - at) < timedelta(1)
            assert assistant.FIXED not in labels
        elif assistant.FIXED in labels:
            assert self.merged

    @invariant()
    def each_fix_is_announced_once(self):
        told = [
            int(assistant.marker(item)[1]["pull"]) for item in self.of_kind("fixed")
        ]
        assert len(set(told)) == len(told) and set(told) <= set(self.merged)

    def shipped(self, moment):
        """When the first release came out that has every fix which the issue waited for
        at the moment; None without one, or where it waited for none."""
        before = max((at for *_, at in self.closings() if at < moment), default=OPENED)
        waiting = {
            number: at for number, at in self.merged.items() if before < at <= moment
        }
        return min(
            (
                published
                for published, ships in self.released.values()
                if waiting
                and set(waiting) <= ships
                and max(waiting.values()) < published <= moment
            ),
            default=None,
        )

    @invariant()
    def the_first_release_with_the_fixes_closes_the_issue_by_the_next_morning(self):
        if self.issue["state"] == "closed" or self.withdrawn:
            return
        shipped = self.shipped(self.github.clock)
        if shipped:
            assert self.github.clock - shipped <= timedelta(days=1, hours=1)

    @invariant()
    def no_notice_promises_the_next_release_once_one_has_the_fix(self):
        for notice in map(assistant.created, self.of_kind("fixed")):
            assert not self.shipped(notice)


def play(monkeypatch, machine):
    # The answers name no file, so the files of the checkout don't matter.
    replace_everywhere(monkeypatch, "tracked_files", lambda root: set())
    run_state_machine_as_test(
        machine,
        settings=hypothesis.settings(
            stateful_step_count=40,
            suppress_health_check=[hypothesis.HealthCheck.too_slow],
        ),
    )


@pytest.mark.hypothesis
def test_the_lifecycle_keeps_its_promises(monkeypatch):
    play(monkeypatch, Lifecycle)


@pytest.mark.hypothesis
def test_the_notice_of_a_duplicate_keeps_its_promises(monkeypatch):
    play(monkeypatch, Duplicate)


@pytest.mark.hypothesis
def test_the_way_from_the_fix_to_the_release_keeps_its_promises(monkeypatch):
    play(monkeypatch, Fixed)
