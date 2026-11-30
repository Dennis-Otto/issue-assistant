### Bug fixes

- A dry run by hand on a closed or locked issue now shows in its summary the comment and the labels that the assistant would post, below a line that says a real run posts nothing there. Before, the AI ran and its answer was dropped, so the check of a new release on a closed issue showed nothing. A real run by hand on a closed or locked issue now ends before the AI and writes nothing, not even the labels of the form, with the reason in its summary; a `release-reply` on a closed issue that isn't locked still runs, since it may reopen the issue.
