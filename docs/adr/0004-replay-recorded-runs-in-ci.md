# 0004. Replay recorded runs in CI

## Context
A run may wait for a week. If the workflow code changes in that week, replaying its history can take a
different path than the one recorded. Temporal then stops the run with a non-determinism error. Ordinary
tests do not see this, because they start new runs.

## Decision
`tests/histories/` holds four recorded runs: waiting after a reminder, changed and published, rejected, and
expired. CI replays them against the
current code. After a deliberate change, record new files and keep the old ones for as long as runs of
that version can be waiting (7 days).

## Consequences
- An incompatible change needs `workflow.patched` or worker versioning. The test says when.
- Checked by breaking it: without the review step, the replays fail.
- Paths that no recording covers are not protected. A new branch in the workflow needs a new recording.
