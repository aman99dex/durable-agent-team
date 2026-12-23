"""Runs the Coder's function on every case, in a sandbox, and compares the answers here.

The expected answers never enter the sandbox. Code that patches the test runner, prints
"all tests passed" or special-cases the inputs still has to return the right values.
"""

import json
from collections.abc import Callable

from agent_code_sandbox import Limits, Result, Sandbox

from .contracts import Case, CheckReport, Failure, Patch, Task

_HARNESS = """

def __harness(function):
    import json
    with open("cases.json", encoding="utf-8") as f:
        cases = json.load(f)
    results = []
    for args in cases:
        try:
            results.append(json.dumps({"value": function(*args)}))
        except Exception as e:
            results.append(json.dumps({"error": f"{type(e).__name__}: {e}"[:300]}))
    print("\\n" + json.dumps(results))

"""


def run_in_sandbox(task: Task, patch: Patch, runtime: str = "runsc") -> CheckReport:
    sandbox = Sandbox(Limits(timeout_s=10), runtime=runtime)
    return grade(task, patch, lambda code, cases: sandbox.run(code, {"cases.json": cases}))


def grade(task: Task, patch: Patch, run: Callable[[str, bytes], Result]) -> CheckReport:
    """Hidden cases get a run of their own, and nothing that run prints is reported. In a
    shared run, the code could read the hidden inputs and show them to the Coder in an error."""
    code = f"{patch.code}{_HARNESS}__harness({task.function})\n"
    failures: list[Failure] = []
    passed = 0
    for hidden in (False, True):
        cases = [(i, c) for i, c in enumerate(task.cases, start=1) if c.hidden is hidden]
        if not cases:
            continue
        result = run(code, json.dumps([c.args for _, c in cases]).encode())
        answers = _answers(result, len(cases))
        if answers is None:
            failures.append(Failure(case=0, hidden=hidden, detail=_why_nothing(result, hidden)))
            continue
        wrong = [_failure(task, i, c, a) for (i, c), a in zip(cases, answers) if "value" not in a or not _same(a["value"], c.expected)]
        failures += wrong
        passed += len(cases) - len(wrong)
    return CheckReport(patch_sha=patch.sha, passed=passed, total=len(task.cases), failures=tuple(failures))


def _failure(task: Task, number: int, case: Case, answer: dict) -> Failure:
    if case.hidden:
        detail = "a hidden case failed; re-read the brief"
    else:
        got = answer["error"] if "error" in answer else json.dumps(answer["value"])[:300]
        detail = f"{task.function}{json.dumps(case.args)[:300]} gave {got}, expected {json.dumps(case.expected)[:300]}"
    return Failure(case=number, hidden=case.hidden, detail=detail)


def _why_nothing(result: Result, hidden: bool) -> str:
    if hidden:
        return f"the hidden cases did not run to the end ({result.status}); re-read the brief"
    detail = "; ".join(f"line {v.line}: {v.message}" for v in result.violations)
    return f"{result.status}: {detail or result.stderr.strip()[-600:] or 'the code ended before returning any result'}"


def _answers(result: Result, count: int) -> list[dict] | None:
    """The harness's last line. The sandboxed code can forge it, so trust only its shape."""
    if result.status != "ok" or not result.stdout.strip():
        return None
    try:
        answers = [json.loads(a) for a in json.loads(result.stdout.strip().splitlines()[-1])]
    except (ValueError, TypeError):
        return None
    if len(answers) != count or not all(isinstance(a, dict) and ("value" in a or "error" in a) for a in answers):
        return None
    return answers


def _same(a: object, b: object) -> bool:
    # As JSON text, because in Python True == 1 and 1 == 1.0.
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
