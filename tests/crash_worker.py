"""A worker for test_crash.py. Hangs in the given role so that the test can kill it there."""

import asyncio
import sys
from pathlib import Path

from support import SCRIPT, Journal, RecordingModel, check_in_process

from durable_agent_team.worker import connect, make_worker


class HangingModel(RecordingModel):
    async def ask(self, role, turn, prompt, reply):
        answer = await super().ask(role, turn, prompt, reply)
        if role == sys.argv[3]:
            self.journal.add("hanging")
            await asyncio.sleep(3600)
        return answer


async def main() -> None:
    journal = Journal(Path(sys.argv[2]))

    def check(task, patch):
        journal.add("check")
        return check_in_process(task, patch)

    def publish(*_):
        journal.add("publish")
        return "c0ffee"

    await make_worker(await connect(sys.argv[1]), HangingModel(SCRIPT, journal), check, publish).run()


asyncio.run(main())
