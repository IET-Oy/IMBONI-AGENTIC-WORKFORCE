"""Searching the text of files, by words and by meaning.

Two rules hold for every search, and both are part of the query, so nothing else is ever read:
the person it is for may see the file, and the AI employee was given it."""

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel

from imboni.ai.embedding import EMBEDDERS
from imboni.core.context import Scope, WorkspaceContext
from imboni.core.db import fetch_all
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.meaning import measure
from imboni.modules.intelligence.metering import Work
from imboni.modules.knowledge import settings
from imboni.modules.workforce import agents
from imboni.modules.workforce.profile import AgentProfile


class FindPassages(BaseModel):
    query: Annotated[str, text(300, 2)]
    # Show what this AI employee would find. Files that you may not see yourself are left out.
    agent_id: UUID | None = None


class Passage(BaseModel):
    ref: str
    document_id: UUID
    document: str
    version: int = 1
    # Where in the file, such as "Page 3".
    place: str = ""
    # Why this AI employee may read it. person: a person searched.
    access: Literal["agent", "initiative", "department", "company", "person"]
    # What matched.
    match: Literal["words", "meaning", "both"] = "words"
    text: str


class Found(BaseModel):
    passages: list[Passage]
    by_meaning: bool
    # Set if searching by meaning is on and didn't work this time.
    note: str = ""


@dataclass(frozen=True)
class Question:
    """A question and, if the company searches by meaning, its vector."""

    words: str
    vector: list[float] | None = None
    model: str | None = None
    note: str = ""


class Sessions(Protocol):
    def open(self) -> AbstractAsyncContextManager[WorkspaceContext]: ...

    def settle(self) -> AbstractAsyncContextManager[Scope]: ...


async def prepare(session: Sessions, ai: AI, work: Work, words: str) -> Question:
    """Asks the AI provider, so call it without a transaction open. Never fails: without an
    answer, the search goes by words alone and says so."""
    async with session.open() as ctx:
        ctx.require(Permission.DOCUMENTS_READ)
        provider = (await settings.load(ctx)).meaning_provider
        user_id = ctx.user_id
    if provider is None:
        return Question(words)
    try:
        found = await measure(session, ai, work, user_id, provider, [words], "question")
    except AppError as exc:
        return Question(words, note=f"Only words were matched. {exc.message}")
    return Question(words, found.values[0], EMBEDDERS[provider].model)


async def find_passages(
    ctx: WorkspaceContext,
    agent_id: UUID | None,
    question: Question,
    limit: int,
    shared: list[UUID] | None = None,
    draft: AgentProfile | None = None,
) -> list[Passage]:
    """For an AI employee: only files given to it, to its department or to all, and those a
    person attached for exactly this work. A draft of one finds what it would with its profile as
    it is, saved or not. Without either: the library, for the person.
    Row level security leaves out every file that the person may not see."""
    ctx.require(Permission.DOCUMENTS_READ)
    rows = await fetch_all(
        ctx.conn,
        """
        with words as (
          select string_agg(quote_literal(lexeme), ' | ')::tsquery as q
          from unnest(to_tsvector('simple', %(query)s)) where length(lexeme) > 2),
        readable as materialized (
          select f.id, f.name, f.version, f.meaning_model, case
              when not %(for_ai)s then case when f.origin = 'library' then 'person' end
              when f.id = any(%(shared)s) then 'initiative'
              when f.origin <> 'library' then null
              when f.id = any(%(given)s) then 'agent'
              when exists (select from app.agent_documents l where l.tenant_id = f.tenant_id
                and l.document_id = f.id and l.agent_id = a.id) then 'agent'
              when exists (select from app.department_documents l where l.tenant_id = f.tenant_id
                and l.document_id = f.id
                and l.department_id = coalesce(%(department)s::uuid, a.department_id))
                then 'department'
              when f.ai_shared then 'company' end as access
          from app.documents f
            left join app.agents a on a.id = %(agent)s and a.tenant_id = f.tenant_id
          where f.tenant_id = %(tenant)s and f.text_status = 'ready'),
        by_words as (
          select c.document_id, c.position,
            row_number() over (order by ts_rank_cd(c.words, w.q, 1) desc, r.name, c.position) as n
          from readable r join app.document_chunks c on c.document_id = r.id, words w
          where r.access is not null and c.tenant_id = %(tenant)s and c.words @@ w.q
          order by n limit 50),
        by_meaning as (
          select c.document_id, c.position, row_number() over (order by
              c.embedding operator(extensions.<=>) %(vector)s::extensions.vector) as n
          from readable r join app.document_chunks c on c.document_id = r.id
          where %(vector)s::text is not null and r.access is not null
            and r.meaning_model = %(model)s and c.tenant_id = %(tenant)s
            and c.embedding is not null
          order by n limit 50)
        select left(r.id::text, 8) || '-' || c.position as ref, r.id as document_id,
          r.name as document, r.version, c.place, r.access, c.content as text,
          case when w.n is null then 'meaning' when m.n is null then 'words' else 'both' end
            as match
        from by_words w full join by_meaning m using (document_id, position)
          join readable r on r.id = document_id
          join app.document_chunks c on c.document_id = r.id
            and c.position = coalesce(w.position, m.position)
        order by coalesce(1.0 / (60 + w.n), 0) + coalesce(1.0 / (60 + m.n), 0) desc,
          r.name, c.position limit %(limit)s
        """,
        {
            "tenant": ctx.tenant_id,
            "agent": agent_id,
            "for_ai": agent_id is not None or draft is not None,
            "given": draft.document_ids if draft else [],
            "department": draft and draft.department_id,
            "query": question.words,
            "vector": question.vector and str(question.vector),
            "model": question.model,
            "limit": limit,
            "shared": shared or [],
        },
    )
    return [Passage.model_validate(row) for row in rows]


async def search(session: Sessions, ai: AI, body: FindPassages) -> Found:
    """For people."""
    if body.agent_id:
        async with session.open() as ctx:
            ctx.require(Permission.AGENTS_READ)
            await agents.get(ctx, body.agent_id)
    question = await prepare(session, ai, Work("search", agent_id=body.agent_id), body.query)
    async with session.open() as ctx:
        return Found(
            passages=await find_passages(ctx, body.agent_id, question, 20),
            by_meaning=question.vector is not None,
            note=question.note,
        )
