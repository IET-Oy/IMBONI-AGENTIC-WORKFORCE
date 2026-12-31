"""Starting points for AI employees. They are always copied, so nothing is ever linked."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from imboni.adapters.storage import Storage
from imboni.ai.models import DEFAULT_MODEL
from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.workforce import agents, portraits
from imboni.modules.workforce.agents import Agent, CreateAgent
from imboni.modules.workforce.default_agents import AGENTS, BY_CODE, DefaultAgent
from imboni.modules.workforce.defaults import kpi
from imboni.modules.workforce.departments import Added
from imboni.modules.workforce.profile import FROM_TEMPLATE, AgentProfile

MAX_TEMPLATES = 50


class SaveTemplate(BaseModel):
    agent_id: UUID
    name: Annotated[str, text(80, 2)]
    description: Annotated[str, text(500)] = ""


class Template(BaseModel):
    kind: Literal["default", "private"]
    # One of these says which template it is.
    code: str | None = None
    id: UUID | None = None
    name: str
    description: str
    portrait_id: UUID | None = None
    # Ready for a new AI employee here: links are checked and the hashtag is free.
    profile: AgentProfile
    created_at: datetime | None = None


def _default_profile(default: DefaultAgent, hashtag: str) -> AgentProfile:
    return AgentProfile(
        display_name=default.name,
        hashtag=hashtag,
        job_title=default.job_title,
        biography=default.biography,
        job_description=default.job_description,
        responsibilities=list(default.responsibilities),
        skills=list(default.skills),
        system_instructions=default.instructions,
        knowledge_needs=list(default.knowledge_needs),
        reports_due=list(default.reports_due),
        escalate_when=list(default.escalate_when),
        notice=default.notice,
        tone=default.tone,
        model_provider="anthropic",
        model=DEFAULT_MODEL,
        effort="medium",
        tools=list(default.tools),
        autonomy=default.autonomy,
        kpis=[kpi(goal) for goal in default.kpis],
    )


class Places:
    """Where default templates fit in this company."""

    def __init__(
        self, departments: dict[str, UUID], agents_by_code: dict[str, UUID], taken: set[str]
    ) -> None:
        self.departments, self.agents, self.taken = departments, agents_by_code, taken

    @classmethod
    async def load(cls, ctx: WorkspaceContext) -> "Places":
        tenant = (ctx.tenant_id,)
        departments = await fetch_all(
            ctx.conn,
            "select template_code, id from app.departments where tenant_id = %s"
            " and status = 'active' and template_code is not null",
            tenant,
        )
        # The oldest one wins when a template was used twice.
        existing = await fetch_all(
            ctx.conn,
            "select distinct on (template_code) template_code, id from app.agents"
            " where tenant_id = %s and status <> 'archived' and template_code is not null"
            " order by template_code, created_at, id",
            tenant,
        )
        hashtags = await fetch_all(
            ctx.conn, "select hashtag from app.agent_hashtags where tenant_id = %s", tenant
        )
        return cls(
            {r["template_code"]: r["id"] for r in departments},
            {r["template_code"]: r["id"] for r in existing},
            {r["hashtag"] for r in hashtags},
        )

    def free_hashtag(self, wanted: str) -> str:
        candidate, n = wanted, 1
        while candidate in self.taken:
            n += 1
            candidate = f"{wanted[: 29 - len(str(n))]}_{n}"
        return candidate

    def default(self, default: DefaultAgent) -> AgentProfile:
        profile = _default_profile(default, self.free_hashtag(default.code))
        return profile.model_copy(
            update={
                "department_id": self.departments.get(default.department or ""),
                "manager_agent_id": self.agents.get(default.reports_to or ""),
            }
        )


async def list_templates(ctx: WorkspaceContext) -> list[Template]:
    places = await Places.load(ctx)
    rows = await fetch_all(
        ctx.conn,
        "select id, name, description, portrait_id, profile, created_at from app.agent_templates"
        " where tenant_id = %s order by lower(name)",
        (ctx.tenant_id,),
    )
    result = []
    for row in rows:
        profile = await agents.without_dead_links(ctx, AgentProfile.model_validate(row["profile"]))
        profile.hashtag = places.free_hashtag(profile.hashtag)
        result.append(Template.model_validate({**row, "kind": "private", "profile": profile}))
    return result + [
        Template(
            kind="default",
            code=default.code,
            name=default.name,
            description=default.biography,
            profile=places.default(default),
        )
        for default in AGENTS
    ]


async def save_template(ctx: WorkspaceContext, body: SaveTemplate) -> Template:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    agent = await agents.get(ctx, body.agent_id)
    count = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.agent_templates where tenant_id = %s",
        (ctx.tenant_id,),
    )
    if count and count["n"] >= MAX_TEMPLATES:
        raise AppError(
            409, "template_limit_reached", f"You can keep up to {MAX_TEMPLATES} templates."
        )
    try:
        row = await fetch_one(
            ctx.conn,
            "insert into app.agent_templates"
            " (tenant_id, name, description, template_code, portrait_id, profile, created_by,"
            " proposal_id) select %s, %s, %s, %s, %s, %s, %s, a.proposal_id from app.agents a"
            " where a.id = %s and a.tenant_id = %s returning id",
            (
                ctx.tenant_id,
                body.name,
                body.description,
                agent.template_code,
                agent.portrait_id,
                Jsonb(agent.profile().model_dump(mode="json")),
                ctx.user_id,
                agent.id,
                ctx.tenant_id,
            ),
        )
    except UniqueViolation as exc:
        raise AppError(409, "name_taken", "Another template already has this name.") from exc
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await audit.record(
        ctx,
        "agent_template.created",
        target_type="agent_template",
        target_id=row["id"],
        target_label=body.name,
    )
    return next(t for t in await list_templates(ctx) if t.id == row["id"])


async def delete_template(ctx: WorkspaceContext, storage: Storage, template_id: UUID) -> None:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    row = await fetch_one(
        ctx.conn,
        "delete from app.agent_templates where tenant_id = %s and id = %s"
        " returning name, portrait_id",
        (ctx.tenant_id, template_id),
    )
    if row is None:
        raise AppError(404, "template_not_found", "Template not found.")
    await audit.record(
        ctx,
        "agent_template.deleted",
        target_type="agent_template",
        target_id=template_id,
        target_label=row["name"],
    )
    await portraits.discard_unused(ctx, storage, row["portrait_id"])


async def create_agent(ctx: WorkspaceContext, body: CreateAgent) -> Agent:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    await entitlements.require_free_agent(ctx)
    code, portrait_id, proposal_id = body.template_code, None, body.proposal_id
    if proposal_id:
        await agents.require_proposal(ctx, proposal_id, None)
    if code is not None and code not in BY_CODE:
        raise AppError(422, "invalid_reference", "That template doesn't exist.")
    if body.template_id:
        row = await fetch_one(
            ctx.conn,
            "select template_code, portrait_id, proposal_id from app.agent_templates"
            " where tenant_id = %s and id = %s",
            (ctx.tenant_id, body.template_id),
        )
        if row is None:
            raise AppError(422, "invalid_reference", "That template isn't in this company.")
        code, portrait_id = row["template_code"], row["portrait_id"]
        proposal_id = proposal_id or row["proposal_id"]
    return await agents.insert(
        ctx,
        body,
        status="active" if body.activate else "draft",
        template_code=code,
        portrait_id=portrait_id,
        proposal_id=proposal_id,
        reviewed=body.reviewed,
    )


async def add_default_team(ctx: WorkspaceContext) -> Added:
    """One draft from every default template this company isn't using yet."""
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    places = await Places.load(ctx)
    missing = [default for default in AGENTS if default.code not in places.agents]
    current = await entitlements.get_subscription(ctx)
    free = current.agents_limit - current.agents_used
    if len(missing) > free:
        raise AppError(
            409,
            "agent_limit_reached",
            f"The default team needs {len(missing)} places and your plan has {max(free, 0)} left.",
        )
    for default in missing:
        agent = await agents.insert(
            ctx, places.default(default), template_code=default.code, action=None
        )
        places.agents[default.code] = agent.id
        places.taken.add(agent.hashtag)
    if missing:
        await audit.record(
            ctx,
            "agent.default_team_added",
            target_type="workspace",
            target_id=ctx.tenant_id,
            target_label=f"{len(missing)} default AI employees",
        )
    return Added(added=len(missing))


async def duplicate(ctx: WorkspaceContext, agent_id: UUID) -> Agent:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    original = await agents.get(ctx, agent_id)
    await entitlements.require_free_agent(ctx)
    places = await Places.load(ctx)
    profile = await agents.without_dead_links(ctx, original.profile())
    profile.display_name = f"{profile.display_name[:73]} (copy)"
    profile.hashtag = places.free_hashtag(f"{profile.hashtag[:25]}_copy")
    source = await fetch_one(
        ctx.conn,
        "select proposal_id from app.agents where id = %s and tenant_id = %s",
        (agent_id, ctx.tenant_id),
    )
    return await agents.insert(
        ctx,
        profile,
        template_code=original.template_code,
        portrait_id=original.portrait_id,
        # A copy gets a review of its own.
        proposal_id=source["proposal_id"] if source else None,
    )


async def restore_default(ctx: WorkspaceContext, agent_id: UUID) -> Agent:
    """Replaces the configuration. Name, hashtag, picture, place, knowledge and model stay."""
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    before = await agents.get(ctx, agent_id)
    default = BY_CODE.get(before.template_code or "")
    if default is None:
        raise AppError(409, "no_default", "This AI employee didn't start from a default template.")
    values = _default_profile(default, before.hashtag).model_dump(include=set(FROM_TEMPLATE))
    # Validated again, because kpis are nested models.
    profile = AgentProfile.model_validate({**before.profile().model_dump(), **values})
    return await agents.save(ctx, before, profile, "default_restored")
