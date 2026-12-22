### Bug fixes

- **An answer by mail reaches the AI:** a comment that its author sent by replying to GitHub's mail was empty for the AI, so a follow-up asked again for what the reporter had just written. The AI now reads it, without the earlier mails below it.
- **A pull request that says it doesn't fix an issue leaves it open again:** GitHub marks the word before the issue, as in *This doesn't close #12* or *Partly fixes #12*, and the assistant had stopped reading that word, so it labeled the issue `fixed-in-next-release` and closed it with the release.
- **The AI reads more of what GitHub shows:** cells, pictures and paragraphs written as HTML with an attribute such as `valign`, `width="500px"` or `align`, paragraphs inside a `<code>` or a `<pre>`, the address of lines of code that GitHub shows as a box, labels named by their address, and mentions that GitHub writes with a name. An uploaded video is named with its address and counts as attached, so the AI doesn't ask for it.
- **Long lists of links stay whole:** after about 17 issues named by their address in one text, every later link and picture of it was gone for the AI, attached files as well.
- **The digest costs fewer requests:** it read the comments of every closed issue that still has `needs-triage`, one request each, every morning. It now reads those of the issues that the assistant closed and whose reporter may have objected.
- **A query that GitHub gives up on runs again,** as a server error does, instead of stopping the run.
- **A short report in Polish or Turkish gets its comments in that language:** letters that only these languages write, such as ł or ğ, count now, as ß does for German.
