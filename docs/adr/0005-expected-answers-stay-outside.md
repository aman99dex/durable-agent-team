# 0005. Expected answers stay outside the sandbox

## Context
The Coder is rewarded for passing tests. Generated code can read files, patch the test runner or print
a success message. This does not need bad intent.

## Decision
Only the inputs enter the sandbox. The code's return values come out, and are compared with the expected
answers on our side. Some cases are hidden: the Coder learns that one failed, but not its input.
Hidden cases run in a second container of their own, and nothing that container prints is passed on.

## Alternatives rejected
- **Run pytest in the sandbox.** The code under test and the judge would share a process.

## Consequences
- The code can still write its own output line and forge *return values*. It then has to know the right
  answers, which is the task.
- The Coder sees how many hidden cases failed and their numbers, for each draft. That is a small leak: it can
  tell whether a change helped.
- Two containers per check instead of one, a bit over a second more.
- My first version used one container for all cases. Code could read the hidden inputs there and show them to the
  Coder in an error message. A review found it, and a test now tries four ways.