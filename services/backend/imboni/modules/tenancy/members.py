from typing import Literal
from uuid import UUID

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams
from imboni.core.permissions import Permission, Role
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.tenancy.schemas import Member, MemberStatus, UpdateMember

MemberSort = Literal["name", "-name", "role", "-role", "joined", "-joined"]

_SELECT = """
    select m.id, m.user_id, u.email, u.full_name, m.role, m.status, m.created_at as joined_at
    from app.memberships m join app.users u on u.id = m.user_id
    where m.tenant_id = %(tenant)s
"""
_NAME = "lower(coalesce(nullif(u.full_name, ''), u.email))"
_RANK = "array_position(array['owner','admin','manager','member','viewer'], m.role)"
_ORDER: dict[MemberSort, str] = {
    "name": f"{_NAME}, m.id",
    "-name": f"{_NAME} desc, m.id",
    "role": f"{_RANK}, {_NAME}, m.id",
    "-role": f"{_RANK} desc, {_NAME}, m.id",
    "joined": "m.created_at, m.id",
    "-joined": "m.created_at desc, m.id",
}


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    query: str | None,
    role: Role | None,
    status: MemberStatus | None,
    sort: MemberSort,
) -> Page[Member]:
    filtered = (
        _SELECT
        + """
          and (%(query)s::text is null
               or strpos(lower(u.full_name || ' ' || u.email), lower(%(query)s)) > 0)
          and (%(role)s::text is null or m.role = %(role)s)
          and (%(status)s::text is null or m.status = %(status)s)
        """
    )
    params = {
        "tenant": ctx.tenant_id,
        "query": query,
        "role": role,
        "status": status,
        "limit": paging.page_size,
        "offset": paging.offset,
    }
    total = await fetch_one(ctx.conn, f"select count(*) as n from ({filtered}) f", params)  # noqa: S608
    rows = await fetch_all(
        ctx.conn, f"{filtered} order by {_ORDER[sort]} limit %(limit)s offset %(offset)s", params
    )
    return Page[Member](
        items=[Member.model_validate(row) for row in rows],
        total=total["n"] if total else 0,
        page=paging.page,
        page_size=paging.page_size,
    )


async def _get(ctx: WorkspaceContext, member_id: UUID) -> Member:
    row = await fetch_one(
        ctx.conn, _SELECT + " and m.id = %(id)s", {"tenant": ctx.tenant_id, "id": member_id}
    )
    if row is None:
        raise AppError(404, "member_not_found", "Member not found.")
    return Member.model_validate(row)


def _check_owner_change(
    ctx: WorkspaceContext, member: Member, new_role: Role | None = None
) -> None:
    if Role.OWNER in (member.role, new_role) and not ctx.can(Permission.OWNERS_MANAGE):
        raise AppError(403, "not_allowed", "Only an owner can change owners.")


async def update(ctx: WorkspaceContext, member_id: UUID, body: UpdateMember) -> Member:
    ctx = await lock_workspace(ctx, Permission.MEMBERS_MANAGE)
    before = await _get(ctx, member_id)
    _check_owner_change(ctx, before, body.role)
    role, status = body.role or before.role, body.status or before.status
    if status == "active" and before.status != "active":
        await entitlements.require_free_seat(ctx)
    await ctx.conn.execute(
        "update app.memberships set role = %s, status = %s where id = %s and tenant_id = %s",
        (role, status, member_id, ctx.tenant_id),
    )
    if role != before.role:
        await audit.record(
            ctx,
            "member.role_changed",
            target_type="member",
            target_id=member_id,
            target_label=before.email,
            details={"from": before.role, "to": role},
        )
    if status != before.status:
        await audit.record(
            ctx,
            "member.suspended" if status == "suspended" else "member.reactivated",
            target_type="member",
            target_id=member_id,
            target_label=before.email,
        )
    return before.model_copy(update={"role": role, "status": status})


async def remove(ctx: WorkspaceContext, member_id: UUID) -> None:
    """Remove a member, or leave the workspace when it is the caller's own membership."""
    ctx = await lock_workspace(ctx)
    member = await _get(ctx, member_id)
    leaving = member.user_id == ctx.user_id
    if not leaving:
        if not ctx.can(Permission.MEMBERS_MANAGE):
            raise AppError(403, "not_allowed", "Your role does not allow this.")
        _check_owner_change(ctx, member)
    await audit.record(
        ctx,
        "member.left" if leaving else "member.removed",
        target_type="member",
        target_id=member_id,
        target_label=member.email,
        details={"role": member.role},
    )
    await ctx.conn.execute(
        "delete from app.memberships where id = %s and tenant_id = %s", (member_id, ctx.tenant_id)
    )
