"""Who hears about what, and how: the company's rules, each person's own choices, and email.

The database applies the rules when a notification is written. Here people change them, and the
engine sends the emails that came of it."""

from datetime import datetime, time
from typing import Any, Literal, cast, get_args
from uuid import UUID

from pydantic import BaseModel

from imboni.core.context import Scope, WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import Pool, fetch_all, fetch_one, set_tenant, user_transaction
from imboni.core.errors import AppError
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.execution.session import SystemScope, SystemSession
from imboni.modules.integrations import service as integrations
from imboni.modules.integrations.connectors import CONNECTORS, Email
from imboni.modules.integrations.service import Services

Category = Literal[
    "messages",
    "decisions",
    "tasks",
    "documents",
    "reports",
    "failures",
    "escalations",
    "account",
]
ByEmail = Literal["off", "now", "daily"]
EmailStatus = Literal["waiting", "sending", "sent", "failed", "skipped", "unknown"]
# Minutes before each new try.
_WAITS = (1, 5, 30, 120)


class NewsChoice(BaseModel):
    category: Category
    in_app: bool
    email: ByEmail
    # The company decided this one.
    locked: bool


class Preferences(BaseModel):
    # Without this nothing is emailed, whatever people chose.
    email_works: bool
    daily_at: time
    choices: list[NewsChoice]


class SaveChoice(BaseModel):
    category: Category
    in_app: bool
    email: ByEmail


class SavePreferences(BaseModel):
    choices: list[SaveChoice]


class NewsPolicy(BaseModel):
    category: Category
    email: ByEmail
    # Everyone gets it like this, in the app and by email.
    required: bool


class EmailConnection(BaseModel):
    id: UUID
    name: str
    account: str
    # Only one that sent a real test email can be used.
    works: bool


class NotificationSettings(BaseModel):
    email_enabled: bool
    connection_id: UUID | None
    daily_at: time
    policies: list[NewsPolicy]
    connections: list[EmailConnection]
    # Emails go to a stand-in for testing and reach nobody.
    simulated: bool


class SaveNotificationSettings(BaseModel):
    email_enabled: bool
    connection_id: UUID | None
    daily_at: time
    policies: list[NewsPolicy]


class SentEmail(BaseModel):
    """Without what it says: that is between Imboni and the person."""

    id: UUID
    person: str
    # None: a daily summary.
    category: Category | None
    status: EmailStatus
    attempts: int
    error: str
    simulated: bool
    sent_at: datetime | None
    created_at: datetime


# Each person's own ---------------------------------------------------------------------------


async def preferences(ctx: WorkspaceContext) -> Preferences:
    settings = await _settings(ctx)
    rows = await fetch_all(
        ctx.conn,
        "select c.category, coalesce(o.required, false) as locked,"
        " coalesce(o.required, false) or coalesce(p.in_app, true) as in_app,"
        " case when o.required then o.email else coalesce(p.email, o.email, 'off') end as email"
        " from unnest(%s::text[]) with ordinality c (category, n)"
        " left join app.notification_policies o on o.tenant_id = %s and o.category = c.category"
        " left join app.notification_preferences p on p.tenant_id = %s and p.user_id = %s"
        "   and p.category = c.category order by c.n",
        (list(get_args(Category)), ctx.tenant_id, ctx.tenant_id, ctx.user_id),
    )
    return Preferences.model_validate(
        {
            "email_works": settings["email_enabled"],
            "daily_at": settings["daily_at"],
            "choices": rows,
        }
    )


async def save_preferences(ctx: WorkspaceContext, body: SavePreferences) -> Preferences:
    before = {c.category: c for c in (await preferences(ctx)).choices}
    for choice in body.choices:
        if before[choice.category].locked:
            continue  # the company's rule stands, whatever a person sends
        await ctx.conn.execute(
            "insert into app.notification_preferences (tenant_id, user_id, category, in_app, email)"
            " values (%s, %s, %s, %s, %s) on conflict (tenant_id, user_id, category)"
            " do update set in_app = excluded.in_app, email = excluded.email",
            (ctx.tenant_id, ctx.user_id, choice.category, choice.in_app, choice.email),
        )
    return await preferences(ctx)


# The company's -----------------------------------------------------------------------------------


async def _settings(scope: Scope) -> dict[str, Any]:
    row = await fetch_one(
        scope.conn,
        "select * from app.notification_settings where tenant_id = %s",
        (scope.tenant_id,),
    )
    assert row is not None  # noqa: S101 - a trigger adds it with the company
    return dict(row)


_CONNECTIONS = (
    "select id, name, account, connector, connected_by, audience,"
    " enabled and status = 'operational' as works from app.integration_connections"
    " where tenant_id = %(tenant)s and connector = any(%(senders)s) and status <> 'disconnected'"
)


def _senders() -> list[str]:
    return [c.code for c in CONNECTORS.values() if c.send]


async def get_settings(ctx: WorkspaceContext, services: Services) -> NotificationSettings:
    settings = await _settings(ctx)
    rules = await fetch_all(
        ctx.conn,
        "select c.category, coalesce(o.email, 'off') as email,"
        " coalesce(o.required, false) as required"
        " from unnest(%s::text[]) with ordinality c (category, n) left join"
        " app.notification_policies o on o.tenant_id = %s and o.category = c.category"
        " order by c.n",
        (list(get_args(Category)), ctx.tenant_id),
    )
    connections = await fetch_all(
        ctx.conn,
        _CONNECTIONS + " and (audience = 'company' or connected_by = %(user)s or id = %(chosen)s)"
        " order by lower(name)",
        {
            "tenant": ctx.tenant_id,
            "senders": _senders(),
            "user": ctx.user_id,
            "chosen": settings["connection_id"],
        },
    )
    return NotificationSettings.model_validate(
        {
            **settings,
            "policies": rules,
            "connections": connections,
            "simulated": services.outside.simulated,
        }
    )


async def save_settings(
    ctx: WorkspaceContext, services: Services, body: SaveNotificationSettings
) -> NotificationSettings:
    ctx = await lock_workspace(ctx, Permission.WORKSPACE_UPDATE)
    before = await get_settings(ctx, services)
    if body.email_enabled and body.connection_id is None:
        raise AppError(422, "connection_missing", "Choose the connection that sends the emails.")
    changed = (body.email_enabled, body.connection_id) != (
        before.email_enabled,
        before.connection_id,
    )
    if body.connection_id and changed:
        found = await fetch_one(
            ctx.conn,
            _CONNECTIONS + " and id = %(id)s",
            {"tenant": ctx.tenant_id, "senders": _senders(), "id": body.connection_id},
        )
        if found is None:
            raise AppError(422, "invalid_reference", "Choose a connection that can send email.")
        if found["audience"] != "company" and found["connected_by"] != ctx.user_id:
            raise not_allowed("Only the person whose account it is can choose it.")
        if body.email_enabled and not found["works"]:
            raise AppError(409, "not_tested", "Send a test email through this connection first.")
    await ctx.conn.execute(
        "update app.notification_settings set email_enabled = %s, connection_id = %s,"
        " daily_at = %s where tenant_id = %s",
        (body.email_enabled, body.connection_id, body.daily_at, ctx.tenant_id),
    )
    for rule in body.policies:
        await ctx.conn.execute(
            "insert into app.notification_policies (tenant_id, category, email, required)"
            " values (%s, %s, %s, %s) on conflict (tenant_id, category)"
            " do update set email = excluded.email, required = excluded.required",
            (ctx.tenant_id, rule.category, rule.email, rule.required),
        )
    after = await get_settings(ctx, services)
    changes = audit.changes(
        before, after, ("email_enabled", "connection_id", "daily_at", "policies")
    )
    if changes:
        changes.pop("policies", None)
        was = {rule.category: rule for rule in before.policies}
        rules = [
            f"{rule.category}: email {rule.email}{', for everyone' if rule.required else ''}"
            for rule in after.policies
            if rule != was[rule.category]
        ]
        if rules:
            changes["rules"] = rules
        await audit.record(
            ctx,
            "notifications.updated",
            target_type="workspace",
            target_id=ctx.tenant_id,
            target_label="Notifications",
            details=changes,
        )
    return after


async def emails(
    ctx: WorkspaceContext, paging: PageParams, *, status: EmailStatus | None
) -> Page[SentEmail]:
    return await paginate(
        ctx.conn,
        SentEmail,
        "select e.*, coalesce(nullif(u.full_name, ''), u.email) as person,"
        " app.notification_category(e.tenant_id, e.notification_id) as category"
        " from app.notification_emails e join app.users u on u.id = e.user_id"
        " where e.tenant_id = %(tenant)s and (%(status)s::text is null or e.status = %(status)s)",
        {"tenant": ctx.tenant_id, "status": status},
        order="created_at desc, id",
        paging=paging,
    )


# Sending ------------------------------------------------------------------------------------------


class EmailClaim(BaseModel):
    """What app.engine_claim_email() hands out."""

    email_id: UUID
    tenant_id: UUID
    user_id: UUID
    interrupted: bool


async def send(pool: Pool, claim: EmailClaim, services: Services, web_origin: str) -> None:
    async with user_transaction(pool, claim.user_id) as conn:
        # The company comes from the database's own claim function, never from outside.
        await set_tenant(conn, claim.tenant_id)
        scope = SystemScope(conn, claim.tenant_id)
        ready = await _prepare(scope, claim, web_origin)
    if ready is None:
        return
    connection_id, email, attempt = ready
    result = await integrations.send_email(
        SystemSession(pool, claim.tenant_id), services, connection_id, email
    )
    async with user_transaction(pool, claim.user_id) as conn:
        await set_tenant(conn, claim.tenant_id)
        scope = SystemScope(conn, claim.tenant_id)
        if result.outcome == "again" and attempt <= len(_WAITS):
            await _mark(scope, claim, "waiting", result.message, wait=_WAITS[attempt - 1])
            return
        status = "failed" if result.outcome == "again" else result.outcome
        await _mark(scope, claim, status, result.message, simulated=services.outside.simulated)


async def _mark(
    scope: Scope,
    claim: EmailClaim,
    status: EmailStatus,
    error: str = "",
    *,
    wait: int | None = None,
    simulated: bool = False,
) -> None:
    await scope.conn.execute(
        "update app.notification_emails set status = %(status)s, error = %(error)s,"
        " check_at = now() + make_interval(mins => %(wait)s::int), simulated = %(simulated)s,"
        " sent_at = case when %(status)s = 'sent' then now() end"
        " where id = %(id)s and tenant_id = %(tenant)s and status = 'sending'",
        {
            "status": status,
            "error": error[:500],
            "wait": wait,
            "simulated": simulated,
            "id": claim.email_id,
            "tenant": scope.tenant_id,
        },
    )


async def _prepare(
    scope: Scope, claim: EmailClaim, web_origin: str
) -> tuple[UUID, Email, int] | None:
    """Everything is looked up now: rights, addresses and news can have changed since."""
    row = await fetch_one(
        scope.conn,
        "select e.*, u.email as address, t.name as company, s.email_enabled, c.connector,"
        " c.id as connection_id, c.enabled and c.status = 'operational' as works,"
        " u.status = 'active' and exists (select from app.memberships m"
        "   where m.tenant_id = e.tenant_id and m.user_id = e.user_id and m.status = 'active')"
        "   as belongs"
        " from app.notification_emails e join app.users u on u.id = e.user_id"
        " join app.tenants t on t.id = e.tenant_id"
        " join app.notification_settings s on s.tenant_id = e.tenant_id"
        " left join app.integration_connections c on c.id = s.connection_id"
        " where e.id = %s and e.tenant_id = %s and e.status = 'sending' for update of e",
        (claim.email_id, scope.tenant_id),
    )
    if row is None:
        return None
    connector = CONNECTORS.get(row["connector"] or "")
    if claim.interrupted and not (connector and connector.sends_once):
        await _mark(
            scope, claim, "unknown", "Imboni stopped while sending. It may have arrived or not."
        )
        return None
    if not row["belongs"]:
        await _mark(scope, claim, "skipped", "The person is no longer an active member.")
        return None
    if not row["email_enabled"]:
        await _mark(scope, claim, "skipped", "The company switched emails off.")
        return None
    if connector is None or not connector.send or not row["works"]:
        await _mark(scope, claim, "failed", "The connection that sends emails doesn't work.")
        return None
    titles = await _titles(scope, dict(row))
    if not titles:
        await _mark(scope, claim, "skipped", "It was read in Imboni first.")
        return None
    link = f"{web_origin.rstrip('/')}/w/{scope.tenant_id}/notifications"
    if row["summary_of"]:
        subject = f"Your summary from {row['company']}: {len(titles)} new"
        lines = "\n".join(f"- {t}" for t in titles)
    else:
        subject, lines = titles[0], titles[0]
    text = (
        f"{lines}\n\nOpen it in Imboni: {link}\n\n"
        f"{row['company']} uses Imboni AI Workforce. You can choose there what you get by email."
    )
    # Nothing in it may start a new line of an email's head.
    subject = " ".join(subject.split())[:200]
    email = Email(row["address"], subject, text, f"imboni-{claim.email_id}")
    return cast(UUID, row["connection_id"]), email, row["attempts"]


async def _titles(scope: Scope, row: dict[str, Any]) -> list[str]:
    """A summary is put together at its first try and stays the same after that."""
    if row["summary_of"]:
        await scope.conn.execute(
            "update app.notifications set email_id = %(email)s where tenant_id = %(tenant)s"
            " and user_id = %(user)s and email = 'daily' and email_id is null"
            " and (read_at is null or not in_app) and not exists (select from app.notifications n"
            "   where n.tenant_id = %(tenant)s and n.email_id = %(email)s)",
            {"email": row["id"], "tenant": scope.tenant_id, "user": row["user_id"]},
        )
    rows = await fetch_all(
        scope.conn,
        "select title from app.notifications where tenant_id = %s and user_id = %s"
        " and (email_id = %s or (id = %s and (read_at is null or not in_app)))"
        " order by created_at limit 100",
        (scope.tenant_id, row["user_id"], row["id"], row["notification_id"]),
    )
    return [r["title"] for r in rows]
