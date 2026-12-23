### Features

- **One command says what a repository still lacks on GitHub.** `check --github` asks GitHub, with your own login, for what no file shows: a missing secret, a workflow that isn't merged yet or that GitHub turned off, a policy that refuses the actions, reviewers that hold every analysis up, missing labels, or Discussions and private reports that the chooser links while they are turned off. Each gap comes with its fix. Run it after the set-up, or when no comment comes; it only reads.
- **The AI reads more of what reporters attach:** also `.csv`, `.tsv`, `.xml`, `.jsonc`, `.md`, `.debug`, `.patch` and `.sql` files and source code, where it only read that something was attached. And it reads the end of every long file, up to the 25 MB that GitHub takes, where it read only the start of one above 5 MB: a log says at its end what broke.
- **Reporters who write Traditional Chinese get every comment in it.** So far they got Simplified Chinese. It is a machine draft, which native speakers are welcome to improve.
- **`check` warns of open hosts of an engine that you no longer use.** After a change of the engine, they stayed in the firewall policy, and the AI could reach them for no reason.

### Bug fixes

- **A new issue is no longer muted because GitHub was busy for a minute.** When GitHub's secondary rate limit refused the read of the issue's page, the box *no AI* counted as ticked. The assistant now waits the minute that GitHub asks for, once, and then goes on.
- **A call to GitHub that never answers no longer holds a run up** to the end of its time: it stops after a minute, or eight for a long list, and a read is tried once more.
- **The log says why an attached file wasn't read,** such as a download that GitHub refused, not only how many came.
- **The digest of the morning no longer forgets old questions:** an issue whose reporter answers a maintainer after more than 30 days is listed again as waiting for you.
- **A short report in Russian gets its comments in Russian,** also when it has none of the letters that only Russian writes.
- **Older issues are found for a title in Chinese or Japanese,** which the search took for one single word.
