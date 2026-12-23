### Features

- **Fewer mails about your own issues:** with `comment_on_own_issues = false` under `[releases]`, an issue that only maintainers and bots take part in gets no comment at the merge and at the release. Its label, its milestone and the closing say it, in one mail in place of three. In the repositories of the assistant's author, 98 % of all its comments went to such issues. As soon as somebody else writes, gives a 👍 or is mentioned, the comments come as before, and nothing changes without the setting.

### Bug fixes

- **A tester's praise no longer hears of a problem that persists.** An issue of the kind `feedback` whose wish came with a release got the words of a bug. It now hears what was implemented, as a feature request does.
