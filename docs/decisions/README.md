# Decisions

The decisions that shape this project, each with its reasons, so that a later change can see why things are as they are. A decision that changes an earlier one gets a new record, and the earlier one says which record replaces it.

Copy [the template](0000-template.md) to a file named after the number of the pull request that makes the decision, or of the issue that it fixes, such as `0585-…`, as [CONTRIBUTING.md](https://github.com/Dennis-Otto/issue-assistant/blob/main/CONTRIBUTING.md#records-of-decisions) describes; the release writes its row below.

| Record | Decision | Status |
| --- | --- | --- |
| [0001](0001-record-decisions.md) | Record the decisions that shape the project | accepted |
| [0002](0002-the-ai-only-reads.md) | The AI only reads; a job without AI writes | accepted, amended by [0025](0025-the-ai-runs-only-once-the-block-holds.md) |
| [0003](0003-the-standard-library-alone.md) | Run on the standard library of Python alone, as a package in layers | accepted, amended on 2026-11-01 by the package below |
| [0004](0004-prompts-without-a-vendor.md) | Keep the prompts and texts independent of the AI vendor | accepted |
| [0005](0005-close-with-the-release.md) | Close an issue with the release that ships its fix | accepted |
| [0006](0006-the-templates-exactly.md) | Every repository uses the workflows exactly as the templates have them | accepted, amended by [0007](0007-templates-live-in-templates.md), [0015](0015-reusable-workflows.md) and [0035](0035-a-key-of-config-toml-chooses-a-variant-of-a-template.md) |
| [0007](0007-templates-live-in-templates.md) | The templates live in `templates/`; this repository's own workflows come from the blueprint | accepted |
| [0008](0008-the-jobs-that-write-reach-only-github.md) | The jobs that write reach only GitHub: Harden-Runner blocks every other host | accepted, amended by [0026](0026-an-open-alert-fails-one-run.md), [0029](0029-a-job-stops-when-harden-runner-doesnt-block.md) and [0033](0033-the-ai-reads-the-text-files-that-a-reporter-attaches.md) |
| [0009](0009-limit-the-ai-runs.md) | Limit the AI runs that strangers start, counting issues rather than answers | accepted |
| [0010](0010-the-lifecycle-keeps-the-day-it-names.md) | The lifecycle counts days of the calendar and keeps the day that a reminder names | accepted |
| [0011](0011-install-pins-its-own-checkout.md) | `install` pins the commit of its own checkout, the release whose templates it writes | accepted |
| [0012](0012-commands-from-the-issue.md) | Maintainers and the reporter steer the assistant with commands that are no part of the conversation | accepted |
| [0013](0013-a-catalog-for-each-language.md) | A catalog for each language of the comments, and English around any other | accepted |
| [0014](0014-bound-every-run-and-put-the-rules-first.md) | Bound every run of the AI by its task, put the rules in the system prompt, and show what each run cost | accepted |
| [0015](0015-reusable-workflows.md) | The templates call the jobs as reusable workflows of a release, so an update is a move of the pins | accepted |
| [0016](0016-learn-from-the-history-on-github.md) | Learn from the maintainers' corrections as they stand on GitHub, as data of the context | accepted |
| [0017](0017-engines-without-an-action-of-their-own.md) | Four engines, and the command lines without a fitting action run in the action | accepted, amended by [0020](0020-patch-versions-of-the-engines-merge-on-their-own.md) and [0030](0030-every-update-of-an-engine-merges-on-its-own-and-the-release-waits-for-the-canary.md) |
| [0018](0018-answer-questions-in-discussions.md) | A first answer in Discussions, from a workflow of its own that alone may write there | accepted |
| [0019](0019-a-runner-for-the-ai-when-the-firewall-runner-is-gone.md) | A repository may name another runner for the AI, behind Harden-Runner with the hosts of its firewall policy, should the firewall runner be gone | accepted, amended by [0025](0025-the-ai-runs-only-once-the-block-holds.md) and [0027](0027-the-runner-in-reserve-has-a-job-of-its-own.md) |
| [0020](0020-patch-versions-of-the-engines-merge-on-their-own.md) | A patch version of an engine merges on its own once the check of its contracts passed | replaced by [0030](0030-every-update-of-an-engine-merges-on-its-own-and-the-release-waits-for-the-canary.md) |
| [0021](0021-letters-of-a-script-count-as-stopwords.md) | Letters of a script of their own count as stopwords in the guess of the language, and Russian and Ukrainian get a third form of a number of days | accepted, amended on 2026-11-12 by the letters of the Latin script below |
| [0022](0022-the-pages-hold-the-details.md) | The pages of `docs/` hold the details, with a page for each feature, and a short README links them | accepted |
| [0023](0023-a-reporter-can-keep-the-ai-out.md) | A reporter can keep the AI out of their issue with a box of the form, which mutes it and takes its text out of every other run | accepted |
| [0024](0024-requests-against-github-s-own-descriptions.md) | Every request asks for one version of GitHub's API and meets a reduced copy of GitHub's OpenAPI description, which a bot keeps current | accepted |
| [0025](0025-the-ai-runs-only-once-the-block-holds.md) | The AI runs only once a step proves on its runner that a host outside the firewall policy is out of reach and GitHub answers | accepted |
| [0026](0026-an-open-alert-fails-one-run.md) | An open alert of code scanning fails one run of the Findings workflow, the first that finds it open, by a record of the reported alerts in the cache of the default branch | accepted |
| [0027](0027-the-runner-in-reserve-has-a-job-of-its-own.md) | The AI's runner in reserve has a job of its own: no job on the firewall runner has a step of Harden-Runner, whose pre step would start its agent there | accepted, amends [0019](0019-a-runner-for-the-ai-when-the-firewall-runner-is-gone.md) |
| [0028](0028-the-scan-of-a-pull-request-dismisses-its-accepted-alerts.md) | After the scan of a pull request of the repository itself, the Findings workflow dismisses the alerts of the pull request that `findings.toml` of the default branch accepts, whose review threads would block the merge, and fails for none | accepted, amended by [0035](0035-a-key-of-config-toml-chooses-a-variant-of-a-template.md) |
| [0029](0029-a-job-stops-when-harden-runner-doesnt-block.md) | Every job of this project that blocks stops at the step of the blueprint *Make sure that Harden-Runner blocks* when Harden-Runner has no agent that blocks, and no step runs after it without the block | accepted |
| [0030](0030-every-update-of-an-engine-merges-on-its-own-and-the-release-waits-for-the-canary.md) | Every update of an engine merges on its own once its checks passed, and the release waits for the Canary of main | accepted, amended by [0032](0032-the-title-of-an-engine-update-names-its-versions.md) |
| [0031](0031-the-backlog-is-a-matrix-of-runs-by-hand-that-set-labels-only.md) | The task backlog is a matrix of calls of the reusable workflow, each a run by hand of one first analysis, which sets labels only unless the maintainer asks for the comment | accepted |
| [0032](0032-the-title-of-an-engine-update-names-its-versions.md) | The title of an engine update names the engine and its versions, and each package of an engine comes in a pull request of its own | accepted |
| [0033](0033-the-ai-reads-the-text-files-that-a-reporter-attaches.md) | The AI reads the text files that a reporter attaches, downloaded by a job of their own without the AI | accepted, amended by [0034](0034-an-engine-that-opens-images-sees-the-screenshots-of-the-reporter.md) and on 2026-11-20 by the rule of the tags below, and on 2026-11-29 for the reading `rendered` |
| [0034](0034-an-engine-that-opens-images-sees-the-screenshots-of-the-reporter.md) | An engine that opens images sees the screenshots of the reporter, which the job of the attachments downloads as bytes alone | accepted |
| [0035](0035-a-key-of-config-toml-chooses-a-variant-of-a-template.md) | A boolean key of `config.toml`, when `false`, chooses a variant of a template that differs from it in one thing, which `install` writes and `check` expects: `findings.yml` for the scans of `main` alone, where another workflow dismisses the accepted alerts of pull requests | accepted, amended by [0037](0037-a-failed-run-of-the-assistant-can-start-a-workflow-of-the-repository.md) |
| [0036](0036-the-end-of-release-starts-the-sweep-unless-the-release-starts-it.md) | The end of a workflow named `Release` starts the sweep, unless the release workflow starts it itself and `[releases] sweep_after_release_workflow` is `false` | accepted |
| [0037](0037-a-failed-run-of-the-assistant-can-start-a-workflow-of-the-repository.md) | A failed run of the issue assistant starts the workflow of the repository that `[failures] workflow` names, from a last job of a variant of `issue-assistant.yml` | accepted |
| [0585](0585-the-ai-reads-github-s-renderings-by-default.md) | The AI reads GitHub's renderings by default | accepted |
