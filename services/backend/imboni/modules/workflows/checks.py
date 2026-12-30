"""Checks a workflow against the company: the people, AI employees and connections it names, and
what the person who activates it may do. Everything is checked again when a step starts."""

from datetime import UTC, datetime
from uuid import UUID

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.workflows.graph import (
    AgentNode,
    ApprovalNode,
    DelegateNode,
    Graph,
    IntegrationNode,
    Node,
    NotifyNode,
    Problem,
    ScheduleNode,
    TaskNode,
    find_problems,
)
from imboni.modules.workflows.schedule import next_due
from imboni.modules.workforce import agents

NEEDS: dict[str, tuple[Permission, ...]] = {
    "ai_agent": (Permission.EXECUTIONS_START, Permission.TASKS_CREATE, Permission.TASKS_READ),
    "delegate": (Permission.EXECUTIONS_START, Permission.TASKS_CREATE, Permission.TASKS_READ),
    "task": (Permission.TASKS_CREATE, Permission.TASKS_READ),
    "approval": (Permission.APPROVALS_REQUEST,),
}


async def _known(ctx: WorkspaceContext, query: str, ids: set[UUID]) -> set[UUID]:
    if not ids:
        return set()
    rows = await fetch_all(ctx.conn, query, (ctx.tenant_id, list(ids)))
    return {row["id"] for row in rows}


async def company_time(ctx: WorkspaceContext) -> tuple[str, list[int]]:
    row = await fetch_one(
        ctx.conn,
        "select timezone, working_days from app.company_settings where tenant_id = %s",
        (ctx.tenant_id,),
    )
    assert row is not None  # noqa: S101 - every company has settings
    return row["timezone"], row["working_days"]


def _references(node: Node) -> dict[str, UUID | None]:
    match node:
        case AgentNode():
            return {"agent": node.agent_id}
        case DelegateNode():
            return {"agent": node.agent_id, "sender": node.from_agent_id}
        case TaskNode():
            return {
                "agent": node.assignee_agent_id,
                "member": node.assignee_member_id,
                "department": node.department_id,
                "project": node.project_id,
            }
        case IntegrationNode():
            return {"connection": node.connection_id}
        case ApprovalNode():
            return {"department": node.department_id}
        case NotifyNode():
            return {
                "member": node.member_id if node.to == "member" else None,
                "department": node.department_id if node.to == "department_manager" else None,
            }
        case _:
            return {}


_QUERIES = {
    "agent": "select id from app.agents where tenant_id = %s and id = any(%s)"
    " and status = 'active'",
    "member": "select id from app.memberships where tenant_id = %s and id = any(%s)"
    " and status = 'active'",
    "department": "select id from app.departments where tenant_id = %s and id = any(%s)"
    " and not is_archived",
    "project": "select id from app.projects where tenant_id = %s and id = any(%s)"
    " and status = 'active'",
    "connection": "select id from app.webhook_connections where tenant_id = %s and id = any(%s)"
    " and enabled",
}
_MISSING = {
    "agent": "The AI employee is not active. Choose another one.",
    "sender": "The AI employee that passes the work on is not active.",
    "member": "That person is no longer active here.",
    "department": "The department is closed. Choose another one.",
    "project": "The project is closed. Choose another one.",
    "connection": "The connection is turned off or deleted.",
}


async def problems(ctx: WorkspaceContext, graph: Graph) -> list[Problem]:
    found = find_problems(graph)
    used = [(node, kind, i) for node in graph.nodes for kind, i in _references(node).items() if i]
    alive: dict[str, set[UUID]] = {}
    for kind, query in _QUERIES.items():
        same = ("agent", "sender") if kind == "agent" else (kind,)
        alive[kind] = await _known(ctx, query, {i for _, k, i in used if k in same})
    alive["sender"] = alive["agent"]
    found += [
        Problem(node_id=node.id, message=_MISSING[kind])
        for node, kind, i in used
        if i not in alive[kind]
    ]
    for node in graph.nodes:
        if missing := [p for p in NEEDS.get(node.type, ()) if not ctx.can(p)]:
            names = ", ".join(missing)
            found.append(
                Problem(node_id=node.id, message=f"Your own role doesn't allow this ({names}).")
            )
        if isinstance(node, DelegateNode) and node.agent_id and node.from_agent_id:
            if not await works_with(ctx, node.from_agent_id, node.agent_id):
                found.append(
                    Problem(
                        node_id=node.id,
                        message="These two don't work together. Link them in the profile first.",
                    )
                )
        if isinstance(node, ScheduleNode):
            try:
                next_due(node, datetime.now(UTC), *(await company_time(ctx)))
            except AppError as exc:
                if node.every != "week" or node.weekdays:
                    found.append(Problem(node_id=node.id, message=exc.message))
    return found


async def works_with(ctx: WorkspaceContext, sender: UUID, recipient: UUID) -> bool:
    try:
        return recipient in agents.colleagues(await agents.get(ctx, sender))
    except AppError:
        return False
