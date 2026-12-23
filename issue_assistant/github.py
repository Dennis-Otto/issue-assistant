"""GitHub: every write of the assistant, through gh, beside what it reads."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from .discussion_reads import DiscussionReads
from .errors import GitHubError
from .issue_reads import IssueReads
from .settings import Label
from .values import command


class GitHub(IssueReads, DiscussionReads):
    """The requests for one repository: the reads of the issues and of the discussions,
    and the writes, which a dry run only reports."""

    def __init__(self, repository: str, *, dry_run: bool = False) -> None:
        super().__init__(repository, dry_run=dry_run)
        # The related repositories read in this run, by their name; see sibling().
        self._siblings: dict[str, GitHub | None] = {}

    def sibling(self, repository: str) -> GitHub | None:
        """The related repository of [related] with that name, to read and never to
        write, once it is public; None for one that isn't, or doesn't exist.

        Its issues become links in a comment here and their texts part of the log
        of the run, which can be public, so the issues of a private one stay out.
        """
        if repository not in self._siblings:
            other = GitHub(repository, dry_run=True)
            self._siblings[repository] = other if other.public() else None
        return self._siblings[repository]

    def comment(self, number: int, body: str) -> None:
        if self.dry_run:
            self.previews.append(body)
        self._write(
            f"comment on #{number}",
            lambda: self.rest(
                f"issues/{number}/comments", method="POST", data={"body": body}
            ),
        )

    def answer_discussion(self, discussion: dict[str, Any], body: str) -> None:
        """Post a comment on the discussion, at its top level; it never marks the
        comment as the answer, which is the asker's choice."""
        if self.dry_run:
            self.previews.append(body)
        self._write(
            f"comment on discussion #{discussion['number']}",
            lambda: self.graphql(
                """
                mutation($discussion: ID!, $body: String!) {
                  addDiscussionComment(
                    input: {discussionId: $discussion, body: $body}
                  ) {
                    comment { id }
                  }
                }
                """,
                {"discussion": discussion["node_id"], "body": body},
            ),
        )

    def edit_comment(self, comment_id: int, body: str) -> None:
        """Change a comment of the assistant; an edit notifies nobody."""
        self._write(
            f"edit comment {comment_id}",
            lambda: self.rest(
                f"issues/comments/{comment_id}", method="PATCH", data={"body": body}
            ),
        )

    def create_issue(self, title: str, body: str, labels: list[str]) -> int:
        """Open an issue of the assistant; its number, 0 in a dry run, which opens
        none."""
        if self.dry_run:
            self.previews.append(body)
        number = 0

        def create() -> None:
            nonlocal number
            opened = self.rest(
                "issues",
                method="POST",
                data={"title": title, "body": body, "labels": labels},
            )
            number = opened["number"]

        self._write("open the digest issue", create)
        return number

    def edit_issue(self, number: int, title: str, body: str) -> None:
        """Change the title and the text of an issue of the assistant; an edit
        notifies nobody."""
        self._write(
            f"edit #{number}",
            lambda: self.rest(
                f"issues/{number}",
                method="PATCH",
                data={"title": title, "body": body},
            ),
        )

    def react(self, comment_id: int, content: str) -> None:
        """React to a comment, such as with eyes; the same reaction again changes
        nothing, and neither does a comment that was deleted meanwhile."""

        def react() -> None:
            try:
                self.rest(
                    f"issues/comments/{comment_id}/reactions",
                    method="POST",
                    data={"content": content},
                )
            except GitHubError as error:
                # The command was carried out; only its sign has nowhere to go.
                if not error.missing():
                    raise

        self._write(f"react with {content} to comment {comment_id}", react)

    def add_labels(self, number: int, names: list[str]) -> None:
        if names:
            self._write(
                f"add {', '.join(names)} to #{number}",
                lambda: self.rest(
                    f"issues/{number}/labels", method="POST", data={"labels": names}
                ),
            )

    def add_explained_labels(
        self, issue: dict[str, Any], names: list[str], rationale: str
    ) -> None:
        """Add labels with GitHub's rationale, shown on the issue; plain labels if that fails."""
        if not names:
            return
        ids = {label["name"]: label["node_id"] for label in self.labels()}

        def add() -> None:
            try:
                self.graphql(
                    """
                    mutation($issue: ID!, $labels: [LabelUpdateInput!]!) {
                      addLabelsToLabelable(input: {labelableId: $issue, labels: $labels}) {
                        clientMutationId
                      }
                    }
                    """,
                    {
                        "issue": issue["node_id"],
                        "labels": [
                            {"labelId": ids[name], "rationale": rationale[:280]}
                            for name in names
                        ],
                    },
                )
            except (GitHubError, KeyError) as error:
                command(
                    "notice", f"Labels without rationale on #{issue['number']}: {error}"
                )
                self.rest(
                    f"issues/{issue['number']}/labels",
                    method="POST",
                    data={"labels": names},
                )

        self._write(f"add {', '.join(names)} to #{issue['number']}", add)

    def remove_label(self, number: int, name: str) -> None:
        def remove() -> None:
            try:
                # A label name is one part of the path, also with a slash.
                self.rest(
                    f"issues/{number}/labels/{quote(name, safe='')}", method="DELETE"
                )
            except GitHubError as error:
                # Not on the issue; a missing issue is an error.
                if not (error.missing() and "Label does not exist" in str(error)):
                    raise

        self._write(f"remove {name} from #{number}", remove)

    def assign(self, number: int, logins: list[str]) -> None:
        """Assign people, at least one, to the issue; GitHub leaves out those it
        can't assign."""
        self._write(
            f"assign #{number} to {', '.join(logins)}",
            lambda: self.rest(
                f"issues/{number}/assignees",
                method="POST",
                data={"assignees": logins},
            ),
        )

    def set_issue_type(
        self, issue: dict[str, Any], name: str | None, type_id: str | None
    ) -> None:
        """Set the issue type of the issue; None takes its type away."""
        what = f"set the issue type of #{issue['number']} to {name}"
        if type_id is None:
            what = f"remove the issue type of #{issue['number']}"
        self._write(
            what,
            lambda: self.graphql(
                """
                mutation($issue: ID!, $type: ID) {
                  updateIssueIssueType(input: {issueId: $issue, issueTypeId: $type}) {
                    clientMutationId
                  }
                }
                """,
                {"issue": issue["node_id"], "type": type_id},
            ),
        )

    def close(
        self,
        issue: dict[str, Any],
        reason: str,
        rationale: str,
        duplicate_of: dict[str, Any] | None = None,
    ) -> None:
        """Close as COMPLETED, NOT_PLANNED or DUPLICATE, linked to the original."""

        def close() -> None:
            try:
                self.graphql(
                    """
                    mutation($issue: ID!, $reason: IssueClosedStateReason!,
                             $duplicate: ID, $rationale: String) {
                      closeIssue(input: {issueId: $issue, stateReason: $reason,
                                         duplicateIssueId: $duplicate, rationale: $rationale}) {
                        issue { number }
                      }
                    }
                    """,
                    {
                        "issue": issue["node_id"],
                        "reason": reason,
                        "duplicate": duplicate_of["node_id"] if duplicate_of else None,
                        "rationale": rationale[:280],
                    },
                )
            except GitHubError as error:
                command("notice", f"Closing #{issue['number']} through REST: {error}")
                self.rest(
                    f"issues/{issue['number']}",
                    method="PATCH",
                    data={"state": "closed", "state_reason": reason.lower()},
                )

        target = f" as a duplicate of #{duplicate_of['number']}" if duplicate_of else ""
        self._write(f"close #{issue['number']} ({reason.lower()}){target}", close)

    def suggest_duplicate(
        self, issue: dict[str, Any], original: dict[str, Any], rationale: str
    ) -> None:
        """Ask the maintainer to close as a duplicate, in GitHub's suggestions panel."""

        def suggest() -> None:
            try:
                self.graphql(
                    """
                    mutation($issue: ID!, $duplicate: ID!, $rationale: String!) {
                      closeIssue(input: {issueId: $issue, stateReason: DUPLICATE,
                                         duplicateIssueId: $duplicate, rationale: $rationale,
                                         isSuggestion: true, confidence: MEDIUM}) {
                        issue { number }
                      }
                    }
                    """,
                    {
                        "issue": issue["node_id"],
                        "duplicate": original["node_id"],
                        "rationale": rationale[:280],
                    },
                )
            except GitHubError as error:
                command(
                    "notice", f"No duplicate suggestion on #{issue['number']}: {error}"
                )

        self._write(
            f"suggest closing #{issue['number']} as a duplicate of #{original['number']}",
            suggest,
        )

    def reopen(self, number: int) -> None:
        self._write(
            f"reopen #{number}",
            lambda: self.rest(
                f"issues/{number}", method="PATCH", data={"state": "open"}
            ),
        )

    def lock(self, number: int) -> None:
        """Lock the conversation of an issue as resolved; only those who may push
        can comment then."""
        self._write(
            f"lock #{number} (resolved)",
            lambda: self.rest(
                f"issues/{number}/lock",
                method="PUT",
                data={"lock_reason": "resolved"},
            ),
        )

    def set_milestone(self, number: int, title: str, due: str) -> None:
        """File the issue under the milestone `title`, a closed one made when missing."""

        def assign() -> None:
            milestones = self.rest("milestones?state=all&per_page=100", pages=True)
            found = next((item for item in milestones if item["title"] == title), None)
            if found is None:
                found = self.rest(
                    "milestones",
                    method="POST",
                    data={
                        "title": title,
                        "state": "closed",
                        "description": f"The issues that {title} fixed.",
                        "due_on": due,
                    },
                )
            self.rest(
                f"issues/{number}", method="PATCH", data={"milestone": found["number"]}
            )

        self._write(f"set the milestone {title} on #{number}", assign)

    def dismiss_alert(self, number: int, reason: str, comment: str) -> None:
        self._write(
            f"dismiss alert #{number} as {reason}",
            lambda: self.rest(
                f"code-scanning/alerts/{number}",
                method="PATCH",
                data={
                    "state": "dismissed",
                    "dismissed_reason": reason,
                    "dismissed_comment": comment[:280],
                },
            ),
        )

    def create_label(self, label: Label) -> bool:
        """Create a label, and say whether this call created it.

        Another workflow may have created it after the labels were read, such as the
        settings bot of the blueprint, which a push that changes labels.toml starts
        as well. GitHub refuses to create it again, so the label then gets its color
        and its description as one that existed, and the run goes on.
        """
        exists = False

        def create() -> None:
            nonlocal exists
            try:
                self.rest(
                    "labels",
                    method="POST",
                    data={
                        "name": label.name,
                        "color": label.color,
                        "description": label.description,
                    },
                )
            except GitHubError as error:
                if not error.already_exists():
                    raise
                exists = True

        self._write(f"create label {label.name}", create)
        # The labels read before lack it.
        self._labels = None
        if exists:
            # GitHub created nothing, so the summary does not say so.
            self.writes[-1] = f"found label {label.name}, created a moment before"
            # The other workflow may have created it in another case.
            self.update_label(label, rename=True)
        return not exists

    def update_label(
        self, label: Label, current: str | None = None, *, rename: bool = False
    ) -> None:
        """Set the color and the description of a label, and its name where GitHub
        has it as `current`, in another case, or may have it so (`rename`)."""
        name = current or label.name
        data = {"color": label.color, "description": label.description}
        if rename or name != label.name:
            data["new_name"] = label.name
        self._write(
            f"update label {name}",
            lambda: self.rest(
                f"labels/{quote(name, safe='')}", method="PATCH", data=data
            ),
        )
