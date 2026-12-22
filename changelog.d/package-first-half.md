### Features

- **The end of a long log:** of an attached text file longer than 20,000 characters, the AI reads the start and the end, about half of them each, where it read only the start before. A log says at its end what broke.
- **Logs of Windows:** an attached log in UTF-16, as PowerShell writes it for `> log.txt`, is read as any other, and a few bytes of another encoding, such as a degree sign, no longer leave the whole log out as a binary file.
- **The address of the original:** `/assistant duplicate` also takes the address of the issue, as the browser gives it, and `owner/name#12`.

### Bug fixes

- **What a maintainer changed of the labels stays:** a new analysis or a follow-up no longer brings back a kind, an area or a topic that a maintainer took away, nor takes away a kind that they gave or sets another one beside it.
- **Secrets in attached files:** a key that stands apart from its name by a blank, as in `Authorization: token …`, and a private key with all its lines are replaced with `[secret]` before the AI reads the file, and a public checksum after `SHA-256:` no longer is. Tokens of Discord bots, GitLab runners, Docker Hub and apps of Shopify, and secrets of OAuth clients of Google count as secrets as well, there and in an answer.
- **File names and pages in another encoding:** one tracked file whose name isn't UTF-8 no longer ends every analysis with an error, nor does a Markdown page that isn't.
- **Links to headings:** a link to the heading `max_per_day` shows that name, no longer *maxperday*.
- **An edit answers a maintainer's question:** when the reporter answers by an edit while the AI still reads the question, the issue no longer gets `needs-info`, which would have closed it as unanswered.
- **Fewer lost runs:** an answer of the AI in a code fence counts also when a sentence around it has braces, a download of an attachment that GitHub fails for a moment runs once more, running `/assistant duplicate` again posts no second notice, and a date such as `0000-00-00` in an issue form is a problem that `check` names, no longer a crash.
- **No empty comments:** an answer of the AI without a text is refused, and an analysis shows no heading above an empty text.
