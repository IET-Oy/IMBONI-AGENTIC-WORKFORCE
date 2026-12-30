"""How long a company keeps things, and how it searches its files."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from imboni.ai.embedding import EMBEDDERS, MeaningProvider
from imboni.core.context import Scope, WorkspaceContext, lock_workspace
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.intelligence.connections import AI, connections

Days = Annotated[int, Field(ge=1, le=3650)]
Language = Literal["eng", "fin", "swe", "fra", "deu", "spa", "por", "ita", "nld", "swa", "ara"]


class SaveKnowledgeSettings(BaseModel):
    # None: only words are matched, and no file text is sent to an AI provider for searching.
    meaning_provider: MeaningProvider | None
    ocr_languages: Annotated[list[Language], Field(min_length=1, max_length=3)]
    # Days until deletion. None: kept until a person deletes it.
    conversation_file_days: Days | None
    task_file_days: Days | None
    task_note_days: Days | None
    agent_note_days: Days | None


class MeaningChoice(BaseModel):
    provider: MeaningProvider
    model: str
    # US dollars per million tokens, from published list prices.
    price: float
    # Whether the provider is connected and allowed in AI settings.
    usable: bool


class KnowledgeSettings(SaveKnowledgeSettings):
    choices: list[MeaningChoice]
    # The stand-in for testing answers instead of a real provider.
    simulated: bool


async def load(scope: Scope) -> SaveKnowledgeSettings:
    row = await fetch_one(
        scope.conn, "select * from app.knowledge_settings where tenant_id = %s", (scope.tenant_id,)
    )
    return SaveKnowledgeSettings.model_validate(dict(row or {}))


async def get(ctx: WorkspaceContext, ai: AI) -> KnowledgeSettings:
    found = await connections(ctx, ai.providers)
    return KnowledgeSettings(
        **(await load(ctx)).model_dump(),
        choices=[
            MeaningChoice(provider=p, model=e.model, price=e.price, usable=found[p].usable)
            for p, e in EMBEDDERS.items()
        ],
        simulated=ai.providers.simulated,
    )


async def save(ctx: WorkspaceContext, ai: AI, body: SaveKnowledgeSettings) -> KnowledgeSettings:
    ctx = await lock_workspace(ctx, Permission.DOCUMENTS_MANAGE)
    if ctx.department_scoped:
        raise AppError(403, "not_allowed", "Only someone who manages every department can do this.")
    before = await load(ctx)
    if body.meaning_provider != before.meaning_provider:
        # It decides where the text of files is sent.
        ctx.require(Permission.AI_MANAGE)
        if body.meaning_provider:
            found = await connections(ctx, ai.providers)
            if not found[body.meaning_provider].usable:
                raise AppError(
                    409,
                    "ai_awaiting_credentials",
                    "Connect and allow this provider in AI settings first.",
                )
    values = body.model_dump() | {"ocr_languages": list(dict.fromkeys(body.ocr_languages))}
    await ctx.conn.execute(
        "update app.knowledge_settings set meaning_provider = %(meaning_provider)s,"
        " ocr_languages = %(ocr_languages)s, conversation_file_days = %(conversation_file_days)s,"
        " task_file_days = %(task_file_days)s, task_note_days = %(task_note_days)s,"
        " agent_note_days = %(agent_note_days)s where tenant_id = %(tenant)s",
        {**values, "tenant": ctx.tenant_id},
    )
    if body.meaning_provider != before.meaning_provider:
        # Half an index of the old choice can't be mixed with the new one.
        await ctx.conn.execute(
            "update app.document_chunks c set embedding = null from app.documents d"
            " where d.id = c.document_id and c.tenant_id = %s and d.meaning_model is null"
            " and c.embedding is not null",
            (ctx.tenant_id,),
        )
        # Files that couldn't be indexed with the old choice get a new chance.
        await ctx.conn.execute(
            "update app.documents set meaning_attempts = 0, meaning_error = null,"
            " meaning_lease_until = null where tenant_id = %s",
            (ctx.tenant_id,),
        )
    changes = audit.changes(before, body, tuple(SaveKnowledgeSettings.model_fields))
    if changes:
        await audit.record(
            ctx,
            "knowledge_settings.updated",
            target_type="workspace",
            target_id=ctx.tenant_id,
            target_label="Knowledge settings",
            details=changes,
        )
    return await get(ctx, ai)


async def day_after(scope: Scope, days: int | None) -> date | None:
    """The company's own day, this many days from today."""
    if days is None:
        return None
    row = await fetch_one(
        scope.conn,
        "select (now() at time zone timezone)::date + %s::integer as day"
        " from app.company_settings where tenant_id = %s",
        (days, scope.tenant_id),
    )
    return row["day"] if row else None
