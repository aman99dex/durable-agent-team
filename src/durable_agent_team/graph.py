"""The team as a LangGraph state machine.

    research -> code -> check -> review -> sign_off -> publish
                 ^        |         |          |
                 +--------+---------+----------+   (failed / blocking finding / human asks)

Every loop goes through `code`, and `code` counts attempts, so the loops are bounded by
MAX_ATTEMPTS. Nodes marked "activity" do I/O and run on a worker with retries. Routers
and `sign_off` run inside the workflow and are replayed, so they must be pure.
"""

import asyncio
import functools
from collections.abc import Awaitable, Callable
from datetime import timedelta
from operator import add
from typing import Annotated, Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ValidationError
from temporalio import activity
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

from .contracts import Brief, CheckReport, Decision, Draft, Patch, Review, Task, Verdict, fingerprint
from .model import BadReply, Model

MAX_ATTEMPTS = 4  # drafts per request; a human asking for changes starts a new request
MAX_BAD_REPLIES = 5  # each one was paid for


class State(BaseModel):
    task: Task
    brief: Brief | None = None
    patch: Patch | None = None
    report: CheckReport | None = None
    review: Review | None = None
    decision: Decision | None = None
    feedback: Annotated[list[str], add] = []  # what humans asked for, in force until the end
    commit: str | None = None
    attempts: int = 0  # since the last human request
    drafts: Annotated[int, add] = 0
    reviews: Annotated[int, add] = 0
    tokens: Annotated[int, add] = 0


Check = Callable[[Task, Patch], CheckReport]
Publish = Callable[[str, Task, Patch, str], str]


def build_graph(model: Model, check: Check, publish: Publish) -> StateGraph:
    async def research(s: State) -> dict:
        brief, tokens = await model.ask("researcher", 0, _show(s.task, exclude={"cases"}), Brief)
        return {"brief": brief, "tokens": tokens}

    async def code(s: State) -> dict:
        draft, tokens = await model.ask("coder", s.drafts, coder_prompt(s), Draft)
        # Whatever was said about the previous patch does not apply to this one.
        return {
            "patch": Patch.of(draft), "report": None, "review": None, "decision": None,
            "attempts": s.attempts + 1, "drafts": 1, "tokens": tokens,
        }

    async def check_node(s: State) -> dict:
        return {"report": await asyncio.to_thread(check, s.task, s.patch)}

    async def review(s: State) -> dict:
        prompt = "\n\n".join([_show(s.task, exclude={"cases"}), _show(s.brief), _show(s.patch), _show(s.report), *_feedback(s)])
        verdict, tokens = await model.ask("reviewer", s.reviews, prompt, Verdict)
        return {"review": Review(**dict(verdict), patch_sha=s.patch.sha), "reviews": 1, "tokens": tokens}

    async def sign_off(s: State) -> dict:
        # Runs again from its first line when resumed; there is nothing before interrupt() to repeat.
        decision = interrupt(s.patch.sha)
        asked = [decision.comment] if decision.action == "request_changes" else []
        return {"decision": decision, "feedback": asked, "attempts": 0}

    async def publish_node(s: State) -> dict:
        require_one_patch(s)
        run_id = activity.info().workflow_id
        return {"commit": await asyncio.to_thread(publish, run_id, s.task, s.patch, s.decision.by)}

    g = StateGraph(State)
    g.add_node("research", _alive(research), metadata=_activity(120))
    g.add_node("code", _alive(code), metadata=_activity(120))
    g.add_node("check", _alive(check_node), metadata=_activity(90))
    g.add_node("review", _alive(review), metadata=_activity(120))
    g.add_node("sign_off", sign_off, metadata={"execute_in": "workflow"})
    g.add_node("publish", _alive(publish_node), metadata=_activity(60))
    g.add_edge(START, "research")
    g.add_edge("research", "code")
    g.add_edge("code", "check")
    g.add_conditional_edges("check", after_check, ["review", "code", END])
    g.add_conditional_edges("review", after_review, ["sign_off", "code", END])
    g.add_conditional_edges("sign_off", after_sign_off, ["publish", "code", END])
    g.add_edge("publish", END)
    return g


def after_check(s: State) -> str:
    return "review" if s.report.ok else _again(s)


def after_review(s: State) -> str:
    return "sign_off" if s.review.approved else _again(s)


def after_sign_off(s: State) -> str:
    return {"approve": "publish", "request_changes": "code", "reject": END}[s.decision.action]


def _again(s: State) -> str:
    return "code" if s.attempts < MAX_ATTEMPTS else END


def require_one_patch(s: State) -> None:
    """Tests, review and approval must all be about the code we are about to publish."""
    seen = {
        "code": fingerprint(s.patch.code), "tests": s.report.patch_sha,
        "review": s.review.patch_sha, "approval": s.decision.patch_sha,
    }
    if set(seen.values()) != {s.patch.sha} or not s.report.ok or not s.review.approved or s.decision.action != "approve":
        raise ApplicationError(f"refusing to publish {s.patch.sha}: {seen}", type="PatchMismatch", non_retryable=True)


def coder_prompt(s: State) -> str:
    """The Coder sees the brief, the open examples, and what was wrong with its last patch."""
    examples = "\n".join(c.model_dump_json(exclude={"hidden"}) for c in s.task.cases if not c.hidden)
    parts = [_show(s.task, exclude={"cases"}), _show(s.brief), f"<examples>\n{examples}\n</examples>"]
    if s.patch:
        parts.append(_show(s.patch))
        if s.report and not s.report.ok:
            parts.append(_show(s.report))
        if s.review and not s.review.approved:
            parts.append(_show(s.review))
    return "\n\n".join([*parts, *_feedback(s)])


def _feedback(s: State) -> list[str]:
    return [f"<human_feedback>\n{comment}\n</human_feedback>" for comment in s.feedback]


def _show(contract: BaseModel, exclude: set[str] | None = None) -> str:
    name = type(contract).__name__.lower()
    return f"<{name}>\n{contract.model_dump_json(indent=1, exclude=exclude)}\n</{name}>"


def _activity(timeout_s: int) -> dict[str, Any]:
    return {
        "execute_in": "activity",
        "start_to_close_timeout": timedelta(seconds=timeout_s),
        # A killed worker is noticed after this long, not after the whole timeout.
        "heartbeat_timeout": timedelta(seconds=10),
        # Growing pauses, then once a minute: this outlasts an outage of about an hour.
        "retry_policy": RetryPolicy(initial_interval=timedelta(seconds=1), maximum_interval=timedelta(minutes=1), maximum_attempts=60),
    }


def _alive[S](node: Callable[[S], Awaitable[dict]]) -> Callable[[S], Awaitable[dict]]:
    """Send heartbeats while the node runs, and stop paying for a model that cannot answer in the agreed form."""

    async def beat() -> None:
        while not activity.is_cancelled():
            activity.heartbeat()
            await asyncio.sleep(2)

    @functools.wraps(node)
    async def wrapper(state: S) -> dict:
        beating = asyncio.create_task(beat())
        try:
            return await node(state)
        except (BadReply, ValidationError) as e:
            last = activity.info().attempt >= MAX_BAD_REPLIES
            raise ApplicationError(f"{node.__name__}: {e}", type="BadReply", non_retryable=last) from e
        finally:
            beating.cancel()

    return wrapper
