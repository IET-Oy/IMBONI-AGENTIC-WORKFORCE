"""Help with writing and trying out a profile before it is used. Nothing here acts."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError

from imboni.ai.models import DEFAULT_MODEL
from imboni.ai.types import Reply, Request
from imboni.core.context import WorkspaceContext, WorkspaceSession
from imboni.core.db import fetch_one
from imboni.core.fields import text
from imboni.modules.intelligence import metering
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.metering import Work
from imboni.modules.intelligence.routing import Need
from imboni.modules.workforce import agents, autonomy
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
    # From the stand-in for testing, not from a real AI model.
    simulated: bool


_AUTONOMY = {
    "advisory": "You advise and propose. People do the work.",
    "assisted": "You prepare work. A person confirms each action before it happens.",
    "approved_autonomous": "You may carry out routine actions that people approved beforehand."
    " For others, a person is asked first.",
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
    ceilings = await autonomy.for_department(ctx, profile.department_id)
    limits = agents.limits_for(profile, row["config"], ceilings)
    return Preview(
        instructions=compile_instructions(
            Place(row["company"], row["department"]), profile, limits
        ),
        missing=missing_for_activation(profile),
        limits=limits,
    )


@dataclass(frozen=True)
class Place:
    company: str
    department: str | None


def compile_instructions(place: Place, profile: AgentProfile, limits: agents.Limits) -> str:
    """The same text for the preview, a test conversation and real work."""

    def lines(values: list[str]) -> str:
        return "\n".join(f"- {value}" for value in values)

    style = [f"Write in a {profile.tone} tone.", _DETAIL[profile.detail]]
    if profile.language:
        style.append(f"Answer in {profile.language} unless asked otherwise.")
    tools = [t.name for t in TOOLS if t.code in limits.tools and t.status == "implemented"]
    department = f" in {place.department}" if place.department else ""
    parts = [
        f"You are {profile.display_name}, {profile.job_title}{department} at {place.company}."
        " You are an AI employee, and you say so if someone asks.",
        profile.job_description,
        profile.responsibilities and "Your responsibilities:\n" + lines(profile.responsibilities),
        profile.skills and "Your skills: " + ", ".join(profile.skills),
        profile.system_instructions,
        profile.knowledge_notes and "What you know:\n" + profile.knowledge_notes,
        profile.kpis
        and "Your targets:\n" + lines([f"{k.name}: {k.target} ({k.period})" for k in profile.kpis]),
        " ".join(part for part in style if part),
        _AUTONOMY[limits.autonomy],
        "Always ask a person to approve anything about money, contracts, people's jobs, security,"
        " accounts or live systems. You cannot approve your own requests or change your own"
        " permissions.",
        "Tools you may be given: " + (", ".join(tools) if tools else "none") + ".",
        "Never say that something was done unless a tool confirms it. If you don't know, say so.",
    ]
    return "\n\n".join(part for part in parts if part)


def _fits(reply: Reply) -> bool:
    try:
        ProfileDraft.model_validate_json(reply.text)
    except ValidationError:
        return False
    return True


async def draft(session: WorkspaceSession, ai: AI, body: DraftRequest) -> ProfileDraft:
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
    answer = await metering.ask(
        session,
        ai,
        Work("profile_draft"),
        Need(DEFAULT_MODEL, "medium", "standard"),
        Request(
            system="You write profiles for AI employees that work inside a company. Write plainly"
            " and specifically for the role. The instructions must tell the AI employee to leave"
            " sensitive decisions to people, never to invent facts and to say when it is unsure."
            " Don't promise abilities, results or tools.",
            turns=[{"role": "user", "text": prompt}],
            answer_schema=ProfileDraft.model_json_schema(),
        ),
        _fits,
    )
    value = ProfileDraft.model_validate_json(answer.reply.text)
    # Cut to what a profile can hold, so the person can save it straight away.
    return ProfileDraft(
        biography=value.biography[:2000],
        job_description=value.job_description[:5000],
        responsibilities=[r[:300] for r in value.responsibilities if r.strip()][:20],
        skills=[s[:80] for s in value.skills if s.strip()][:30],
        system_instructions=value.system_instructions[:10000],
    )


async def test(session: WorkspaceSession, ai: AI, body: TestRequest) -> TestAnswer:
    profile = body.profile
    check_model(profile)
    async with session.open() as ctx:
        compiled = await preview(ctx, profile)
    answer = await metering.ask(
        session,
        ai,
        Work("profile_test"),
        Need(profile.model or None, profile.effort, "standard"),
        Request(
            system=compiled.instructions
            + "\n\nThis is a test conversation. You have no tools and can't take any action.",
            turns=[{"role": "user", "text": body.message}],
        ),
        lambda reply: bool(reply.text),
    )
    return TestAnswer(
        answer=answer.reply.text,
        model=answer.reply.model,
        simulated=ai.providers.simulated,
    )
