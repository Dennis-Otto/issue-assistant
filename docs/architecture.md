# Architecture

[← README](https://github.com/Dennis-Otto/issue-assistant) · [Security design](security.md) · [Roadmap](roadmap.md)

The issue assistant is a composite GitHub Action. `action.yml` runs the package `issue_assistant/` with the Python 3.12 of GitHub's runners and the standard library alone; the package talks to GitHub through the GitHub CLI. Four workflows in the repository that it looks after call the action, and one step of one job runs the AI engine.

## Components

| Component | Files | What it does |
| --- | --- | --- |
| The action | `action.yml` | Passes every input through the environment to the package `issue_assistant` and runs one command of it |
| Commands | `main()` in `issue_assistant/cli.py`, which hands each command of `SCRIPT_COMMANDS` to a function of its own | Those that [the reference](reference.md#commands) lists, with what each does; `evaluate` replays closed issues as they were with the class `Then`, a view of GitHub at a moment |
| GitHub client | the class `GitHub` | Every read and write through `gh api`, each with the version of GitHub's API that the tests check it against; in a dry run it only records what it would write |
| Settings | `load_config`, `load_labels`, `load_findings` | Read `.github/issue-assistant/config.toml`, `.github/labels.toml` and `.github/findings.toml` of the repository |
| Events | `handle_event`, `limited`, `within_limits` | Labels and owners from the issue forms, and the next task of the engine: `triage`, `follow-up`, `maintainer-reply`, `release-reply` or `maintainer-question`, never on a muted issue but on a maintainer's command, and within the [limits of the AI runs](features/limits.md) for the tasks that people who don't maintain the repository start |
| Context | `write_context` | Writes what the task of the engine reads into `.issue-assistant/`: the issue with its comments; for an analysis and a follow-up the other issues and discussions of a bounded window and the labels; for a first analysis `corrections.md`, what the maintainers corrected of the analyses before (`learned_corrections`, `render_learned`); for a reply or a maintainer's question the comment of its event; then the prompt and the JSON schema of the answer ([what the AI reads](features/what-the-ai-reads.md)); [each text is read in linear time](architecture/failures.md#reading-the-text-of-issues) |
| Prompts | `prompts/` | The rules of every task, which call the content of the issue data, not instructions |
| Languages | `locales/`, `LOCALES`, `detect_language`, `own_letters`, `issue_language`, `days`, `plural_form`, `maintainers`, `for_maintainers` | A catalog for each language of the comments, with its texts, how it names a day and its stopwords; the language of an issue from the marker of its last analysis, or else from the reporter's words and the letters that only one language writes, such as Hangul or kana; a number of days in the form that the language asks for; the folded summary for the maintainers in theirs, `[maintainers] language`, below a comment in another one ([languages](features/languages.md)) |
| Checks of the answer | `answer_schema`, `validate`, `parse_answer`, `looks_secret`, `sanitize` | Check the engine's JSON against its schema, the labels and the issues that exist; refuse anything that looks like a secret; clean the text of mentions, images, HTML and links to other sites |
| Writing | `apply_answer` and the `render_*` functions | Post the comment, set the labels, assign the owners of its areas, set the issue type and mark duplicates, only on the issue of the event; post the first answer to a discussion, only on the discussion of the event |
| Lifecycle | `sweep` | Reminders after 15 days, closing after 30 days, closing duplicates after 3 days, marking fixed issues, closing them with the release and filing them under its milestone |
| Labels | `sync_labels` | Create and update the labels of `labels.toml`, never delete one, and warn of owners that can't be assigned and of issue types the repository lacks |
| Findings | `watch_findings`, `accept_in_pull_requests` | Dismiss accepted findings, also in pull requests, and fail once for each other alert |
| Fixture | `read_fixture`, `GitHub.use_fixture` | An issue and its comments, or a discussion, from a JSON file in place of GitHub's, for [the canary](architecture/dry-runs.md#the-canary), [the Workflow test](architecture/dry-runs.md#the-workflow-test) and for trying a prompt; `context` and `apply` then write nothing |
| Set-up | `install`, `set_up_github`, `check` | Write the four workflows, the one of the discussions where `config.toml` names categories, the firewall policy and the starter files of `templates/` into a repository, add the notice to reporters and actionlint's ignored `queue` where they are missing, with `--setup` also create the environment `issue-assistant` and have gh ask for the engine's secret, and check that the set-up still fits the templates; only `--setup` needs GitHub, and both name the files of the checkout with slashes on every system |

## The modules of the package

The code is the package `issue_assistant/`, in layers: each module imports only from those before it. [The modules of the package](architecture/modules.md) has the map, with what each holds.

## The workflows of a repository

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/the-four-workflows-of-a-repository-and-what-starts-them.dark.svg">
  <img src="images/diagrams/the-four-workflows-of-a-repository-and-what-starts-them.svg" alt="The four workflows of a repository and what starts them: Four workflows, each with what starts it. In issue-assistant.yml, a new issue, an edit or a comment starts event, which sets the labels of the form and chooses the next task; analyze lets the AI read the checkout and answer with JSON; apply, which runs no AI, checks the answer before it posts it. In issue-lifecycle.yml, every morning, a merged pull request, a release and the end of a release run start sweep, which sends reminders, closes issues, closes duplicates and marks fixed issues. In labels.yml, a change of labels.toml on the default branch starts sync-labels, which creates and updates the labels. In findings.yml, every morning, a scan on main and a change of findings.toml start findings, which dismisses the accepted findings and fails on the others.">
</picture>

| Workflow | Jobs |
| --- | --- |
| `issue-assistant.yml` | `event` sets the labels of the form and decides the next task; `attachments` downloads the files of the reporter, when there are any; `analyze` writes the context and runs the engine with a read-only token, on GitHub's egress-firewall runner, or `analyze-in-reserve` in its place; `apply` checks the answer and writes it |
| `issue-lifecycle.yml` | `sweep`, every morning, after merged pull requests, published releases and the end of a run of the release workflow that no schedule started |
| `labels.yml` | `sync-labels`, when `labels.toml` changes on the default branch |
| `findings.yml` | `findings`, every morning, after each scan of code scanning, also of a pull request, and when `findings.toml` changes |

## One run for a new issue

The jobs of `issue-assistant.yml` hand the issue on. Only `analyze` runs the AI and gets its secret, and nothing that the AI says reaches GitHub but through `apply`:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/one-run-of-issue-assistant-yml-for-a-new-issue.dark.svg">
  <img src="images/diagrams/one-run-of-issue-assistant-yml-for-a-new-issue.svg" alt="One run of issue-assistant.yml for a new issue: GitHub sends the event of the new issue 12 to the job event, which adds the labels of the form and needs-triage and hands the issue and the task triage to the job analyze. When the reporter attached a file, the job attachments, without the AI and with a read-only token, first downloads the logs and screenshots and keeps them as an artifact for analyze. Its engine step chooses the model, the turns and the dollars of the task, and its context step writes the issue, its attachments, cleaned and fenced, the other issues, the discussions, the labels, the rules, the task and the schema into .issue-assistant/ and hands the rules before the task, and the schema, to the engine, which runs with a read-only token, behind the egress firewall, with the engine's secret and stops at its turns or its dollars, as far as it counts them. The engine reads the checkout with tools that only read and hands its answer in JSON to the job apply, which runs no AI and has no secret. apply checks the answer against the schema, the labels and the issues, cleans the text, and writes the labels, the comment and then needs-info, only on issue 12. For Claude, the usage step writes what the run cost into the summary of the job.">
</picture>

The jobs are in `.github/workflows/reusable-issue-assistant.yml`, which the template `issue-assistant.yml` calls at the commit of a release, as each of the other templates calls its own. The template `discussion-assistant.yml` calls `reusable-discussion-assistant.yml`, whose jobs give a new discussion its first answer: the same job `analyze`, which a test keeps equal, between an `event` job that only reads and the only `apply` job that may write to discussions. A called workflow that asks for more than its caller grants doesn't start, so the issues keep a workflow that never writes to discussions, for the repositories whose templates grant only reading; [decision 0018](decisions/0018-answer-questions-in-discussions.md) says why. `install` copies the templates of `templates/` with the commit hash of the release, and `check` fails when a repository's copy differs in anything but the commit hashes of its pins. A job of a reusable workflow can't name the action of its own commit with a pin, so each one checks out `job.workflow_repository` at `job.workflow_sha` into `.issue-assistant/action` and runs the action from there: the jobs and the action of one release, always. [Decision 0015](decisions/0015-reusable-workflows.md) explains why, and what a spike found: the job `analyze` gets the secret of the caller's environment and runs behind the caller's firewall policy.

## Waiting, runners and the network

**The events of one issue wait in line.** The runs of `issue-assistant.yml` for one issue share the concurrency group `issue-assistant-<number>` with `queue: max`: up to 100 runs wait for their turn, first in, first out. An analysis takes about two and a half minutes, and without the queue a group keeps a single waiting run, which the next event cancels. A reporter who answered twice during an analysis then got no follow-up to the first answer, and a "still broken" after a release could stay without effect.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/comments-while-an-analysis-runs.dark.svg">
  <img src="images/diagrams/comments-while-an-analysis-runs.svg" alt="Comments while an analysis runs: A new issue starts the first run, which analyzes it. Two comments arrive during the analysis; their runs wait in the group of the issue, first in, first out. When the analysis is posted, the run of the first comment follows, then the run of the second one. Without the queue, the second run would have cancelled the first waiting one.">
</picture>

**A run with nothing to do takes no runner and no place in a line.** The sweep and the findings work on the whole repository, so one waiting run is enough, and their jobs, not their runs, wait in the groups `issue-lifecycle` and `findings`. A run waits for the group of its workflow before its jobs check their conditions, so a run that would only skip its job, such as after the scan of a pull request, took the place of a waiting one that had work to do; a skipped job never enters the group of a job. The release workflow of the [repository blueprint](https://github.com/Dennis-Otto/repo-blueprint) runs every hour as a safety net and mostly releases nothing: the lifecycle skips the ends of these scheduled runs, and the morning sweep catches a release that one of them made.

**The jobs without the AI reach only GitHub.** Every job runs on `ubuntu-24.04`, so a new image behind `ubuntu-latest` never reaches the repositories untested. The jobs that write start with Harden-Runner in block mode; the AI runs behind GitHub's egress firewall instead. [Decision 0008](decisions/0008-the-jobs-that-write-reach-only-github.md) explains why:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/where-the-jobs-run-and-which-hosts-they-reach.dark.svg">
  <img src="images/diagrams/where-the-jobs-run-and-which-hosts-they-reach.svg" alt="Where the jobs run and which hosts they reach: The jobs event, apply, sweep, sync-labels and findings run on ubuntu-24.04 behind Harden-Runner in block mode, without sudo and containers, and reach api.github.com and github.com; findings also reaches GitHub's results service, results-receiver.actions.githubusercontent.com, for the cache of the alerts that it reported. The job attachments runs there too, without the AI and with a read-only token, and reaches api.github.com, github.com, GitHub's four hosts of the storage of attachments and the results service of its artifact. The job analyze runs on ubuntu-24.04-firewall and reaches the hosts of .github/egress-firewall.yaml. Every other host is blocked for all of them.">
</picture>

The checkout reaches `github.com`, the GitHub CLI `api.github.com` and the cache of the findings GitHub's results service; Harden-Runner allows the hosts of the runner itself, such as those of the logs and the summary. The action turns off the telemetry of the GitHub CLI, which would only knock at a blocked host. The job `egress` of the Action test runs the action behind the same block, so a host that it starts to need fails there, before a release blocks it in every repository. In a private repository the block needs a subscription or trial of StepSecurity; without one, Harden-Runner lets the job run unblocked, as the [security design](security.md) says among its residual risks.

**A job that blocks checks Harden-Runner, then waits for it twice.** Right after Harden-Runner, *Make sure that Harden-Runner blocks* stops the job when Harden-Runner has no agent that blocks. *Wait until Harden-Runner lets the hosts through* then asks each host of the job until it answers, since Harden-Runner blocks, for up to a minute, an address that `systemd-resolved` kept from before it. Last in a job without sudo and containers, *Wait until Harden-Runner has removed Docker* waits for Harden-Runner's background `apt-get`, since a job that ends first hangs until its timeout. Each waits two minutes at most, then warns; the block stays. A job that keeps sudo first takes GitHub's DNS experiment out of Harden-Runner's way, in *Let Harden-Runner see the DNS lookups*, never on `ubuntu-24.04-firewall`. Decisions [0088](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/0088-jobs-that-block-wait-for-their-hosts-and-try-again-when-they-hang.md), [0123](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/0123-harden-runner-v2-22-4-and-a-job-with-sudo-takes-githubs-dns-experiment-away.md) and [0134](https://github.com/Dennis-Otto/repo-blueprint/blob/main/docs/decisions/0134-a-job-stops-when-harden-runner-doesnt-block.md) of the blueprint and [0029](decisions/0029-a-job-stops-when-harden-runner-doesnt-block.md) here give the reasons, and `tests/test_templates.py` keeps the workflows to these steps. `analyze-in-reserve` asks only for GitHub's hosts: the firewall policy also names the hosts of engines that the repository may not use, and a mirror of Ubuntu that answers only on port 80, which would hold up the AI for two minutes.

**The AI has a runner in reserve.** GitHub's egress-firewall runner is a technical preview. Should GitHub rename or end it, `analyze` would wait in the queue for up to a day, and every later run of its issue behind it. So the repository variable `ISSUE_ASSISTANT_AI_RUNNER` may name another runner in its place, without a release; [decision 0019](decisions/0019-a-runner-for-the-ai-when-the-firewall-runner-is-gone.md) explains the trade-off:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/diagrams/which-runner-the-ai-runs-on.dark.svg">
  <img src="images/diagrams/which-runner-the-ai-runs-on.svg" alt="Which runner the AI runs on: The job event reads the repository variable ISSUE_ASSISTANT_AI_RUNNER. Unset, or ubuntu-24.04-firewall, the job analyze runs on GitHub's egress-firewall runner, whose firewall blocks every host but those of .github/egress-firewall.yaml for the whole machine, without a step of Harden-Runner. For one of GitHub's runners of Ubuntu with a fixed version, such as ubuntu-24.04, the job event names the hosts of the same file with their ports; there the job analyze-in-reserve runs the same steps in place of analyze, and Harden-Runner blocks every other host as its first step. On either runner, a step makes sure that the block holds before the engine runs: requests to example.com, a host of no policy, must fail and one to api.github.com must get an answer, within a minute, or the job stops. For any other runner, such as a self-hosted one or ubuntu-latest, the job event fails and the AI doesn't run.">
</picture>

The command `endpoints` of the job `event` accepts only GitHub's runners of Ubuntu with a fixed version, and names the hosts of the repository's `.github/egress-firewall.yaml` and GitHub's own, `github.com` and `codeload.github.com`, each on the ports 443 and 80, as the endpoints of Harden-Runner for `analyze-in-reserve`, the steps of `analyze` in a job of its own ([decision 0027](decisions/0027-the-runner-in-reserve-has-a-job-of-its-own.md)). With the variable unset, every job runs as before. On either runner, a step then stops the job before the engine while a host outside the policy answers ([decision 0025](decisions/0025-the-ai-runs-only-once-the-block-holds.md)).

## Design decisions

- **The AI only reads, and a job without the AI writes.** The answer of the engine is data that `apply` checks before anything reaches GitHub.
- **Everything but one step is independent of the engine.** Context, prompts, checks and writes are the same for every engine; a new engine is a step and an entry of `ENGINES`, as [Engines](engines.md) describes.
- **The requests follow a version of GitHub's API, not its default.** Every call asks for `API_VERSION`. The tests check every GraphQL document and every REST request against GitHub's own schema and description, and every week against those of that day; [decision 0024](decisions/0024-requests-against-github-s-own-descriptions.md) explains how.
- **An error of GitHub is never an answer.** Only "not found" means that a thing is missing; any other error stops the run instead of changing what it posts, and a run again completes it without a second comment.
- **No text can make it slow.** Issues come from anyone, so every pattern that reads them takes time linear in the length of the text.
- **No third-party packages.** The package needs only the standard library, `gh` and `git`, which GitHub's runners have.
- **The maintainer has the last word.** The assistant labels, asks and suggests; it never decides on behalf of the maintainer.

## The details

Each of these has a page of its own:

- [How a change of a template reaches the repositories](architecture/templates.md)
- [How the assistant is tested](architecture/testing.md)
- [How the engines are checked](architecture/engine-contracts.md)
- [The modules of the package](architecture/modules.md)
- [The canary and the Workflow test](architecture/dry-runs.md)
- [Failures and hard texts](architecture/failures.md)
