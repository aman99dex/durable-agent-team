"""Killed workers, multi-day waits, and code changes under a running workflow."""

import asyncio
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from support import GOOD, SCRIPT, TASK, Journal, check_in_process
from temporalio.client import WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer
from test_team import Team, say, waiting

from durable_agent_team.model import ScriptedModel
from durable_agent_team.worker import TASK_QUEUE, plugin
from durable_agent_team.workflow import TeamWorkflow

HERE = Path(__file__).parent


async def test_killed_worker_continues_at_the_same_node(server, tmp_path):
    journal = Journal(tmp_path / "journal")

    def worker(hang_in):
        return subprocess.Popen([sys.executable, HERE / "crash_worker.py", server.client.service_client.config.target_host, journal.path, hang_in])

    first = worker("reviewer")
    try:
        run = await server.client.start_workflow(TeamWorkflow.run, TASK, id="crash", task_queue=TASK_QUEUE)
        for _ in range(600):
            if "hanging" in journal.lines():
                break
            await asyncio.sleep(0.1)
    finally:
        first.kill()  # no cleanup, no goodbye
        first.wait()
    before = journal.lines()
    assert before == ["researcher", "coder", "check", "coder", "check", "reviewer", "hanging"]

    second = worker("nobody")
    try:
        view = await waiting(run)
        await run.execute_update(TeamWorkflow.decide, say(view))
        assert (await run.result()).status == "published"
    finally:
        second.kill()
        second.wait()
    # Only the interrupted review ran again. Research and the first two drafts were not paid for twice.
    assert journal.lines()[len(before):] == ["reviewer", "coder", "check", "reviewer", "publish"]


async def test_three_day_pause_across_a_worker_restart(fast_clock, tmp_path):
    team = Team(fast_clock.client, GOOD, tmp_path)
    async with team.worker():
        run = await team.start()
        await waiting(run)
        await fast_clock.sleep(timedelta(days=2, hours=1))
    calls = team.model.journal.lines()
    async with team.worker():  # new worker, empty memory: state comes from the history
        await fast_clock.sleep(timedelta(days=1))
        view = await run.query(TeamWorkflow.view)
        assert view.reminders == 3 and view.phase == "waiting_for_human"
        await run.execute_update(TeamWorkflow.decide, say(view))
        assert (await run.result()).status == "published"
    assert team.model.journal.lines() == calls
    history = await run.fetch_history()
    sent = [e for e in history.events if e.activity_task_scheduled_event_attributes.activity_type.name == "remind"]
    assert len(sent) == 3


async def test_expires_when_nobody_answers(fast_clock, tmp_path):
    team = Team(fast_clock.client, GOOD, tmp_path)
    async with team.worker():
        run = await team.start()
        assert (await run.result()).status == "expired"
        assert (await run.query(TeamWorkflow.view)).reminders == 6


@pytest.mark.parametrize("path", sorted((HERE / "histories").glob("*.json")), ids=lambda p: p.stem)
async def test_runs_recorded_earlier_still_replay(path):
    """Fails if a change to the graph or workflow would break runs that are waiting right now."""
    replayer = Replayer(
        workflows=[TeamWorkflow], data_converter=pydantic_data_converter,
        plugins=[plugin(ScriptedModel(SCRIPT), check_in_process, lambda *_: "")],
    )
    await replayer.replay_workflow(WorkflowHistory.from_json(path.stem, path.read_text(encoding="utf-8")))
