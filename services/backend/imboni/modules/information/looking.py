"""Every working morning, and whenever something relevant changes, Imboni looks for what is missing,
asks the person who is responsible, reminds and passes on what is overdue, and has what came in
checked. Plain code decides what is missing. A model is only asked to read files."""

import re
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from imboni.core.context import LOCK_COMPANY, WorkspaceContext, load_context
from imboni.core.db import Connection, Pool, fetch_all, fetch_one, set_tenant, user_transaction
from imboni.core.permissions import Permission
from imboni.modules.information import checking, requests
from imboni.modules.information.checking import Case
from imboni.modules.information.requests import LENGTH, WAITING, New, Result, note, tell
from imboni.modules.intelligence.connections import AI
from imboni.modules.records.fields import Field
from imboni.modules.requirements.service import ASKS
from imboni.modules.tenancy import ledger
from imboni.modules.tenancy.calendar import Calendar

# At most this many files are read before others have their turn.
CHECKS_AT_ONCE = 5
MOST_REMINDERS = 10
NEEDED = (Permission.EXECUTIONS_START, Permission.RECORDS_READ, Permission.DOCUMENTS_READ)


@dataclass(frozen=True)
class InformationClaim:
    """What app.engine_claim_information() hands out."""

    tenant_id: UUID
    user_id: UUID | None
    lease: datetime


@dataclass(frozen=True)
class _Scope:
    conn: Connection
    tenant_id: UUID


class InformationSession:
    """Works with the rights of the person the reports are for, and looks those up each time."""

    def __init__(self, pool: Pool, tenant_id: UUID, user_id: UUID) -> None:
        self._pool, self._tenant_id, self._user_id = pool, tenant_id, user_id

    @asynccontextmanager
    async def settle(self) -> AsyncIterator[_Scope]:
        async with user_transaction(self._pool, self._user_id) as conn:
            # The company comes from the database's own claim function, never from outside.
            await set_tenant(conn, self._tenant_id)
            yield _Scope(conn, self._tenant_id)

    @asynccontextmanager
    async def open(self) -> AsyncIterator[WorkspaceContext]:
        async with self.settle() as scope:
            ctx = await load_context(scope.conn, self._tenant_id, self._user_id)
            for permission in NEEDED:
                ctx.require(permission)
            yield ctx


async def move(pool: Pool, claim: InformationClaim, ai: AI) -> None:
    if claim.user_id is None:
        return  # nobody is there to ask for
    session = InformationSession(pool, claim.tenant_id, claim.user_id)
    async with session.open() as ctx:
        await ctx.conn.execute(LOCK_COMPANY, (claim.tenant_id,))
        cases = await _Look(ctx, await _today(ctx)).all(claim.lease)
    for case, now in cases:
        result = await checking.by_agent(session, ai, case, now)
        async with session.open() as ctx:
            await ctx.conn.execute(LOCK_COMPANY, (claim.tenant_id,))
            await _save(ctx, case, result)


async def _save(ctx: WorkspaceContext, case: Case, result: Result) -> None:
    """Somebody may have given another file or decided meanwhile."""
    request = await requests.get(ctx, case.request.id)
    if request.status == "received" and request.document_id == case.document_id:
        await requests.conclude(ctx, request, result)


async def _today(ctx: WorkspaceContext) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn,
        """
        select s.*, c.working_days, n.now::date as today, now() as at,
          array(select h.day from app.company_holidays h where h.tenant_id = s.tenant_id)
            as holidays, app.is_working_day(s.tenant_id, n.now::date) as works_today,
          (n.now::date + c.work_start) at time zone c.timezone as this_morning,
          n.now::time >= c.work_start as has_begun, c.timezone,
          (select coalesce(min((d::date + c.work_start) at time zone c.timezone),
              now() + interval '1 day')
            from generate_series(n.now::date, n.now::date + 60, interval '1 day') d
            where app.is_working_day(s.tenant_id, d::date)
              and (d::date + c.work_start) at time zone c.timezone > now()) as next_morning
        from app.information_settings s join app.company_settings c on c.tenant_id = s.tenant_id
          cross join lateral (select now() at time zone c.timezone as now) n
        where s.tenant_id = %s for update of s
        """,
        (ctx.tenant_id,),
    )
    assert row is not None  # noqa: S101 - a trigger adds it with the company
    return dict(row)


@dataclass(frozen=True)
class Span:
    """A time that something is needed for."""

    key: str
    label: str
    start: date
    end: date


def last_period(
    today: date,
    frequency: str,
    every: int | None,
    since: date,
    days: Calendar,
) -> Span | None:
    """The latest one that is over. What ended before people were asked at all doesn't count."""
    if frequency == "daily":
        # Since the last working day, so that Monday looks at the weekend too.
        end = start = today - timedelta(days=1)
        while not days.works(start):
            start -= timedelta(days=1)
        span = Span(start.isoformat(), start.isoformat(), start, end)
    elif frequency == "weekly":
        end = today - timedelta(days=today.isoweekday())
        year, week, _ = end.isocalendar()
        span = Span(f"{year}-W{week:02}", f"week {week}, {year}", end - timedelta(days=6), end)
    elif frequency == "custom":
        length = every or 1
        done = (today - since).days // length
        if done < 1:
            return None
        start = since + timedelta(days=(done - 1) * length)
        end = start + timedelta(days=length - 1)
        label = f"{start.isoformat()} to {end.isoformat()}"
        span = Span(f"{since.isoformat()}+{done}", label, start, end)
    else:
        months = {"monthly": 1, "quarterly": 3, "yearly": 12}[frequency]
        first = (today.month - 1) // months * months + 1
        end = date(today.year, first, 1) - timedelta(days=1)
        start = date(end.year, end.month - months + 1, 1)
        label, key = {
            1: (f"{start:%B} {end.year}", f"{end.year}-{end.month:02}"),
            3: (f"quarter {end.month // 3}, {end.year}", f"{end.year}-Q{end.month // 3}"),
            12: (str(end.year), str(end.year)),
        }[months]
        span = Span(key, label, start, end)
    return span if span.end >= since else None


_SMALL = {"and", "for", "the", "with", "records", "record", "documents", "document", "information"}


def _words(title: str) -> list[str]:
    """What a file's name has to have in common with the title, whatever the ending."""
    found = [w for w in re.findall(r"\w+", title.lower()) if len(w) > 2 and w not in _SMALL]
    return [w[:-1] if w.endswith("s") else w for w in found]


class _Look:
    def __init__(self, ctx: WorkspaceContext, day: dict[str, Any]) -> None:
        self.ctx, self.day = ctx, day
        self.today: date = day["today"]
        self.days = Calendar(day["timezone"], day["working_days"], frozenset(day["holidays"]))
        # How many new requests each person has had today.
        self.had: Counter[UUID] = Counter()
        self.asked = 0

    async def all(self, lease: datetime) -> list[tuple[Case, datetime]]:
        day = self.day
        working = day["look_now"] or (day["works_today"] and day["has_begun"])
        full = day["enabled"] and (day["look_now"] or (working and day["looked_on"] < self.today))
        run_id = await self._begin() if full else None
        await self._settle()
        if day["enabled"]:
            await self._gaps(full)
        if working:
            await self._chase()
        cases, more = await self._received()
        await self.ctx.conn.execute(
            "update app.information_settings set check_at = case when check_at = %(lease)s then"
            " case when %(more)s then now() else %(morning)s end else check_at end,"
            " looked_on = case when %(full)s then %(today)s else looked_on end,"
            " look_now = false where tenant_id = %(tenant)s",
            {
                "lease": lease,
                "more": more,
                "morning": day["next_morning"],
                "full": full,
                "today": self.today,
                "tenant": self.ctx.tenant_id,
            },
        )
        if run_id:
            await ledger.finish(self.ctx, run_id, f"Asked for {self.asked} new")
        return cases

    async def _begin(self) -> UUID | None:
        """A record for this morning, or for the person who wanted it now."""
        await ledger.note_missed_looks(self.ctx)
        morning = self.day["works_today"] and self.day["has_begun"]
        asked = self.day["looked_on"] >= self.today or not morning
        run_id = await ledger.begin_look(
            self.ctx, self.day["at"] if asked else self.day["this_morning"], asked=asked
        )
        await ledger.belongs_to(self.ctx, run_id)
        return run_id

    # What is missing ------------------------------------------------------------------------

    async def _gaps(self, full: bool) -> None:
        ctx = self.ctx
        needs = await fetch_all(
            ctx.conn,
            f"""
            select q.*, g.id as asks_id, g.display_name as asks_name, l.name as register_name,
              l.fields, (q.counts_from at time zone %(tz)s)::date as since,
              coalesce(own.user_id, boss.user_id, app.report_recipient(q.tenant_id)) as asked
            from app.information_requirements q
              join app.departments d on d.id = q.department_id and d.status = 'active' {ASKS}
              left join app.registers l on l.id = q.register_id
              left join app.memberships own on own.id = q.responsible_member_id
                and own.status = 'active'
              left join app.memberships boss on boss.id = d.manager_member_id
                and boss.status = 'active'
            where q.tenant_id = %(tenant)s and q.enabled and g.id is not null
              and (%(full)s or q.kind = 'record')
            order by q.kind <> 'record', q.kind <> 'period', q.created_at, q.id
            """,  # noqa: S608 - a constant
            {"tenant": ctx.tenant_id, "tz": self.day["timezone"], "full": full},
        )
        for row in await fetch_all(
            ctx.conn,
            "select requested_from, count(*) as n from app.information_requests"
            " where tenant_id = %s and requirement_id is not null"
            " and (created_at at time zone %s)::date = %s group by requested_from",
            (ctx.tenant_id, self.day["timezone"], self.today),
        ):
            self.had[row["requested_from"]] = row["n"]
        for need in needs:
            if self.had[need["asked"]] >= self.day["most_per_day"]:
                continue  # tomorrow is another day
            if need["kind"] == "record":
                await self._entries(need)
            elif need["kind"] == "period":
                await self._period(need)
            else:
                await self._standing(need)

    async def _entries(self, need: dict[str, Any]) -> None:
        """Entries that need a file and have never been asked about."""
        room = self.day["most_per_day"] - self.had[need["asked"]]
        entries = await fetch_all(
            self.ctx.conn,
            "select x.id, x.title, x.field_values from app.records x where x.tenant_id = %(tenant)s"
            " and x.register_id = %(register)s and x.updated_at >= %(since)s"
            " and (%(field)s::text is null or x.field_values ->> %(field)s = %(value)s)"
            " and not exists (select from app.information_requests i"
            "   where i.tenant_id = x.tenant_id and i.requirement_id = %(need)s"
            "   and i.period_key = x.id::text)"
            " order by x.created_at, x.id limit %(room)s",
            {
                "tenant": self.ctx.tenant_id,
                "register": need["register_id"],
                "since": need["counts_from"],
                "field": need["only_field"],
                "value": need["only_value"],
                "need": need["id"],
                "room": room,
            },
        )
        for entry in entries:
            file = await self._there_already(need, [entry["title"]], entry)
            await self._ask(
                need,
                str(entry["id"]),
                f"{need['title']}: {entry['title']}",
                file=file,
                record_id=entry["id"],
                record_label=entry["title"],
            )

    async def _period(self, need: dict[str, Any]) -> None:
        span = self._last_period(self.today, need)
        if span is None:
            return
        if need["register_use"]:
            happened = await self._happened(need, span)
            if happened == (need["register_use"] == "entries"):
                return  # the list is up to date, or there is nothing to prove
        file = None
        if need["register_use"] != "entries":
            file = await self._there_already(need, re.findall(r"\w+", span.label), None)
        await self._ask(need, span.key, f"{need['title']}: {span.label}", file=file)

    def _last_period(self, day: date, need: Any) -> Span | None:
        return last_period(day, need["frequency"], need["every_days"], need["since"], self.days)

    async def _happened(self, need: dict[str, Any], span: Span) -> bool:
        """Something new in the list. Keeping it up to date also counts when it is done late."""
        row = await fetch_one(
            self.ctx.conn,
            "select exists (select from app.records x where x.tenant_id = %(tenant)s"
            " and x.register_id = %(register)s and case when %(late)s"
            " then (x.updated_at at time zone %(tz)s)::date >= %(start)s"
            " else (x.created_at at time zone %(tz)s)::date between %(start)s and %(end)s end)"
            " as yes",
            {
                "tenant": self.ctx.tenant_id,
                "register": need["register_id"],
                "late": need["register_use"] == "entries",
                "tz": self.day["timezone"],
                "start": span.start,
                "end": span.end,
            },
        )
        return bool(row and row["yes"])

    async def _standing(self, need: dict[str, Any]) -> None:
        before = await fetch_one(
            self.ctx.conn,
            "select id, status, closed_at, valid_until, title from app.information_requests"
            " where tenant_id = %s and requirement_id = %s and period_key = 'standing'",
            (self.ctx.tenant_id, need["id"]),
        )
        length = need["every_days"] or LENGTH[need["frequency"]]
        if before is None:
            file = await self._there_already(need, [], None, newest=length)
            await self._ask(need, "standing", need["title"], file=file)
            return
        if before["closed_at"] is None:
            return
        old = before["status"] == "verified"
        last_good = before["valid_until"] or before["closed_at"].date() + timedelta(days=length)
        if self.today <= last_good:
            return
        await self.ctx.conn.execute(
            "update app.information_requests set status = %s, closed_at = null, document_id = null,"
            " valid_until = null, requested_from = %s, due_on = %s, last_asked_on = %s,"
            " reminders = 0, escalations = 0, escalated_to = null, escalated_on = null,"
            " answered_by = null, answered_at = null, verified_by = null"
            " where id = %s and tenant_id = %s",
            (
                "outdated" if old else "requested",
                need["asked"],
                self._due(need["due_days"]),
                self.today,
                before["id"],
                self.ctx.tenant_id,
            ),
        )
        words = f"It was valid until {last_good.isoformat()}." if old else ""
        kind = "outdated" if old else "reopened"
        await note(self.ctx, before["id"], kind, words, user_id=need["asked"])
        await tell(self.ctx, need["asked"], "information_needed", before["title"], before["id"])
        self.had[need["asked"]] += 1

    async def _there_already(
        self,
        need: dict[str, Any],
        also: list[str],
        entry: dict[str, Any] | None,
        newest: int | None = None,
    ) -> UUID | None:
        """A file of the company that looks like what is needed, by its name. It is checked like any
        other. Files that prove something already are left out."""
        wanted = [*_words(need["title"]), *(w.lower() for w in also)]
        files = await fetch_all(
            self.ctx.conn,
            "select f.id from app.documents f where f.tenant_id = %(tenant)s"
            " and f.origin = 'library' and f.text_status = 'ready'"
            " and (select bool_and(strpos(lower(f.name), w) > 0) from unnest(%(words)s::text[]) w)"
            " and (%(newest)s::int is null or f.created_at > now()"
            "   - make_interval(days => %(newest)s))"
            " and not exists (select from app.information_requests i"
            "   where i.tenant_id = f.tenant_id and i.document_id = f.id)"
            " order by f.created_at desc limit 5",
            {"tenant": self.ctx.tenant_id, "words": wanted, "newest": newest},
        )
        fields = {f.key: f for f in map(Field.model_validate, need["fields"] or [])}
        for file in files:
            words = await checking.text_of(self.ctx, file["id"])
            values = entry["field_values"] if entry else {}
            if all(
                checking.says(words, fields[key], values[key])
                for key in need["rules"].get("matches", [])
                if key in fields and key in values
            ):
                return UUID(str(file["id"]))
        return None

    def _due(self, days: int) -> date:
        """Never on a day off."""
        return self.days.working(self.today + timedelta(days=days))

    async def _ask(
        self, need: dict[str, Any], key: str, title: str, *, file: UUID | None, **more: Any
    ) -> None:
        request_id = await requests.ask(
            self.ctx,
            New(
                agent_id=need["asks_id"],
                agent_name=need["asks_name"],
                department_id=need["department_id"],
                requested_from=need["asked"],
                title=title,
                reason=need["reason"],
                due_on=self._due(need["due_days"]),
                today=self.today,
                requirement_id=need["id"],
                period_key=key,
                frequency=need["frequency"],
                register_id=need["register_id"],
                document_id=file,
                **more,
            ),
        )
        if request_id and file is None:
            self.had[need["asked"]] += 1
            self.asked += 1
            await tell(self.ctx, need["asked"], "information_needed", title, request_id)

    # What is no longer missing --------------------------------------------------------------

    async def _settle(self) -> None:
        open_ = await fetch_all(
            self.ctx.conn,
            """
            select q.id, n.enabled, n.kind, n.register_use, n.frequency, n.every_days,
              n.register_id,
              (n.counts_from at time zone %(tz)s)::date as since, q.period_key,
              (q.created_at at time zone %(tz)s)::date as asked_on,
              n.kind = 'record' and (x.id is null or n.only_field is not null
                and x.field_values ->> n.only_field is distinct from n.only_value) as settled
            from app.information_requests q
              join app.information_requirements n on n.id = q.requirement_id
              left join app.records x on x.id = q.record_id
            where q.tenant_id = %(tenant)s and q.status = any(%(waiting)s)
            """,
            {
                "tenant": self.ctx.tenant_id,
                "waiting": list(WAITING),
                "tz": self.day["timezone"],
            },
        )
        for row in open_:
            if not row["enabled"]:
                why = "The company no longer asks for this."
                await requests.close(self.ctx, row["id"], why)
            elif row["settled"]:
                await requests.close(self.ctx, row["id"], "The entry no longer needs it.")
            elif row["register_use"] == "entries":
                span = self._last_period(row["asked_on"], row)
                if span and span.key == row["period_key"] and await self._happened(row, span):
                    request = await requests.get(self.ctx, row["id"])
                    result = Result(
                        by="rules",
                        by_name="Imboni",
                        verdict="good",
                        reason="The list has been brought up to date.",
                        checked_at=self.day["at"],
                    )
                    await requests.conclude(self.ctx, request, result, person=False)

    # Reminding and passing on ---------------------------------------------------------------

    async def _chase(self) -> None:
        late = await fetch_all(
            self.ctx.conn,
            """
            select q.*, d.manager_member_id, boss.user_id as supervisor,
              app.report_recipient(q.tenant_id) as ceo,
              case when n.id is null then s.remind_every_days else n.remind_every_days end
                as remind,
              case when n.id is null then s.escalate_after_days else n.escalate_after_days end
                as escalate,
              case when n.id is null then s.escalate_to else n.escalate_to end as goes_to
            from app.information_requests q
              join app.information_settings s on s.tenant_id = q.tenant_id
              left join app.information_requirements n on n.id = q.requirement_id
              left join app.departments d on d.id = q.department_id
              left join app.memberships boss on boss.id = d.manager_member_id
                and boss.status = 'active'
            where q.tenant_id = %(tenant)s and q.last_asked_on < %(today)s
              and (q.status = any(%(waiting)s) or q.status = 'requires_verification')
            order by q.due_on, q.id
            """,
            {"tenant": self.ctx.tenant_id, "today": self.today, "waiting": list(WAITING)},
        )
        for row in late:
            await self._chase_one(dict(row))

    async def _chase_one(self, row: dict[str, Any]) -> None:
        ctx, today = self.ctx, self.today
        waits_for_check = row["status"] == "requires_verification"
        if not waits_for_check:
            if row["due_on"] < today and row["status"] != "overdue":
                await self._set(row["id"], status="overdue")
                await note(ctx, row["id"], "overdue", f"It was due on {row['due_on'].isoformat()}.")
            if await self._pass_on(row):
                return
        every = row["remind"]
        if (
            every is None
            or row["reminders"] >= MOST_REMINDERS
            or (row["last_asked_on"] + timedelta(days=every) > today)
        ):
            return
        if waits_for_check:
            people, kind = await requests.reviewers(ctx, row["id"]), "information_to_check"
        else:
            people, kind = {row["escalated_to"] or row["requested_from"]}, "information_reminder"
            people.add(row["requested_from"])
        for person in people:
            await tell(ctx, person, kind, row["title"], row["id"])  # type: ignore[arg-type]
            await note(ctx, row["id"], "reminded", user_id=person)
        await self._set(row["id"], reminders=row["reminders"] + 1, last_asked_on=today)

    async def _pass_on(self, row: dict[str, Any]) -> bool:
        """First to the supervisor, then to the CEO. Nobody hears of it twice."""
        step = row["escalations"]
        if row["escalate"] is None or step >= 2:
            return False
        if row["due_on"] + timedelta(days=row["escalate"] * (step + 1)) > self.today:
            return False
        knows = {row["requested_from"], row["escalated_to"]}
        target = row["supervisor"] if step == 0 and row["goes_to"] == "supervisor" else None
        if target is None or target in knows:
            target, step = row["ceo"], 1
        if target is None or target in knows:
            await self._set(row["id"], escalations=2)  # there is nobody above
            return False
        await self._set(
            row["id"],
            escalations=step + 1,
            escalated_to=target,
            escalated_on=self.today,
            last_asked_on=self.today,
        )
        await note(self.ctx, row["id"], "escalated", user_id=target)
        await tell(self.ctx, target, "information_escalated", row["title"], row["id"])
        return True

    async def _set(self, request_id: UUID, **values: Any) -> None:
        assign = ", ".join(f"{name} = %({name})s" for name in values)
        await self.ctx.conn.execute(
            f"update app.information_requests set {assign} where id = %(id)s"  # noqa: S608 - names from this file
            " and tenant_id = %(tenant)s",
            {**values, "id": request_id, "tenant": self.ctx.tenant_id},
        )

    # What came in ---------------------------------------------------------------------------

    async def _received(self) -> tuple[list[tuple[Case, datetime]], bool]:
        """Settles what the rules can settle. Returns the files that somebody has to read, and
        whether there are more."""
        rows = await fetch_all(
            self.ctx.conn,
            "select q.id from app.information_requests q left join app.documents f"
            " on f.id = q.document_id where q.tenant_id = %s and q.status = 'received'"
            " and f.text_status is distinct from 'pending' and (q.checking_since is null"
            " or q.checking_since < now() - interval '5 minutes') order by q.answered_at, q.id"
            " limit %s",
            (self.ctx.tenant_id, CHECKS_AT_ONCE + 1),
        )
        cases: list[tuple[Case, datetime]] = []
        for row in rows[:CHECKS_AT_ONCE]:
            request = await requests.get(self.ctx, row["id"])
            case = await checking.load(self.ctx, request, self.today)
            if case is None:
                continue
            if result := checking.by_rules(case, self.day["at"]):
                await requests.conclude(self.ctx, request, result)
                continue
            await self._set(request.id, checking_since=self.day["at"])
            cases.append((case, self.day["at"]))
        return cases, len(rows) > CHECKS_AT_ONCE
