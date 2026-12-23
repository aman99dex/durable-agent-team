import contextlib
import io
import json
from pathlib import Path

from agent_code_sandbox import Result

from durable_agent_team.checks import grade
from durable_agent_team.contracts import CheckReport, Patch, Task
from durable_agent_team.model import ScriptedModel

ROOT = Path(__file__).parent.parent
TASK = Task.model_validate_json((ROOT / "tasks/parse_duration.json").read_text(encoding="utf-8"))
SCRIPT = json.loads((ROOT / "tasks/parse_duration.script.json").read_text(encoding="utf-8"))
GOOD = {**SCRIPT, "coder": SCRIPT["coder"][-1:], "reviewer": SCRIPT["reviewer"][-1:]}


def check_in_process(task: Task, patch: Patch) -> CheckReport:
    """The real harness and grading without Docker. Only for code written in this repository."""

    def run(code: str, cases: bytes) -> Result:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exec(code, {"open": lambda *a, **k: io.StringIO(cases.decode())})
        return Result("ok", stdout=out.getvalue())

    return grade(task, patch, run)


class Journal:
    """Writes one line per real call, so a test can count them across processes."""

    def __init__(self, path: Path):
        self.path = path

    def add(self, what: str) -> None:
        with self.path.open("a") as f:
            f.write(what + "\n")

    def lines(self) -> list[str]:
        return self.path.read_text().split() if self.path.exists() else []


class RecordingModel(ScriptedModel):
    def __init__(self, script: dict, journal: Journal):
        super().__init__(script)
        self.journal, self.prompts = journal, []

    async def ask(self, role, turn, prompt, reply):
        self.journal.add(role)
        self.prompts.append((role, prompt))
        return await super().ask(role, turn, prompt, reply)
