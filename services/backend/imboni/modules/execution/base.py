"""What a tool is, and the records it leaves."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from imboni.core.context import WorkspaceContext
from imboni.core.permissions import Permission
from imboni.modules.workforce.agents import Agent
from imboni.modules.workforce.catalogue import ApprovalCategory

# read: looks at company data. draft: writes something only for a person to check.
# act: changes something others see. ask: puts a question to a person.
# delegate: passes work on. consult: asks a teammate about work that is already finished.
# note: remembers something, or proposes something that has no effect by itself.
Kind = Literal["read", "draft", "act", "ask", "delegate", "consult", "note"]
# chief: the Chief of Staff leading an initiative. item: one piece of its work.
# asked: a question or a part passed on from such work.
Part = Literal["chief", "item", "asked"]
Risk = Literal["low", "medium", "high"]


class Evidence(BaseModel):
    """A record the platform itself saw this tool read or make. Not the model's claim."""

    type: Literal[
        "document", "task", "message", "draft", "note", "approval", "run", "issue", "workflow"
    ]
    id: str
    label: str
    did: Literal["read", "created", "answered"]


class Output(BaseModel):
    evidence: list[Evidence] = Field(default=[], exclude=True)


@dataclass(frozen=True)
class Job:
    """The run a tool works for."""

    ctx: WorkspaceContext
    execution_id: UUID
    task_id: UUID
    agent: Agent
    # Its place in an initiative, if the task belongs to one.
    part: Part | None = None


@dataclass(frozen=True)
class Tool[I: BaseModel]:
    code: str
    # Raise it when the meaning changes. Approvals given to an older version stop counting.
    version: int
    name: str
    description: str
    kind: Kind
    risk: Risk
    # The person asking must hold it, at the moment of the action.
    permission: Permission | None
    input: type[I]
    output: type[Output]
    run: Callable[[Job, I], Awaitable[Output]] | None
    category: ApprovalCategory | None = None
    timeout_seconds: float = 20
    # Only for tools that are safe to repeat.
    attempts: int = 1
    # Given to every AI employee, without being chosen in its profile.
    built_in: bool = False
    # chief: only the Chief of Staff, for an initiative it leads. item: only work of an initiative.
    place: Literal["any", "chief", "item"] = "any"


class Created(Output):
    id: str
    message: str
