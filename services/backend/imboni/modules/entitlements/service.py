"""The single place where plan limits are read and enforced."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_one
from imboni.core.errors import DATABASE_ERRORS


class Subscription(BaseModel):
    plan_name: str
    status: Literal["trialing", "active", "past_due", "cancelled"]
    trial_ends_at: datetime | None
    seats_used: int
    seats_reserved: int
    seats_limit: int


async def get_subscription(ctx: WorkspaceContext) -> Subscription:
    row = await fetch_one(
        ctx.conn,
        """
        select p.name as plan_name, s.status, s.trial_ends_at, p.max_users as seats_limit,
          (select count(*) from app.memberships m
            where m.tenant_id = s.tenant_id and m.status = 'active') as seats_used,
          (select count(*) from app.invitations i
            where i.tenant_id = s.tenant_id and i.status = 'pending' and i.expires_at > now()
          ) as seats_reserved
        from app.subscriptions s join app.plans p on p.code = s.plan_code
        where s.tenant_id = %s
        """,
        (ctx.tenant_id,),
    )
    return Subscription.model_validate(row)


async def require_free_seat(ctx: WorkspaceContext) -> None:
    """Call with the tenant locked. Pending invitations count as seats."""
    current = await get_subscription(ctx)
    if current.seats_used + current.seats_reserved >= current.seats_limit:
        raise DATABASE_ERRORS["IM005"]
