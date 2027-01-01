"""The company's working calendar: its time zone, working days and days off. Everything that runs
on a schedule asks here when it is due."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

import holidays as public
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from imboni.core.context import Scope, WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit

NEVER = AppError(422, "never_due", "This schedule never happens on one of your working days.")
# A day off in a row longer than this is a closed company, not a holiday.
_LONGEST_BREAK = 60

Every = Literal["hour", "day", "week", "month", "quarter", "days"]
# What happens if the day is a day off: it runs all the same, is left out, or moves on.
DayOff = Literal["run", "skip", "next"]


@dataclass(frozen=True)
class Calendar:
    timezone: str
    working_days: Collection[int]
    holidays: Collection[date] = frozenset()

    def works(self, day: date) -> bool:
        return day.isoweekday() in self.working_days and day not in self.holidays

    def working(self, day: date) -> date:
        """This day, or the next working day after it."""
        for _ in range(_LONGEST_BREAK):
            if self.works(day):
                return day
            day += timedelta(days=1)
        raise NEVER


@dataclass(frozen=True)
class Timing:
    every: Every
    at: str
    weekdays: Collection[int] = ()
    day_of_month: int = 1
    every_days: int = 1
    starts_on: date | None = None
    day_off: DayOff = "run"


async def load(scope: Scope) -> Calendar:
    row = await fetch_one(
        scope.conn,
        "select timezone, working_days, array(select day from app.company_holidays h"
        " where h.tenant_id = c.tenant_id) as holidays"
        " from app.company_settings c where tenant_id = %s",
        (scope.tenant_id,),
    )
    assert row is not None  # noqa: S101 - every company has settings
    return Calendar(row["timezone"], row["working_days"], frozenset(row["holidays"]))


def next_due(timing: Timing, after: datetime, calendar: Calendar) -> datetime:
    """The first moment after `after`. A time that a clock change skips happens an hour later, and
    one that occurs twice happens once."""
    zone = ZoneInfo(calendar.timezone)
    hour, minute = int(timing.at[:2]), int(timing.at[3:])
    if timing.every == "hour":
        # Hours are counted in UTC, so a clock change doesn't repeat or skip one.
        due = after.astimezone(UTC).replace(second=0, microsecond=0)
        due += timedelta(minutes=(minute - due.astimezone(zone).minute) % 60)
        for _ in range(24 * 30):
            if due > after and (
                timing.day_off == "run" or calendar.works(due.astimezone(zone).date())
            ):
                return due
            due += timedelta(hours=1)
        raise NEVER
    day = after.astimezone(zone).date()
    if timing.day_off == "next":
        day -= timedelta(days=_LONGEST_BREAK)  # one that was moved can still be ahead
    for _ in range(500):
        if _falls_on(timing, day) and (timing.day_off != "skip" or calendar.works(day)):
            on = calendar.working(day) if timing.day_off == "next" else day
            due = datetime.combine(on, time(hour, minute), zone).astimezone(UTC)
            if due > after:
                return due
        day += timedelta(days=1)
    raise NEVER


def _falls_on(timing: Timing, day: date) -> bool:
    match timing.every:
        case "week":
            return day.isoweekday() in timing.weekdays
        case "month":
            return day.day == timing.day_of_month
        case "quarter":
            return day.day == timing.day_of_month and day.month % 3 == 1
        case "days":
            start = timing.starts_on or date(2026, 1, 1)
            return day >= start and (day - start).days % timing.every_days == 0
        case _:
            return True


# Days off ------------------------------------------------------------------------------------


class Holiday(BaseModel):
    day: date
    name: Annotated[str, text(120, 1)]


class SaveHolidays(BaseModel):
    days: Annotated[list[Holiday], Field(min_length=1, max_length=60)]


class PublicHolidays(BaseModel):
    """From a published list, not from the country itself. A person decides which ones count."""

    country: str
    year: int
    known: bool
    days: list[Holiday]


async def list_holidays(ctx: WorkspaceContext) -> list[Holiday]:
    rows = await fetch_all(
        ctx.conn,
        "select day, name from app.company_holidays where tenant_id = %s"
        " and day >= current_date - 365 order by day",
        (ctx.tenant_id,),
    )
    return [Holiday.model_validate(row) for row in rows]


async def add_holidays(ctx: WorkspaceContext, body: SaveHolidays) -> list[Holiday]:
    ctx = await lock_workspace(ctx, Permission.WORKSPACE_UPDATE)
    try:
        async with ctx.conn.transaction():
            for item in body.days:
                await ctx.conn.execute(
                    "insert into app.company_holidays (tenant_id, day, name, created_by)"
                    " values (%s, %s, %s, %s)",
                    (ctx.tenant_id, item.day, item.name, ctx.user_id),
                )
    except UniqueViolation as exc:
        raise AppError(409, "already_off", "One of these is already a day off.") from exc
    await _record(ctx, "holiday.added", ctx.tenant_id, [f"{d.day}: {d.name}" for d in body.days])
    return await list_holidays(ctx)


async def remove_holiday(ctx: WorkspaceContext, day: date) -> list[Holiday]:
    ctx = await lock_workspace(ctx, Permission.WORKSPACE_UPDATE)
    row = await fetch_one(
        ctx.conn,
        "delete from app.company_holidays where tenant_id = %s and day = %s returning name",
        (ctx.tenant_id, day),
    )
    if row is None:
        raise AppError(404, "holiday_not_found", "This isn't a day off.")
    await _record(ctx, "holiday.removed", ctx.tenant_id, [f"{day}: {row['name']}"])
    return await list_holidays(ctx)


async def _record(ctx: WorkspaceContext, action: str, target: UUID, days: list[str]) -> None:
    await audit.record(
        ctx,
        action,
        target_type="workspace",
        target_id=target,
        target_label="Days off",
        details={"days": days},
    )


async def public_holidays(ctx: WorkspaceContext, country: str, year: int) -> PublicHolidays:
    """Those that aren't days off yet."""
    try:
        found = public.country_holidays(country, years=year, language="en_US")
    except NotImplementedError:
        return PublicHolidays(country=country, year=year, known=False, days=[])
    have = {item.day for item in await list_holidays(ctx)}
    days = [
        Holiday(day=day, name=name[:120]) for day, name in sorted(found.items()) if day not in have
    ]
    return PublicHolidays(country=country, year=year, known=True, days=days)
