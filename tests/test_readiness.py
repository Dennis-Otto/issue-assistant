"""What a repository needs on GitHub: every finding of `check --github`."""

import dataclasses
import io
import re
import sys
from pathlib import Path

import pytest

import issue_assistant as assistant
from support import REPOSITORY, described, run_main

ROOT = Path(__file__).resolve().parent.parent

READY, NOTE, FIX, UNKNOWN = "ready", "note", "fix", "unknown"
SETTINGS = f"https://github.com/{REPOSITORY}/settings"
ACTIVE = {"state": "active"}
ENVIRONMENT = "environments/issue-assistant"


def refusal(status=403, message="Must have admin rights to Repository."):
    return assistant.GitHubError(f"gh api: {message} (HTTP {status})", status=status)


class ReadyRepository(assistant.GitHub):
    """The settings of a repository that is ready, by their path; a test changes one,
    or takes it away, as GitHub answers 404 for what isn't there."""

    def __init__(self, config):
        super().__init__(REPOSITORY, dry_run=True)
        self.answers = {
            "": {"default_branch": "main", "has_issues": True, "has_discussions": True},
            "actions/permissions": {"enabled": True, "allowed_actions": "all"},
            ENVIRONMENT: {
                "deployment_branch_policy": {"custom_branch_policies": True},
                "protection_rules": [{"type": "branch_policy"}],
            },
            f"{ENVIRONMENT}/deployment-branch-policies": {
                "branch_policies": [{"name": "main", "type": "branch"}]
            },
            f"{ENVIRONMENT}/secrets": {"secrets": [{"name": "ANTHROPIC_API_KEY"}]},
            "actions/secrets": {"secrets": []},
            "actions/organization-secrets": {"secrets": []},
            "labels": [{"name": label.name} for label in config.labels],
            "private-vulnerability-reporting": {"enabled": True},
        }
        self.categories = ["Announcements", "Q&A"]
        for name in assistant.TEMPLATE_WORKFLOWS:
            self.answers[f"actions/workflows/{name}"] = ACTIVE
            self.answers[f"actions/workflows/{name}/runs"] = {"workflow_runs": []}

    def _gh(self, args, data=None, *, read=True):
        if args == ["api", "graphql", "--input", "-"]:
            assert "discussionCategories" in data["query"]
            nodes = [{"name": name} for name in self.categories]
            found = {"repository": {"discussionCategories": {"nodes": nodes}}}
            return {"data": found}
        assert args[0] == "api" and data is None and "--method" not in args, args
        described("GET", args[1])
        path = args[1].removeprefix(f"repos/{REPOSITORY}").lstrip("/")
        found = self.answers.get(path.partition("?")[0])
        if found is None:
            raise refusal(404, "Not Found")
        if isinstance(found, Exception):
            raise found
        return [found] if "--paginate" in args else found


@pytest.fixture
def github(config):
    return ReadyRepository(config)


def findings(github, config, *states):
    """The findings of the states, all but READY by default, without the one about the
    setting that GitHub tells no one."""
    states = states or (NOTE, FIX, UNKNOWN)
    return [
        (finding.state, finding.text)
        for finding in assistant.ready_findings(github, config)
        if finding.state in states and "tells no one" not in finding.text
    ]


def test_a_repository_that_is_ready_has_nothing_to_fix(github, config):
    config = dataclasses.replace(config, answer_categories=("Q&A",))
    assert findings(github, config) == []
    assert [text for _, text in findings(github, config, READY)] == [
        "Issues are turned on.",
        "Discussions are turned on.",
        "The categories that get answers are there.",
        "The policy of GitHub Actions lets the workflows run.",
        *(
            f".github/workflows/{name} is turned on."
            for name in assistant.TEMPLATE_WORKFLOWS
        ),
        "The environment issue-assistant is for the branch main alone.",
        "The environment issue-assistant has the secret of Claude, ANTHROPIC_API_KEY. "
        "Whether it still works, only a run tells.",
        "The labels of .github/labels.toml are there.",
    ]
    # The one setting that has no API is named, but where nothing waits for a release.
    last = assistant.ready_findings(github, config)[-1]
    assert last.state == NOTE and "Auto-close issues with merged linked" in last.text
    without = dataclasses.replace(config, releases=False)
    assert "tells no one" not in assistant.ready_findings(github, without)[-1].text


def test_the_features_that_the_assistant_needs_are_turned_on(github, config):
    github.answers[""] = {"default_branch": "main", "archived": True}
    where = f"under Settings > General > Features, {SETTINGS}"
    assert findings(github, config)[:2] == [
        (FIX, "The repository is archived, so none of its workflows runs."),
        (FIX, f"Issues are turned off: turn them on {where}."),
    ]
    # GitHub names no category then, and the repository needs only one line of it.
    github.categories = []
    config = dataclasses.replace(config, answer_categories=("Q&A", "Help"))
    assert findings(github, config)[2:] == [
        (
            FIX,
            "Discussions are turned off, while [discussions] answer_categories names Q&A, "
            f"Help: turn them on {where}, or name none.",
        )
    ]


def test_a_category_that_gets_answers_is_one_of_the_repository(github, config):
    """GitHub names categories in any case; a misspelt one got no answer for good."""
    config = dataclasses.replace(config, answer_categories=("q&a ", "Help", "Idea"))
    assert findings(github, config) == [
        (
            FIX,
            "[discussions] answer_categories names what is no category on GitHub, "
            "Help, Idea, so nobody gets an answer there. The repository has "
            "Announcements, Q&A: correct the name in "
            ".github/issue-assistant/config.toml, or add the category on "
            f"https://github.com/{REPOSITORY}/discussions/categories.",
        )
    ]


OWN = "Dennis-Otto/issue-assistant/.github/workflows/*@*"
OTHERS = ["step-security/harden-runner@*", "anthropics/claude-code-action@*"]


@pytest.mark.parametrize(
    ("policy", "missing"),
    [
        ({"allowed_actions": "local_only"}, [OWN, *OTHERS]),
        ({"patterns_allowed": []}, [OWN, *OTHERS]),
        ({}, [OWN, *OTHERS]),
        ({"patterns_allowed": [OWN]}, OTHERS),
        # The verified creators, whom GitHub doesn't name here.
        ({"patterns_allowed": [], "verified_allowed": True}, [OWN]),
        # As people write a pattern: an owner, a tag, and in any case.
        ({"patterns_allowed": ["dennis-otto/*", *OTHERS]}, []),
        ({"patterns_allowed": [OWN, "Step-Security/*", "anthropics/*@v1"]}, []),
        ({"patterns_allowed": ["*"]}, []),
        # The action alone isn't its workflows, and one of these isn't all.
        ({"patterns_allowed": ["Dennis-Otto/issue-assistant@*", *OTHERS]}, [OWN]),
        ({"patterns_allowed": [OWN.replace("*@", "reusable-labels.yml@")]}, None),
    ],
)
def test_the_policy_of_the_actions_lets_the_workflows_run(
    github, config, policy, missing
):
    missing = [OWN, *OTHERS] if missing is None else missing
    github.answers["actions/permissions"] = {
        "enabled": True,
        "allowed_actions": policy.pop("allowed_actions", "selected"),
    }
    github.answers["actions/permissions/selected-actions"] = policy
    expected = (
        "The policy of GitHub Actions refuses what the workflows run: allow "
        f"{', '.join(missing)} under Settings > Actions > General, {SETTINGS}/actions, "
        "or ask the owner of the organization to."
    )
    assert findings(github, config) == ([(FIX, expected)] if missing else [])


def test_actions_that_are_turned_off_are_named(github, config):
    github.answers["actions/permissions"] = {"enabled": False}
    assert findings(github, config) == [
        (
            FIX,
            "GitHub Actions is turned off: turn it on under Settings > Actions > "
            f"General, {SETTINGS}/actions.",
        )
    ]


def test_an_engine_without_an_action_needs_none_allowed(github, config):
    github.answers["actions/permissions"] = {
        "enabled": True,
        "allowed_actions": "local_only",
    }
    config = dataclasses.replace(config, engine="gemini")
    ((_, text), *_) = findings(github, config)
    assert f"allow {OWN}, {OTHERS[0]} under" in text


def test_the_names_of_the_actions_are_those_that_the_workflows_run():
    """A new action of the reusable workflows, or another for an engine, comes with its
    name in readiness.py or ENGINES: a policy that refuses it would go unnamed."""
    used = set()
    for path in (ROOT / ".github" / "workflows").glob("reusable-*.yml"):
        used |= set(re.findall(r"uses: ([^@\s.][^@\s]*)@", path.read_text("utf-8")))
    assert {name for name in used if not name.startswith("actions/")} == {
        assistant.HARDEN_RUNNER,
        *(engine.action for engine in assistant.ENGINES.values() if engine.action),
    }


def test_each_workflow_is_there_turned_on_and_passed(github, config):
    path = "actions/workflows"
    del github.answers[f"{path}/issue-assistant.yml"]
    github.answers[f"{path}/issue-lifecycle.yml"] = {"state": "disabled_inactivity"}
    github.answers[f"{path}/labels.yml"] = {"state": "disabled_manually"}
    run = {"conclusion": "startup_failure", "html_url": "https://github.com/run/1"}
    github.answers[f"{path}/findings.yml/runs"] = {"workflow_runs": [run]}
    folder = ".github/workflows"
    absent = (
        FIX,
        f"{folder}/issue-assistant.yml isn't on the default branch yet: commit what "
        "install wrote, and push or merge it.",
    )
    assert findings(github, config) == [
        (
            FIX,
            f"{folder}/issue-lifecycle.yml is turned off, as GitHub does with a "
            "schedule after 60 days without a commit: gh workflow enable "
            f"issue-lifecycle.yml --repo {REPOSITORY}",
        ),
        (
            FIX,
            f"{folder}/labels.yml is turned off: gh workflow enable labels.yml --repo "
            f"{REPOSITORY}",
        ),
        (NOTE, "The last run of findings.yml failed: https://github.com/run/1"),
        absent,
    ]
    # A run that a newer one replaced says nothing, and neither does no run at all.
    run["conclusion"] = "cancelled"
    assert (READY, f"{folder}/findings.yml is turned on.") in findings(
        github, config, READY
    )


def test_the_workflows_that_are_not_there_yet_come_in_one_line(github, config):
    """Right after install, mostly all of them: one commit brings them."""
    needed = assistant.needed_workflows(config)
    for name in needed:
        del github.answers[f"actions/workflows/{name}"]
    assert findings(github, config) == [
        (
            FIX,
            f"{', '.join(needed)} of .github/workflows aren't on the default branch "
            "yet: commit what install wrote, and push or merge it.",
        )
    ]


def test_the_environment_is_for_the_default_branch_and_holds_no_run_up(github, config):
    where = f"under Settings > Environments, {SETTINGS}/environments."
    environment = github.answers[ENVIRONMENT]
    policies = github.answers[f"{ENVIRONMENT}/deployment-branch-policies"]
    policies["branch_policies"] = [{"name": "trunk"}]
    assert findings(github, config) == [
        (
            FIX,
            "The environment issue-assistant isn't for the default branch main, on "
            f"which the AI runs: add it {where}",
        )
    ]

    def for_whom(who):
        return (
            NOTE,
            f"The environment issue-assistant is for {who}, whose workflows can read "
            f"the engine's secret: limit it to main {where}",
        )

    policies["branch_policies"] = [{"name": "main"}, {"name": "dev/*"}]
    assert findings(github, config) == [for_whom("main, dev/*")]
    environment["deployment_branch_policy"] = {"protected_branches": True}
    assert findings(github, config) == [for_whom("every protected branch")]
    environment["deployment_branch_policy"] = None
    environment["protection_rules"] = [
        {"type": "required_reviewers"},
        {"type": "wait_timer", "wait_timer": 30},
    ]
    assert findings(github, config) == [
        for_whom("every branch"),
        (
            FIX,
            "The environment issue-assistant requires reviewers, so every analysis "
            f"waits for one: remove them {where}",
        ),
        (
            NOTE,
            "The environment issue-assistant has every analysis wait for 30 minutes: "
            f"remove the wait timer {where}",
        ),
    ]
    del github.answers[ENVIRONMENT], github.answers[f"{ENVIRONMENT}/secrets"]
    assert findings(github, config)[0] == (
        FIX,
        "The environment issue-assistant, which holds the engine's secret, isn't "
        "there: run install --setup, which creates it and asks for the secret.",
    )


def test_the_secret_is_where_only_the_default_branch_reads_it(github, config):
    """Only its name is asked for. A secret of another engine, or in another place,
    is no secret of this one."""
    setting = f"--env issue-assistant --repo {REPOSITORY}"
    claude = f"gh secret set CLAUDE_CODE_OAUTH_TOKEN {setting}"
    missing = (
        FIX,
        "The secret of Claude is missing, so the AI doesn't start: "
        f"{claude}, or ANTHROPIC_API_KEY instead",
    )
    secrets = github.answers[f"{ENVIRONMENT}/secrets"]
    secrets["secrets"] = [{"name": "OPENAI_API_KEY"}]
    assert findings(github, config) == [missing]
    codex = dataclasses.replace(config, engine="codex")
    assert findings(github, codex) == []
    secrets["secrets"] = []
    assert findings(github, codex) == [
        (
            FIX,
            "The secret of Codex is missing, so the AI doesn't start: gh secret set "
            f"OPENAI_API_KEY {setting}",
        )
    ]
    for path, owner in (
        ("actions/organization-secrets", "organization"),
        ("actions/secrets", "repository"),
    ):
        github.answers[path] = {"secrets": [{"name": "ANTHROPIC_API_KEY"}]}
        assert findings(github, config) == [
            (
                NOTE,
                f"ANTHROPIC_API_KEY is a secret of the {owner}, which a workflow on "
                "any branch can read: set it in the environment, and delete it there: "
                f"{claude}",
            )
        ]


def test_a_variable_that_stops_the_ai_or_names_another_runner_is_named(github, config):
    variables = "actions/variables/ISSUE_ASSISTANT_AI"
    github.answers[variables] = {"value": "on"}
    assert findings(github, config) == []
    github.answers[variables] = {"value": "off"}
    github.answers[f"{variables}_RUNNER"] = {"value": "ubuntu-24.04"}
    assert findings(github, config) == [
        (
            NOTE,
            "The variable ISSUE_ASSISTANT_AI is off, so the AI doesn't start: gh "
            f"variable delete ISSUE_ASSISTANT_AI --repo {REPOSITORY}",
        ),
        (NOTE, assistant.runner_trade_off("ubuntu-24.04")),
    ]
    github.answers[f"{variables}_RUNNER"] = {"value": "self-hosted"}
    assert findings(github, config)[1:] == [
        (FIX, *assistant.runner_problems("self-hosted"))
    ]


def test_the_labels_that_are_missing_are_named(github, config):
    first, *others = config.labels
    github.answers["labels"] = [{"name": label.name.upper()} for label in others]
    assert findings(github, config) == [
        (
            FIX,
            f"Labels of .github/labels.toml are missing, {first.name}: with "
            "labels.yml on the default branch, gh workflow run labels.yml --repo "
            f"{REPOSITORY} creates them",
        )
    ]


def test_the_chooser_links_a_private_report_that_is_turned_on(github, config, root):
    chooser = root / assistant.CHOOSER
    chooser.write_text("blank_issues_enabled: false\n", encoding="utf-8")
    github.answers["private-vulnerability-reporting"] = {"enabled": False}
    assert findings(github, config) == []
    chooser.write_text(
        f"url: https://github.com/{REPOSITORY}/security/advisories/new\n",
        encoding="utf-8",
    )
    assert findings(github, config) == [
        (
            FIX,
            ".github/ISSUE_TEMPLATE/config.yml links a private report of a "
            "vulnerability, which is turned off: turn it on under Settings > Advanced "
            f"Security, {SETTINGS}/security_analysis.",
        )
    ]
    github.answers["private-vulnerability-reporting"] = {"enabled": True}
    assert (READY, "Vulnerabilities can be reported privately.") in findings(
        github, config, READY
    )


def test_what_github_refuses_to_tell_ends_no_other_part(github, config, root):
    """The login of a maintainer without the role admin reads no secret and no policy,
    and a failure of GitHub in one part leaves the others."""
    chooser = root / assistant.CHOOSER
    chooser.write_text("/security/advisories/new", encoding="utf-8")
    for path in (
        "actions/permissions",
        ENVIRONMENT,
        f"{ENVIRONMENT}/secrets",
        "actions/variables/ISSUE_ASSISTANT_AI",
        "private-vulnerability-reporting",
    ):
        github.answers[path] = refusal()
    del github.answers["labels"]
    github.answers["actions/workflows/issue-assistant.yml"] = refusal(502, "Bad")
    admin = "your login may not read it, which takes the role admin"
    assert findings(github, config) == [
        (UNKNOWN, f"Not checked, {what}: {why}.")
        for what, why in (
            ("the policy of GitHub Actions", admin),
            ("the workflows", "gh api: Bad (HTTP 502)"),
            ("the environment", admin),
            ("the secret of the engine", admin),
            ("the variables", admin),
            ("the labels", admin),
            ("the private reporting of vulnerabilities", admin),
        )
    ]


def test_a_repository_that_github_doesn_t_show_ends_the_check(github, config):
    del github.answers[""]
    with pytest.raises(assistant.GitHubError, match="Not Found"):
        assistant.ready_findings(github, config)


def test_the_command_lists_what_there_is_to_fix_first(
    monkeypatch, tmp_path, root, github, capsys
):
    """On a computer each finding once, in one list and as it is, also where Python
    can't tell that it writes to a terminal; in a runner also as annotations."""
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/bin/{name}")

    def run(actions="false"):
        (tmp_path / "summary").unlink(missing_ok=True)
        argv = ("check", "--github")
        env = {"GITHUB_ACTIONS": actions}
        code, _, summary = run_main(monkeypatch, tmp_path, root, github, *argv, **env)
        head, *lines = summary.rstrip("\n").split("\n- ")
        assert head == f"### Issue assistant set-up of {REPOSITORY}\n"
        states = [line.partition(":")[0] for line in lines]
        assert states == sorted(states, key=[FIX, UNKNOWN, NOTE, READY].index)
        out, stopped, _ = capsys.readouterr().out.partition("::stop-commands::")
        assert bool(stopped) == (actions == "true")
        return code, lines, out if stopped else out.removeprefix(summary)

    # A warning of the checkout, here of a host of another engine, is in the list too.
    with (root / assistant.FIREWALL).open("a", encoding="utf-8") as policy:
        policy.write("  - api.openai.com\n")
    code, lines, out = run()
    assert (code, out) == (0, "") and "ready: Issues are turned on." in lines
    assert not [line for line in lines if line.startswith(("fix", "unknown"))]
    assert any("api.openai.com (Codex)" in line for line in lines)
    code, lines, out = run("true")
    assert code == 0 and "::notice::GitHub tells no one" in out
    assert "::notice::.github/egress-firewall.yaml still lets" in out
    assert "is turned on" not in out
    # What GitHub refuses to tell fails nothing; what it lacks does, as in the files.
    github.answers[f"{ENVIRONMENT}/secrets"] = refusal()
    code, lines, out = run("true")
    assert code == 0 and lines[0].startswith("unknown: Not checked, the secret of")
    assert out.startswith("::warning::Not checked, the secret of the engine")
    github.answers[f"{ENVIRONMENT}/secrets"] = {"secrets": []}
    code, lines, out = run("true")
    assert code == 1 and lines[0].startswith("fix: The secret of Claude is missing")
    assert out.startswith("::error::The secret of Claude is missing")
    github.answers[f"{ENVIRONMENT}/secrets"] = {
        "secrets": [{"name": "ANTHROPIC_API_KEY"}]
    }
    (root / assistant.FIREWALL).unlink()
    code, lines, _ = run()
    assert code == 1 and lines[0].startswith("fix: .github/egress-firewall.yaml is")


def test_a_repository_that_github_doesn_t_show_stops_the_command_in_plain_text(
    monkeypatch, tmp_path, root, github, capsys
):
    del github.answers[""]
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/bin/{name}")
    argv, env = ("check", "--github"), {"GITHUB_ACTIONS": "false"}
    code, _, summary = run_main(monkeypatch, tmp_path, root, github, *argv, **env)
    error, _, rest = capsys.readouterr().out.partition("\n")
    assert code == 1 and rest == summary and "Stopped: GitHub failed" in summary
    assert error.startswith("error: GitHub failed, so the run stopped: gh api: Not")


def test_the_command_finds_the_repository_and_needs_gh(
    monkeypatch, tmp_path, root, github, capsys
):
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    monkeypatch.setattr(assistant.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(
        assistant.cli, "repository_of_checkout", lambda root: REPOSITORY
    )
    argv, env = ("check", "--github"), {"GH_REPO": "", "GITHUB_REPOSITORY": ""}
    code, _, summary = run_main(monkeypatch, tmp_path, root, github, *argv, **env)
    assert code == 0 and f"set-up of {REPOSITORY}" in summary
    monkeypatch.setattr(assistant.shutil, "which", lambda name: None)
    code, _, _ = run_main(monkeypatch, tmp_path, root, github, "check", "--github")
    assert code == 1
    assert capsys.readouterr().out.splitlines()[-1] == (
        "::error::--github needs the GitHub CLI, gh: https://cli.github.com"
    )
