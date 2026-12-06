### Bug fixes

- A comment on a closed and locked issue no longer reopens it, labels it or gives it `needs-triage`. A locked issue stays as it is for a comment, as for an edit, also when its author has write access.
- A busy sweep now reads the descriptions of the fixes and the texts that choose the language of its comments once for each step, so that in a repository with many fixed issues waiting for a release and many issues to lock, every comment of the sweep comes in the language of its issue and no description of a fix is left unread.
