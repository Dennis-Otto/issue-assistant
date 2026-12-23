"""What a repository needs on GitHub itself: everything that `check --github` reports.

`check` alone reads the checkout, so that it runs in any CI. What keeps the AI from
starting is as often on GitHub: a secret that isn't there, a workflow that GitHub
turned off, an action that the policy of an organization refuses. This module only
reads, and it asks GitHub for the names of secrets, never for a value.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any

from .constants import ACTION, RUNNER_VARIABLE
from .engines import ENGINES, engine_named
from .errors import GitHubError
from .github import GitHub
from .installation import (
    ENVIRONMENT,
    PRIVATE_REPORT,
    REUSABLE_PREFIX,
    chooser_links,
)
from .paths import (
    CHOOSER,
    DISCUSSION_WORKFLOW,
    LABELS_FILE,
    SETTINGS,
    TEMPLATE_WORKFLOWS,
    WORKFLOWS,
)
from .settings import Config
from .setup_check import runner_problems, runner_trade_off

# What a finding means, in the order in which `check --github` lists them: a thing that
# keeps the assistant from its work; one that GitHub didn't tell; one that works, but
# that the maintainers should know; and one that is as it should be.
STATES = FIX, UNKNOWN, NOTE, READY = "fix", "unknown", "note", "ready"
# The variable of a repository that turns the AI off.
AI_VARIABLE = "ISSUE_ASSISTANT_AI"
# The action that the workflows run besides GitHub's own and that of the engine.
HARDEN_RUNNER = "step-security/harden-runner"
# The conclusions of a run of a workflow that failed.
FAILED_RUNS = frozenset({"failure", "startup_failure", "timed_out"})
# What GitHub answers to a login that may not read a setting of the repository.
NOT_ALLOWED = frozenset({401, 403})


@dataclass(frozen=True)
class Finding:
    """One thing that the readiness looked at: its state, and what it is, with the way
    to fix it."""

    state: str
    text: str


def settings_page(github: GitHub, path: str = "") -> str:
    return f"https://github.com/{github.repository}/settings{path}"


def needed_workflows(config: Config) -> list[str]:
    """The workflows that the repository needs: that of the discussions only while a
    category gets answers."""
    return [
        name
        for name in TEMPLATE_WORKFLOWS
        if name != DISCUSSION_WORKFLOW or config.answer_categories
    ]


def repository_findings(github: GitHub, config: Config) -> Iterator[Finding]:
    """The repository takes issues, and discussions where they get answers."""
    about = github.about()
    if about.get("archived"):
        yield Finding(FIX, "The repository is archived, so none of its workflows runs.")
    features = f"Settings > General > Features, {settings_page(github)}"
    if about.get("has_issues"):
        yield Finding(READY, "Issues are turned on.")
    else:
        yield Finding(FIX, f"Issues are turned off: turn them on under {features}.")
    if not config.answer_categories:
        return
    if about.get("has_discussions"):
        yield Finding(READY, "Discussions are turned on.")
    else:
        yield Finding(
            FIX,
            "Discussions are turned off, while [discussions] answer_categories names "
            f"{', '.join(config.answer_categories)}: turn them on under {features}, "
            "or name none.",
        )


def categories_of(github: GitHub) -> list[str]:
    """The names of the categories of the repository's Discussions; none while these
    are turned off."""
    data = github.graphql(
        """
        query($owner: String!, $name: String!) {
          repository(owner: $owner, name: $name) {
            discussionCategories(first: 100) { nodes { name } }
          }
        }
        """,
        {"owner": github.owner, "name": github.name},
    )
    return [
        node["name"] for node in data["repository"]["discussionCategories"]["nodes"]
    ]


def category_findings(github: GitHub, config: Config) -> Iterator[Finding]:
    """Each category of [discussions] answer_categories is on GitHub: a discussion in
    any other gets no answer, and nothing says why."""
    there = categories_of(github) if config.answer_categories else []
    if not there:
        return
    known = {name.strip().casefold() for name in there}
    missing = [
        name
        for name in config.answer_categories
        if name.strip().casefold() not in known
    ]
    if missing:
        yield Finding(
            FIX,
            "[discussions] answer_categories names what is no category on GitHub, "
            f"{', '.join(missing)}, so nobody gets an answer there. The repository has "
            f"{', '.join(there)}: correct the name in {SETTINGS / 'config.toml'}, or "
            f"add the category on https://github.com/{github.repository}/discussions/"
            "categories.",
        )
    else:
        yield Finding(READY, "The categories that get answers are there.")


def policy_findings(github: GitHub, config: Config) -> Iterator[Finding]:
    """GitHub Actions runs in the repository, and its policy lets the reusable
    workflows of the assistant and the actions that they run through."""
    where = f"Settings > Actions > General, {settings_page(github, '/actions')}"
    policy = github.rest("actions/permissions")
    if not policy.get("enabled"):
        yield Finding(FIX, f"GitHub Actions is turned off: turn it on under {where}.")
        return
    allowed = policy.get("allowed_actions", "all")
    # What each workflow calls, a workflow of the assistant, and the actions in these.
    own = [
        f"{ACTION}/{WORKFLOWS}/{REUSABLE_PREFIX}{name}"
        for name in needed_workflows(config)
    ]
    engine = ENGINES[engine_named(config.engine)]
    needed = [*own, HARDEN_RUNNER, *([engine.action] if engine.action else [])]
    if allowed == "all":
        needed = []
    elif allowed == "selected":
        selected = github.rest("actions/permissions/selected-actions")
        # GitHub knows whose creators it verified, and doesn't tell here.
        if selected.get("verified_allowed"):
            needed = own
        patterns = [
            str(pattern).lower().partition("@")[0]
            for pattern in selected.get("patterns_allowed") or []
        ]
        needed = [
            name
            for name in needed
            if not any(fnmatchcase(name.lower(), pattern) for pattern in patterns)
        ]
    if needed:
        missing = dict.fromkeys(
            f"{ACTION}/{WORKFLOWS}/*@*" if name in own else f"{name}@*"
            for name in needed
        )
        yield Finding(
            FIX,
            "The policy of GitHub Actions refuses what the workflows run: allow "
            f"{', '.join(missing)} under {where}, or ask the owner of the "
            "organization to.",
        )
    else:
        yield Finding(READY, "The policy of GitHub Actions lets the workflows run.")


def workflow_findings(github: GitHub, config: Config) -> Iterator[Finding]:
    """Each workflow is on the default branch and turned on, and its last run passed.
    Those that aren't there yet, mostly all of them right after install, come in one
    finding, as one commit brings them."""
    absent = []
    for name in needed_workflows(config):
        try:
            workflow = github.rest(f"actions/workflows/{name}")
        except GitHubError as error:
            if not error.missing():
                raise
            absent.append(name)
            continue
        state = str(workflow.get("state"))
        if state != "active":
            why = (
                ", as GitHub does with a schedule after 60 days without a commit"
                if state == "disabled_inactivity"
                else ""
            )
            yield Finding(
                FIX,
                f"{WORKFLOWS / name} is turned off{why}: gh workflow enable {name} "
                f"--repo {github.repository}",
            )
            continue
        found = github.rest(
            f"actions/workflows/{name}/runs?status=completed&per_page=1"
        )
        runs = found.get("workflow_runs") or []
        if runs and runs[0].get("conclusion") in FAILED_RUNS:
            yield Finding(
                NOTE, f"The last run of {name} failed: {runs[0].get('html_url')}"
            )
        else:
            yield Finding(READY, f"{WORKFLOWS / name} is turned on.")
    if absent:
        which = (
            f"{WORKFLOWS / absent[0]} isn't"
            if len(absent) == 1
            else f"{', '.join(absent)} of {WORKFLOWS} aren't"
        )
        yield Finding(
            FIX,
            f"{which} on the default branch yet: commit what install wrote, and push "
            "or merge it.",
        )


def environment_findings(github: GitHub, _: Config) -> Iterator[Finding]:
    """The environment of the engine's secret is there, for the default branch alone,
    and holds no run up."""
    where = f"Settings > Environments, {settings_page(github, '/environments')}"
    path = f"environments/{ENVIRONMENT}"
    try:
        environment = github.rest(path)
    except GitHubError as error:
        if not error.missing():
            raise
        yield Finding(
            FIX,
            f"The environment {ENVIRONMENT}, which holds the engine's secret, isn't "
            "there: run install --setup, which creates it and asks for the secret.",
        )
        return
    branch = github.default_branch()
    policy = environment.get("deployment_branch_policy") or {}
    names: list[str] = []
    if policy.get("custom_branch_policies"):
        found = github.rest(f"{path}/deployment-branch-policies?per_page=100")
        names = [str(item.get("name")) for item in found.get("branch_policies") or []]
    if names == [branch]:
        yield Finding(
            READY, f"The environment {ENVIRONMENT} is for the branch {branch} alone."
        )
    elif policy.get("custom_branch_policies") and branch not in names:
        yield Finding(
            FIX,
            f"The environment {ENVIRONMENT} isn't for the default branch {branch}, on "
            f"which the AI runs: add it under {where}.",
        )
    else:
        protected = "every protected branch" if policy else "every branch"
        who = ", ".join(names) or protected
        yield Finding(
            NOTE,
            f"The environment {ENVIRONMENT} is for {who}, whose workflows can read the "
            f"engine's secret: limit it to {branch} under {where}.",
        )
    rules = {
        rule.get("type"): rule for rule in environment.get("protection_rules") or []
    }
    if "required_reviewers" in rules:
        yield Finding(
            FIX,
            f"The environment {ENVIRONMENT} requires reviewers, so every analysis waits "
            f"for one: remove them under {where}.",
        )
    if minutes := (rules.get("wait_timer") or {}).get("wait_timer"):
        yield Finding(
            NOTE,
            f"The environment {ENVIRONMENT} has every analysis wait for {minutes} "
            f"minutes: remove the wait timer under {where}.",
        )


def names_of(secrets: Callable[[], Any]) -> set[str]:
    """The names of the secrets that GitHub lists; none where their place, such as the
    environment, isn't there."""
    try:
        found = secrets()
    except GitHubError as error:
        if not error.missing():
            raise
        return set()
    return {str(item.get("name")) for item in found.get("secrets") or []}


def secret_findings(github: GitHub, config: Config) -> Iterator[Finding]:
    """The secret of the engine is in the environment, where no other branch's workflow
    can read it."""
    engine = ENGINES[engine_named(config.engine)]
    wanted = set(engine.credentials)
    setting = (
        f"gh secret set {engine.credentials[0]} --env {ENVIRONMENT} "
        f"--repo {github.repository}"
    )
    if held := wanted & names_of(
        lambda: github.rest(f"environments/{ENVIRONMENT}/secrets?per_page=100")
    ):
        yield Finding(
            READY,
            f"The environment {ENVIRONMENT} has the secret of {engine.name}, "
            f"{', '.join(sorted(held))}. Whether it still works, only a run tells.",
        )
        return
    others: tuple[tuple[str, Callable[[], Any]], ...] = (
        ("repository", lambda: github.rest("actions/secrets?per_page=100")),
        (
            "organization",
            lambda: github.rest("actions/organization-secrets?per_page=100"),
        ),
    )
    for owner, secrets in others:
        if held := wanted & names_of(secrets):
            yield Finding(
                NOTE,
                f"{', '.join(sorted(held))} is a secret of the {owner}, which a "
                "workflow on any branch can read: set it in the environment, and "
                f"delete it there: {setting}",
            )
            return
    yield Finding(
        FIX,
        f"The secret of {engine.name} is missing, so the AI doesn't start: {setting}"
        + "".join(f", or {name} instead" for name in engine.credentials[1:]),
    )


def variable_of(github: GitHub, name: str) -> str:
    """The value of a variable of the repository; empty for one that isn't there."""
    try:
        return str(github.rest(f"actions/variables/{name}").get("value") or "")
    except GitHubError as error:
        if not error.missing():
            raise
        return ""


def variable_findings(github: GitHub, _: Config) -> Iterator[Finding]:
    """No variable turns the AI off, or names a runner where nothing would block it."""
    if variable_of(github, AI_VARIABLE) == "off":
        yield Finding(
            NOTE,
            f"The variable {AI_VARIABLE} is off, so the AI doesn't start: gh variable "
            f"delete {AI_VARIABLE} --repo {github.repository}",
        )
    if runner := variable_of(github, RUNNER_VARIABLE):
        problems = runner_problems(runner)
        yield from (Finding(FIX, problem) for problem in problems)
        if not problems:
            yield Finding(NOTE, runner_trade_off(runner))


def label_findings(github: GitHub, config: Config) -> Iterator[Finding]:
    """The labels of labels.toml are there, which GitHub knows in any case."""
    there = {str(label["name"]).casefold() for label in github.labels()}
    missing = [
        label.name for label in config.labels if label.name.casefold() not in there
    ]
    if missing:
        yield Finding(
            FIX,
            f"Labels of {LABELS_FILE} are missing, {', '.join(missing)}: with "
            "labels.yml on the default branch, gh workflow run labels.yml --repo "
            f"{github.repository} creates them",
        )
    else:
        yield Finding(READY, f"The labels of {LABELS_FILE} are there.")


def report_findings(github: GitHub, config: Config) -> Iterator[Finding]:
    """The link of the chooser to the private report of a vulnerability leads there."""
    if not chooser_links(config, PRIVATE_REPORT):
        return
    if github.rest("private-vulnerability-reporting").get("enabled"):
        yield Finding(READY, "Vulnerabilities can be reported privately.")
    else:
        yield Finding(
            FIX,
            f"{CHOOSER} links a private report of a vulnerability, which is turned "
            "off: turn it on under Settings > Advanced Security, "
            f"{settings_page(github, '/security_analysis')}.",
        )


# The parts of the readiness, each with what it looks at, for one that GitHub refuses.
PARTS: tuple[tuple[str, Callable[[GitHub, Config], Iterator[Finding]]], ...] = (
    ("the categories of the discussions", category_findings),
    ("the policy of GitHub Actions", policy_findings),
    ("the workflows", workflow_findings),
    ("the environment", environment_findings),
    ("the secret of the engine", secret_findings),
    ("the variables", variable_findings),
    ("the labels", label_findings),
    ("the private reporting of vulnerabilities", report_findings),
)


def ready_findings(github: GitHub, config: Config) -> list[Finding]:
    """Everything that `check --github` looks at. A part that GitHub refuses to tell,
    mostly since the login may not manage the repository, is UNKNOWN and ends no
    other; a repository that GitHub doesn't show ends the command."""
    found = list(repository_findings(github, config))
    for what, part in PARTS:
        try:
            found += part(github, config)
        except GitHubError as error:
            why = (
                "your login may not read it, which takes the role admin"
                if error.status in NOT_ALLOWED or error.missing()
                else str(error)
            )
            found.append(Finding(UNKNOWN, f"Not checked, {what}: {why}."))
    if config.releases:
        found.append(
            Finding(
                NOTE,
                "GitHub tells no one whether merged pull requests close their issues: "
                "see that Auto-close issues with merged linked pull requests is clear "
                f"under Settings > General > Issues, {settings_page(github)}, so that "
                "a fixed issue stays open until its release.",
            )
        )
    return found
