### Performance

- **Findings no longer runs in full after each scan of a push:** the run of a later scan takes the place of one that hasn't begun its findings yet, and reports the alerts of both. In a repository with four scans, about a quarter of the runs remain. A run that found a new alert still fails for it, as before.
