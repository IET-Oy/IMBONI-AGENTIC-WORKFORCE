"""What a tool is, and the records it leaves."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from imboni.core.context import WorkspaceContext
from imboni.core.permissions import Permission
from imboni.modules.execution.session import RunSession
from imboni.modules.integrations.service import Services
from imboni.modules.intelligence.connections import AI
from imboni.modules.workforce.agents import Agent
from imboni.modules.workforce.catalogue import ActionType

# read: looks at company data. draft: writes something only for a person to check.
# act: changes something others see. ask: puts a question to a person.
# delegate: passes work on. consult: asks a teammate about work that is already finished.
# request: asks a person for a missing file.
# note: remembers something, or proposes something that has no effect by itself.
Kind = Literal["read", "draft", "act", "ask", "delegate", "consult", "note", "request"]
# chief: the Chief of Staff leading an initiative. item: one piece of its work.
# asked: a question or a part passed on from such work.
# reporter: a daily report. briefer: the Chief of Staff's briefing on those.
# weekly and executive: the same for a week.
Part = Literal["chief", "item", "asked", "reporter", "briefer", "weekly", "executive"]
Place = Literal["any", "chief", "item", "reporter", "briefer", "weekly", "executive"]
REPORTING: tuple[Part, ...] = ("reporter", "briefer", "weekly", "executive")
Risk = Literal["low", "medium", "high"]


class Evidence(BaseModel):
    """A record the platform itself saw this tool read or make. Not the model's claim."""

    type: Literal[
        "document",
        "task",
        "message",
        "draft",
        "note",
        "approval",
        "run",
        "issue",
        "workflow",
        "integration",
        "record",
        "system",
        "report",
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
    # What the tool's prepare() brought.
    prepared: Any = None


@dataclass(frozen=True)
class Before:
    """What a tool can use before its transaction starts."""

    session: RunSession
    ai: AI
    services: Services
    execution_id: UUID
    task_id: UUID
    agent: Agent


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
    action_type: ActionType = "internal_work"
    # For the person who decides: what happens if it is carried out.
    effect: str = ""
    timeout_seconds: float = 20
    # Only for tools that are safe to repeat.
    attempts: int = 1
    # Given to every AI employee, without being chosen in its profile.
    built_in: bool = False
    # chief: only the Chief of Staff, for an initiative it leads. item: only work of an initiative.
    # Those of REPORTING: only the work that writes that one report.
    place: Place = "any"
    # For asking another service, which must not happen inside a transaction. It runs after a
    # first check of everyone's rights. They are checked again before run() uses the answer.
    # Only for tools that read, because it can happen more than once.
    prepare: Callable[[Before, I], Awaitable[Any]] | None = None
    # Whether this exact input is allowed, on current data: when it is asked for and again when
    # it is carried out. Raises an AppError if not. Returns what it is about, for the person who
    # decides.
    check: Callable[[WorkspaceContext, Agent, I], Awaitable[str]] | None = None


class Created(Output):
    id: str
    message: str
