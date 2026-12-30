from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request
from psycopg.types.json import Jsonb

from imboni.core.db import Connection, fetch_one, user_transaction
from imboni.core.errors import AppError
from imboni.core.security import CurrentIdentity


@dataclass(frozen=True)
class StaffContext:
    conn: Connection
    user_id: UUID
    email: str
    full_name: str

    async def record(
        self,
        action: str,
        *,
        target_type: str,
        target_id: object,
        target_label: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        await self.conn.execute(
            "insert into app.platform_audit_log (actor_id, actor_label, action, target_type,"
            " target_id, target_label, details) values (%s, %s, %s, %s, %s, %s, %s)",
            (
                self.user_id,
                self.full_name or self.email,
                action,
                target_type,
                str(target_id),
                target_label,
                Jsonb(details or {}),
            ),
        )

    async def tell_company(
        self, tenant_id: UUID, action: str, label: str, details: dict[str, Any] | None = None
    ) -> None:
        """Companies see in their own audit log what the platform changed."""
        await self.conn.execute(
            "insert into app.audit_log (tenant_id, actor_type, actor_label, action, target_type,"
            " target_id, target_label, details)"
            " values (%s, 'system', 'Imboni platform', %s, 'workspace', %s, %s, %s)",
            (tenant_id, action, str(tenant_id), label, Jsonb(details or {})),
        )


async def _staff(request: Request, identity: CurrentIdentity) -> AsyncIterator[StaffContext]:
    async with user_transaction(request.app.state.pool, identity.user_id) as conn:
        row = await fetch_one(
            conn,
            "select app.session_is_open(%s) as signed_in, app.is_platform_staff() as ok",
            (identity.session_id,),
        )
        if row is None or not row["signed_in"]:
            raise AppError(401, "not_authenticated", "Sign in to continue.")
        if not row["ok"]:
            raise AppError(403, "not_platform_staff", "This account has no platform access.")
        if not identity.two_step:
            # A stolen password alone must never open every customer's account.
            raise AppError(
                403, "two_step_required", "Confirm your sign-in with a code from your app."
            )
        user = await fetch_one(
            conn, "select email, full_name from app.users where id = %s", (identity.user_id,)
        )
        assert user is not None  # noqa: S101 - is_platform_staff joined this row
        yield StaffContext(conn, identity.user_id, user["email"], user["full_name"])


Staff = Annotated[StaffContext, Depends(_staff, scope="function")]
