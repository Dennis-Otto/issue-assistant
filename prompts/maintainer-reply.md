## Your task: does issue #{issue} now wait for its reporter?

A maintainer commented on issue #{issue}. `{context}/comment.md` holds that comment, the one you judge, last; comments of the maintainers from the hour before it stand above it, each below a heading of its own, and count as one with it: "the comment" below means them all. `{context}/issue.md` holds the issue and its comments, for the conversation around it. Read both. Judge the comment of comment.md, even when issue.md shows newer comments after it.

`waiting_for_reporter` is true only when the maintainer's comment in comment.md asks the reporter, or the people affected, for information, a test, a confirmation or another action, and progress depends on the answer. It is false for announcements, explanations, thanks, plans, answers without a question, questions to other people and rhetorical questions, and when comment.md holds no comment.

An issue that waits for its reporter gets a reminder, and it closes when no answer comes. So an invitation is no reason to wait: `waiting_for_reporter` is false when the comment leaves the reporter free to answer or not, such as a test "if you have a moment" or "no rush", or "I'd be glad to hear how it goes", and when the comment itself says how the work goes on without them.

`reason` explains the decision in one English sentence. Don't investigate in the repository for this task.
