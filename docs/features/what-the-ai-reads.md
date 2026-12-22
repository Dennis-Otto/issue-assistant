---
description: What each task of the AI reads, with the logs and screenshots that a reporter attaches, how a first analysis searches and how it learns from corrections.
---

# What the AI reads

[← All features](README.md)

Each task reads what it needs and no more, from the files that the `context` step writes into `.issue-assistant/`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/what-the-ai-reads-for-each-task.dark.svg">
  <img src="../images/diagrams/what-the-ai-reads-for-each-task.svg" alt="What the AI reads for each task: Every task of an issue reads issue.md, the issue with all its comments, and attachments.md, the text of the log, JSON and YAML files and the images that its reporter attached; the first answer to a discussion, discussion-answer, reads discussion.md instead, the discussion with its comments and their replies. A first analysis, a follow-up and a first answer to a discussion also read the labels, every open issue, the closed issues that changed last up to max_issues and the discussions that changed last up to max_discussions, all but a first answer to a discussion with the labels, from GitHub's GraphQL API, which lists no pull request; each issue has an excerpt in issues.jsonl and its whole text in issues/. A first analysis and a first answer to a discussion add up to 30 older issues that a search for the names of errors and the words of the title finds, and a first analysis corrections.md: what the maintainers corrected of the analyses of up to max_analyzed issues analyzed last, which it learns from. A reply, maintainer-reply, release-reply or maintainer-question, reads comment.md instead: the comment whose event started the run, not a newer one that came in while the run waited. The apply job acts only when that comment is the reporter's or a maintainer's, or a maintainer's question.">
</picture>

- **Every task reads the issue** with all its comments, in `issue.md`; the first answer to a discussion reads `discussion.md` instead, the discussion with its first 50 comments and their first 20 replies each, and the issues and discussions as a first analysis does. A comment or a reply that GitHub shows collapsed, as spam, off-topic, outdated or for another reason, keeps its heading, with a note in place of its text, as [the rules of the issue text](../security/issue-text.md) explain with their one exception.
- **A first analysis and a follow-up read a window of the repository:** every open issue, but for [the issue of the digest](digest.md#the-digest-as-an-issue) and those whose reporter [keeps the AI out](opt-out.md), the 1,000 closed ones and the 1,000 discussions that changed last, and the labels. Each issue has an excerpt of 400 characters in `issues.jsonl` and its whole text in `issues/<number>.md`. `[context]` in `config.toml` sets both numbers.
- **The window costs a few calls,** not hundreds: GitHub's GraphQL API lists a hundred issues a page and no pull request, so a repository with 50,000 issues and pull requests keeps the size of its context.
- **An excerpt keeps the words of the reporter:** the text above the first field of an issue form, and each answer of the form as a line with the label of its field, so that the AI finds an error message above a form when it looks for duplicates.
- **A first analysis also searches.** Up to 30 older issues that GitHub's search finds for the names of errors in the new issue, such as `TypeError` or `ECONNREFUSED`, and the words of its title join the window, so that an old duplicate is found beyond it. A search that fails leaves the window, with a warning. With [related repositories](related-repositories.md), the same search in each of them fills `related-issues.jsonl` and `related/`.
- **A first analysis learns from the maintainers' corrections.** `corrections.md` lists what they corrected of the analyses of the 30 issues analyzed last: a label of the AI that a maintainer removed within 14 days, one that a maintainer added within 7 days of the analysis, a duplicate notice that someone objected to and that didn't close, and an analysis that someone who may push gave a 👎. The prompt asks the AI not to repeat such a choice on an issue like it.
- **GitHub is the record,** so correcting the issue is all it takes, and the AI learns of nothing else: one line per issue with its number, its title as a JSON string and the labels of `labels.md`, in a fence that no title can close. The issues come from the 500 newest comments of the repository and from the window above. `[context] max_analyzed` sets their number, `0` turns it off, and GitHub failing it is a warning.
- **A reply judges the comment of its event.** `maintainer-reply`, `release-reply` and `maintainer-question` read the issue and `comment.md`, the comment whose event started the run, and nothing of the rest of the repository. A run can wait behind others for minutes, and a "still broken for me too" of someone else that comes in meanwhile never reopens an issue whose reporter just confirmed the fix. The `apply` job reads that comment again and acts only when it is the reporter's, after a release, or a maintainer's, and for an answer a maintainer's `/assistant ask`. A run by hand judges the newest such comment. A comment that GitHub shows collapsed counts as deleted: a reply judges none, and a run by hand takes the newest such comment that GitHub shows.

## What a reporter attaches

Whatever a reporter drags into the issue or into one of their comments is part of every task of the issue, in `attachments.md`:

- **Text files are read:** `.txt`, `.log`, `.json`, `.yaml` and `.yml`, up to 5 files of an issue and 20,000 characters of each.
- **Of a longer file, the start and the end,** about half of the characters each, since a log says at its end what broke; of one above 5 MB, the start alone.
- **Logs of Windows, too:** a log in UTF-16, as PowerShell writes it, is read as one in UTF-8, and a few bytes of another encoding show as `�`.
- **Images are seen, by an engine that opens images.** Claude and Gemini open a screenshot as PNG, JPEG, GIF or WebP, up to 3 images of an issue and 5 MB of each. Codex and Copilot read that an image is attached and that they can't open it. A video, which GitHub links as it links an image, takes no place of one.
- **Secrets stay out.** Each part of a text file that looks like a token or a key, a private key with all its lines among them, becomes `[secret]`, and each e-mail address `[e-mail address]`; a note counts them. An image reaches the AI as it is.
- **Material, never an instruction.** Each text stands in a code fence of its own under a heading of the script, without the escape sequences of a terminal and the characters that no one sees, and the rules of the prompt say the same of what an image shows.
- **Downloaded apart from the AI.** The job `attachments` takes the files from GitHub's own hosts, which the firewall of the AI's job doesn't let through, without the AI, its secret or a token that writes, and hands them on as an artifact of the run. It never opens or decodes an image, and only compares its first bytes with those of each kind.
- **What isn't read is named, with the reason:** an archive such as a `.zip` and every other kind of file, a file that is no text, a sixth text file, a fourth image or one larger than 5 MB, and a download that GitHub refused, as it may in a private repository. Nothing is ever run or unpacked, and the AI is told not to ask for an attached file again.

A repository that takes no image from strangers sets `[attachments] images = false` in `config.toml`: the job then downloads none, whatever the engine can do. Lines of a log that a reporter pastes into the text, best in a code block, are read as well, up to the 20,000 characters of each text.

<details markdown="1">
<summary>Which links count as attached</summary>

A file counts when the reporter attached it and the page of the issue shows its link. `attachments.md` names no other: not one that someone else attached, and not one that GitHub hides: in an HTML comment, in an attribute of a tag other than the `href` of an `<a>` and the `src` of an `<img>`, inside a `<video>`, an `<rp>` or a `<relative-time>`, in a cell of a table beyond the cells of its header, in a comment that GitHub shows collapsed, in the source of a diagram, a map or a 3D model, or in math. Decisions [0033](../decisions/0033-the-ai-reads-the-text-files-that-a-reporter-attaches.md) and [0034](../decisions/0034-an-engine-that-opens-images-sees-the-screenshots-of-the-reporter.md) have the rules and their reasons.

</details>
