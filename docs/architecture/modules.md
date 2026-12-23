---
description: The modules of the package issue_assistant, each with what it holds, and the layers that keep them apart.
---

# The modules of the package

[← Architecture](../architecture.md)

The code is the package `issue_assistant/`, of the standard library alone ([decision 0003](../decisions/0003-the-standard-library-alone.md)). Each module imports only from those before it in `issue_assistant/__init__.py`, so no two need each other, and the list there reads from the ground up.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/the-layers-of-the-package.dark.svg">
  <img src="../images/diagrams/the-layers-of-the-package.svg" alt="The layers of the package: The package issue_assistant from the command line at the top to the ground: the command line in cli.py imports what runs the engine, evaluates and sets up a repository; those import the events, commands and sweeps; those the context, the comments, the application of an answer and the digest; those what reads an issue and an answer; those what GitHub shows of a text; those the settings, the languages, the engines and the client of GitHub; and those the ground of paths, constants, patterns, values and errors. A module imports only from below, and from those before it in its own layer.">
</picture>

| Module | What it holds |
| --- | --- |
| `issue_assistant/__init__.py` | Hands on the names of every module, in the order of the layers |
| `issue_assistant/__main__.py` | Runs the command line: `python3 -m issue_assistant COMMAND` |
| `issue_assistant/paths.py` | Where the tool keeps its files, and where a repository keeps those of the assistant |
| `issue_assistant/constants.py` | The names and limits that several modules share: the labels, the tasks and the markers |
| `issue_assistant/patterns.py` | The patterns that read the Markdown of issues and comments |
| `issue_assistant/values.py` | The values of GitHub's JSON, dates, and workflow commands |
| `issue_assistant/errors.py` | The errors of the assistant, and what a failed call of `gh` means |
| `issue_assistant/languages.py` | The catalogs of `locales/`, and the guess of a text's language |
| `issue_assistant/engines.py` | The table `ENGINES`, with the command line and the limits of each |
| `issue_assistant/settings.py` | `labels.toml`, `config.toml` and `findings.toml`, read and checked |
| `issue_assistant/fixture.py` | An issue or a discussion from a file, for the canary, the Workflow test and for trying a prompt |
| `issue_assistant/rest_shapes.py` | GraphQL's answers in the form of the REST API: issues, authors, comments and discussions |
| `issue_assistant/renderings.py` | GitHub's renderings of texts, read by their numbers in a second step (#521): `rendering_estimate`, which weighs what a text may render to, and `read_renderings`, which packs the requests within their budget, those of the texts of the task first and apart, splits a request that fails in halves and stops at the limits of a command, for the reading `rendered` |
| `issue_assistant/client.py` | The class `Client`: one call of `gh` for each request, with its waits, its dry run, its fixture and what it remembers |
| `issue_assistant/issue_reads.py` | The class `IssueReads`: what the assistant reads of the issues, and of the people, the labels, the pull requests and the releases around them |
| `issue_assistant/discussion_reads.py` | The class `DiscussionReads`: what it reads of the discussions |
| `issue_assistant/github.py` | The class `GitHub`, which has these reads: every write, through `gh` |
| `issue_assistant/markup.py` | The HTML of an issue as GitHub reads it: the blocks and paragraphs that hold a tag, a comment, an instruction, a declaration or a section of CDATA, and how far each reaches |
| `issue_assistant/comment_ends.py` | Where an HTML comment ends for GitHub: at its `-->`, or not before the end of the text where a block of another kind may end before it, where GitHub's HTML parser ends it before CommonMark does and a tag may follow, or where CommonMark may read its `<!--` as text and a part that the page hides may start before the `-->` |
| `issue_assistant/spans.py` | The parts of a text outside the spans that the reading of the tags takes out: `dated`, `between`, `subtract` and `without` |
| `issue_assistant/tags.py` | The reading of the tags with what they hide: the tags that run past their rows or past a `>` in a quoted value, the content of a `video`, an `rp` or a `relative-time`, which GitHub keeps and the page doesn't show, and what a void element holds inside `<svg>` or `<math>`, which GitHub doesn't write, past the end of a paragraph whose `<p>` a tag closed before it |
| `issue_assistant/stripping.py` | The text as GitHub shows it, without HTML comments and tags: `strip_html`, `shown_html` and `shown_spans`, from the spans that `tags.py` reads |
| `issue_assistant/depth.py` | How deep GitHub nests a text, which shows nothing inside more than 255 elements and nothing after it: the count of the depth of each row, and the part from the first row whose count reaches 128 on, with every footnote, as `deep_spans` finds it |
| `issue_assistant/code_languages.py` | `CODE_LANGUAGES`: the names and aliases of the languages of GitHub Linguist, of which the engine reads the one that names a fence |
| `issue_assistant/structures.py` | The structures of Markdown whose text GitHub doesn't show as it is written: the cells of a table beyond its header, the info string of a fence, the source of a diagram, a map or a 3D model, math, and the title of a link or an image, which the page shows only on hover, as `structures_of` finds them |
| `issue_assistant/github_html.py` | GitHub's own HTML of a text as a tree, `tree_of`, and the closed list of what the converter knows of it: the tags, their attributes and the values, as `unknown_part` reads them |
| `issue_assistant/converter.py` | `markdown_of`: the Markdown that the AI is to read, made from GitHub's own HTML of a text by the closed list of `github_html.py`, with what it took out by kind; way D of #488 (#520), which the readers take on the reading `rendered` |
| `issue_assistant/page.py` | `record_page`: the boxes of the task lists of a page with their state and words, and the blocks that may name a field with their own words, recorded from the tree that the converter walks, in one parse and in the time of the length of the page, for the box of the opt-out on the reading `rendered` (`shown_box`) |
| `issue_assistant/cleaning.py` | The cleaning of what the engine wrote: `sanitize`, `plain` and the links to files |
| `issue_assistant/issues.py` | Who wrote an issue or a comment, the marks of the assistant, the issue forms and the commands in a comment |
| `issue_assistant/threads.py` | The comments of an issue that one task is about: those that a reply task judges together (`judged_with`), and the first and the newest of a thread too long to read whole (`read_of_thread`) |
| `issue_assistant/reading.py` | The switch `reading` (#521, #585): `rendered`, the default, the converter's Markdown of GitHub's rendering of each text, by `TextReader`, which reads them within the limits of a command and gives each reader its text, none for its cleaned source, or `LeftOut` for a text without a rendering, whose note takes its place; `LeftOutTask` has the AI skip a run whose own text is left out; `TakenOut` counts what the converter took out of the renderings of a command, for a notice of numbers and names alone |
| `issue_assistant/decisions.py` | What the assistant decides by itself from the texts of an issue: the area label of a form with its owners (`form_labels`), the language of its comments (`issue_language`) and the box of the opt-out (`box_of`, `opted_out`, `shown_box`), from GitHub's rendering of each text on the reading `rendered`, read once for the command, a text without one deciding nothing or, for the box, counting as ticked, and from the cleaned source on `cleaned` |
| `issue_assistant/answer.py` | The schema of the answer, `validate` and `parse_answer` |
| `issue_assistant/comments.py` | The `render_*` functions of the comments, in the language of the reporter |
| `issue_assistant/applying.py` | `apply_answer`: the labels, the comment, the owners and the first answer to a discussion |
| `issue_assistant/turns.py` | `nothing_left`: why a run of the AI has nothing left to do when its turn comes, which the event job and `context` ask before the AI starts |
| `issue_assistant/learning.py` | What maintainers changed, for `corrections.md` of the next analyses |
| `issue_assistant/digests.py` | What waits for whom, the feedback, the quality of the month and the digest |
| `issue_assistant/downloads.py` | `download`, `decoded`, `start_and_end` and `cleaned`: one attached file from GitHub's own hosts, and its text as the AI may read it, the start and the end of a long one, without what hides in it or looks like a secret |
| `issue_assistant/attachments.py` | `attachments_of`, `fetch` and `render_attachments`: the files that a reporter attaches, which of them the job `attachments` downloads, and `attachments.md` |
| `issue_assistant/context.py` | `write_context`: all that the engine reads besides the checkout |
| `issue_assistant/commands.py` | The `/assistant` commands, a reporter's answer, and the limits of the AI runs |
| `issue_assistant/events.py` | `handle_event`: what a new issue, a comment or a discussion starts |
| `issue_assistant/sweeps.py` | `sweep`: reminders, closing, locking, and what a merge or a release settles |
| `issue_assistant/labels.py` | `sync_labels` and the routing of the issue forms |
| `issue_assistant/code_scanning.py` | `watch_findings`: the findings that `findings.toml` accepts, and those that remain, each reported once, by the record of the alerts that earlier runs reported; `accept_in_pull_requests`: those of a pull request |
| `issue_assistant/actionlint.py` | Reading YAML, and adding to actionlint's settings without losing their comments |
| `issue_assistant/setup_check.py` | `check`: everything it reports about a repository's set-up |
| `issue_assistant/installation.py` | `install` and `set_up_github`: the files of a repository and its settings on GitHub |
| `issue_assistant/readiness.py` | `ready_findings`: what a repository needs on GitHub itself, for `check --github`, each part read on its own, so that one that GitHub refuses ends no other |
| `issue_assistant/running.py` | `analyze`: choosing the engine, installing its command line, starting it and reporting its usage |
| `issue_assistant/evaluation.py` | `evaluate`: replaying closed issues through the engine and scoring its answers |
| `issue_assistant/pairing.py` | Paired replays (#545): the file of a paired run of `evaluate`, which holds numbers and names only, the statistics that compare its arms, and the report of `paired-report` |
| `issue_assistant/paired_runs.py` | `evaluate --paired` (#545): the samples taken at random from the pool, each replayed in the arms of a paired run through one `Then` that keeps every search and other read for all its arms, and the file of the run written after each sample, with counts and kinds of failure alone |
| `issue_assistant/accuracy.py` | The numbers on the page of the accuracy, from a report of `evaluate` |
| `issue_assistant/cli.py` | `main()` with the help of the commands, and a function for each command |

`tests/test_package.py` keeps this shape: the layers, the standard library, this map, and no module above 1,500 lines or function above 150. `__init__.py` hands on every name, so a test or a script reads `assistant.render_analysis`; a test that replaces a name does so in the module that looks it up, as `monkeypatch.setattr(assistant.cli, "GitHub", …)`.
