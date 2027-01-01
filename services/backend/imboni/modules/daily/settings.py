"""When the departments report, and to whom. Never at the weekend: Saturday is free, and Sunday
belongs to the weekly report. The database refuses those days too."""

from datetime import date, datetime, time
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field

from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit


def _in_order(days: list[int]) -> list[int]:
    return sorted(set(days))


# Monday is 1.
Weekdays = Annotated[
    list[Annotated[int, Field(ge=1, le=5)]],
    Field(min_length=1, max_length=5),
    AfterValidator(_in_order),
]


class SaveDailySettings(BaseModel):
    enabled: bool
    report_time: time
    days: Weekdays
    grace_minutes: Annotated[int, Field(ge=15, le=360)]
    # None: the company's first owner.
    recipient_member_id: UUID | None


class DailySettings(SaveDailySettings):
    timezone: str
    recipient_name: str
    next_date: date | None
    next_at: datetime | None
    # The working day whose reports this person can ask for right now. None: nothing to ask for.
    ask_for: date | None


async def get(ctx: WorkspaceContext) -> DailySettings:
    row = await fetch_one(
        ctx.conn,
        """
        select s.*, c.timezone, coalesce(nullif(u.full_name, ''), u.email, '') as recipient_name,
          n.day as next_date, n.at as next_at,
          case when (%(owner)s or u.id = %(user)s) and not exists (select from app.report_rounds r
            where r.tenant_id = s.tenant_id and r.report_date = w.day) then w.day end as ask_for
        from app.daily_report_settings s
          join app.company_settings c on c.tenant_id = s.tenant_id
          left join app.users u on u.id = app.report_recipient(s.tenant_id)
          -- At the weekend that is Friday.
          cross join lateral (select t.day - greatest(0, extract(isodow from t.day)::int - 5) as day
            from (select (now() at time zone c.timezone)::date as day) t) w
          left join lateral (
            select d::date as day, (d::date + s.report_time) at time zone c.timezone as at
            from generate_series((now() at time zone c.timezone)::date,
              (now() at time zone c.timezone)::date + 60, interval '1 day') d
            where s.enabled and extract(isodow from d)::smallint = any (s.days)
              and not exists (select from app.company_holidays h
                where h.tenant_id = s.tenant_id and h.day = d::date)
              and (d::date + s.report_time) at time zone c.timezone > now()
              and not exists (select from app.report_rounds r where r.tenant_id = s.tenant_id
                and r.report_date = d::date)
            order by d limit 1) n on true
        where s.tenant_id = %(tenant)s
        """,
        {"tenant": ctx.tenant_id, "owner": ctx.is_owner, "user": ctx.user_id},
    )
    return DailySettings.model_validate(row)


async def save(ctx: WorkspaceContext, body: SaveDailySettings) -> DailySettings:
    ctx = await lock_workspace(ctx, Permission.AI_MANAGE)
    before = await get(ctx)
    if body.recipient_member_id and body.recipient_member_id != before.recipient_member_id:
        await _check_recipient(ctx, body.recipient_member_id)
    await ctx.conn.execute(
        "update app.daily_report_settings set enabled = %(enabled)s, days = %(days)s::smallint[],"
        " report_time = %(report_time)s, grace_minutes = %(grace_minutes)s,"
        " recipient_member_id = %(recipient_member_id)s,"
        # Another time or days must not ask for a day that has already passed.
        " counts_from = case when (enabled, report_time, days) is distinct from"
        " (%(enabled)s, %(report_time)s, %(days)s::smallint[]) then now() else counts_from end"
        " where tenant_id = %(tenant)s",
        {**body.model_dump(), "tenant": ctx.tenant_id},
    )
    after = await get(ctx)
    if changes := audit.changes(before, after, tuple(SaveDailySettings.model_fields)):
        await audit.record(
            ctx,
            "daily_settings.updated",
            target_type="daily_settings",
            target_id=ctx.tenant_id,
            target_label="Daily reports",
            details=changes,
        )
    return after


async def _check_recipient(ctx: WorkspaceContext, member_id: UUID) -> None:
    """The managers work with this person's rights, so they need enough of them."""
    row = await fetch_one(
        ctx.conn,
        "select r.key = 'owner' or (not r.department_scoped and (select count(*) = %(n)s"
        " from app.role_permissions p where p.role_id = r.id and p.permission_code = any(%(all)s)))"
        " as able from app.memberships m join app.roles r on r.id = m.role_id"
        " where m.tenant_id = %(tenant)s and m.id = %(member)s and m.status = 'active'",
        {"tenant": ctx.tenant_id, "member": member_id, "all": list(NEEDED), "n": len(NEEDED)},
    )
    if row is None:
        raise AppError(422, "invalid_reference", "Choose an active member of this company.")
    if not row["able"]:
        raise AppError(
            422,
            "recipient_rights",
            "This person's role can't read reports, tasks and AI work of the whole company.",
        )


NEEDED = (
    Permission.EXECUTIONS_START,
    Permission.EXECUTIONS_READ,
    Permission.REPORTS_READ,
    Permission.TASKS_READ,
)
