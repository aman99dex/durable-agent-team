import subprocess

import pytest
import pytest_asyncio
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def server():
    """A real Temporal server."""
    async with await WorkflowEnvironment.start_local(data_converter=pydantic_data_converter) as env:
        yield env


@pytest_asyncio.fixture(loop_scope="session")
async def fast_clock():
    """A Temporal test server whose clock jumps over waiting time."""
    async with await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter) as env:
        yield env


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    git = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "README.md").write_text("target\n")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "first"], check=True)
    return path
