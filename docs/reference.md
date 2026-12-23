---
description: The commands of the issue assistant, every input and output of its GitHub Action, and how to try a prompt on your own computer.
---

# Reference

The commands of the package `issue_assistant`, the inputs and outputs of the action that runs them, and how to try a prompt on your own computer. [Engines](engines.md) compares the AI engines that it supports.

## Commands

The action runs the package `issue_assistant` with one command:

| Command | Job | What |
| --- | --- | --- |
| `event` | event | handles the event and the slash command of a comment, sets labels, names the AI's next task, within the limits of the AI runs, and says whether the issue has attachments |
| `endpoints` | event | on the runner that `ISSUE_ASSISTANT_AI_RUNNER` names for the AI, checks it and names the hosts of `.github/egress-firewall.yaml` with their ports for Harden-Runner in `analyze-in-reserve`; on the firewall runner, none |
| `attachments` | attachments | downloads the text files and images that the reporter attached, from GitHub's hosts and within the caps, into `.issue-assistant/attachments/` with `index.json`, and outputs their `count` ([decisions 0033](decisions/0033-the-ai-reads-the-text-files-that-a-reporter-attaches.md) and [0034](decisions/0034-an-engine-that-opens-images-sees-the-screenshots-of-the-reporter.md)) |
| `engine` | analyze | names the engine of `config.toml` and whether its secret exists, and the model, turns, dollars and effort of the task |
| `context` | analyze | writes what the task reads into `.issue-assistant/`: the issue with `attachments.md`, the cleaned text and the images of its attachments, after which only the images that it names stay of the downloads, or for the first answer to a discussion the discussion; for an analysis, a follow-up or a first answer the other issues and the discussions, and for an issue the labels; for a reply or a question the comment of its event; then the rules, the task and the schema |
| `analyze` | analyze | for Gemini or Copilot: installs the engine's command line at the version that the workflow pins and runs it on the task, with only its tools that read and the engine's secret alone, and outputs its answer |
| `usage` | analyze | writes the turns, time, cost and tokens of Claude's run into the summary of the job, numbers only, and a warning when the run stopped at its turns or its dollars |
| `apply` | apply | checks the AI's answer and posts it, on the issue or the discussion |
| `sweep` | lifecycle | reminds, closes unanswered issues and duplicates, marks fixed issues and closes them with the release; the morning's writes the digest into its summary and, where `[digest] issue` asks for it, into one issue |
| `sync-labels` | labels | creates and updates the labels, renames those that the repository has in another case, updates one that another workflow created a moment before, such as the settings bot of the blueprint, and warns of owners whom GitHub can't assign and of issue types that the repository lacks |
| `findings` | findings | dismisses the accepted findings of code scanning, also those of a pull request, and fails once for each other alert, when it opens; needs no other settings |
| `check` | your CI | checks labels, issue forms, workflows, firewall, settings, the description of the project and the notice to reporters, and names every key it doesn't know; with `ISSUE_ASSISTANT_AI_RUNNER` in its environment, the runner of the AI too; on your computer, `--github` also asks GitHub what the repository [needs there](getting-started.md#see-what-is-missing-on-github) |
| `evaluate` | your computer, and the workflow Evaluate of this repository | replays the first analysis of closed issues, each as it was a minute after it was opened, with the engine's command line, and reports how often its labels, duplicates and questions match the maintainers'; `--paired` and `--skip` make a [paired run](paired-replays.md#a-paired-run), as the inputs `paired` and `skip` of the workflow do |
| `paired-report` | your computer | writes the report of one or more files of paired runs of `evaluate` (`NAME-paired.json`) of one engine and model, from their numbers alone, into `--report` or to standard output, and refuses a file with any other kind of value, one above 2 MB, one whose objects and lists nest deeper than 32 levels, one that names no repository as `owner/name` or an engine that the assistant doesn't know, files of different engines or models, and an issue that appears twice for one repository; [Paired replays](paired-replays.md) |
| `install` | your computer | writes the workflows, the firewall policy, the starters and the notice to reporters into a repository, as [What install writes](getting-started.md#what-install-writes) lists |
| `accuracy-page` | the workflow Evaluate of this repository | writes the numbers of a report of `evaluate` into `docs/accuracy.md` of the checkout, and refuses a report with anything else, of another repository than `--repository`, or in which every analysis failed; [How the numbers get here](accuracy.md#how-the-numbers-get-here) |

What the commands reach, and how to try them:

- `install` runs from a git checkout of a release, as [Set up a repository](getting-started.md#set-up-a-repository) shows, and pins its commit and tag; `--ref` and `--version` name them for another checkout. `install --setup` also creates the environment `issue-assistant` for the default branch and has the GitHub CLI ask for the engine's secret, and offers to turn on Discussions and private vulnerability reporting where the set-up links them; `--engine` names the AI of a new set-up, `claude` by default; in one that has a `config.toml`, [Change the engine](engines.md#change-the-engine) says how.
- `install`, `check`, `engine`, `usage` and `accuracy-page` read only the checkout, `paired-report` only the files it names, `analyze` reaches npm and the engine besides, and `install --setup` the environment and those two settings too.
- The other commands call GitHub, for the repository that `GH_REPO` names as `owner/name`, or else the workflow's `GITHUB_REPOSITORY`; `evaluate` runs the engine's command line on your computer besides, and writes nothing on GitHub.
- `attachments`, `context` and `evaluate` take `reading`, `READING` in the environment, or `[context] reading` of `config.toml` without it: `rendered`, the default, reads GitHub's renderings of the texts in a second step, and `cleaned` reads their sources as before; the task `discussion-answer` reads `cleaned`, and `evaluate --paired` reads both, A on `cleaned` and D on `rendered`, and refuses `READING`. [The reading rendered](security/rendered-reading.md) says what changes.
- Every command but `install`, `check`, `evaluate`, `paired-report` and `accuracy-page` takes `dry-run: true` to only report what it would write; runs by hand under *Actions → Issue assistant → Run workflow* start as dry runs, and their summary shows the comment, as the last step of the set-up shows.

## Inputs and outputs of the action

The workflows of the templates set the inputs of the action; a workflow of your own, such as the check in the CI, sets `command`, and for a command that writes maybe `dry-run`. The tables of the website come from [`action.yml`](https://github.com/Dennis-Otto/issue-assistant/blob/main/action.yml) of this version; on GitHub, that file lists the same.

### Inputs

<!-- action.yml: inputs -->

### Outputs

The commands `event`, `engine` and `context` set the outputs for the steps and jobs after them.

<!-- action.yml: outputs -->

## Try a prompt locally

```sh
export GH_REPO=OWNER/REPO DRY_RUN=true
PYTHONPATH=path/to/issue-assistant python3 -P -m issue_assistant context --issue 12 --mode triage    # in the repository's checkout
claude -p "$(cat .issue-assistant/prompt.md)" --restricted --tools "Read,Grep,Glob" \
  --append-system-prompt-file .issue-assistant/rules.md --max-turns 40 --max-budget-usd 1 \
  --json-schema "$(cat .issue-assistant/schema.json)" --output-format json > answer.json
RESULT="$(jq -c .structured_output answer.json)" PYTHONPATH=path/to/issue-assistant python3 -P -m issue_assistant apply --issue 12 --mode triage
```

To try it on an issue that exists nowhere, write the issue and its comments into a JSON file, as GitHub's REST API gives them, and name the file in `ISSUE_ASSISTANT_FIXTURE`, relative to the checkout. `context` and `apply` then read that issue instead of one on GitHub, take its number, and write nothing, as in a dry run; the other issues, the discussions and the labels still come from GitHub. On the reading `rendered`, `context` asks GitHub for no rendering of the file's texts: each reads GitHub's HTML of it from its `body_html`, as `gh api -X POST markdown -f mode=gfm -f context=OWNER/REPO -f text=…` renders it, and a text without it is left out and counted as one that GitHub answered null for. The issue of the project's own canary, `tests/fixtures/canary-issue.json`, is an example:

```sh
gh api repos/OWNER/REPO/issues/12 | jq '{issue: ., comments: []}' > issue.json    # then change it
export ISSUE_ASSISTANT_FIXTURE=issue.json
PYTHONPATH=path/to/issue-assistant python3 -P -m issue_assistant context --mode triage
```

A file may hold a discussion instead, under the key `discussion`, with its comments and their replies, as GitHub's GraphQL API gives it; `context` and `apply` read it for the task `discussion-answer`, and only for that task. No event chose it, so `apply` answers it as a run by hand does, whatever its category and its comments. A fixture makes `apply` a dry run, so on a closed or locked discussion it shows the answer below a line that a real run posts nothing there, as for the fixture of a closed issue. The discussion of the project's own [Workflow test](architecture/dry-runs.md#the-workflow-test), `tests/fixtures/smoke-discussion.json`, is an example:

```sh
gh api graphql -F number=12 --jq '{discussion: .data.repository.discussion}' -f query='
  query($number: Int!) { repository(owner: "OWNER", name: "REPO") { discussion(number: $number) {
    id number title body createdAt closed locked isAnswered authorAssociation
    author { __typename login } category { name isAnswerable }
    comments(first: 50) { totalCount nodes { body createdAt authorAssociation author { __typename login }
      replies(first: 20) { nodes { body createdAt authorAssociation author { __typename login } } } } } } } }' > discussion.json
export ISSUE_ASSISTANT_FIXTURE=discussion.json
PYTHONPATH=path/to/issue-assistant python3 -P -m issue_assistant context --mode discussion-answer
```
