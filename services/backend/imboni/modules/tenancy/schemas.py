import re
from datetime import datetime, time
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints, model_validator

from imboni.core.permissions import Permission
from imboni.modules.entitlements.service import Subscription
from imboni.modules.roles.service import RoleSummary

_TIMEZONES = available_timezones()


def _known_timezone(value: str) -> str:
    if value not in _TIMEZONES:
        raise ValueError("Choose a valid timezone")
    return value


def _weekdays(value: list[int]) -> list[int]:
    if len(set(value)) != len(value):
        raise ValueError("Each day can be listed once")
    return sorted(value)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Country = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Timezone = Annotated[str, AfterValidator(_known_timezone)]
Weekdays = Annotated[
    list[Annotated[int, Field(ge=1, le=7)]],
    Field(min_length=1, max_length=7),
    AfterValidator(_weekdays),
]
MemberStatus = Literal["active", "suspended"]
InvitationStatus = Literal["pending", "accepted", "revoked", "expired"]


class CreateWorkspace(BaseModel):
    name: Name
    country: Country
    currency: Currency
    timezone: Timezone


def _text(limit: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, max_length=limit)


def _web_address(value: str) -> str:
    if value and not re.fullmatch(r"https?://[^\s/]+\.[^\s]+", value):
        raise ValueError("Enter a full web address, such as https://example.com")
    return value


class WorkspaceSettings(CreateWorkspace):
    legal_name: Annotated[str, _text(200)] = ""
    registration_number: Annotated[str, _text(60)] = ""
    industry: Annotated[str, _text(100)] = ""
    website: Annotated[str, _text(200), AfterValidator(_web_address)] = ""
    about: Annotated[str, _text(2000)] = ""
    working_days: Weekdays
    work_start: time
    work_end: time
    # Days after its due date until an overdue task goes to a manager. 0: never.
    escalate_after_days: Annotated[int, Field(ge=0, le=60)] = 2

    @model_validator(mode="after")
    def _hours_differ(self) -> "WorkspaceSettings":
        if self.work_start == self.work_end:
            raise ValueError("Start and end of the working day must differ")
        return self


class SignInRules(BaseModel):
    require_two_step: bool


class WorkspaceDetail(WorkspaceSettings):
    id: UUID
    require_two_step: bool
    status: Literal["active", "suspended", "cancelled"]
    # It only has to pay, and its billing page still works.
    suspended_for_billing: bool
    created_at: datetime
    my_member_id: UUID
    my_role: str
    my_department_id: UUID | None
    my_role_is_department_scoped: bool
    my_permissions: list[Permission]
    subscription: Subscription
    as_of: datetime


class Member(BaseModel):
    id: UUID
    user_id: UUID
    email: str
    full_name: str
    role: RoleSummary
    department_id: UUID | None
    department_name: str | None
    status: MemberStatus
    can_manage: bool
    joined_at: datetime


class UpdateMember(BaseModel):
    """Only the fields that are sent change. A null department clears it."""

    role_id: UUID | None = None
    department_id: UUID | None = None
    status: MemberStatus | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> "UpdateMember":
        if not self.model_fields_set:
            raise ValueError("Provide something to change")
        return self


class CreateInvitation(BaseModel):
    email: Annotated[EmailStr, Field(max_length=254)]
    role_id: UUID
    department_id: UUID | None = None


class Invitation(BaseModel):
    id: UUID
    email: str
    role_name: str
    department_name: str | None
    status: InvitationStatus
    invited_by_name: str | None
    expires_at: datetime
    created_at: datetime


class CreatedInvitation(Invitation):
    accept_url: str = Field(description="Shown once. Only a hash of the token is stored.")
    email_delivery: Literal["unavailable"] = Field(
        description="Email sending is not built, so the link must be shared by hand."
    )


class InvitationToken(BaseModel):
    token: Annotated[str, StringConstraints(min_length=20, max_length=100)]


class InvitationPreview(BaseModel):
    workspace_name: str
    role_name: str
    role_description: str
    expires_at: datetime


class WorkspaceRef(BaseModel):
    workspace_id: UUID
