"""Paired replays (#545): the file of a paired run of `evaluate`, the statistics
that compare its arms, and the report that `paired-report` writes from such files.

A paired run replays each sample in two or three ways, its arms: A with today's
reading `cleaned`, A' with A again, which shows how often the engine changes its
answer by itself, and D with the reading `rendered`. Its file holds numbers,
booleans and issue numbers, and of words only the repository, the engine, the
model, the day and names of this module: no text of an issue, of a context or of
the engine, and no name of a label, so that a file that comes from a job with an
AI can be read without trusting it.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from statistics import NormalDist, fmean, stdev
from typing import Any

from .constants import REPOSITORY_NAME
from .converter import TAKEN_OUT
from .engines import DEFAULT_ENGINE, ENGINES, is_model_name
from .errors import AssistantError
from .evaluation import SCORED_GROUPS
from .learning import plural
from .renderings import REASONS

# The version of the file of a paired run, which a reader must know.
PAIRED_FORMAT = 1
# The largest file of a paired run that `paired-report` reads: a run of 100
# samples takes about 200 kB.
PAIRED_BYTES = 2_000_000
# How deep the objects and lists of a file of a paired run may nest; a full run
# nests 7 deep. The json of Python reads deeper text as far as its stack allows,
# which differs between versions and machines: since 3.14 it counts the stack, not
# the limit of recursion, and reads 100,000 lists on a large stack. So the reader
# bounds the depth itself, before json reads the text, alike on every Python.
PAIRED_DEPTH = 32
# What nests in a text of JSON, and what hides a bracket: an escape, a quote that
# opens or closes a string, and the brackets of objects and lists.
JSON_TOKEN = re.compile(r'\\.|["\[\]{}]', re.DOTALL)

# The arms of a paired run, by the value of --paired that names them.
ARM_A = "A"
ARM_AGAIN = "A'"
ARM_D = "D"
PAIRED_ARMS = {"AAD": (ARM_A, ARM_AGAIN, ARM_D), "AD": (ARM_A, ARM_D)}
# How the report writes each arm.
ARM_TITLES = {ARM_A: "A", ARM_AGAIN: "A′", ARM_D: "D"}
# The pairs of arms that the report compares: the second arm against the first.
ARM_PAIRS = ((ARM_A, ARM_D), (ARM_A, ARM_AGAIN))

# The groups of SCORED_GROUPS whose single choice is right or wrong, and those
# whose choices are counted.
YES_NO_GROUPS = ("type", "priority")
COUNT_GROUPS = ("area", "topic")

# Why an arm failed, by the key that its file holds: the subtypes of OUTCOMES at a
# limit of the task, and the step that raised.
PAIRED_FAILURES = {
    "error_max_turns": "stopped at max_turns",
    "error_max_budget_usd": "stopped at max_budget_usd",
    "timeout": "gave no answer in time",
    "start": "didn't start",
    "engine": "failed otherwise",
    "parse": "gave an answer that doesn't parse",
    "context": "had a context that failed",
    "github": "met an error of GitHub",
    # D left out the sample's own text, so the AI didn't answer it (#585).
    "left_out": "left out its own text",
}
# Why a text was left out in D, by the key that a file holds, with the reason of
# the reading rendered.
FALLBACK_REASONS = dict(
    zip(
        ("estimate", "arrival", "request", "null", "changed", "time", "limit"),
        REASONS,
        strict=True,
    )
)
# The sums of the notices of `notice_removed` that each arm counts, by the names of
# REMOVED, and the attachments that the rendering shows and that Evaluate didn't
# download, which are counted apart: in Evaluate, that is every attachment.
NOTICE_TITLES = {
    "definitions": "Definitions and footnotes without a reference",
    "structures": "Parts that GitHub doesn't show as they are written",
    "titles": "Titles of links and images",
    "removed": "Invisible characters",
    "collapsed": "Collapsed comments",
    "undownloaded": "Attachments shown and not downloaded",
}
# What the converter took out of the renderings of an arm's contexts, by the kinds
# of TAKEN_OUT.
TAKEN_TITLES = {
    "unknown": "Unknown to the converter",
    "hidden": "Hidden by the page",
    "drawings": "Drawings, as their note",
    "math": "Math, as its note",
    "references": "References that the source doesn't hold",
    "targets": "Link targets that the source doesn't hold",
    "depth": "Content below the deepest elements",
    "cut": "Cut at a limit of length or width",
}
# The calls of GitHub that the replays of an arm made.
CALL_TITLES = {
    "searches": "Searches",
    "reads": "Other reads",
    "requests": "Requests of renderings",
    "failed": "Failed requests of renderings",
    "points": "Counted points of renderings",
    "seconds": "Seconds of renderings",
}
# The requests of renderings of a run before its first replay.
UP_FRONT_TITLES = {
    "requests": "requests",
    "failed": "failed",
    "points": "counted points",
    "lowest": "lowest remaining",
    "seconds": "seconds",
}

# The quantiles of the bounds: one-sided at 95 %, the power of 80 % of the sizes,
# and the two-sided interval of 95 % of the share of differing issues.
Z_ONE_SIDED = NormalDist().inv_cdf(0.95)
Z_POWER = NormalDist().inv_cdf(0.80)
Z_INTERVAL = NormalDist().inv_cdf(0.975)
# A count measure gets a bound only once this many graded issues differ: with every
# difference at 0, the bound would be exactly 0 from a handful of issues.
FEWEST_DIFFERING = 10
# Below this many graded issues, the bound of a measure that is right or wrong
# passes a worse D more often than its 5 % (#545's simulation).
FEWEST_GRADED = 149
# The margins, in points, for which the report sizes step 2.
MARGINS = (0.05, 0.10)

# The largest whole number that a file may hold, which every reader of JSON keeps
# exact; a count of a run stays far below it.
MOST_WHOLE = 2**53 - 1

ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


@dataclass(frozen=True)
class ArmReplay:
    """One arm of the replay of a sample: what it chose, in counts, or the kind of
    its failure, and what it read and cost."""

    # A key of PAIRED_FAILURES, or empty for an arm that answered.
    failed: str
    # The right and the wrong choices of each group of SCORED_GROUPS.
    choices: dict[str, tuple[int, int]]
    duplicates: tuple[int, ...]
    sure: int | None
    asks: bool
    cost: float | None
    seconds: float
    turns: int | None
    # The texts of its context read from their rendering, and those left out, by
    # the keys of FALLBACK_REASONS.
    rendered: int
    fallbacks: dict[str, int]
    # The sums of NOTICE_TITLES, and the calls of CALL_TITLES.
    notices: dict[str, int]
    calls: dict[str, float]
    # What the converter took out of the texts of its context, by the kinds of
    # TAKEN_OUT; their names are in the notices of its log, so that the file holds
    # no name that its reader can't check. None for an arm of a file of before #585,
    # which counted nothing: that is not a count of 0.
    taken: dict[str, int] | None = field(
        default_factory=lambda: dict.fromkeys(TAKEN_OUT, 0)
    )

    def right(self, group: str) -> bool:
        """Whether its one choice of a group is among those of people."""
        return self.choices[group][0] > 0


@dataclass(frozen=True)
class PairedSample:
    """A sample of a paired run: what people decided, in counts, whether D changed
    its text, and each arm's replay, in the order in which they ran."""

    number: int
    # The labels of each group that people chose, counted.
    people: dict[str, int]
    original: int | None
    # Whether a maintainer asked; None for a maintainer's own issue.
    asked: bool | None
    # Whether its issue.md, and whether any file of its context, differs in D.
    own_text: bool
    context: bool
    # A key of FALLBACK_REASONS when its own text was left out in D, which then
    # didn't answer it, else empty.
    fallback: str
    order: tuple[str, ...]
    arms: dict[str, ArmReplay]

    @property
    def maintainer(self) -> bool:
        """Whether a maintainer opened it, which the assistant never analyzes."""
        return self.asked is None


@dataclass(frozen=True)
class PairedRun:
    """The file of a paired run of `evaluate`."""

    repository: str
    engine: str
    model: str
    day: date
    arms: str
    seed: int
    complete: bool
    skipped: tuple[int, ...]
    # The requests of renderings before the first replay, by UP_FRONT_TITLES;
    # `lowest` is None when no request answered.
    up_front: dict[str, float | None]
    samples: tuple[PairedSample, ...]

    def as_json(self) -> str:
        """The run as its file holds it."""
        return (
            json.dumps(
                {
                    "format": PAIRED_FORMAT,
                    "repository": self.repository,
                    "engine": self.engine,
                    "model": self.model,
                    "day": self.day.isoformat(),
                    "arms": self.arms,
                    "seed": self.seed,
                    "complete": self.complete,
                    "skipped": list(self.skipped),
                    "renderings": self.up_front,
                    "samples": [sample_json(sample) for sample in self.samples],
                },
                indent=1,
            )
            + "\n"
        )


def arm_json(arm: ArmReplay) -> dict[str, Any]:
    """An arm as the file of its run holds it."""
    return {
        "failed": arm.failed or None,
        "choices": {group: list(counts) for group, counts in arm.choices.items()},
        "duplicates": list(arm.duplicates),
        "sure": arm.sure,
        "asks": arm.asks,
        "cost": arm.cost,
        "seconds": arm.seconds,
        "turns": arm.turns,
        "rendered": arm.rendered,
        "fallbacks": arm.fallbacks,
        "notices": arm.notices,
        "calls": arm.calls,
    } | ({} if arm.taken is None else {"taken": arm.taken})


def sample_json(sample: PairedSample) -> dict[str, Any]:
    """A sample as the file of its run holds it."""
    return {
        "number": sample.number,
        "people": sample.people,
        "original": sample.original,
        "asked": sample.asked,
        "own_text": sample.own_text,
        "context": sample.context,
        "fallback": sample.fallback or None,
        "order": list(sample.order),
        "arms": {arm: arm_json(sample.arms[arm]) for arm in sample.order},
    }


# Reading a file: each value must be of its kind, and an error names where it
# stands, never what it holds, which may be text.


def not_paired(where: str, problem: str) -> AssistantError:
    return AssistantError(f"That is no file of a paired run: {where} {problem}.")


def whole(value: object, where: str) -> int:
    if type(value) is not int or value < 0:
        raise not_paired(where, "is no whole number of 0 or more")
    if value > MOST_WHOLE:
        raise not_paired(where, f"is larger than {MOST_WHOLE}")
    return value


def amount(value: object, where: str) -> float:
    if isinstance(value, int | float) and not isinstance(value, bool):
        try:
            number = float(value)
        except OverflowError:  # a whole number beyond the largest float
            raise not_paired(where, "is no number of 0 or more") from None
        if 0 <= number < math.inf:
            return number
    raise not_paired(where, "is no number of 0 or more")


def flag(value: object, where: str) -> bool:
    if type(value) is not bool:
        raise not_paired(where, "is no boolean")
    return value


def one_of(value: object, where: str, choices: Iterable[str]) -> str:
    if type(value) is not str or value not in set(choices):
        raise not_paired(where, "is none of the values that it may take")
    return value


def maybe[T](read: Callable[[object, str], T], value: object, where: str) -> T | None:
    return None if value is None else read(value, where)


def numbers(value: object, where: str) -> tuple[int, ...]:
    if type(value) is not list:
        raise not_paired(where, "is no list")
    return tuple(whole(item, f"{where}[{index}]") for index, item in enumerate(value))


def exact_object(value: object, where: str, keys: Iterable[str]) -> dict[str, Any]:
    """An object with exactly the keys given."""
    keys = list(keys)
    if type(value) is not dict or sorted(value) != sorted(keys):
        raise not_paired(where, f"is no object of the keys {', '.join(keys)}")
    return value


def counts(value: object, where: str, keys: Iterable[str]) -> dict[str, int]:
    found = exact_object(value, where, keys)
    return {key: whole(found[key], f"{where}.{key}") for key in found}


def arm_of(value: object, where: str) -> ArmReplay:
    keys = list(arm_json(EMPTY_ARM))
    if type(value) is dict and "taken" not in value:
        keys.remove("taken")  # an arm of a file of before #585
    found = exact_object(value, where, keys)
    choices = exact_object(found["choices"], f"{where}.choices", SCORED_GROUPS)
    pairs: dict[str, tuple[int, int]] = {}
    for group, pair in choices.items():
        right_wrong = numbers(pair, f"{where}.choices.{group}")
        if len(right_wrong) != 2:
            raise not_paired(
                f"{where}.choices.{group}", "is no pair of right and wrong"
            )
        pairs[group] = (right_wrong[0], right_wrong[1])
    calls = exact_object(found["calls"], f"{where}.calls", CALL_TITLES)
    return ArmReplay(
        maybe(lambda v, w: one_of(v, w, PAIRED_FAILURES), found["failed"], where) or "",
        pairs,
        numbers(found["duplicates"], f"{where}.duplicates"),
        maybe(whole, found["sure"], f"{where}.sure"),
        flag(found["asks"], f"{where}.asks"),
        maybe(amount, found["cost"], f"{where}.cost"),
        amount(found["seconds"], f"{where}.seconds"),
        maybe(whole, found["turns"], f"{where}.turns"),
        whole(found["rendered"], f"{where}.rendered"),
        counts(found["fallbacks"], f"{where}.fallbacks", FALLBACK_REASONS),
        counts(found["notices"], f"{where}.notices", NOTICE_TITLES),
        {
            key: amount(calls[key], f"{where}.calls.{key}")
            if key == "seconds"
            else whole(calls[key], f"{where}.calls.{key}")
            for key in calls
        },
        counts(found["taken"], f"{where}.taken", TAKEN_OUT)
        if "taken" in found
        else None,
    )


def sample_of_file(value: object, where: str, arms: tuple[str, ...]) -> PairedSample:
    found = exact_object(value, where, sample_json(EMPTY_SAMPLE))
    order = found["order"]
    if (
        type(order) is not list
        or any(type(arm) is not str for arm in order)
        or sorted(order) != sorted(arms)
    ):
        raise not_paired(f"{where}.order", "is no order of the arms of the run")
    replays = exact_object(found["arms"], f"{where}.arms", arms)
    return PairedSample(
        whole(found["number"], f"{where}.number"),
        counts(found["people"], f"{where}.people", SCORED_GROUPS),
        maybe(whole, found["original"], f"{where}.original"),
        maybe(flag, found["asked"], f"{where}.asked"),
        flag(found["own_text"], f"{where}.own_text"),
        flag(found["context"], f"{where}.context"),
        maybe(lambda v, w: one_of(v, w, FALLBACK_REASONS), found["fallback"], where)
        or "",
        tuple(order),
        {arm: arm_of(replays[arm], f"{where}.arms.{arm}") for arm in order},
    )


def paired_run_of(data: object) -> PairedRun:
    """The run of the parsed file of a paired run, or an error when any value isn't
    of its kind."""
    found = exact_object(data, "the file", paired_keys())
    if found["format"] != PAIRED_FORMAT or type(found["format"]) is not int:
        raise not_paired("format", f"is not {PAIRED_FORMAT}")
    repository = found["repository"]
    if type(repository) is not str or not REPOSITORY_NAME.fullmatch(repository):
        raise not_paired("repository", "names no repository as owner/name")
    model = found["model"]
    if not is_model_name(model):
        raise not_paired("model", "names no model")
    day = found["day"]
    if type(day) is not str or not ISO_DAY.fullmatch(day):
        raise not_paired("day", "is no day")
    try:
        when = date.fromisoformat(day)
    except ValueError:
        raise not_paired("day", "is no day") from None
    arms = one_of(found["arms"], "arms", PAIRED_ARMS)
    up_front = exact_object(found["renderings"], "renderings", UP_FRONT_TITLES)
    samples = found["samples"]
    if type(samples) is not list:
        raise not_paired("samples", "is no list")
    return PairedRun(
        repository,
        one_of(found["engine"], "engine", ENGINES),
        model,
        when,
        arms,
        whole(found["seed"], "seed"),
        flag(found["complete"], "complete"),
        numbers(found["skipped"], "skipped"),
        {
            key: maybe(amount, value, f"renderings.{key}")
            if key == "lowest"
            else amount(value, f"renderings.{key}")
            for key, value in up_front.items()
        },
        tuple(
            sample_of_file(sample, f"samples[{index}]", PAIRED_ARMS[arms])
            for index, sample in enumerate(samples)
        ),
    )


def paired_keys() -> list[str]:
    return list(json.loads(EMPTY_RUN.as_json()))


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """An object of JSON whose keys are all different, as `json.loads` gives it."""
    found = dict(pairs)
    if len(found) != len(pairs):
        raise not_paired("an object", "has a key twice")
    return found


def nests_deeper(text: str, limit: int) -> bool:
    """Whether the objects and lists of a text of JSON nest deeper than `limit`,
    in one pass: a bracket in a string nests nothing. A backslash outside a string
    hides the character after it, but json stops at that backslash anyway."""
    depth = 0
    inside = False
    for token in JSON_TOKEN.finditer(text):
        if token[0] == '"':
            inside = not inside
        elif inside or token[0][0] == "\\":
            continue
        elif token[0] in "[{":
            depth += 1
            if depth > limit:
                return True
        else:
            depth -= 1
    return False


def no_constant(name: str) -> None:
    raise not_paired("a number", "is no finite number")


def read_paired(path: Path) -> PairedRun:
    """The run of a file of a paired run, which comes from a job with an AI: one that
    is larger than PAIRED_BYTES or holds any other kind of value is refused."""
    try:
        with path.open("rb") as file:
            data = file.read(PAIRED_BYTES + 1)
    except OSError as error:
        raise AssistantError(f"paired-report can't read a file: {error}") from None
    if len(data) > PAIRED_BYTES:
        raise AssistantError(
            f"{path} is larger than the {PAIRED_BYTES:,} bytes of a file of a "
            "paired run."
        )
    try:
        text = data.decode("utf-8")
        if nests_deeper(text, PAIRED_DEPTH):
            raise ValueError("nested deeper than a paired run")
        parsed = json.loads(
            text, object_pairs_hook=unique_pairs, parse_constant=no_constant
        )
        return paired_run_of(parsed)
    except AssistantError as error:
        raise AssistantError(f"{path}: {error}") from None
    except ValueError:
        raise AssistantError(f"{path} is no file of JSON.") from None


EMPTY_ARM = ArmReplay(
    "",
    dict.fromkeys(SCORED_GROUPS, (0, 0)),
    (),
    None,
    False,
    None,
    0.0,
    None,
    0,
    dict.fromkeys(FALLBACK_REASONS, 0),
    dict.fromkeys(NOTICE_TITLES, 0),
    dict.fromkeys(CALL_TITLES, 0),
)
EMPTY_SAMPLE = PairedSample(
    0, dict.fromkeys(SCORED_GROUPS, 0), None, None, False, False, "", (), {}
)
EMPTY_RUN = PairedRun(
    "owner/name",
    DEFAULT_ENGINE,
    "model",
    date(2000, 1, 1),
    "AD",
    0,
    False,
    (),
    dict.fromkeys(UP_FRONT_TITLES, 0),
    (),
)


# The statistics, with statistics.NormalDist and math alone (decision 0003).


def paired_bound(better: int, worse: int, graded: int) -> float:
    """The one-sided 95 % lower bound of the difference of a measure that is right
    or wrong on each issue: a Wald bound with a half added to each cell of the 2 × 2
    table of the pairs (Agresti and Min), so n + 2 pairs."""
    total = graded + 2
    gained, lost = (better + 0.5) / total, (worse + 0.5) / total
    difference = gained - lost
    return difference - Z_ONE_SIDED * math.sqrt((gained + lost - difference**2) / total)


def mean_and_bound(differences: list[int], upper: bool = False) -> tuple[float, float]:
    """The mean of differences of counts, at least two, with its one-sided 95 %
    lower bound, or its upper bound, from the normal distribution with the
    variance of n − 1."""
    mean = fmean(differences)
    half = Z_ONE_SIDED * stdev(differences) / math.sqrt(len(differences))
    return mean, mean + half if upper else mean - half


def wilson_interval(part: int, whole_: int) -> tuple[float, float]:
    """The 95 % Wilson interval of the share part / whole_, of at least one."""
    share = part / whole_
    square = Z_INTERVAL**2
    centre = (share + square / (2 * whole_)) / (1 + square / whole_)
    half = (
        Z_INTERVAL
        * math.sqrt(share * (1 - share) / whole_ + square / (4 * whole_**2))
        / (1 + square / whole_)
    )
    return centre - half, centre + half


def graded_needed(psi: float, margin: float) -> int:
    """The graded issues that find a D worse by the margin with a power of 80 % at
    a one-sided 95 %, where a share psi of the issues differs."""
    return math.ceil(round((Z_ONE_SIDED + Z_POWER) ** 2 * psi / margin**2, 9))


@dataclass(frozen=True)
class PairComparison:
    """One row of the table of a measure: the second arm against the first, over
    the graded issues where both answered."""

    graded: int
    better: int
    worse: int
    differing: int
    # The difference of the share right, or the mean difference of right choices,
    # and its lower bound; for a count measure also the mean difference of wrong
    # choices and its upper bound. A bound is None below FEWEST_DIFFERING.
    difference: float
    bound: float | None
    wrong: float = 0.0
    wrong_bound: float | None = None


def compared(pairs: list[tuple[ArmReplay, ArmReplay]], group: str) -> PairComparison:
    """The comparison of a measure over the pairs of the arms of graded issues."""
    graded = len(pairs)
    if group in YES_NO_GROUPS:
        better = sum(
            second.right(group) > first.right(group) for first, second in pairs
        )
        worse = sum(second.right(group) < first.right(group) for first, second in pairs)
        return PairComparison(
            graded,
            better,
            worse,
            better + worse,
            (better - worse) / graded if graded else 0.0,
            paired_bound(better, worse, graded),
        )
    right = [
        second.choices[group][0] - first.choices[group][0] for first, second in pairs
    ]
    wrong = [
        second.choices[group][1] - first.choices[group][1] for first, second in pairs
    ]
    net = [gained - lost for gained, lost in zip(right, wrong, strict=True)]
    differing = sum(
        bool(gained or lost) for gained, lost in zip(right, wrong, strict=True)
    )
    shown = differing >= FEWEST_DIFFERING
    return PairComparison(
        graded,
        sum(change > 0 for change in net),
        sum(change < 0 for change in net),
        differing,
        fmean(right) if graded else 0.0,
        mean_and_bound(right)[1] if shown else None,
        fmean(wrong) if graded else 0.0,
        mean_and_bound(wrong, upper=True)[1] if shown else None,
    )


# The report.

Pooled = tuple[PairedRun, PairedSample]


def pooled(runs: list[PairedRun]) -> list[Pooled]:
    """The samples of every run, each with its run; an issue that appears twice for
    one repository, or runs of different engines or models, are refused."""
    if len({(run.engine, run.model) for run in runs}) > 1:
        raise AssistantError(
            "A paired report pools runs of one engine and model, and these files "
            "come from several."
        )
    seen: set[tuple[str, int]] = set()
    found: list[Pooled] = []
    for run in runs:
        for sample in run.samples:
            key = (run.repository, sample.number)
            if key in seen:
                raise AssistantError(
                    f"#{sample.number} of {run.repository} appears twice in the files "
                    "of the paired runs."
                )
            seen.add(key)
            found.append((run, sample))
    return found


def answered_pairs(
    samples: list[Pooled], first: str, second: str, group: str | None = None
) -> list[tuple[ArmReplay, ArmReplay]]:
    """The arms of each sample where both arms answered, and where people chose a
    label of the group, if one is given."""
    return [
        (sample.arms[first], sample.arms[second])
        for _, sample in samples
        if first in sample.arms
        and second in sample.arms
        and not sample.arms[first].failed
        and not sample.arms[second].failed
        and (group is None or sample.people[group] > 0)
    ]


def signed(value: float, digits: int) -> str:
    """A number with its sign, and a minus sign for a negative one."""
    text = f"{value:+.{digits}f}"
    if float(text) == 0:
        return f"{0:.{digits}f}"
    return text.replace("-", "−")


def points(value: float) -> str:
    return signed(value * 100, 1)


def share_with_interval(part: int, whole_: int) -> str:
    if not whole_:
        return "–"
    low, high = wilson_interval(part, whole_)
    return f"{part / whole_ * 100:.1f} % ({low * 100:.1f} to {high * 100:.1f})"


def few(graded: int) -> str:
    """The mark of a number of graded issues below FEWEST_GRADED."""
    return f"{graded}*" if graded < FEWEST_GRADED else str(graded)


def measure_rows(samples: list[Pooled], group: str, arms: list[str]) -> list[str]:
    """The table of a measure: a row for each pair of arms of ARM_PAIRS."""
    count = group in COUNT_GROUPS
    lines = [
        f"### {SCORED_GROUPS[group]}",
        "",
        "| Pair | Graded | Better | Worse | Differ (95 %) | "
        + (
            "Right per issue (lower bound) | Wrong per issue (upper bound) |"
            if count
            else "Difference | Lower bound |"
        ),
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for first, second in ARM_PAIRS:
        if second not in arms:
            continue
        found = compared(answered_pairs(samples, first, second, group), group)
        title = f"{ARM_TITLES[second]} against {ARM_TITLES[first]}"
        head = (
            f"| {title} | {few(found.graded)} | {found.better} | {found.worse} | "
            f"{share_with_interval(found.differing, found.graded)} |"
        )
        if not count:
            lines.append(
                f"{head} {points(found.difference)} | {points(found.bound or 0)} |"
            )
            continue
        lines.append(
            f"{head} {signed(found.difference, 2)} ({bounded(found.bound, found)}) | "
            f"{signed(found.wrong, 2)} ({bounded(found.wrong_bound, found)}) |"
        )
    return lines


def bounded(bound: float | None, found: PairComparison) -> str:
    if bound is None:
        return f"–, {found.differing} differ"
    return signed(bound, 2)


def agreement_lines(samples: list[Pooled], arms: list[str]) -> list[str]:
    """How often the pairs of arms name other duplicates or ask otherwise, and how
    they grade where something can be graded."""
    lines: list[str] = []
    for first, second in ARM_PAIRS:
        if second not in arms:
            continue
        title = f"{ARM_TITLES[second]} against {ARM_TITLES[first]}"
        both = [
            (sample, sample.arms[first], sample.arms[second])
            for _, sample in samples
            if second in sample.arms
            and not sample.arms[first].failed
            and not sample.arms[second].failed
        ]
        named = sum(
            (one.duplicates, one.sure) != (other.duplicates, other.sure)
            for _, one, other in both
        )
        asked = sum(one.asks != other.asks for _, one, other in both)
        lines.append(
            f"- **{title}:** the duplicates differ on {named} and the question on "
            f"{asked} of {plural(len(both), 'sample')}. "
            + graded_agreement(
                [
                    (
                        sample.original in one.duplicates,
                        sample.original in other.duplicates,
                    )
                    for sample, one, other in both
                    if sample.original is not None
                ],
                "duplicates",
            )
            + " "
            + graded_agreement(
                [
                    (one.asks == sample.asked, other.asks == sample.asked)
                    for sample, one, other in both
                    if sample.asked is not None
                ],
                "questions",
            )
        )
    return lines


def graded_agreement(grades: list[tuple[bool, bool]], what: str) -> str:
    if not grades:
        return f"Nothing to grade on the {what}."
    better = sum(second > first for first, second in grades)
    worse = sum(second < first for first, second in grades)
    return f"Of {len(grades)} graded on the {what}, {better} better and {worse} worse."


def step_two_lines(samples: list[Pooled]) -> list[str]:
    """What step 2 needs for each margin, from the share of issues where D and A
    differ on Type and from the upper end of its interval."""
    found = compared(answered_pairs(samples, ARM_A, ARM_D, "type"), "type")
    answered = len(answered_pairs(samples, ARM_A, ARM_D))
    if not found.graded:
        return ["No issue is graded on Type in D against A, so nothing to size."]
    costs = [
        arm.cost
        for _, sample in samples
        for arm in sample.arms.values()
        if arm.cost is not None
    ]
    each = fmean(costs) if costs else None
    psi = found.differing / found.graded
    lines = [
        "| From | Margin | Graded | Issues | Replays on AD | Replays on AAD | Dollars |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for title, share in (
        (f"ψ {psi * 100:.1f} %", psi),
        (
            f"its upper end {wilson_interval(found.differing, found.graded)[1] * 100:.1f} %",
            wilson_interval(found.differing, found.graded)[1],
        ),
    ):
        for margin in MARGINS:
            graded = graded_needed(share, margin)
            issues = math.ceil(graded * answered / found.graded)
            dollars = (
                f"${issues * 2 * each:,.0f} to ${issues * 3 * each:,.0f}"
                if each is not None
                else "–"
            )
            lines.append(
                f"| {title} | {margin * 100:.0f} points | {few(graded)} | {issues} | "
                f"{issues * 2} | {issues * 3} | {dollars} |"
            )
    return lines


def mean_or_dash(values: Sequence[float], digits: int) -> str:
    return f"{fmean(values):.{digits}f}" if values else "–"


def cost_lines(samples: list[Pooled], arms: list[str]) -> list[str]:
    """The replays, failures, dollars, turns and seconds of each arm."""
    lines = [
        "| Arm | Replays | Failed | Dollars | Mean turns | Mean seconds | "
        "Dollars per replay when first |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for arm in arms:
        replays = [sample.arms[arm] for _, sample in samples if arm in sample.arms]
        failures = [replay.failed for replay in replays if replay.failed]
        kinds = ", ".join(
            f"{failures.count(kind)} {text}"
            for kind, text in PAIRED_FAILURES.items()
            if kind in failures
        )
        costs = [replay.cost for replay in replays if replay.cost is not None]
        first = [
            cost
            for _, sample in samples
            if sample.order[:1] == (arm,)
            for cost in (sample.arms[arm].cost,)
            if cost is not None
        ]
        turns = [replay.turns for replay in replays if replay.turns is not None]
        failed = f"{len(failures)} ({kinds})" if kinds else "0"
        lines.append(
            f"| {ARM_TITLES[arm]} | {len(replays)} | {failed} | "
            f"{dollars(costs, sum)} | {mean_or_dash(turns, 1)} | "
            f"{mean_or_dash([replay.seconds for replay in replays], 1)} | "
            f"{dollars(first, fmean, 3)} |"
        )
    return lines


def dollars(
    costs: list[float], total: Callable[[list[float]], float], digits: int = 2
) -> str:
    """The sum or the mean of costs in dollars, or a dash without any."""
    return f"${total(costs):.{digits}f}" if costs else "–"


def arm_sums(
    samples: list[Pooled], arms: list[str], read: Callable[[ArmReplay], dict[str, Any]]
) -> dict[str, dict[str, float]]:
    return {
        arm: {
            key: sum(
                read(sample.arms[arm])[key]
                for _, sample in samples
                if arm in sample.arms
            )
            for key in read(EMPTY_ARM)
        }
        for arm in arms
    }


def taken_lines(samples: list[Pooled], arms: list[str]) -> list[str]:
    """The table of what the converter took out, summed over the replays that
    counted it; a dash for an arm of which no replay counted, and a line that says
    how many replays of a file of before #585 counted nothing."""
    replays = [
        (arm, sample.arms[arm].taken)
        for _, sample in samples
        for arm in arms
        if arm in sample.arms
    ]
    sums: dict[str, dict[str, float | None]] = {
        arm: {
            kind: sum(
                taken[kind]
                for one, taken in replays
                if one == arm and taken is not None
            )
            if any(one == arm and taken is not None for one, taken in replays)
            else None
            for kind in TAKEN_OUT
        }
        for arm in arms
    }
    uncounted = sum(taken is None for _, taken in replays)
    return [
        *sums_table(
            "Taken out by the converter",
            {kind: TAKEN_TITLES[kind] for kind in TAKEN_OUT},
            sums,
            arms,
        ),
        *(
            [
                "",
                f"- **Not counted by the converter:** {uncounted} of {len(replays)} "
                "replays, from files of before #585.",
            ]
            if uncounted
            else []
        ),
    ]


def sums_table(
    head: str,
    titles: dict[str, str],
    sums: Mapping[str, Mapping[str, float | None]],
    arms: list[str],
) -> list[str]:
    return [
        f"| {head} | " + " | ".join(ARM_TITLES[arm] for arm in arms) + " |",
        "| --- |" + " ---: |" * len(arms),
        *(
            f"| {title} | " + " | ".join(figure(sums[arm][key]) for arm in arms) + " |"
            for key, title in titles.items()
        ),
    ]


def resting_lines(
    runs: list[PairedRun], samples: list[Pooled], arms: list[str]
) -> list[str]:
    """What the report rests on: the runs, the samples and what each arm read."""
    reasons = [sample.fallback for _, sample in samples if sample.fallback]
    lines = [
        "| Repository | Day | Arms | Seed | Samples | Complete | Skipped |",
        "| --- | --- | --- | ---: | ---: | --- | --- |",
        *(
            f"| {run.repository} | {run.day.isoformat()} | {run.arms} | {run.seed} | "
            f"{len(run.samples)} | {'yes' if run.complete else 'no'} | "
            f"{', '.join(f'#{number}' for number in run.skipped) or 'none'} |"
            for run in runs
        ),
        "",
        f"- **Opened by a maintainer:** {sum(s.maintainer for _, s in samples)} of "
        f"{len(samples)} samples. The assistant never analyzes such an issue in "
        "production, so a result speaks for the maintainers' own texts.",
        f"- **Their own text changed in D:** {sum(s.own_text for _, s in samples)}; "
        "only their context changed: "
        f"{sum(s.context and not s.own_text for _, s in samples)}.",
        f"- **Their own text was left out in D:** {len(reasons)}"
        + "".join(
            f"; {reasons.count(key)} as {reason}"
            for key, reason in FALLBACK_REASONS.items()
            if key in reasons
        )
        + ". D didn't answer them, so no pair with D grades them.",
        *(
            f"- **Renderings before the first replay on {run.repository}:** "
            + ", ".join(
                f"{figure(run.up_front[key])} {title}"
                for key, title in UP_FRONT_TITLES.items()
            )
            + "."
            for run in runs
        ),
        "",
        "### What each arm read",
        "",
        *sums_table(
            "Texts of the contexts",
            {"rendered": "From their rendering"}
            | {
                key: f"Left out, as {reason}"
                for key, reason in FALLBACK_REASONS.items()
            },
            arm_sums(
                samples, arms, lambda arm: {"rendered": arm.rendered} | arm.fallbacks
            ),
            arms,
        ),
        "",
        *sums_table(
            "Removed from the texts",
            NOTICE_TITLES,
            arm_sums(samples, arms, lambda arm: arm.notices),
            arms,
        ),
        "",
        *taken_lines(samples, arms),
        "",
        *sums_table(
            "Calls of GitHub of the replays",
            CALL_TITLES,
            arm_sums(samples, arms, lambda arm: arm.calls),
            arms,
        ),
    ]
    return lines


def figure(value: float | None) -> str:
    """A number as short as it is exact, a sum of seconds to the thousandth, or a dash
    for none."""
    if value is None:
        return "–"
    return str(value) if isinstance(value, int) else f"{round(value, 3):.15g}"


def own_text(sample: PairedSample) -> str:
    """What D did with the sample's own text and with the rest of its context."""
    if sample.fallback:
        return f"left out: {FALLBACK_REASONS[sample.fallback]}"
    if sample.own_text:
        return "changed"
    return "context only" if sample.context else "same"


def arm_cell(sample: PairedSample, arm: str) -> str:
    """An arm's counts on one issue: right and wrong per measure, its duplicates and
    its question."""
    if arm not in sample.arms:
        return ""
    replay = sample.arms[arm]
    if replay.failed:
        return f"failed: {PAIRED_FAILURES[replay.failed]}"
    parts = [
        f"{SCORED_GROUPS[group]} {replay.choices[group][0]}/{replay.choices[group][1]}"
        for group in SCORED_GROUPS
        if sample.people[group]
    ]
    if replay.duplicates:
        parts.append("duplicates " + ", ".join(f"#{n}" for n in replay.duplicates))
    if replay.sure is not None:
        parts.append(f"sure #{replay.sure}")
    if replay.asks:
        parts.append("asks")
    return " · ".join(parts)


def issue_lines(samples: list[Pooled], arms: list[str]) -> list[str]:
    lines = [
        "| Issue | Own text | " + " | ".join(ARM_TITLES[arm] for arm in arms) + " |",
        "| --- | --- |" + " --- |" * len(arms),
    ]
    for run, sample in samples:
        number = sample.number
        link = f"[{run.repository}#{number}](https://github.com/{run.repository}/issues/{number})"
        lines.append(
            f"| {link} | {own_text(sample)} | "
            + " | ".join(arm_cell(sample, arm) for arm in arms)
            + " |"
        )
    return lines


def skip_lines(runs: list[PairedRun]) -> list[str]:
    """For each repository, the issues of the files and those that they skipped, on
    one line, ready for --skip."""
    repositories = sorted({run.repository for run in runs})
    lines = []
    for repository in repositories:
        found = sorted(
            {
                number
                for run in runs
                if run.repository == repository
                for number in (*run.skipped, *(s.number for s in run.samples))
            }
        )
        lines.append(f"- {repository}: `--skip {','.join(map(str, found))}`")
    return lines


def arms_of(runs: list[PairedRun]) -> list[str]:
    """The arms that any of the runs has, in the order of AAD."""
    return [
        arm
        for arm in PAIRED_ARMS["AAD"]
        if any(arm in PAIRED_ARMS[run.arms] for run in runs)
    ]


def measure_tables(samples: list[Pooled], arms: list[str]) -> list[str]:
    """The table of each measure, each followed by an empty line: Type always, the
    others where people chose a label of theirs."""
    lines: list[str] = []
    for group in SCORED_GROUPS:
        if group == "type" or any(sample.people[group] for _, sample in samples):
            lines += [*measure_rows(samples, group, arms), ""]
    return lines


def paired_tables(runs: list[PairedRun]) -> str:
    """The tables of the measures of the report of `runs`, for the summary of the
    job: numbers alone, as in the report."""
    return "\n".join(measure_tables(pooled(runs), arms_of(runs))).rstrip("\n")


def render_paired_report(runs: list[PairedRun]) -> str:
    """The report of one or more paired runs of one engine and model, from their
    numbers alone. It computes the bounds and decides no pass."""
    samples = pooled(runs)
    arms = arms_of(runs)
    engine = ENGINES[runs[0].engine]
    days = sorted({run.day for run in runs})
    repositories = ", ".join(sorted({run.repository for run in runs}))
    lines = [
        f"# Paired replays of the issue assistant on {repositories}",
        "",
        f"Replayed from {days[0].isoformat()} to {days[-1].isoformat()} with "
        f"{engine.name}, `{runs[0].model}`: each sample with the reading "
        "cleaned (A), "
        + ("with it again (A′) where the run has it, " if ARM_AGAIN in arms else "")
        + "and with the reading rendered (D), all with one memo and the same "
        "moment."
        + (
            " A′ against A shows how often the engine changes its answer by itself."
            if ARM_AGAIN in arms
            else ""
        ),
        "",
        "## What it rests on",
        "",
        *resting_lines(runs, samples, arms),
        "",
        "## The measures",
        "",
        "Each row counts the graded issues where both arms answered, those where "
        "the second arm is better and those where it is worse. *Differ* is the "
        "share of them where the two differ, with its 95 % Wilson interval. Type "
        "and Priority are right when the one choice is among the labels that "
        "people chose; the difference is in points, with its one-sided 95 % lower "
        "bound with a half added to each cell. Areas and Topics give the mean "
        "difference of right choices per issue with its lower bound, and of wrong "
        f"choices with its upper bound, once {FEWEST_DIFFERING} issues differ. A "
        f"number of graded issues marked * is below {FEWEST_GRADED}, where the "
        "bound passes a worse D more often than 5 % of the time. The report "
        "decides no pass: the margin is the maintainer's.",
        "",
        *measure_tables(samples, arms),
        "## Duplicates and questions",
        "",
        "By agreement only: graded where the issue was closed as a duplicate of an "
        "older one, or where its reporter isn't a maintainer.",
        "",
        *agreement_lines(samples, arms),
        "",
        "## What step 2 needs",
        "",
        "The graded issues that find a D worse by the margin with a power of 80 %, "
        "n = ⌈(z₀.₉₅ + z₀.₈₀)² · ψ / margin²⌉ from the share ψ of the issues where "
        "D and A differ on Type, the issues to replay for them at this run's share "
        "of graded issues, and the dollars at its mean cost per replay.",
        "",
        *step_two_lines(samples),
        "",
        "## Cost and time per arm",
        "",
        "A later arm may read part of its prompt from the engine's cache, so the "
        "last column gives the cost of each arm over the samples where it ran "
        "first. A failed arm takes its sample out of the pairs with that arm only.",
        "",
        *cost_lines(samples, arms),
        "",
        "## Skip them in the next run",
        "",
        *skip_lines(runs),
        "",
        "## Issue by issue",
        "",
        *issue_lines(samples, arms),
    ]
    return "\n".join(lines) + "\n"
