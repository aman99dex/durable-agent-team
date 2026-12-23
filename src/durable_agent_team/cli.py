import argparse
import asyncio
import functools
import logging
import os
import sys
import uuid
from pathlib import Path

from temporalio.client import WorkflowExecutionStatus, WorkflowFailureError, WorkflowUpdateFailedError
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError

from .contracts import Decision, Task
from .workflow import TeamWorkflow


async def worker(a: argparse.Namespace) -> None:
    from agent_code_sandbox import Sandbox

    from .checks import run_in_sandbox
    from .model import ClaudeModel, ScriptedModel
    from .publish import check_repo, publish
    from .worker import connect, make_worker

    # Fail now, not after paying for a draft that cannot be tested or published.
    check_repo(a.repo)
    Sandbox(runtime=a.runtime).run("pass")
    model = ScriptedModel.load(a.script) if a.script else ClaudeModel()
    if isinstance(model, ClaudeModel):
        await model.check()
    check = functools.partial(run_in_sandbox, runtime=a.runtime)
    print(f"worker {os.getpid()} ready", flush=True)
    await make_worker(await connect(a.address), model, check, functools.partial(publish, a.repo)).run()


async def start(a: argparse.Namespace) -> None:
    from .worker import TASK_QUEUE, connect

    task = Task.model_validate_json(a.task.read_text(encoding="utf-8"))
    run_id = a.id or f"{task.function}-{uuid.uuid4().hex[:8]}"
    # The id is also the branch name, so it can be used once.
    await (await connect(a.address)).start_workflow(
        TeamWorkflow.run, task, id=run_id, task_queue=TASK_QUEUE, id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
    )
    print(run_id)


async def status(a: argparse.Namespace) -> None:
    from .worker import connect

    handle = (await connect(a.address)).get_workflow_handle_for(TeamWorkflow.run, a.run)
    state = (await handle.describe()).status
    if state not in (WorkflowExecutionStatus.RUNNING, WorkflowExecutionStatus.COMPLETED):
        print(f"{a.run}: {state.name.lower()}")
        try:
            await handle.result()
        except WorkflowFailureError as e:
            cause = e.cause
            while cause:
                print(f"  {cause}")
                cause = cause.__cause__
        return
    view = await handle.query(TeamWorkflow.view)
    print(f"{a.run}: {view.phase}, {view.reminders} reminders")
    if view.phase == "waiting_for_human":
        print(f"tests: {view.report.passed}/{view.report.total}\nreview: {view.review.summary}")
        for f in view.review.findings:
            print(f"  {f.severity}: {f.message}")
        print(f"\n{view.patch.code}\n\nteam decide {a.run} approve --patch {view.patch.sha} --by NAME")
    elif view.phase != "working":
        print((await handle.result()).model_dump_json(indent=1))


async def decide(a: argparse.Namespace) -> None:
    from .worker import connect

    decision = Decision(patch_sha=a.patch, action=a.action, by=a.by, comment=a.comment)
    handle = (await connect(a.address)).get_workflow_handle_for(TeamWorkflow.run, a.run)
    print(await handle.execute_update(TeamWorkflow.decide, decision))


def main() -> None:
    p = argparse.ArgumentParser(prog="team", description="Researcher, Coder and Reviewer agents that survive crashes.")
    p.add_argument("--address", default=os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"))
    sub = p.add_subparsers(required=True)

    c = sub.add_parser("worker", help="run the agents")
    c.add_argument("--repo", type=Path, required=True, help="Git repository that receives approved code as branches")
    c.add_argument("--script", type=Path, help="replay model replies from this file instead of calling Claude")
    c.add_argument("--runtime", default="runsc", choices=["runsc", "runc"], help="runc shares the host kernel: development only")
    c.set_defaults(run_command=worker)

    c = sub.add_parser("start", help="give the team a task")
    c.add_argument("task", type=Path)
    c.add_argument("--id")
    c.set_defaults(run_command=start)

    c = sub.add_parser("status", help="show a run, and the code if it waits for you")
    c.add_argument("run")
    c.set_defaults(run_command=status)

    c = sub.add_parser("decide", help="answer a waiting run")
    c.add_argument("run")
    c.add_argument("action", choices=["approve", "request_changes", "reject"])
    c.add_argument("--patch", required=True, help="fingerprint of the patch you looked at")
    c.add_argument("--by", required=True)
    c.add_argument("--comment", default="")
    c.set_defaults(run_command=decide)

    a = p.parse_args()
    logging.basicConfig(level=logging.WARNING)
    sys.stdout.reconfigure(errors="backslashreplace")  # models write characters a Windows console cannot show
    try:
        asyncio.run(a.run_command(a))
    except KeyboardInterrupt:
        pass
    except WorkflowUpdateFailedError as e:
        sys.exit(f"refused: {e.cause}")
    except WorkflowAlreadyStartedError:
        sys.exit(f"error: the id {a.id} is already used")
    except (RPCError, RuntimeError, ValueError, OSError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
