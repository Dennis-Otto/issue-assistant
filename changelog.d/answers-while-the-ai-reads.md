### Features

- **`check` and `install` speak to a person on a computer.** `check` lists each finding once, `fix:` before `note:`, without the lines `::error::` and `::stop-commands::` that only a runner reads. `install` ends with the next steps as a numbered list, each with its command.
- **A mistake in `config.toml` is explained:** the error shows the line and what was probably meant, such as quotes around a text, a section that stands twice after a paste from the guide, YAML in place of TOML, the curly quotes of a text program, or an address where the name of a host belongs.
- **The bare step of the GitHub Marketplace says what is missing.** *Use latest version* offers a step without a command, which failed with a list of sixteen. It now names `command: check` and the guide to the set-up.

### Bug fixes

- **A log that a reporter adds right after the report is no longer lost.** Until the first analysis is posted, two minutes pass, and up to half an hour when the runners are busy. What the reporter wrote in between answered nothing: the analysis still asked for it, a reminder followed, and the issue closed after 30 days. Now it counts as the answer, and the assistant follows up on it.
- **Two answers in a row are read once.** A comment that the AI had read before it asked again ended the waiting for the answer that was still missing, and started the AI once more.
