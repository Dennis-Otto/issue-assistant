"""A sample repository with the issue assistant installed, as a git checkout."""

import dataclasses
import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import settings

import issue_assistant as assistant
from support import OWN_REPOSITORY, REF, REPOSITORY

SAMPLE = Path(__file__).parent / "sample"
# The variables that point Git at a repository whatever folder it runs in, such as
# GIT_DIR and GIT_INDEX_FILE: Git sets some for its hooks in a worktree, and an agent
# for a worktree in a container.
GIT_REPOSITORY_VARIABLES = subprocess.run(
    ["git", "rev-parse", "--local-env-vars"], capture_output=True, check=True, text=True
).stdout.split()

# Property tests try fixed inputs in the CI, so that a run repeats exactly, and new
# random ones locally and in the nightly Property tests workflow, which can replay a
# seed. The profile nightly tries fifty times as many, for a long search,
#   pytest -m hypothesis --hypothesis-profile=nightly
# and the tests of the cleaning, which is fast, try three or six times as many as the
# profile (see EXAMPLES in test_properties.py).
settings.register_profile("ci", deadline=None, derandomize=True, print_blob=True)
settings.register_profile("local", deadline=None)
settings.register_profile("nightly", max_examples=5000, deadline=None, print_blob=True)
settings.load_profile("ci" if os.environ.get("CI") else "local")


# Optional, so that pytest still loads this file without pytest-xdist, as the serial
# fallback of scripts/check.sh runs it.
@pytest.hookimpl(optionalhook=True)
def pytest_xdist_auto_num_workers() -> int | None:
    """The number of processes of `pytest -n logical` and `-n auto`: one for each core.

    A runner of GitHub has two cores with two threads each, and four processes there
    slow each other's readings of processor time: a test with a fixed limit of 0.5 s of
    it took 0.75 s in the check of #523's pull request. So the tests start a process
    for each core instead of each thread, half of the logical processors that this
    process may run on (in a container, those of its --cpuset-cpus), and at least one.
    The --maxprocesses of scripts/check.sh still caps the answer at eight, and with
    PYTEST_XDIST_AUTO_NUM_WORKERS set, pytest-xdist's own answer gives that number.
    Half assumes two threads per core, as on GitHub's x64 runners; on a machine with
    one thread per core, such as an arm64 runner, it starts one process for two cores.
    """
    if os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS"):
        return None
    if sys.platform == "linux":
        logical = len(os.sched_getaffinity(0))
    else:
        logical = os.cpu_count() or 1
    return max(1, logical // 2)


# The figures that the timing of the readings records for each case, with
# holds_its_growth of test_timing.py, as pytest reports them: in the process that
# runs the case, and with pytest-xdist also in the one that gathers the reports of
# the others, which alone writes the summary.
TIMINGS: list[dict[str, str]] = []
FIGURES = ("reading", "text", "growth", "whole")


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    figures = {key: str(value) for key, value in report.user_properties}
    if report.when == "call" and all(key in figures for key in FIGURES):
        TIMINGS.append(figures)


def timing_summary(timings: list[dict[str, str]]) -> str:
    """The summary of the timing for the job: for each reading, the highest growth
    from an eighth of a text to the whole and the slowest reading of a whole text,
    each with its text, the reading nearest to the limit of the growth first."""
    readings: dict[str, tuple[dict[str, str], dict[str, str]]] = {}
    for case in timings:
        top, slow = readings.get(case["reading"], (case, case))
        readings[case["reading"]] = (
            max(top, case, key=lambda found: float(found["growth"])),
            max(slow, case, key=lambda found: float(found["whole"])),
        )

    def cell(text: str) -> str:
        return text.replace("|", "\\|")

    ordered = sorted(readings.items(), key=lambda item: -float(item[1][0]["growth"]))
    return "\n".join(
        [
            "### The timing of the readings",
            "",
            "For each reading of an issue, how many times as long it took at most on a "
            "whole text as on an eighth of it, and its slowest reading of a whole text, "
            "in seconds of processor time, as tests/test_timing.py times them. A "
            "reading too quick to be slow on any text has no row (harmless() of "
            "tests/support.py).",
            "",
            "| Reading | Highest growth | on the text | Slowest whole | on the text |",
            "| --- | ---: | --- | ---: | --- |",
            *(
                f"| {cell(name)} | {top['growth']} | {cell(top['text'])} "
                f"| {slow['whole']} | {cell(slow['text'])} |"
                for name, (top, slow) in ordered
            ),
            "",
        ]
    )


def pytest_sessionfinish(session: pytest.Session) -> None:
    """Adds the summary of the timing to that of the job on GitHub Actions, when the
    run timed a reading. The variable is read only at the end, as some tests set one
    of their own while they run; a process of pytest-xdist that runs the tests for
    another writes nothing, and nothing goes to the terminal."""
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and TIMINGS and not hasattr(session.config, "workerinput"):
        with open(summary, "a", encoding="utf-8") as file:
            # A blank line first, so that the heading starts a line of its own even
            # where the summary of an earlier step does not end with one.
            file.write("\n" + timing_summary(TIMINGS))


@pytest.fixture(scope="session", autouse=True)
def no_repository_of_the_run() -> Iterator[None]:
    """No test sees the variables that point Git at the repository that runs the
    tests: the `git init` and the `git add` of the sample would replace its index, and
    the commits of a test land on its branch. A test that asks Git about this very
    checkout gives it OWN_REPOSITORY of support.py."""
    with pytest.MonkeyPatch.context() as patch:
        for name in GIT_REPOSITORY_VARIABLES:
            if name in os.environ:
                OWN_REPOSITORY[name] = os.environ[name]
                patch.delenv(name)
        yield


@pytest.fixture(autouse=True)
def in_a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test reads the output of a run of GitHub Actions, also on a computer: a
    test of what a person reads there sets the variable itself."""
    monkeypatch.setenv("GITHUB_ACTIONS", "true")


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def set_writable(folder: Path, writable: bool) -> None:
    """Allow or forbid writing to `folder` and everything in it."""
    for path in (folder, *folder.rglob("*")):
        mode = stat.S_IMODE(path.stat().st_mode)
        path.chmod(mode | stat.S_IWUSR if writable else mode & ~0o222)


def contents(folder: Path) -> dict[str, bytes | None]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        if path.is_file()
        else None
        for path in folder.rglob("*")
    }


@pytest.fixture(scope="session")
def sample_root(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """The sample repository after `install`, with every file in git's index.

    The tests share it, so it is built once. It is read-only, so that a test that
    writes into it by mistake fails instead of changing what later tests read; a
    test that changes files takes `root`, a copy of its own. Windows lets a test
    create a file in a read-only folder, so the end of the session checks that
    nothing was added either.
    """
    folder = tmp_path_factory.mktemp("sample") / "project"
    shutil.copytree(SAMPLE, folder)
    assistant.install(folder, REF, "v1.0.0")
    # tracked_files reads git's index: the files need no commit, and the folder
    # needs none of the hooks and examples of git's template.
    git(folder, "init", "-q", "--template=", "-b", "main")
    git(folder, "add", "-A")
    built = contents(folder)
    set_writable(folder, False)
    yield folder
    set_writable(folder, True)
    assert contents(folder) == built, "A test changed the shared sample; give it root."


@pytest.fixture(scope="session")
def sample_config(sample_root: Path) -> assistant.Config:
    """The settings of the sample, with the refs that repository_refs would read
    from its checkout: its branch, and the commits that the tests analyze, which the
    links of the assistant's own references name."""
    return dataclasses.replace(
        assistant.load_config(sample_root, REPOSITORY),
        refs=frozenset({"main", REF, "abc"}),
    )


@pytest.fixture
def root(sample_root: Path, tmp_path: Path) -> Path:
    """A copy of the sample repository, for a test that changes its files."""
    folder = tmp_path / "project"
    shutil.copytree(sample_root, folder)
    set_writable(folder, True)
    return folder


@pytest.fixture
def config(
    request: pytest.FixtureRequest, sample_config: assistant.Config
) -> assistant.Config:
    """The settings of the sample repository.

    In a test that takes `root`, they are those of its copy, so that `config.root`
    is the folder whose files the test changes.
    """
    if "root" in request.fixturenames:
        root: Path = request.getfixturevalue("root")
        return dataclasses.replace(sample_config, root=root)
    return sample_config
