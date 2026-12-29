from typing import Literal
from uuid import UUID

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.roles import service as roles
from imboni.modules.tenancy.schemas import Member, MemberStatus, UpdateMember
from imboni.modules.workforce import departments

MemberSort = Literal["name", "-name", "role", "-role", "joined", "-joined"]

_SELECT = """
    select m.id, m.user_id, u.email, u.full_name, m.status, m.created_at as joined_at,
      m.role_id, r.name as role_name, m.department_id, d.name as department_name,
      json_build_object('id', r.id, 'name', r.name, 'is_owner', r.key is not distinct from 'owner')
        as role,
      %(manage)s and (%(owner)s or (r.key is distinct from 'owner' and not exists (
        select 1 from app.role_permissions p
        where p.role_id = r.id and p.permission_code <> all(%(mine)s::text[])))) as can_manage
    from app.memberships m join app.users u on u.id = m.user_id
      join app.roles r on r.id = m.role_id
      left join app.departments d on d.id = m.department_id
    where m.tenant_id = %(tenant)s
"""
_NAME = "lower(coalesce(nullif(full_name, ''), email))"
_ORDER: dict[MemberSort, str] = {
    "name": f"{_NAME}, id",
    "-name": f"{_NAME} desc, id",
    "role": f"lower(role_name), {_NAME}, id",
    "-role": f"lower(role_name) desc, {_NAME}, id",
    "joined": "joined_at, id",
    "-joined": "joined_at desc, id",
}


def _base(ctx: WorkspaceContext) -> dict[str, object]:
    return {
        "tenant": ctx.tenant_id,
        "manage": ctx.can(Permission.MEMBERS_MANAGE),
        "owner": ctx.is_owner,
        "mine": sorted(ctx.permissions),
    }


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    query: str | None,
    role_id: UUID | None,
    department_id: UUID | None,
    status: MemberStatus | None,
    sort: MemberSort,
) -> Page[Member]:
    return await paginate(
        ctx.conn,
        Member,
        _SELECT
        + """
          and (%(query)s::text is null
               or strpos(lower(u.full_name || ' ' || u.email), lower(%(query)s)) > 0)
          and (%(role)s::uuid is null or m.role_id = %(role)s)
          and (%(department)s::uuid is null or m.department_id = %(department)s)
          and (%(status)s::text is null or m.status = %(status)s)
        """,
        {
            **_base(ctx),
            "query": query,
            "role": role_id,
            "department": department_id,
            "status": status,
        },
        order=_ORDER[sort],
        paging=paging,
    )


async def _get(ctx: WorkspaceContext, member_id: UUID) -> Member:
    row = await fetch_one(ctx.conn, _SELECT + " and m.id = %(id)s", {**_base(ctx), "id": member_id})
    if row is None:
        raise AppError(404, "member_not_found", "Member not found.")
    return Member.model_validate(row)


async def update(ctx: WorkspaceContext, member_id: UUID, body: UpdateMember) -> Member:
    ctx = await lock_workspace(ctx, Permission.MEMBERS_MANAGE)
    before = await _get(ctx, member_id)
    await roles.require_assignable(ctx, before.role.id)
    role_id = before.role.id
    if body.role_id and body.role_id != role_id:
        role_id = (await roles.require_assignable(ctx, body.role_id)).id
    status = body.status or before.status
    department_id = (
        body.department_id if "department_id" in body.model_fields_set else before.department_id
    )
    if department_id != before.department_id:
        await departments.require_open(ctx, department_id)
    if status == "active" and before.status != "active":
        account = await fetch_one(
            ctx.conn, "select status from app.users where id = %s", (before.user_id,)
        )
        if account is None or account["status"] != "active":
            raise AppError(409, "account_inactive", "This person's account is closed or suspended.")
        await entitlements.require_free_seat(ctx)
    await ctx.conn.execute(
        "update app.memberships set role_id = %s, department_id = %s, status = %s"
        " where id = %s and tenant_id = %s",
        (role_id, department_id, status, member_id, ctx.tenant_id),
    )
    after = await _get(ctx, member_id)

    async def record(action: str, details: dict[str, str | None] | None = None) -> None:
        await audit.record(
            ctx,
            action,
            target_type="member",
            target_id=member_id,
            target_label=before.email,
            details=details,
        )

    if role_id != before.role.id:
        await record("member.role_changed", {"from": before.role.name, "to": after.role.name})
    if department_id != before.department_id:
        await record(
            "member.department_changed",
            {"from": before.department_name, "to": after.department_name},
        )
    if status != before.status:
        await record("member.suspended" if status == "suspended" else "member.reactivated")
    return after


async def remove(ctx: WorkspaceContext, member_id: UUID) -> None:
    """Remove a member, or leave the workspace when it is the caller's own membership."""
    ctx = await lock_workspace(ctx)
    leaving = member_id == ctx.member_id
    if not leaving:
        ctx.require(Permission.MEMBERS_MANAGE)
    member = await _get(ctx, member_id)
    if not leaving:
        await roles.require_assignable(ctx, member.role.id)
    await audit.record(
        ctx,
        "member.left" if leaving else "member.removed",
        target_type="member",
        target_id=member_id,
        target_label=member.email,
        details={"role": member.role.name},
    )
    await ctx.conn.execute(
        "delete from app.memberships where id = %s and tenant_id = %s", (member_id, ctx.tenant_id)
    )
