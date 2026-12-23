# 0003. Publishing is one atomic "create this branch if it does not exist"

## Context
Temporal runs an activity at least once. If a worker dies after publishing but before reporting it,
publishing runs again.

## Decision
The branch name comes from the run's id. Git objects are written first, which nobody can see, and then
`git update-ref <branch> <commit> 000…0` creates the branch only if it does not exist. If it does and
holds the same file, the existing commit is returned. If it holds something else, publishing fails.

## Alternatives rejected
- **Look first, then create.** Two workers can both look before either creates.
- **`git checkout` and `git commit`.** Touches the user's working directory.
- **Keep a table of finished publishes.** A second system that can disagree with the first.

## Consequences
The same trick is needed for any other target. A pull request API, for example, has to accept an
idempotency key or be searched by branch name first.
