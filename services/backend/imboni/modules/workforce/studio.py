"""Help with writing and trying out a profile before it is used. Nothing here acts."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from imboni.ai.providers import DEFAULT_MODEL, Answer, Anthropic
from imboni.core.context import WorkspaceContext, WorkspaceSession, lock_workspace
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.modules.entitlements import service as entitlements
from imboni.modules.workforce import agents
from imboni.modules.workforce.catalogue import TOOLS
from imboni.modules.workforce.profile import AgentProfile, check_model, missing_for_activation


class Preview(BaseModel):
    """What the AI employee will be told. The limits are also enforced in code."""

    instructions: str
    missing: list[str]
    limits: agents.Limits


class DraftRequest(BaseModel):
    job_title: Annotated[str, text(120, 2)]
    department_id: UUID | None = None
    brief: Annotated[str, text(2000)] = ""


class ProfileDraft(BaseModel):
    """Suggestions for a person to review. Never saved by themselves."""

    biography: str = Field(description="Two sentences that introduce this AI employee")
    job_description: str = Field(description="One short paragraph")
    responsibilities: list[str] = Field(description="Four to eight, one short line each")
    skills: list[str] = Field(description="Four to eight, one to three words each")
    system_instructions: str = Field(description="How to work, what to check and what to avoid")


class TestRequest(BaseModel):
    profile: AgentProfile
    message: Annotated[str, text(4000, 1)]


class TestAnswer(BaseModel):
    answer: str
    model: str


_AUTONOMY = {
    "advisory": "You give advice. People do the work.",
    "assisted": "You prepare work. A person carries it out.",
    "approved_autonomous": "You may carry out an action only after a person approves it.",
    "controlled_autonomous": "You may carry out routine work with the tools you are given.",
}
_DETAIL = {"brief": "Keep answers short.", "balanced": "", "thorough": "Give thorough answers."}


async def preview(ctx: WorkspaceContext, profile: AgentProfile) -> Preview:
    row = await fetch_one(
        ctx.conn,
        "select t.name as company, d.name as department, d.config from app.tenants t"
        " left join app.departments d on d.tenant_id = t.id and d.id = %s where t.id = %s",
        (profile.department_id, ctx.tenant_id),
    )
    assert row is not None  # noqa: S101 - the workspace was just checked
    limits = agents.limits_for(profile, row["config"])
    return Preview(
        instructions=_compile(profile, limits, row["company"], row["department"]),
        missing=missing_for_activation(profile),
        limits=limits,
    )


def _compile(
    profile: AgentProfile, limits: agents.Limits, company: str, department: str | None
) -> str:
    def lines(values: list[str]) -> str:
        return "\n".join(f"- {value}" for value in values)

    style = [f"Write in a {profile.tone} tone.", _DETAIL[profile.detail]]
    if profile.language:
        style.append(f"Answer in {profile.language} unless asked otherwise.")
    tools = [t.name for t in TOOLS if t.code in limits.tools]
    place = f" in {department}" if department else ""
    parts = [
        f"You are {profile.display_name}, {profile.job_title}{place} at {company}. You are an AI"
        " employee, and you say so if someone asks.",
        profile.job_description,
        profile.responsibilities and "Your responsibilities:\n" + lines(profile.responsibilities),
        profile.skills and "Your skills: " + ", ".join(profile.skills),
        profile.system_instructions,
        profile.knowledge_notes and "What you know:\n" + profile.knowledge_notes,
        profile.kpis
        and "Your targets:\n" + lines([f"{k.name}: {k.target} ({k.period})" for k in profile.kpis]),
        " ".join(part for part in style if part),
        _AUTONOMY[limits.autonomy],
        "Always ask a person to approve anything about money, contracts, people's jobs, security"
        " or live systems. You cannot approve your own requests or change your own permissions.",
        "Tools you may be given: " + (", ".join(tools) if tools else "none") + ".",
        "Never say that something was done unless a tool confirms it. If you don't know, say so.",
    ]
    return "\n\n".join(part for part in parts if part)


async def _ask[T](
    session: WorkspaceSession,
    purpose: Literal["profile_draft", "profile_test"],
    model: str,
    call: Callable[[], Awaitable[Answer[T]]],
) -> Answer[T]:
    """Reserve a request, wait for the model with no database connection open, then record it."""
    async with session.open() as ctx:
        ctx = await lock_workspace(ctx)
        await entitlements.require_ai_request(ctx)
        row = await fetch_one(
            ctx.conn,
            "insert into app.ai_requests (tenant_id, purpose, provider, model, requested_by)"
            " values (%s, %s, 'anthropic', %s, %s) returning id",
            (ctx.tenant_id, purpose, model, ctx.user_id),
        )
        assert row is not None  # noqa: S101 - insert returning always returns a row
    answer: Answer[T] | None = None
    try:
        answer = await call()
        return answer
    finally:
        async with session.open() as ctx:
            await ctx.conn.execute(
                "update app.ai_requests set status = %s, input_tokens = %s, output_tokens = %s,"
                " finished_at = now() where id = %s and tenant_id = %s",
                (
                    "succeeded" if answer else "failed",
                    answer.input_tokens if answer else None,
                    answer.output_tokens if answer else None,
                    row["id"],
                    ctx.tenant_id,
                ),
            )


async def draft(session: WorkspaceSession, ai: Anthropic, body: DraftRequest) -> ProfileDraft:
    ai.require_ready()
    async with session.open() as ctx:
        row = await fetch_one(
            ctx.conn,
            "select name, description from app.departments where tenant_id = %s and id = %s",
            (ctx.tenant_id, body.department_id),
        )
    prompt = f"Job title: {body.job_title}\n"
    if row:
        prompt += f"Department: {row['name']}. {row['description']}\n"
    if body.brief:
        prompt += f"What the company wants from this role:\n{body.brief}\n"
    answer = await _ask(
        session,
        "profile_draft",
        DEFAULT_MODEL,
        lambda: ai.fill_in(
            ProfileDraft,
            model=DEFAULT_MODEL,
            system="You write profiles for AI employees that work inside a company. Write plainly"
            " and specifically for the role. The instructions must tell the AI employee to leave"
            " sensitive decisions to people, never to invent facts and to say when it is unsure."
            " Don't promise abilities, results or tools.",
            prompt=prompt,
        ),
    )
    value = answer.value
    # Cut to what a profile can hold, so the person can save it straight away.
    return ProfileDraft(
        biography=value.biography[:2000],
        job_description=value.job_description[:5000],
        responsibilities=[r[:300] for r in value.responsibilities if r.strip()][:20],
        skills=[s[:80] for s in value.skills if s.strip()][:30],
        system_instructions=value.system_instructions[:10000],
    )


async def test(session: WorkspaceSession, ai: Anthropic, body: TestRequest) -> TestAnswer:
    profile = body.profile
    check_model(profile)
    if profile.model_provider is None:
        raise AppError(422, "no_model", "Choose a model first.")
    if profile.model_provider != "anthropic":
        raise AppError(
            409, "ai_provider_unavailable", "Only Anthropic models can be tested at the moment."
        )
    ai.require_ready()
    async with session.open() as ctx:
        compiled = await preview(ctx, profile)
    answer = await _ask(
        session,
        "profile_test",
        profile.model,
        lambda: ai.write(
            model=profile.model,
            system=compiled.instructions
            + "\n\nThis is a test conversation. You have no tools and can't take any action.",
            prompt=body.message,
            effort=profile.effort or "medium",
        ),
    )
    return TestAnswer(answer=answer.value, model=answer.model)
