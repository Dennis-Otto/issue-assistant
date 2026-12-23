### Features

- **Answers that start with what the reporter can do.** What is worth trying and what is still needed now stand right below the summary, and the analysis with the names of the code comes after them. On a phone, a reporter had to scroll through two screens of code before the first step.
- **Answers as long as the issue needs.** Every analysis had about 220 words, also for *it works great, thank you*. Now a word of thanks gets a sentence or two without headings, an analysis at most about 150 words, and nothing stands in it twice. The assistant asks for at most three things, and for none once it found the cause, so that a complete report no longer waits for an answer.
- **The assistant speaks to the reporter,** no longer about them, as in *The reporter powers their darts setup with a socket*.

### Bug fixes

- **An invitation starts no countdown.** A maintainer who wrote *if you have a moment, no rush* or *I'd be glad to hear how it goes* to a tester put the issue on `needs-info`, so the tester would have got a reminder and a closing for a missing answer. Only a question that the work depends on counts now.
- **A reporter in another language finds how the assistant works:** the link in the footer of a German comment led to any German file of `[transparency] files`, such as a troubleshooting guide that only names the AI. It now leads to a file that explains the assistant, in German where there is one.
