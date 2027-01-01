"""What each department's AI employee needs to have, how often, and who gives it.

Everything here is the company's own choice. Looking for gaps and asking people is done in
imboni.modules.information."""

from datetime import date
from typing import Annotated, Any, Self
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.records import service as records
from imboni.modules.records.service import Added
from imboni.modules.requirements.defaults import REQUIREMENTS, Frequency, Kind, Use
from imboni.modules.workforce import departments

MOST = 500
Days = Annotated[int, Field(ge=1, le=90)]


class Rules(BaseModel):
    """What a file has to pass before it can count as verified. Imboni checks these by itself,
    whatever a model says."""

    # Each of these has to stand in the file.
    words: Annotated[list[Annotated[str, text(80, 2)]], Field(max_length=10)] = []
    # Fields of the entry whose values have to stand in the file, such as the amount.
    matches: Annotated[list[str], Field(max_length=10)] = []
    # A person decides, whatever the checks say.
    person: bool = False


class Chase(BaseModel):
    """How people are reminded, and when somebody else hears about it."""

    due_days: Days = 3
    remind_every_days: Annotated[int, Field(ge=1, le=30)] | None = 1
    # Days after the due date. None: nobody else is told.
    escalate_after_days: Days | None = 2
    escalate_to: Annotated[str, Field(pattern="^(supervisor|ceo)$")] = "supervisor"


class SaveRequirement(Chase):
    department_id: UUID
    # None: the AI employee that leads the department.
    agent_id: UUID | None = None
    title: Annotated[str, text(120, 2)]
    reason: Annotated[str, text(1000)] = ""
    kind: Kind
    register_id: UUID | None = None
    register_use: Use | None = None
    only_field: str | None = None
    only_value: Annotated[str, text(200)] | None = None
    frequency: Frequency
    every_days: Annotated[int, Field(ge=1, le=1000)] | None = None
    # None: the department's manager, or else the person the reports are for.
    responsible_member_id: UUID | None = None
    rules: Rules = Rules()
    # Written into the entry once its file is verified.
    update_field: str | None = None
    update_value: Annotated[str, text(200)] | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def _whole(self) -> Self:
        if (self.kind == "record") != (self.frequency == "event"):
            raise ValueError("Only a file for each entry of a list is asked for when it happens")
        if (self.frequency == "custom") != (self.every_days is not None):
            raise ValueError("Say after how many days")
        if self.kind == "record":
            self.register_use = None
            if self.register_id is None:
                raise ValueError("Choose the list")
        elif self.only_field or self.update_field or self.rules.matches:
            raise ValueError("Only a file for an entry can be compared with that entry")
        if self.kind == "standing":
            self.register_id = self.register_use = None
        if (self.register_id is None or self.kind == "record") != (self.register_use is None):
            raise ValueError("Say what the list is for")
        for field, value in (
            (self.only_field, self.only_value),
            (self.update_field, self.update_value),
        ):
            if bool(field) != bool(value):
                raise ValueError("Choose a field and its value")
        return self


class Requirement(SaveRequirement):
    id: UUID
    department_name: str
    # Who asks. None: no active AI employee can, so nobody is asked.
    asks_id: UUID | None
    asks_name: str | None
    agent_name: str | None
    register_name: str | None
    responsible_name: str | None
    is_default: bool
    open_requests: int
    verified_requests: int
    can_edit: bool


class SaveInformationSettings(Chase):
    enabled: bool
    most_per_day: Annotated[int, Field(ge=1, le=100)]


class InformationSettings(SaveInformationSettings):
    # The last day on which everything was gone through.
    looked_on: date
    # Somebody asked for it, and it hasn't happened yet.
    looking: bool


# The AI employee that asks: the one chosen, the one made for it, or whoever leads the department.
ASKS = """
    left join lateral (
      select a.id, a.display_name from app.agents a
        left join app.agents up on up.id = a.manager_agent_id and up.department_id = a.department_id
          and up.status = 'active' and up.template_code is distinct from 'chief'
      where a.tenant_id = q.tenant_id and a.status = 'active'
        and case when q.agent_id is not null then a.id = q.agent_id
          else a.department_id = q.department_id and a.template_code is distinct from 'chief' end
      order by a.template_code is not distinct from q.agent_template desc, up.id is not null,
        a.template_code is null, a.created_at, a.id limit 1) g on true
"""
_SELECT = f"""
    select q.*, d.name as department_name, g.id as asks_id, g.display_name as asks_name,
      chosen.display_name as agent_name, l.name as register_name,
      coalesce(nullif(u.full_name, ''), u.email) as responsible_name,
      q.template_code is not null as is_default, n.open_requests, n.verified_requests
    from app.information_requirements q
      join app.departments d on d.id = q.department_id {ASKS}
      left join app.agents chosen on chosen.id = q.agent_id
      left join app.registers l on l.id = q.register_id
      left join app.memberships m on m.id = q.responsible_member_id
      left join app.users u on u.id = m.user_id
      cross join lateral (
        select count(*) filter (where i.closed_at is null) as open_requests,
          count(*) filter (where i.status = 'verified') as verified_requests
        from app.information_requests i
        where i.tenant_id = q.tenant_id and i.requirement_id = q.id) n
    where q.tenant_id = %(tenant)s
"""  # noqa: S608 - constants


def _requirement(ctx: WorkspaceContext, row: dict[str, Any]) -> Requirement:
    can_edit = ctx.can_in(Permission.AGENTS_MANAGE, row["department_id"])
    return Requirement.model_validate({**row, "can_edit": can_edit})


async def search(ctx: WorkspaceContext, department_id: UUID | None = None) -> list[Requirement]:
    rows = await fetch_all(
        ctx.conn,
        _SELECT + " and (%(department)s::uuid is null or q.department_id = %(department)s)"
        " order by lower(d.name), q.agent_template nulls first, lower(q.title), q.id",
        {"tenant": ctx.tenant_id, "department": department_id},
    )
    return [_requirement(ctx, dict(row)) for row in rows]


async def get(ctx: WorkspaceContext, requirement_id: UUID) -> Requirement:
    row = await fetch_one(
        ctx.conn, _SELECT + " and q.id = %(id)s", {"tenant": ctx.tenant_id, "id": requirement_id}
    )
    if row is None:
        raise AppError(404, "requirement_not_found", "This requirement was not found.")
    return _requirement(ctx, dict(row))


async def _check(ctx: WorkspaceContext, body: SaveRequirement) -> None:
    ctx.require_in(Permission.AGENTS_MANAGE, body.department_id)
    await departments.require_open(ctx, body.department_id)
    for who, query in (
        (body.agent_id, "select 1 from app.agents where id = %s and tenant_id = %s"),
        (
            body.responsible_member_id,
            "select 1 from app.memberships where id = %s and tenant_id = %s and status = 'active'",
        ),
    ):
        if who and await fetch_one(ctx.conn, query, (who, ctx.tenant_id)) is None:
            raise AppError(422, "invalid_reference", "Choose someone of this company.")
    if body.register_id is None:
        return
    try:
        register = await records.get_register(ctx, body.register_id)
    except AppError as exc:
        raise AppError(422, "invalid_reference", "Choose a list of this company.") from exc
    fields = {field.key: field for field in register.fields}
    named = [body.only_field, body.update_field, *body.rules.matches]
    if unknown := [key for key in named if key and key not in fields]:
        raise AppError(422, "invalid_value", f"{register.name} has no field “{unknown[0][:60]}”.")
    for key, value in ((body.only_field, body.only_value), (body.update_field, body.update_value)):
        if key and fields[key].kind == "choice" and value not in fields[key].options:
            raise AppError(422, "invalid_value", f"“{fields[key].name}” can't be “{value}”.")
    if body.update_field and fields[body.update_field].kind not in ("choice", "text"):
        raise AppError(422, "invalid_value", "Only a text or a choice can be filled in by itself.")


def _values(body: SaveRequirement) -> dict[str, Any]:
    return {**body.model_dump(), "rules": Jsonb(body.rules.model_dump())}


async def _insert(
    ctx: WorkspaceContext,
    body: SaveRequirement,
    template: str | None = None,
    agent_template: str | None = None,
) -> UUID:
    values = {**_values(body), "template_code": template, "agent_template": agent_template}
    names = ", ".join(values)
    row = await fetch_one(
        ctx.conn,
        f"insert into app.information_requirements (tenant_id, {names}) values (%(tenant)s, "  # noqa: S608 - names of our own model
        + ", ".join(f"%({name})s" for name in values)
        + ") returning id",
        {**values, "tenant": ctx.tenant_id},
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    return UUID(str(row["id"]))


async def create(ctx: WorkspaceContext, body: SaveRequirement) -> Requirement:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    await _check(ctx, body)
    count = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.information_requirements where tenant_id = %s",
        (ctx.tenant_id,),
    )
    if count and count["n"] >= MOST:
        raise AppError(409, "too_many", f"A company can keep {MOST} requirements.")
    saved = await get(ctx, await _insert(ctx, body))
    await _note(ctx, "requirement.created", saved)
    return saved


async def update(ctx: WorkspaceContext, requirement_id: UUID, body: SaveRequirement) -> Requirement:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    before = await get(ctx, requirement_id)
    if not before.can_edit:
        raise not_allowed()
    await _check(ctx, body)
    if (body.kind, body.register_id) != (before.kind, before.register_id) and (
        before.open_requests or before.verified_requests
    ):
        # Its requests would no longer mean what they say.
        raise AppError(
            409, "in_use", "People have been asked for this. Turn it off and add a new one."
        )
    values = _values(body)
    assign = ", ".join(f"{name} = %({name})s" for name in values)
    await ctx.conn.execute(
        f"update app.information_requirements set {assign},"  # noqa: S608 - names of our own model
        # What lies before a new start isn't asked for.
        " counts_from = case when (%(enabled)s and not enabled) or frequency <> %(frequency)s"
        " or every_days is distinct from %(every_days)s then now() else counts_from end"
        " where id = %(id)s and tenant_id = %(tenant)s",
        {**values, "id": requirement_id, "tenant": ctx.tenant_id},
    )
    after = await get(ctx, requirement_id)
    if changes := audit.changes(before, after, tuple(SaveRequirement.model_fields)):
        await _note(ctx, "requirement.updated", after, changes)
    return after


async def add_defaults(ctx: WorkspaceContext) -> Added:
    """The usual needs of the default departments that are open here. Changes nothing else."""
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    places = {
        row["template_code"]: row["id"]
        for row in await fetch_all(
            ctx.conn,
            "select id, template_code from app.departments where tenant_id = %s"
            " and template_code is not null and status = 'active'",
            (ctx.tenant_id,),
        )
    }
    lists = {
        row["template_code"]: row
        for row in await fetch_all(
            ctx.conn,
            "select id, template_code, fields from app.registers where tenant_id = %s"
            " and template_code is not null",
            (ctx.tenant_id,),
        )
    }
    kept = {
        row["template_code"]
        for row in await fetch_all(
            ctx.conn,
            "select template_code from app.information_requirements where tenant_id = %s",
            (ctx.tenant_id,),
        )
    }
    added = 0
    for need in REQUIREMENTS:
        place = places.get(need.department)
        if place is None or need.code in kept or not ctx.can_in(Permission.AGENTS_MANAGE, place):
            continue
        register = lists.get(need.register) if need.register else None
        if need.register:
            fields = {f["key"] for f in register["fields"]} if register else set()
            wanted = {*need.matches, *(pair[0] for pair in (need.only, need.update) if pair)}
            if register is None or not wanted <= fields:
                continue  # the company keeps other lists
        body = SaveRequirement(
            department_id=place,
            title=need.title,
            reason=need.reason,
            kind=need.kind,
            register_id=register["id"] if register else None,
            register_use=need.use,
            only_field=need.only and need.only[0],
            only_value=need.only and need.only[1],
            frequency=need.frequency,
            rules=Rules(words=list(need.words), matches=list(need.matches), person=need.person),
            update_field=need.update and need.update[0],
            update_value=need.update and need.update[1],
        )
        await _insert(ctx, body, need.code, need.agent)
        added += 1
    if added:
        await audit.record(
            ctx,
            "requirement.defaults_added",
            target_type="requirement",
            target_id=ctx.tenant_id,
            target_label=f"{added} usual requirements",
        )
    return Added(added=added)


# Settings ---------------------------------------------------------------------------------


async def get_settings(ctx: WorkspaceContext) -> InformationSettings:
    row = await fetch_one(
        ctx.conn,
        "select *, look_now as looking from app.information_settings where tenant_id = %s",
        (ctx.tenant_id,),
    )
    return InformationSettings.model_validate(row)


async def save_settings(
    ctx: WorkspaceContext, body: SaveInformationSettings
) -> InformationSettings:
    ctx = await lock_workspace(ctx, Permission.AI_MANAGE)
    before = await get_settings(ctx)
    values = body.model_dump()
    assign = ", ".join(f"{name} = %({name})s" for name in values)
    await ctx.conn.execute(
        f"update app.information_settings set {assign} where tenant_id = %(tenant)s",  # noqa: S608 - names of our own model
        {**values, "tenant": ctx.tenant_id},
    )
    after = await get_settings(ctx)
    if changes := audit.changes(before, after, tuple(SaveInformationSettings.model_fields)):
        await audit.record(
            ctx,
            "information_settings.updated",
            target_type="information_settings",
            target_id=ctx.tenant_id,
            target_label="Information requests",
            details=changes,
        )
    return after


async def look_now(ctx: WorkspaceContext) -> InformationSettings:
    """Go through everything now instead of on the next working morning."""
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    if not (await get_settings(ctx)).enabled:
        raise AppError(409, "turned_off", "Asking for missing information is turned off.")
    await ctx.conn.execute(
        "update app.information_settings set look_now = true, check_at = now()"
        " where tenant_id = %s",
        (ctx.tenant_id,),
    )
    return await get_settings(ctx)


async def _note(
    ctx: WorkspaceContext, action: str, about: Requirement, details: dict[str, Any] | None = None
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="requirement",
        target_id=about.id,
        target_label=about.title,
        details=details,
    )
