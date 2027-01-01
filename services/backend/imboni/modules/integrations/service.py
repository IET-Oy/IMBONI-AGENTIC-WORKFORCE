"""Connections to other services: signing in, testing, using and disconnecting.

A connection moves through honest states. authenticated: the service accepted the sign-in.
operational: a real request through it has worked. Only then can an AI employee use it."""

import base64
import hashlib
import json
import secrets
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, Protocol
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, SecretStr

from imboni.adapters.outside import Outside, OutsideError
from imboni.core.config import Settings
from imboni.core.context import Scope, WorkspaceContext, lock_workspace, not_allowed
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.fields import text
from imboni.core.permissions import Permission
from imboni.modules.audit import service as audit
from imboni.modules.entitlements import service as entitlements
from imboni.modules.integrations.connectors import (
    CONNECTORS,
    Account,
    Action,
    AppName,
    Connector,
    Email,
    Item,
    OAuth,
)
from imboni.modules.intelligence.vault import Vault

Status = Literal["authenticated", "operational", "error", "disconnected"]
EventKind = Literal["connected", "tested", "used", "renewed", "changed", "disconnected"]
Name = Annotated[str, text(80, 2)]


@dataclass(frozen=True)
class Services:
    """What a process needs to reach the services that companies connect."""

    outside: Outside
    vault: Vault
    # Where a service sends people back to after they signed in.
    return_url: str
    apps: dict[AppName, tuple[str, str]] = field(repr=False)

    @classmethod
    def from_settings(cls, settings: Settings, vault: Vault) -> "Services":
        found: dict[AppName, tuple[str, str]] = {}
        for connector in CONNECTORS.values():
            if connector.oauth:
                app = connector.oauth.app
                client_id = getattr(settings, f"imboni_oauth_{app}_client_id")
                secret = getattr(settings, f"imboni_oauth_{app}_client_secret").get_secret_value()
                if client_id and secret:
                    found[app] = (client_id, secret)
        return cls(
            Outside(settings.imboni_integration_test_server),
            vault,
            f"{settings.web_origin.rstrip('/')}/integrations/callback",
            found,
        )

    def ready(self, connector: Connector) -> bool:
        return self.vault.ready and (connector.oauth is None or connector.oauth.app in self.apps)


class ActionInfo(BaseModel):
    code: str
    name: str
    asks_for: str


class FieldInfo(BaseModel):
    code: str
    label: str
    help: str
    secret: bool
    required: bool


class ConnectorInfo(BaseModel):
    code: str
    name: str
    category: str
    description: str
    access: str
    # needs_setup: IET has not registered Imboni at this service yet, so nobody can sign in.
    # planned: there is no working code for it.
    status: Literal["available", "needs_setup", "planned"]
    sign_in: Literal["oauth", "key"]
    scopes: list[str]
    fields: list[FieldInfo]
    actions: list[ActionInfo]
    # Sends notifications. AI employees have nothing to do with it.
    sends_email: bool


class AgentLink(BaseModel):
    id: UUID
    name: str


class Integration(BaseModel):
    id: UUID
    connector: str
    name: str
    status: Status
    enabled: bool
    # mine: only for work that the person who connected it asks for. company: anyone's work.
    audience: Literal["mine", "company"]
    # What the service calls the account.
    account: str
    scopes: list[str]
    # Answers come from a stand-in for testing.
    simulated: bool
    connected_by_name: str
    is_mine: bool
    agents: list[AgentLink]
    tested_at: datetime | None
    last_used_at: datetime | None
    last_error: str | None
    created_at: datetime


class IntegrationEvent(BaseModel):
    id: int
    kind: EventKind
    succeeded: bool
    message: str
    actor: str
    execution_id: UUID | None
    created_at: datetime


class IntegrationOverview(BaseModel):
    connectors: list[ConnectorInfo]
    connections: list[Integration]
    simulated: bool


class ConnectWithKey(BaseModel):
    name: Name
    values: dict[str, Annotated[SecretStr, Field(max_length=2000)]]


class StartSignIn(BaseModel):
    name: Name
    # Sign in again for a connection that exists.
    integration_id: UUID | None = None


class SignInUrl(BaseModel):
    url: str


class CompleteSignIn(BaseModel):
    state: Annotated[str, text(200, 20)]
    code: Annotated[str, text(4000, 1)]
    # QuickBooks says here which company was chosen.
    realm: Annotated[str, text(40)] = ""


class UpdateIntegration(BaseModel):
    name: Name
    enabled: bool
    audience: Literal["mine", "company"]
    agent_ids: list[UUID] = []


class TestResult(BaseModel):
    working: bool
    message: str
    # A few results, so that a person can see that it is the right account. Not saved.
    sample: list[dict[str, str]]
    integration: Integration


class Background(Protocol):
    """Opens short transactions. Nothing is held while a service answers."""

    def settle(self) -> AbstractAsyncContextManager[Scope]: ...


class Session(Background, Protocol):
    """The same, for somebody in particular."""

    def open(self) -> AbstractAsyncContextManager[WorkspaceContext]: ...


# Planned, with nothing behind them yet. Shown so that nobody expects them to work.
_PLANNED = (
    ("invitations", "Calendar invitations", "calendar", "Imboni only reads for now."),
    ("update_crm", "Changing CRM and shop records", "sales", "Imboni only reads for now."),
    ("n8n", "Built-in n8n", "other", "Workflows can already send to an n8n webhook."),
)
_SELECT = """
    select i.*, i.connected_by = %(user)s as is_mine,
      coalesce(nullif(u.full_name, ''), u.email, 'Former member') as connected_by_name,
      coalesce((select jsonb_agg(jsonb_build_object('id', a.id, 'name', a.display_name)
          order by lower(a.display_name)) from app.integration_agents l
        join app.agents a on a.id = l.agent_id where l.connection_id = i.id), '[]') as agents
    from app.integration_connections i left join app.users u on u.id = i.connected_by
    where i.tenant_id = %(tenant)s
"""


# Looking ------------------------------------------------------------------------------


def _connector(code: str) -> Connector:
    found = CONNECTORS.get(code)
    if found is None:
        raise AppError(404, "connector_not_found", "Imboni can't connect to this service.")
    return found


def _info(services: Services, connector: Connector) -> ConnectorInfo:
    return ConnectorInfo(
        code=connector.code,
        name=connector.name,
        category=connector.category,
        description=connector.description,
        access=connector.access,
        status="available" if services.ready(connector) else "needs_setup",
        sign_in="oauth" if connector.oauth else "key",
        scopes=list(connector.oauth.scopes) if connector.oauth else [],
        fields=[FieldInfo(**vars(f)) for f in connector.fields],
        actions=[
            ActionInfo(code=a.code, name=a.name, asks_for=a.asks_for) for a in connector.actions
        ],
        sends_email=connector.send is not None,
    )


async def overview(ctx: WorkspaceContext, services: Services) -> IntegrationOverview:
    """Someone who doesn't manage integrations sees their own and the company's."""
    rows = await fetch_all(
        ctx.conn,
        _SELECT + " and (%(manage)s or i.connected_by = %(user)s or i.audience = 'company')"
        " order by i.status = 'disconnected', lower(i.name), i.created_at",
        {
            "tenant": ctx.tenant_id,
            "user": ctx.user_id,
            "manage": ctx.can(Permission.INTEGRATIONS_MANAGE),
        },
    )
    planned = [
        ConnectorInfo(
            code=code,
            name=name,
            category=category,
            description=description,
            access="",
            status="planned",
            sign_in="key",
            scopes=[],
            fields=[],
            actions=[],
            sends_email=False,
        )
        for code, name, category, description in _PLANNED
    ]
    return IntegrationOverview(
        connectors=[_info(services, c) for c in CONNECTORS.values()] + planned,
        connections=[Integration.model_validate(row) for row in rows],
        simulated=services.outside.simulated,
    )


async def _row(ctx: WorkspaceContext, integration_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        ctx.conn,
        _SELECT + " and i.id = %(id)s",
        {"tenant": ctx.tenant_id, "user": ctx.user_id, "id": integration_id},
    )
    if row is None:
        raise AppError(404, "integration_not_found", "This connection was not found.")
    return dict(row)


async def events(ctx: WorkspaceContext, integration_id: UUID) -> list[IntegrationEvent]:
    await _row(ctx, integration_id)
    rows = await fetch_all(
        ctx.conn,
        "select * from app.integration_events where tenant_id = %s and connection_id = %s"
        " order by id desc limit 100",
        (ctx.tenant_id, integration_id),
    )
    return [IntegrationEvent.model_validate(row) for row in rows]


# Credentials --------------------------------------------------------------------------


def _bound(integration_id: UUID) -> str:
    return f"integration:{integration_id}"


def _seal(services: Services, scope: Scope, integration_id: UUID, secret: dict[str, str]) -> bytes:
    return services.vault.encrypt(scope.tenant_id, _bound(integration_id), json.dumps(secret))


def _open(services: Services, scope: Scope, row: dict[str, Any]) -> dict[str, str]:
    try:
        plain = services.vault.decrypt(
            scope.tenant_id, _bound(row["id"]), bytes(row["secret_ciphertext"])
        )
    except AppError as exc:
        raise AppError(
            409, "integration_unreadable", "The saved sign-in can't be read. Connect it again."
        ) from exc
    secret: dict[str, str] = json.loads(plain)
    return secret


def _expiry(seconds: Any) -> datetime | None:
    return datetime.now(UTC) + timedelta(seconds=int(seconds)) if seconds else None


async def _token(services: Services, oauth: OAuth, form: dict[str, str]) -> dict[str, Any]:
    client_id, client_secret = services.apps[oauth.app]
    headers = {}
    if oauth.basic:
        pair = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
        headers["Authorization"] = f"Basic {pair}"
    else:
        form = {**form, "client_id": client_id, "client_secret": client_secret}
    answer = await services.outside.call("POST", oauth.token_url, form=form, headers=headers)
    if not isinstance(answer, dict) or not answer.get("access_token"):
        raise OutsideError("rejected", urlsplit(oauth.token_url).hostname or "The service")
    return answer


async def _renewed(
    services: Services, connector: Connector, secret: dict[str, str]
) -> tuple[dict[str, str], datetime | None]:
    if connector.exchange:
        token, seconds = await connector.exchange(services.outside, secret)
        return {**secret, "token": token}, _expiry(seconds)
    if connector.oauth is None or not secret.get("refresh_token"):
        raise OutsideError("rejected", connector.name)
    if connector.oauth.app not in services.apps:
        raise AppError(503, "integration_needs_setup", f"{connector.name} isn't set up here.")
    try:
        answer = await _token(
            services,
            connector.oauth,
            {"grant_type": "refresh_token", "refresh_token": secret["refresh_token"]},
        )
    except OutsideError as exc:
        # A withdrawn sign-in is answered with 400 or 401.
        reason = "rejected" if exc.reason in ("unexpected", "not_allowed") else exc.reason
        raise OutsideError(reason, connector.name) from exc
    # Some services give a new refresh token each time, and the old one stops working.
    fresh = {"token": answer["access_token"]}
    fresh["refresh_token"] = answer.get("refresh_token") or secret["refresh_token"]
    return fresh, _expiry(answer.get("expires_in"))


async def _credentials(
    session: Background,
    services: Services,
    integration_id: UUID,
    stale: str | None = None,
) -> tuple[Connector, Account]:
    """Renews the token if it is about to end, or if the service rejected `stale`.

    The one place that waits for a service with a transaction open. It locks only this
    connection: two renewals at once would each cancel the other's token."""
    async with session.settle() as scope:
        row = await fetch_one(
            scope.conn,
            "select * from app.integration_connections where id = %s and tenant_id = %s for update",
            (integration_id, scope.tenant_id),
        )
        if row is None or row["secret_ciphertext"] is None:
            raise AppError(409, "integration_gone", "This connection was disconnected.")
        connector = _connector(row["connector"])
        secret = _open(services, scope, dict(row))
        ends = row["secret_expires_at"]
        ending = ends is not None and ends < datetime.now(UTC) + timedelta(minutes=2)
        if ending or "token" not in secret or secret["token"] == stale:
            secret, ends = await _renewed(services, connector, secret)
            await scope.conn.execute(
                "update app.integration_connections set secret_ciphertext = %s,"
                " secret_expires_at = %s where id = %s and tenant_id = %s",
                (
                    _seal(services, scope, integration_id, secret),
                    ends,
                    integration_id,
                    scope.tenant_id,
                ),
            )
            await _note(scope, integration_id, "renewed", True, "Renewed the sign-in", "Imboni")
        return connector, Account(services.outside, secret["token"], row["settings"])


async def _note(
    scope: Scope,
    integration_id: UUID,
    kind: EventKind,
    succeeded: bool,
    message: str,
    actor: str,
    execution_id: UUID | None = None,
) -> None:
    await scope.conn.execute(
        "insert into app.integration_events (tenant_id, connection_id, kind, succeeded, message,"
        " actor, execution_id) values (%s, %s, %s, %s, %s, %s, %s)",
        (
            scope.tenant_id,
            integration_id,
            kind,
            succeeded,
            message[:500],
            actor[:200],
            execution_id,
        ),
    )


async def _actor(ctx: WorkspaceContext) -> str:
    row = await fetch_one(
        ctx.conn,
        "select coalesce(nullif(full_name, ''), email) as name from app.users where id = %s",
        (ctx.user_id,),
    )
    name = row["name"] if row else ""
    return f"{ctx.agent.name} (AI) for {name}" if ctx.agent else name


def _failure(exc: OutsideError) -> AppError:
    status = 503 if exc.reason in ("busy", "unreachable") else 422
    return AppError(status, f"integration_{exc.reason}", str(exc))


# Connecting ---------------------------------------------------------------------------


async def _save_new(
    session: Session,
    services: Services,
    connector: Connector,
    name: str,
    account: Account,
    secret: dict[str, str],
    expires_at: datetime | None,
    scopes: list[str],
    integration_id: UUID | None = None,
) -> Integration:
    """Only what the service itself has just accepted is ever saved."""
    try:
        who = await connector.identify(account)
    except OutsideError as exc:
        raise _failure(exc) from exc
    except (KeyError, TypeError, AttributeError) as exc:
        raise _failure(OutsideError("unexpected", connector.name)) from exc
    async with session.open() as ctx:
        ctx = await lock_workspace(ctx, Permission.INTEGRATIONS_MANAGE)
        known = integration_id is not None
        if integration_id is not None:
            before = await _row(ctx, integration_id)
            if before["connector"] != connector.code:
                raise AppError(409, "other_service", "This connection is for another service.")
        else:
            integration_id = uuid4()
        if not known or before["status"] == "disconnected":
            await entitlements.require_free_integration(ctx)
        values = {
            "id": integration_id,
            "tenant": ctx.tenant_id,
            "connector": connector.code,
            "name": name,
            "account": who.label,
            "settings": Jsonb({**account.settings, **who.settings}),
            "scopes": scopes,
            "secret": _seal(services, ctx, integration_id, secret),
            "expires": expires_at,
            "simulated": services.outside.simulated,
            "user": ctx.user_id,
        }
        try:
            async with ctx.conn.transaction():
                await ctx.conn.execute(
                    "update app.integration_connections set status = 'authenticated',"
                    " name = %(name)s, account = %(account)s, settings = %(settings)s,"
                    " scopes = %(scopes)s, secret_ciphertext = %(secret)s,"
                    " secret_expires_at = %(expires)s, simulated = %(simulated)s,"
                    # Another person's account: only for their own work, until they decide.
                    " audience = case when connected_by = %(user)s then audience else 'mine' end,"
                    " connected_by = %(user)s, tested_at = null, last_error = null"
                    " where id = %(id)s and tenant_id = %(tenant)s"
                    if known
                    else "insert into app.integration_connections (id, tenant_id, connector, name,"
                    " status, account, settings, scopes, secret_ciphertext, secret_expires_at,"
                    " simulated, connected_by) values (%(id)s, %(tenant)s, %(connector)s,"
                    " %(name)s, 'authenticated', %(account)s, %(settings)s, %(scopes)s,"
                    " %(secret)s, %(expires)s, %(simulated)s, %(user)s)",
                    values,
                )
        except UniqueViolation as exc:
            raise AppError(
                409, "name_taken", "There is already a connection with this name."
            ) from exc
        message = f"{connector.name} accepted the sign-in"
        await _note(ctx, integration_id, "connected", True, message, await _actor(ctx))
        await _record(ctx, "integration.connected", integration_id, name, {"to": connector.name})
        return Integration.model_validate(await _row(ctx, integration_id))


async def _record(
    ctx: WorkspaceContext, action: str, target: UUID, name: str, details: dict[str, Any]
) -> None:
    await audit.record(
        ctx,
        action,
        target_type="integration",
        target_id=target,
        target_label=name,
        details=details,
    )


async def _require_ready(services: Services, connector: Connector) -> None:
    if not services.ready(connector):
        raise AppError(
            503,
            "integration_needs_setup",
            f"{connector.name} isn't set up on this server yet, so nobody can connect to it.",
        )


async def connect_with_key(
    session: Session, services: Services, code: str, body: ConnectWithKey
) -> Integration:
    connector = _connector(code)
    if not connector.fields:
        raise AppError(409, "sign_in_needed", "Sign in at this service instead.")
    await _require_ready(services, connector)
    values = {}
    for wanted in connector.fields:
        given = body.values.get(wanted.code)
        value = given.get_secret_value().strip() if given else ""
        if wanted.required and not value:
            raise AppError(422, "field_missing", f"Enter this: {wanted.label}.")
        if not value.isascii() or not value.isprintable():
            raise AppError(422, "invalid_value", f"This doesn't look right: {wanted.label}.")
        values[wanted.code] = value
    try:
        values = connector.clean(values)
    except ValueError as exc:
        raise AppError(422, "invalid_value", str(exc)) from exc
    hidden = {f.code for f in connector.fields if f.secret}
    settings = {k: v for k, v in values.items() if k not in hidden}
    secret, expires_at = {"token": values.get("key", "")}, None
    if connector.exchange:
        try:
            secret, expires_at = await _renewed(services, connector, values)
        except OutsideError as exc:
            raise _failure(exc) from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise _failure(OutsideError("unexpected", connector.name)) from exc
    account = Account(services.outside, secret["token"], settings)
    return await _save_new(session, services, connector, body.name, account, secret, expires_at, [])


def _hash(state: str) -> bytes:
    return hashlib.sha256(state.encode()).digest()


async def start_sign_in(
    ctx: WorkspaceContext, services: Services, code: str, body: StartSignIn
) -> SignInUrl:
    ctx = await lock_workspace(ctx, Permission.INTEGRATIONS_MANAGE)
    connector = _connector(code)
    if connector.oauth is None:
        raise AppError(409, "key_needed", "This service is connected with a key instead.")
    await _require_ready(services, connector)
    known = await _row(ctx, body.integration_id) if body.integration_id else None
    # Nobody should sign in somewhere only to hear afterwards that there is no place left.
    if known is None or known["status"] == "disconnected":
        await entitlements.require_free_integration(ctx)
    oauth = connector.oauth
    # The company's id only tells the web app where to go on. The random part is the secret.
    state = f"{ctx.tenant_id}.{secrets.token_urlsafe(32)}"
    verifier = secrets.token_urlsafe(64)
    await ctx.conn.execute(
        "insert into app.integration_sign_ins (state_hash, tenant_id, user_id, connector, name,"
        " connection_id, secret_ciphertext, expires_at)"
        " values (%s, %s, %s, %s, %s, %s, %s, now() + interval '10 minutes')",
        (
            _hash(state),
            ctx.tenant_id,
            ctx.user_id,
            code,
            body.name,
            body.integration_id,
            services.vault.encrypt(ctx.tenant_id, f"sign_in:{ctx.user_id}", verifier),
        ),
    )
    query = {
        "response_type": "code",
        "client_id": services.apps[oauth.app][0],
        "redirect_uri": services.return_url,
        "scope": ("," if oauth.app == "slack" else " ").join(oauth.scopes),
        "state": state,
        **oauth.extra,
    }
    if oauth.pkce:
        digest = hashlib.sha256(verifier.encode()).digest()
        query["code_challenge"] = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        query["code_challenge_method"] = "S256"
    address = oauth.authorize_url
    if services.outside.test_server:
        address = services.outside.test_server.rstrip("/") + urlsplit(address).path
    return SignInUrl(url=f"{address}?{urlencode(query)}")


async def complete_sign_in(
    session: Session, services: Services, body: CompleteSignIn
) -> Integration:
    async with session.open() as ctx:
        # Used up in its own transaction, so that it can't be tried twice.
        row = await fetch_one(
            ctx.conn,
            "delete from app.integration_sign_ins where state_hash = %s and tenant_id = %s"
            " and user_id = %s and expires_at > now() returning *",
            (_hash(body.state), ctx.tenant_id, ctx.user_id),
        )
        if row is None:
            raise AppError(
                409,
                "sign_in_expired",
                "This sign-in has expired, was used already or was started by someone else."
                " Connect again.",
            )
        verifier = services.vault.decrypt(
            ctx.tenant_id, f"sign_in:{ctx.user_id}", bytes(row["secret_ciphertext"])
        )
    connector = _connector(row["connector"])
    oauth = connector.oauth
    assert oauth is not None  # noqa: S101 - start_sign_in() only saves these
    form = {
        "grant_type": "authorization_code",
        "code": body.code,
        "redirect_uri": services.return_url,
    }
    if oauth.pkce:
        form["code_verifier"] = verifier
    try:
        answer = await _token(services, oauth, form)
    except OutsideError as exc:
        raise _failure(exc) from exc
    settings = {}
    if oauth.app == "salesforce":
        settings["instance_url"] = str(answer.get("instance_url", ""))
    if oauth.app == "quickbooks":
        settings["realm"] = body.realm
    secret = {"token": answer["access_token"]}
    if answer.get("refresh_token"):
        secret["refresh_token"] = answer["refresh_token"]
    # What the person really allowed can be less than what was asked for.
    granted = str(answer.get("scope") or "").replace(",", " ").split() or list(oauth.scopes)
    return await _save_new(
        session,
        services,
        connector,
        row["name"],
        Account(services.outside, secret["token"], settings),
        secret,
        _expiry(answer.get("expires_in")),
        granted,
        row["connection_id"],
    )


# Changing and disconnecting -----------------------------------------------------------


async def update(
    ctx: WorkspaceContext, integration_id: UUID, body: UpdateIntegration
) -> Integration:
    ctx = await lock_workspace(ctx, Permission.INTEGRATIONS_MANAGE)
    before = await _row(ctx, integration_id)
    if before["status"] == "disconnected":
        raise AppError(409, "integration_gone", "This connection was disconnected.")
    if body.audience == "company" != before["audience"] and not before["is_mine"]:
        raise not_allowed("Only the person whose account it is can share it with the company.")
    old = {UUID(a["id"]) for a in before["agents"]}
    new = set(body.agent_ids)
    known = await fetch_one(
        ctx.conn,
        "select count(*) as n from app.agents where tenant_id = %s and id = any(%s)"
        " and status <> 'archived'",
        (ctx.tenant_id, list(new - old)),
    )
    if known is None or known["n"] != len(new - old):
        raise AppError(422, "invalid_reference", "Choose AI employees of this company.")
    try:
        async with ctx.conn.transaction():
            await ctx.conn.execute(
                "update app.integration_connections set name = %s, enabled = %s, audience = %s"
                " where id = %s and tenant_id = %s",
                (body.name, body.enabled, body.audience, integration_id, ctx.tenant_id),
            )
    except UniqueViolation as exc:
        raise AppError(409, "name_taken", "There is already a connection with this name.") from exc
    await ctx.conn.execute(
        "delete from app.integration_agents where tenant_id = %s and connection_id = %s"
        " and not agent_id = any(%s)",
        (ctx.tenant_id, integration_id, list(new)),
    )
    for agent_id in new - old:
        await ctx.conn.execute(
            "insert into app.integration_agents (tenant_id, connection_id, agent_id)"
            " values (%s, %s, %s)",
            (ctx.tenant_id, integration_id, agent_id),
        )
    after = Integration.model_validate(await _row(ctx, integration_id))
    changes = audit.changes(
        Integration.model_validate(before), after, ("name", "enabled", "audience", "agents")
    )
    if changes:
        message = "Changed: " + ", ".join(changes)
        await _note(ctx, integration_id, "changed", True, message, await _actor(ctx))
        await _record(ctx, "integration.updated", integration_id, after.name, changes)
    return after


async def disconnect(session: Session, services: Services, integration_id: UUID) -> Integration:
    """Deletes the credentials here first. Then asks the service to end the sign-in too."""
    async with session.open() as ctx:
        ctx = await lock_workspace(ctx, Permission.INTEGRATIONS_MANAGE)
        before = await _row(ctx, integration_id)
        if before["status"] == "disconnected":
            return Integration.model_validate(before)
        try:
            secret = _open(services, ctx, before)
        except AppError:
            secret = {}
        await ctx.conn.execute(
            "update app.integration_connections set status = 'disconnected',"
            " secret_ciphertext = null, secret_expires_at = null, tested_at = null"
            " where id = %s and tenant_id = %s",
            (integration_id, ctx.tenant_id),
        )
        await ctx.conn.execute(
            "delete from app.integration_agents where tenant_id = %s and connection_id = %s",
            (ctx.tenant_id, integration_id),
        )
        actor = await _actor(ctx)
        await _record(ctx, "integration.disconnected", integration_id, before["name"], {})
    connector = CONNECTORS.get(before["connector"])
    message = "Deleted the saved sign-in"
    ended = True
    if connector and connector.oauth and connector.oauth.revoke_url and secret:
        try:
            await services.outside.call(
                "POST",
                connector.oauth.revoke_url,
                form={"token": secret.get("refresh_token") or secret["token"]},
            )
            message += f", and {connector.name} ended it too"
        except OutsideError:
            ended = False
            message += f". {connector.name} didn't confirm: also remove Imboni in your account"
    elif connector:
        message += f". To end it at {connector.name} too, remove Imboni or the key there"
    async with session.open() as ctx:
        await _note(ctx, integration_id, "disconnected", ended, message, actor)
        return Integration.model_validate(await _row(ctx, integration_id))


# Using --------------------------------------------------------------------------------


async def _attempt(
    session: Background,
    services: Services,
    integration_id: UUID,
    ask: Callable[[Connector, Account], Awaitable[list[Item]]],
) -> list[Item]:
    """If the service rejects the token, it is renewed once."""
    connector, account = await _credentials(session, services, integration_id)
    try:
        try:
            return await ask(connector, account)
        except OutsideError as exc:
            if exc.reason != "rejected":
                raise
        connector, account = await _credentials(session, services, integration_id, account.token)
        return await ask(connector, account)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise OutsideError("unexpected", connector.name) from exc


async def _finish(
    scope: Scope,
    integration_id: UUID,
    kind: EventKind,
    message: str,
    actor: str,
    error: OutsideError | None,
    execution_id: UUID | None = None,
) -> None:
    """A rejected sign-in needs a person. Other failures don't change what is known."""
    await scope.conn.execute(
        "update app.integration_connections set last_error = %(error)s,"
        " status = case when status = 'disconnected' then status"
        "   when %(rejected)s then 'error' when %(tested)s then 'operational'"
        "   when %(kind)s = 'tested' then 'authenticated' else status end,"
        " tested_at = case when status = 'disconnected' or %(kind)s <> 'tested' then tested_at"
        "   when %(tested)s then now() else null end,"
        " last_used_at = case when %(kind)s = 'used' then now() else last_used_at end"
        " where id = %(id)s and tenant_id = %(tenant)s",
        {
            "error": str(error) if error else None,
            "rejected": error is not None and error.reason == "rejected",
            "tested": kind == "tested" and error is None,
            "kind": kind,
            "id": integration_id,
            "tenant": scope.tenant_id,
        },
    )
    await _note(scope, integration_id, kind, error is None, message, actor, execution_id)


def _as_action(
    connector: Connector, email: Email
) -> Callable[[Account, str], Awaitable[list[Item]]]:
    async def run(account: Account, _: str) -> list[Item]:
        assert connector.send is not None  # noqa: S101 - the callers look first
        await connector.send(account, email)
        return []

    return run


async def test(session: Session, services: Services, integration_id: UUID) -> TestResult:
    """Runs the connector's first action for real. One that sends email sends a real one, to the
    person who tests it."""
    async with session.open() as ctx:
        row = await _row(ctx, integration_id)
        if row["status"] == "disconnected":
            raise AppError(409, "integration_gone", "This connection was disconnected.")
        if row["audience"] == "mine" and not row["is_mine"]:
            # The sample would show someone else's mailbox.
            raise not_allowed("Only the person whose account it is can test it.")
        actor = await _actor(ctx)
        me = await fetch_one(ctx.conn, "select email from app.users where id = %s", (ctx.user_id,))
        assert me is not None  # noqa: S101 - they are signed in
    connector = _connector(row["connector"])
    if connector.send:
        email = Email(
            me["email"],
            "Imboni can send you emails",
            "This is a test. Notifications from Imboni will arrive like this.",
            f"imboni-test-{uuid4()}",
        )
        action = Action("send", "Sending", "", _as_action(connector, email))
    else:
        action = connector.actions[0]
    error: OutsideError | None = None
    found: list[Item] = []
    try:
        found = await _attempt(session, services, integration_id, lambda _, a: action.run(a, ""))
    except OutsideError as exc:
        error = exc
    found_text = f"sent to {me['email']}" if connector.send else f"{len(found)} found"
    message = str(error) if error else f"{action.name} worked: {found_text}"
    async with session.open() as ctx:
        await _finish(ctx, integration_id, "tested", message, actor, error)
        return TestResult(
            working=error is None,
            message=message,
            sample=found[:3],
            integration=Integration.model_validate(await _row(ctx, integration_id)),
        )


@dataclass(frozen=True)
class Usable:
    id: UUID
    name: str
    connector: Connector


async def usable(ctx: WorkspaceContext, agent_id: UUID) -> list[Usable]:
    """What this AI employee may use for this person, right now."""
    rows = await fetch_all(
        ctx.conn,
        "select i.id, i.name, i.connector from app.integration_connections i"
        " join app.integration_agents l on l.connection_id = i.id and l.agent_id = %s"
        " where i.tenant_id = %s and i.enabled and i.status = 'operational'"
        " and (i.audience = 'company' or i.connected_by = %s) order by lower(i.name)",
        (agent_id, ctx.tenant_id, ctx.user_id),
    )
    return [
        Usable(r["id"], r["name"], CONNECTORS[r["connector"]])
        for r in rows
        if r["connector"] in CONNECTORS and CONNECTORS[r["connector"]].actions
    ]


async def require_usable(ctx: WorkspaceContext, agent_id: UUID, integration_id: UUID) -> Usable:
    found = next((u for u in await usable(ctx, agent_id) if u.id == integration_id), None)
    if found is None:
        raise AppError(
            403, "integration_not_allowed", "You may not use this connection, or it isn't working."
        )
    return found


async def ask(
    session: Session,
    services: Services,
    *,
    agent_id: UUID,
    integration_id: UUID,
    action_code: str,
    words: str,
    execution_id: UUID,
) -> list[Item]:
    """For an AI employee. Call it without a transaction open."""
    async with session.open() as ctx:
        chosen = await require_usable(ctx, agent_id, integration_id)
        actor = await _actor(ctx)
    action = next((a for a in chosen.connector.actions if a.code == action_code), None)
    if action is None:
        raise AppError(422, "unknown_action", "This connection doesn't have that action.")
    error: OutsideError | None = None
    found: list[Item] = []
    try:
        found = await _attempt(session, services, integration_id, lambda _, a: action.run(a, words))
    except OutsideError as exc:
        error = exc
    message = f"{action.name}: " + (str(error) if error else f"{len(found)} found")
    async with session.settle() as scope:
        await _finish(scope, integration_id, "used", message, actor, error, execution_id)
    if error:
        raise _failure(error)
    return found


@dataclass(frozen=True)
class Sent:
    # again: it surely didn't go out. unknown: it may have, and a second one would be a nuisance.
    outcome: Literal["sent", "again", "failed", "unknown"]
    message: str = ""


async def send_email(
    session: Background, services: Services, integration_id: UUID, email: Email
) -> Sent:
    """For notifications. Call it without a transaction open."""
    connector: Connector | None = None
    try:
        connector, _ = await _credentials(session, services, integration_id)
        send = _as_action(connector, email)
        await _attempt(session, services, integration_id, lambda _, a: send(a, ""))
    except AppError as exc:
        return Sent("again" if exc.status == 503 else "failed", exc.message)
    except OutsideError as exc:
        async with session.settle() as scope:
            await _finish(scope, integration_id, "used", f"Sending an email: {exc}", "Imboni", exc)
        if exc.maybe_done and not (connector and connector.sends_once):
            return Sent("unknown", f"{exc} It may have arrived or not.")
        return Sent("again" if exc.reason in ("busy", "unreachable") else "failed", str(exc))
    async with session.settle() as scope:
        await _finish(scope, integration_id, "used", "Sent a notification", "Imboni", None)
    return Sent("sent")
