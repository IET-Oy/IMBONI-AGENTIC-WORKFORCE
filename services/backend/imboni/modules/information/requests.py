"""What AI employees asked people for, and everything that came of it.

Nothing counts as verified because somebody uploaded it. A file is checked first, by Imboni's own
rules, by the AI employee that asked, or by a person (see checking.py)."""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, model_validator

from imboni.core.context import ActingAgent, WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.notifications.service import Kind as NoticeKind
from imboni.modules.notifications.service import notify
from imboni.modules.records import service as records
from imboni.modules.workforce import agents
from imboni.modules.workforce.catalogue import ACTION_TYPES, ACTS

Status = Literal[
    "never_provided",
    "requested",
    "received",
    "incomplete",
    "outdated",
    "requires_verification",
    "verified",
    "overdue",
    "rejected",
    "cancelled",
]
# A person has to give something.
WAITING = ("requested", "overdue", "incomplete", "outdated", "rejected")
LENGTH = {"daily": 1, "weekly": 7, "monthly": 31, "quarterly": 92, "yearly": 366}


class Check(BaseModel):
    name: str
    passed: bool
    detail: str = ""


class Result(BaseModel):
    """What came of looking at a file."""

    by: Literal["rules", "ai", "person"]
    by_name: str
    verdict: Literal["good", "incomplete", "wrong", "outdated", "unsure"]
    reason: str = ""
    checks: list[Check] = []
    # Passages that the AI employee relied on. Imboni found each of them in the file.
    quotes: list[str] = []
    document_id: UUID | None = None
    document_name: str = ""
    valid_until: date | None = None
    simulated: bool = False
    checked_at: datetime


class InformationRequest(BaseModel):
    id: UUID
    number: int
    title: str
    # Why it is needed.
    reason: str
    status: Status
    agent_id: UUID
    agent_name: str
    department_id: UUID | None
    department_name: str | None
    requested_from_name: str
    # Once it was passed on.
    escalated_to_name: str | None
    requirement_id: UUID | None
    frequency: Literal[
        "once", "event", "daily", "weekly", "monthly", "quarterly", "yearly", "custom"
    ]
    # The work that waits for it or asked for it.
    execution_id: UUID | None
    task_id: UUID | None
    task_title: str | None
    waits: bool
    # "list": no file, but entries in the list.
    wants: Literal["file", "list"]
    # The entry it is about, or the list that has to be brought up to date.
    register_id: UUID | None
    register_name: str | None
    record_id: UUID | None
    record_label: str
    due_on: date
    valid_until: date | None
    reminders: int
    last_asked_on: date
    document_id: UUID | None
    # None as well if this person may not see the file.
    document_name: str | None
    # The file was given, and is still being checked and read.
    reading: bool
    note: str
    answered_by_name: str | None
    answered_at: datetime | None
    result: Result | None
    record_change: Literal["none", "proposed", "done"]
    # What is written into the entry, such as "Receipt: Attached".
    record_change_text: str
    created_at: datetime
    closed_at: datetime | None
    mine: bool
    can_answer: bool
    can_review: bool
    can_manage: bool


class Event(BaseModel):
    id: int
    kind: str
    text: str
    # Who did it, or whom it went to.
    person_name: str | None
    agent_name: str | None
    document_id: UUID | None
    document_name: str | None
    created_at: datetime


class RequestDetail(InformationRequest):
    events: list[Event]


class Counts(BaseModel):
    mine: int
    open: int
    overdue: int
    to_check: int
    verified: int


class AnswerRequest(BaseModel):
    # None: the company doesn't have it.
    document_id: UUID | None = None
    note: Annotated[str, text(1000)] = ""

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.document_id is None and not self.note:
            raise ValueError("Choose a file, or say why there is none")
        return self


class Review(BaseModel):
    decision: Literal["verify", "incomplete", "reject"]
    note: Annotated[str, text(1000)] = ""
    valid_until: date | None = None

    @model_validator(mode="after")
    def _why(self) -> Self:
        if self.decision != "verify" and not self.note:
            raise ValueError("Say what is missing or wrong")
        return self


class CancelRequest(BaseModel):
    note: Annotated[str, text(1000, 2)]


class Reassign(BaseModel):
    member_id: UUID
    due_on: date


_PERSON = "coalesce(nullif({0}.full_name, ''), {0}.email, 'Former member')"
_SELECT = f"""
    select q.*, q.blocks as waits,
      case when n.register_use = 'entries' then 'list' else 'file' end as wants,
      a.display_name as agent_name, d.name as department_name,
      t.title as task_title, l.name as register_name, f.name as document_name,
      coalesce(f.text_status = 'pending', false) as reading,
      {_PERSON.format("r")} as requested_from_name,
      case when q.escalated_to is not null then {_PERSON.format("e")} end as escalated_to_name,
      case when q.answered_by is not null then {_PERSON.format("b")} end as answered_by_name,
      case when n.update_field is not null and q.record_id is not null then coalesce((
        select x ->> 'name' from jsonb_array_elements(l.fields) x
        where x ->> 'key' = n.update_field), n.update_field) || ': ' || n.update_value
        else '' end as record_change_text,
      q.requested_from = %(user)s as mine, p.manages as can_manage,
      q.status = any(%(waiting)s) and (q.requested_from = %(user)s
        or q.escalated_to is not distinct from %(user)s or p.manages) as can_answer,
      -- Nobody confirms their own file, except an owner, who may be the only one there.
      q.document_id is not null and f.id is not null
        and not coalesce(f.text_status = 'pending', false)
        and q.status not in ('never_provided', 'cancelled')
        and (p.manages or q.escalated_to is not distinct from %(user)s)
        and (%(owner)s or q.answered_by is distinct from %(user)s) as can_review
    from app.information_requests q
      join app.agents a on a.id = q.agent_id
      left join app.departments d on d.id = q.department_id
      left join app.information_requirements n on n.id = q.requirement_id
      left join app.tasks t on t.id = q.task_id
      left join app.registers l on l.id = q.register_id
      left join app.documents f on f.id = q.document_id
      left join app.users r on r.id = q.requested_from
      left join app.users e on e.id = q.escalated_to
      left join app.users b on b.id = q.answered_by
      cross join lateral (select coalesce(d.manager_member_id = %(member)s, false)
        or (%(manage)s and (not %(scoped)s or q.department_id is not distinct from %(department)s
          or t.department_id is not distinct from %(department)s)) as manages) p
    where q.tenant_id = %(tenant)s and (q.requested_from = %(user)s
      or q.escalated_to is not distinct from %(user)s
      -- Row level security hides the lists of other departments, and so what is asked about them.
      or ((p.manages or %(read)s) and (q.register_id is null or l.id is not null)))
"""  # noqa: S608 - constants


def _params(ctx: WorkspaceContext) -> dict[str, Any]:
    return {
        "tenant": ctx.tenant_id,
        "user": ctx.user_id,
        "member": ctx.member_id,
        "owner": ctx.is_owner,
        "read": ctx.can(Permission.EXECUTIONS_READ),
        "manage": ctx.can(Permission.TASKS_MANAGE),
        "scoped": ctx.department_scoped,
        "department": ctx.department_id,
        "waiting": list(WAITING),
    }


async def search(
    ctx: WorkspaceContext,
    paging: PageParams,
    *,
    mine: bool = False,
    show: Literal["all", "waiting", "open", "overdue", "to_check", "closed"] = "all",
    department_id: UUID | None = None,
    task_id: UUID | None = None,
    execution_id: UUID | None = None,
    query: str | None = None,
) -> Page[InformationRequest]:
    where = {
        "all": "",
        "waiting": " and q.status = any(%(waiting)s)",
        "open": " and q.closed_at is null",
        "overdue": " and q.status = 'overdue'",
        "to_check": " and (q.status = 'requires_verification' or q.record_change = 'proposed')",
        "closed": " and q.closed_at is not null",
    }[show]
    return await paginate(
        ctx.conn,
        InformationRequest,
        _SELECT
        + where
        + " and (not %(mine)s or q.requested_from = %(user)s or q.escalated_to = %(user)s)"
        " and (%(place)s::uuid is null or q.department_id = %(place)s)"
        " and (%(task)s::uuid is null or q.task_id = %(task)s)"
        " and (%(run)s::uuid is null or q.execution_id = %(run)s or exists (select"
        "   from app.tool_calls c where c.tenant_id = q.tenant_id and c.execution_id = %(run)s"
        "   and c.document_request_id = q.id))"
        " and (%(query)s::text is null"
        "   or strpos(lower(q.title || ' ' || q.number), lower(%(query)s)) > 0)",
        {
            **_params(ctx),
            "mine": mine,
            "place": department_id,
            "task": task_id,
            "run": execution_id,
            "query": query,
        },
        order="closed_at is not null, due_on, created_at desc, id"
        if show != "closed"
        else "closed_at desc, id",
        paging=paging,
    )


async def counts(ctx: WorkspaceContext) -> Counts:
    row = await fetch_one(
        ctx.conn,
        "select count(*) filter (where status = any(%(waiting)s) and (requested_from = %(user)s"  # noqa: S608 - constants
        " or escalated_to = %(user)s)) as mine, count(*) filter (where closed_at is null) as open,"
        " count(*) filter (where status = 'overdue') as overdue, count(*) filter (where"
        " status = 'requires_verification' or record_change = 'proposed') as to_check,"
        f" count(*) filter (where status = 'verified') as verified from ({_SELECT}) x",
        _params(ctx),
    )
    return Counts.model_validate(row)


async def get(ctx: WorkspaceContext, request_id: UUID) -> InformationRequest:
    row = await fetch_one(
        ctx.conn, _SELECT + " and q.id = %(id)s", {**_params(ctx), "id": request_id}
    )
    if row is None:
        raise AppError(404, "request_not_found", "This request was not found.")
    return InformationRequest.model_validate(row)


async def detail(ctx: WorkspaceContext, request_id: UUID) -> RequestDetail:
    found = await get(ctx, request_id)
    events = await fetch_all(
        ctx.conn,
        f"select v.*, case when v.user_id is not null then {_PERSON.format('u')} end"  # noqa: S608 - constants
        " as person_name, a.display_name as agent_name, f.name as document_name"
        " from app.information_events v left join app.users u on u.id = v.user_id"
        " left join app.agents a on a.id = v.agent_id left join app.documents f"
        " on f.id = v.document_id where v.tenant_id = %s and v.request_id = %s order by v.id",
        (ctx.tenant_id, request_id),
    )
    return RequestDetail(**found.model_dump(), events=[Event.model_validate(e) for e in events])


async def note(
    ctx: WorkspaceContext,
    request_id: UUID,
    kind: str,
    words: str = "",
    *,
    user_id: UUID | None = None,
    agent_id: UUID | None = None,
    document_id: UUID | None = None,
) -> None:
    """A line in the history. Lines are never changed."""
    await ctx.conn.execute(
        "insert into app.information_events (tenant_id, request_id, kind, text, user_id, agent_id,"
        " document_id) values (%s, %s, %s, %s, %s, %s, %s)",
        (ctx.tenant_id, request_id, kind, words[:2000], user_id, agent_id, document_id),
    )


# Asking -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class New:
    agent_id: UUID
    agent_name: str
    department_id: UUID | None
    requested_from: UUID
    title: str
    reason: str
    due_on: date
    today: date
    requirement_id: UUID | None = None
    period_key: str = ""
    frequency: str = "once"
    register_id: UUID | None = None
    record_id: UUID | None = None
    record_label: str = ""
    execution_id: UUID | None = None
    task_id: UUID | None = None
    waits: bool = False
    # A file that is there already. It is checked before anybody is asked.
    document_id: UUID | None = None


async def ask(ctx: WorkspaceContext, new: New) -> UUID | None:
    """Call with the company locked. None: this has been asked for already."""
    row = await fetch_one(
        ctx.conn,
        """
        with n as (update app.information_settings set last_number = last_number + 1
          where tenant_id = %(tenant)s returning last_number)
        insert into app.information_requests (tenant_id, number, agent_id, department_id,
          requested_from, title, reason, due_on, last_asked_on, requirement_id, period_key,
          frequency, register_id, record_id, record_label, execution_id, task_id, blocks,
          document_id, status)
        select %(tenant)s, n.last_number, %(agent_id)s, %(department_id)s, %(requested_from)s,
          %(title)s, %(reason)s, %(due_on)s, %(today)s, %(requirement_id)s, %(period_key)s,
          %(frequency)s, %(register_id)s, %(record_id)s, %(record_label)s, %(execution_id)s,
          %(task_id)s, %(waits)s, %(document_id)s,
          case when %(document_id)s::uuid is null then 'requested' else 'received' end from n
        on conflict do nothing returning id
        """,
        {**new.__dict__, "tenant": ctx.tenant_id, "title": new.title[:200]},
    )
    if row is None:
        return None
    request_id = UUID(str(row["id"]))
    if new.document_id:
        words = "This file was there already, so nobody was asked. It is checked first."
        await note(ctx, request_id, "found", words, document_id=new.document_id)
        return request_id
    await note(ctx, request_id, "requested", agent_id=new.agent_id, user_id=new.requested_from)
    await audit.record_system(
        ctx,
        "information_request.created",
        target_type="information_request",
        target_id=request_id,
        target_label=new.title[:200],
        details={"agent": new.agent_name},
    )
    return request_id


async def same_question(
    ctx: WorkspaceContext, agent_id: UUID, title: str, record_id: UUID | None
) -> UUID | None:
    """An open request of this AI employee for the same thing."""
    row = await fetch_one(
        ctx.conn,
        "select id from app.information_requests where tenant_id = %(tenant)s and closed_at is null"
        " and agent_id = %(agent)s and (lower(title) = lower(%(title)s) and"
        " record_id is not distinct from %(record)s::uuid or record_id = %(record)s::uuid)"
        " order by lower(title) = lower(%(title)s) desc, created_at limit 1",
        {"tenant": ctx.tenant_id, "agent": agent_id, "title": title[:200], "record": record_id},
    )
    return UUID(str(row["id"])) if row else None


# Answering --------------------------------------------------------------------------------


async def _lock(ctx: WorkspaceContext, request_id: UUID) -> InformationRequest:
    return await get(ctx, request_id)  # the company is locked, and with it every request


async def answer(ctx: WorkspaceContext, request_id: UUID, body: AnswerRequest) -> RequestDetail:
    ctx = await lock_workspace(ctx)
    before = await _lock(ctx, request_id)
    if before.status not in WAITING:
        raise AppError(409, "already_answered", "This request has been answered or closed.")
    if not before.can_answer:
        raise not_allowed()
    if body.document_id:
        ctx.require(Permission.DOCUMENTS_READ)
        given = await fetch_one(
            ctx.conn,
            "select origin, uploaded_by from app.documents where id = %s and tenant_id = %s",
            (body.document_id, ctx.tenant_id),
        )
        if given is None:
            raise AppError(422, "invalid_reference", "Choose a document of this company.")
        if before.requirement_id and given["uploaded_by"] == ctx.user_id:
            # Proof is kept, and only the department sees it.
            await ctx.conn.execute(
                "update app.documents set origin = 'library', delete_on = null,"
                " visibility = 'department', department_id = %s"
                " where id = %s and tenant_id = %s and origin = 'task'",
                (before.department_id, body.document_id, ctx.tenant_id),
            )
    await ctx.conn.execute(
        "update app.information_requests set status = %(status)s, document_id = %(document)s,"
        " note = %(note)s, answered_by = %(user)s, answered_at = now(), result = null,"
        " checking_since = null, closed_at = case when %(document)s::uuid is null then now() end"
        " where id = %(id)s and tenant_id = %(tenant)s",
        {
            "status": "received" if body.document_id else "never_provided",
            "document": body.document_id,
            "note": body.note,
            "user": ctx.user_id,
            "id": request_id,
            "tenant": ctx.tenant_id,
        },
    )
    kind = "given" if body.document_id else "not_available"
    await note(ctx, request_id, kind, body.note, user_id=ctx.user_id, document_id=body.document_id)
    await _audit(ctx, before, "answered", {"given": bool(body.document_id)})
    return await detail(ctx, request_id)


async def review(ctx: WorkspaceContext, request_id: UUID, body: Review) -> RequestDetail:
    ctx = await lock_workspace(ctx)
    before = await _lock(ctx, request_id)
    if not before.can_review:
        if before.document_id and before.answered_by_name and not ctx.is_owner:
            raise not_allowed("Somebody else has to check a file that you gave.")
        raise not_allowed()
    if before.status == "verified" and body.decision == "verify":
        raise AppError(409, "already_verified", "This has been verified already.")
    name = await _my_name(ctx)
    verdicts: dict[str, Literal["good", "incomplete", "wrong"]] = {
        "verify": "good",
        "incomplete": "incomplete",
        "reject": "wrong",
    }
    result = Result(
        by="person",
        by_name=name,
        verdict=verdicts[body.decision],
        reason=body.note,
        checks=before.result.checks if before.result else [],
        document_id=before.document_id,
        document_name=before.document_name or "",
        valid_until=body.valid_until,
        checked_at=await _now(ctx),
    )
    await conclude(ctx, before, result, person=True)
    await _audit(ctx, before, "reviewed", {"decision": body.decision})
    return await detail(ctx, request_id)


async def cancel(ctx: WorkspaceContext, request_id: UUID, body: CancelRequest) -> RequestDetail:
    ctx = await lock_workspace(ctx)
    before = await _lock(ctx, request_id)
    if not before.can_manage:
        raise not_allowed()
    if before.closed_at:
        raise AppError(409, "already_closed", "This request is closed.")
    await close(ctx, request_id, body.note, user_id=ctx.user_id)
    await _audit(ctx, before, "cancelled")
    return await detail(ctx, request_id)


async def close(
    ctx: WorkspaceContext, request_id: UUID, why: str, user_id: UUID | None = None
) -> None:
    await ctx.conn.execute(
        "update app.information_requests set status = 'cancelled', closed_at = now(), note = %s"
        " where id = %s and tenant_id = %s",
        (why[:1000], request_id, ctx.tenant_id),
    )
    await note(ctx, request_id, "cancelled", why, user_id=user_id)


async def reassign(ctx: WorkspaceContext, request_id: UUID, body: Reassign) -> RequestDetail:
    """Somebody else gives it, or there is more time."""
    ctx = await lock_workspace(ctx)
    before = await _lock(ctx, request_id)
    if not before.can_manage:
        raise not_allowed()
    if before.status not in WAITING:
        raise AppError(409, "already_answered", "This request has been answered or closed.")
    member = await fetch_one(
        ctx.conn,
        "select m.user_id, (now() at time zone c.timezone)::date as today from app.memberships m"
        " join app.company_settings c on c.tenant_id = m.tenant_id"
        " where m.id = %s and m.tenant_id = %s and m.status = 'active'",
        (body.member_id, ctx.tenant_id),
    )
    if member is None:
        raise AppError(422, "invalid_reference", "Choose an active member of this company.")
    if body.due_on < member["today"]:
        raise AppError(422, "past_date", "Choose a day that hasn't passed.")
    await ctx.conn.execute(
        "update app.information_requests set requested_from = %s, due_on = %s, last_asked_on = %s,"
        " reminders = 0, escalations = 0, escalated_to = null, escalated_on = null,"
        " status = case when status = 'overdue' then 'requested' else status end"
        " where id = %s and tenant_id = %s",
        (member["user_id"], body.due_on, member["today"], request_id, ctx.tenant_id),
    )
    until = f"Due on {body.due_on.isoformat()}"
    await note(ctx, request_id, "reassigned", until, user_id=member["user_id"])
    if member["user_id"] != ctx.user_id:
        await tell(ctx, member["user_id"], "information_needed", before.title, request_id)
    await _audit(ctx, before, "reassigned")
    return await detail(ctx, request_id)


# What comes of a check --------------------------------------------------------------------


async def conclude(
    ctx: WorkspaceContext, request: InformationRequest, result: Result, *, person: bool = False
) -> None:
    """Call with the company locked. `person`: somebody decided, not the AI employee."""
    status: Status = {
        "good": "verified",
        "incomplete": "incomplete",
        "wrong": "rejected",
        "outdated": "outdated",
        "unsure": "requires_verification",
    }[result.verdict]  # type: ignore[assignment]
    found_here = request.answered_by_name is None
    if found_here and not person and status in WAITING:
        await _ask_after_all(ctx, request, result)
        return
    closed = status == "verified"
    until = result.valid_until
    if closed and until is None and (days := await _stays_valid(ctx, request)):
        until = result.checked_at.date() + timedelta(days=days)
    await ctx.conn.execute(
        "update app.information_requests set status = %(status)s, result = %(result)s,"
        " valid_until = %(until)s, verified_by = %(by)s, checking_since = null,"
        " closed_at = case when %(closed)s then now() end,"
        " last_asked_on = (select (now() at time zone c.timezone)::date from app.company_settings c"
        "   where c.tenant_id = %(tenant)s) where id = %(id)s and tenant_id = %(tenant)s",
        {
            "status": status,
            "result": Jsonb(result.model_dump(mode="json")),
            "until": until if closed else None,
            "by": ctx.user_id if person and closed else None,
            "closed": closed,
            "id": request.id,
            "tenant": ctx.tenant_id,
        },
    )
    await note(
        ctx,
        request.id,
        "verified" if closed else "checked",
        result.reason or ("The entries are there." if closed else ""),
        user_id=ctx.user_id if person else None,
        agent_id=request.agent_id if result.by == "ai" else None,
        document_id=request.document_id,
    )
    if closed:
        await _change_record(ctx, request, person=person)
    elif status == "requires_verification":
        for user_id in await reviewers(ctx, request.id):
            await tell(ctx, user_id, "information_to_check", request.title, request.id)
    else:
        row = await _people(ctx, request.id)
        await tell(
            ctx, row["answered_by"] or row["requested_from"], "information_back",
            request.title, request.id,
        )  # fmt: skip


async def _ask_after_all(
    ctx: WorkspaceContext, request: InformationRequest, result: Result
) -> None:
    """The file that was there isn't the right one."""
    await ctx.conn.execute(
        "update app.information_requests set status = 'requested', document_id = null,"
        " result = %s, checking_since = null where id = %s and tenant_id = %s",
        (Jsonb(result.model_dump(mode="json")), request.id, ctx.tenant_id),
    )
    await note(ctx, request.id, "checked", result.reason, document_id=request.document_id)
    row = await _people(ctx, request.id)
    await note(
        ctx, request.id, "requested", agent_id=request.agent_id, user_id=row["requested_from"]
    )
    await tell(ctx, row["requested_from"], "information_needed", request.title, request.id)


async def _stays_valid(ctx: WorkspaceContext, request: InformationRequest) -> int | None:
    """Only what always has to be there gets old."""
    if request.requirement_id is None:
        return None
    row = await fetch_one(
        ctx.conn,
        "select kind, frequency, every_days from app.information_requirements"
        " where id = %s and tenant_id = %s",
        (request.requirement_id, ctx.tenant_id),
    )
    if row is None or row["kind"] != "standing":
        return None
    return row["every_days"] or LENGTH[row["frequency"]]


async def _change_record(
    ctx: WorkspaceContext, request: InformationRequest, *, person: bool
) -> None:
    """Writes the result into the entry, if whoever verified it may do that. Otherwise a person
    has to confirm the change."""
    if not request.record_change_text or request.record_change == "done":
        return
    if person and await _write(ctx, request):
        return
    if not person and await _agent_may_write(ctx, request.agent_id):
        acting = replace(ctx, agent=ActingAgent(request.agent_id, request.agent_name))
        if await _write(acting, request):
            return
    await ctx.conn.execute(
        "update app.information_requests set record_change = 'proposed'"
        " where id = %s and tenant_id = %s",
        (request.id, ctx.tenant_id),
    )
    await note(ctx, request.id, "record_proposed", request.record_change_text)
    for user_id in await reviewers(ctx, request.id):
        title = f"Confirm a change for: {request.title}"
        await tell(ctx, user_id, "information_to_check", title, request.id)


async def _agent_may_write(ctx: WorkspaceContext, agent_id: UUID) -> bool:
    """The same limits as in its work, looked up at this moment."""
    agent = await agents.get(ctx, agent_id)
    act = ACTS["records.save"]
    return (
        agent.status == "active"
        and "records.save" in agent.limits.tools
        and agent.limits.level(act.action_type, "records.save") == "controlled_autonomous"
        and ACTION_TYPES[act.action_type].category not in agent.approval_categories
    )


async def _write(ctx: WorkspaceContext, request: InformationRequest) -> bool:
    need = await fetch_one(
        ctx.conn,
        "select update_field, update_value from app.information_requirements"
        " where id = %s and tenant_id = %s",
        (request.requirement_id, ctx.tenant_id),
    )
    if need is None or request.register_id is None or request.record_id is None:
        return False
    try:
        async with ctx.conn.transaction():
            ctx.require(Permission.RECORDS_WRITE)
            entry = await records.get(ctx, request.register_id, request.record_id)
            await records.update(
                ctx,
                request.register_id,
                request.record_id,
                records.ChangeRecord(
                    title=entry.title,
                    values={need["update_field"]: need["update_value"]},
                    version=entry.version,
                ),
            )
    except AppError:
        return False
    await ctx.conn.execute(
        "update app.information_requests set record_change = 'done'"
        " where id = %s and tenant_id = %s",
        (request.id, ctx.tenant_id),
    )
    await note(
        ctx,
        request.id,
        "record_updated",
        request.record_change_text,
        user_id=None if ctx.agent else ctx.user_id,
        agent_id=ctx.agent.id if ctx.agent else None,
    )
    return True


async def confirm_record(ctx: WorkspaceContext, request_id: UUID) -> RequestDetail:
    ctx = await lock_workspace(ctx, Permission.RECORDS_WRITE)
    before = await _lock(ctx, request_id)
    if before.status != "verified" or before.record_change != "proposed":
        raise AppError(409, "nothing_to_confirm", "There is no change to confirm.")
    if not await _write(ctx, before):
        raise AppError(409, "not_changed", "The entry can't be changed like this any more.")
    await _audit(ctx, before, "record_confirmed")
    return await detail(ctx, request_id)


# People -----------------------------------------------------------------------------------


async def _people(ctx: WorkspaceContext, request_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn,
        "select q.requested_from, q.answered_by, q.escalated_to, m.user_id as supervisor,"
        " app.report_recipient(q.tenant_id) as ceo from app.information_requests q"
        " left join app.departments d on d.id = q.department_id"
        " left join app.memberships m on m.id = d.manager_member_id and m.status = 'active'"
        " where q.id = %s and q.tenant_id = %s",
        (request_id, ctx.tenant_id),
    )
    assert row is not None  # noqa: S101 - requests are never deleted
    return dict(row)


async def reviewers(ctx: WorkspaceContext, request_id: UUID) -> set[UUID]:
    """The department's manager, unless it is their own file. Then the person above."""
    row = await _people(ctx, request_id)
    first = row["supervisor"]
    chosen = first if first and first != row["answered_by"] else row["ceo"]
    return {chosen} if chosen else set()


async def tell(
    ctx: WorkspaceContext, user_id: UUID, kind: NoticeKind, title: str, request_id: UUID
) -> None:
    starts = {
        "information_needed": "Needed from you: ",
        "information_reminder": "Still needed: ",
        "information_escalated": "Overdue and passed on to you: ",
        "information_to_check": "" if title.startswith("Confirm") else "Please check: ",
        "information_back": "Please look at it again: ",
    }
    await notify(ctx, user_id, kind, starts[kind] + title, information_request_id=request_id)


async def _my_name(ctx: WorkspaceContext) -> str:
    row = await fetch_one(
        ctx.conn,
        f"select {_PERSON.format('u')} as name from app.users u where u.id = %s",  # noqa: S608 - a constant
        (ctx.user_id,),
    )
    return str(row["name"]) if row else "Former member"


async def _now(ctx: WorkspaceContext) -> datetime:
    row = await fetch_one(ctx.conn, "select now() as now")
    assert row is not None  # noqa: S101 - a select without a table returns a row
    now: datetime = row["now"]
    return now


async def _audit(
    ctx: WorkspaceContext,
    about: InformationRequest,
    action: str,
    details: dict[str, Any] | None = None,
) -> None:
    await audit.record(
        ctx,
        f"information_request.{action}",
        target_type="information_request",
        target_id=about.id,
        target_label=about.title,
        details=details,
    )


# For work in progress ---------------------------------------------------------------------


async def received(ctx: WorkspaceContext, task_id: UUID, agent_id: UUID) -> list[UUID]:
    """Verified files that this AI employee asked for in this task."""
    rows = await fetch_all(
        ctx.conn,
        "select distinct q.document_id from app.information_requests q"
        " join app.documents d on d.id = q.document_id where q.tenant_id = %(tenant)s"
        " and q.agent_id = %(agent)s and q.status = 'verified'"
        " and (q.task_id = %(task)s or exists ("
        "   select from app.tool_calls c join app.executions e on e.id = c.execution_id"
        "   where c.tenant_id = q.tenant_id and c.document_request_id = q.id"
        "   and e.task_id = %(task)s))",
        {"tenant": ctx.tenant_id, "agent": agent_id, "task": task_id},
    )
    return [row["document_id"] for row in rows]
