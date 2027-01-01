"""Runs one piece of work: prepare, plan, then think and act until there is a checked result.

LangGraph runs the steps and saves each one, so a run goes on where it stopped after a crash,
a restart or a wait for a person. The model only proposes; gateway.py decides and acts.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, TypedDict

import psycopg
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout
from pydantic import ValidationError

from imboni.ai.types import Reply, Request, ToolSpec, Turn
from imboni.ai.types import Result as ToolResult
from imboni.core.context import LOCK_COMPANY, WorkspaceContext
from imboni.core.db import Pool, fetch_all
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.execution import daily_work, lifecycle, privacy
from imboni.modules.execution.base import REPORTING
from imboni.modules.execution.checkpoints import Checkpoints
from imboni.modules.execution.context import Plan, Result, brief
from imboni.modules.execution.gateway import (
    Rights,
    Run,
    carry_out,
    input_schema,
    load_run,
    offered,
    rights,
    rule_for,
)
from imboni.modules.execution.session import (
    Claim,
    LeaseLost,
    RunCancelled,
    RunSession,
    RunStopped,
)
from imboni.modules.execution.tools import BY_MODEL_NAME, model_name
from imboni.modules.integrations.service import Services
from imboni.modules.intelligence import metering, policy
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.metering import AIFailure, Answer, Purpose, Work
from imboni.modules.intelligence.routing import Need
from imboni.modules.tasks import details
from imboni.modules.tasks import service as tasks

log = logging.getLogger("imboni.engine")
SUBMIT = "submit_result"
_SUBMIT = ToolSpec(
    SUBMIT,
    "Finish the work with its result. Use it by itself, after every other tool has answered.",
    Result.model_json_schema(),
)


class State(TypedDict, total=False):
    system: str
    turns: list[Turn]
    steps: int
    reminded: bool
    waiting: bool
    result: dict[str, Any]


@dataclass
class Runner:
    session: RunSession
    ai: AI
    services: Services
    max_steps: int = 20

    # Steps -----------------------------------------------------------------------------

    async def prepare(self, state: State) -> State:
        async with self.session.open("update") as ctx:
            run, holder = await self._current(ctx)
            briefing = await brief(ctx, run, holder)
            await ctx.conn.execute(
                "update app.executions set agent_version = %s where id = %s and tenant_id = %s",
                (holder.agent.version, run.id, ctx.tenant_id),
            )
            await lifecycle.event(
                ctx, run.id, "context_loaded", "Loaded what it may use", details=briefing.loaded
            )
        return {
            "system": briefing.system,
            "turns": [{"role": "user", "text": briefing.request}],
            "steps": 0,
        }

    async def plan(self, state: State) -> State:
        async with self.session.open() as ctx:
            run, holder = await self._current(ctx)
            tools = {model_name(t.code): t for t in offered(ctx, holder, run)}
        ask = (
            f"{state['turns'][0]['text']}\n\nFirst, plan the work. Don't do it yet. Tools you can"
            f" plan with: {', '.join(tools) or 'none'}."
        )
        answer = await self._ask(
            run,
            holder,
            "plan",
            Request(
                system=state["system"],
                turns=[{"role": "user", "text": ask}],
                answer_schema=Plan.model_json_schema(),
                max_tokens=8_000,
            ),
            _is_plan,
        )
        plan = Plan.model_validate_json(answer.reply.text)
        steps = []
        for step in plan.steps[:12]:
            tool = BY_MODEL_NAME.get(step.tool or "")
            steps.append(
                {
                    "what": step.what[:500],
                    "tool": tool.code if tool else None,
                    # The platform's own rule, not the model's opinion.
                    "rule": rule_for(tool, holder, run.depth) if tool else None,
                }
            )
        saved_tools = sorted({s["tool"] for s in steps if s["tool"]})
        saved = {"steps": steps, "missing": [m[:300] for m in plan.missing[:10]]}
        async with self.session.open("update") as ctx:
            await ctx.conn.execute(
                "update app.executions set plan = %s where id = %s and tenant_id = %s",
                (Jsonb(saved), run.id, ctx.tenant_id),
            )
            await lifecycle.event(
                ctx, run.id, "planned", f"Planned {len(steps)} steps", origin="model"
            )
            await lifecycle.record(
                ctx, run.id, "run.planned", {"steps": len(steps), "tools": saved_tools}
            )
        lines = "\n".join(f"{n}. {s['what']}" for n, s in enumerate(steps, 1))
        first = f"{state['turns'][0]['text']}\n\nYour plan:\n{lines}\n\nNow do the work."
        return {"turns": [{"role": "user", "text": first}]}

    async def think(self, state: State) -> State:
        steps = state["steps"] + 1
        if steps > self.max_steps:
            raise RunStopped(
                "step_limit", f"It needed more than the {self.max_steps} steps your company allows."
            )
        async with self.session.open() as ctx:
            run, holder = await self._current(ctx)
            specs = [
                ToolSpec(model_name(t.code), t.description, input_schema(t))
                for t in offered(ctx, holder, run)
            ]
        turns = list(state["turns"])
        if steps == self.max_steps:
            turns.append({"role": "user", "text": "This is your last step. Use submit_result now."})
        answer = await self._ask(
            run,
            holder,
            "work",
            Request(
                system=state["system"],
                turns=turns,
                tools=[*specs, _SUBMIT],
                # A report on every department is long, and the model's thinking counts too.
                max_tokens=32_000 if run.part == "executive" else 16_000,
                timeout=600 if run.part == "executive" else 180,
            ),
            lambda reply: bool(reply.calls or reply.text),
        )
        reply = answer.reply
        turns.append(
            {
                "role": "assistant",
                "text": reply.text,
                "calls": reply.calls,
                "provider": answer.choice.model.provider,
                "raw": reply.raw,
            }
        )
        if reply.text:
            async with self.session.open("share") as ctx:
                await lifecycle.event(ctx, run.id, "note", reply.text[:2000], origin="model")
        if reply.calls:
            return {"turns": turns, "steps": steps}
        if state.get("reminded"):
            raise RunStopped("no_result", "It answered, but never submitted a result to check.")
        turns.append({"role": "user", "text": "Use submit_result to finish, or a tool to go on."})
        return {"turns": turns, "steps": steps, "reminded": True}

    async def act(self, state: State) -> State:
        calls = state["turns"][-1].get("calls", [])
        results: list[ToolResult] = []
        finished: dict[str, Any] | None = None
        for call in calls:
            if call["name"] == SUBMIT:
                checked = "Submit the result by itself, after the other tools have answered."
                if len(calls) == 1:
                    finished, checked = await self._check(call["arguments"])
                content, wrong = checked, finished is None
            else:
                outcome = await carry_out(self.session, self.ai, self.services, call)
                if outcome.waiting:
                    # Run again after the answer. Finished calls then return what they saved.
                    return {"waiting": True}
                content, wrong = outcome.content, outcome.is_error
            results.append(
                {"call_id": call["id"], "name": call["name"], "content": content, "is_error": wrong}
            )
        after: State = {
            "turns": [*state["turns"], {"role": "tool", "results": results}],
            "waiting": False,
        }
        if finished:
            after["result"] = finished
        return after

    async def wait(self, state: State) -> State:
        """The graph stops before this step. By the time it runs, there is an answer."""
        return {"waiting": False}

    # Helpers ---------------------------------------------------------------------------

    async def _current(self, ctx: WorkspaceContext) -> tuple[Run, Rights]:
        run = await load_run(ctx, self.session.claim.execution_id)
        return run, await rights(ctx, run)

    async def _ask(
        self, run: Run, holder: Rights, purpose: Purpose, request: Request, usable: Any
    ) -> Answer:
        agent = holder.agent
        answer = await metering.ask(
            self.session,
            self.ai,
            Work(purpose, agent.id, agent.department_id, run.task_id, run.id, run.root_id),
            Need(
                agent.model or None,
                agent.effort,
                run.complexity,
                capabilities=frozenset({"tools", "structured_answers"}),
            ),
            request,
            usable,
        )
        async with self.session.open("share") as ctx:
            for code, problem in answer.failed:
                await lifecycle.event(
                    ctx,
                    run.id,
                    "model_failed",
                    f"{code} didn't answer",
                    details={"model": code, "problem": problem},
                )
            model = answer.choice.model
            await lifecycle.event(
                ctx,
                run.id,
                "model_used",
                f"{'Planned' if purpose == 'plan' else 'Thought'} with {model.name}",
                details={
                    "provider": model.provider,
                    "model": model.code,
                    "answered_by": answer.reply.model,
                    "reason": answer.choice.reason,
                    "cost_micros": answer.cost_micros,
                },
            )
        return answer

    async def _check(self, arguments: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """The result must have the right shape, and may only cite passages this run was shown."""
        try:
            result = Result.model_validate(arguments)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()
            )
            return None, f"The result is not complete. {problems}"
        async with self.session.open() as ctx:
            rows = await fetch_all(
                ctx.conn,
                "select output from app.tool_calls where execution_id = %s and tenant_id = %s"
                " and status = 'succeeded' order by created_at",
                (self.session.claim.execution_id, ctx.tenant_id),
            )
            run, holder = await self._current(ctx)
            if run.part in REPORTING and not await daily_work.submitted(ctx, run.id):
                return None, "The report hasn't been submitted. Do that first."
        shown = {p["ref"]: p for r in rows for p in r["output"].get("passages", [])}
        unknown = [ref for ref in result.source_refs if ref not in shown]
        if unknown:
            return None, f"No search returned these refs: {', '.join(unknown)}. Use real ones."
        evidence = {
            (e["type"], e["id"], e["did"]): e for r in rows for e in r["output"].get("evidence", [])
        }
        sources = [
            {
                k: shown[ref][k]
                for k in ("ref", "document_id", "document", "version", "place")
                if k in shown[ref]
            }
            for ref in dict.fromkeys(result.source_refs)
        ]
        value = result.model_dump(exclude={"source_refs"})
        checked = {
            "sources": sources,
            "evidence": list(evidence.values()),
            "notice": holder.agent.notice,
        }
        return value | checked, "Accepted."


def _is_plan(reply: Reply) -> bool:
    try:
        return bool(Plan.model_validate_json(reply.text).steps)
    except ValidationError:
        return False


def _graph(runner: Runner) -> Any:
    graph = StateGraph(State)
    for name in ("prepare", "plan", "think", "act", "wait"):
        graph.add_node(name, getattr(runner, name))
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "plan")
    graph.add_edge("plan", "think")
    graph.add_conditional_edges(
        "think", lambda s: "act" if s["turns"][-1]["role"] == "assistant" else "think"
    )
    graph.add_conditional_edges(
        "act", lambda s: END if s.get("result") else "wait" if s["waiting"] else "think"
    )
    graph.add_edge("wait", "act")
    return graph.compile(checkpointer=Checkpoints(runner.session), interrupt_before=["wait"])


async def _finish(session: RunSession, result: dict[str, Any]) -> None:
    async with session.open("update") as ctx:
        run = await load_run(ctx, session.claim.execution_id)
        # The coordinator closes the work of an initiative, and a workflow that of its steps.
        own = run.parent_id is None and run.part is None and not run.is_step
        if own and ctx.can(Permission.TASKS_READ):
            task = await tasks.get(ctx, run.task_id)
            holder = await rights(ctx, run)
            if task.can_set_status and task.status in ("open", "in_progress", "blocked"):
                if result["outcome"] == "needs_person":
                    await tasks.set_status(ctx, run.task_id, "blocked")
                elif run.comment_id:
                    pass  # an answer in a conversation doesn't end the task
                elif (
                    holder.level("internal_work")
                    in ("approved_autonomous", "controlled_autonomous")
                    and not task.waiting_for
                    and not task.open_subtasks
                ):
                    await tasks.set_status(ctx, run.task_id, "done")
                # Otherwise it only prepares work, so a person marks the task as done.
        if run.part in REPORTING:
            await tasks.set_status(ctx, run.task_id, "done")
        if run.comment_id and ctx.can(Permission.TASKS_READ):
            await _reply(ctx, run, result)
        await lifecycle.succeeded(ctx, run.id, result)


async def _reply(ctx: WorkspaceContext, run: Run, result: dict[str, Any]) -> None:
    """Puts the answer in the task's conversation. Everyone who sees the task can read that, so
    an answer from restricted files or records stays in the work itself."""
    questions = "\n".join(f"- {q}" for q in result["open_questions"])
    parts = [result["answer"] or result["summary"], questions and f"Still open:\n{questions}"]
    if await privacy.is_private(ctx, run.id):
        parts = [
            "My answer uses files or records that not everyone here may see. You can read it in"
            " the work itself, under AI work on this task."
        ]
    ending = f"\n\n{result['notice']}" if result.get("notice") else ""
    text = "\n\n".join(part for part in parts if part)
    room = 5000 - len(ending)
    if len(text) > room:
        cut = "… The rest is in the work itself."
        text = text[: room - len(cut)] + cut
    await details.comment(
        ctx, run.task_id, details.AddComment(body=text + ending, reply_to_id=run.comment_id)
    )


async def _work(session: RunSession, ai: AI, services: Services) -> None:
    async with session.open("share") as ctx:
        rules = await policy.get(ctx)
        if session.claim.recovered:
            await lifecycle.event(
                ctx,
                session.claim.execution_id,
                "recovered",
                "The engine stopped. Going on from the last saved step",
            )
    graph = _graph(Runner(session, ai, services, rules.max_steps))
    config: RunnableConfig = {
        "configurable": {"thread_id": str(session.claim.execution_id)},
        "recursion_limit": rules.max_steps * 4 + 20,
    }
    try:
        async with asyncio.timeout(rules.max_minutes * 60):
            before = await graph.aget_state(config)
            if not before.values.get("result"):
                await graph.ainvoke(
                    None if before.values else {"steps": 0}, config, durability="sync"
                )
            after = await graph.aget_state(config)
    except TimeoutError as exc:
        raise RunStopped(
            "took_too_long", f"It took longer than the {rules.max_minutes} minutes allowed."
        ) from exc
    if after.values.get("result"):
        await _finish(session, after.values["result"])
        return
    async with session.open("update") as ctx:
        await lifecycle.wait(ctx, session.claim.execution_id)


async def run_claim(
    pool: Pool, claim: Claim, ai: AI, services: Services, first_wait: float
) -> None:
    """Do one claimed piece of work. Always leaves the run in a state that can go on."""
    session, run_id = RunSession(pool, claim), claim.execution_id
    try:
        await _work(session, ai, services)
    except LeaseLost:
        log.warning("run %s is now with another engine", run_id)
    except RunCancelled:
        await _close(session, lambda scope: lifecycle.cancelled(scope, run_id))
    except RunStopped as exc:
        code, message = exc.code, exc.message
        await _close(session, lambda scope: lifecycle.failed(scope, run_id, code, message))
    except AppError as exc:
        error = exc
        if error.code == "ai_paused":
            await _close(session, lambda scope: lifecycle.release(scope, run_id))
        elif error.status == 503 and not (isinstance(error, AIFailure) and not error.temporary):
            await _close(
                session,
                lambda scope: lifecycle.try_again(
                    scope, run_id, error.code, error.message, first_wait
                ),
            )
        else:
            await _close(
                session, lambda scope: lifecycle.failed(scope, run_id, error.code, error.message)
            )
    except (psycopg.errors.DeadlockDetected, psycopg.errors.SerializationFailure):
        await _close(session, lambda scope: lifecycle.release(scope, run_id))
    except (psycopg.OperationalError, PoolTimeout):
        # The database is away. The lease runs out and the run is picked up again.
        log.exception("run %s lost the database", run_id)
    except Exception:
        log.exception("run %s failed unexpectedly", run_id)
        await _close(
            session,
            lambda scope: lifecycle.try_again(
                scope, run_id, "unexpected", "Something went wrong on our side.", first_wait
            ),
        )


async def _close(session: RunSession, change: Any) -> None:
    """Works even if the person who asked has left the company."""
    claim = session.claim
    async with session.settle() as scope:
        await scope.conn.execute(LOCK_COMPANY, (scope.tenant_id,))
        held = await scope.conn.execute(
            "select 1 from app.executions where id = %s and lease_token = %s for update",
            (claim.execution_id, claim.lease_token),
        )
        if held.rowcount:
            await change(scope)


async def give_back(pool: Pool, claim: Claim, cancelled: bool) -> None:
    session = RunSession(pool, claim)
    change = lifecycle.cancelled if cancelled else lifecycle.release
    await _close(session, lambda scope: change(scope, claim.execution_id))
