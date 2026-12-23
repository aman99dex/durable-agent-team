"""The whole workflow on a real Temporal server, with scripted agents."""

import asyncio
import functools
import threading
import uuid

import pytest
from support import GOOD, SCRIPT, TASK, Journal, RecordingModel, check_in_process
from temporalio.client import WorkflowFailureError, WorkflowUpdateFailedError
from temporalio.exceptions import ApplicationError

from durable_agent_team.contracts import Decision
from durable_agent_team.graph import MAX_ATTEMPTS, MAX_BAD_REPLIES
from durable_agent_team.publish import publish
from durable_agent_team.worker import make_worker
from durable_agent_team.workflow import TeamWorkflow


class Team:
    def __init__(self, client, script, tmp_path, publish=lambda *_: "c0ffee"):
        self.client, self.queue = client, f"q-{uuid.uuid4().hex}"
        self.model = RecordingModel(script, Journal(tmp_path / "journal"))
        self.publish = publish

    def worker(self):
        # No cache: every step rebuilds the workflow from its history, so code that is not
        # deterministic fails here and not after the first restart in production.
        return make_worker(
            self.client, self.model, check_in_process, self.publish, task_queue=self.queue, max_cached_workflows=0,
        )

    async def start(self):
        return await self.client.start_workflow(TeamWorkflow.run, TASK, id=f"run-{uuid.uuid4().hex[:8]}", task_queue=self.queue)


async def waiting(handle):
    for _ in range(300):
        view = await handle.query(TeamWorkflow.view)
        if view.phase == "waiting_for_human":
            return view
        await asyncio.sleep(0.1)
    raise AssertionError(f"never waited for a human, phase {view.phase}")


def say(view, action="approve", comment="", patch=None):
    return Decision(patch_sha=patch or view.patch.sha, action=action, by="aman", comment=comment)


async def test_failed_tests_and_review_send_the_code_back_until_it_is_right(server, tmp_path, repo):
    team = Team(server.client, SCRIPT, tmp_path, functools.partial(publish, repo))
    async with team.worker():
        run = await team.start()
        view = await waiting(run)
        assert (view.report.passed, view.report.total) == (10, 10)
        await run.execute_update(TeamWorkflow.decide, say(view))
        outcome = await run.result()

    assert outcome.status == "published" and outcome.attempts == 3
    # Draft 1 fails the tests and never reaches the reviewer. Draft 2 passes and is refused there.
    assert team.model.journal.lines() == ["researcher", "coder", "coder", "reviewer", "coder", "reviewer"]


async def test_hidden_cases_stay_hidden_from_the_coder(server, tmp_path):
    team = Team(server.client, SCRIPT, tmp_path)
    async with team.worker():
        await waiting(await team.start())
    prompts = [p for role, p in team.model.prompts if role == "coder"]
    assert "a hidden case failed" in prompts[1]
    assert not any('"30m1h"' in p or '"1h1h"' in p for p in prompts)


@pytest.mark.parametrize("script", [
    {**SCRIPT, "coder": SCRIPT["coder"][:1]},  # never passes the tests
    {**GOOD, "reviewer": SCRIPT["reviewer"][:1]},  # passes them, but the reviewer is never happy
], ids=["tests", "review"])
async def test_gives_up_after_max_attempts(server, tmp_path, script):
    team = Team(server.client, script, tmp_path)
    async with team.worker():
        outcome = await (await team.start()).result()
    assert outcome.status == "gave_up" and outcome.attempts == MAX_ATTEMPTS


async def test_an_approval_only_counts_for_the_patch_the_human_saw(server, tmp_path):
    team = Team(server.client, {**GOOD, "coder": SCRIPT["coder"][1:]}, tmp_path)
    async with team.worker():
        run = await team.start()
        old = await waiting(run)
        await run.execute_update(TeamWorkflow.decide, say(old, "request_changes", "ASCII digits only"))
        for _ in range(300):
            if (new := await waiting(run)).patch.sha != old.patch.sha:
                break
            await asyncio.sleep(0.1)
        assert "ASCII digits only" in team.model.prompts[-2][1]

        with pytest.raises(WorkflowUpdateFailedError) as refused:
            await run.execute_update(TeamWorkflow.decide, say(old))
        assert "you looked at patch" in str(refused.value.cause)

        await run.execute_update(TeamWorkflow.decide, say(new))
        assert (await run.result()).status == "published"


async def test_a_human_request_stays_in_force_after_a_failed_draft(server, tmp_path):
    _, almost, final = SCRIPT["coder"]
    team = Team(server.client, {**GOOD, "coder": [almost, SCRIPT["coder"][0], final]}, tmp_path)
    async with team.worker():
        run = await team.start()
        await run.execute_update(TeamWorkflow.decide, say(await waiting(run), "request_changes", "please be strict"))
        for _ in range(300):
            if len(team.model.prompts) == 6:
                break
            await asyncio.sleep(0.1)
    told = [(role, "please be strict" in prompt) for role, prompt in team.model.prompts]
    assert told == [("researcher", False), ("coder", False), ("reviewer", False), ("coder", True), ("coder", True), ("reviewer", True)]


async def test_the_first_decision_counts(server, tmp_path):
    publishing = threading.Event()
    team = Team(server.client, GOOD, tmp_path, publish=lambda *_: "c0ffee" if publishing.wait(20) else "")
    async with team.worker():
        run = await team.start()
        view = await waiting(run)
        await run.execute_update(TeamWorkflow.decide, say(view))
        with pytest.raises(WorkflowUpdateFailedError):
            await run.execute_update(TeamWorkflow.decide, say(view, "reject"))
        publishing.set()
        assert (await run.result()).status == "published"


async def test_reject(server, tmp_path):
    team = Team(server.client, GOOD, tmp_path, publish=None)
    async with team.worker():
        run = await team.start()
        await run.execute_update(TeamWorkflow.decide, say(await waiting(run), "reject", "not needed"))
        outcome = await run.result()
    assert outcome.status == "rejected" and outcome.reason == "aman: not needed"


async def test_a_reply_that_breaks_the_contract_never_reaches_the_next_agent(fast_clock, tmp_path):
    bad = {**GOOD, "researcher": [{"requirements": ["x"], "edge_cases": [], "aproach": "typo"}]}
    team = Team(fast_clock.client, bad, tmp_path)
    async with team.worker():
        with pytest.raises(WorkflowFailureError):
            await (await team.start()).result()
    assert team.model.journal.lines() == ["researcher"] * MAX_BAD_REPLIES


async def test_an_error_that_retrying_cannot_fix_is_tried_once(server, tmp_path):
    team = Team(server.client, GOOD, tmp_path)

    async def ask(role, turn, prompt, reply):
        team.model.journal.add(role)
        raise ApplicationError("bad key", type="ModelRejected", non_retryable=True)

    team.model.ask = ask
    async with team.worker():
        with pytest.raises(WorkflowFailureError):
            await (await team.start()).result()
    assert team.model.journal.lines() == ["researcher"]
