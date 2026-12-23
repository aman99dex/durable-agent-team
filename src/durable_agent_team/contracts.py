"""Everything the agents may say to each other.

No agent ever reads another agent's prose. Each one receives models from this file and
must answer with one, so a missing or misspelled field stops the run at the handoff
where it happened, not three steps later as a confusing result.
"""

import hashlib
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class Case(Contract):
    args: tuple[JsonValue, ...]
    expected: JsonValue
    hidden: bool = False  # the Coder is told that it failed, never what it contains


class Task(Contract):
    title: Text
    description: Text
    function: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,40}$")]
    cases: Annotated[tuple[Case, ...], Field(min_length=1)]


class Brief(Contract):
    """Researcher -> Coder, Reviewer."""

    requirements: Annotated[tuple[Text, ...], Field(min_length=1)]
    edge_cases: tuple[Text, ...]
    approach: Text


class Draft(Contract):
    """What the Coder's model returns. It becomes a Patch once it has a fingerprint."""

    code: Text
    notes: str


class Patch(Draft):
    """Coder -> sandbox, Reviewer, human."""

    sha: str

    @classmethod
    def of(cls, draft: Draft) -> "Patch":
        return cls(code=draft.code, notes=draft.notes, sha=fingerprint(draft.code))


class Failure(Contract):
    case: int
    hidden: bool
    detail: str


class CheckReport(Contract):
    """Sandbox -> Coder, Reviewer. Written by our code, not by a model."""

    patch_sha: str
    passed: int
    total: int
    failures: tuple[Failure, ...] = ()

    @property
    def ok(self) -> bool:
        return self.passed == self.total and not self.failures


class Finding(Contract):
    severity: Literal["blocking", "minor"]
    message: Text


class Verdict(Contract):
    """What the Reviewer's model returns."""

    findings: tuple[Finding, ...]
    summary: Text


class Review(Verdict):
    """Reviewer -> Coder, human. Approval is derived, so a model cannot list a blocking
    problem and approve in the same breath."""

    patch_sha: str

    @property
    def approved(self) -> bool:
        return all(f.severity != "blocking" for f in self.findings)


class Decision(Contract):
    """Human -> workflow. Names the exact patch the human looked at."""

    patch_sha: str
    action: Literal["approve", "request_changes", "reject"]
    by: Text
    comment: str = ""


class Outcome(Contract):
    status: Literal["published", "rejected", "expired", "gave_up"]
    attempts: int
    tokens: int
    commit: str | None = None
    reason: str = ""


def fingerprint(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()[:12]
