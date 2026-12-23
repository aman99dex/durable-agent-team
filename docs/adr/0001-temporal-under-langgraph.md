# 0001. Temporal under LangGraph

## Context
The team loops, branches and waits for a human for up to a week. Processes restart more often than that.

## Decision
LangGraph describes the graph. Temporal runs it, through the `temporalio-langgraph` plugin. Nodes that
do I/O are Temporal activities. Routing and the human pause run inside the workflow.

LangGraph's checkpointer is `InMemorySaver`. That looks wrong for a durable system and is not:
Temporal rebuilds the workflow's memory, the checkpointer included, by replaying the history.

## Alternatives rejected
- **LangGraph with a Postgres checkpointer.** Saves state after each step, but nothing notices that a
  process died and starts it again. Timers, retries and that supervision would be ours to write.
- **Temporal without LangGraph.** Works, and has one dependency less. The graph is then spread over
  `if` and `while` statements. With six nodes this is a close call.

## Consequences
- Code that runs in the workflow must be deterministic, and changing it can break waiting runs
  ([ADR 0004](0004-replay-recorded-runs-in-ci.md)).
- The plugin is young. The version range is pinned below 2.
