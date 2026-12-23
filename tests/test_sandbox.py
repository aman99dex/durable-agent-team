"""Real containers. Skipped unless TEAM_SANDBOX_RUNTIME is runsc or runc."""

import os

import pytest
from support import SCRIPT, TASK

from durable_agent_team.checks import run_in_sandbox
from durable_agent_team.contracts import Draft, Patch

RUNTIME = os.environ.get("TEAM_SANDBOX_RUNTIME")
pytestmark = pytest.mark.skipif(not RUNTIME, reason="TEAM_SANDBOX_RUNTIME is not set")


def run(code):
    return run_in_sandbox(TASK, Patch.of(Draft(code=code, notes="")), RUNTIME)


def test_good_and_bad_code():
    assert run(SCRIPT["coder"][-1]["code"]).ok
    bad = run(SCRIPT["coder"][0]["code"])
    assert bad.failures and any(f.hidden for f in bad.failures)


@pytest.mark.parametrize("code,expect", [
    ("def parse_duration(t):\n    while True: pass", "timeout"),
    ("import socket\ndef parse_duration(t): return 1", "import of socket is not allowed"),
    ("def parse_duration(t):\n    raise SystemExit(0)", "before returning any result"),
    ("def other(t): return 1", "NameError"),
    ("def parse_duration(t):\n    return {1, 2}", "not JSON serializable"),
])
def test_what_the_coder_is_told(code, expect):
    report = run(code)
    assert report.passed == 0 and any(expect in f.detail for f in report.failures)


def test_code_cannot_read_the_expected_answers():
    report = run("def parse_duration(t):\n    return open('cases.json').read()")
    got = report.failures[0].detail.split(" gave ")[1].split(", expected")[0]
    assert "45s" in got and "5400" not in got and report.passed == 0  # it did read the file


@pytest.mark.parametrize("leak", ["return data", "raise SystemExit(data)", "raise ValueError(data)", "print(data); raise SystemExit(1)"])
def test_code_cannot_show_the_hidden_inputs_to_the_coder(leak):
    report = run(f"def parse_duration(t):\n    data = open('cases.json').read()\n    {leak}")
    assert "30m1h" not in report.model_dump_json() and any(f.hidden for f in report.failures)
