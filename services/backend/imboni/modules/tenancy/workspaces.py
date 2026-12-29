from uuid import UUID

from psycopg.errors import CheckViolation

from imboni.core.context import WorkspaceContext
from imboni.core.db import Connection, fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import ROLE_PERMISSIONS
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.tenancy.schemas import CreateWorkspace, WorkspaceDetail, WorkspaceSettings


async def create(conn: Connection, body: CreateWorkspace) -> UUID:
    try:
        row = await fetch_one(
            conn,
            "select app.create_workspace(%s, %s, %s, %s) as id",
            (body.name, body.country, body.currency, body.timezone),
        )
    except CheckViolation as exc:
        raise AppError(422, "invalid_request", "Check the workspace details.") from exc
    assert row is not None  # noqa: S101 - a scalar select always returns a row
    return UUID(str(row["id"]))


async def detail(ctx: WorkspaceContext) -> WorkspaceDetail:
    row = await fetch_one(
        ctx.conn, "select *, now() as as_of from app.tenants where id = %s", (ctx.tenant_id,)
    )
    return WorkspaceDetail.model_validate(
        {
            **(row or {}),
            "my_role": ctx.role,
            "my_permissions": sorted(ROLE_PERMISSIONS[ctx.role]),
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
        await ctx.conn.execute(
            "update app.tenants set name = %(name)s, country = %(country)s,"
            " currency = %(currency)s, timezone = %(timezone)s,"
            " working_days = %(working_days)s::smallint[],"
            " work_start = %(work_start)s, work_end = %(work_end)s where id = %(id)s",
            {**body.model_dump(), "id": ctx.tenant_id},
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
