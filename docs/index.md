---
title: "Issue assistant: AI issue triage for GitHub that only reads"
description: Free GitHub Action for AI issue triage that only reads. Its first analysis of each new issue is checked before posting; labels and reminders come with it.
social:
  cards_layout_options:
    title: Issue assistant
hide:
  - navigation
  - toc
---

# Issue assistant

**Safe AI issue triage for GitHub.** A read-only AI writes a first analysis of every new issue, and a job without AI checks it before anything is posted. Labels, duplicates, reminders and the closing of fixed issues with the release come with it.

[Get started](getting-started.md){ .md-button .md-button--primary }
[See it live](https://github.com/Dennis-Otto/homedarts-for-autodarts/issues/521#issuecomment-6547309975){ .md-button }
[Latest release](https://github.com/Dennis-Otto/issue-assistant/releases/latest){ .md-button }

<picture>
  <source media="(prefers-reduced-motion: reduce) and (max-width: 600px) and (prefers-color-scheme: dark)" srcset="images/hero-mobile-still-dark.webp">
  <source media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="images/hero-mobile-still-light.webp">
  <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="images/hero-still-dark.webp">
  <source media="(prefers-reduced-motion: reduce)" srcset="images/hero-still-light.webp">
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="images/hero-mobile-dark.webp">
  <source media="(max-width: 600px)" srcset="images/hero-mobile-light.webp">
  <source media="(prefers-color-scheme: dark)" srcset="images/hero-dark.webp">
  <img src="images/hero-light.webp" alt="Animation: the life of an issue in a demo project. A reporter opens an issue with the bug form; the event job adds the labels area: dashboard and needs-triage; the issue assistant posts a first analysis with the likely cause in the code and the information still needed, and adds connectivity and needs-info; the reporter answers and needs-info goes; a merged pull request marks the issue fixed-in-next-release; the release v1.4.0 closes it with a link to the release">
</picture>

**What it never does:** change code, run the code of a pull request, answer spam, mention anyone but the reporter, or close an issue without a word. The maintainer reads every issue and has the last word.

**What it costs:** the action is free. A first analysis took Claude Opus 5.5 [$0.20 at the prices of its API](faq.md#what-does-it-cost); a Claude subscription covers it within its limits, and Gemini is free within the daily limits of its free tier.

## What it does

<div class="grid cards" markdown>

- :material-robot-outline:{ .lg .middle } **A first analysis of every new issue**

    ---

    An AI that only reads writes a summary, the likely cause with links to the code and the documentation involved, what the reporter can try and what is still missing, in the reporter's language.

- :material-label-multiple-outline:{ .lg .middle } **Labels**

    ---

    Labels from the issue forms and from the analysis, each with its reason. The labels themselves are code, in `.github/labels.toml`.

- :material-content-duplicate:{ .lg .middle } **Duplicates**

    ---

    A sure duplicate of an issue that a maintainer opened or triaged gets a notice and closes three days later, linked to the original, unless someone objects. Other ones become suggestions for the maintainer.

- :material-clock-alert-outline:{ .lg .middle } **Unanswered questions**

    ---

    Open questions mark an issue `needs-info`. After 15 days the reporter gets a reminder that names the day the issue closes, and after 30 days it closes on that day. An answer, in a comment or by an edit, ends the waiting, and reopens an issue closed for a missing one.

- :material-tag-check-outline:{ .lg .middle } **From the fix to the release**

    ---

    A merged pull request with `Fixes #12` marks the issue `fixed-in-next-release`. The issue closes with a link to the release that ships the fix, and reopens if the problem persists.

- :material-slash-forward-box:{ .lg .middle } **Slash commands**

    ---

    A comment such as `/assistant again`, `/assistant ask` and a question, `/assistant duplicate #12` or `/assistant mute` steers the assistant on its issue. Maintainers give every command; the reporter can ask once for a new analysis.

- :material-forum-outline:{ .lg .middle } **A first answer in Discussions**

    ---

    Where `config.toml` names categories, such as `Q&A`, a new question there gets an answer of the same AI with the same checks, never marked as the answer; a bug or a feature request gets the link to an issue form.

- :material-shield-search:{ .lg .middle } **Findings of code scanning**

    ---

    The findings that `.github/findings.toml` accepts are dismissed with their reason, also in a pull request, where their review threads would block the merge. Any other open finding fails one run, the first after it opens, so GitHub mails about it once, without a public issue.

</div>

**Used by** [HomeDarts for Autodarts](https://github.com/Dennis-Otto/homedarts-for-autodarts), [Player Switch for Autodarts](https://github.com/Dennis-Otto/player-switch-for-autodarts), [Paperless Unified Search](https://github.com/Dennis-Otto/paperless-unified-search), [Paperless Sync](https://github.com/Dennis-Otto/paperless-sync), [Repo Pager](https://github.com/Dennis-Otto/repo-pager), [Promptline](https://github.com/Dennis-Otto/promptline), the [repository blueprint](https://github.com/Dennis-Otto/repo-blueprint), the website [dennis-otto.github.io](https://github.com/Dennis-Otto/dennis-otto.github.io) and the issue assistant itself.

**See it live:** first analyses of [a bug](https://github.com/Dennis-Otto/homedarts-for-autodarts/issues/521#issuecomment-6547309975), traced into the code, of [a feature request](https://github.com/Dennis-Otto/paperless-sync/issues/84#issuecomment-6125470710) and of [one in the reporter's Chinese](https://github.com/Dennis-Otto/paperless-sync/issues/345#issuecomment-6582461804), with a summary for the maintainer, posted 2 min 32 s, 2 min 39 s and 3 min 7 s after each issue was opened.

## Careful by design

What the assistant does on its own, so that an answer never makes matters worse:

<div class="grid cards" markdown>

- :material-cancel:{ .lg .middle } **Spam gets no answer**

    ---

    An issue that the AI takes for advertising or nonsense gets the label `invalid` and no comment, so its author gets no reply. Closing or deleting it stays with the maintainer.

- :material-key-alert-outline:{ .lg .middle } **Secrets and personal data**

    ---

    A token, a key or a password in an issue gets a warning to remove it, also from the edit history, and to replace it. Personal data, such as an e-mail address, gets a note on how to remove it. The AI never repeats either.

- :material-shield-bug-outline:{ .lg .middle } **Vulnerabilities stay private**

    ---

    A possible security report gets only a pointer to the private reporting of the security policy: no analysis, no questions, no duplicates, and a fixed reason for its labels.

- :material-account-tie-outline:{ .lg .middle } **A maintainer's issue gets labels only**

    ---

    Issues that the owner, a member or a collaborator opens get the labels of their form, but no analysis. A run by hand gives one anyway.

- :material-forum-outline:{ .lg .middle } **The conversation stays the maintainer's**

    ---

    When the reporter answers its questions, the assistant follows up at most twice, and never once the maintainer has joined the conversation.

- :material-lock-outline:{ .lg .middle } **Nothing twice, nothing on closed issues**

    ---

    An analysis is not posted on an issue that was closed or locked in the meantime, and a task that already has its comment gets no second one, unless a maintainer [runs it by hand](features/runs-by-hand.md) with the override.

</div>

## Quick start

--8<-- "docs/getting-started.md:quick-start"

[Get started](getting-started.md) has the [requirements](getting-started.md#requirements) of a repository, every step in detail and how to check that it works; [Configuration](configuration.md) has the settings. The action is also [listed on the GitHub Marketplace](https://github.com/marketplace/actions/read-only-issue-assistant), where its step alone runs `check`: the workflows come from `install` above.

## Learn more

<div class="grid cards" markdown>

- :material-rocket-launch-outline:{ .lg .middle } **Get started**

    ---

    What a repository needs, the set-up step by step, and how to check that it works before the first reporter comes.

    [:octicons-arrow-right-24: Get started](getting-started.md)

- :material-star-outline:{ .lg .middle } **Features**

    ---

    A page for each thing that it does, from the first analysis of an issue to the release that ships its fix, each with a picture.

    [:octicons-arrow-right-24: Features](features/README.md)

- :material-sitemap-outline:{ .lg .middle } **How it works**

    ---

    The four workflows, the task that each event gives the AI, and what keeps the AI in check.

    [:octicons-arrow-right-24: How it works](how-it-works.md)

- :material-tune-variant:{ .lg .middle } **Configuration and reference**

    ---

    The labels, the settings and the accepted findings with [every key](every-key.md), the commands, every input and output of the action, and the [engines](engines.md).

    [:octicons-arrow-right-24: Configuration](configuration.md) · [Reference](reference.md)

- :material-comment-text-multiple-outline:{ .lg .middle } **What reporters see**

    ---

    Every comment that the assistant posts, from the first analysis to the release that ships the fix, in English and in German.

    [:octicons-arrow-right-24: What reporters see](comments.md)

- :material-frequently-asked-questions:{ .lg .middle } **Questions and troubleshooting**

    ---

    What it costs, which data leaves GitHub, and what to do when an issue gets no comment.

    [:octicons-arrow-right-24: FAQ](faq.md)

- :material-compare-horizontal:{ .lg .middle } **Compared with other tools**

    ---

    The examples of the Claude Code and Gemini CLI actions, GitHub's AI assessment labeler, GitHub Agentic Workflows, copilot-triage, Copilot's triage automations, actions/stale, Dosu and GitHub's duplicate detection, cell by cell with sources.

    [:octicons-arrow-right-24: Comparison](comparison.md)

- :material-sitemap-outline:{ .lg .middle } **Architecture**

    ---

    The action, its commands and the four workflows that call it in a repository.

    [:octicons-arrow-right-24: Architecture](architecture.md)

- :material-shield-lock-outline:{ .lg .middle } **Security design**

    ---

    What the assistant protects, what it trusts, the threats with their countermeasures, and the risks that remain.

    [:octicons-arrow-right-24: Security design](security.md)

- :material-map-marker-path:{ .lg .middle } **Roadmap and decisions**

    ---

    What the assistant intends to do in the next twelve months and what it will not do, and the decisions that shape it, each with its reasons.

    [:octicons-arrow-right-24: Roadmap](roadmap.md) · [Decisions](decisions/README.md)

- :material-history:{ .lg .middle } **Releases and changelog**

    ---

    Every release with its notes on GitHub, and the changes of each version.

    [:octicons-arrow-right-24: Releases](https://github.com/Dennis-Otto/issue-assistant/releases) · [Changelog](changelog.md)

</div>
