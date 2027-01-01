"""The record of everything that ran on a schedule. The database writes most of it itself, next to
what happened. This is for the code that has to say it."""

from datetime import datetime
from uuid import UUID

from imboni.core.context import Scope
from imboni.core.db import fetch_one


async def belongs_to(scope: Scope, run_id: UUID | None) -> None:
    """From here to the end of the transaction, whoever is told something is told by this one."""
    await scope.conn.execute(
        "select set_config('app.schedule_run_id', %s, true)", (str(run_id) if run_id else "",)
    )


async def of_round(scope: Scope, round_id: UUID) -> UUID | None:
    row = await fetch_one(
        scope.conn,
        "select id from app.schedule_runs where tenant_id = %s and report_round_id = %s",
        (scope.tenant_id, round_id),
    )
    return row["id"] if row else None


async def begin_look(scope: Scope, due_at: datetime, *, asked: bool) -> UUID | None:
    """One for each working morning, also if it takes several tries."""
    row = await fetch_one(
        scope.conn,
        "insert into app.schedule_runs (tenant_id, schedule_id, version, started_by, timezone,"
        " due_at, started_at, status) select s.tenant_id, s.id, s.version, %s, c.timezone, %s,"
        " now(), 'running' from app.schedules s"
        " join app.company_settings c on c.tenant_id = s.tenant_id"
        " where s.tenant_id = %s and s.kind = 'information'"
        " on conflict (schedule_id, due_at) where started_by = 'schedule'"
        " do update set status = 'running', finished_at = null returning id",
        ("person" if asked else "schedule", due_at, scope.tenant_id),
    )
    return row["id"] if row else None


async def finish(scope: Scope, run_id: UUID, result: str) -> None:
    await scope.conn.execute(
        "update app.schedule_runs set status = 'succeeded', finished_at = now(), check_at = null,"
        " error = '', result = %s where id = %s and tenant_id = %s",
        (result[:500], run_id, scope.tenant_id),
    )


async def note_missed_looks(scope: Scope) -> None:
    """Working mornings since the last look on which nobody looked. What was missing then is
    found now, so they are only written down."""
    await scope.conn.execute(
        """
        insert into app.schedule_runs (tenant_id, schedule_id, version, started_by, timezone,
          due_at, status, finished_at, error)
        select s.tenant_id, s.id, s.version, 'schedule', c.timezone,
          (d::date + c.work_start) at time zone c.timezone, 'missed', now(),
          'Nobody looked on this day. The next look made up for it.'
        from app.schedules s join app.company_settings c on c.tenant_id = s.tenant_id
          join app.information_settings i on i.tenant_id = s.tenant_id
          cross join lateral (select (now() at time zone c.timezone)::date as today) n
          cross join lateral generate_series(greatest(i.looked_on + 1, n.today - 14),
            n.today - 1, interval '1 day') d
        where s.tenant_id = %s and s.kind = 'information' and s.status = 'active'
          and app.is_working_day(s.tenant_id, d::date)
          and (d::date + c.work_start) at time zone c.timezone > s.created_at
        on conflict do nothing
        """,
        (scope.tenant_id,),
    )
