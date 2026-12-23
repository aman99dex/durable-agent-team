# What broke

Kept while building. Temporal 1.38 (Python SDK), LangGraph 1.3, Windows 11.

## 1. The three-day test never finished
Temporal's test server can skip time, but not while a workflow has unfinished work. The first worker had
stopped, and the server was still offering the next task to it, because workers keep a private
("sticky") queue for runs they hold in memory. Tests now run with `max_cached_workflows=0`. That has a
second benefit: every step replays the whole history, so non-deterministic code shows up at once.

## 2. Queries need a worker
A test asked for a run's state after stopping the worker and waited forever. The server has the
history but not the state. Only a worker can compute that. The same is true in production: with no worker
running, `team status` cannot answer.

## 3. The Coder's tests could be fooled
In the first design, the sandbox would have run the cases and printed the score. Code that prints
"passed" would pass. Answers are now compared outside. [ADR 0005](adr/0005-expected-answers-stay-outside.md).

## 4. Retries multiplied
The Anthropic SDK retries by itself, and Temporal retries the activity: with 3 and 5 tries, 15 calls for one
question. Retries are now off in the SDK. Errors that cannot improve, such as a bad key, are not retried
at all.

## 5. `team status` crashed on a review
A model wrote a character that the Windows console's code page does not have. The run was fine, and the
tool to look at it was not. Unknown characters are now printed as escapes.

## 6. LangGraph warned about our own types
Its serializer warns about classes it does not know and will refuse them in a later version. The
workflow lists the contract types it may load.

## 7. A missing sandbox was found after paying
The first live run would have paid for research and a draft, and then failed because Docker had no
image. The worker now runs an empty program in the sandbox before it accepts work.

## 8. Four runs seemed to be lost
After starting several runs at once, `team status` said "workflow not found" for all but the last. For a
project about durability that is the worst message. `temporal workflow list` showed every run alive. My
shell script had read the ids from a file with Windows line endings and asked for `name\r`. Ask the
system of record before believing the tool on top of it.

One of the six `start` calls also failed, with "Namespace default is not found". The laptop was
overloaded by a compiler at that moment. I did not find the exact cause. The caller got an error and
no run was created, so nothing was lost.

## 9. The Coder could read the hidden tests
Found in review. All inputs were in one file in the sandbox. `raise SystemExit(open("cases.json").read())` put
them into the error message, which goes to the Coder. Hidden cases now have their own container.

## 10. A human's request was forgotten after one failed draft
Found in review. A new draft clears everything said about the old one, and the comment went with it. If the first
draft after "ASCII digits only" failed a test, the second no longer knew about it. Requests are now kept until the
end, and the Reviewer sees them too. My first test for this proved nothing: the scripted draft's own notes contained
the words the test looked for.

## 11. A failed run was "working" forever
Found in review. The status came from the workflow's own memory, and a workflow that crashes cannot update it. `team
status` now asks the server first.

## 12. Refusals looked like broken JSON
Found in review. The SDK's `messages.parse` reads the text before anyone can look at `stop_reason`. A refusal was
therefore asked, and paid for, five times. The code now checks `stop_reason` itself.

## 13. LangGraph changed a tuple into a list
Only after a resume: its checkpoint format has no tuples. The reducer then tried to add a tuple to a list. The state
uses a list now. The recording script for the replay tests found it, the first code to resume with that field.
