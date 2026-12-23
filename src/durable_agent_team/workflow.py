"""The durable part: runs the graph, and waits for a human for as long as it takes."""

import re
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from langgraph.types import Command
    from pydantic import BaseModel
    from temporalio.langgraph import graph

    from .contracts import Brief, CheckReport, Decision, Finding, Outcome, Patch, Review, Task

GRAPH = "team"
REMIND_EVERY = timedelta(days=1)
GIVE_UP_AFTER = timedelta(days=7)
RUN_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,80}")  # becomes a Git branch name


class View(BaseModel):
    """What `team status` shows."""

    phase: str = "working"
    patch: Patch | None = None
    report: CheckReport | None = None
    review: Review | None = None
    reminders: int = 0


@activity.defn
async def remind(run_id: str, patch_sha: str, count: int) -> None:
    activity.logger.warning("%s is waiting for a decision on patch %s (reminder %d)", run_id, patch_sha, count)


@workflow.defn
class TeamWorkflow:
    def __init__(self) -> None:
        self._view = View()
        self._decision: Decision | None = None

    @workflow.run
    async def run(self, task: Task) -> Outcome:
        run_id = workflow.info().workflow_id
        if not RUN_ID.fullmatch(run_id):
            # Checked now. Finding out when Git refuses the name would be days too late.
            raise ApplicationError(f"workflow id {run_id!r} is not usable as a branch name", non_retryable=True)

        # In memory is enough: Temporal rebuilds it by replaying the history.
        serde = JsonPlusSerializer(allowed_msgpack_modules=[Task, Brief, Patch, CheckReport, Finding, Review, Decision])
        app = graph(GRAPH).compile(checkpointer=InMemorySaver(serde=serde))
        config: Any = {"configurable": {"thread_id": run_id}}
        state = await app.ainvoke({"task": task}, config)
        while "__interrupt__" in state:
            decision = await self._ask_human(state)
            if decision is None:
                return self._finish(state, "expired", f"nobody decided within {GIVE_UP_AFTER.days} days")
            state = await app.ainvoke(Command(resume=decision), config)

        if state.get("commit"):
            return self._finish(state, "published")
        if state.get("decision"):
            return self._finish(state, "rejected", f"{state['decision'].by}: {state['decision'].comment}")
        return self._finish(state, "gave_up", "no draft passed the tests and the review")

    async def _ask_human(self, state: dict[str, Any]) -> Decision | None:
        self._decision = None
        self._view = View(phase="waiting_for_human", patch=state["patch"], report=state["report"], review=state["review"])
        reminders = GIVE_UP_AFTER // REMIND_EVERY
        for count in range(1, reminders + 1):
            try:
                await workflow.wait_condition(lambda: self._decision is not None, timeout=REMIND_EVERY)
                break
            except TimeoutError:
                if count == reminders:
                    self._view.phase = "expired"
                    return None
                self._view.reminders = count
                await workflow.execute_activity(
                    remind, args=[workflow.info().workflow_id, state["patch"].sha, count],
                    start_to_close_timeout=timedelta(seconds=30),
                )
        self._view.phase = "working"
        return self._decision

    def _finish(self, state: dict[str, Any], status: Any, reason: str = "") -> Outcome:
        self._view.phase = status
        return Outcome(status=status, attempts=state["drafts"], tokens=state["tokens"], commit=state.get("commit"), reason=reason)

    @workflow.query
    def view(self) -> View:
        return self._view

    @workflow.update
    async def decide(self, decision: Decision) -> str:
        self._decision = decision
        return f"{decision.action} recorded for patch {decision.patch_sha}"

    @decide.validator
    def _may_decide(self, decision: Decision) -> None:
        # Raising here refuses the update before anything is written to the history.
        if self._view.phase != "waiting_for_human" or self._decision is not None:
            raise ValueError("this run is not waiting for a decision")
        if decision.patch_sha != self._view.patch.sha:
            raise ValueError(f"you looked at patch {decision.patch_sha}, but the current one is {self._view.patch.sha}")
        if decision.action == "request_changes" and not decision.comment.strip():
            raise ValueError("say what to change")
