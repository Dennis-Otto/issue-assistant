---
description: How a fixed issue stays open until a release ships its fix, which release closes it, and how the reporter's comment reopens it.
---

# From the fix to the release

[← All features](README.md)

Apps and integrations reach their users with a release, not with a merge. So an issue stays open until the fix is released.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/a-fixed-issue-from-the-merge-to-the-release.dark.svg">
  <img src="../images/diagrams/a-fixed-issue-from-the-merge-to-the-release.svg" alt="A fixed issue, from the merge to the release: The maintainer merges a pull request with Fixes #12. issue-lifecycle.yml labels the issue fixed-in-next-release and comments that it closes with the next release; it stays open, since users don't have the fix yet. When the maintainer publishes the release v1.2.0, the lifecycle comments with the link to the release, closes the issue and files it under the milestone v1.2.0, and the reporter is asked to update. When the reporter comments within 30 days that it is still broken, issue-assistant.yml lets the AI read the comment and reopens the issue with needs-triage; after thanks or a question, it stays closed.">
</picture>

1. A pull request names the issue it fixes with `Fixes #12`, as usual. When it is merged into the default branch, the issue gets the label `fixed-in-next-release` and a comment: fixed by the pull request, closes with the next release. [Below](#which-words-fix-an-issue) is which words fix an issue and which leave it open. A maintainer can also set the label by hand, for a fix without a pull request.
2. When a release is published, every issue with the label whose fix it contains closes as completed. A comment links the release and asks the reporter to update. It is the first final release, no draft or pre-release, that was published after the last fix was merged and contains every fix, so an issue that got its label late still closes with the release that shipped its fix. A label that a maintainer set by hand, for a fix without a pull request or after one that fell short, waits for the next release after it. Only this repository's pull requests count: one of another repository that names the issue with `Fixes owner/project#12` neither keeps it open nor appears in the comment. The issue is filed under the milestone of the release, such as `v1.2.0`, which the assistant creates, closed, when it is missing; its page lists everything that the release fixed.
3. If the reporter comments within 30 days that the problem persists after the update, the AI reads the comment and the issue reopens. Thanks or questions keep it closed. The AI reads up to two comments of the reporter after each release, as `release_replies` in `config.toml` says; a maintainer reads the rest. The comment of the release names the days of `reopen_after_release_days`, so that it promises only what happens. On a [muted issue](opt-out.md) no AI reads the comment: the comment of the release asks the reporter to write for the maintainers instead, and a comment of theirs, at any time, gives the issue `needs-triage`, so that the [digest](digest.md) lists it under *Waiting on the maintainers* and the sweep doesn't lock it until a maintainer answers.

The morning sweep catches a merge whose run failed, up to 14 days later and however many pull requests the repository merged since; if a release ships the fix by then, the issue closes with it at once, without the comment.

A feature request had no problem to fix, so its comments say what was implemented: *Implemented by #43*, at the merge, and *update to this version to use it. If something is missing, write a comment here*, at the release. An issue is a feature request when it has the label `enhancement` or the issue type *Feature*, and not the label `bug`; so is the `feedback` of a tester, which praises as often as it asks for something. Every other issue, also one without a kind, hears of a fix. The [gallery of the comments](../comments.md) shows both in every language. The AI that reads the reporter's comment after the release reopens a feature request when what it asked for is still missing or doesn't work, and keeps it closed for wishes beyond it, which belong in a new issue.

The fixes of an issue are the pull requests of the repository that close it by [their words](#which-words-fix-an-issue), and were merged into the default branch at most 14 days before its label, the longest that the sweep takes to set it, and an hour more for the run of the sweep. A fix that a release closed the issue with before it was reopened didn't help, so neither that release nor the fix counts again; any other reopening, such as of an issue that GitHub closed at the merge, keeps the fixes:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/which-release-closes-a-fixed-issue.dark.svg">
  <img src="../images/diagrams/which-release-closes-a-fixed-issue.svg" alt="Which release closes a fixed issue: For an open issue with the label fixed-in-next-release, the assistant looks for its fixes: pull requests of this repository into the default branch that name it, merged at most 14 days before the label, leaving out those that a release closed the issue with before it was reopened. With fixes and a label that the assistant set, the first final release published after the last of them was merged that contains them all closes the issue, also one published before a late label. With fixes and a label set by hand, it is the first final release after the label that contains them all. Without fixes, the first final release published after the label closes it. Drafts and pre-releases never close an issue.">
</picture>

GitHub closes linked issues when a pull request is merged unless the repository turns this off: under *Settings → General → Issues*, clear **Auto-close issues with merged linked pull requests**. A repository without releases sets `close_with_release = false` in `config.toml`.

## Issues of the maintainers alone

Most fixed issues of a small project are the maintainer's own, and each brings three mails about what its author just did: the fix, the release and the closing. `comment_on_own_issues = false` under `[releases]` of `config.toml` leaves the two comments out where nobody else takes part. The label at the merge, the milestone of the release and the closing say the same, in one mail.

**It counts as an issue of the maintainers alone** when a maintainer or a bot opened it, only they wrote comments, nobody gave it a 👍, and no text mentions another account, such as that of the person who reported it in a discussion. As soon as one of these changes, the next comment comes as usual. Without the setting, every issue gets both comments.

## Which words fix an issue

- **A closing keyword of GitHub does:** `Fixes`, `Closes` or `Resolves` in any of their forms, before `#12`, `owner/project#12` or the address of the issue. So does a link that a maintainer makes by hand in the box *Development* of the pull request.
- **A mention doesn't:** an issue that the pull request only refers to, with `Refs #12`, `See #12` or a link, keeps its labels and stays open.
- **Words that say otherwise keep it open too,** such as `This doesn't close #12` or `Partly fixes #12`, though GitHub links the issue all the same. The summary and the log of the sweep name each issue that stays open so.
- **The page of the pull request counts,** as GitHub shows its description. One that the sweep can't read labels nothing in that sweep, says so in the summary and is read again in the next; one too large to be rendered counts as GitHub links it. Once the pull request is older than the 14 days that the sweep looks back, the issue is left to a maintainer. A fix whose description can't be read when the release comes stays one that the release waits for.

<details markdown="1">
<summary>When exactly a denial counts</summary>

A negation such as *not*, *never*, *no longer* or *doesn't*, or *partly* or *partially*, has to govern the keyword:

| It counts | Such as |
| --- | --- |
| right before the keyword | `no longer closes #12` |
| with only *yet*, *fully*, *completely*, *entirely*, *totally*, *quite*, *really*, *actually*, *necessarily*, *alone*, *by itself* or *on its own* in between | `does not yet fully resolve #12` |
| through an infinitive of an intent or an ability | `is not meant to close #12`, `doesn't try to fix #12`, `will not be able to resolve #12` |

| It doesn't count | Such as |
| --- | --- |
| before any other word, a dash or a comma, as in a description of the bug before the fix | `The cache didn't refresh and this fixes #12`, `So it doesn't crash anymore - fixes #12` |
| as an emphasis | `Not only fixes #12` |

</details>

## How a release starts the sweep

The sweep of `issue-lifecycle.yml` closes the fixed issues of a release, and a release starts it at once:

- **A release that a person, a personal token or a GitHub App publishes** starts it by `release: published`.
- **A release that the job's `GITHUB_TOKEN` publishes** starts no workflow by `release: published`, as GitHub keeps such a token from starting workflows. So the end of each run of a release workflow named `Release` starts the sweep too, by `workflow_run`, as release-please's workflow publishes with its default token. A run that failed or that a schedule started is left out, and a run that published nothing finds nothing to close.

**A release workflow with another name, or one that starts the sweep itself,** adds a step after the publication that runs the sweep by hand, which GitHub allows the job's token: a run by `workflow_dispatch` is the exception to its rule. The job needs `actions: write`, and the step runs only when a release was published:

```yaml
    - name: Close the issues that the release fixes
      if: steps.release.outputs.release_created
      env:
        GH_TOKEN: ${{ github.token }}
      run: gh workflow run issue-lifecycle.yml --repo "$GITHUB_REPOSITORY" -f dry_run=false
```

A workflow named `Release` that starts the sweep so sets `sweep_after_release_workflow = false` under `[releases]` of `config.toml`, and `install` writes `issue-lifecycle.yml` without the start at the end of `Release`, which would otherwise run a second sweep, or one after each run that released nothing. `check` then expects that form; it can't see whether the release workflow starts the sweep.

Without any of them, the morning sweep closes the issues, a day later at most. The template keeps the start at the end of `Release`, so that no repository whose release workflow publishes with the job's token loses the closing at the release ([decision 0036](../decisions/0036-the-end-of-release-starts-the-sweep-unless-the-release-starts-it.md)).
