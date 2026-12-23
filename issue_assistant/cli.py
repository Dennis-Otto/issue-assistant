"""The command line of the action: its help, and a function for each command."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .accuracy import ACCURACY_PAGE, measurement_of, page_with_numbers
from .applying import BacklogRow, apply_answer, render_backlog_row
from .attachments import attachments_command, may_have_attachments
from .cleaning import repository_refs
from .code_scanning import (
    ALERT_LEFT,
    ALERT_OPEN,
    ALERT_STILL_OPEN,
    BROKEN_RECORD,
    NEWER_RECORD,
    accept_in_pull_requests,
    newer_record,
    scanned_pull_requests,
    watch_findings,
)
from .constants import (
    BACKLOG,
    BACKLOG_VARIABLE,
    DISCUSSION_MODES,
    EVALUATED,
    FIREWALL_RUNNER,
    MODES,
    MOST_EVALUATED,
    MOST_PAIRED,
    REPOSITORY_NAME,
    RUNNER_VARIABLE,
)
from .context import write_context
from .digests import report
from .engines import DEFAULT_ENGINE, ENGINES
from .errors import AssistantError, GitHubError, SettingsError, SweepIncomplete
from .evaluation import LOCAL_ENGINES, evaluate, evaluated_config, local_engine
from .events import (
    BacklogPlan,
    handle_event,
    instruction_of,
    may_answer_again,
    ticked,
)
from .fixture import FIXTURE_VARIABLE, read_fixture
from .github import GitHub
from .installation import (
    install,
    release_of,
    repository_of_checkout,
    repository_to_name,
    set_up_github,
)
from .issues import command_of, refusal
from .labels import sync_labels
from .learning import plural
from .paired_runs import evaluate_paired
from .pairing import PAIRED_ARMS, read_paired, render_paired_report
from .paths import FIREWALL, SET_UP_GUIDE, SETTINGS, TOOL, UPDATES_GUIDE
from .readiness import FIX, NOTE, STATES, UNKNOWN, Finding, ready_findings
from .reading import (
    READING_CLEANED,
    READING_RENDERED,
    READING_VARIABLE,
    READINGS,
    LeftOutTask,
    TextReader,
)
from .renderings import DECISION_RENDERING_LIMITS
from .running import (
    analyze,
    choose_engine,
    output,
    report_usage,
    runner_folder,
    summary,
)
from .settings import Config, load_config, opens_images, task_run
from .setup_check import (
    branch_missed,
    check,
    firewall_endpoints,
    opt_out_options,
    runner_problems,
    runner_trade_off,
    unused_hosts,
    updates_missing,
)
from .sweeps import sweep
from .turns import NothingLeft, Turn
from .values import command, created, in_a_run, login, one_row, opened_at


def event_comment(number: int) -> int | None:
    """The id of the comment on the issue whose event started this run; None for any
    other event, such as a run by hand, and outside of GitHub Actions.

    The jobs of a run share its event, so the analysis and the apply job of a reply
    find the same comment, also when newer ones came in while the run waited.
    """
    identifier = (event_payload(number).get("comment") or {}).get("id")
    return identifier if isinstance(identifier, int) else None


def run_event() -> dict[str, Any]:
    """The event that started this run; empty outside of GitHub Actions."""
    path = os.environ.get("GITHUB_EVENT_PATH")
    found: dict[str, Any] = json.loads(Path(path).read_text("utf-8")) if path else {}
    return found


def event_payload(number: int) -> dict[str, Any]:
    """The event that started this run when it is one of the issue; else empty."""
    payload = run_event()
    if (payload.get("issue") or {}).get("number") != number:
        return {}
    return payload


def reading_of(mode: str | None, setting: str = "") -> str:
    """The reading of the run (#521, #585): the input reading, which the action hands
    on as READING, else `setting`, [context] reading of config.toml, else the default,
    the first of READINGS, which is `rendered`.
    Any value of the input but the two is an error; load_config stops on any other
    value of the setting, and `check` names it. A task of the discussions reads
    `cleaned` in this step, with a notice."""
    given = os.environ.get(READING_VARIABLE, "")
    if given and given not in READINGS:
        raise AssistantError(
            f"The input reading takes {READING_RENDERED} or {READING_CLEANED}, "
            f"not {given!r}."
        )
    value = given or setting or READINGS[0]
    if value == READING_RENDERED and mode in DISCUSSION_MODES:
        command(
            "notice",
            f"{mode} reads its texts {READING_CLEANED}: the reading "
            f"{READING_RENDERED} isn't built for the discussions yet.",
        )
        return READING_CLEANED
    return value


def inputs_by_hand(number: int) -> dict[str, Any]:
    """The inputs of a run by hand of issue-assistant.yml on the issue; empty for
    every other event, a run by hand of another issue among them, and for the task
    backlog, whose input issue is the one after which it starts."""
    if os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
        return {}
    inputs: dict[str, Any] = run_event().get("inputs") or {}
    if inputs.get("mode") == BACKLOG:
        return {}
    # As the job event reads it, which a number such as 042 passes too.
    given = str(inputs.get("issue", "")).strip()
    return inputs if given.isdecimal() and int(given) == number else {}


def overrider_of(github: GitHub, number: int) -> str:
    """Who let this run answer the issue again past the one-comment rule: the person
    who started a run by hand of it with override, or who ran it again, checked once
    more before anything is written; empty for every other run."""
    inputs = inputs_by_hand(number)
    if not inputs:
        return ""
    actor = os.environ.get("GITHUB_TRIGGERING_ACTOR") or login(
        run_event().get("sender")
    )
    return actor if may_answer_again(github, inputs, actor) else ""


def asked_again(number: int) -> bool:
    """Whether the run is one that a maintainer or the reporter started with
    /assistant again on the issue, which the event job let start: its analysis
    is posted also after an earlier one, as by hand."""
    payload = event_payload(number)
    comment = payload.get("comment")
    given = command_of(payload["issue"], comment) if comment else None
    return given is not None and given.name == "again"


def opened_of(number: int) -> datetime | None:
    """When the issue came to the repository, in a run that its opening started; None
    in any other."""
    payload = event_payload(number)
    if payload.get("comment") or payload.get("action") != "opened":
        return None
    return opened_at(payload["issue"])


def turn_of(number: int, mode: str) -> Turn | None:
    """The task as the event of this run started it, by which `context` sees whether
    the conversation moved on meanwhile (nothing_left). None where no event of the
    issue or the discussion did, so that `context` always reads it: where someone
    tries a prompt on their computer, in a dry run by hand, and in a workflow of
    another event, such as a pull request or a schedule, that names a number itself."""
    event = run_event()
    inputs = event.get("inputs") or {}
    if ticked(inputs.get("dry_run")):
        return None
    if not (payload := event_payload(number)):
        if (event.get("discussion") or {}).get("number") == number:
            return Turn(mode)
        by_hand = "issue" in inputs or "discussion" in inputs
        return Turn(mode, asked=True) if by_hand else None
    comment = payload.get("comment")
    if not comment:
        opened = opened_of(number)
        first = opened is not None and mode == "triage"
        return Turn(mode, since=opened, first=first)
    given = command_of(payload["issue"], comment)
    return Turn(
        mode,
        comment["id"],
        created(comment),
        asked=given is not None and not refusal(comment, given),
        recorded=mode == "release-reply",
    )


def gone_meanwhile(github: GitHub | None, name: str, error: GitHubError) -> str:
    """Why the issue whose event started this run isn't in the repository any more: a
    maintainer transferred or deleted it while the run waited. Empty for any other
    failure, and for a run by hand, whose number may be a mistake."""
    number = (run_event().get("issue") or {}).get("number")
    if github is None or number is None or not error.missing():
        return ""
    if name not in {"event", "attachments", "context", "apply"}:
        return ""
    try:
        github.issue(number)
    except GitHubError as found:
        if found.missing():
            return f"#{number} was transferred or deleted while the run waited."
    return ""


def repository_of_run(*, needed: bool) -> str:
    """The repository the run looks after: GH_REPO, or else GITHUB_REPOSITORY.

    Only the commands that call GitHub need it; a name that is given must fit.
    """
    name = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY", "")
    if (name or needed) and not REPOSITORY_NAME.fullmatch(name):
        raise AssistantError(
            "GH_REPO or GITHUB_REPOSITORY must name the repository as owner/name"
            + (f", not {name!r}." if name else ".")
        )
    return name


# The issue numbers of --skip, separated by commas; empty for none.
ISSUE_NUMBERS = re.compile(r"(?:\d{1,10}(?:,\d{1,10})*)?", re.ASCII)


def issue_numbers(value: str) -> tuple[int, ...]:
    """The issue numbers of --skip."""
    if not ISSUE_NUMBERS.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "takes issue numbers separated by commas, such as 12,34"
        )
    return tuple(int(number) for number in value.split(",") if number)


# The commands of the script with their help, in the order of --help, and below the
# options of some of them. They are constants, which mutmut leaves alone: its
# mutants change what the commands do, which the tests check, and not the texts of
# the help, which no test needs to check.
SCRIPT_COMMANDS = {
    "event": "handle the GitHub event of this run",
    "endpoints": "check the runner that ISSUE_ASSISTANT_AI_RUNNER names for the AI, "
    "and name the hosts of the firewall policy for Harden-Runner there",
    "engine": "name the engine, whether it can run, and the model, turns, budget and "
    "effort of the task",
    "attachments": "download the text files and the images attached to the issue, "
    "for the job of the engine",
    "context": "write the files the engine reads",
    "analyze": "run the command line of the engine of config.toml, for an engine "
    "without an action of its own, with tools that only read",
    "apply": "check the engine's answer in RESULT and apply it",
    "usage": "report the turns, time, cost and tokens of the engine's run in "
    "EXECUTION_FILE",
    "sweep": "remind, close unanswered issues and duplicates, and fixed issues with "
    "the release",
    "sync-labels": "create and update the labels",
    "findings": "dismiss the accepted findings of code scanning, and fail once for "
    "each other alert, when it opens",
    "check": "check the repository's set-up, with --github also what it needs on GitHub",
    "evaluate": "measure how often a first analysis chooses the labels, duplicates and "
    "questions of the maintainers, by replaying closed issues with the engine's "
    "command line on this computer",
    "accuracy-page": "write the numbers of a report of evaluate into "
    "docs/accuracy.md of the checkout",
    "paired-report": "write the report of one or more files of paired runs of "
    "evaluate, from their numbers alone",
    "install": "write the workflows and the starters into a repository",
}
# The commands of one task of the engine, which take --issue and --mode, by default
# from ISSUE and MODE.
TASK_COMMANDS = ("engine", "attachments", "context", "analyze", "apply", "usage")
# The commands that read only the checkout, so they run anywhere, also on a computer
# without GH_REPO; the others, but install and accuracy-page, call GitHub.
OFFLINE_COMMANDS = ("check", "endpoints", "engine", "analyze", "usage")
# The commands that read texts, for the AI or for what the assistant decides by
# itself, and so take the reading, from READING or [context] reading; every other
# one reads none and leaves both alone.
READING_COMMANDS = ("context", "attachments", "evaluate", "event", "sweep")
SCRIPT_OPTIONS: dict[str, dict[str, dict[str, Any]]] = {
    "evaluate": {
        "--issues": {
            "type": int,
            "default": EVALUATED,
            "help": f"how many closed issues to replay, 1 to {MOST_EVALUATED}, or to "
            f"{MOST_PAIRED} with --paired; {EVALUATED} by default",
        },
        "--paired": {
            "choices": tuple(PAIRED_ARMS),
            "help": "replay each closed issue with the reading cleaned (A), with it again "
            "(A') for AAD, and with the reading rendered (D), taken at random from "
            "the pool, and write NAME-paired.json beside the report",
        },
        "--skip": {
            "type": issue_numbers,
            "default": (),
            "metavar": "N,N,...",
            "help": "with --paired, the issue numbers to leave out, such as those of "
            "an earlier paired run, separated by commas",
        },
        "--engine": {
            "choices": LOCAL_ENGINES,
            "help": "the engine whose command line answers; by default that of "
            "config.toml",
        },
        "--model": {"help": "the model; by default that of config.toml for its engine"},
        "--report": {
            "type": Path,
            "help": "the Markdown file of the report, outside the checkout; by default "
            "NAME-accuracy.md next to it",
        },
    },
    "accuracy-page": {
        "--report": {
            "type": Path,
            "required": True,
            "help": "the Markdown file of the report of evaluate",
        },
        "--repository": {
            "required": True,
            "help": "the repository that the run measured, as owner/name; a report "
            "that names another one is refused",
        },
    },
    "paired-report": {
        "files": {
            "type": Path,
            "nargs": "+",
            "metavar": "FILE.json",
            "help": "the files NAME-paired.json of paired runs of one engine and model",
        },
        "--report": {
            "type": Path,
            "help": "the Markdown file of the report; by default standard output",
        },
    },
    "check": {
        "--github": {
            "action": "store_true",
            "help": "also ask GitHub, with your login of gh, whether the repository is "
            "ready there: its features, the policy of its actions, the workflows, the "
            "environment with the secret, the variables and the labels",
        },
    },
    "install": {
        "--ref": {"help": "commit hash of the release; by default the checkout's"},
        "--version": {"help": "release tag, such as v1.0.0; by default the checkout's"},
        "--engine": {
            "choices": tuple(ENGINES),
            "default": "",
            "help": "the AI of a new set-up, whose settings, hosts and secret install "
            f"writes and asks for; by default {DEFAULT_ENGINE}",
        },
        "--setup": {
            "action": "store_true",
            "help": "also create the environment issue-assistant on GitHub, set the "
            "engine's secret, and offer to turn on what the set-up links: Discussions "
            "and the private reporting of vulnerabilities",
        },
    },
}

# How the log of a runner shows what `check --github` finds, by its state.
FINDING_COMMANDS = {FIX: "error", UNKNOWN: "warning", NOTE: "notice"}

DESCRIPTION = (
    "Issue assistant: labels, a first analysis, duplicates and unanswered questions."
)


def command_line() -> argparse.ArgumentParser:
    """The parser of SCRIPT_COMMANDS and their options."""
    parser = argparse.ArgumentParser(prog="issue_assistant", description=DESCRIPTION)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text_ in SCRIPT_COMMANDS.items():
        given = commands.add_parser(name, help=text_)
        if name in TASK_COMMANDS:
            given.add_argument(
                "--issue", type=int, default=os.environ.get("ISSUE") or None
            )
            given.add_argument(
                "--mode", choices=MODES, default=os.environ.get("MODE") or None
            )
        for option, settings in SCRIPT_OPTIONS.get(name, {}).items():
            given.add_argument(option, **settings)
    return parser


@dataclass
class CommandRun:
    """What the summary of a command that calls GitHub reports, also when GitHub
    fails: the title, which the command may change as it learns more, whether the run
    is a dry run, its GitHub, once there is one, and whether a person runs it by hand,
    as `check --github`."""

    title: str
    dry_run: bool
    github: GitHub | None = None
    by_hand: bool = False


def main(argv: list[str] | None = None) -> int:
    given = sys.argv[1:] if argv is None else argv
    if given[:1] == [""]:
        # The bare step that the GitHub Marketplace offers to copy.
        command(
            "error",
            "The step names no command. command: check checks the set-up of the "
            "repository; the workflows that look after the issues come from install, "
            f"which you run once on your computer: {SET_UP_GUIDE}",
        )
        return 2
    arguments = command_line().parse_args(given)
    # ISSUE_ASSISTANT_ROOT points the script at another checkout, as in the action's
    # own smoke test.
    root = Path(
        os.environ.get("ISSUE_ASSISTANT_ROOT")
        or os.environ.get("GITHUB_WORKSPACE")
        or os.getcwd()
    ).resolve()
    # A fixture stands in for the issue of context and apply, which then write
    # nothing; see Fixture.
    fixture_name = os.environ.get(FIXTURE_VARIABLE, "")
    dry_run = os.environ.get("DRY_RUN", "false").lower() == "true" or fixture_name != ""
    run = CommandRun(f"Issue assistant: {arguments.command}", dry_run)
    try:
        # Every other command would work on the real repository.
        if fixture_name and arguments.command not in {"context", "apply"}:
            raise AssistantError(
                f"{FIXTURE_VARIABLE} is for context and apply; "
                f"unset it for {arguments.command}."
            )
        if arguments.command == "install":
            return install_command(root, arguments)
        if arguments.command == "accuracy-page":
            return accuracy_page_command(root, arguments.report, arguments.repository)
        if arguments.command == "paired-report":
            return paired_report_command(arguments.files, arguments.report)
        repository = repository_of_run(needed=arguments.command not in OFFLINE_COMMANDS)
        if arguments.command == "check":
            return check_command(root, repository, run if arguments.github else None)
        if arguments.command == "endpoints":
            return endpoints_command(root)
        if arguments.command == "engine":
            return engine_command(root, repository, arguments.mode)
        if arguments.command == "analyze":
            return analyze_command(root, repository, arguments.mode)
        if arguments.command == "usage":
            return usage_command(root, repository, arguments)
        # evaluate only reads; its engine writes into the checkout alone.
        github = run.github = GitHub(
            repository, dry_run=dry_run or arguments.command == "evaluate"
        )
        if arguments.command == "findings":
            # Independent of the settings of the issues.
            return findings_command(github, root, dry_run)
        config = load_config(root, repository)
        # The box of the opt-out also counts by its words, which only the forms of
        # the checkout know; see box_ticked.
        config = replace(config, opt_out_options=opt_out_options(config))
        reading = (
            reading_of(getattr(arguments, "mode", None), config.reading)
            if arguments.command in READING_COMMANDS
            else READING_CLEANED
        )
        if arguments.command == "evaluate":
            return evaluate_command(
                github, config, root, repository, arguments, reading
            )
        # What the engine wrote may link into the repository only at a ref that the
        # checkout vouches for, never at a commit of a fork; see names_a_ref.
        config = replace(config, refs=repository_refs(root))
        return issue_command(
            run, github, config, root, arguments, fixture_name, reading
        )
    except SettingsError as error:
        for problem in error.problems:
            command("error", problem)
        return 1
    except AssistantError as error:
        command("error", str(error))
        return 1
    except GitHubError as error:
        if gone := gone_meanwhile(run.github, arguments.command, error):
            command("notice", f"{gone} Nothing is left to do.")
            return 0
        # One error, not a traceback, and what the run wrote before it, which a
        # run again doesn't repeat.
        command("error", f"GitHub failed, so the run stopped: {error}")
        # Only the commands that call GitHub can fail on it, and they have `github`.
        failed = run.github
        summary(
            run.title,
            [
                *(failed.writes if failed else []),
                "Stopped: GitHub failed; running it again completes the rest.",
            ],
            dry_run,
            failed.previews if failed else (),
            by_hand=run.by_hand,
        )
        return 1


def install_command(root: Path, arguments: argparse.Namespace) -> int:
    ref, version = release_of(TOOL, arguments.ref, arguments.version)
    name = repository_to_name(root)
    for line in install(root, ref, version, name, arguments.engine):
        print(line)
    if arguments.setup:
        repository = repository_of_run(needed=False)
        repository = set_up_repository(repository, root, "--setup")
        print(f"set up {repository} on GitHub:")
        # It writes, as install writes the files, also in a dry run.
        github = GitHub(repository, dry_run=False)
        config = load_config(root, repository, lenient=True)
        for line in set_up_github(github, config, ask=sys.stdin.isatty()):
            print(line)
    run = f"PYTHONPATH={TOOL.as_posix()} python3 -P -m issue_assistant check"
    steps = [
        f"describe the project in {SETTINGS / 'project.md'}, which the AI reads first",
        f"see whether all fits: {run}",
        # Without updates, the repository stays on this release for good.
        *(
            [f"turn on updates by Dependabot or Renovate: {UPDATES_GUIDE}"]
            if updates_missing(root)
            else []
        ),
        "commit and push to the default branch",
        f"see what is missing on GitHub: {run} --github",
        "try it: Actions > Issue assistant > Run workflow, with the number of an issue",
    ]
    print("next:")
    for number, step in enumerate(steps, 1):
        print(f"{number}. {step}")
    return 0


def set_up_repository(repository: str, root: Path, option: str) -> str:
    """The repository on GitHub that `option` asks for: `repository`, or else that of
    the checkout, which gh finds."""
    if shutil.which("gh") is None:
        raise AssistantError(
            f"{option} needs the GitHub CLI, gh: https://cli.github.com"
        )
    return repository or repository_of_checkout(root)


def check_command(root: Path, repository: str, run: CommandRun | None = None) -> int:
    """The set-up in the checkout and, with the `run` of --github, on GitHub: what
    keeps the assistant from its work fails the command, and the rest is a notice or
    a warning. A person gets one list, what there is to fix first, each once."""
    # The variable lives on GitHub, not in the checkout: a step of the CI passes it.
    runner = os.environ.get(RUNNER_VARIABLE, "")
    config = load_config(root, repository, lenient=True)
    problems = check(config) + runner_problems(runner)
    said = [("error", problem) for problem in problems]
    if not problems and runner not in ("", FIREWALL_RUNNER):
        said.append(("notice", runner_trade_off(runner)))
    # Warnings that don't fail: Renovate may run from elsewhere, the set-up of a
    # release before install wrote the default branch passed, and a host may be open
    # on purpose.
    warnings = (updates_missing(root), branch_missed(root), unused_hosts(config))
    said += [("warning", warning) for warning in warnings if warning]
    title, lines = "Issue assistant set-up", problems or ["Everything fits."]
    if not in_a_run() and run is None:
        # The files of the checkout alone, on one line each.
        lines = [f"{FIX}: {problem}" for problem in problems] or lines
        lines += [f"{NOTE}: {text}" for name, text in said if name != "error"]
        lines = [one_row(line) for line in lines]
    if run is not None:
        run.title, run.dry_run, run.by_hand = title, False, True
        repository = set_up_repository(repository, root, "--github")
        title = f"{title} of {repository}"
        # It only reads.
        run.github = GitHub(repository, dry_run=True)
        config = load_config(root, repository, lenient=True)
        found = [
            Finding(FIX if name == "error" else NOTE, text) for name, text in said
        ] + ready_findings(run.github, config)
        found.sort(key=lambda finding: STATES.index(finding.state))
        lines = [f"{finding.state}: {finding.text}" for finding in found]
        problems = [finding.text for finding in found if finding.state == FIX]
        said = [
            (FINDING_COMMANDS[finding.state], finding.text)
            for finding in found
            if finding.state in FINDING_COMMANDS
        ]
    if in_a_run():
        for name, text in said:
            command(name, text)
    summary(title, lines, False, by_hand=True)
    return 1 if problems else 0


def endpoints_command(root: Path) -> int:
    """For the job event: the endpoints of Harden-Runner for the job
    analyze-in-reserve on the runner of ISSUE_ASSISTANT_AI_RUNNER, empty on GitHub's
    egress-firewall runner, whose firewall reads the policy itself."""
    runner = os.environ.get(RUNNER_VARIABLE, "")
    problems = runner_problems(runner)
    if problems:
        raise SettingsError(problems)
    if runner in ("", FIREWALL_RUNNER):
        output("endpoints", "")
        print(
            f"The AI runs on {FIREWALL_RUNNER}, whose firewall blocks every host but "
            f"those of {FIREWALL}."
        )
        return 0
    output("endpoints", firewall_endpoints(root))
    command("notice", runner_trade_off(runner))
    return 0


def engine_command(root: Path, repository: str, mode: str | None) -> int:
    config = load_config(root, repository)
    key, available = choose_engine(config, os.environ.get("READY_ENGINES", ""))
    run = task_run(config, mode)
    output("engine", key)
    output("ready", str(available).lower())
    output("model", run.model)
    output("turns", str(run.turns))
    output("budget", run.budget)
    output("effort", run.effort)
    return 0


def analyze_command(root: Path, repository: str, mode: str | None) -> int:
    key = os.environ.get("ENGINE", "")
    work = runner_folder()
    answer = analyze(load_config(root, repository), mode, key, work)
    output("answer", answer)
    command(
        "notice",
        f"{ENGINES[key].name} answered; the job apply checks the answer "
        "before anything is written.",
    )
    return 0


def usage_command(root: Path, repository: str, arguments: argparse.Namespace) -> int:
    run = task_run(load_config(root, repository), arguments.mode)
    lines = report_usage(os.environ.get("EXECUTION_FILE", ""), run, arguments.mode)
    of = f" of #{arguments.issue}" if arguments.issue else ""
    task_name = arguments.mode or "analysis"
    summary(f"Issue assistant: cost of the {task_name}{of}", lines, False)
    return 0


def findings_command(github: GitHub, root: Path, dry_run: bool) -> int:
    """Fail on the alerts that opened since the run before, which GitHub mails the
    maintainer about, and warn of those that an earlier run reported, or may have
    reported when a newer record than this run's is in the cache; after the scan
    of a pull request, dismiss its accepted alerts alone, and fail on none."""
    numbers = scanned_pull_requests(
        os.environ.get("GITHUB_EVENT_NAME", ""), run_event()
    )
    if numbers is not None:
        named = ", ".join(f"#{number}" for number in numbers)
        title = f"Findings of pull request {named}" if numbers else "Findings"
        lines = accept_in_pull_requests(github, root, numbers)
        summary(title, lines or ["No open findings."], dry_run)
        return 0
    # The keys of the record that the job record read and of the newest one in the
    # cache, which the workflow looks up once the run ahead has kept its own.
    newer = newer_record(
        os.environ.get("RECORD_KEY", ""), os.environ.get("NEWEST_RECORD_KEY", "")
    )
    lines, new = watch_findings(github, root, newer)
    for line in lines:
        if line.startswith("Alert #") and ALERT_OPEN in line:
            command("error", line)
        elif line in (BROKEN_RECORD, NEWER_RECORD) or (
            line.startswith("Alert #")
            and (ALERT_STILL_OPEN in line or ALERT_LEFT in line)
        ):
            command("warning", line)
    summary("Findings", lines or ["No open findings."], dry_run)
    return 1 if new else 0


def evaluate_command(
    github: GitHub,
    config: Config,
    root: Path,
    repository: str,
    arguments: argparse.Namespace,
    reading: str = READING_CLEANED,
) -> int:
    config = evaluated_config(config, arguments.engine, arguments.model)
    if arguments.skip and not arguments.paired:
        raise AssistantError("--skip leaves issues out of a paired run: add --paired.")
    if arguments.paired and os.environ.get(READING_VARIABLE):
        raise AssistantError(
            f"--paired reads both readings, {READING_CLEANED} for A and "
            f"{READING_RENDERED} for D, so it takes no {READING_VARIABLE}: leave it "
            "empty."
        )
    name = "paired" if arguments.paired else "accuracy"
    written = (arguments.report or root.parent / f"{github.name}-{name}.md").resolve()
    if arguments.paired and written.suffix.lower() == ".json":
        raise AssistantError(
            f"The report {written} of a paired run must not end in .json: the file "
            "of the run takes that name next to it."
        )
    if written.is_relative_to(root):
        raise AssistantError(
            f"The report {written} must be outside the checkout, where the "
            "engine would read it in the next evaluation."
        )
    # Checked before the replays, whose answers cost, so that none is lost.
    if not written.parent.is_dir() or not os.access(written.parent, os.W_OK):
        raise AssistantError(
            f"The report {written} needs a folder that exists and that you "
            "may write to."
        )
    work = Path(tempfile.mkdtemp(prefix="issue-assistant-"))
    # The tables of the measures of a paired run, which its summary shows.
    tables = ""
    try:
        if arguments.paired:
            lines, tables = evaluate_paired(
                github,
                config,
                arguments.issues,
                arguments.paired,
                frozenset(arguments.skip),
                written,
                local_engine(config, work),
                datetime.now(UTC).date(),
            )
        else:
            lines = evaluate(
                github,
                config,
                arguments.issues,
                written,
                local_engine(config, work),
                datetime.now(UTC).date(),
                reading,
            )
    finally:
        shutil.rmtree(work, ignore_errors=True)
    title = "Paired replays" if arguments.paired else "Accuracy"
    summary(f"{title} on {repository}", lines, False, sections=tables)
    return 0


def accuracy_page_command(root: Path, report_file: Path, repository: str) -> int:
    page = root / ACCURACY_PAGE
    try:
        report_text = report_file.read_text(encoding="utf-8")
        before = page.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise AssistantError(f"accuracy-page can't read a file: {error}") from None
    found = measurement_of(report_text)
    if found.repository != repository:
        raise AssistantError(
            f"This run measured {repository}, and the report names {found.repository}."
        )
    page.write_text(page_with_numbers(before, found), encoding="utf-8")
    summary(
        f"Accuracy on {found.repository}",
        [f"The numbers of {found.day.isoformat()} are in {ACCURACY_PAGE}."],
        False,
    )
    return 0


def paired_report_command(files: list[Path], report_file: Path | None) -> int:
    text = render_paired_report([read_paired(path) for path in files])
    if report_file is None:
        print(text, end="")
        return 0
    try:
        report_file.write_text(text, encoding="utf-8")
    except OSError as error:
        raise AssistantError(f"paired-report can't write the report: {error}") from None
    summary(
        "Paired replays",
        [f"The report of {plural(len(files), 'file')} is in {report_file}."],
        False,
    )
    return 0


def context_command(
    github: GitHub, config: Config, arguments: argparse.Namespace, reading: str
) -> int:
    """The command context: the folder of the task and its prompts as outputs. When
    the conversation moved on while the run waited, or, on the reading `rendered`,
    for a text of the task without a rendering, the outputs stay empty with a notice,
    so the AI skips the run and nothing is posted; no failure of a rendering fails
    the step. The output read-at is the moment before the first text was read, for
    `apply`."""
    began = datetime.now(UTC)
    try:
        written = write_context(
            github,
            arguments.issue,
            arguments.mode,
            config,
            event_comment(arguments.issue),
            instruction_of(inputs_by_hand(arguments.issue), arguments.mode),
            reading,
            turn=turn_of(arguments.issue, arguments.mode),
        )
    except (LeftOutTask, NothingLeft) as left:
        command("notice", str(left))
        return 0
    output("prompt", written["prompt"])
    output("task", written["task"])
    output("schema", written["schema"])
    output("engine-args", written["engine-args"])
    output("read-at", str(int(began.timestamp())))
    return 0


def issue_command(
    run: CommandRun,
    github: GitHub,
    config: Config,
    root: Path,
    arguments: argparse.Namespace,
    fixture_name: str,
    reading: str = READING_CLEANED,
) -> int:
    """The commands of an event and of the issues: event, attachments, context,
    apply, sweep and sync-labels; `reading` is the switch of context, attachments,
    event and sweep."""
    if fixture_name:
        fixture = read_fixture(root, fixture_name)
        # The tasks of the discussions read a discussion, every other an issue.
        wanted = "discussion" if arguments.mode in DISCUSSION_MODES else "issue"
        if fixture.kind != wanted:
            raise AssistantError(
                f"The fixture {fixture_name} holds {fixture.kind} "
                f"#{fixture.number}, but {arguments.mode} reads {wanted}s."
            )
        if arguments.issue not in {None, fixture.number}:
            raise AssistantError(
                f"The fixture {fixture_name} holds {fixture.kind} #{fixture.number}, "
                f"not #{arguments.issue}."
            )
        arguments.issue = fixture.number
        github.use_fixture(fixture)
        command(
            "notice",
            f"{fixture.kind.capitalize()} #{fixture.number} comes from the fixture "
            f"{fixture_name}; nothing is written.",
        )
    if arguments.command in {"context", "apply"} and not (
        arguments.issue and arguments.mode
    ):
        raise AssistantError(f"{arguments.command} needs an issue and a mode.")
    if arguments.command == "context":
        return context_command(github, config, arguments, reading)
    if arguments.command == "attachments":
        token = os.environ.get("GH_TOKEN", "")
        count = attachments_command(
            github,
            arguments.issue,
            config.root,
            token,
            opens_images(config),
            reading,
            event_comment(arguments.issue),
        )
        output("count", str(count))
        return 0
    if arguments.command == "event":
        return event_command(run, github, config, reading)
    if arguments.command == "apply":
        return apply_command(run, github, config, arguments)
    if arguments.command == "sweep":
        return sweep_command(run, github, config, reading)
    run.title = "Labels"
    summary(run.title, sync_labels(github, config), run.dry_run, github.previews)
    return 0


def decision_reader(github: GitHub, reading: str) -> TextReader:
    """A reader of the texts of what the assistant decides by itself, with the
    limits of its renderings for one command."""
    return TextReader(github.repository, reading, DECISION_RENDERING_LIMITS)


def event_command(
    run: CommandRun, github: GitHub, config: Config, reading: str = READING_CLEANED
) -> int:
    name = os.environ["GITHUB_EVENT_NAME"]
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text("utf-8"))
    # The person who started the run, or who ran it again; else its sender.
    actor = os.environ.get("GITHUB_TRIGGERING_ACTOR") or None
    given = os.environ.get(BACKLOG_VARIABLE, "").strip() or "0"
    if not given.isdecimal():
        raise AssistantError(f"{BACKLOG_VARIABLE} is no issue number: {given!r}.")
    reader = decision_reader(github, reading)
    plan = handle_event(github, name, payload, config, actor, int(given), reader)
    reader.notice()
    output("issue", str(plan.issue or ""))
    output("mode", plan.mode)
    if plan.issue and plan.mode not in {"none", *DISCUSSION_MODES}:
        found = may_have_attachments(github, plan.issue)
        output("attachments", str(found).lower())
    run.title = f"Issue assistant: #{plan.issue}, next task {plan.mode}"
    if isinstance(plan, BacklogPlan):
        run.title = f"Issue assistant: the {BACKLOG}"
        # The issues for the matrix of the calls that analyze them; none without
        # any, as GitHub runs no matrix of none.
        if plan.backlog:
            output("backlog", json.dumps(plan.backlog))
    summary(run.title, plan.notes + github.writes, run.dry_run, github.previews)
    return 0


def read_moment(given: str) -> datetime | None:
    """The moment at which `context` read the issue, from the output read-at of its
    job, where the AI ran: None for anything but a moment of the past."""
    if not re.fullmatch(r"\d{1,10}", given):
        return None
    read = datetime.fromtimestamp(int(given), UTC)
    return read if read <= datetime.now(UTC) else None


def apply_command(
    run: CommandRun, github: GitHub, config: Config, arguments: argparse.Namespace
) -> int:
    run.title = f"Issue assistant: {arguments.mode} of #{arguments.issue}"
    by_hand = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    # A run by hand of the discussions answers again, as one of an issue does only
    # with override. So does the discussion of a fixture, which no event chose and
    # which exists nowhere, whatever its category: as in the smoke test of the
    # Workflow test, in a repository whose settings name no category.
    discussion = arguments.mode in DISCUSSION_MODES
    overrider = "" if discussion else overrider_of(github, arguments.issue)
    # A call for an issue of the backlog posts the comment only when the maintainer
    # ticked the input comment.
    inputs = (run_event().get("inputs") or {}) if by_hand else {}
    backlog = None
    if inputs.get("mode") == BACKLOG and arguments.mode == "triage":
        backlog = BacklogRow(comment=ticked(inputs.get("comment")))
    done = apply_answer(
        github,
        arguments.mode,
        arguments.issue,
        os.environ.get("RESULT", ""),
        config,
        os.environ.get("GITHUB_SHA", "HEAD"),
        repeat=bool(overrider)
        or (discussion and (by_hand or github.fixture is not None))
        or asked_again(arguments.issue),
        engine=os.environ.get("ENGINE", ""),
        comment_id=event_comment(arguments.issue),
        backlog=backlog,
        read=read_moment(os.environ.get("READ_AT", "")),
        opened=opened_of(arguments.issue) if arguments.mode == "triage" else None,
    )
    if overrider:
        done.insert(0, f"Override of the one-comment rule by @{overrider}.")
    table = render_backlog_row(arguments.issue, backlog, config) if backlog else ""
    summary(run.title, done + github.writes, run.dry_run, github.previews, table)
    return 0


def sweep_command(
    run: CommandRun, github: GitHub, config: Config, reading: str = READING_CLEANED
) -> int:
    """The sweep, then the feedback and the digest, each with a reader of its own,
    so that a sweep that used up its limits leaves the digest its renderings."""
    run.title = "Issue lifecycle"
    now = datetime.now(UTC)
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    github.remember()
    reader = decision_reader(github, reading)
    digest_reader = decision_reader(github, reading)
    try:
        done = sweep(github, now, config.releases, config.lifecycle, reader)
    except SweepIncomplete as incomplete:
        reader.notice()
        command("error", f"{incomplete}; the next sweep tries again.")
        counted, sections = report(github, config, now, event, digest_reader)
        digest_reader.notice()
        summary(
            run.title,
            incomplete.done
            + [f"Failed: {failure}" for failure in incomplete.failed]
            + counted,
            run.dry_run,
            github.previews,
            sections,
        )
        return 1
    reader.notice()
    counted, sections = report(github, config, now, event, digest_reader)
    digest_reader.notice()
    summary(run.title, done + counted, run.dry_run, github.previews, sections)
    return 0
