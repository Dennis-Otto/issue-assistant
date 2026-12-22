### Bug fixes

- **The AI sees the screenshots of a public repository:** GitHub sends the images of a public issue to a host of its storage that the job *Download the attachments of the issue* didn't know, so every analysis there went on without them. The job now follows GitHub to that host, and a check of the action downloads the attachments of a real issue every week.
- **Attachments in a run of the task backlog:** each issue of the backlog keeps its own log files and screenshots. Before, every issue with a file but the first lost its files, and the run ended red.
- **Why the AI didn't run:** when the vendor of the AI refuses a run, a warning now says why: a spent limit, a wrong or expired secret, no credit, an unknown model or an outage. Before, the run failed only with a message that Claude gave no structured output.

### Performance

- **The AI starts sooner:** the job that downloads the attachments runs only for an issue with a file. Every other analysis starts about half a minute earlier and takes one job less.
