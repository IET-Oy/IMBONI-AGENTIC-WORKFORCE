from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from imboni.core.billing import SubscriptionStatus
from imboni.core.pagination import Page, Paging
from imboni.platform import service
from imboni.platform.context import Staff
from imboni.platform.service import (
    Account,
    AccountStatus,
    AddStaff,
    Company,
    CompanyDetail,
    CompanyOrder,
    CompanyStatus,
    CreatePlan,
    Overview,
    Plan,
    PlatformAuditEntry,
    RemoveSecondStep,
    SavePlan,
    ServiceSettings,
    Session,
    SetAccountStatus,
    SetCompanyStatus,
    SetStaff,
    SetSubscription,
    StaffMember,
    SupportStatus,
)

router = APIRouter(prefix="/v1", tags=["platform"])
Search = Annotated[str | None, Query(max_length=100)]


@router.get("/session", operation_id="getSession")
async def get_session(staff: Staff) -> Session:
    return Session(id=staff.user_id, email=staff.email, full_name=staff.full_name)


@router.get("/overview", operation_id="getOverview")
async def get_overview(staff: Staff) -> Overview:
    return await service.overview(staff)


@router.get("/companies", operation_id="listCompanies")
async def list_companies(
    staff: Staff,
    paging: Paging,
    q: Search = None,
    status: CompanyStatus | None = None,
    subscription: SubscriptionStatus | None = None,
    plan: Search = None,
    support: SupportStatus | None = None,
    order: CompanyOrder = "newest",
) -> Page[Company]:
    return await service.list_companies(
        staff,
        paging,
        query=q or None,
        status=status,
        subscription=subscription,
        plan=plan or None,
        support=support,
        order=order,
    )


@router.get("/companies/{company_id}", operation_id="getCompany")
async def get_company(company_id: UUID, staff: Staff) -> CompanyDetail:
    return await service.get_company(staff, company_id)


@router.put("/companies/{company_id}/status", operation_id="setCompanyStatus")
async def set_company_status(
    company_id: UUID, body: SetCompanyStatus, staff: Staff
) -> CompanyDetail:
    return await service.set_company_status(staff, company_id, body)


@router.put("/companies/{company_id}/subscription", operation_id="setSubscription")
async def set_subscription(company_id: UUID, body: SetSubscription, staff: Staff) -> CompanyDetail:
    return await service.set_subscription(staff, company_id, body)


@router.get("/accounts", operation_id="listAccounts")
async def list_accounts(
    staff: Staff, paging: Paging, q: Search = None, status: AccountStatus | None = None
) -> Page[Account]:
    return await service.list_accounts(staff, paging, query=q or None, status=status)


@router.put("/accounts/{account_id}/status", operation_id="setAccountStatus")
async def set_account_status(account_id: UUID, body: SetAccountStatus, staff: Staff) -> Account:
    return await service.set_account_status(staff, account_id, body)


@router.post("/accounts/{account_id}/remove-second-step", operation_id="removeSecondStep")
async def remove_second_step(account_id: UUID, body: RemoveSecondStep, staff: Staff) -> Account:
    return await service.remove_second_step(staff, account_id, body)


@router.get("/plans", operation_id="listPlans")
async def list_plans(staff: Staff) -> list[Plan]:
    return await service.list_plans(staff)


@router.post("/plans", status_code=201, operation_id="createPlan")
async def create_plan(body: CreatePlan, staff: Staff) -> Plan:
    return await service.create_plan(staff, body)


@router.put("/plans/{code}", operation_id="updatePlan")
async def update_plan(code: str, body: SavePlan, staff: Staff) -> Plan:
    return await service.update_plan(staff, code, body)


@router.get("/settings", operation_id="getServiceSettings")
async def get_service_settings(staff: Staff) -> ServiceSettings:
    return await service.get_settings(staff)


@router.put("/settings", operation_id="updateServiceSettings")
async def update_service_settings(body: ServiceSettings, staff: Staff) -> ServiceSettings:
    return await service.update_settings(staff, body)


@router.get("/staff", operation_id="listStaff")
async def list_staff(staff: Staff) -> list[StaffMember]:
    return await service.list_staff(staff)


@router.post("/staff", status_code=201, operation_id="addStaff")
async def add_staff(body: AddStaff, staff: Staff) -> StaffMember:
    return await service.add_staff(staff, body)


@router.put("/staff/{user_id}", operation_id="setStaff")
async def set_staff(user_id: UUID, body: SetStaff, staff: Staff) -> StaffMember:
    return await service.set_staff(staff, user_id, body)


@router.get("/audit", operation_id="listPlatformAudit")
async def list_audit(staff: Staff, paging: Paging, q: Search = None) -> Page[PlatformAuditEntry]:
    return await service.list_audit(staff, paging, query=q or None)
