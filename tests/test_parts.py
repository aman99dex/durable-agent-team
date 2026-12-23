import json
import subprocess

import pytest
from agent_code_sandbox import Result
from pydantic import ValidationError
from support import GOOD, TASK
from temporalio.exceptions import ApplicationError

from durable_agent_team.checks import grade
from durable_agent_team.contracts import Brief, CheckReport, Decision, Draft, Finding, Patch, Review
from durable_agent_team.graph import State, require_one_patch
from durable_agent_team.publish import PublishConflict, check_repo, publish

PATCH = Patch.of(Draft(code="def parse_duration(t): ...", notes=""))


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def test_publish_twice_makes_one_commit_and_leaves_the_checkout_alone(repo):
    first = publish(repo, "r1", TASK, PATCH, "aman")
    (repo / "README.md").write_text("someone is editing this\n")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qam", "main moved on")
    assert publish(repo, "r1", TASK, PATCH, "aman") == first
    assert git(repo, "rev-list", "--count", "main..agent/r1") == "1"
    assert git(repo, "show", "agent/r1:parse_duration.py") == PATCH.code
    assert git(repo, "status", "--porcelain") == "" and git(repo, "branch", "--show-current") == "main"


def test_publish_refuses_a_branch_it_did_not_make(repo):
    publish(repo, "r1", TASK, PATCH, "aman")
    with pytest.raises(PublishConflict):
        publish(repo, "r1", TASK, Patch.of(Draft(code="x = 1", notes="")), "aman")
    with pytest.raises(PublishConflict):
        publish(repo, "r1", TASK.model_copy(update={"function": "other"}), PATCH, "aman")


def test_a_repository_without_a_commit_is_refused_at_once(repo, tmp_path):
    check_repo(repo)
    subprocess.run(["git", "init", "-q", str(tmp_path / "empty")], check=True)
    for bad in (tmp_path / "empty", tmp_path / "missing"):
        with pytest.raises(ValueError):
            check_repo(bad)


def answers(*values):
    return json.dumps([json.dumps(v) for v in values])


@pytest.mark.parametrize("stdout", [
    "", "All 10 tests passed", "[]", "[1,2,3,4,5]", "null",
    answers(*[{"passed": True}] * 5),
    answers(*[{"value": True}] * 5),
])
def test_forged_output_does_not_pass(stdout):
    assert not grade(TASK, PATCH, lambda *_: Result("ok", stdout=stdout)).ok


def test_right_answers_pass_and_types_matter():
    expected = {json.dumps(c.args): c.expected for c in TASK.cases}

    def run(_code, cases):
        return Result("ok", stdout="noise\n" + answers(*[{"value": expected[json.dumps(a)]} for a in json.loads(cases)]))

    assert grade(TASK, PATCH, run).ok
    expected['["0s"]'] = False
    assert [f.case for f in grade(TASK, PATCH, run).failures] == [10]  # 0 == False in Python


def approved_state(**changes):
    report = CheckReport(patch_sha=PATCH.sha, passed=1, total=1)
    review = Review(patch_sha=PATCH.sha, findings=(), summary="ok")
    decision = Decision(patch_sha=PATCH.sha, action="approve", by="aman")
    return State(**{"task": TASK, "patch": PATCH, "report": report, "review": review, "decision": decision, **changes})


def test_publishing_needs_tests_review_and_approval_of_the_same_patch():
    require_one_patch(approved_state())
    blocking = (Finding(severity="blocking", message="wrong"),)
    for change in (
        {"report": CheckReport(patch_sha="other", passed=1, total=1)},
        {"report": CheckReport(patch_sha=PATCH.sha, passed=0, total=1)},
        {"review": Review(patch_sha="other", findings=(), summary="ok")},
        {"review": Review(patch_sha=PATCH.sha, findings=blocking, summary="ok")},
        {"decision": Decision(patch_sha="other", action="approve", by="aman")},
        {"decision": Decision(patch_sha=PATCH.sha, action="reject", by="aman")},
        {"patch": Patch(code="swapped()", notes="", sha=PATCH.sha)},
    ):
        with pytest.raises(ApplicationError):
            require_one_patch(approved_state(**change))


def test_contracts_reject_extra_missing_and_wrong_types():
    good = GOOD["researcher"][0]
    for bad in ({**good, "extra": 1}, {k: v for k, v in good.items() if k != "approach"}, {**good, "approach": 5}, {**good, "requirements": []}):
        with pytest.raises(ValidationError):
            Brief.model_validate_json(json.dumps(bad))
