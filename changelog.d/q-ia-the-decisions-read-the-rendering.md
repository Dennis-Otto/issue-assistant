### Bug fixes

- The language of the assistant's own comments, the area label of a form with its owners, and whether the description of a merged pull request denies a fix now follow GitHub's own rendering of the texts, as the AI reads them since 1.19.0. A text whose rendering can't be read chooses nothing: no area label and no owners, no words for the language, and the sweep labels no fix for a pull request whose description it can't read until it can. With `reading = "cleaned"` they read the cleaned source as before.
