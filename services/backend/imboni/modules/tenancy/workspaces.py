from uuid import UUID

from psycopg.errors import CheckViolation

from imboni.core.context import WorkspaceContext, load_context, lock_workspace, not_allowed
from imboni.core.db import Connection, fetch_one, set_tenant
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.records import service as records
from imboni.modules.requirements import service as requirements
from imboni.modules.tenancy.schemas import (
    CreateWorkspace,
    SignInRules,
    WorkspaceDetail,
    WorkspaceSettings,
)
from imboni.modules.workforce import departments


async def create(conn: Connection, user_id: UUID, body: CreateWorkspace) -> UUID:
    try:
        row = await fetch_one(
            conn,
            "select app.create_workspace(%s, %s, %s, %s) as id",
            (body.name, body.country, body.currency, body.timezone),
        )
    except CheckViolation as exc:
        raise AppError(422, "invalid_request", "Check the workspace details.") from exc
    assert row is not None  # noqa: S101 - a scalar select always returns a row
    workspace_id = UUID(str(row["id"]))
    # The person just became this company's owner.
    await set_tenant(conn, workspace_id)
    ctx = await load_context(conn, workspace_id, user_id)
    await departments.add_defaults(ctx)
    await records.add_defaults(ctx)
    await requirements.add_defaults(ctx)
    return workspace_id


async def detail(ctx: WorkspaceContext) -> WorkspaceDetail:
    row = await fetch_one(
        ctx.conn,
        "select s.*, t.*, r.name as my_role, now() as as_of,"
        " t.suspended_for is not null as suspended_for_billing from app.tenants t"
        " join app.company_settings s on s.tenant_id = t.id"
        " join app.roles r on r.id = %s where t.id = %s",
        (ctx.role_id, ctx.tenant_id),
    )
    return WorkspaceDetail.model_validate(
        {
            **(row or {}),
            "my_member_id": ctx.member_id,
            "my_department_id": ctx.department_id,
            "my_role_is_department_scoped": ctx.department_scoped,
            "my_permissions": sorted(ctx.permissions),
            "subscription": await entitlements.get_subscription(ctx),
        }
    )


async def update(ctx: WorkspaceContext, body: WorkspaceSettings) -> WorkspaceDetail:
    before = WorkspaceSettings.model_validate((await detail(ctx)).model_dump()).model_dump(
        mode="json"
    )
    after = body.model_dump(mode="json")
    changes = {k: {"from": before[k], "to": v} for k, v in after.items() if before[k] != v}
    if changes:
        params = {**body.model_dump(), "id": ctx.tenant_id}
        await ctx.conn.execute(
            "update app.tenants set name = %(name)s, legal_name = %(legal_name)s,"
            " registration_number = %(registration_number)s, industry = %(industry)s,"
            " website = %(website)s, about = %(about)s, country = %(country)s where id = %(id)s",
            params,
        )
        await ctx.conn.execute(
            "update app.company_settings set currency = %(currency)s, timezone = %(timezone)s,"
            " working_days = %(working_days)s::smallint[], work_start = %(work_start)s,"
            " work_end = %(work_end)s, escalate_after_days = %(escalate_after_days)s"
            " where tenant_id = %(id)s",
            params,
        )
        await audit.record(
            ctx,
            "workspace.updated",
            target_type="workspace",
            target_id=ctx.tenant_id,
            target_label=body.name,
            details=changes,
        )
    return await detail(ctx)


async def set_sign_in_rules(
    ctx: WorkspaceContext, body: SignInRules, *, two_step: bool
) -> WorkspaceDetail:
    ctx = await lock_workspace(ctx)
    if not ctx.is_owner:
        raise not_allowed("Only an owner can change how people sign in.")
    if body.require_two_step and not two_step:
        # Or the owner could shut everyone out, themselves first.
        raise AppError(409, "two_step_first", "Turn on two-step sign-in for yourself first.")
    before = await detail(ctx)
    if before.require_two_step != body.require_two_step:
        await ctx.conn.execute(
            "update app.tenants set require_two_step = %s where id = %s",
            (body.require_two_step, ctx.tenant_id),
        )
        await audit.record(
            ctx,
            "workspace.updated",
            target_type="workspace",
            target_id=ctx.tenant_id,
            target_label=before.name,
            details={
                "require_two_step": {"from": before.require_two_step, "to": body.require_two_step}
            },
        )
    return await detail(ctx)


async def deactivate(ctx: WorkspaceContext, confirm_name: str) -> None:
    """Close the company. It becomes read-only and only the platform can reopen it."""
    ctx = await lock_workspace(ctx, Permission.WORKSPACE_DEACTIVATE)
    current = await detail(ctx)
    if confirm_name.strip() != current.name:
        raise AppError(422, "name_mismatch", "Type the company name exactly to confirm.")
    await audit.record(
        ctx,
        "workspace.deactivated",
        target_type="workspace",
        target_id=ctx.tenant_id,
        target_label=current.name,
    )
    await ctx.conn.execute(
        "update app.tenants set status = 'cancelled' where id = %s", (ctx.tenant_id,)
    )
