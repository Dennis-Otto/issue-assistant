---
description: What the first analysis of the issue assistant gives every new issue, what it looks like, and what every comment keeps in view.
---

# The first analysis

[← All features](README.md)

The AI writes it, and a job without AI checks it before anything is posted. It looks like this, here on an issue of a demo project:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Dennis-Otto/issue-assistant/main/docs/images/analysis-dark.webp">
  <img src="https://raw.githubusercontent.com/Dennis-Otto/issue-assistant/main/docs/images/analysis-light.webp" alt="A first analysis of the issue assistant on an issue of a demo project: thanks to the reporter, a summary, what is worth trying, the information needed with the reminder after 15 days, the first analysis with the likely cause, a related issue, links to the line of code and the section of the troubleshooting guide, and a footer that names Claude and the label it added, links how the assistant works, asks for a thumbs up or down and links the project">
</picture>

Every new issue gets it, by an AI that only reads: a summary, what the reporter can try, the information still missing, the likely cause with links to the lines of code and the documentation involved, and related issues and discussions, in the reporter's language: English, German, French, Spanish, Portuguese, Italian, Dutch, Polish, Turkish, Russian, Ukrainian, Chinese, Japanese, Korean or, around the AI's own words, English for any other. Its footer explains the assistant and asks for a 👍 or 👎, which the daily sweep counts.

Every comment keeps the questions for the reporter in view and says what it is:

- **What the reporter can do comes first.** The steps and the questions stand right below the summary, and the reasons, with the names of the code for the maintainers, after them: on a phone, an analysis alone fills two screens.
- **It never talks over a maintainer.** An issue that a maintainer answered while its run waited gets [no analysis](cost.md#runs-that-it-leaves-out), and one that they answered while the AI read it gets its labels alone.
- **It is as long as the issue needs.** The AI speaks to the reporter, says each thing once and explains a cause in at most about 150 words. Someone who only says thanks gets a friendly sentence or two, without headings, steps or questions. It asks for at most three things, and for none once it found the cause.
- **Many links fold.** More than three links to related issues and files fold into one line below the questions, such as *Where to look: 5 links*, that opens them.
- **Issue numbers stay links when they exist.** The AI names issues and discussions as `#123`; the apply job looks up the first ten that its checks didn't find already, and only those that exist stay links. Any other number shows as code, so that a made-up one refers to nothing.
- **A label that a maintainer changed stays as they left it.** A new analysis or a follow-up neither brings back a kind, an area, a topic or a priority that a person took away, nor takes away a kind that they gave, nor sets another one beside it, nor marks an issue as spam again whose `invalid` they removed. The labels that the form of the issue chose are no choice of a person: the first analysis corrects the kind among them while the issue has `needs-triage`.
- **Lines of Markdown files open in their source.** A link to a line of a file that GitHub shows rendered, such as Markdown, AsciiDoc, a notebook or an SVG picture, opens its source with `?plain=1`, where the line is marked.
- **The footer explains the assistant.** The footer of an analysis and of a follow-up links *How the assistant works*: the part *What happens with your issue* of the first file of `[transparency] files`, or the file; a comment in another language, such as German, links the first file in that language with this part, such as `SUPPORT.de.md` at *Was mit deinem Issue geschieht*, when the list has one. It asks for a 👍 or 👎 on the comment, and the summary of the morning sweep, or of one started by hand, counts them for the analyses and follow-ups of the last 30 days, as numbers only, such as `Feedback of the last 30 days: analyses 12, 👍 9, 👎 1; follow-ups 3, 👍 2, 👎 0.` On a duplicate notice, a 👎 also keeps the issue open.
- **The footer names the tool.** The footer of every analysis, follow-up, answer and first answer in Discussions ends with a link to the [issue assistant](https://github.com/Dennis-Otto/issue-assistant), the way Dependabot and Renovate sign their comments. It is the assistant's own text, never the AI's, whose links stay as limited as ever, and it mentions nobody. `[transparency] credit = false` leaves it out.
- **A reminder links the questions** that it reminds of, in the analysis, the follow-up or the comment of a maintainer that asked them.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/what-a-comment-links-and-how-its-feedback-is-counted.dark.svg">
  <img src="../images/diagrams/what-a-comment-links-and-how-its-feedback-is-counted.svg" alt="What a comment links and how its feedback is counted: The apply job looks up the issue numbers that the AI names, up to ten: an issue or a discussion that exists stays a link, any other number becomes code. More than three links to related issues and files fold into one line below the questions, which opens them. The footer of every analysis and follow-up links the notice to reporters and asks for a thumbs up or down, and the morning sweep counts those of the last 30 days in its summary. It ends with a link to the project, unless the setting credit of the transparency section is off. Questions that stay unanswered for 15 days get a reminder that links the comment with them.">
</picture>
