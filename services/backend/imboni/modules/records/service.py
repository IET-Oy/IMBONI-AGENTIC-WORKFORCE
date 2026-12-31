"""Lists that departments keep: invoices, leads, assets and whatever else a company sets up.

A list belongs to one department. Row level security decides who sees it: the department, people
who manage all records, or everyone who may see records if the list is shared with the company."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, BaseModel
from pydantic import Field as Limits

from imboni.core.context import WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.records.defaults import REGISTERS
from imboni.modules.records.fields import Field, check
from imboni.modules.workforce import departments

MOST_REGISTERS = 200
MOST_RECORDS = 50_000


def _distinct(fields: list[Field]) -> list[Field]:
    keys = [field.key for field in fields]
    names = [field.name.lower() for field in fields]
    if len(set(keys)) != len(keys) or len(set(names)) != len(names):
        raise ValueError("Give every field a name of its own")
    return fields


class SaveRegister(BaseModel):
    name: Annotated[str, text(80, 2)]
    description: Annotated[str, text(500)] = ""
    department_id: UUID
    visibility: Literal["department", "company"] = "department"
    fields: Annotated[list[Field], Limits(min_length=1, max_length=30), AfterValidator(_distinct)]


class Register(SaveRegister):
    id: UUID
    department_name: str
    records: int
    # This person may add and change records here.
    can_write: bool
    # This person may change the list itself and delete records.
    can_manage: bool


class SaveRecord(BaseModel):
    title: Annotated[str, text(200, 1)]
    # By the key of the field. What isn't sent stays as it is, null takes a value away.
    values: Annotated[dict[str, str | float | None], Limits(max_length=30)] = {}


class ChangeRecord(SaveRecord):
    # The version that was open, so nobody undoes someone else's change without knowing.
    version: int


class Record(BaseModel):
    id: UUID
    register_id: UUID
    title: str
    values: dict[str, str | float]
    version: int
    created_by_name: str
    updated_by_name: str
    created_at: datetime
    updated_at: datetime


class Added(BaseModel):
    added: int


_REGISTER = """
    select r.id, r.name, r.description, r.department_id, d.name as department_name, r.visibility,
      r.fields, (select count(*) from app.records x
        where x.tenant_id = r.tenant_id and x.register_id = r.id) as records
    from app.registers r join app.departments d on d.id = r.department_id
    where r.tenant_id = %(tenant)s
"""
_NAME = (
    "coalesce({0}a.display_name || ' (AI) for ', '')"
    " || coalesce(nullif({0}u.full_name, ''), {0}u.email)"
)
_RECORD = f"""
    select x.id, x.register_id, x.title, x.field_values as values, x.version,
      {_NAME.format("c")} as created_by_name, {_NAME.format("m")} as updated_by_name,
      x.created_at, x.updated_at
    from app.records x
      join app.users cu on cu.id = x.created_by
      left join app.agents ca on ca.id = x.created_by_agent_id
      join app.users mu on mu.id = x.updated_by
      left join app.agents ma on ma.id = x.updated_by_agent_id
    where x.tenant_id = %(tenant)s
"""  # noqa: S608 - made of constants


def _register(ctx: WorkspaceContext, row: dict[str, Any]) -> Register:
    place = row["department_id"]
    return Register.model_validate(
        {
            **row,
            "can_write": ctx.can_in(Permission.RECORDS_WRITE, place),
            "can_manage": ctx.can_in(Permission.RECORDS_MANAGE, place),
        }
    )


async def list_registers(ctx: WorkspaceContext) -> list[Register]:
    rows = await fetch_all(
        ctx.conn, _REGISTER + " order by d.name, r.name, r.id", {"tenant": ctx.tenant_id}
    )
    return [_register(ctx, dict(row)) for row in rows]


async def get_register(ctx: WorkspaceContext, register_id: UUID) -> Register:
    row = await fetch_one(
        ctx.conn, _REGISTER + " and r.id = %(id)s", {"tenant": ctx.tenant_id, "id": register_id}
    )
    if row is None:
        raise AppError(404, "register_not_found", "These records were not found.")
    return _register(ctx, dict(row))


async def _insert(
    ctx: WorkspaceContext, body: SaveRegister, template_code: str | None = None
) -> UUID:
    try:
        async with ctx.conn.transaction():
            row = await fetch_one(
                ctx.conn,
                "insert into app.registers (tenant_id, department_id, template_code, name,"
                " description, visibility, fields, created_by)"
                " values (%s, %s, %s, %s, %s, %s, %s, %s) returning id",
                (
                    ctx.tenant_id,
                    body.department_id,
                    template_code,
                    body.name,
                    body.description,
                    body.visibility,
                    Jsonb([field.model_dump() for field in body.fields]),
                    ctx.user_id,
                ),
            )
    except UniqueViolation as exc:
        message = "This department already keeps records with this name."
        raise AppError(409, "name_taken", message) from exc
    assert row is not None  # noqa: S101 - insert returning always returns a row
    return UUID(str(row["id"]))


async def create_register(ctx: WorkspaceContext, body: SaveRegister) -> Register:
    ctx = await lock_workspace(ctx, Permission.RECORDS_MANAGE)
    ctx.require_in(Permission.RECORDS_MANAGE, body.department_id)
    await departments.require_open(ctx, body.department_id)
    count = await fetch_one(
        ctx.conn, "select count(*) as n from app.registers where tenant_id = %s", (ctx.tenant_id,)
    )
    if count and count["n"] >= MOST_REGISTERS:
        raise AppError(409, "too_many", f"A company can keep {MOST_REGISTERS} kinds of records.")
    register_id = await _insert(ctx, body)
    await _note(ctx, "register.created", register_id, body.name)
    return await get_register(ctx, register_id)


async def update_register(ctx: WorkspaceContext, register_id: UUID, body: SaveRegister) -> Register:
    ctx = await lock_workspace(ctx, Permission.RECORDS_MANAGE)
    before = await get_register(ctx, register_id)
    if not before.can_manage:
        raise not_allowed()
    if body.department_id != before.department_id:
        ctx.require_in(Permission.RECORDS_MANAGE, body.department_id)
        await departments.require_open(ctx, body.department_id)
    kinds = {field.key: field.kind for field in before.fields}
    if changed := [f for f in body.fields if kinds.get(f.key, f.kind) != f.kind]:
        # Saved values would no longer fit.
        message = f"“{changed[0].name}” can't become another kind of field. Add a new one."
        raise AppError(422, "field_kind", message)
    try:
        async with ctx.conn.transaction():
            await ctx.conn.execute(
                "update app.registers set name = %s, description = %s, department_id = %s,"
                " visibility = %s, fields = %s where id = %s and tenant_id = %s",
                (
                    body.name,
                    body.description,
                    body.department_id,
                    body.visibility,
                    Jsonb([field.model_dump() for field in body.fields]),
                    register_id,
                    ctx.tenant_id,
                ),
            )
    except UniqueViolation as exc:
        message = "This department already keeps records with this name."
        raise AppError(409, "name_taken", message) from exc
    after = await get_register(ctx, register_id)
    changes = audit.changes(before, after, ("name", "description", "department_name", "visibility"))
    if before.fields != after.fields:
        changes["fields"] = [field.name for field in after.fields]
    if changes:
        await _note(ctx, "register.updated", register_id, after.name, changes)
    return after


async def delete_register(ctx: WorkspaceContext, register_id: UUID) -> None:
    ctx = await lock_workspace(ctx, Permission.RECORDS_MANAGE)
    register = await get_register(ctx, register_id)
    if not register.can_manage:
        raise not_allowed()
    if register.records:
        raise AppError(409, "not_empty", "Delete its records first.")
    await ctx.conn.execute(
        "delete from app.registers where id = %s and tenant_id = %s", (register_id, ctx.tenant_id)
    )
    await _note(ctx, "register.deleted", register_id, register.name)


async def add_defaults(ctx: WorkspaceContext) -> Added:
    """The usual records for the default departments that are open here. Changes nothing else."""
    ctx = await lock_workspace(ctx, Permission.RECORDS_MANAGE)
    rows = await fetch_all(
        ctx.conn,
        "select id, template_code from app.departments where tenant_id = %s"
        " and template_code is not null and status = 'active'",
        (ctx.tenant_id,),
    )
    places = {row["template_code"]: row["id"] for row in rows}
    kept = await fetch_all(
        ctx.conn,
        "select template_code, department_id, lower(name) as name from app.registers"
        " where tenant_id = %s",
        (ctx.tenant_id,),
    )
    codes = {row["template_code"] for row in kept}
    names = {(row["department_id"], row["name"]) for row in kept}
    added = 0
    for default in REGISTERS:
        place = places.get(default.department)
        if place is None or default.code in codes or (place, default.name.lower()) in names:
            continue
        if not ctx.can_in(Permission.RECORDS_MANAGE, place):
            continue
        body = SaveRegister(
            name=default.name,
            description=default.description,
            department_id=place,
            visibility="company" if default.shared else "department",
            fields=list(default.fields),
        )
        await _insert(ctx, body, default.code)
        added += 1
    if added:
        await _note(ctx, "register.defaults_added", ctx.tenant_id, f"{added} default lists")
    return Added(added=added)


# Records ----------------------------------------------------------------------------------


async def search(
    ctx: WorkspaceContext, register_id: UUID, paging: PageParams, query: str | None
) -> Page[Record]:
    await get_register(ctx, register_id)
    return await paginate(
        ctx.conn,
        Record,
        _RECORD
        + " and x.register_id = %(register)s and (%(query)s::text is null or strpos(lower(x.title"
        " || ' ' || (select coalesce(string_agg(v.value, ' '), '') from"
        " jsonb_each_text(x.field_values) v)), lower(%(query)s)) > 0)",
        {"tenant": ctx.tenant_id, "register": register_id, "query": query},
        order="updated_at desc, id",
        paging=paging,
    )


async def get(ctx: WorkspaceContext, register_id: UUID, record_id: UUID) -> Record:
    row = await fetch_one(
        ctx.conn,
        _RECORD + " and x.id = %(id)s and x.register_id = %(register)s",
        {"tenant": ctx.tenant_id, "id": record_id, "register": register_id},
    )
    if row is None:
        raise AppError(404, "record_not_found", "This record was not found.")
    return Record.model_validate(row)


async def _writable(ctx: WorkspaceContext, register_id: UUID) -> Register:
    # One change at a time, so that the fields can't change underneath.
    await ctx.conn.execute(
        "select 1 from app.registers where id = %s and tenant_id = %s for share",
        (register_id, ctx.tenant_id),
    )
    register = await get_register(ctx, register_id)
    if not register.can_write:
        raise not_allowed()
    return register


async def require_savable(
    ctx: WorkspaceContext, register: Register, record_id: UUID | None, body: ChangeRecord
) -> None:
    """Whether create() or update() would take it, so that nobody approves what can't be saved."""
    before = await get(ctx, register.id, record_id) if record_id else None
    if before and before.version != body.version:
        raise AppError(409, "changed_meanwhile", "Someone changed this record. Open it again.")
    check(register.fields, before.values if before else {}, body.values)


async def create(ctx: WorkspaceContext, register_id: UUID, body: SaveRecord) -> Record:
    """Also for AI employees: ctx.agent says who writes, for the person in the context."""
    register = await _writable(ctx, register_id)
    if register.records >= MOST_RECORDS:
        raise AppError(409, "too_many", f"This list is full, with {MOST_RECORDS} records.")
    agent = ctx.agent and ctx.agent.id
    row = await fetch_one(
        ctx.conn,
        "insert into app.records (tenant_id, register_id, title, field_values, created_by,"
        " created_by_agent_id, updated_by, updated_by_agent_id)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s) returning id",
        (
            ctx.tenant_id,
            register_id,
            body.title,
            Jsonb(check(register.fields, {}, body.values)),
            ctx.user_id,
            agent,
            ctx.user_id,
            agent,
        ),
    )
    assert row is not None  # noqa: S101 - insert returning always returns a row
    await _record_note(ctx, "record.created", register, row["id"])
    return await get(ctx, register_id, row["id"])


async def update(
    ctx: WorkspaceContext, register_id: UUID, record_id: UUID, body: ChangeRecord
) -> Record:
    register = await _writable(ctx, register_id)
    await ctx.conn.execute(
        "select 1 from app.records where id = %s and tenant_id = %s for update",
        (record_id, ctx.tenant_id),
    )
    before = await get(ctx, register_id, record_id)
    if body.version != before.version:
        raise AppError(409, "changed_meanwhile", "Someone changed this record. Open it again.")
    values = check(register.fields, before.values, body.values)
    names = {field.key: field.name for field in register.fields}
    changed = [
        names.get(k, k)
        for k in {**before.values, **values}
        if before.values.get(k) != values.get(k)
    ]
    if body.title != before.title:
        changed.append("Name")
    if not changed:
        return before
    await ctx.conn.execute(
        "update app.records set title = %s, field_values = %s, updated_by = %s,"
        " updated_by_agent_id = %s, version = version + 1 where id = %s and tenant_id = %s",
        (
            body.title,
            Jsonb(values),
            ctx.user_id,
            ctx.agent and ctx.agent.id,
            record_id,
            ctx.tenant_id,
        ),
    )
    await _record_note(ctx, "record.updated", register, record_id, {"changed": sorted(changed)})
    return await get(ctx, register_id, record_id)


async def delete(ctx: WorkspaceContext, register_id: UUID, record_id: UUID) -> None:
    ctx = await lock_workspace(ctx, Permission.RECORDS_MANAGE)
    register = await get_register(ctx, register_id)
    if not register.can_manage:
        raise not_allowed()
    await get(ctx, register_id, record_id)
    await ctx.conn.execute(
        "delete from app.records where id = %s and tenant_id = %s", (record_id, ctx.tenant_id)
    )
    await _record_note(ctx, "record.deleted", register, record_id)


async def _note(
    ctx: WorkspaceContext, action: str, target: UUID, label: str, details: Any = None
) -> None:
    await audit.record(
        ctx, action, target_type="register", target_id=target, target_label=label, details=details
    )


async def _record_note(
    ctx: WorkspaceContext,
    action: str,
    register: Register,
    record_id: UUID,
    details: dict[str, Any] | None = None,
) -> None:
    # Which list and which fields, never what they say: more people can read the audit log.
    await audit.record(
        ctx,
        action,
        target_type="record",
        target_id=record_id,
        target_label=register.name,
        details=details,
    )
