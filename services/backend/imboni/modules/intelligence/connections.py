"""Which AI providers a company allows, and whose key pays for them."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, SecretStr, StringConstraints

from imboni.ai.models import MODELS, ProviderCode
from imboni.ai.providers import ADAPTERS, NAMES, Providers
from imboni.ai.types import ProviderError, Tier
from imboni.core.context import WorkspaceContext, WorkspaceSession, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.intelligence.vault import Vault

KeySource = Literal["platform", "company"]
ProviderStatus = Literal["implemented", "simulated", "awaiting_credentials"]
# The platform's default. Others work after an administrator allows them.
ALLOWED_AT_FIRST: tuple[ProviderCode, ...] = ("anthropic",)


@dataclass(frozen=True)
class AI:
    """What a process needs to reach AI providers."""

    providers: Providers
    vault: Vault


@dataclass(frozen=True)
class Connection:
    provider: ProviderCode
    enabled: bool
    key_source: KeySource | None
    stored_key: bytes | None = field(default=None, repr=False)

    @property
    def usable(self) -> bool:
        return self.enabled and self.key_source is not None


class ProviderModel(BaseModel):
    code: str
    name: str
    tier: Tier
    # Published list prices, in US dollars per million tokens.
    input_price: float
    output_price: float


class Health(BaseModel):
    """From this company's own requests in the last hour."""

    requests: int
    failures: int
    typical_latency_ms: int | None
    last_error: str | None


class AIProvider(BaseModel):
    code: ProviderCode
    name: str
    enabled: bool
    status: ProviderStatus
    platform_key: bool
    # The last four characters. The key itself is never sent back.
    company_key_hint: str | None
    company_key_set_at: datetime | None
    last_checked_at: datetime | None
    last_check_error: str | None
    health: Health
    models: list[ProviderModel]


class SetProvider(BaseModel):
    enabled: bool


class SaveKey(BaseModel):
    key: Annotated[SecretStr, StringConstraints(min_length=8, max_length=500)]


class KeyCheck(BaseModel):
    working: bool
    message: str
    simulated: bool


async def connections(
    ctx: WorkspaceContext, providers: Providers
) -> dict[ProviderCode, Connection]:
    rows = await fetch_all(
        ctx.conn,
        "select provider, enabled, key_ciphertext from app.ai_connections where tenant_id = %s",
        (ctx.tenant_id,),
    )
    saved = {row["provider"]: row for row in rows}
    found = {}
    for code in ADAPTERS:
        row = saved.get(code)
        stored = row["key_ciphertext"] if row else None
        source: KeySource | None = None
        if stored:
            source = "company"
        elif code in providers.platform_keys:
            source = "platform"
        found[code] = Connection(
            code, row["enabled"] if row else code in ALLOWED_AT_FIRST, source, stored
        )
    return found


def key_of(ctx: WorkspaceContext, ai: AI, connection: Connection) -> str:
    if connection.stored_key:
        return ai.vault.decrypt(ctx.tenant_id, connection.provider, bytes(connection.stored_key))
    return ai.providers.platform_keys[connection.provider]


async def list_providers(ctx: WorkspaceContext, ai: AI) -> list[AIProvider]:
    current = await connections(ctx, ai.providers)
    rows = await fetch_all(
        ctx.conn,
        "select provider, key_hint, key_set_at, last_checked_at, last_check_error"
        " from app.ai_connections where tenant_id = %s",
        (ctx.tenant_id,),
    )
    details = {row["provider"]: row for row in rows}
    rows = await fetch_all(
        ctx.conn,
        """
        select provider, count(*) as requests,
          count(*) filter (where status = 'failed') as failures,
          percentile_cont(0.5) within group (order by latency_ms)::integer as typical_latency_ms,
          (array_agg(error_code order by created_at desc)
            filter (where error_code is not null))[1] as last_error
        from app.ai_requests where tenant_id = %s and created_at > now() - interval '1 hour'
        group by provider
        """,
        (ctx.tenant_id,),
    )
    health = {row["provider"]: Health.model_validate(row) for row in rows}
    empty = Health(requests=0, failures=0, typical_latency_ms=None, last_error=None)
    result = []
    for code, connection in current.items():
        row = details.get(code, {})
        result.append(
            AIProvider(
                code=code,
                name=NAMES[code],
                enabled=connection.enabled,
                status=status_of(ai.providers, connection.key_source is not None),
                platform_key=code in ai.providers.platform_keys,
                company_key_hint=row.get("key_hint"),
                company_key_set_at=row.get("key_set_at"),
                last_checked_at=row.get("last_checked_at"),
                last_check_error=row.get("last_check_error"),
                health=health.get(code, empty),
                models=[
                    ProviderModel(
                        code=m.code,
                        name=m.name,
                        tier=m.tier,
                        input_price=m.price.input,
                        output_price=m.price.output,
                    )
                    for m in MODELS.values()
                    if m.provider == code
                ],
            )
        )
    return result


def status_of(providers: Providers, has_key: bool) -> ProviderStatus:
    if not has_key:
        return "awaiting_credentials"
    return "simulated" if providers.simulated else "implemented"


async def _one(ctx: WorkspaceContext, ai: AI, provider: ProviderCode) -> AIProvider:
    return next(p for p in await list_providers(ctx, ai) if p.code == provider)


async def _save(
    ctx: WorkspaceContext, provider: ProviderCode, columns: Iterable[str], values: dict[str, object]
) -> None:
    names = list(columns)
    await ctx.conn.execute(
        f"insert into app.ai_connections (tenant_id, provider, {', '.join(names)})"  # noqa: S608 - names are written below
        f" values (%(tenant)s, %(provider)s, {', '.join(f'%({n})s' for n in names)})"
        " on conflict (tenant_id, provider) do update set "
        + ", ".join(f"{n} = excluded.{n}" for n in names),
        {**values, "tenant": ctx.tenant_id, "provider": provider},
    )


async def _record(
    ctx: WorkspaceContext, action: str, provider: ProviderCode, details: dict[str, object]
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="ai_provider",
        target_id=ctx.tenant_id,
        target_label=NAMES[provider],
        details=details,
    )


async def set_provider(
    ctx: WorkspaceContext, ai: AI, provider: ProviderCode, body: SetProvider
) -> AIProvider:
    ctx = await lock_workspace(ctx, Permission.AI_MANAGE)
    before = await _one(ctx, ai, provider)
    if before.enabled != body.enabled:
        await _save(ctx, provider, ["enabled"], {"enabled": body.enabled})
        await _record(ctx, "ai_provider.updated", provider, {"allowed": body.enabled})
    return await _one(ctx, ai, provider)


async def save_key(
    ctx: WorkspaceContext, ai: AI, provider: ProviderCode, body: SaveKey
) -> AIProvider:
    ctx = await lock_workspace(ctx, Permission.AI_MANAGE)
    secret = body.key.get_secret_value().strip()
    if len(secret) < 8 or not secret.isascii() or not secret.isprintable() or " " in secret:
        raise AppError(422, "invalid_key", "That doesn't look like an API key.")
    row = await fetch_one(ctx.conn, "select now() as now")
    await _save(
        ctx,
        provider,
        ["enabled", "key_ciphertext", "key_hint", "key_set_at", "last_checked_at"]
        + ["last_check_error"],
        {
            "enabled": True,
            "key_ciphertext": ai.vault.encrypt(ctx.tenant_id, provider, secret),
            "key_hint": secret[-4:],
            "key_set_at": row and row["now"],
            "last_checked_at": None,
            "last_check_error": None,
        },
    )
    # The key is not in the audit log, not even in part.
    await _record(ctx, "ai_provider.key_saved", provider, {})
    return await _one(ctx, ai, provider)


async def delete_key(ctx: WorkspaceContext, ai: AI, provider: ProviderCode) -> AIProvider:
    ctx = await lock_workspace(ctx, Permission.AI_MANAGE)
    before = await _one(ctx, ai, provider)
    if before.company_key_hint:
        empty = ["key_ciphertext", "key_hint", "key_set_at", "last_checked_at", "last_check_error"]
        await _save(
            ctx, provider, ["enabled", *empty], {"enabled": before.enabled, **dict.fromkeys(empty)}
        )
        await _record(ctx, "ai_provider.key_removed", provider, {})
    return await _one(ctx, ai, provider)


_CHECK = {
    "credentials": "The provider rejected this key.",
    "busy": "The provider is limiting requests for this key right now.",
}


async def check(session: WorkspaceSession, ai: AI, provider: ProviderCode) -> KeyCheck:
    async with session.open() as ctx:
        connection = (await connections(ctx, ai.providers))[provider]
        if connection.key_source is None:
            raise AppError(409, "ai_awaiting_credentials", "There is no key to check yet.")
        key = key_of(ctx, ai, connection)
    problem: str | None = None
    try:
        await ai.providers.check(provider, key)
    except ProviderError as exc:
        problem = _CHECK.get(exc.problem, "The provider couldn't be reached. Try again.")
    async with session.open() as ctx:
        await _save(
            ctx,
            provider,
            ["enabled", "last_checked_at", "last_check_error"],
            {
                "enabled": connection.enabled,
                "last_checked_at": datetime.now().astimezone(),
                "last_check_error": problem,
            },
        )
    return KeyCheck(
        working=problem is None,
        message=problem or "The provider accepted this key.",
        simulated=ai.providers.simulated,
    )
