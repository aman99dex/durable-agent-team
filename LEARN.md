# LEARN: a durable agent team from zero

Each section is one idea and climbs the same ladder: **analogy**, **plain words**, **example**,
**deeper**, **code**, **why**, **interview**. Take one section at a time.

1. Why several agents
2. Typed handoffs
3. The graph
4. Why a long-running program is hard
5. Durable execution
6. Workflow and activity
7. Replay and determinism
8. Heartbeats and timeouts
9. Retries, and what they cost
10. At least once, and idempotency
11. Waiting for a human
12. Approving exactly what you saw
13. Tests that cannot be cheated
14. Changing code under a running workflow
15. Testing three days in a second
16. The project in two minutes

---

## 1. Why several agents

**Analogy.** A writer who proofreads their own text misses mistakes. A second person does not.

**Plain words.** An agent here is one call to a language model with a role and a fixed answer format.
The Researcher clarifies the task, the Coder writes, the Reviewer looks for bugs.

**Example.** In a live run the Reviewer noticed that `parse_duration` accepted Arabic digits. No test asked.

**Deeper.** More agents also mean more cost, more waiting and more places to fail. The Reviewer gets a
fresh context: it sees the brief and the code, not the Coder's reasoning. That is its value.

**Code.** The three roles are three strings in `SYSTEM` in `model.py`.

**Why.** Split work when the parts need different information, not because more agents sound better.

**Interview.** *"When would you not use several agents?"* When one call does the job. I measure first.

## 2. Typed handoffs

**Analogy.** A form with required boxes, instead of a sticky note.

**Plain words.** Agents pass each other objects with fixed fields. If a field is missing, the handoff fails there.

**Example.** The Reviewer must return `findings` and `summary`. An answer without `summary` is refused and asked again.

**Deeper.** Without this, a vague answer travels on and causes a strange result three steps later. The
models are also *strict* (the text `"3"` is not the number 3) and *frozen* (nobody changes them later).
Some facts are not left to the model at all: `approved` is computed from the findings, so the model
cannot list a serious bug and approve anyway.

**Code.** `contracts.py`, and `messages.parse(output_format=...)` in `model.py`.

**Why.** An error is cheapest where it happens.

**Interview.** *"How do your agents communicate?"* Through strict data types, checked at every step.

## 3. The graph

**Analogy.** A board game: squares, and rules for which square comes next.

**Plain words.** LangGraph runs functions called *nodes*. All read and update one *state*. *Edges* say what follows.

**Example.** After `check`: tests failed → `code`. Tests passed → `review`.

**Deeper.** The graph has loops, and a loop with a language model in it can go on forever, at a price.
Every loop here passes through `code`, and `code` counts. After 4 drafts it stops, unless a human asks for more.

**Code.** `build_graph` and `after_check` in `graph.py`.

**Why.** The model does the thinking. Plain code decides what happens next, so it can be tested.

**Interview.** *"How do you stop an agent loop?"* One counter in a place that every loop has to pass.

## 4. Why a long-running program is hard

**Analogy.** Cooking a dish that takes a week, in a kitchen with power cuts.

**Plain words.** A program keeps its place in memory. When it stops, the place is gone.

**Example.** The research and two drafts are done. The process dies. A simple program starts again and pays again.

**Deeper.** You can save after each step. Then you need someone to notice the crash, load the state,
continue, handle two processes doing the same, and wake things up after days. That is a workflow engine.

**Why.** Deployments alone restart processes daily. A wait of a week will meet several.

**Interview.** *"Why not a cron job and a status column?"* Fine for two steps. By the fifth you have
written a poor workflow engine.

## 5. Durable execution

**Analogy.** A ship's log. A new captain reads it from the top and knows exactly where things stand.

**Plain words.** Temporal writes down every finished step. If the program dies, another one reads the log and continues.

**Example.** `test_killed_worker_continues_at_the_same_node` kills a real process during the review. A
second one repeats the review, and nothing before it.

**Deeper.** The *server* keeps the log (the *event history*) and hands out tasks. *Workers* are your
processes and do the work. The server never runs your code. Workers hold nothing that matters.

**Code.** `workflow.py`. It looks like an ordinary function, with a `while` loop that may last a week.

**Interview.** *"What does Temporal give you?"* A function that survives its process.

## 6. Workflow and activity

**Analogy.** The manager decides and writes nothing but decisions. Workers do things in the world.

**Plain words.** The *workflow* decides what happens next. *Activities* touch the world: call a model, run a sandbox, write to Git.

**Example.** `review` is an activity. `after_review`, which only looks at the result, runs in the workflow.

**Deeper.** The result of an activity is saved in the log. The workflow is run again from the start
when needed, so it must not touch the world itself.

**Code.** `metadata={"execute_in": "activity"}` or `"workflow"` on each node in `graph.py`.

**Interview.** *"Where do you call the LLM?"* Always in an activity. It is slow, it fails, and it never answers twice the same.

## 7. Replay and determinism

**Analogy.** Following an old recipe card with the notes of what happened. At each step you read the note instead of cooking again.

**Plain words.** To rebuild its memory, a worker runs the workflow code from the start. Finished activities are not run. Their saved results are used.

**Example.** This is why LangGraph's in-memory checkpointer is enough. Replay fills it again.

**Deeper.** It only works if the code makes the same decisions each time. So: no clock, no random
numbers, no network in workflow code. Temporal has its own versions for time and randomness.

**Code.** The tests set `max_cached_workflows=0`, which forces a replay at every step.

**Interview.** *"What is the most common Temporal bug?"* Non-determinism: the code, replayed, asks for something else than the log says.

## 8. Heartbeats and timeouts

**Analogy.** A diver tugs the rope now and then. If the tugs stop, you do not wait until the air should have run out.

**Plain words.** While it works, an activity says "still alive" every 2 seconds. After 10 seconds of silence another worker takes over.

**Example.** A review may take 120 seconds. Without heartbeats, a crash after one second is noticed after 120.

**Code.** `_alive` and `heartbeat_timeout` in `graph.py`.

**Why.** The server cannot see a crash. It can only see silence.

**Interview.** *"How is a dead worker detected?"* By a missed heartbeat or a timeout, never directly. It may even still be running.

## 9. Retries, and what they cost

**Analogy.** Calling a busy number again makes sense. Calling a wrong number again does not.

**Plain words.** Temporary errors are tried again, with growing pauses. Permanent ones are not.

**Example.** An overloaded API: retry. A wrong key: stop at once.

**Deeper.** There is a third kind: the model answered, but unusably. Each such try costs money, so there are 5, not 60. Two layers that both retry multiply. With 3 tries in the SDK, every attempt by Temporal becomes 3 calls. One layer should own it.

**Code.** `max_retries=0` and `non_retryable=True` in `model.py`.

**Interview.** *"Who retries?"* Exactly one layer, the one that remembers.

## 10. At least once, and idempotency

**Analogy.** You post a letter and are hit on the head. Did you post it? To be safe you post it again. The receiver must cope with two.

**Plain words.** If a worker dies after doing something but before saying so, it is done again. *Idempotent* means the second time changes nothing.

**Example.** Publishing creates the branch `agent/<run>` only if it does not exist. The second attempt finds it and returns the same commit.

**Deeper.** "Exactly once" across two systems is not possible in general. "At least once" plus an
idempotent action looks the same from outside. The check and the creation must be one atomic
operation, or two workers can slip between them.

**Code.** `git update-ref <ref> <commit> 000…0` in `publish.py`.

**Interview.** *"How do you get exactly once?"* I do not. I make the second time harmless.

## 11. Waiting for a human

**Analogy.** A form in a tray with an alarm clock on it, not a clerk standing next to it for three days.

**Plain words.** `interrupt()` pauses the graph. Temporal keeps a timer. No process has to stay running for it.

**Example.** A reminder each day, and the end after seven.

**Deeper.** The answer arrives as a Temporal *Update*: a request with a check and a reply. A *Signal* would be
fire-and-forget, so the human would never learn that the decision was refused. On resume, LangGraph runs
the paused node again from its first line. Nothing may stand before `interrupt()` that must not happen twice.

**Code.** `sign_off` in `graph.py`, `_ask_human` and `decide` in `workflow.py`.

**Interview.** *"Signal, query or update?"* Query reads. Signal tells. Update tells and answers.

## 12. Approving exactly what you saw

**Analogy.** You sign page 3 of a contract. Someone swaps page 3.

**Plain words.** Each version of the code has a fingerprint. An approval names the fingerprint and counts for nothing else.

**Example.** Ann opens version 1. Ben asks for changes and version 2 appears. Ann's late approval is refused.

**Deeper.** This bug family is called *time of check to time of use*. The fingerprint is a SHA-256 hash: change one letter and it differs.

**Code.** `require_one_patch` in `graph.py`.

**Interview.** *"What does your human in the loop approve?"* A hash, not a run.

## 13. Tests that cannot be cheated

**Analogy.** An exam where the answer key is in another building.

**Plain words.** The generated code gets the inputs and returns its answers. The comparison happens outside.

**Example.** Code that prints "all tests passed" fails. Hidden cases run in a second container, because in the first version the code could read them and quote them in an error.

**Deeper.** Anything rewarded for passing tests may find a way to pass them without solving the task
(*reward hacking*). Hidden cases help further: the Coder learns that one failed, not what is in it, so it cannot write an `if` for it.

**Code.** `grade` in `checks.py`. The sandbox itself is my project `agent-code-sandbox`.

**Interview.** *"Can the agent game your tests?"* It can forge its answers. They then have to be the right ones.

## 14. Changing code under a running workflow

**Analogy.** Replacing the rule book while a game is on.

**Plain words.** A run that started on Monday may continue on Friday with new code. If the new code disagrees with the log, the run is stuck.

**Example.** Remove the review step, and every waiting run breaks.

**Deeper.** Ordinary tests start new runs and see nothing. So four recorded histories are stored in the repo and replayed in CI. They protect only the paths they took.

**Code.** `test_runs_recorded_earlier_still_replay`.

**Interview.** *"How do you deploy workflow changes?"* Replay old histories in CI. If they fail, use patching or worker versioning.

## 15. Testing three days in a second

**Analogy.** Turning the hands of the clock instead of waiting.

**Plain words.** Temporal's test server jumps ahead when everyone is only waiting.

**Example.** The seven-day expiry is tested in seconds.

**Deeper.** The crash test does the opposite: real processes, really killed. A crash simulated with an
exception would still run clean-up code, and a real one does not.

**Code.** `test_durability.py`.

**Interview.** *"How did you test durability?"* I killed the process, and checked which steps ran again.

## 16. The project in two minutes

"Three agents write a small Python function: one clarifies, one codes, one reviews. Code runs in a
gVisor sandbox, and a human approves before it becomes a Git branch.

LangGraph describes the flow, Temporal makes it durable. I killed a worker in the middle of a review, and
only that review ran again. The wait for a human can last a week without any process staying up.

Three details I care about. Every handoff is a strict type. The approval is tied to a hash of the code, so
nobody can approve one version and publish another. And the expected answers never enter the sandbox.

The hardest part was not the crash. It was deploying new code while old runs wait. So CI replays recorded
histories, and fails if a change would break them.

A run costs less than a cent with Claude Haiku. It writes one function, not a product."
