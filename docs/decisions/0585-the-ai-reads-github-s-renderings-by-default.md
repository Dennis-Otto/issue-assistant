# The AI reads GitHub's renderings by default

- Status: accepted, amended on 2026-12-06 for what the assistant decides by itself, and on 2026-12-22 for a secondary rate limit
- Date: 2026-11-29

## Context

The AI is to read what GitHub shows of a text and nothing that it hides ([How the text of an issue reaches the AI](../security/issue-text.md)). Until now, every run read each text from its source, cleaned by hand as a model of what GitHub shows. [#488](https://github.com/Dennis-Otto/issue-assistant/issues/488) found that such a model grows one corner at a time and chose way D: read GitHub's own rendering of each text, through a converter with a closed list of what GitHub writes. Its steps came one after the other, behind the switch `reading`, with `cleaned` as the default: the converter ([#520](https://github.com/Dennis-Otto/issue-assistant/issues/520)), the reading by number ([#521](https://github.com/Dennis-Otto/issue-assistant/issues/521)), the dry run by hand ([#562](https://github.com/Dennis-Otto/issue-assistant/issues/562)) and the paired mode of Evaluate ([#545](https://github.com/Dennis-Otto/issue-assistant/issues/545)). [#585](https://github.com/Dennis-Otto/issue-assistant/issues/585) added what a default needs: a text without a rendering is left out with a note, never read from its cleaned source; the texts of the task go first, in a request of their own; a notice counts what the converter took out; the Canary reads renderings; and `[context] reading` of `config.toml` chooses the reading where the input names none.

The paired replays of 2026-11-29, on 294 issues of three repositories, found no change in the type that the assistant chose: 4 better and 3 worse of 286 graded, a difference of +0.3 points with a one-sided lower bound of −1.3, within the margin of 5 points set before the runs. On areas, the reading changed about as many issues as the engine changes by itself. Of the 26,104 texts of their contexts, none fell back and no request of a rendering failed. The maintainer opened 293 of those issues, so the result speaks for the maintainer's own texts, not for those of reporters.

## Options

1. Keep `cleaned` as the default, and `rendered` for runs by hand.
2. Switch one repository first, then the others.
3. Make `rendered` the default of every repository with one release, and keep `cleaned` as the way back.

## Decision

Option 3. `READINGS` in `reading.py` puts `rendered` first, and `reading_of` takes it when neither the input `reading` nor `[context] reading` names one. The descriptions of the inputs lose "Experimental:".

- **Evaluate** reads as the repository that it measures: the first choice of its input `reading`, and its default, is `repository`, which leaves `READING` empty. Only that choice publishes numbers, and the line "Measured on … with …, reading rendered" names the reading; the page reads the line of a report with and without it, so the numbers of 2026-11-09 stay until their repository is measured again. A paired run still reads A on `cleaned` and D on `rendered`, and refuses any other choice.
- **The workflow *Reading dry run* goes.** A run by hand of a repository's own workflow with `dry_run` reads one issue as production does. No workflow passes `reading`.
- **The cleaning stays** for `cleaned` and for the discussion assistant, which reads no rendering yet. What the event job, the commands and the sweeps decide by themselves, `issue_language`, `form_labels`, `denies_closing` and the box of the opt-out, kept it at first and has read the renderings too since 2026-12-06 ([#642](https://github.com/Dennis-Otto/issue-assistant/pull/642), [#648](https://github.com/Dennis-Otto/issue-assistant/pull/648)): a text without one decides nothing, and for the box it counts as ticked.

Not one repository first: the release is the switch, and a second release is the way back for all. No fallback to the cleaned source on `rendered`, also not for the texts of the task.

## Consequences

The promise that the AI doesn't read what GitHub doesn't show rests on GitHub's rendering, read by number as `renderings.py` reads it, never by a node id nor through the search ([#521](https://github.com/Dennis-Otto/issue-assistant/issues/521)); on the closed list of the converter, which leaves out what it doesn't know; on `Visible`, which takes out the invisible characters; and on the cleaning where it stays.

A text that its author makes too large or too slow, or edits while the run reads it, gets no analysis of it, and an outage of GitHub's renderings leaves the new issues of that time without a first analysis until a run by hand. A run costs one request and one point more for each command.

**Amended on 2026-12-22: one wait for a secondary rate limit.** [#521](https://github.com/Dennis-Otto/issue-assistant/issues/521) and [#598](https://github.com/Dennis-Otto/issue-assistant/issues/598) had any rate limit end the renderings of a command at once. For a secondary one, that muted a new issue: its text had no rendering, so the box of the opt-out counted as ticked, and its reporter read that the page couldn't be read, for a limit that ends after a minute. So a command waits for it once, the minute that GitHub asks for, while its time holds the wait and one more call, and sends the same request again. The refused request counts as a failed one, a second refusal ends the renderings as before, and the rate limit of the hour is never waited for. The job of the attachments has a minute in all and waits for none.

A repository that owns its `config.toml` goes back with `[context] reading = "cleaned"`. A repository made from the Repo Blueprint can't set the key, since its `config.toml` belongs to the blueprint; it goes back with a patch release whose default is `cleaned`, which takes hours through the blueprint's sync bot, a release of the blueprint and its Rollout. The first runs on texts of reporters are checked by hand, as [The reading rendered](../security/rendered-reading.md#checking-the-reading) says.
