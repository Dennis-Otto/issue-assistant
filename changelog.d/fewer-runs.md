### Features

- **No run of the AI for a conversation that moved on.** A run can wait half an hour for a runner. Right before the AI starts, the assistant now looks whether the issue is still open, unlocked and unmuted, and whether a maintainer answered it meanwhile; the AI then skips the run, and nothing is posted or spent. A maintainer who answers while the AI reads gets the labels alone, and the analysis stands in the summary of the run. `/assistant again` and a run by hand work as before.
- **One run for two comments in a row.** Comments that the maintainers, or the reporter after a release, write within an hour of each other are read as one, by the run of the last. A maintainer's comment that the reporter answered already, or on an issue that a bot opened, starts none.
- **A very long thread gets an answer.** The AI reads the first and the newest comments of a thread of more than 200,000 characters, and its comment says how many it read, in every language. Before, such a run could end at its dollars or its turns.
- **Faster in a repository with thousands of issues.** An analysis reads the 1,000 open issues that changed last, and those that a search finds, in place of every open one: with 5,000 open issues, that took over four minutes before the AI began. The morning sweep works through hundreds of waiting issues from the oldest on, and one that runs out of requests goes on the next morning, where it did nothing at all before.

### Fixed

- **A transferred issue no longer sends its analysis to another one.** When a maintainer transferred an issue while the AI read it, the comment and the labels went to the issue that has here the number which the transferred one got in its new repository. Such a run, and one whose issue was deleted, now ends with a notice instead of a failure.
- **An issue that comes from another repository** no longer has the limits of the day count every issue and comment since the day it was first opened, which a large repository didn't survive.
- **A reporter who corrects their text in the very second in which it is read** gets their analysis all the same, and one who ticks the box that keeps the AI out while the run waits keeps it out.
- **A model that declines a task is named as such,** in a warning and in the line of the cost, and so is an engine that answers in words of its own.
