"""The file of a paired run of `evaluate`, its statistics and `paired-report` (#545)."""

from __future__ import annotations

import dataclasses
import json
import math
import re
from datetime import date

import pytest

import issue_assistant as assistant

GROUPS = tuple(assistant.SCORED_GROUPS)
A, AGAIN, D = assistant.ARM_A, assistant.ARM_AGAIN, assistant.ARM_D


def arm(
    type=(1, 0),
    area=(0, 0),
    topic=(0, 0),
    priority=(0, 0),
    **changes,
):
    """An arm of a replay that answered, right on its type unless told otherwise."""
    choices = {"type": type, "area": area, "topic": topic, "priority": priority}
    changes.setdefault("cost", 0.25)
    changes.setdefault("seconds", 40.0)
    changes.setdefault("turns", 4)
    return dataclasses.replace(assistant.EMPTY_ARM, choices=choices, **changes)


def failed(kind="parse"):
    return dataclasses.replace(arm(), failed=kind, cost=None, turns=None)


def sample(number, arms, *, type=1, area=0, topic=0, priority=0, **changes):
    """A sample with its arms in the order given and the labels people chose,
    counted."""
    people = {"type": type, "area": area, "topic": topic, "priority": priority}
    changes.setdefault("asked", False)
    return dataclasses.replace(
        assistant.EMPTY_SAMPLE,
        number=number,
        people=people,
        order=tuple(arms),
        arms=dict(arms),
        **changes,
    )


def paired_run(samples, **changes):
    changes.setdefault("repository", "owner/project")
    changes.setdefault("model", "claude-opus-5-5")
    changes.setdefault("day", date(2026, 11, 28))
    changes.setdefault("arms", "AAD")
    changes.setdefault("seed", 545)
    changes.setdefault("complete", True)
    return dataclasses.replace(assistant.EMPTY_RUN, samples=tuple(samples), **changes)


def triple(number, a=None, again=None, d=None, **changes):
    return sample(
        number,
        {A: a or arm(), AGAIN: again or arm(), D: d or arm()},
        **changes,
    )


def full_run():
    """A run with a value in every field that a file can hold."""
    rendered = arm(
        area=(2, 1),
        topic=(1, 0),
        priority=(1, 0),
        duplicates=(3, 5),
        sure=3,
        asks=True,
        rendered=7,
        fallbacks=dict.fromkeys(assistant.FALLBACK_REASONS, 1),
        notices=dict.fromkeys(assistant.NOTICE_TITLES, 2),
        calls={key: 3 for key in assistant.CALL_TITLES} | {"seconds": 1.5},
        taken=dict.fromkeys(assistant.TAKEN_OUT, 4) | {"unknown": 5},
    )
    return paired_run(
        [
            triple(
                20,
                d=rendered,
                area=2,
                topic=1,
                priority=1,
                original=3,
                asked=True,
                own_text=True,
                context=True,
                fallback="request",
            ),
            sample(21, {D: failed("timeout"), A: arm(), AGAIN: arm()}, asked=None),
        ],
        skipped=(1, 2),
        up_front={
            "requests": 4,
            "failed": 1,
            "points": 9,
            "lowest": 4990,
            "seconds": 2.5,
        },
    )


def leaves(value, path=()):
    """Each place of a value of JSON that holds no object or list, by its path."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from leaves(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from leaves(item, (*path, index))
    else:
        yield path


def replaced(value, path, new):
    if not path:
        return new
    value = json.loads(json.dumps(value))
    place = value
    for step in path[:-1]:
        place = place[step]
    place[path[-1]] = new
    return value


# The statistics


def test_the_bound_of_each_measure():
    assert assistant.paired_bound(4, 2, 60) == pytest.approx(-0.0376, abs=5e-5)
    assert assistant.paired_bound(2, 4, 60) == pytest.approx(-0.1021, abs=5e-5)
    assert assistant.paired_bound(0, 0, 60) == pytest.approx(-0.02653, abs=5e-6)
    assert assistant.points(assistant.paired_bound(0, 0, 60)) == "−2.7"
    # D is right where A is wrong on 4 issues, and wrong where A is right on 2.
    a = [arm(type=(0, 1))] * 4 + [arm()] * 56
    d = [arm()] * 4 + [arm(type=(0, 1))] * 2 + [arm()] * 54
    found = assistant.compared(list(zip(a, d, strict=True)), "type")
    assert (found.graded, found.better, found.worse, found.differing) == (60, 4, 2, 6)
    assert assistant.points(found.difference) == "+3.3"
    assert assistant.points(found.bound) == "−3.8"
    # A count measure: the mean difference, with the variance of n − 1.
    differences = [1, 0, 0, -1, 0, 0, 0, 1, 0, 0]
    mean, bound = assistant.mean_and_bound(differences)
    assert mean == pytest.approx(0.10)
    assert bound == pytest.approx(-0.195, abs=5e-4)
    assert assistant.mean_and_bound(differences, upper=True)[1] == pytest.approx(
        0.395, abs=5e-4
    )
    # Only 3 of the 10 issues differ, so the row shows the count instead.
    pairs = [(arm(area=(1, 0)), arm(area=(1 + change, 0))) for change in differences]
    found = assistant.compared(pairs, "area")
    assert (found.difference, found.bound, found.differing) == (
        pytest.approx(0.10),
        None,
        3,
    )
    assert assistant.bounded(found.bound, found) == "–, 3 differ"


def test_a_count_measure_gets_its_bounds_once_ten_issues_differ():
    pairs = [(arm(area=(1, 1)), arm(area=(2, 0)))] * 6 + [
        (arm(area=(1, 0)), arm(area=(0, 1)))
    ] * 4
    found = assistant.compared(pairs, "area")
    assert (found.better, found.worse, found.differing) == (6, 4, 10)
    assert found.difference == pytest.approx(0.2)
    assert found.bound == pytest.approx(assistant.mean_and_bound([1] * 6 + [-1] * 4)[1])
    assert found.wrong == pytest.approx(-0.2)
    assert found.wrong_bound == pytest.approx(
        assistant.mean_and_bound([-1] * 6 + [1] * 4, upper=True)[1]
    )
    assert assistant.bounded(found.bound, found) == assistant.signed(found.bound, 2)


def test_the_noise_and_the_size_of_step_2():
    low, high = assistant.wilson_interval(6, 60)
    assert (low, high) == (
        pytest.approx(0.04664, abs=5e-6),
        pytest.approx(0.20149, abs=5e-6),
    )
    assert assistant.share_with_interval(6, 60) == "10.0 % (4.7 to 20.1)"
    assert assistant.share_with_interval(0, 0) == "–"
    assert assistant.graded_needed(0.06, 0.05) == 149
    assert assistant.graded_needed(0.10, 0.05) == 248
    assert assistant.graded_needed(high, 0.05) == 499
    assert assistant.graded_needed(0.0, 0.05) == 0


def test_no_graded_issue_shows_no_difference():
    """Without a graded issue, a measure shows a difference of 0, never of a whole
    share, and a count measure no bound at all."""
    found = assistant.compared([], "type")
    assert (found.graded, found.better, found.worse, found.differing) == (0, 0, 0, 0)
    assert found.difference == 0.0
    counted = assistant.compared([], "area")
    assert (counted.difference, counted.wrong) == (0.0, 0.0)
    assert counted.bound is None and counted.wrong_bound is None


def test_an_issue_whose_right_and_wrong_choices_change_alike_is_neither():
    """A count measure counts an issue as better or worse by its net change, right
    choices gained less wrong ones: one more right and one more wrong is neither,
    though it differs."""
    pairs = [(arm(area=(1, 0)), arm(area=(2, 1)))] * 3 + [
        (arm(area=(1, 0)), arm(area=(2, 0))),
        (arm(area=(1, 0)), arm(area=(1, 1))),
    ]
    found = assistant.compared(pairs, "area")
    assert (found.better, found.worse, found.differing) == (1, 1, 5)


def test_a_number_of_graded_issues_is_marked_below_the_fewest_that_size_step_2():
    """FEWEST_GRADED is the size that step 2 needs for a margin of 5 points where
    6 % of the issues differ; a number from it on stands without the mark."""
    assert assistant.graded_needed(0.06, 0.05) == assistant.FEWEST_GRADED
    assert assistant.few(assistant.FEWEST_GRADED - 1) == "148*"
    assert assistant.few(assistant.FEWEST_GRADED) == "149"


def test_type_is_right_when_it_is_one_of_the_types_people_chose():
    # An issue with two types is right on either; an answer without one, as spam,
    # is wrong where people chose one, and so is one without a priority.
    assert arm(type=(1, 0)).right("type")
    assert not arm(type=(0, 1)).right("type")
    assert not arm(type=(0, 0)).right("type")
    assert arm(priority=(1, 0)).right("priority")
    assert not arm(priority=(0, 0)).right("priority")


def test_a_number_shows_its_sign_and_a_minus_sign():
    assert assistant.signed(0.1, 2) == "+0.10"
    assert assistant.signed(-0.1, 2) == "−0.10"
    assert assistant.signed(-0.0001, 2) == "0.00"
    assert assistant.figure(None) == "–"
    assert assistant.figure(2.5) == "2.5"


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        # A count above a million keeps each of its digits, as a sum of seconds does.
        (1_234_567, "1234567"),
        (assistant.MOST_WHOLE, "9007199254740991"),
        (12_345.678, "12345.678"),
        (0.1 + 0.2, "0.3"),
        (8.2, "8.2"),
        (4990.0, "4990"),
        (0, "0"),
    ],
)
def test_a_figure_is_as_short_as_it_is_exact(value, shown):
    assert assistant.figure(value) == shown


# The file


def test_the_file_of_a_paired_run_reads_back_as_it_was_written(tmp_path):
    run = full_run()
    path = tmp_path / "project-paired.json"
    path.write_text(run.as_json(), encoding="utf-8")
    assert assistant.read_paired(path) == run
    assert '"failed": null' in run.as_json()
    assert '"fallback": "request"' in run.as_json()


def test_a_file_of_before_the_counts_of_the_converter_reads_as_none(tmp_path):
    """An arm of a file written before the counts of the converter (#585) holds no
    key `taken`: it reads as one that counted nothing, not as one that took out
    nothing, writes back as it was, and the report says so rather than show 0."""
    data = json.loads(full_run().as_json())
    for sample in data["samples"]:
        for replay in sample["arms"].values():
            del replay["taken"]
    path = tmp_path / "paired.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    read = assistant.read_paired(path)
    assert {
        replay.taken for sample in read.samples for replay in sample.arms.values()
    } == {None}
    assert json.loads(read.as_json()) == data
    text = assistant.render_paired_report([read])
    assert "| Unknown to the converter | – | – | – |" in text
    assert "- **Not counted by the converter:** 6 of 6 replays" in text
    # Pooled with a file that counted, the sums are of the replays that counted.
    newer = full_run()
    newer = dataclasses.replace(newer, repository="owner/other")
    text = assistant.render_paired_report([read, newer])
    assert "| Unknown to the converter | 0 | 0 | 5 |" in text
    assert "- **Not counted by the converter:** 6 of 12 replays" in text
    assert "Not counted by the converter" not in assistant.render_paired_report(
        [full_run()]
    )
    data["samples"][0]["arms"]["D"]["taken"] = {"unknown": 1}
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(assistant.AssistantError, match="taken is no object"):
        assistant.read_paired(path)


def test_every_value_of_the_file_refuses_a_text(tmp_path):
    """The file comes from a job with an AI: a text in any place, also in one that
    takes a name of this module, is refused, and the error never repeats it."""
    data = json.loads(full_run().as_json())
    places = list(leaves(data))
    assert len(places) > 100
    path = tmp_path / "paired.json"
    for place in places:
        path.write_text(json.dumps(replaced(data, place, "MARKER of a text")), "utf-8")
        with pytest.raises(assistant.AssistantError) as raised:
            assistant.read_paired(path)
        assert "MARKER" not in str(raised.value), place


@pytest.mark.parametrize(
    ("place", "value", "problem"),
    [
        (("format",), 2, "format is not 1"),
        (("format",), True, "format is not 1"),
        (("repository",), "someone/../else", "names no repository"),
        (("engine",), "codex-cloud", "engine is none of the values"),
        (("model",), "-p", "model names no model"),
        (("day",), "2026-13-01", "day is no day"),
        (("day",), "20261128", "day is no day"),
        (("arms",), "ADA", "arms is none of the values"),
        (("seed",), -1, "seed is no whole number"),
        (("seed",), 1.5, "seed is no whole number"),
        (("seed",), 2**53 - 1, None),
        (("seed",), 2**53, "seed is larger than 9007199254740991"),
        (("samples", 0, "arms", "D", "turns"), 10**400, "turns is larger than"),
        (("complete",), 1, "complete is no boolean"),
        (("skipped",), "1,2", "skipped is no list"),
        (("skipped", 0), True, "skipped[0] is no whole number"),
        (("samples",), {}, "samples is no list"),
        (("renderings", "lowest"), None, None),
        (("renderings", "points"), None, "renderings.points is no number"),
        (("renderings", "seconds"), -0.5, "renderings.seconds is no number"),
        (("renderings", "seconds"), 10**400, "renderings.seconds is no number"),
        (("samples", 0, "order"), ["A", "D"], "samples[0].order is no order"),
        (("samples", 0, "order"), ["A", "A'", 1], "samples[0].order is no order"),
        (("samples", 0, "order"), "A", "samples[0].order is no order"),
        (("samples", 0, "arms", "D", "choices", "type"), [1], "is no pair"),
        (("samples", 0, "arms", "D", "calls", "seconds"), 2, None),
        (("samples", 0, "arms", "D", "calls", "points"), 2.5, "is no whole number"),
        (("samples", 0, "arms", "D", "cost"), float("inf"), "is no finite number"),
        (("samples", 0, "arms", "D", "failed"), "spam", "is none of the values"),
        (("samples", 0, "people"), {"type": 1}, "samples[0].people is no object"),
        (("samples", 0, "asked"), None, None),
    ],
)
def test_a_value_of_another_kind_is_refused(tmp_path, place, value, problem):
    path = tmp_path / "paired.json"
    data = replaced(json.loads(full_run().as_json()), place, value)
    path.write_text(json.dumps(data), encoding="utf-8")
    if problem is None:
        assistant.read_paired(path)
        return
    with pytest.raises(assistant.AssistantError, match=re.escape(problem)):
        assistant.read_paired(path)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ('{"format": 1, "format": 1}', "has a key twice"),
        ('{"seed": NaN}', "is no finite number"),
        ("[1, 2", "is no file of JSON"),
        ("[" * 100_000 + "]" * 100_000, "is no file of JSON"),
        (
            "\udcff".encode("utf-8", "surrogatepass").decode("latin-1"),
            "no file of JSON",
        ),
        ('{"format": 1, "extra": 2}', "is no object of the keys format, repository"),
        ("[]", "the file is no object"),
    ],
)
def test_a_file_that_is_no_paired_run_is_refused(tmp_path, text, problem):
    path = tmp_path / "paired.json"
    path.write_text(text, encoding="latin-1")
    with pytest.raises(assistant.AssistantError, match=problem):
        assistant.read_paired(path)


DEEPER = assistant.PAIRED_DEPTH + 1


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        # Deeper than the bound, yet shallow enough for the json of every Python,
        # whose own limit is its stack: since 3.14, that reads deeper on a larger one.
        ("[" * DEEPER + "]" * DEEPER, None),
        ('{"a": ' * DEEPER + "1" + "}" * DEEPER, None),
        # Down to the bound, the file is read, and refused for what it holds.
        ("[" * (DEEPER - 1) + "]" * (DEEPER - 1), "the file is no object"),
        # A bracket in a string, after an escaped quote too, nests nothing.
        ('["\\"' + "[{" * DEEPER + '"]', "the file is no object"),
        # An escaped backslash ends with its string, and the lists after it count.
        ('["\\\\", ' + "[" * (DEEPER - 1) + "]" * (DEEPER - 1) + "]", None),
    ],
)
def test_a_file_that_nests_deeper_than_a_paired_run_is_refused(tmp_path, text, problem):
    path = tmp_path / "paired.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(assistant.AssistantError) as raised:
        assistant.read_paired(path)
    if problem is None:
        assert str(raised.value) == f"{path} is no file of JSON."
    else:
        assert problem in str(raised.value)
        assert "no file of JSON" not in str(raised.value)


def test_a_file_too_large_or_missing_is_refused(tmp_path):
    path = tmp_path / "paired.json"
    path.write_text(" " * (assistant.PAIRED_BYTES - 1) + "{}", encoding="utf-8")
    with pytest.raises(assistant.AssistantError, match="larger than the 2,000,000"):
        assistant.read_paired(path)
    with pytest.raises(assistant.AssistantError, match="can't read a file"):
        assistant.read_paired(tmp_path / "missing.json")


def test_a_file_of_the_largest_size_is_read(tmp_path):
    """PAIRED_BYTES is the size of the largest file that is read, not the first
    that is refused."""
    path = tmp_path / "paired.json"
    data = full_run().as_json().encode("utf-8")
    path.write_bytes(data + b" " * (assistant.PAIRED_BYTES - len(data)))
    assert path.stat().st_size == assistant.PAIRED_BYTES
    assert assistant.read_paired(path) == full_run()


def test_a_number_beyond_the_largest_float_is_refused(tmp_path):
    """JSON reads 1e999 as an infinite float, which no cost of a replay is."""
    path = tmp_path / "paired.json"
    data = full_run().as_json()
    assert '"cost": 0.25,' in data
    path.write_text(data.replace('"cost": 0.25,', '"cost": 1e999,', 1), "utf-8")
    with pytest.raises(assistant.AssistantError, match="is no number of 0 or more"):
        assistant.read_paired(path)


def test_the_file_of_a_run_puts_each_value_on_a_row_of_its_own():
    """Indented by one space, a file of hundreds of samples stays small and still
    shows one value on each row, as a diff of two files reads them."""
    assert full_run().as_json().startswith('{\n "format": 1,\n "repository": ')


@pytest.mark.parametrize(
    ("text", "deeper"),
    [
        # A backslash outside a string hides the bracket after it: that bracket
        # nests nothing, and closes nothing either.
        ("\\[" + "[" * 33, True),
        ("\\]" + "[" * 33, True),
        ("\\[" + "[" * 32, False),
        # A bracket that closes takes off one level, never more, and never sets one.
        ("[" * 32 + "]" + "[[", True),
        ("[" * 32 + "]" + "[", False),
        ("[]" + "[" * 32, False),
        ("[{}]" + "{" * 33, True),
    ],
)
def test_the_depth_of_a_file_counts_each_bracket_once(text, deeper):
    assert assistant.nests_deeper(text, assistant.PAIRED_DEPTH) is deeper


# The report


def pilot(count=60, better=4, worse=2, **changes):
    """A run of `count` samples whose D is better on Type on `better` and worse on
    `worse`, and whose A' equals A."""
    samples = []
    for number in range(1, count + 1):
        d = arm()
        if number <= better:
            d, a = arm(), arm(type=(0, 1))
        else:
            a = arm()
            if number <= better + worse:
                d = arm(type=(0, 1))
        samples.append(triple(number, a=a, again=a, d=d))
    return paired_run(samples, **changes)


def test_the_paired_report_has_a_table_for_each_measure_with_both_pairs():
    text = assistant.render_paired_report([pilot()])
    assert text.startswith("# Paired replays of the issue assistant on owner/project\n")
    assert "with Claude, `claude-opus-5-5`" in text
    assert "| D against A | 60* | 4 | 2 | 10.0 % (4.7 to 20.1) | +3.3 | −3.8 |" in text
    assert "| A′ against A | 60* | 0 | 0 | 0.0 % (0.0 to 6.0) | 0.0 | −2.7 |" in text
    # No issue has an area, a topic or a priority of people.
    assert "### Type" in text
    assert "### Areas" not in text
    assert "### Priority" not in text
    # Step 2 from ψ 10 % and from its upper end.
    assert "| ψ 10.0 % | 5 points | 248 | 248 | 496 | 744 | $124 to $186 |" in text
    assert "| its upper end 20.1 % | 5 points | 499 |" in text
    assert "| ψ 10.0 % | 10 points | 62* |" in text


def test_a_paired_report_never_reaches_the_accuracy_page():
    with pytest.raises(assistant.AssistantError, match="no report of evaluate"):
        assistant.measurement_of(assistant.render_paired_report([pilot()]))


def test_a_run_without_a_prime_has_no_row_for_the_noise():
    run = paired_run([sample(n, {A: arm(), D: arm()}) for n in range(1, 4)], arms="AD")
    text = assistant.render_paired_report([run])
    assert "| D against A | 3* |" in text
    assert "A′ against A" not in text
    assert "| Issue | Own text | A | D |" in text
    assert "| A | 3 | 0 | $0.75 | 4.0 | 40.0 | $0.250 |" in text
    assert "| D | 3 | 0 | $0.75 | 4.0 | 40.0 | – |" in text


def test_a_failed_arm_takes_its_sample_out_of_that_pair_only():
    run = paired_run(
        [
            triple(1, d=failed("error_max_turns")),
            triple(2, again=failed("github")),
            triple(3, d=failed("error_max_turns")),
        ]
    )
    text = assistant.render_paired_report([run])
    assert "| D against A | 1* |" in text
    assert "| A′ against A | 2* |" in text
    assert "| D | 3 | 2 (2 stopped at max_turns) |" in text
    assert "| A′ | 3 | 1 (1 met an error of GitHub) |" in text
    assert "failed: stopped at max_turns" in text


def test_a_sample_whose_own_text_is_left_out_is_counted_by_reason_and_not_graded():
    """D didn't answer a sample whose own text it left out (#585): the report lists
    it, counts it in a row of its own by its reason, and grades no pair with D."""
    samples = [
        triple(number, d=failed("left_out"), fallback=key)
        for number, key in enumerate(assistant.FALLBACK_REASONS, start=1)
    ]
    samples.append(triple(20, own_text=True, context=True))
    samples.append(triple(21, context=True))
    samples.append(triple(22))
    text = assistant.render_paired_report([paired_run(samples)])
    assert (
        "- **Their own text changed in D:** 1; only their context changed: 1." in text
    )
    assert (
        "- **Their own text was left out in D:** 7; 1 as its estimate is above the "
        "cap; " in text
    )
    assert "D didn't answer them, so no pair with D grades them." in text
    for reason in assistant.REASONS:
        assert f"| left out: {reason} | " in text
    assert "| D | 10 | 7 (7 left out its own text) |" in text
    assert "| D against A | 3* |" in text
    assert "| A′ against A | 10* |" in text
    assert (
        "| [owner/project#21](https://github.com/owner/project/issues/21) | context only |"
        in text
    )
    assert (
        "| [owner/project#22](https://github.com/owner/project/issues/22) | same |"
        in text
    )


def test_the_sums_of_each_arm_and_the_renderings_before_the_first_replay():
    text = assistant.render_paired_report([full_run()])
    assert (
        "- **Renderings before the first replay on owner/project:** 4 requests, "
        "1 failed, 9 counted points, 4990 lowest remaining, 2.5 seconds." in text
    )
    assert "| From their rendering | 0 | 0 | 7 |" in text
    assert "| Left out, as its request failed | 0 | 0 | 1 |" in text
    assert "| Attachments shown and not downloaded | 0 | 0 | 2 |" in text
    assert "| Seconds of renderings | 0 | 0 | 1.5 |" in text
    assert "| Taken out by the converter | A | A′ | D |" in text
    assert "| Unknown to the converter | 0 | 0 | 5 |" in text
    assert "| Cut at a limit of length or width | 0 | 0 | 4 |" in text
    assert "- **Opened by a maintainer:** 1 of 2 samples." in text
    assert (
        "Type 1/0 · Areas 2/1 · Topics 1/0 · Priority 1/0 · duplicates #3, #5 · sure #3 · asks"
        in text
    )
    assert "### Areas" in text and "### Priority" in text
    assert (
        "| D against A | 1* | 1 | 0 | 100.0 % (20.7 to 100.0) | +2.00 (–, 1 differ) | "
        "+1.00 (–, 1 differ) |" in text
    )
    assert "| Repository | Day | Arms | Seed | Samples | Complete | Skipped |" in text
    assert "| owner/project | 2026-11-28 | AAD | 545 | 2 | yes | #1, #2 |" in text


def test_duplicates_and_questions_by_agreement_only():
    run = paired_run(
        [
            triple(1, d=arm(duplicates=(3,), sure=3), original=3),
            triple(2, d=arm(asks=True), asked=True),
            triple(3, asked=None),
        ]
    )
    text = assistant.render_paired_report([run])
    assert (
        "- **D against A:** the duplicates differ on 1 and the question on 1 of 3 "
        "samples. Of 1 graded on the duplicates, 1 better and 0 worse. Of 2 graded "
        "on the questions, 1 better and 0 worse." in text
    )
    assert (
        "- **A′ against A:** the duplicates differ on 0 and the question on 0 of 3 "
        "samples." in text
    )
    plain = assistant.render_paired_report([pilot(3, 0, 0)])
    assert "Nothing to grade on the duplicates. Of 3 graded on the questions" in plain


def test_paired_report_pools_several_runs():
    first = pilot(3, 1, 0, skipped=(9,))
    second = paired_run(
        [sample(n, {D: arm(), A: arm()}) for n in (1, 2)],
        repository="owner/other",
        arms="AD",
        day=date(2026, 11, 29),
        complete=False,
    )
    text = assistant.render_paired_report([first, second])
    assert text.startswith(
        "# Paired replays of the issue assistant on owner/other, owner/project\n"
    )
    assert "Replayed from 2026-11-28 to 2026-11-29" in text
    assert "| D against A | 5* |" in text
    assert "| A′ against A | 3* |" in text
    assert "| owner/other | 2026-11-29 | AD | 545 | 2 | no | none |" in text
    # The line for --skip holds every issue of the files, and those they skipped.
    assert "- owner/other: `--skip 1,2`" in text
    assert "- owner/project: `--skip 1,2,3,9`" in text
    # A ran first on every sample but the second run's.
    assert "| D | 5 | 0 | $1.25 | 4.0 | 40.0 | $0.250 |" in text


def test_paired_report_refuses_a_repeated_issue_or_another_engine():
    with pytest.raises(
        assistant.AssistantError, match="#1 of owner/project appears twice"
    ):
        assistant.render_paired_report([pilot(2), pilot(1)])
    with pytest.raises(assistant.AssistantError, match="one engine and model"):
        assistant.render_paired_report(
            [pilot(1), pilot(1, model="other", repository="o/p")]
        )


def test_a_report_without_costs_or_graded_types_says_so():
    run = paired_run(
        [
            triple(
                1,
                a=arm(cost=None, turns=None),
                again=arm(cost=None),
                d=arm(cost=None),
                type=0,
            )
        ]
    )
    text = assistant.render_paired_report([run])
    assert "No issue is graded on Type in D against A, so nothing to size." in text
    assert assistant.step_two_lines(assistant.pooled([run])) == [
        "No issue is graded on Type in D against A, so nothing to size."
    ]
    assert "| A | 1 | 0 | – | – | 40.0 | – |" in text
    costless = assistant.render_paired_report(
        [
            paired_run(
                [triple(1, a=arm(cost=None), again=arm(cost=None), d=arm(cost=None))]
            )
        ]
    )
    assert "| ψ 0.0 % | 5 points | 0* | 0 | 0 | 0 | – |" in costless


def test_the_paired_report_holds_no_text_of_an_issue(tmp_path):
    """The report comes from the file alone, whose only words are the names that
    its reader checks them against: no text of an issue, of a context or of the
    engine can reach it."""
    run = full_run()
    path = tmp_path / "paired.json"
    path.write_text(run.as_json(), encoding="utf-8")
    read = assistant.read_paired(path)
    assert assistant.render_paired_report([read]) == assistant.render_paired_report(
        [run]
    )
    data = json.loads(run.as_json())
    words = set()
    for place in leaves(data):
        value = data
        for step in place:
            value = value[step]
        if isinstance(value, str):
            words.add(value)
    words |= {key for place in leaves(data) for key in place if isinstance(key, str)}
    names = {
        *assistant.SCORED_GROUPS,
        *assistant.PAIRED_ARMS,
        *assistant.ARM_TITLES,
        *assistant.PAIRED_FAILURES,
        *assistant.FALLBACK_REASONS,
        *assistant.NOTICE_TITLES,
        *assistant.CALL_TITLES,
        *assistant.TAKEN_OUT,
        *assistant.UP_FRONT_TITLES,
        *assistant.paired_keys(),
        *assistant.sample_json(assistant.EMPTY_SAMPLE),
        *assistant.arm_json(assistant.EMPTY_ARM),
    }
    assert words - names == {"owner/project", "claude", "claude-opus-5-5", "2026-11-28"}


def test_the_report_names_the_second_replay_of_a_only_where_the_run_has_it():
    again = "with it again (A′) where the run has it, "
    noise = " A′ against A shows how often the engine changes its answer by itself."
    text = assistant.render_paired_report([pilot(2)])
    assert f"cleaned (A), {again}and with the reading rendered (D)" in text
    assert f"the same moment.{noise}\n" in text
    run = paired_run([sample(n, {A: arm(), D: arm()}) for n in (1, 2)], arms="AD")
    text = assistant.render_paired_report([run])
    assert "cleaned (A), and with the reading rendered (D), all with one memo and " in (
        text
    )
    assert "the same moment.\n" in text and "A′" not in text


def test_each_measure_has_the_columns_of_its_kind():
    """A measure that is right or wrong on an issue has a difference and its lower
    bound; a count measure has the right and the wrong choices per issue."""
    samples = assistant.pooled([full_run()])
    arms = assistant.arms_of([full_run()])
    yes_no = assistant.measure_rows(samples, "type", arms)
    assert yes_no[2].endswith("| Differ (95 %) | Difference | Lower bound |")
    count = assistant.measure_rows(samples, "area", arms)
    assert count[2].endswith(
        "| Differ (95 %) | Right per issue (lower bound) | Wrong per issue (upper "
        "bound) |"
    )


def test_a_report_counts_the_samples_whose_context_alone_changed():
    samples = [
        triple(1, own_text=True, context=True),
        triple(2, context=True),
        triple(3, context=True),
        triple(4),
    ]
    text = assistant.render_paired_report([paired_run(samples)])
    assert (
        "- **Their own text changed in D:** 1; only their context changed: 2." in text
    )


def test_an_arm_of_which_no_replay_counted_what_it_took_out_shows_a_dash():
    """A replay of a file of before #585 counted nothing of the converter: its arm
    shows a dash, whatever the other arms counted."""
    counted = dict.fromkeys(assistant.TAKEN_OUT, 0) | {"unknown": 2}
    run = paired_run(
        [
            sample(
                n,
                {A: arm(taken=None), D: arm(taken=counted)},
            )
            for n in (1, 2)
        ],
        arms="AD",
    )
    text = assistant.render_paired_report([run])
    assert "| Unknown to the converter | – | 4 |" in text
    assert "- **Not counted by the converter:** 2 of 4 replays" in text


def test_a_question_both_arms_ask_rightly_is_graded_and_neither_better_nor_worse():
    run = paired_run(
        [
            triple(1, a=arm(asks=True), d=arm(asks=True), asked=True),
            triple(2, d=arm(asks=True), asked=False),
            triple(3, asked=False),
        ]
    )
    text = assistant.render_paired_report([run])
    assert (
        "- **D against A:** the duplicates differ on 0 and the question on 1 of 3 "
        "samples. Nothing to grade on the duplicates. Of 3 graded on the questions, "
        "0 better and 1 worse." in text
    )


# The command


def run_paired_report(monkeypatch, tmp_path, *arguments):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    for name in ("GH_REPO", "GITHUB_REPOSITORY", "ISSUE_ASSISTANT_FIXTURE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    return assistant.main(["paired-report", *map(str, arguments)])


def test_paired_report_writes_the_report_of_its_files(monkeypatch, tmp_path, capsys):
    first, second = tmp_path / "a-paired.json", tmp_path / "b-paired.json"
    first.write_text(pilot(2).as_json(), encoding="utf-8")
    second.write_text(pilot(2, repository="owner/other").as_json(), encoding="utf-8")
    report = tmp_path / "paired.md"
    assert (
        run_paired_report(monkeypatch, tmp_path, first, second, "--report", report) == 0
    )
    assert report.read_text(encoding="utf-8") == assistant.render_paired_report(
        [pilot(2), pilot(2, repository="owner/other")]
    )
    assert f"The report of 2 files is in {report}." in capsys.readouterr().out
    assert run_paired_report(monkeypatch, tmp_path, first) == 0
    assert capsys.readouterr().out == assistant.render_paired_report([pilot(2)])


def test_paired_report_says_what_it_cannot_read_or_write(monkeypatch, tmp_path, capsys):
    path = tmp_path / "a-paired.json"
    path.write_text("{}", encoding="utf-8")
    assert run_paired_report(monkeypatch, tmp_path, path) == 1
    assert "::error::" in capsys.readouterr().out
    path.write_text(pilot(1).as_json(), encoding="utf-8")
    assert run_paired_report(monkeypatch, tmp_path, path, "--report", tmp_path) == 1
    assert "paired-report can't write the report" in capsys.readouterr().out


def test_the_empty_shapes_of_the_file_are_those_of_its_reader():
    assert assistant.paired_keys() == [
        "format",
        "repository",
        "engine",
        "model",
        "day",
        "arms",
        "seed",
        "complete",
        "skipped",
        "renderings",
        "samples",
    ]
    assert set(assistant.NOTICE_TITLES) == {
        *(name for name, _ in assistant.REMOVED),
        "undownloaded",
    }
    assert list(assistant.FALLBACK_REASONS.values()) == list(assistant.REASONS)
    assert math.isclose(assistant.Z_ONE_SIDED, 1.6448536, rel_tol=1e-6)
