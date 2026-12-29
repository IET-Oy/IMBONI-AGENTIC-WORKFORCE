import hashlib
import secrets
from datetime import timedelta
from uuid import UUID

from psycopg.errors import UniqueViolation

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import Connection, fetch_one
from imboni.core.errors import DATABASE_ERRORS, AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.roles import service as roles
from imboni.modules.tenancy.schemas import (
    CreatedInvitation,
    CreateInvitation,
    Invitation,
    InvitationPreview,
    InvitationStatus,
)
from imboni.modules.workforce import departments

LIFETIME = timedelta(days=7)

# An overdue invitation reads as expired at once, without waiting for a job to update it.
_SELECT = """
    select i.id, i.email, r.name as role_name, d.name as department_name,
      i.expires_at, i.created_at,
      case when i.status = 'pending' and i.expires_at <= now() then 'expired' else i.status end
        as status,
      coalesce(nullif(u.full_name, ''), u.email) as invited_by_name
    from app.invitations i join app.roles r on r.id = i.role_id
      left join app.departments d on d.id = i.department_id
      left join app.users u on u.id = i.invited_by
    where i.tenant_id = %(tenant)s
"""


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


async def _get(ctx: WorkspaceContext, invitation_id: UUID) -> Invitation:
    row = await fetch_one(
        ctx.conn, _SELECT + " and i.id = %(id)s", {"tenant": ctx.tenant_id, "id": invitation_id}
    )
    if row is None:
        raise AppError(404, "invitation_not_found", "Invitation not found.")
    return Invitation.model_validate(row)


async def create(
    ctx: WorkspaceContext, body: CreateInvitation, web_origin: str
) -> CreatedInvitation:
    email = body.email.strip().lower()
    ctx = await lock_workspace(ctx, Permission.MEMBERS_MANAGE)
    role = await roles.require_assignable(ctx, body.role_id)
    await departments.require_open(ctx, body.department_id)
    if role.is_owner:
        raise AppError(
            422, "invalid_request", "Invite them with another role first, then make them an owner."
        )
    if await fetch_one(
        ctx.conn,
        "select 1 from app.memberships m join app.users u on u.id = m.user_id"
        " where m.tenant_id = %s and u.email = %s",
        (ctx.tenant_id, email),
    ):
        raise AppError(409, "already_member", "This person already belongs to the workspace.")
    await ctx.conn.execute(
        "update app.invitations set status = 'expired', resolved_at = now()"
        " where tenant_id = %s and email = %s and status = 'pending' and expires_at <= now()",
        (ctx.tenant_id, email),
    )
    await entitlements.require_free_seat(ctx)
    token = secrets.token_urlsafe(32)
    try:
        row = await fetch_one(
            ctx.conn,
            "insert into app.invitations"
            " (tenant_id, email, role_id, department_id, token_hash, invited_by, expires_at)"
            " values (%s, %s, %s, %s, %s, %s, now() + %s) returning id",
            (
                ctx.tenant_id,
                email,
                role.id,
                body.department_id,
                _hash(token),
                ctx.user_id,
                LIFETIME,
            ),
        )
    except UniqueViolation as exc:
        raise AppError(
            409, "already_invited", "This person already has a pending invitation."
        ) from exc
    invitation = await _get(ctx, row["id"] if row else UUID(int=0))
    await audit.record(
        ctx,
        "invitation.created",
        target_type="invitation",
        target_id=invitation.id,
        target_label=email,
        details={"role": role.name},
    )
    return CreatedInvitation(
        **invitation.model_dump(),
        accept_url=f"{web_origin.rstrip('/')}/invite?token={token}",
        email_delivery="awaiting_credentials",
    )


async def search(
    ctx: WorkspaceContext, paging: PageParams, *, status: InvitationStatus | None
) -> Page[Invitation]:
    filtered = f"select * from ({_SELECT}) i where %(status)s::text is null or status = %(status)s"  # noqa: S608
    return await paginate(
        ctx.conn,
        Invitation,
        filtered,
        {"tenant": ctx.tenant_id, "status": status},
        order="created_at desc, id",
        paging=paging,
    )


async def revoke(ctx: WorkspaceContext, invitation_id: UUID) -> None:
    ctx = await lock_workspace(ctx, Permission.MEMBERS_MANAGE)
    invitation = await _get(ctx, invitation_id)
    if invitation.status != "pending":
        raise AppError(409, "invitation_closed", f"This invitation is already {invitation.status}.")
    await ctx.conn.execute(
        "update app.invitations set status = 'revoked', resolved_at = now()"
        " where id = %s and tenant_id = %s",
        (invitation_id, ctx.tenant_id),
    )
    await audit.record(
        ctx,
        "invitation.revoked",
        target_type="invitation",
        target_id=invitation_id,
        target_label=invitation.email,
    )


async def preview(conn: Connection, token: str) -> InvitationPreview:
    row = await fetch_one(conn, "select * from app.preview_invitation(%s)", (_hash(token),))
    if row is None:
        raise DATABASE_ERRORS["IM003"]
    return InvitationPreview.model_validate(row)


async def accept(conn: Connection, token: str) -> UUID:
    row = await fetch_one(conn, "select app.accept_invitation(%s) as id", (_hash(token),))
    if row is None:
        raise DATABASE_ERRORS["IM003"]
    return UUID(str(row["id"]))
