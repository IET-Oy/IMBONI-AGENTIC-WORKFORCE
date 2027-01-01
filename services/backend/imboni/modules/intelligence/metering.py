"""Every request to an AI provider goes through ask(): reserve, call, settle.

The most a call could cost is set aside before it starts, with the company locked, so
several calls at once can't overspend. No database connection is held during the call.
"""

import json
import logging
import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from typing import Any, Literal, Protocol
from uuid import UUID

from imboni.ai.models import MODELS, ProviderCode, cost_micros, most_it_could_cost
from imboni.ai.types import Problem, ProviderError, Reply, Request, Usage
from imboni.core.context import LOCK_COMPANY, Scope, WorkspaceContext, lock_workspace
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.modules.entitlements import service as entitlements
from imboni.modules.intelligence import policy
from imboni.modules.intelligence.connections import AI, connections, key_of
from imboni.modules.intelligence.routing import Choice, Need, Refused, Situation, choose

log = logging.getLogger("imboni")
Purpose = Literal[
    "profile_draft", "profile_test", "plan", "work", "index", "search", "portrait", "check"
]


class Session(Protocol):
    """Opens short transactions. Each one checks access again."""

    def open(self) -> AbstractAsyncContextManager[WorkspaceContext]: ...

    def settle(self) -> AbstractAsyncContextManager[Scope]:
        """For recording what a call cost, which must happen even if the work was stopped."""
        ...


@dataclass(frozen=True)
class Work:
    """What a request is for, so its cost can be found again."""

    purpose: Purpose
    agent_id: UUID | None = None
    department_id: UUID | None = None
    task_id: UUID | None = None
    execution_id: UUID | None = None
    # The whole tree of delegated work shares one budget.
    root_id: UUID | None = None


@dataclass(frozen=True)
class Answer:
    reply: Reply
    choice: Choice
    cost_micros: int
    # Models that were tried first, and what went wrong.
    failed: tuple[tuple[str, Problem], ...] = ()


FAILURES: dict[Problem, AppError] = {
    "credentials": AppError(
        503, "ai_credentials_rejected", "The AI provider rejected the credentials."
    ),
    "busy": AppError(503, "ai_busy", "The AI provider is busy. Try again in a minute."),
    "declined": AppError(422, "ai_declined", "The AI provider declined this request."),
    "too_long": AppError(
        422, "ai_answer_too_long", "The answer was too long. Ask for less at once."
    ),
}
_UNAVAILABLE = AppError(
    503, "ai_unavailable", "The AI provider didn't answer. Nothing was saved. Try again."
)


class AIFailure(AppError):
    def __init__(self, problem: Problem) -> None:
        error = FAILURES.get(problem, _UNAVAILABLE)
        super().__init__(error.status, error.code, error.message)
        self.temporary = ProviderError(problem).temporary


_REFUSED = {"ai_awaiting_credentials": 503, "ai_model_not_allowed": 403, "ai_budget_reached": 409}


async def money_left(ctx: Scope, work: Work) -> tuple[int, int]:
    """What may still be spent on this work: in total, and on the platform's keys."""
    row = await fetch_one(
        ctx.conn,
        f"""
        with month as (
          select * from app.ai_requests where tenant_id = %(tenant)s and {policy.MONTH})
        select least(
          p.monthly_budget_micros - (select {policy.SPENT} from month),
          case when %(root)s::uuid is not null then p.run_budget_micros
            - (select {policy.SPENT} from app.ai_requests r where r.tenant_id = %(tenant)s
               and r.execution_id in (select id from app.executions
                 where tenant_id = %(tenant)s and root_id = %(root)s)) end,
          (select i.budget_micros - (select {policy.SPENT} from app.ai_requests r
              join app.tasks x on x.id = r.task_id
              where r.tenant_id = %(tenant)s and x.initiative_id = i.id)
            from app.tasks t join app.initiatives i on i.id = t.initiative_id
            where t.tenant_id = %(tenant)s and t.id = %(task)s),
          (select w.budget_micros - (select {policy.SPENT} from app.ai_requests r
              join app.tasks x on x.id = r.task_id
              where r.tenant_id = %(tenant)s and x.workflow_run_id = w.id)
            from app.tasks t join app.workflow_runs w on w.id = t.workflow_run_id
            where t.tenant_id = %(tenant)s and t.id = %(task)s),
          (select b.monthly_micros - (select {policy.SPENT} from month where agent_id = %(agent)s)
            from app.ai_budgets b where b.tenant_id = %(tenant)s and b.agent_id = %(agent)s),
          (select b.monthly_micros - (select {policy.SPENT} from month
             where department_id = %(department)s)
            from app.ai_budgets b where b.tenant_id = %(tenant)s
              and b.department_id = %(department)s)) as own,
          (select n.monthly_ai_credit_usd * 1000000::bigint from app.subscriptions s
             join app.plans n on n.code = s.plan_code where s.tenant_id = %(tenant)s)
            - (select {policy.SPENT} from month where key_source = 'platform') as credit
        from app.ai_policies p where p.tenant_id = %(tenant)s
        """,  # noqa: S608 - constants
        {
            "tenant": ctx.tenant_id,
            "root": work.root_id,
            "agent": work.agent_id,
            "department": work.department_id,
            "task": work.task_id,
        },
    )
    assert row is not None  # noqa: S101 - every company has a policy
    return row["own"], row["credit"]


async def _unhealthy(ctx: WorkspaceContext) -> set[ProviderCode]:
    """Providers whose last three requests in ten minutes all failed on their side."""
    rows = await fetch_all(
        ctx.conn,
        """
        select provider from (
          select provider, status, error_code,
            row_number() over (partition by provider order by created_at desc) as n
          from app.ai_requests where tenant_id = %s and status <> 'started'
            and created_at > now() - interval '10 minutes') r
        where n <= 3 group by provider
        having count(*) = 3
          and bool_and(error_code in ('busy', 'unavailable', 'timeout', 'credentials'))
        """,
        (ctx.tenant_id,),
    )
    return {row["provider"] for row in rows}


async def require_not_paused(ctx: Scope) -> policy.Policy:
    rules = await policy.get(ctx)
    if rules.platform_paused:
        raise AppError(503, "ai_paused", "AI work is paused for every company at the moment.")
    if rules.paused:
        raise AppError(409, "ai_paused", "Your company has paused AI work.")
    return rules


async def require_provider(ctx: WorkspaceContext, ai: AI) -> None:
    if not any(c.usable for c in (await connections(ctx, ai.providers)).values()):
        raise AppError(
            503,
            "ai_awaiting_credentials",
            "No AI provider is connected yet. An administrator can add a key in AI settings.",
        )


async def _reserve(
    session: Session, ai: AI, work: Work, need: Need, tried: list[str]
) -> tuple[UUID, Choice, str]:
    async with session.open() as ctx:
        ctx = await lock_workspace(ctx)
        rules = await require_not_paused(ctx)
        await require_provider(ctx, ai)
        if work.purpose in ("profile_draft", "profile_test"):
            await entitlements.require_ai_request(ctx)
        plan = await entitlements.ai_plan(ctx)
        found = await connections(ctx, ai.providers)
        own, credit = await money_left(ctx, work)
        situation = Situation(
            usable={
                c.provider
                for c in found.values()
                # With the plan's credit spent, a company's own key still works.
                if c.usable and (c.key_source == "company" or credit > 0)
            },
            fallback=rules.fallback,
            max_tier=plan.max_model_tier,
            money_left=own,
            unhealthy=await _unhealthy(ctx),
            tried=tried,
        )
        if not situation.usable:
            raise AppError(
                409, "ai_credit_used", "This month's AI credit on your plan has been used."
            )
        choice = choose(need, situation)
        if isinstance(choice, Refused):
            raise AppError(_REFUSED[choice.code], choice.code, choice.reason)
        model = choice.model
        most = most_it_could_cost(model, need.characters, need.max_tokens)
        connection = found[model.provider]
        if connection.key_source == "platform" and most > credit:
            raise AppError(
                409, "ai_credit_used", "Too little of this month's AI credit is left on your plan."
            )
        key = key_of(ctx, ai, connection)
        row = await fetch_one(
            ctx.conn,
            "insert into app.ai_requests (tenant_id, purpose, provider, model, requested_by,"
            " execution_id, agent_id, department_id, task_id, key_source, simulated,"
            " reserved_micros) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " returning id",
            (
                ctx.tenant_id,
                work.purpose,
                model.provider,
                model.code,
                ctx.user_id,
                work.execution_id,
                work.agent_id,
                work.department_id,
                work.task_id,
                connection.key_source,
                ai.providers.simulated,
                most,
            ),
        )
        assert row is not None  # noqa: S101 - insert returning always returns a row
        return row["id"], choice, key


class Settles(Protocol):
    def settle(self) -> AbstractAsyncContextManager[Scope]: ...


class Opens(Settles, Protocol):
    def open(self) -> AbstractAsyncContextManager[Scope]: ...


async def set_aside(
    session: Opens,
    ai: AI,
    work: Work,
    user_id: UUID,
    provider: ProviderCode,
    model: str,
    most: int,
    missing: str,
) -> tuple[UUID, str]:
    """For work that only one model can do, so there is nothing to choose or fall back to."""
    async with session.open() as scope:
        await scope.conn.execute(LOCK_COMPANY, (scope.tenant_id,))
        await require_not_paused(scope)
        connection = (await connections(scope, ai.providers))[provider]
        if not connection.usable:
            raise AppError(503, "ai_awaiting_credentials", missing)
        own, credit = await money_left(scope, work)
        if most > own:
            raise AppError(409, "ai_budget_reached", "The AI budget for this month is used.")
        if connection.key_source == "platform" and most > credit:
            raise AppError(
                409, "ai_credit_used", "This month's AI credit on your plan has been used."
            )
        row = await fetch_one(
            scope.conn,
            "insert into app.ai_requests (tenant_id, purpose, provider, model, requested_by,"
            " execution_id, agent_id, department_id, task_id, key_source, simulated,"
            " reserved_micros) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " returning id",
            (
                scope.tenant_id,
                work.purpose,
                provider,
                model,
                user_id,
                work.execution_id,
                work.agent_id,
                work.department_id,
                work.task_id,
                connection.key_source,
                ai.providers.simulated,
                most,
            ),
        )
        assert row is not None  # noqa: S101 - insert returning always returns a row
        return row["id"], key_of(scope, ai, connection)


async def settle(session: Settles, request_id: UUID, values: dict[str, Any]) -> None:
    async with session.settle() as ctx:
        await ctx.conn.execute(
            "update app.ai_requests set status = %(status)s, served_model = %(served_model)s,"
            " input_tokens = %(input)s, cached_tokens = %(cached)s, output_tokens = %(output)s,"
            " cost_micros = %(cost)s, latency_ms = %(latency)s, error_code = %(error)s,"
            " finished_at = now() where id = %(id)s and tenant_id = %(tenant)s",
            {**values, "id": request_id, "tenant": ctx.tenant_id},
        )


def _nothing_wrong(_: Reply) -> bool:
    return True


async def ask(
    session: Session,
    ai: AI,
    work: Work,
    need: Need,
    request: Request,
    is_usable: Callable[[Reply], bool] = _nothing_wrong,
) -> Answer:
    """Ask the chosen model, then the replacements the company allows."""
    size = len(request.system) + len(json.dumps(request.turns))
    size += sum(len(t.description) + len(json.dumps(t.schema)) for t in request.tools)
    need = replace(need, characters=size, max_tokens=request.max_tokens)
    failed: list[tuple[str, Problem]] = []
    while True:
        try:
            request_id, choice, key = await _reserve(
                session, ai, work, need, [code for code, _ in failed]
            )
        except AppError:
            if failed:  # no replacement left: the first failure is what people need to know
                raise AIFailure(failed[0][1]) from None
            raise
        model = choice.model
        started = time.monotonic()
        usage: Usage | None = None
        reply: Reply | None = None
        problem: Problem | None = None
        unknown = True
        try:
            reply = await ai.providers.respond(
                model.provider,
                key,
                replace(request, model=model.code, effort=need.effort_used),
            )
            usage, unknown = reply.usage, False
            if not is_usable(reply):
                problem = "unusable_answer"
        except ProviderError as exc:
            problem, usage, unknown = exc.problem, exc.usage, exc.cost_unknown
        finally:
            cost = 0
            if usage:
                # Priced as the model asked for, even if the provider answered with another.
                cost = cost_micros(MODELS.get(reply.model, model) if reply else model, usage)
            await settle(
                session,
                request_id,
                {
                    "status": "succeeded" if reply and not problem else "failed",
                    "served_model": reply.model if reply else None,
                    "input": usage
                    and usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens,
                    "cached": usage and usage.cache_read_tokens,
                    "output": usage and usage.output_tokens,
                    # Unknown stays empty, so the reserved amount keeps counting.
                    "cost": None if unknown and not usage else cost,
                    "latency": round((time.monotonic() - started) * 1000),
                    "error": problem or (None if reply else "stopped"),
                },
            )
        if reply and not problem:
            return Answer(reply, choice, cost, tuple(failed))
        assert problem is not None  # noqa: S101 - no reply means a problem
        failed.append((model.code, problem))
        if problem in ("invalid_request", "too_long") or len(failed) >= 3:
            raise AIFailure(problem)
