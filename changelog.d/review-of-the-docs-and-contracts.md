### Bug fixes

- **`/assistant not-duplicate` always counts:** where the event job missed the command, as in an outage of GitHub, the next sweep closed the issue as a duplicate all the same. Now it stays open. And a reporter who writes the command after the closing reaches the maintainers with it, as with any other comment there: the issue gets `needs-triage` and stands in the digest, where the command was refused before.
