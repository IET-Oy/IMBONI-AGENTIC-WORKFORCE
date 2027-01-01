"""AI employee records. An agent is always referred to by id: names and hashtags change.

Nothing here runs an agent: see the execution module. 'active' means that it can be given work.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.workforce import autonomy, departments
from imboni.modules.workforce.autonomy import Ceiling
from imboni.modules.workforce.catalogue import AUTONOMY_ORDER, ActionType, Autonomy, ToolCode
from imboni.modules.workforce.links import Link, replace_documents, visible
from imboni.modules.workforce.profile import (
    AgentProfile,
    check_model,
    config_of,
    missing_for_activation,
)

AgentStatus = Literal["draft", "active", "inactive", "archived"]
AgentOrder = Literal["name", "department", "updated"]
ChangeReason = Literal["created", "edited", "default_restored", "version_restored"]


class CreateAgent(AgentProfile):
    activate: bool = False
    # Where the profile started, if anywhere. At most one.
    template_code: str | None = None
    template_id: UUID | None = None
    # The assistant's proposal this profile started from. Then activating needs a review.
    proposal_id: UUID | None = None
    # The person sending this has looked at the whole profile, its tools and its permissions.
    reviewed: bool = False


class UpdateAgent(AgentProfile):
    # The version this edit started from, so nobody overwrites a change they haven't seen.
    version: int
    # Set when the change comes from the assistant.
    proposal_id: UUID | None = None
    reviewed: bool = False


class SetAgentStatus(BaseModel):
    status: Literal["active", "inactive", "archived"]
    # Takes over open tasks and the AI employees that report to this one.
    hand_over_to: UUID | None = None
    # The version that this person reviewed, if the assistant wrote part of the profile.
    reviewed_version: int | None = None


class Limits(BaseModel):
    """What the AI employee may do after the company's and its department's limits are applied."""

    autonomy: Autonomy
    tools: list[ToolCode]
    autonomy_lowered: bool
    blocked_tools: list[ToolCode]
    # Rules for one tool or one kind of action, where it has less freedom than in general.
    narrower: list[Ceiling] = []

    def level(self, action_type: ActionType, tool: str | None = None) -> Autonomy:
        return autonomy.level(self.autonomy, self.narrower, tool, action_type)


class AgentSummary(BaseModel):
    id: UUID
    display_name: str
    hashtag: str
    job_title: str
    biography: str
    department_id: UUID | None
    department_name: str | None
    manager_name: str | None
    status: AgentStatus
    portrait_id: UUID | None
    skills: list[str]
    open_task_count: int
    updated_at: datetime


class Agent(AgentProfile):
    id: UUID
    status: AgentStatus
    version: int
    portrait_id: UUID | None
    template_code: str | None
    department_name: str | None
    manager_name: str | None
    documents: list[Link]
    collaborators: list[Link]
    reports: list[Link]
    previous_hashtags: list[str]
    limits: Limits
    missing: list[str]
    open_task_count: int
    # The assistant wrote part of this profile and nobody has reviewed it yet.
    needs_review: bool
    reviewed_by_name: str | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    def profile(self) -> AgentProfile:
        return AgentProfile.model_validate(self.model_dump(include=set(AgentProfile.model_fields)))


class AgentVersion(BaseModel):
    version: int
    reason: ChangeReason
    changed_by_label: str
    changes: dict[str, Any]
    created_at: datetime


_FROM = """
    from app.agents a
      left join app.departments d on d.id = a.department_id
      left join app.agents ma on ma.id = a.manager_agent_id
      left join app.memberships mm on mm.id = a.manager_member_id
      left join app.users mu on mu.id = mm.user_id
      left join app.users ru on ru.id = a.reviewed_by
    where a.tenant_id = %(tenant)s
"""
_SHARED = """
      a.id, a.display_name, a.hashtag, a.job_title, a.biography, a.department_id, a.status,
      a.portrait_id, a.updated_at, d.name as department_name,
      coalesce(ma.display_name, nullif(mu.full_name, ''), mu.email) as manager_name,
      (select count(*) from app.tasks t where t.tenant_id = a.tenant_id
        and t.assignee_agent_id = a.id and t.daily_report_id is null
        and t.status in ('open', 'in_progress', 'blocked'))
        as open_task_count
"""
_SUMMARY = (
    "select" + _SHARED + ", coalesce(a.config -> 'skills', '[]') as skills" + _FROM  # noqa: S608 - constants
)
_DETAIL = (
    "select"  # noqa: S608 - constants
    + _SHARED
    + """,
      a.autonomy, a.manager_agent_id, a.manager_member_id, a.template_code, a.version, a.config,
      a.created_at, d.config as department_config, a.reviewed_at,
      a.proposal_id is not null and a.reviewed_at is null as needs_review,
      coalesce(nullif(ru.full_name, ''), ru.email) as reviewed_by_name,
"""
    + autonomy.CEILINGS
    + """,
      coalesce((select jsonb_agg(jsonb_build_object('id', f.id, 'name', f.name) order by f.name)
        from app.agent_documents l join app.documents f on f.id = l.document_id
        where l.agent_id = a.id), '[]') as documents,
      coalesce((select jsonb_agg(jsonb_build_object('id', c.id, 'name', c.display_name)
          order by c.display_name)
        from app.agent_collaborators l join app.agents c on c.id = l.collaborator_id
        where l.agent_id = a.id), '[]') as collaborators,
      coalesce((select jsonb_agg(jsonb_build_object('id', r.id, 'name', r.display_name)
          order by r.display_name)
        from app.agents r where r.tenant_id = a.tenant_id and r.manager_agent_id = a.id
          and r.status <> 'archived'), '[]') as reports,
      array(select h.hashtag from app.agent_hashtags h where h.tenant_id = a.tenant_id
        and h.agent_id = a.id and h.hashtag <> a.hashtag order by h.created_at)
        as previous_hashtags
"""
    + _FROM
)
_HASHTAG_TAKEN = AppError(
    409, "hashtag_taken", "Another AI employee uses this hashtag, or used it before."
)
_REVIEW = AppError(
    409,
    "review_needed",
    "The assistant wrote part of this profile. Review it, with its tools and permissions, before"
    " it can start working.",
)
_ORDER: dict[AgentOrder, str] = {
    "name": "lower(display_name), id",
    "department": "lower(department_name) nulls last, lower(display_name), id",
    "updated": "updated_at desc, id",
}


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    query: str | None,
    department_id: UUID | None,
    status: AgentStatus | None,
    order: AgentOrder,
) -> Page[AgentSummary]:
    """Archived AI employees appear only when asked for. An old hashtag still finds its owner."""
    return await paginate(
        ctx.conn,
        AgentSummary,
        _SUMMARY
        + """
          and (%(query)s::text is null or strpos(
            lower(a.display_name || ' #' || a.hashtag || ' ' || a.job_title), lower(%(query)s)) > 0
            or exists (select from app.agent_hashtags h where h.tenant_id = a.tenant_id
              and h.agent_id = a.id and h.hashtag = ltrim(lower(%(query)s), '#')))
          and (%(department)s::uuid is null or a.department_id = %(department)s)
          and a.status = coalesce(%(status)s::text, nullif(a.status, 'archived'))
        """,
        {"tenant": ctx.tenant_id, "query": query, "department": department_id, "status": status},
        order=_ORDER[order],
        paging=paging,
    )


def limits_for(
    profile: AgentProfile, department: dict[str, Any] | None, ceilings: list[Ceiling]
) -> Limits:
    ceiling = departments.DepartmentConfig.model_validate(department or {})
    general = [c.max_autonomy for c in ceilings if not c.tool and not c.action_type]
    allowed = autonomy.lowest([profile.autonomy, ceiling.max_autonomy, *general])
    return Limits(
        autonomy=allowed,
        tools=[t for t in profile.tools if t not in ceiling.blocked_tools],
        autonomy_lowered=allowed != profile.autonomy,
        blocked_tools=[t for t in profile.tools if t in ceiling.blocked_tools],
        narrower=[
            c
            for c in ceilings
            if (c.tool or c.action_type)
            and AUTONOMY_ORDER.index(c.max_autonomy) < AUTONOMY_ORDER.index(allowed)
        ],
    )


async def get(ctx: WorkspaceContext, agent_id: UUID) -> Agent:
    row = await fetch_one(
        ctx.conn, _DETAIL + " and a.id = %(id)s", {"tenant": ctx.tenant_id, "id": agent_id}
    )
    if row is None:
        raise AppError(404, "agent_not_found", "AI employee not found.")
    documents = visible(ctx, row["documents"])
    values = {
        **row,
        **row["config"],
        "documents": documents,
        "document_ids": [d.id for d in documents],
        "collaborator_ids": [c["id"] for c in row["collaborators"]],
    }
    profile = AgentProfile.model_validate(
        {k: v for k, v in values.items() if k in AgentProfile.model_fields}
    )
    return Agent.model_validate(
        {
            **values,
            "limits": limits_for(
                profile,
                row["department_config"],
                [Ceiling.model_validate(c) for c in row["ceilings"]],
            ),
            "missing": missing_for_activation(profile),
        }
    )


async def _check_links(
    ctx: WorkspaceContext, agent_id: UUID | None, new: AgentProfile, old: AgentProfile | None
) -> None:
    """Only new links are checked, so an old one never blocks an unrelated edit."""
    if old is None or new.department_id != old.department_id:
        await departments.require_open(ctx, new.department_id)
    if new.manager_member_id and (old is None or new.manager_member_id != old.manager_member_id):
        member = await fetch_one(
            ctx.conn,
            "select 1 from app.memberships where id = %s and tenant_id = %s and status = 'active'",
            (new.manager_member_id, ctx.tenant_id),
        )
        if member is None:
            raise AppError(422, "invalid_reference", "Choose an active member of this company.")
    linked = set(new.collaborator_ids) - set(old.collaborator_ids if old else [])
    if new.manager_agent_id and (old is None or new.manager_agent_id != old.manager_agent_id):
        linked.add(new.manager_agent_id)
        await _refuse_loop(ctx, agent_id, new.manager_agent_id)
    if agent_id in linked:
        raise AppError(422, "invalid_reference", "An AI employee can't work with itself.")
    if linked:
        found = await fetch_one(
            ctx.conn,
            "select count(*) as n from app.agents where tenant_id = %s and id = any(%s)"
            " and status <> 'archived'",
            (ctx.tenant_id, list(linked)),
        )
        if found is None or found["n"] != len(linked):
            raise AppError(422, "invalid_reference", "Choose AI employees of this company.")


async def _reports_to(ctx: WorkspaceContext, agent_id: UUID, manager_id: UUID) -> bool:
    """Whether agent_id is manager_id or anywhere below it."""
    found = await fetch_one(
        ctx.conn,
        "with recursive above as ("
        " select id, manager_agent_id from app.agents where id = %(agent)s"
        " union select a.id, a.manager_agent_id from app.agents a"
        " join above b on a.id = b.manager_agent_id)"
        " select 1 from above where id = %(manager)s",
        {"agent": agent_id, "manager": manager_id},
    )
    return found is not None


async def _refuse_loop(ctx: WorkspaceContext, agent_id: UUID | None, manager_id: UUID) -> None:
    if agent_id and await _reports_to(ctx, manager_id, agent_id):
        raise AppError(
            422, "reporting_loop", "That would make an AI employee its own manager, step by step."
        )


def _require_complete(profile: AgentProfile) -> None:
    missing = missing_for_activation(profile)
    if missing:
        raise AppError(422, "profile_incomplete", f"Before activating, add {', '.join(missing)}.")


async def require_proposal(ctx: WorkspaceContext, proposal_id: UUID, agent: UUID | None) -> None:
    row = await fetch_one(
        ctx.conn,
        "select agent_id from app.agent_proposals where id = %s and tenant_id = %s",
        (proposal_id, ctx.tenant_id),
    )
    if row is None or row["agent_id"] != agent:
        raise AppError(422, "invalid_reference", "That proposal isn't for this AI employee.")


async def _record_review(ctx: WorkspaceContext, agent: Agent) -> None:
    """Who answers for it, for which rights, and what people changed in the proposal."""
    row = await fetch_one(
        ctx.conn,
        "select p.id, p.profile, p.model, p.simulated from app.agents a"
        " join app.agent_proposals p on p.id = a.proposal_id where a.id = %s and a.tenant_id = %s",
        (agent.id, ctx.tenant_id),
    )
    assert row is not None  # noqa: S101 - only called for a profile with a proposal
    now = agent.profile().model_dump(mode="json")
    proposed = AgentProfile.model_validate(row["profile"]).model_dump(mode="json")
    await audit.record(
        ctx,
        "agent.reviewed",
        target_type="agent",
        target_id=agent.id,
        target_label=agent.display_name,
        details={
            "version": agent.version,
            "proposal": str(row["id"]),
            "written_by": row["model"],
            "simulated": row["simulated"],
            "autonomy": agent.autonomy,
            "tools": agent.tools,
            "changed_by_people": [_LABELS.get(k, k) for k in now if now[k] != proposed[k]],
        },
    )


def _params(ctx: WorkspaceContext, profile: AgentProfile) -> dict[str, Any]:
    return {**profile.model_dump(), "config": Jsonb(config_of(profile)), "tenant": ctx.tenant_id}


async def _replace_collaborators(
    ctx: WorkspaceContext, agent_id: UUID, before: list[UUID], after: list[UUID]
) -> None:
    for other in set(after) - set(before):
        await ctx.conn.execute(
            "insert into app.agent_collaborators (tenant_id, agent_id, collaborator_id)"
            " values (%s, %s, %s)",
            (ctx.tenant_id, agent_id, other),
        )
    await ctx.conn.execute(
        "delete from app.agent_collaborators where tenant_id = %s and agent_id = %s"
        " and not collaborator_id = any(%s)",
        (ctx.tenant_id, agent_id, after),
    )


# Names instead of ids, so history still reads well after something is renamed or deleted.
_READABLE: dict[str, Callable[[Agent], Any]] = {
    "department_id": lambda a: a.department_name,
    "manager_agent_id": lambda a: a.manager_name if a.manager_agent_id else None,
    "manager_member_id": lambda a: a.manager_name if a.manager_member_id else None,
    "document_ids": lambda a: [d.name for d in a.documents],
    "collaborator_ids": lambda a: [c.name for c in a.collaborators],
}
_LABELS = {
    "department_id": "department",
    "manager_agent_id": "manager",
    "manager_member_id": "manager",
    "document_ids": "documents",
    "collaborator_ids": "collaborators",
}
# Short enough for the audit log. The rest is in the version history.
_IN_AUDIT = (
    "display_name",
    "hashtag",
    "job_title",
    "department",
    "manager",
    "autonomy",
    "model",
    "status",
    "portrait",
)


def _changes(before: Agent, after: Agent) -> dict[str, Any]:
    old, new = before.model_dump(mode="json"), after.model_dump(mode="json")
    result: dict[str, Any] = {}
    for name in (*AgentProfile.model_fields, "status"):
        if old[name] == new[name]:
            continue
        read = _READABLE.get(name)
        label = _LABELS.get(name, name)
        change = {
            "from": read(before) if read else old[name],
            "to": read(after) if read else new[name],
        }
        if label in result:  # the manager changed from a person to an AI employee, or back
            change = {k: result[label][k] or change[k] for k in ("from", "to")}
        result[label] = change
    if before.portrait_id != after.portrait_id:
        result["portrait"] = {
            "from": "Picture" if before.portrait_id else None,
            "to": "New picture" if after.portrait_id else None,
        }
    return result


async def write_version(
    ctx: WorkspaceContext, agent: Agent, reason: ChangeReason, changes: dict[str, Any]
) -> None:
    await ctx.conn.execute(
        "insert into app.agent_versions (tenant_id, agent_id, version, reason, profile, changes,"
        " changed_by, changed_by_label)"
        " select %s, %s, %s, %s, %s, %s, id, coalesce(nullif(full_name, ''), email)"
        " from app.users where id = %s",
        (
            ctx.tenant_id,
            agent.id,
            agent.version,
            reason,
            Jsonb(agent.profile().model_dump(mode="json")),
            Jsonb(changes),
            ctx.user_id,
        ),
    )


async def finish_change(
    ctx: WorkspaceContext,
    before: Agent,
    *,
    reason: ChangeReason = "edited",
    action: str = "agent.updated",
    extra: dict[str, Any] | None = None,
) -> Agent:
    """Call after changing an agent's row. Writes its next version and the audit entry."""
    after = await get(ctx, before.id)
    changes = _changes(before, after)
    if not changes:
        return after
    await ctx.conn.execute(
        "update app.agents set version = version + 1 where id = %s and tenant_id = %s",
        (before.id, ctx.tenant_id),
    )
    after = await get(ctx, before.id)
    await write_version(ctx, after, reason, changes)
    details = {k: v for k, v in changes.items() if k in _IN_AUDIT}
    longer = [k for k in changes if k not in _IN_AUDIT]
    if longer:
        details["also_changed"] = longer
    await audit.record(
        ctx,
        action,
        target_type="agent",
        target_id=after.id,
        target_label=after.display_name,
        details={**details, **(extra or {})},
    )
    return after


async def insert(
    ctx: WorkspaceContext,
    profile: AgentProfile,
    *,
    status: AgentStatus = "draft",
    template_code: str | None = None,
    portrait_id: UUID | None = None,
    action: str | None = "agent.created",
    proposal_id: UUID | None = None,
    reviewed: bool = False,
) -> Agent:
    """Call with the workspace locked and the plan limit checked."""
    reviewed = reviewed and status == "active" and proposal_id is not None
    if status == "active" and proposal_id and not reviewed:
        raise _REVIEW
    await _check_links(ctx, None, profile, None)
    check_model(profile)
    if status == "active":
        _require_complete(profile)
    try:
        row = await fetch_one(
            ctx.conn,
            "insert into app.agents (tenant_id, display_name, hashtag, job_title, biography,"
            " department_id, status, autonomy, manager_agent_id, manager_member_id, config,"
            " template_code, portrait_id, created_by, proposal_id, reviewed_by, reviewed_at)"
            " values (%(tenant)s, %(display_name)s,"
            " %(hashtag)s, %(job_title)s, %(biography)s, %(department_id)s, %(status)s,"
            " %(autonomy)s, %(manager_agent_id)s, %(manager_member_id)s, %(config)s,"
            " %(template)s, %(portrait)s, %(user)s, %(proposal)s, %(reviewer)s,"
            " case when %(reviewer)s::uuid is not null then now() end) returning id",
            {
                **_params(ctx, profile),
                "status": status,
                "template": template_code,
                "portrait": portrait_id,
                "user": ctx.user_id,
                "proposal": proposal_id,
                "reviewer": ctx.user_id if reviewed else None,
            },
        )
    except UniqueViolation as exc:
        raise _HASHTAG_TAKEN from exc
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await replace_documents(ctx, "agent", row["id"], [], profile.document_ids)
    await _replace_collaborators(ctx, row["id"], [], profile.collaborator_ids)
    agent = await get(ctx, row["id"])
    await write_version(ctx, agent, "created", {})
    if action:
        await audit.record(
            ctx,
            action,
            target_type="agent",
            target_id=agent.id,
            target_label=agent.display_name,
        )
    if reviewed:
        await _record_review(ctx, agent)
    return agent


async def update(ctx: WorkspaceContext, agent_id: UUID, body: UpdateAgent) -> Agent:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    before = await get(ctx, agent_id)
    if body.version != before.version:
        raise AppError(
            409, "changed_meanwhile", "Someone else changed this AI employee. Reload to see it."
        )
    if body.proposal_id is None:
        return await save(ctx, before, body)
    await require_proposal(ctx, body.proposal_id, agent_id)
    if before.status == "active" and not body.reviewed:
        raise _REVIEW
    await ctx.conn.execute(
        "update app.agents set proposal_id = %(proposal)s, reviewed_by = %(reviewer)s,"
        " reviewed_at = case when %(reviewer)s::uuid is not null then now() end"
        " where id = %(id)s and tenant_id = %(tenant)s",
        {
            "proposal": body.proposal_id,
            "reviewer": ctx.user_id if body.reviewed else None,
            "id": agent_id,
            "tenant": ctx.tenant_id,
        },
    )
    after = await save(ctx, before, body)
    if body.reviewed:
        await _record_review(ctx, after)
    return after


async def save(
    ctx: WorkspaceContext,
    before: Agent,
    profile: AgentProfile,
    reason: ChangeReason = "edited",
) -> Agent:
    """Call with the workspace locked."""
    old = before.profile()
    await _check_links(ctx, before.id, profile, old)
    if any(
        getattr(profile, f) != getattr(old, f)
        for f in ("model_provider", "model", "temperature", "effort")
    ):
        check_model(profile)
    if before.status == "active":
        _require_complete(profile)
    try:
        await ctx.conn.execute(
            "update app.agents set display_name = %(display_name)s, hashtag = %(hashtag)s,"
            " job_title = %(job_title)s, biography = %(biography)s,"
            " department_id = %(department_id)s, autonomy = %(autonomy)s,"
            " manager_agent_id = %(manager_agent_id)s, manager_member_id = %(manager_member_id)s,"
            " config = %(config)s where id = %(id)s and tenant_id = %(tenant)s",
            {**_params(ctx, profile), "id": before.id},
        )
    except UniqueViolation as exc:
        raise _HASHTAG_TAKEN from exc
    await replace_documents(ctx, "agent", before.id, old.document_ids, profile.document_ids)
    await _replace_collaborators(ctx, before.id, old.collaborator_ids, profile.collaborator_ids)
    return await finish_change(ctx, before, reason=reason)


async def set_status(ctx: WorkspaceContext, agent_id: UUID, body: SetAgentStatus) -> Agent:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    before = await get(ctx, agent_id)
    if body.status == before.status:
        return before
    if body.status == "active":
        _require_complete(before)
    reviews = body.status == "active" and before.needs_review
    if reviews and body.reviewed_version is None:
        raise _REVIEW
    if reviews and body.reviewed_version != before.version:
        raise AppError(
            409, "changed_meanwhile", "This AI employee changed since you reviewed it. Reload it."
        )
    if before.status == "archived":
        await entitlements.require_free_agent(ctx)
    extra: dict[str, Any] = {}
    if body.hand_over_to:
        if body.status == "active" or body.hand_over_to == agent_id:
            raise AppError(422, "invalid_reference", "Choose a different AI employee to take over.")
        other = await get_active(ctx, body.hand_over_to)
        extra["handed_over_to"] = other.display_name
    if body.hand_over_to or body.status == "archived":
        moved = await ctx.conn.execute(
            "update app.tasks set assignee_agent_id = %s where tenant_id = %s"
            " and assignee_agent_id = %s and status in ('open', 'in_progress', 'blocked')",
            (body.hand_over_to, ctx.tenant_id, agent_id),
        )
        if moved.rowcount:
            extra["tasks_moved" if body.hand_over_to else "tasks_unassigned"] = moved.rowcount
        await _move_reports(ctx, before, body.hand_over_to)
    await ctx.conn.execute(
        "update app.agents set status = %(status)s,"
        " reviewed_by = coalesce(%(reviewer)s, reviewed_by),"
        " reviewed_at = case when %(reviewer)s::uuid is null then reviewed_at else now() end"
        " where id = %(id)s and tenant_id = %(tenant)s",
        {
            "status": body.status,
            "reviewer": ctx.user_id if reviews else None,
            "id": agent_id,
            "tenant": ctx.tenant_id,
        },
    )
    if reviews:
        await _record_review(ctx, before)
    return await finish_change(ctx, before, action="agent.status_changed", extra=extra)


async def get_active(ctx: WorkspaceContext, agent_id: UUID) -> Agent:
    """For linking work to an agent that someone chose."""
    row = await fetch_one(
        ctx.conn,
        "select status from app.agents where id = %s and tenant_id = %s",
        (agent_id, ctx.tenant_id),
    )
    if row is None:
        raise AppError(422, "invalid_reference", "That AI employee isn't in this company.")
    if row["status"] != "active":
        raise AppError(422, "agent_not_active", "Choose an AI employee that is active.")
    return await get(ctx, agent_id)


def colleagues(agent: Agent) -> dict[UUID, str]:
    """Whom it may pass work to: the company's own org chart decides."""
    return {link.id: link.name for link in [*agent.collaborators, *agent.reports]}


async def _move_reports(ctx: WorkspaceContext, leaver: Agent, successor: UUID | None) -> None:
    """Whoever reported to the leaver reports to the successor, or else to the leaver's manager."""

    async def report_to(agent_id: UUID, manager_agent: UUID | None, member: UUID | None) -> None:
        before = await get(ctx, agent_id)
        await ctx.conn.execute(
            "update app.agents set manager_agent_id = %s, manager_member_id = %s"
            " where id = %s and tenant_id = %s",
            (manager_agent, member, agent_id, ctx.tenant_id),
        )
        await finish_change(ctx, before)

    if successor and await _reports_to(ctx, successor, leaver.id):
        # Lifted out first, so moving the others under it cannot form a loop.
        await report_to(successor, leaver.manager_agent_id, leaver.manager_member_id)
    rows = await fetch_all(
        ctx.conn,
        "select id from app.agents where tenant_id = %s and manager_agent_id = %s",
        (ctx.tenant_id, leaver.id),
    )
    for row in rows:
        if successor:
            await report_to(row["id"], successor, None)
        else:
            await report_to(row["id"], leaver.manager_agent_id, leaver.manager_member_id)


async def list_versions(
    ctx: WorkspaceContext, agent_id: UUID, paging: PageParams
) -> Page[AgentVersion]:
    await get(ctx, agent_id)
    return await paginate(
        ctx.conn,
        AgentVersion,
        "select version, reason, changed_by_label, changes, created_at from app.agent_versions"
        " where tenant_id = %(tenant)s and agent_id = %(id)s",
        {"tenant": ctx.tenant_id, "id": agent_id},
        order="version desc",
        paging=paging,
    )


async def restore_version(ctx: WorkspaceContext, agent_id: UUID, version: int) -> Agent:
    """Brings back the profile. Status and picture stay as they are now."""
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    before = await get(ctx, agent_id)
    row = await fetch_one(
        ctx.conn,
        "select profile from app.agent_versions where tenant_id = %s and agent_id = %s"
        " and version = %s",
        (ctx.tenant_id, agent_id, version),
    )
    if row is None:
        raise AppError(404, "version_not_found", "That version doesn't exist.")
    profile = await without_dead_links(ctx, AgentProfile.model_validate(row["profile"]), agent_id)
    if not ctx.can(Permission.DOCUMENTS_READ):
        profile = profile.model_copy(update={"document_ids": before.document_ids})
    return await save(ctx, before, profile, "version_restored")


async def without_dead_links(
    ctx: WorkspaceContext, profile: AgentProfile, agent_id: UUID | None = None
) -> AgentProfile:
    """An older profile can point to things that were since archived, removed or deleted."""
    row = await fetch_one(
        ctx.conn,
        """
        select
          (select id from app.departments where tenant_id = %(tenant)s
            and id = %(department_id)s and status = 'active') as department_id,
          (select id from app.memberships where tenant_id = %(tenant)s
            and id = %(manager_member_id)s and status = 'active') as manager_member_id,
          (select id from app.agents where tenant_id = %(tenant)s
            and id = %(manager_agent_id)s and status <> 'archived') as manager_agent_id,
          array(select id from app.agents where tenant_id = %(tenant)s
            and id = any(%(collaborator_ids)s) and status <> 'archived'
            and id is distinct from %(self)s::uuid) as collaborator_ids,
          array(select id from app.documents where tenant_id = %(tenant)s
            and id = any(%(document_ids)s)) as document_ids
        """,
        {
            **profile.model_dump(
                include={
                    "department_id",
                    "manager_member_id",
                    "manager_agent_id",
                    "collaborator_ids",
                    "document_ids",
                }
            ),
            "tenant": ctx.tenant_id,
            "self": agent_id,
        },
    )
    links = dict(row or {})
    if not ctx.can(Permission.DOCUMENTS_READ):
        links["document_ids"] = []
    manager = links.get("manager_agent_id")
    if agent_id and manager and await _reports_to(ctx, manager, agent_id):
        links["manager_agent_id"] = None
    return profile.model_copy(update=links)
