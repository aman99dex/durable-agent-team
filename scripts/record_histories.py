"""Record runs for test_runs_recorded_earlier_still_replay.

Run this after a deliberate change to the graph, and add files instead of replacing them
while runs started by the older version may still be waiting:

    uv run python scripts/record_histories.py v2
"""

import asyncio
import re
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "tests"))

from support import SCRIPT  # noqa: E402
from temporalio.contrib.pydantic import pydantic_data_converter  # noqa: E402
from temporalio.testing import WorkflowEnvironment  # noqa: E402
from test_team import Team, say, waiting  # noqa: E402

from durable_agent_team.workflow import TeamWorkflow  # noqa: E402


async def main(version: str) -> None:
    out = Path(__file__).parent.parent / "tests/histories"
    async with await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter) as env:
        team = Team(env.client, SCRIPT, Path(tempfile.mkdtemp()))
        async with team.worker():

            async def save(run, name: str) -> None:
                history = await run.fetch_history()
                text = re.sub(r'"identity": "[^"]*"', '"identity": "worker"', history.to_json())  # holds the host name
                (out / f"{version}-{name}.json").write_text(text, encoding="utf-8", newline="\n")

            run = await team.start()
            await waiting(run)
            await env.sleep(timedelta(days=1, hours=1))
            await save(run, "waiting")
            await run.execute_update(TeamWorkflow.decide, say(await waiting(run), "request_changes", "add a docstring"))
            await run.execute_update(TeamWorkflow.decide, say(await waiting(run)))
            await run.result()
            await save(run, "changed-published")

            run = await team.start()
            await run.execute_update(TeamWorkflow.decide, say(await waiting(run), "reject"))
            await run.result()
            await save(run, "rejected")

            run = await team.start()
            await run.result()
            await save(run, "expired")


asyncio.run(main(sys.argv[1]))
