### Bug fixes

- A single failed request to GitHub no longer costs a new issue its first analysis. When GitHub's rendering of the issue, or of the comment that started a follow-up or a reply, can't be read on the first try, or the read of the comments before that comment fails, the assistant tries once more after a pause of 2 seconds, inside the time and the other limits of the step, and only skips the AI when the second try fails as well. A rate limit still ends the reading at once, and no other text gets a second try.
