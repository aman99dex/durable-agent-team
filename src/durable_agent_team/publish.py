"""The one side effect: the approved code becomes a branch in a Git repository.

Temporal runs an activity at least once, so this may run again after it has already
succeeded. "Create this branch only if it does not exist" is a single atomic Git
operation, which makes the second run find the first one's work and return it.
"""

import os
import subprocess
import tempfile
from pathlib import Path

from .contracts import Patch, Task

_NOTHING = "0" * 40
_WHO = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "agent-team"), ("EMAIL", "agent-team@localhost"))}


class PublishConflict(RuntimeError):
    """The run's branch exists and holds something else."""


def check_repo(repo: Path) -> None:
    """Fail when the worker starts, not after a human has approved."""
    try:
        _git(repo, "rev-parse", "--verify", "HEAD^{commit}")
    except subprocess.CalledProcessError:
        raise ValueError(f"{repo} is not a Git repository with at least one commit") from None


def publish(repo: Path, run_id: str, task: Task, patch: Patch, approved_by: str) -> str:
    """Return the commit. The working tree and the checked-out branch are not touched."""
    ref, path = f"refs/heads/agent/{run_id}", f"{task.function}.py"
    blob = _git(repo, "hash-object", "-w", "--stdin", stdin=patch.code.rstrip() + "\n")

    with tempfile.TemporaryDirectory() as tmp:
        index = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}  # not the user's own index
        _git(repo, "read-tree", "HEAD", env=index)
        _git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=index)
        tree = _git(repo, "write-tree", env=index)
    message = f"{task.title}\n\nPatch: {patch.sha}\nApproved-by: {approved_by}\nRun: {run_id}\n"
    commit = _git(repo, "commit-tree", tree, "-p", "HEAD", stdin=message)

    try:
        _git(repo, "update-ref", ref, commit, _NOTHING)
        return commit
    except subprocess.CalledProcessError:
        existing = _git(repo, "rev-parse", "--verify", ref)  # raises if the failure was something else
    try:
        same = _git(repo, "rev-parse", "--verify", f"{ref}:{path}") == blob
    except subprocess.CalledProcessError:
        same = False  # no such file in that branch
    if not same:
        raise PublishConflict(f"{ref} already exists with different content")
    return existing


def _git(repo: Path, *args: str, stdin: str = "", env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        input=stdin.encode(), capture_output=True, check=True, env={**os.environ, **_WHO, **(env or {})},
    )
    return done.stdout.decode().strip()
