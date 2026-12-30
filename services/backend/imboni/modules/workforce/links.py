"""Documents linked to a department or an AI employee as knowledge sources."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext, not_allowed
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import Permission

_LINKS = {
    "department": ("department_documents", "department_id"),
    "agent": ("agent_documents", "agent_id"),
}


class Link(BaseModel):
    id: UUID
    name: str


def visible(ctx: WorkspaceContext, documents: list[dict[str, Any]]) -> list[Link]:
    """File names are only for people who may see documents."""
    allowed = ctx.can(Permission.DOCUMENTS_READ)
    return [
        Link(id=d["id"], name=d["name"] if allowed else "Restricted document") for d in documents
    ]


async def replace_documents(
    ctx: WorkspaceContext,
    owner: Literal["department", "agent"],
    owner_id: UUID,
    before: list[UUID],
    after: list[UUID],
) -> None:
    added, removed = set(after) - set(before), set(before) - set(after)
    if added and not ctx.can(Permission.DOCUMENTS_READ):
        raise not_allowed("Your role can't see documents, so it can't link them.")
    if added:
        found = await fetch_one(
            ctx.conn,
            "select count(*) as n from app.documents where tenant_id = %s and id = any(%s)"
            " and origin = 'library'",
            (ctx.tenant_id, list(added)),
        )
        if found is None or found["n"] != len(added):
            raise AppError(422, "invalid_reference", "Choose files from this company's library.")
    table, column = _LINKS[owner]
    for document_id in added:
        await ctx.conn.execute(
            f"insert into app.{table} (tenant_id, {column}, document_id) values (%s, %s, %s)",  # noqa: S608 - names come from _LINKS
            (ctx.tenant_id, owner_id, document_id),
        )
    if removed:
        await ctx.conn.execute(
            f"delete from app.{table} where tenant_id = %s and {column} = %s"  # noqa: S608
            " and document_id = any(%s)",
            (ctx.tenant_id, owner_id, list(removed)),
        )
