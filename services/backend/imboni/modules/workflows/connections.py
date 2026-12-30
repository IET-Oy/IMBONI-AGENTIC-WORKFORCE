"""Addresses outside Imboni that workflows may send to, such as a webhook of n8n.

The address and the signing key are encrypted. Only the host is ever shown again."""

import hashlib
import json
import secrets
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel

from imboni.adapters.webhooks import BadAddress, Target, host_of
from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.vault import Vault


class SaveConnection(BaseModel):
    name: Annotated[str, text(80, 2)]
    # Left out: keep the address it has.
    url: Annotated[str, text(2000)] | None = None
    enabled: bool = True
    # A person sees and approves the exact content each time.
    requires_approval: bool = True


class Connection(BaseModel):
    id: UUID
    name: str
    host: str
    enabled: bool
    requires_approval: bool
    last_used_at: datetime | None
    last_error: str | None
    created_at: datetime


class NewConnection(BaseModel):
    connection: Connection
    # Shown once. The receiver uses it to check that a message really comes from here.
    signing_key: str


async def list_all(ctx: WorkspaceContext) -> list[Connection]:
    rows = await fetch_all(
        ctx.conn,
        "select * from app.webhook_connections where tenant_id = %s order by lower(name)",
        (ctx.tenant_id,),
    )
    return [Connection.model_validate(row) for row in rows]


async def _row(ctx: WorkspaceContext, connection_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn,
        "select * from app.webhook_connections where id = %s and tenant_id = %s",
        (connection_id, ctx.tenant_id),
    )
    if row is None:
        raise AppError(404, "connection_not_found", "Connection not found.")
    return dict(row)


def _bound(connection_id: UUID) -> str:
    return f"webhook:{connection_id}"


def _host(url: str) -> str:
    try:
        return host_of(url)
    except BadAddress as exc:
        raise AppError(422, "invalid_address", str(exc)) from exc


async def _require_free_name(ctx: WorkspaceContext, name: str, but: UUID | None) -> None:
    if await fetch_one(
        ctx.conn,
        "select 1 from app.webhook_connections where tenant_id = %s and lower(name) = lower(%s)"
        " and id is distinct from %s",
        (ctx.tenant_id, name, but),
    ):
        raise AppError(409, "name_taken", "There is already a connection with this name.")


async def create(ctx: WorkspaceContext, ai: AI, body: SaveConnection) -> NewConnection:
    ctx = await lock_workspace(ctx, Permission.INTEGRATIONS_MANAGE)
    if not body.url:
        raise AppError(422, "invalid_address", "Enter the address.")
    host = _host(body.url)
    await _require_free_name(ctx, body.name, None)
    new = await fetch_one(ctx.conn, "select gen_random_uuid() as id")
    assert new is not None  # noqa: S101 - a scalar select always returns a row
    signing_key = f"whsec_{secrets.token_urlsafe(32)}"
    secret = json.dumps({"url": body.url, "signing_key": signing_key})
    await ctx.conn.execute(
        "insert into app.webhook_connections (id, tenant_id, name, host, secret_ciphertext,"
        " enabled, requires_approval, created_by) values (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            new["id"],
            ctx.tenant_id,
            body.name,
            host,
            ai.vault.encrypt(ctx.tenant_id, _bound(new["id"]), secret),
            body.enabled,
            body.requires_approval,
            ctx.user_id,
        ),
    )
    await _record(ctx, "connection.created", new["id"], body.name, {"host": host})
    return NewConnection(
        connection=Connection.model_validate(await _row(ctx, new["id"])), signing_key=signing_key
    )


async def update(
    ctx: WorkspaceContext, ai: AI, connection_id: UUID, body: SaveConnection
) -> Connection:
    ctx = await lock_workspace(ctx, Permission.INTEGRATIONS_MANAGE)
    before = await _row(ctx, connection_id)
    await _require_free_name(ctx, body.name, connection_id)
    host, sealed = before["host"], bytes(before["secret_ciphertext"])
    if body.url:
        host = _host(body.url)
        target = open_target(ctx.tenant_id, ai.vault, before)
        secret = json.dumps({"url": body.url, "signing_key": target.signing_key})
        sealed = ai.vault.encrypt(ctx.tenant_id, _bound(connection_id), secret)
    await ctx.conn.execute(
        "update app.webhook_connections set name = %s, host = %s, secret_ciphertext = %s,"
        " enabled = %s, requires_approval = %s, version = version + 1"
        " where id = %s and tenant_id = %s",
        (
            body.name,
            host,
            sealed,
            body.enabled,
            body.requires_approval,
            connection_id,
            ctx.tenant_id,
        ),
    )
    old = Connection.model_validate(before)
    new = Connection.model_validate(await _row(ctx, connection_id))
    changes = audit.changes(old, new, ("name", "host", "enabled", "requires_approval"))
    if body.url:
        changes["address"] = "changed"
    await _record(ctx, "connection.updated", connection_id, new.name, changes)
    return new


async def delete(ctx: WorkspaceContext, connection_id: UUID) -> None:
    """Workflows that use it stop at that step with a clear message."""
    ctx = await lock_workspace(ctx, Permission.INTEGRATIONS_MANAGE)
    before = await _row(ctx, connection_id)
    await ctx.conn.execute(
        "delete from app.webhook_connections where id = %s and tenant_id = %s",
        (connection_id, ctx.tenant_id),
    )
    await _record(ctx, "connection.deleted", connection_id, before["name"], {})


async def _record(
    ctx: WorkspaceContext, action: str, target: UUID, name: str, details: dict[str, Any]
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="connection",
        target_id=target,
        target_label=name,
        details=details,
    )


# For the engine -----------------------------------------------------------------------------


async def usable(ctx: WorkspaceContext, connection_id: UUID) -> dict[str, Any]:
    try:
        row = await _row(ctx, connection_id)
    except AppError as exc:
        raise AppError(409, "connection_gone", "The connection was deleted.") from exc
    if not row["enabled"]:
        raise AppError(409, "connection_off", f"The connection “{row['name']}” is turned off.")
    return row


def open_target(tenant_id: UUID, vault: Vault, row: dict[str, Any]) -> Target:
    try:
        secret = vault.decrypt(tenant_id, _bound(row["id"]), bytes(row["secret_ciphertext"]))
    except AppError as exc:
        raise AppError(
            409, "connection_unreadable", "The saved address can't be read. Enter it again."
        ) from exc
    return Target(**json.loads(secret))


def fingerprint(row: dict[str, Any], step_id: UUID, payload: dict[str, Any]) -> bytes:
    """An approval holds for this step, this content and this version of the connection."""
    action = [str(step_id), str(row["id"]), row["version"], payload]
    return hashlib.sha256(json.dumps(action, sort_keys=True).encode()).digest()
