# The AI starts only while its task is left

- Status: accepted
- Date: 2026-12-23

## Context

The event job chooses the task of a run, and the AI starts when the job `analyze` has a runner. Of the 38 runs that an event started in the repositories of the project between 2026-10-23 and 2026-12-22, 15 waited 10 to 54 minutes for it, and the runs of one issue wait for each other as well. The conversation goes on meanwhile. `apply` reads the issue again and throws an answer away that came too late, but the AI has run by then.

Of the 22 runs that judged a maintainer's comment, 8 could change nothing any more: the reporter had answered three, the issue of one was closed, a later comment of the maintainer had overtaken one, and three stood on issues that a bot had opened, where nobody answers. They cost $0.81 of $2.11. Of the 12 first analyses, none came too late. A maintainer who answers a new issue quickly still got a long comment below their own.

## Options

1. Leave it to `apply`, which posts nothing then. Nothing wrong is posted, but the run is paid.
2. Cancel the run of the AI from the event of the later comment. A cancelled run shows as cancelled, needs the right to cancel runs, and the answer of the reporter would have to start what it cancelled.
3. Ask the same questions as `apply` right before the AI starts, in the event job and in the step `context`, and skip the AI with a notice when nothing is left to do.

## Decision

Option 3. `nothing_left` in `turns.py` gives the reason, from the state, the labels and the comments of the issue as they are now. Most of its reasons are those of `apply`, which keeps them, since the AI takes minutes too. Three are new:

- A maintainer who answered a new issue took it over, as one who joins the conversation already ends the follow-ups. While the AI reads, their answer leaves the labels, and the comment goes into the summary of the run.
- The comments that one side writes within an hour of each other are judged as one, by the run of the last. A run after a release that counts toward `release_replies` already never leaves its comment to a later one, which might find no run left.
- The box that keeps the AI out is read once more for a new issue, since the run of the edit that ticks it waits for the run that reads the issue.

A run that a person asked for, by hand or with a command, goes on whatever was written meanwhile: only the state of the issue stops it, and a dry run not even that.

Only a maintainer's comment, the reporter's own words or the state of the issue stop a run, never a comment of anyone else, so no stranger can keep the AI from an issue.

## Consequences

The event job asks GitHub for the comments of the issue once more before it names a task. A first analysis that is left out leaves the issue with the labels of its form and `needs-triage`. The numbers above come from a small sample of one maintainer; the check costs one or two requests where it saves nothing.
