from datetime import datetime, time
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints, model_validator

from imboni.core.permissions import Permission, Role
from imboni.modules.entitlements.service import Subscription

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


class WorkspaceSettings(CreateWorkspace):
    working_days: Weekdays
    work_start: time
    work_end: time

    @model_validator(mode="after")
    def _hours_differ(self) -> "WorkspaceSettings":
        if self.work_start == self.work_end:
            raise ValueError("Start and end of the working day must differ")
        return self


class WorkspaceDetail(WorkspaceSettings):
    id: UUID
    status: Literal["active", "suspended", "cancelled"]
    created_at: datetime
    my_role: Role
    my_permissions: list[Permission]
    subscription: Subscription
    as_of: datetime


class Member(BaseModel):
    id: UUID
    user_id: UUID
    email: str
    full_name: str
    role: Role
    status: MemberStatus
    joined_at: datetime


class UpdateMember(BaseModel):
    role: Role | None = None
    status: MemberStatus | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> "UpdateMember":
        if self.role is None and self.status is None:
            raise ValueError("Provide a role or a status")
        return self


class CreateInvitation(BaseModel):
    email: Annotated[EmailStr, Field(max_length=254)]
    role: Literal["admin", "manager", "member", "viewer"]


class Invitation(BaseModel):
    id: UUID
    email: str
    role: Role
    status: InvitationStatus
    invited_by_name: str | None
    expires_at: datetime
    created_at: datetime


class CreatedInvitation(Invitation):
    accept_url: str = Field(description="Shown once. Only a hash of the token is stored.")
    email_delivery: Literal["awaiting_credentials"] = Field(
        description="No email provider is configured, so the link must be shared by hand."
    )


class InvitationToken(BaseModel):
    token: Annotated[str, StringConstraints(min_length=20, max_length=100)]


class InvitationPreview(BaseModel):
    workspace_name: str
    role: Role
    expires_at: datetime


class WorkspaceRef(BaseModel):
    workspace_id: UUID
