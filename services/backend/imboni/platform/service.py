from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from psycopg import sql
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, EmailStr, Field, model_validator

from imboni.core.billing import Currency, Interval, PlanCode, SubscriptionStatus
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.pagination import Page, PageParams, paginate
from imboni.platform.context import StaffContext

CompanyStatus = Literal["active", "suspended", "cancelled"]
AccountStatus = Literal["active", "suspended", "deactivated"]
SupportStatus = Literal["none", "open", "waiting", "resolved"]


class Session(BaseModel):
    id: UUID
    email: str
    full_name: str


class Job(BaseModel):
    name: str
    last_success_at: datetime | None
    last_failure_at: datetime | None
    last_error: str | None


class Overview(BaseModel):
    as_of: datetime
    companies_active: int
    companies_suspended: int
    # Of those, the ones that only have to pay.
    companies_suspended_for_billing: int
    companies_cancelled: int
    companies_new_30_days: int
    accounts_active: int
    accounts_suspended: int
    trials_running: int
    trials_ended: int
    support_open: int
    storage_bytes: int
    # Empty means that the background worker has never reported.
    jobs: list[Job]


class Company(BaseModel):
    id: UUID
    name: str
    country: str
    status: CompanyStatus
    created_at: datetime
    plan_code: str
    plan_name: str
    subscription_status: SubscriptionStatus
    trial_ends_at: datetime | None
    active_users: int
    suspended_for_billing: bool
    billing_interval: Interval | None
    price_cents: int | None
    currency: str | None
    period_end: datetime | None
    # Of the last 30 days, on Imboni's own provider keys.
    ai_cost_micros: int
    storage_bytes: int
    support_status: SupportStatus


class Contact(BaseModel):
    email: str
    full_name: str


class Usage(BaseModel):
    metric: str
    day: date
    quantity: int


class CompanyDetail(Company):
    grace_ends_at: datetime | None
    cancel_at_period_end: bool
    next_plan_name: str | None
    next_interval: Interval | None
    has_billing_details: bool
    support_note: str
    owners: list[Contact]
    latest_usage: list[Usage]


class SetCompanyStatus(BaseModel):
    status: Literal["active", "suspended"]
    reason: Annotated[str, text(500, 3)]


class SetSubscription(BaseModel):
    """By hand, without invoices. For a paid subscription, place an order instead."""

    plan_code: str
    status: Literal["trialing", "active", "past_due", "cancelled"]
    trial_ends_at: datetime | None


class Account(BaseModel):
    id: UUID
    email: str
    full_name: str
    status: AccountStatus
    created_at: datetime
    company_count: int
    is_staff: bool
    has_two_step: bool


class SetAccountStatus(BaseModel):
    status: Literal["active", "suspended"]
    reason: Annotated[str, text(500, 3)]


class RemoveSecondStep(BaseModel):
    reason: Annotated[str, text(500, 3)]


class SavePlan(BaseModel):
    name: Annotated[str, text(60, 2)]
    max_users: Annotated[int, Field(ge=1, le=100_000)]
    max_agents: Annotated[int, Field(ge=0, le=100_000)]
    max_storage_mb: Annotated[int, Field(ge=0, le=10_000_000)]
    trial_days: Annotated[int, Field(ge=0, le=365)]
    max_ai_runs_per_day: Annotated[int, Field(ge=0, le=100_000)] = 50
    # What a company may spend each month on the platform's own provider keys.
    monthly_ai_credit_usd: Annotated[int, Field(ge=0, le=1_000_000)] = 20
    max_model_tier: Literal["economy", "standard", "advanced"] = "advanced"
    max_workflows: Annotated[int, Field(ge=0, le=100_000)] = 10
    max_workflow_runs_per_day: Annotated[int, Field(ge=0, le=1_000_000)] = 100
    max_integrations: Annotated[int, Field(ge=0, le=1_000)] = 10
    max_files_per_month: Annotated[int, Field(ge=0, le=1_000_000)] = 500
    max_api_requests_per_day: Annotated[int, Field(ge=1000, le=100_000_000)] = 100_000
    description: Annotated[str, text(300)] = ""
    # In cents. None: not for sale for this period.
    price_month_cents: Annotated[int, Field(gt=0, le=100_000_000)] | None = None
    price_year_cents: Annotated[int, Field(gt=0, le=1_000_000_000)] | None = None
    currency: Currency = "EUR"
    # Companies can choose it themselves.
    is_public: bool = False
    is_active: bool = True

    @model_validator(mode="after")
    def _price(self) -> "SavePlan":
        if self.is_public and self.price_month_cents is None and self.price_year_cents is None:
            raise ValueError("A plan that companies can choose needs a price")
        return self


class CreatePlan(SavePlan):
    code: PlanCode


class Plan(CreatePlan):
    company_count: int


class ServiceSettings(BaseModel):
    registrations_open: bool
    # Stops all AI work, in every company, until it is turned off.
    ai_paused: bool


class StaffMember(BaseModel):
    user_id: UUID
    email: str
    full_name: str
    is_active: bool
    created_at: datetime


class AddStaff(BaseModel):
    email: EmailStr


class SetStaff(BaseModel):
    is_active: bool


class PlatformAuditEntry(BaseModel):
    id: int
    actor_label: str
    action: str
    target_type: str
    target_label: str
    details: dict[str, Any]
    created_at: datetime


async def overview(staff: StaffContext) -> Overview:
    row = await fetch_one(
        staff.conn,
        """
        select now() as as_of,
          count(*) filter (where status = 'active') as companies_active,
          count(*) filter (where status = 'suspended') as companies_suspended,
          count(*) filter (where status = 'cancelled') as companies_cancelled,
          count(*) filter (where created_at > now() - interval '30 days') as companies_new_30_days,
          (select count(*) from app.users where status = 'active') as accounts_active,
          (select count(*) from app.users where status = 'suspended') as accounts_suspended,
          count(*) filter (where suspended_for = 'billing') as companies_suspended_for_billing,
          (select count(*) from app.subscriptions
            where status = 'trialing' and trial_ends_at >= now()) as trials_running,
          (select count(*) from app.subscriptions
            where status = 'trialing' and trial_ends_at < now()) as trials_ended,
          (select count(*) from app.support_cases where status = 'open') as support_open,
          (select coalesce(sum(quantity), 0)::bigint from app.usage_records
            where metric = 'storage_bytes'
              and day = (select max(day) from app.usage_records)) as storage_bytes
        from app.tenants
        """,
    )
    jobs = await fetch_all(staff.conn, "select * from app.worker_jobs order by name")
    return Overview.model_validate({**(row or {}), "jobs": jobs})


CompanyOrder = Literal["newest", "name", "ai_cost", "storage", "users"]
_ORDERS: dict[CompanyOrder, str] = {
    "newest": "created_at desc, id",
    "name": "lower(name), id",
    "ai_cost": "ai_cost_micros desc, id",
    "storage": "storage_bytes desc, id",
    "users": "active_users desc, id",
}
_COMPANY = """
    select t.id, t.name, t.country, t.status, t.created_at, s.plan_code, p.name as plan_name,
      s.status as subscription_status, s.trial_ends_at,
      (select count(*) from app.memberships m
        where m.tenant_id = t.id and m.status = 'active') as active_users,
      t.suspended_for is not null as suspended_for_billing, s.billing_interval, s.price_cents,
      s.currency, s.period_end, s.grace_ends_at, s.cancel_at_period_end, s.next_interval,
      (select n.name from app.plans n where n.code = s.next_plan_code) as next_plan_name,
      exists (select from app.billing_profiles b where b.tenant_id = t.id) as has_billing_details,
      (select coalesce(sum(a.cost_micros), 0)::bigint from app.ai_usage_days a
        where a.tenant_id = t.id and a.key_source = 'platform' and not a.simulated
          and a.day > (now() at time zone 'UTC')::date - 30) as ai_cost_micros,
      coalesce((select u.quantity from app.usage_records u
        where u.tenant_id = t.id and u.metric = 'storage_bytes'
        order by u.day desc limit 1), 0) as storage_bytes,
      coalesce(c.status, 'none') as support_status, coalesce(c.note, '') as support_note
    from app.tenants t left join app.support_cases c on c.tenant_id = t.id
      join app.subscriptions s on s.tenant_id = t.id
      join app.plans p on p.code = s.plan_code
    where true
"""


async def list_companies(
    staff: StaffContext,
    paging: PageParams,
    *,
    query: str | None,
    status: CompanyStatus | None,
    subscription: SubscriptionStatus | None,
    plan: str | None,
    support: SupportStatus | None,
    order: CompanyOrder,
) -> Page[Company]:
    return await paginate(
        staff.conn,
        Company,
        _COMPANY
        + " and (%(query)s::text is null or strpos(lower(t.name), lower(%(query)s)) > 0)"
        + " and (%(status)s::text is null or t.status = %(status)s)"
        + " and (%(subscription)s::text is null or s.status = %(subscription)s)"
        + " and (%(plan)s::text is null or s.plan_code = %(plan)s)"
        + " and (%(support)s::text is null or coalesce(c.status, 'none') = %(support)s)",
        {
            "query": query,
            "status": status,
            "subscription": subscription,
            "plan": plan,
            "support": support,
        },
        order=_ORDERS[order],
        paging=paging,
    )


async def get_company(staff: StaffContext, company_id: UUID) -> CompanyDetail:
    row = await fetch_one(staff.conn, _COMPANY + " and t.id = %s", (company_id,))
    if row is None:
        raise AppError(404, "company_not_found", "Company not found.")
    owners = await fetch_all(
        staff.conn,
        "select u.email, u.full_name from app.memberships m join app.users u on u.id = m.user_id"
        " join app.roles r on r.id = m.role_id"
        " where m.tenant_id = %s and r.key = 'owner' and m.status = 'active' order by u.email",
        (company_id,),
    )
    usage = await fetch_all(
        staff.conn,
        "select distinct on (metric) metric, day, quantity from app.usage_records"
        " where tenant_id = %s order by metric, day desc",
        (company_id,),
    )
    return CompanyDetail.model_validate({**row, "owners": owners, "latest_usage": usage})


async def set_company_status(
    staff: StaffContext, company_id: UUID, body: SetCompanyStatus
) -> CompanyDetail:
    before = await get_company(staff, company_id)
    if before.status == body.status:
        return before
    if body.status == "suspended" and before.status != "active":
        raise AppError(409, "not_active", "Only an active company can be suspended.")
    await staff.conn.execute(
        "select app.platform_suspend(%s, %s)", (company_id, body.status == "suspended")
    )
    details = {"from": before.status, "to": body.status, "reason": body.reason}
    action = "suspended" if body.status == "suspended" else "reactivated"
    await staff.record(
        f"company.{action}",
        target_type="company",
        target_id=company_id,
        target_label=before.name,
        details=details,
    )
    await staff.tell_company(
        company_id, f"workspace.{action}", before.name, {"reason": body.reason}
    )
    return await get_company(staff, company_id)


async def set_subscription(
    staff: StaffContext, company_id: UUID, body: SetSubscription
) -> CompanyDetail:
    before = await get_company(staff, company_id)
    if body.status == "trialing" and body.trial_ends_at is None:
        raise AppError(422, "invalid_request", "A trial needs an end date.")
    if body.plan_code != before.plan_code and not await fetch_one(
        staff.conn, "select 1 from app.plans where code = %s and is_active", (body.plan_code,)
    ):
        raise AppError(422, "invalid_request", "Choose an available plan.")
    # The database tells the company, in its audit log and its subscription history.
    await staff.conn.execute(
        "select app.platform_set_subscription(%s, %s, %s, %s)",
        (company_id, body.plan_code, body.status, body.trial_ends_at),
    )
    after = await get_company(staff, company_id)
    changes = {
        name: {"from": old, "to": new}
        for name, old, new in (
            ("plan", before.plan_name, after.plan_name),
            ("status", before.subscription_status, after.subscription_status),
            (
                "trial_ends_at",
                before.trial_ends_at and before.trial_ends_at.isoformat(),
                after.trial_ends_at and after.trial_ends_at.isoformat(),
            ),
        )
        if old != new
    }
    if changes:
        await staff.record(
            "subscription.changed",
            target_type="company",
            target_id=company_id,
            target_label=before.name,
            details=changes,
        )
    return after


_ACCOUNT = """
    select u.id, u.email, u.full_name, u.status, u.created_at,
      (select count(*) from app.memberships m
        where m.user_id = u.id and m.status = 'active') as company_count,
      exists (select 1 from app.platform_staff s
        where s.user_id = u.id and s.is_active) as is_staff,
      app.platform_has_second_step(u.id) as has_two_step
    from app.users u where true
"""


async def list_accounts(
    staff: StaffContext, paging: PageParams, *, query: str | None, status: AccountStatus | None
) -> Page[Account]:
    return await paginate(
        staff.conn,
        Account,
        _ACCOUNT
        + " and (%(query)s::text is null"
        + "   or strpos(lower(u.full_name || ' ' || u.email), lower(%(query)s)) > 0)"
        + " and (%(status)s::text is null or u.status = %(status)s)",
        {"query": query, "status": status},
        order="created_at desc, id",
        paging=paging,
    )


async def set_account_status(
    staff: StaffContext, account_id: UUID, body: SetAccountStatus
) -> Account:
    if account_id == staff.user_id:
        raise AppError(409, "own_account", "You can't change your own account here.")
    await staff.conn.execute("select 1 from app.users where id = %s for update", (account_id,))
    row = await fetch_one(staff.conn, _ACCOUNT + " and u.id = %s", (account_id,))
    if row is None:
        raise AppError(404, "account_not_found", "Account not found.")
    if row["status"] != body.status:
        await staff.conn.execute(
            "update app.users set status = %s where id = %s", (body.status, account_id)
        )
        await staff.record(
            f"account.{'suspended' if body.status == 'suspended' else 'reactivated'}",
            target_type="account",
            target_id=account_id,
            target_label=row["email"],
            details={"reason": body.reason},
        )
    return Account.model_validate({**row, "status": body.status})


async def remove_second_step(
    staff: StaffContext, account_id: UUID, body: RemoveSecondStep
) -> Account:
    """For someone who lost their phone. They sign in again with their password alone."""
    if account_id == staff.user_id:
        raise AppError(409, "own_account", "You can't change your own account here.")
    row = await fetch_one(staff.conn, _ACCOUNT + " and u.id = %s", (account_id,))
    if row is None:
        raise AppError(404, "account_not_found", "Account not found.")
    if not row["has_two_step"]:
        raise AppError(409, "no_second_step", "This account has no second step.")
    await staff.conn.execute("select app.platform_remove_second_step(%s)", (account_id,))
    await staff.record(
        "account.second_step_removed",
        target_type="account",
        target_id=account_id,
        target_label=row["email"],
        details={"reason": body.reason},
    )
    return Account.model_validate({**row, "has_two_step": False})


_PLAN = """
    select p.code, p.name, p.max_users, p.max_agents, p.max_storage_mb, p.trial_days, p.is_active,
      p.max_ai_runs_per_day, p.monthly_ai_credit_usd, p.max_model_tier,
      p.max_workflows, p.max_workflow_runs_per_day, p.max_integrations, p.max_files_per_month,
      p.max_api_requests_per_day, p.description, p.price_month_cents, p.price_year_cents,
      p.currency, p.is_public,
      (select count(*) from app.subscriptions s where s.plan_code = p.code) as company_count
    from app.plans p
"""


async def list_plans(staff: StaffContext) -> list[Plan]:
    rows = await fetch_all(staff.conn, _PLAN + " order by not p.is_active, p.max_users, p.code")
    return [Plan.model_validate(row) for row in rows]


async def _get_plan(staff: StaffContext, code: str) -> Plan:
    row = await fetch_one(staff.conn, _PLAN + " where p.code = %s", (code,))
    if row is None:
        raise AppError(404, "plan_not_found", "Plan not found.")
    return Plan.model_validate(row)


async def create_plan(staff: StaffContext, body: CreatePlan) -> Plan:
    try:
        await staff.conn.execute(
            sql.SQL("insert into app.plans ({}) values ({})").format(
                sql.SQL(", ").join(map(sql.Identifier, CreatePlan.model_fields)),
                sql.SQL(", ").join(map(sql.Placeholder, CreatePlan.model_fields)),
            ),
            body.model_dump(),
        )
    except UniqueViolation as exc:
        raise AppError(409, "code_taken", "Another plan already uses this code.") from exc
    await staff.record(
        "plan.created",
        target_type="plan",
        target_id=body.code,
        target_label=body.name,
        details=body.model_dump(),
    )
    return await _get_plan(staff, body.code)


async def update_plan(staff: StaffContext, code: str, body: SavePlan) -> Plan:
    before = await _get_plan(staff, code)
    if code == "trial" and not body.is_active:
        raise AppError(409, "plan_required", "New companies start on this plan, so it must stay.")
    await staff.conn.execute(
        sql.SQL("update app.plans set {} where code = %(code)s").format(
            sql.SQL(", ").join(
                sql.SQL("{} = {}").format(sql.Identifier(name), sql.Placeholder(name))
                for name in SavePlan.model_fields
            )
        ),
        {**body.model_dump(), "code": code},
    )
    old, new = before.model_dump(), body.model_dump()
    changes = {k: {"from": old[k], "to": v} for k, v in new.items() if old[k] != v}
    if changes:
        await staff.record(
            "plan.updated",
            target_type="plan",
            target_id=code,
            target_label=body.name,
            details=changes,
        )
    return await _get_plan(staff, code)


async def get_settings(staff: StaffContext) -> ServiceSettings:
    row = await fetch_one(
        staff.conn, "select registrations_open, ai_paused from app.platform_settings"
    )
    return ServiceSettings.model_validate(row)


async def update_settings(staff: StaffContext, body: ServiceSettings) -> ServiceSettings:
    before = await get_settings(staff)
    if before != body:
        await staff.conn.execute(
            "update app.platform_settings set registrations_open = %s, ai_paused = %s",
            (body.registrations_open, body.ai_paused),
        )
    if before.ai_paused != body.ai_paused:
        await staff.record(
            "ai.paused" if body.ai_paused else "ai.resumed",
            target_type="settings",
            target_id="ai",
            target_label="AI work in every company",
        )
    if before.registrations_open != body.registrations_open:
        await staff.record(
            "registrations.opened" if body.registrations_open else "registrations.closed",
            target_type="settings",
            target_id="registrations",
            target_label="Company registration",
        )
    return body


_STAFF = """
    select s.user_id, u.email, u.full_name, s.is_active, s.created_at
    from app.platform_staff s join app.users u on u.id = s.user_id
"""


async def list_staff(staff: StaffContext) -> list[StaffMember]:
    rows = await fetch_all(staff.conn, _STAFF + " order by not s.is_active, u.email")
    return [StaffMember.model_validate(row) for row in rows]


async def _set_staff(
    staff: StaffContext, user_id: UUID, email: str, is_active: bool
) -> StaffMember:
    await staff.conn.execute(
        "insert into app.platform_staff (user_id, is_active) values (%s, %s)"
        " on conflict (user_id) do update set is_active = excluded.is_active",
        (user_id, is_active),
    )
    await staff.record(
        "staff.added" if is_active else "staff.removed",
        target_type="account",
        target_id=user_id,
        target_label=email,
    )
    row = await fetch_one(staff.conn, _STAFF + " where s.user_id = %s", (user_id,))
    return StaffMember.model_validate(row)


async def add_staff(staff: StaffContext, body: AddStaff) -> StaffMember:
    user = await fetch_one(
        staff.conn,
        "select id, email from app.users where email = %s and status = 'active'",
        (body.email.strip().lower(),),
    )
    if user is None:
        raise AppError(404, "account_not_found", "No active account uses this email address.")
    return await _set_staff(staff, user["id"], user["email"], True)


async def set_staff(staff: StaffContext, user_id: UUID, body: SetStaff) -> StaffMember:
    # Nobody can remove themselves, so at least one administrator always remains.
    if user_id == staff.user_id:
        raise AppError(409, "own_account", "Another administrator has to change your access.")
    row = await fetch_one(staff.conn, _STAFF + " where s.user_id = %s", (user_id,))
    if row is None:
        raise AppError(404, "staff_not_found", "Administrator not found.")
    return await _set_staff(staff, user_id, row["email"], body.is_active)


async def list_audit(
    staff: StaffContext, paging: PageParams, *, query: str | None
) -> Page[PlatformAuditEntry]:
    return await paginate(
        staff.conn,
        PlatformAuditEntry,
        "select * from app.platform_audit_log where (%(query)s::text is null or"
        " strpos(lower(concat_ws(' ', actor_label, action, target_label)), lower(%(query)s)) > 0)",
        {"query": query},
        order="created_at desc, id desc",
        paging=paging,
    )
