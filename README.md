<img src="docs/banner.svg" width="100%" alt="Durable Agent Team. Kill the worker, the work carries on: the Reviewer is killed, a new worker runs only that step again, you approve, and the result becomes a Git branch.">

# Durable Agent Team: a multi-agent coding team on Temporal and LangGraph

Three AI agents write a Python function together. A Researcher writes a brief, a Coder writes the
code, a sandbox runs it, a Reviewer looks for bugs, and a human approves. The result becomes a Git
branch.

[LangGraph](https://langchain-ai.github.io/langgraph/) decides who works next.
[Temporal](https://temporal.io) makes sure the work survives: kill the worker in the middle of a
review, or answer three days later, and the run continues where it was, without paying for the
finished steps again.

```mermaid
flowchart LR
    T[Task + cases] --> R[Researcher]
    R -- Brief --> C[Coder]
    C -- Patch --> S["Sandbox<br/>(gVisor)"]
    S -- "CheckReport: failed" --> C
    S -- "CheckReport: ok" --> V[Reviewer]
    V -- "Review: blocking" --> C
    V -- "Review: ok" --> H{"Human<br/>up to 7 days"}
    H -- "request_changes" --> C
    H -- "Decision: approve" --> P[Git branch]
    H -- reject / no answer --> E[end]
```

Every arrow label is a Pydantic model from [`contracts.py`](src/durable_agent_team/contracts.py).
Agents never read each other's free-form chat. A reply with a missing, extra or mistyped field fails
at that step and is asked for again.

## What can go wrong, and what happens

| Failure | Result | Test |
|---|---|---|
| Worker killed during a review | Another worker repeats that review. Research and drafts are not paid for again | `test_killed_worker_continues_at_the_same_node` |
| Human answers after 3 days, worker restarted meanwhile | Run continues, 3 daily reminders were sent | `test_three_day_pause_across_a_worker_restart` |
| Nobody answers | Expires after 7 days | `test_expires_when_nobody_answers` |
| Human approves a patch that has since changed | Refused: a decision names the patch's hash | `test_an_approval_only_counts_for_the_patch_the_human_saw` |
| Publish runs twice | One commit | `test_publish_twice_makes_one_commit_and_leaves_the_checkout_alone` |
| Code prints "all tests passed" | Fails: answers are compared outside the sandbox | `test_forged_output_does_not_pass` |
| Coder and Reviewer never agree | Stops after 4 drafts, until a human asks for more | `test_gives_up_after_max_attempts` |
| The model's API is down | Tried again for about an hour | |
| The API rejects the key, or the model refuses | Fails at once, without paying again | `test_hopeless_errors_are_not_retried` |
| Generated code prints the hidden test inputs | The Coder never sees them | `test_code_cannot_show_the_hidden_inputs_to_the_coder` |
| New code cannot replay four recorded runs (waiting, changed and published, rejected, expired) | CI fails | `test_runs_recorded_earlier_still_replay` |

## Quick start

Needs [uv](https://docs.astral.sh/uv/), Docker and Git. This demo replays scripted replies, so it
needs no API key.

```bash
docker compose up -d                       # Temporal, web UI on http://localhost:8233
docker pull "$(uv run python -c 'from agent_code_sandbox.sandbox import IMAGE; print(IMAGE)')"
git init /tmp/target && git -C /tmp/target commit --allow-empty -m start

uv run team worker --repo /tmp/target --script tasks/parse_duration.script.json --runtime runc
```

In a second terminal:

```bash
uv run team start tasks/parse_duration.json --id demo
uv run team status demo                    # shows the code and the exact approve command
uv run team decide demo approve --patch <hash> --by you
git -C /tmp/target show agent/demo
```

Stop the worker with Ctrl+C at any point and start it again.

For real agents set `ANTHROPIC_API_KEY` and leave out `--script`. `--runtime runc` shares the
host's kernel with the generated code. Without it the worker insists on
[gVisor](https://gvisor.dev/docs/user_guide/install/).

## Cost and speed

Five live runs, recorded shortly before the last fixes, with Claude Haiku 5.5 (low effort), all five at the same time on one laptop. This is a
handful of runs, not a benchmark.

| Task | Drafts | Tokens | Time to sign-off |
|---|---|---|---|
| merge_ranges | 1 | 4,811 | 81 s |
| merge_ranges | 1 | 4,909 | 72 s |
| cron_matches | 1 | 8,701 | 71 s |
| cron_matches | 2 | 13,252 | 79 s |
| parse_duration | 1 | 5,810 | 45 s |

At $0.10 / $0.50 per million input / output tokens, the most expensive run cost less than $0.007. The
second cron_matches run is the loop at work: a hidden case failed, the Coder was told only that, and
the second draft passed.

## Limits

- A model that is asked for changes gets up to 4 more drafts each time. Only the human bounds the total.
- One function in one file. The point is the coordination, not a coding benchmark.
- "At most once" holds for publishing. A model call that finished just before a crash, but was not yet
  recorded, is paid for again.
- A `return` value has to be JSON. Exceptions as expected results are not supported.
- The name in `--by` is not checked. Whoever can reach Temporal can approve. Put it behind your login.
- Task, code and review are stored in Temporal's history in plain text. Use a payload codec if they are secret.
- `docker-compose.yml` starts Temporal's development server. Production needs a cluster or Temporal Cloud.
- Tests check the plumbing with scripted replies. They say nothing about how good the model's code is.

## Tests

```bash
uv run pytest -q                                        # downloads a Temporal test server once
TEAM_SANDBOX_RUNTIME=runc uv run pytest -q tests/test_sandbox.py
```

CI also runs the sandbox tests on gVisor.

## Read more

[`docs/WHAT_BROKE.md`](docs/WHAT_BROKE.md) · [`docs/adr/`](docs/adr/) · [`LEARN.md`](LEARN.md), the project taught from zero

## Related projects

- [agent-approval-gate](https://github.com/aman99dex/agent-approval-gate): human approval before an agent does anything risky
- [agent-code-sandbox](https://github.com/aman99dex/agent-code-sandbox): run AI-generated Python safely in gVisor
- [trajectory-eval-gate](https://github.com/aman99dex/trajectory-eval-gate): CI checks for an agent's tool calls

## License

[MIT](LICENSE).
