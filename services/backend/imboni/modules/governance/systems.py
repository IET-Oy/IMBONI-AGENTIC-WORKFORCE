"""The systems that the company has explicitly authorised for security work.

Without a valid entry here the backend refuses to look at a system or to ask anyone to change it,
whatever an AI employee or a document says."""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, model_validator

from imboni.adapters.webhooks import BadAddress, host_of
from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit

SystemKind = Literal["website", "application", "server", "network", "cloud", "devices", "other"]
# Someone has to think about it again at least once a year.
LONGEST = timedelta(days=366)


class AuthoriseSystem(BaseModel):
    name: Annotated[str, text(120, 2)]
    kind: SystemKind
    address: Annotated[str, text(500)] = ""
    scope: Annotated[str, text(1000, 3)]
    valid_until: date
    # The person says that the company owns it, or that its owner agreed.
    confirmed: Literal[True]

    @model_validator(mode="after")
    def _address(self) -> Self:
        if self.kind == "website":
            try:
                host_of(self.address)
            except BadAddress as exc:
                raise ValueError(str(exc)) from exc
        return self


class AuthorisedSystem(BaseModel):
    id: UUID
    name: str
    kind: SystemKind
    address: str
    scope: str
    valid_until: date
    status: Literal["valid", "expired", "withdrawn"]
    authorised_by_name: str
    created_at: datetime


_SELECT = """
    select y.id, y.name, y.kind, y.address, y.scope, y.valid_until, y.created_at,
      case when y.revoked_at is not null then 'withdrawn'
        when y.valid_until < (now() at time zone s.timezone)::date then 'expired'
        else 'valid' end as status,
      coalesce(nullif(u.full_name, ''), u.email, 'Former member') as authorised_by_name
    from app.authorised_systems y join app.company_settings s on s.tenant_id = y.tenant_id
      left join app.users u on u.id = y.authorised_by
    where y.tenant_id = %(tenant)s
"""


async def list_all(ctx: WorkspaceContext) -> list[AuthorisedSystem]:
    rows = await fetch_all(
        ctx.conn,
        f"select * from ({_SELECT}) x order by status = 'valid' desc, created_at desc limit 200",  # noqa: S608
        {"tenant": ctx.tenant_id},
    )
    return [AuthorisedSystem.model_validate(row) for row in rows]


async def usable(ctx: WorkspaceContext) -> list[AuthorisedSystem]:
    return [system for system in await list_all(ctx) if system.status == "valid"]


async def require_usable(ctx: WorkspaceContext, system_id: UUID) -> AuthorisedSystem:
    row = await fetch_one(
        ctx.conn, _SELECT + " and y.id = %(id)s", {"tenant": ctx.tenant_id, "id": system_id}
    )
    if row is None or row["status"] != "valid":
        raise AppError(
            403, "system_not_authorised", "The company has not authorised security work on this."
        )
    return AuthorisedSystem.model_validate(row)


async def authorise(ctx: WorkspaceContext, body: AuthoriseSystem) -> list[AuthorisedSystem]:
    ctx = await lock_workspace(ctx, Permission.GOVERNANCE_MANAGE)
    today = await fetch_one(
        ctx.conn,
        "select (now() at time zone timezone)::date as day from app.company_settings"
        " where tenant_id = %s",
        (ctx.tenant_id,),
    )
    assert today is not None  # noqa: S101 - every company has settings
    if not today["day"] <= body.valid_until <= today["day"] + LONGEST:
        raise AppError(422, "invalid_date", "Choose a date within the next year.")
    row = await fetch_one(
        ctx.conn,
        "insert into app.authorised_systems (tenant_id, name, kind, address, scope, valid_until,"
        " authorised_by) values (%s, %s, %s, %s, %s, %s, %s) returning id",
        (
            ctx.tenant_id,
            body.name,
            body.kind,
            body.address,
            body.scope,
            body.valid_until,
            ctx.user_id,
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await _note(
        ctx, "system.authorised", row["id"], body.name, {"valid_until": str(body.valid_until)}
    )
    return await list_all(ctx)


async def withdraw(ctx: WorkspaceContext, system_id: UUID) -> list[AuthorisedSystem]:
    ctx = await lock_workspace(ctx, Permission.GOVERNANCE_MANAGE)
    row = await fetch_one(
        ctx.conn,
        "update app.authorised_systems set revoked_at = now(), revoked_by = %s"
        " where id = %s and tenant_id = %s and revoked_at is null returning name",
        (ctx.user_id, system_id, ctx.tenant_id),
    )
    if row is None:
        raise AppError(404, "system_not_found", "This authorisation was not found.")
    await _note(ctx, "system.withdrawn", system_id, row["name"], {})
    return await list_all(ctx)


async def _note(
    ctx: WorkspaceContext, action: str, target: UUID, label: str, details: dict[str, str]
) -> None:
    await audit.record(
        ctx, action, target_type="system", target_id=target, target_label=label, details=details
    )
