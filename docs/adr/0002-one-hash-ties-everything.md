# 0002. One hash ties tests, review, approval and publishing together

## Context
Between "the human looked at the code" and "the code is published" the code can change, for example
because a second person asked for changes. This is a time-of-check to time-of-use bug.

## Decision
A `Patch` carries a hash of its code. The test report, the review and the human's decision each name
the hash they are about. Our code writes it, never the model. The workflow refuses a decision about
another patch, and `publish` checks again that all four agree.

A new draft also clears the old report, review and decision.

## Alternatives rejected
- **Approve the run instead of the patch.** Simpler, and exactly the bug.
- **Trust the graph's order.** Correct today. The check costs a few lines and keeps holding after the
  next edit to the graph.

## Consequences
The reviewer of a patch has to pass its hash on the command line. `team status` prints the command.
