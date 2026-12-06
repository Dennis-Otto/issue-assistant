### Bug fixes

- The box of the opt-out now follows GitHub's own rendering of the text, as the answer does. On the reading `rendered`, the default, it keeps the AI out where the page shows the box ticked, and no longer where the page shows no ticked box, such as a box in code, `- [x]` with no blank after it, or a link `[x](…)`. A text whose rendering can't be read counts as the box ticked, and the assistant says so in a comment; the reporter's `/assistant again` lets the AI in. With `reading = "cleaned"` the box reads the source as before.
