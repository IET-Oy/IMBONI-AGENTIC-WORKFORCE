"""What a workflow is made of, and whether it can run.

A draft may be unfinished, so every setting has an empty default. find_problems() says what is
missing. It needs no database: references to people and AI employees are checked in checks.py."""

from collections import defaultdict
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from imboni.core.fields import text
from imboni.modules.workflows import values
from imboni.modules.workforce.catalogue import ActionType

NodeId = Annotated[str, Field(pattern=r"^[a-z0-9_]{1,40}$")]
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Priority = Literal["low", "normal", "high", "urgent"]
EventKind = Literal[
    "task.created", "task.completed", "task.overdue", "document.ready", "approval.decided"
]
Port = Literal["next", "yes", "no", "approved", "rejected"]
Days = Annotated[int, Field(ge=0, le=365)]
MAX_NODES, MAX_EDGES = 60, 120


class InputField(BaseModel):
    key: Key
    label: Annotated[str, text(100, 1)]
    required: bool = True


class _Node(BaseModel):
    id: NodeId
    name: Annotated[str, text(120, 1)]
    x: Annotated[float, Field(ge=-100_000, le=100_000)] = 0
    y: Annotated[float, Field(ge=-100_000, le=100_000)] = 0


class StartNode(_Node):
    """A person starts it and fills these in."""

    type: Literal["start"]
    fields: Annotated[list[InputField], Field(max_length=10)] = []


class ScheduleNode(_Node):
    type: Literal["schedule"]
    every: Literal["hour", "day", "week", "month"] = "day"
    at: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")] = "09:00"
    weekdays: Annotated[list[Annotated[int, Field(ge=1, le=7)]], Field(max_length=7)] = []
    day_of_month: Annotated[int, Field(ge=1, le=28)] = 1
    working_days_only: bool = False


class EventNode(_Node):
    type: Literal["event"]
    event: EventKind | None = None


class Rule(BaseModel):
    value: Annotated[str, text(500)] = ""
    operator: values.Operator = "equals"
    compare: Annotated[str, text(500)] = ""


class ConditionNode(_Node):
    type: Literal["condition"]
    match: Literal["all", "any"] = "all"
    rules: Annotated[list[Rule], Field(max_length=10)] = []


class AgentNode(_Node):
    type: Literal["ai_agent"]
    agent_id: UUID | None = None
    instruction: Annotated[str, text(5000)] = ""
    due_in_days: Days | None = None


class TaskNode(_Node):
    type: Literal["task"]
    title: Annotated[str, text(200)] = ""
    description: Annotated[str, text(5000)] = ""
    assignee_member_id: UUID | None = None
    assignee_agent_id: UUID | None = None
    department_id: UUID | None = None
    project_id: UUID | None = None
    priority: Priority = "normal"
    due_in_days: Days | None = None
    requires_approval: bool = False
    # Go on only when the task has ended.
    wait: bool = True

    @model_validator(mode="after")
    def _one_assignee(self) -> "TaskNode":
        if self.assignee_member_id and self.assignee_agent_id:
            raise ValueError("Assign the task to a person or an AI employee, not both")
        return self


class DelegateNode(_Node):
    """One AI employee passes work on to a colleague. Neither gets more freedom by it."""

    type: Literal["delegate"]
    from_agent_id: UUID | None = None
    agent_id: UUID | None = None
    instruction: Annotated[str, text(5000)] = ""
    deliverable: Annotated[str, text(1000)] = ""
    due_in_days: Days | None = None


class PayloadField(BaseModel):
    key: Key
    value: Annotated[str, text(5000)] = ""


class IntegrationNode(_Node):
    type: Literal["integration"]
    connection_id: UUID | None = None
    payload: Annotated[list[PayloadField], Field(max_length=30)] = []


class ApprovalNode(_Node):
    type: Literal["approval"]
    title: Annotated[str, text(200)] = ""
    details: Annotated[str, text(5000)] = ""
    department_id: UUID | None = None
    # What it is about. The company's rules for it say who may answer.
    action_type: ActionType = "other"
    # The person the run works for may not decide.
    someone_else: bool = False
    # No answer in time counts as no.
    wait_hours: Annotated[int, Field(ge=1, le=2160)] | None = None


class Step(BaseModel):
    key: Key
    operation: values.Operation = "text"
    value: Annotated[str, text(5000)] = ""
    argument: Annotated[str, text(500)] = ""


class TransformNode(_Node):
    type: Literal["transform"]
    steps: Annotated[list[Step], Field(max_length=20)] = []


class NotifyNode(_Node):
    type: Literal["notification"]
    to: Literal["requester", "member", "department_manager"] = "requester"
    member_id: UUID | None = None
    department_id: UUID | None = None
    message: Annotated[str, text(280)] = ""


class DelayNode(_Node):
    type: Literal["delay"]
    amount: Annotated[int, Field(ge=1, le=1000)] = 1
    unit: Literal["minutes", "hours", "days"] = "hours"


class EndNode(_Node):
    type: Literal["end"]
    outcome: Literal["success", "failure"] = "success"
    message: Annotated[str, text(1000)] = ""


Node = Annotated[
    StartNode
    | ScheduleNode
    | EventNode
    | ConditionNode
    | AgentNode
    | TaskNode
    | DelegateNode
    | IntegrationNode
    | ApprovalNode
    | TransformNode
    | NotifyNode
    | DelayNode
    | EndNode,
    Field(discriminator="type"),
]
Trigger = StartNode | ScheduleNode | EventNode
TRIGGERS = ("start", "schedule", "event")
_PORTS: dict[str, tuple[Port, ...]] = {
    "condition": ("yes", "no"),
    "approval": ("approved", "rejected"),
    "end": (),
}
_PORT_NAMES = {"yes": "Yes", "no": "No", "approved": "Approved", "rejected": "Not approved"}
_AI = {"summary": "Summary", "answer": "Full answer"}
EVENT_FIELDS: dict[str, dict[str, str]] = {
    "task": {
        "id": "Task ID",
        "title": "Task title",
        "description": "Task description",
        "priority": "Priority",
        "due_on": "Due date",
        "department": "Department",
        "assignee": "Assigned to",
    },
    "document": {"id": "Document ID", "name": "File name"},
    "approval": {"id": "Request ID", "title": "Request", "decision": "Decision", "note": "Note"},
}


class Edge(BaseModel):
    source: NodeId
    port: Port = "next"
    target: NodeId


class Graph(BaseModel):
    nodes: Annotated[list[Node], Field(max_length=MAX_NODES)] = []
    edges: Annotated[list[Edge], Field(max_length=MAX_EDGES)] = []

    def trigger(self) -> Trigger:
        """Only for a graph without problems."""
        return next(n for n in self.nodes if isinstance(n, Trigger))

    def incoming(self) -> dict[str, list[Edge]]:
        found: dict[str, list[Edge]] = defaultdict(list)
        for edge in self.edges:
            found[edge.target].append(edge)
        return found


class Problem(BaseModel):
    """Something to put right before the workflow can be activated."""

    node_id: str | None = None
    message: str


def ports(node: Node) -> tuple[Port, ...]:
    return _PORTS.get(node.type, ("next",))


def outputs(node: Node) -> dict[str, str]:
    """What later steps can use from this one: key -> name for people."""
    match node:
        case StartNode():
            return {f.key: f.label for f in node.fields}
        case ScheduleNode():
            return {"date": "Date", "time": "Time"}
        case EventNode():
            return EVENT_FIELDS[node.event.split(".")[0]] if node.event else {}
        case AgentNode() | DelegateNode():
            return _AI
        case TaskNode():
            return {"id": "Task ID", "title": "Task title", "status": "Task status"}
        case IntegrationNode():
            return {"status": "Response code", "response": "Response"}
        case ApprovalNode():
            return {"decision": "Decision", "note": "Note", "decided_by": "Decided by"}
        case TransformNode():
            return {s.key: s.key.replace("_", " ").capitalize() for s in node.steps}
        case _:
            return {}


def texts(node: Node) -> list[str]:
    """Every setting that may contain values from earlier steps."""
    match node:
        case ConditionNode():
            return [t for r in node.rules for t in (r.value, r.compare)]
        case AgentNode():
            return [node.instruction]
        case TaskNode():
            return [node.title, node.description]
        case DelegateNode():
            return [node.instruction, node.deliverable]
        case IntegrationNode():
            return [f.value for f in node.payload]
        case ApprovalNode():
            return [node.title, node.details]
        case TransformNode():
            return [t for s in node.steps for t in (s.value, s.argument)]
        case NotifyNode() | EndNode():
            return [node.message]
        case _:
            return []


def _unfinished(node: Node) -> list[str]:
    missing: list[tuple[bool, str]] = []
    match node:
        case StartNode():
            missing = [(_repeats([f.key for f in node.fields]), "Give each field its own key.")]
        case ScheduleNode():
            missing = [
                (node.every == "week" and not node.weekdays, "Choose at least one weekday."),
            ]
        case EventNode():
            missing = [(node.event is None, "Choose the event.")]
        case ConditionNode():
            missing = [
                (not node.rules, "Add at least one rule."),
                (any(not r.value for r in node.rules), "Say what each rule looks at."),
                (
                    any(
                        not r.compare and r.operator not in ("is_empty", "is_not_empty")
                        for r in node.rules
                    ),
                    "Say what each rule compares with.",
                ),
            ]
        case AgentNode():
            missing = [
                (node.agent_id is None, "Choose an AI employee."),
                (not node.instruction, "Write what the AI employee has to do."),
            ]
        case TaskNode():
            missing = [
                (len(node.title) < 2, "Give the task a title."),
                (
                    node.wait and node.assignee_agent_id is not None,
                    "Nobody starts this AI employee, so the run would wait for ever. Use an"
                    " AI employee step, or don't wait for the task.",
                ),
            ]
        case DelegateNode():
            missing = [
                (node.from_agent_id is None, "Choose who passes the work on."),
                (node.agent_id is None, "Choose who does the work."),
                (not node.instruction, "Write what has to be done."),
            ]
        case IntegrationNode():
            missing = [
                (node.connection_id is None, "Choose a connection."),
                (_repeats([f.key for f in node.payload]), "Give each value its own key."),
            ]
        case ApprovalNode():
            missing = [(len(node.title) < 2, "Write the question to decide.")]
        case TransformNode():
            missing = [
                (not node.steps, "Add at least one value."),
                (_repeats([s.key for s in node.steps]), "Give each value its own key."),
                (
                    any(
                        not s.argument and s.operation in values.NEEDS_ARGUMENT for s in node.steps
                    ),
                    "Fill in the second value of each calculation.",
                ),
            ]
        case NotifyNode():
            missing = [
                (not node.message, "Write the message."),
                (node.to == "member" and node.member_id is None, "Choose who to tell."),
                (
                    node.to == "department_manager" and node.department_id is None,
                    "Choose the department.",
                ),
            ]
    return [message for wrong, message in missing if wrong]


def _repeats(keys: list[str]) -> bool:
    return len(set(keys)) != len(keys)


def find_problems(graph: Graph) -> list[Problem]:
    nodes = {n.id: n for n in graph.nodes}
    found: list[Problem] = []

    def add(message: str, node_id: str | None = None) -> None:
        found.append(Problem(node_id=node_id, message=message))

    if len(nodes) != len(graph.nodes):
        add("Two steps have the same ID.")
        return found
    starts = [n for n in graph.nodes if n.type in TRIGGERS]
    if len(starts) != 1:
        add("Add one start, schedule or event." if not starts else "Keep only one trigger.")
    if not any(n.type == "end" for n in graph.nodes):
        add("Add an End step.")

    onward: dict[str, list[str]] = defaultdict(list)
    used: set[tuple[str, str]] = set()
    for edge in graph.edges:
        source, target = nodes.get(edge.source), nodes.get(edge.target)
        if source is None or target is None or edge.port not in ports(source):
            add("A line leads nowhere. Remove it and draw it again.", source.id if source else None)
            continue
        if target.type in TRIGGERS:
            add("A trigger can't follow another step.", target.id)
        onward[source.id].append(target.id)
        used.add((source.id, edge.port))
    for node in graph.nodes:
        for port in ports(node):
            if (node.id, port) not in used:
                way = f"“{_PORT_NAMES[port]}”" if port in _PORT_NAMES else "This step"
                add(f"{way} isn't connected to a next step.", node.id)

    # The steps before each step, in an order where nothing comes before what it needs.
    left = {n.id: 0 for n in graph.nodes}
    for targets in onward.values():
        for target_id in targets:
            left[target_id] += 1
    before: dict[str, set[str]] = {n.id: set() for n in graph.nodes}
    ready = [i for i, count in left.items() if count == 0]
    seen = 0
    for node_id in ready:  # grows while it is read
        seen += 1
        for target_id in onward[node_id]:
            before[target_id] |= before[node_id] | {node_id}
            left[target_id] -= 1
            if left[target_id] == 0:
                ready.append(target_id)
    if seen != len(nodes):
        for node_id, count in left.items():
            if count:
                add("This step is part of a loop. A workflow can't go back.", node_id)
        return found

    for node in graph.nodes:
        if len(starts) == 1 and node.type not in TRIGGERS and starts[0].id not in before[node.id]:
            add("Nothing leads to this step.", node.id)
        for message in _unfinished(node):
            add(message, node.id)
        for step_id, key in {r for t in texts(node) for r in values.references(t)}:
            if step_id == "run":
                if key not in values.RUN_FIELDS:
                    add(f"There is no value “run.{key}”.", node.id)
            elif step_id not in before[node.id] and not (
                step_id == node.id and node.type == "transform"
            ):
                add(f"It uses “{step_id}.{key}”, but that step doesn't come before it.", node.id)
            elif key not in outputs(nodes[step_id]):
                add(f"“{nodes[step_id].name}” has no value called “{key}”.", node.id)
    return found
