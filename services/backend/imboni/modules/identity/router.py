from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from imboni.core.context import UserConnection
from imboni.core.db import fetch_all, fetch_one
from imboni.core.security import CurrentIdentity

router = APIRouter(prefix="/v1/me", tags=["identity"])


class WorkspaceSummary(BaseModel):
    id: UUID
    name: str
    role_name: str


class Me(BaseModel):
    id: UUID
    email: str
    full_name: str
    workspaces: list[WorkspaceSummary]


class UpdateMe(BaseModel):
    full_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]


async def _load(conn: UserConnection, user_id: UUID) -> Me:
    user = await fetch_one(
        conn, "select id, email, full_name from app.users where id = %s", (user_id,)
    )
    workspaces = await fetch_all(
        conn,
        "select t.id, t.name, r.name as role_name from app.memberships m"
        " join app.tenants t on t.id = m.tenant_id join app.roles r on r.id = m.role_id"
        " where m.user_id = %s and m.status = 'active'"
        " order by t.status <> 'active', lower(t.name), t.id",
        (user_id,),
    )
    return Me.model_validate({**(user or {}), "workspaces": workspaces})


@router.get("", operation_id="getMe")
async def get_me(conn: UserConnection, identity: CurrentIdentity) -> Me:
    return await _load(conn, identity.user_id)


@router.patch("", operation_id="updateMe")
async def update_me(body: UpdateMe, conn: UserConnection, identity: CurrentIdentity) -> Me:
    await conn.execute(
        "update app.users set full_name = %s where id = %s", (body.full_name, identity.user_id)
    )
    return await _load(conn, identity.user_id)


@router.post("/deactivate", status_code=204, operation_id="deactivateMe")
async def deactivate_me(conn: UserConnection) -> None:
    await conn.execute("select app.deactivate_account()")
