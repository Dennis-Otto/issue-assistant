"""`evaluate --paired` (#545): each sample replayed in the arms of a paired run, A
with today's reading `cleaned`, A' with A again and D with the reading `rendered`,
all through one Then of the sample with the same memo and the same moment, and the
file of the run written anew after each sample.

What the replays read reaches the file only as counts, and what they failed on only
as its kind: no text of an issue, of a context or of the engine reaches the file,
the report or the log, not even in a failure.
"""

from __future__ import annotations

import hashlib
import itertools
import os
import time
from collections import Counter
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

from .answer import parse_answer
from .applying import questions
from .attachments import ATTACHMENTS, attachments_of, read_index
from .constants import MOST_PAIRED, PAIRED_SEED
from .context import REMOVED, ContextCounts, write_context
from .converter import TAKEN_OUT
from .engines import ENGINES, engine_named
from .errors import AssistantError, GitHubError
from .evaluation import (
    RENDERINGS_HELD,
    SCORED_GROUPS,
    Answered,
    EngineFailure,
    HeldRenderings,
    Sample,
    Then,
    chosen_labels,
    first_renderings,
    named_duplicates,
    nothing_to_replay,
    samples_among,
)
from .github import GitHub
from .learning import plural
from .pairing import (
    ARM_A,
    ARM_D,
    FALLBACK_REASONS,
    PAIRED_ARMS,
    PAIRED_FAILURES,
    ArmReplay,
    PairedRun,
    PairedSample,
    paired_tables,
    render_paired_report,
)
from .paths import CONTEXT
from .reading import CLEANED_READER, READING_CLEANED, READING_RENDERED, LeftOutTask
from .renderings import ISSUE, REASONS, Limits, Renderings
from .settings import Config, task_run
from .values import command

# The key of FALLBACK_REASONS of each reason of the reading rendered.
FALLBACK_KEYS = {reason: key for key, reason in FALLBACK_REASONS.items()}
# The calls of an arm that its Then counts, as CALL_TITLES of pairing.py names them.
SEARCHES = "searches"
READS = "reads"


def paired_order(repository: str, number: int) -> str:
    """The place of a closed issue in the order of a paired run: the SHA-256 of
    PAIRED_SEED, the repository and its number, which no other issue changes."""
    key = f"{PAIRED_SEED} {repository} {number}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def paired_samples(
    github: GitHub, config: Config, count: int, skip: frozenset[int]
) -> tuple[list[Sample], Counter[str]]:
    """The samples of a paired run: of every closed issue that `evaluate` reads, up
    to EVALUATION_PAGES, in the order of paired_order and without those of `skip`,
    the first `count` that have one, and how many of the others that it read for
    them it left out, by the key of LEFT_OUT. Taken at random from the pool, not the
    newest, so that a run says something of the pool and not of the last weeks."""
    issues = sorted(
        (issue for issue in github.closed_issues() if issue["number"] not in skip),
        key=lambda issue: paired_order(config.repository, issue["number"]),
    )
    return samples_among(github, config, issues, count)


def arm_order(arms: str, index: int) -> tuple[str, ...]:
    """The order of the arms of the sample `index`, counted from 0: with A', the
    permutation index mod 6 of (A, A', D) in the order of itertools.permutations;
    without, A first for an even sample and D first for an odd one. So a drift of
    the engine over a run counts as no effect of D."""
    orders = list(itertools.permutations(PAIRED_ARMS[arms]))
    return orders[index % len(orders)]


class PairedThen(Then):
    """Then of one sample of a paired run, which keeps for all its arms each read
    that Then passes on to GitHub: each search by its query, each related repository
    with its own searches, and the reactions, the permissions and the other issues
    that the corrections and the duplicates read, also a read that failed. So A and
    A' read the same bytes, and D sends a search again only for words of its own.

    `calls` counts what the replays of the sample passed on to GitHub: the searches
    and the other reads. The windows of the run, which first_renderings reads into
    the memo before the first replay, are not among them."""

    def __init__(
        self,
        github: GitHub,
        sample: Sample,
        memo: dict[str, Any],
        calls: Counter[str] | None = None,
    ) -> None:
        super().__init__(github, sample, memo)
        self.calls: Counter[str] = Counter() if calls is None else calls
        self.kept: dict[tuple[str, object], tuple[Any, GitHubError | None]] = {}
        self.siblings: dict[str, GitHub | None] = {}

    def _kept(self, key: tuple[str, object], read: Callable[[], Any], call: str) -> Any:
        if key not in self.kept:
            self.calls[call] += 1
            try:
                self.kept[key] = (read(), None)
            except GitHubError as error:
                self.kept[key] = (None, error)
        found, failed = self.kept[key]
        if failed is not None:
            raise failed
        return deepcopy(found)

    def _once(self, key: str, read: Callable[[], Any]) -> Any:
        if key not in self.memo:
            self.calls[READS] += 1
        return super()._once(key, read)

    def issue(self, number: int) -> dict[str, Any]:
        if number == self.sample.number:
            return super().issue(number)
        found: dict[str, Any] = self._kept(
            ("issue", number), lambda: Then.issue(self, number), READS
        )
        return found

    def reactions(self, comment_id: int) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = self._kept(
            ("reactions", comment_id), lambda: Then.reactions(self, comment_id), READS
        )
        return found

    def may_push(self, user: str) -> bool:
        found: bool = self._kept(
            ("may push", user), lambda: Then.may_push(self, user), READS
        )
        return found

    def search(self, query: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = self._kept(
            ("search", query), lambda: Then.search(self, query), SEARCHES
        )
        return found

    def sibling(self, repository: str) -> GitHub | None:
        if repository not in self.siblings:
            other = self.now.sibling(repository)
            self.siblings[repository] = (
                None
                if other is None
                else PairedThen(
                    other,
                    self.sample,
                    {RENDERINGS_HELD: self.held_renderings()},
                    self.calls,
                )
            )
        return self.siblings[repository]


@dataclass(frozen=True)
class ArmRead:
    """One arm of a sample: its replay, the files of its context, and the renderings
    that its reader read, None on `cleaned`."""

    replay: ArmReplay
    files: dict[str, bytes]
    renderings: Renderings | None


def context_files(root: Path) -> dict[str, bytes]:
    """Every file of the context folder, by its path in it."""
    folder = root / CONTEXT
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def undownloaded(
    then: Then, config: Config, sample: Sample, counted: ContextCounts
) -> int:
    """The attachments that the context names and that Evaluate didn't download:
    every one in Evaluate, whatever the reading. They are counted apart, so that the
    sums of A and of D differ only by the reading."""
    index = read_index(config.root / ATTACHMENTS)
    found = attachments_of(
        then.issue(sample.number),
        then.comments(sample.number),
        config.repository,
        counted.reader or CLEANED_READER,
    )
    return sum(item.url not in index for item in found)


def failure_of(step: str, error: AssistantError) -> str:
    """The key of PAIRED_FAILURES of an error of the assistant at a step of an arm:
    the kind that the engine's failure carries, or the step."""
    if isinstance(error, LeftOutTask):
        return "left_out"
    if step == "engine":
        return error.kind if isinstance(error, EngineFailure) else "engine"
    return step


def replay_arm(
    then: PairedThen,
    config: Config,
    sample: Sample,
    arm: str,
    answer: Callable[[], Answered],
) -> ArmRead:
    """One arm of a sample: its context written anew on its reading, the engine's
    answer, and what that answer chose, in counts; a failure by its kind alone."""
    counted = ContextCounts()
    before = then.calls.copy()
    began = time.monotonic()
    files: dict[str, bytes] = {}
    failed, answered, chosen, attached = "", None, None, 0
    step = "context"
    try:
        write_context(
            then,
            sample.number,
            "triage",
            config,
            reading=READING_RENDERED if arm == ARM_D else READING_CLEANED,
            counted=counted,
        )
        files = context_files(config.root)
        attached = undownloaded(then, config, sample, counted)
        step = "engine"
        answered = answer()
        step = "parse"
        chosen = parse_answer("triage", answered.text, config)
    except GitHubError:
        failed = "github"
    except AssistantError as error:
        failed = failure_of(step, error)
    named: tuple[int, ...] = ()
    sure = None
    if chosen is not None:
        try:
            named, sure = named_duplicates(then, sample.number, chosen)
        except GitHubError:
            failed = "github"
    labels = chosen_labels(chosen, config) if chosen is not None and not failed else {}
    renderings = counted.reader.renderings if counted.reader else None
    spent = then.calls - before
    replay = ArmReplay(
        failed,
        {
            group: (
                len(labels.get(group, frozenset()) & sample.labels[group]),
                len(labels.get(group, frozenset()) - sample.labels[group]),
            )
            for group in SCORED_GROUPS
        },
        () if failed else named,
        None if failed else sure,
        chosen is not None and not failed and bool(questions(chosen, config)),
        answered.cost if answered else None,
        round(time.monotonic() - began, 3),
        answered.turns if answered else None,
        len(renderings.html) if renderings else 0,
        {
            key: renderings.fallbacks[reason] if renderings else 0
            for key, reason in FALLBACK_REASONS.items()
        },
        {
            name: getattr(counted.own, name) + getattr(counted.elsewhere, name)
            for name, _ in REMOVED
        }
        | {"undownloaded": attached},
        {
            SEARCHES: spent[SEARCHES],
            READS: spent[READS],
            "requests": renderings.requests if renderings else 0,
            "failed": renderings.failed if renderings else 0,
            "points": renderings.points if renderings else 0,
            "seconds": round(renderings.seconds, 3) if renderings else 0.0,
        },
        counted.reader.taken.by_kind()
        if counted.reader
        else dict.fromkeys(TAKEN_OUT, 0),
    )
    return ArmRead(replay, files, renderings)


def paired_sample(
    then: PairedThen,
    config: Config,
    order: tuple[str, ...],
    answer: Callable[[], Answered],
    place: str,
) -> PairedSample:
    """A sample replayed in each arm of `order`, with what people decided and what D
    did with its own text and its context, in counts."""
    sample = then.sample
    found: dict[str, ArmRead] = {}
    for arm in order:
        found[arm] = replay_arm(then, config, sample, arm, answer)
        failed = found[arm].replay.failed
        # The kind of a failure alone, never its message.
        print(
            f"{place}, {arm}: "
            + (f"failed, {PAIRED_FAILURES[failed]}" if failed else "answered")
        )
    cleaned, rendered = found[ARM_A].files, found[ARM_D].files
    both = bool(cleaned) and bool(rendered)
    renderings = found[ARM_D].renderings
    reason = (
        renderings.reasons.get((config.repository, ISSUE, sample.number, ""))
        if renderings
        else None
    )
    return PairedSample(
        sample.number,
        {group: len(sample.labels[group]) for group in SCORED_GROUPS},
        sample.original,
        sample.asked,
        both and cleaned.get("issue.md") != rendered.get("issue.md"),
        both and cleaned != rendered,
        FALLBACK_KEYS[reason] if reason else "",
        order,
        {arm: found[arm].replay for arm in order},
    )


def rendered_at_all(found: Renderings | None, samples: int) -> Renderings:
    """The renderings before the first replay, or an error when not one text got
    one: D would then leave out every text that A reads, and the replays would cost
    for nothing."""
    if found is None:
        raise AssistantError(
            f"GitHub failed on the texts of the {plural(samples, 'sample')}, so no "
            "rendering was asked for, and D would leave out every text that A reads. "
            "The paired run stopped before its first replay."
        )
    if found.html:
        return found
    reasons = "; ".join(
        f"{reason}: {found.fallbacks[reason]}"
        for reason in REASONS
        if found.fallbacks[reason]
    )
    raise AssistantError(
        f"Not one text of the {plural(samples, 'sample')} got a rendering, so D "
        "would leave out every text that A reads. The paired run stopped before its "
        f"first replay. Texts left out: {sum(found.fallbacks.values())}"
        + (f" ({reasons})." if reasons else ".")
    )


def write_paired(path: Path, run: PairedRun) -> None:
    """The file of the run, written anew whole: a run stopped on its way keeps the
    samples that it finished."""
    part = path.with_name(f"{path.name}.part")
    part.write_text(run.as_json(), encoding="utf-8")
    os.replace(part, path)


def unexpected(error: Exception) -> Exception:
    """An error raised before the first replay as it is when the assistant raised
    it, any other by its type alone: its message or a traceback could hold the text
    of an issue."""
    if isinstance(error, (AssistantError, GitHubError)):
        return error
    return AssistantError(
        f"The paired run stopped before its first replay on an unexpected "
        f"{type(error).__name__}."
    )


def evaluate_paired(
    github: GitHub,
    config: Config,
    count: int,
    arms: str,
    skip: frozenset[int],
    report: Path,
    answer: Callable[[], Answered],
    day: date,
    reading: str = READING_CLEANED,
) -> tuple[list[str], str]:
    """Replay `count` samples in the arms of `arms`, write the file of the run next
    to `report` after each sample, then the report, and return the lines of the
    summary with the tables of the measures, which the summary of the job shows.

    The renderings are asked for once, before the first replay, through the memo
    of Evaluate and within its limits, which count each sample once, whatever the
    arms; a replay of D asks only for what the memo doesn't hold yet. Any error but
    a failure of an arm ends the run by its type alone."""
    if reading == READING_RENDERED:
        raise AssistantError(
            "--paired reads both readings, so it takes no READING=rendered and no "
            '[context] reading = "rendered": set READING to cleaned.'
        )
    if not 1 <= count <= MOST_PAIRED:
        raise AssistantError(
            f"--issues of a paired run must be a whole number from 1 to {MOST_PAIRED}, "
            f"not {count}."
        )
    # The replays read again the comments and events that the choice read.
    github.remember()
    try:
        samples, left_out = paired_samples(github, config, count, skip)
    except Exception as error:
        raise unexpected(error) from None
    if not samples:
        lines = nothing_to_replay(left_out)
        command("notice", "\n".join(lines))
        return lines, ""
    memo: dict[str, Any] = {
        RENDERINGS_HELD: HeldRenderings(Limits.of_evaluation(len(samples)))
    }
    try:
        first = first_renderings(github, config, samples, memo)
    except Exception as error:
        raise unexpected(error) from None
    found = rendered_at_all(first, len(samples))
    key = engine_named(config.engine)
    run = PairedRun(
        config.repository,
        key,
        task_run(config, "triage").model,
        day,
        arms,
        PAIRED_SEED,
        False,
        tuple(sorted(skip)),
        {
            "requests": found.requests,
            "failed": found.failed,
            "points": found.points,
            "lowest": found.lowest,
            "seconds": round(found.seconds, 3),
        },
        (),
    )
    data = report.with_suffix(".json")
    write_paired(data, run)
    done: list[PairedSample] = []
    for index, sample in enumerate(samples):
        place = f"{index + 1} of {len(samples)}, #{sample.number}"
        then = PairedThen(github, sample, memo)
        try:
            done.append(
                paired_sample(then, config, arm_order(arms, index), answer, place)
            )
        # Any other error ends the run, by its type alone: its message or a
        # traceback could hold the text of an issue or of the engine.
        except Exception as error:
            raise AssistantError(
                f"The paired run stopped at {place} on an unexpected "
                f"{type(error).__name__}; {data} keeps the "
                f"{plural(index, 'sample')} before it."
            ) from None
        run = replace(run, samples=tuple(done))
        write_paired(data, run)
    run = replace(run, complete=True)
    write_paired(data, run)
    report.write_text(render_paired_report([run]), encoding="utf-8")
    replays = [replay for sample in done for replay in sample.arms.values()]
    failed = sum(bool(replay.failed) for replay in replays)
    engine = ENGINES[key]
    lines = [
        f"Replayed {plural(len(done), 'sample')} of the {len(done) + left_out.total()} "
        f"closed issues read on {arms}, with {engine.name}, {run.model}; {failed} of "
        f"the {len(replays)} replays failed.",
        f"The file of the run is in {data}, and its report in {report}.",
    ]
    return lines, paired_tables([run])
