"""Every action of an AI employee passes through here. A model can only propose.

Each time, on current data: is the tool registered, chosen in the profile and allowed by the
department; does the input fit; may the person who asked do this; does the way of working
allow it; does a person have to approve, and did they approve exactly this. The effect and
its record are saved in one transaction, so an action happens once or not at all.
"""

import asyncio
import json
import logging
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from imboni.ai.types import Call
from imboni.core.context import WorkspaceContext
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.coordination import messages
from imboni.modules.entitlements import service as entitlements
from imboni.modules.execution import lead, lifecycle
from imboni.modules.execution.base import REPORTING, Before, Evidence, Job, Output, Part, Tool
from imboni.modules.execution.session import RunSession, RunStopped
from imboni.modules.execution.tools import (
    BY_MODEL_NAME,
    REGISTRY,
    AskTeammate,
    Decision,
    Delegate,
    Delegated,
    DocumentAnswer,
    RequestDocument,
)
from imboni.modules.governance import autonomy
from imboni.modules.governance import service as governance
from imboni.modules.governance.service import About, Action
from imboni.modules.information import requests
from imboni.modules.integrations.service import Services
from imboni.modules.intelligence.connections import AI
from imboni.modules.notifications.service import notify
from imboni.modules.records import service as records
from imboni.modules.workforce import agents
from imboni.modules.workforce.agents import Agent, colleagues
from imboni.modules.workforce.autonomy import Ceiling, level
from imboni.modules.workforce.catalogue import (
    ACTION_TYPES,
    AUTONOMY_ORDER,
    ActionType,
    ApprovalCategory,
    Autonomy,
)

log = logging.getLogger("imboni.engine")
Rule = Literal["allowed", "needs_approval", "not_allowed"]
# As much of a tool's answer as a model is shown.
_LONGEST = 30_000
MAX_DEPTH = 2
BY_PERSON = (
    " A person carries this out now, outside Imboni. Nothing has been done yet, so don't say"
    " that it has."
)
_RECORDED = {"succeeded": "tool.used", "refused": "tool.refused", "failed": "tool.failed"}


@dataclass(frozen=True)
class Run:
    id: UUID
    tenant_id: UUID
    task_id: UUID
    root_id: UUID
    parent_id: UUID | None
    depth: int
    requested_by: UUID
    instruction: str
    category: Any
    complexity: Any
    initiative_id: UUID | None
    part: Part | None
    # The workflow waits for this task and closes it.
    is_step: bool
    # The message in the task's conversation that it answers.
    comment_id: UUID | None = None


@dataclass(frozen=True)
class Rights:
    """What this AI employee may do in this run, right now."""

    agent: Agent
    autonomy: Autonomy
    tools: frozenset[str]
    approval_categories: frozenset[ApprovalCategory]
    # Less freedom for some tools or kinds of action.
    ceilings: tuple[Ceiling, ...] = ()
    # Everyone whose limits count: itself and the work it came from.
    chain: tuple["Rights", ...] = ()

    def level(self, action_type: ActionType, tool: str | None = None) -> Autonomy:
        return level(self.autonomy, self.ceilings, tool, action_type)


@dataclass(frozen=True)
class Outcome:
    content: str
    is_error: bool = False
    # A person or a colleague has to answer first.
    waiting: bool = False


async def load_run(ctx: WorkspaceContext, execution_id: UUID) -> Run:
    row = await fetch_one(
        ctx.conn,
        "select e.id, e.tenant_id, e.task_id, e.root_id, e.parent_id, e.depth, e.requested_by,"
        " e.instruction, e.category, e.complexity, e.comment_id, i.id as initiative_id,"
        " case when r.kind = 'briefing' and o.period = 'week' then 'executive'"
        " when r.kind = 'briefing' then 'briefer' when o.period = 'week' then 'weekly'"
        " when r.id is not null then 'reporter'"
        " when i.id is null then null when e.parent_id is not null then 'asked'"
        " when i.lead_task_id <> e.task_id then 'item'"
        " when i.chief_agent_id = e.agent_id then 'chief' else 'asked' end as part,"
        " exists (select from app.workflow_steps s where s.tenant_id = e.tenant_id"
        "   and s.task_id = e.task_id and s.kind in ('ai_agent', 'delegate')) as is_step"
        " from app.executions e join app.tasks t on t.id = e.task_id"
        " left join app.initiatives i on i.id = t.initiative_id"
        " left join app.daily_reports r on r.tenant_id = e.tenant_id and r.execution_id = e.id"
        " left join app.report_rounds o on o.id = r.round_id"
        " where e.id = %s and e.tenant_id = %s",
        (execution_id, ctx.tenant_id),
    )
    assert row is not None  # noqa: S101 - the session just checked the lease
    return Run(**row)


async def _own_rights(ctx: WorkspaceContext, agent_id: UUID) -> Rights:
    agent = await agents.get(ctx, agent_id)
    if agent.status != "active":
        raise RunStopped("agent_not_active", f"{agent.display_name} is no longer active.")
    built_in = {t.code for t in REGISTRY.values() if t.built_in}
    return Rights(
        agent,
        agent.limits.autonomy,
        frozenset(t for t in agent.limits.tools if t in REGISTRY) | built_in,
        frozenset(agent.approval_categories),
        tuple(agent.limits.narrower),
    )


async def rights(ctx: WorkspaceContext, run: Run) -> Rights:
    """Passed-on work has no more freedom than the work it came from."""
    assert ctx.agent is not None  # noqa: S101 - set by RunSession
    own = await _own_rights(ctx, ctx.agent.id)
    chain = [own]
    above = await fetch_all(
        ctx.conn,
        "with recursive up as (select parent_id from app.executions where id = %s"
        " union all select e.parent_id from app.executions e join up on e.id = up.parent_id)"
        " select e.agent_id from up join app.executions e on e.id = up.parent_id",
        (run.id,),
    )
    higher_ids = [row["agent_id"] for row in above]
    if starter := await lead.started_alone(ctx, run.task_id):
        # The Chief started this without a person, so it counts as passed on by the Chief.
        higher_ids.append(starter)
    # The same for a workflow step that a colleague passes on, or a run that an AI employee started.
    behind = await fetch_all(
        ctx.conn,
        "select s.delegated_by, r.started_by_agent_id from app.workflow_steps s"
        " join app.workflow_runs r on r.id = s.run_id where s.tenant_id = %s and s.task_id = %s",
        (ctx.tenant_id, run.task_id),
    )
    higher_ids += [i for row in behind for i in row.values() if i]
    for agent_id in higher_ids:
        higher = await _own_rights(ctx, agent_id)
        chain.append(higher)
        own = Rights(
            own.agent,
            min(own.autonomy, higher.autonomy, key=AUTONOMY_ORDER.index),
            frozenset(t for t in own.tools if REGISTRY[t].kind != "act" or t in higher.tools),
            own.approval_categories | higher.approval_categories,
            own.ceilings + higher.ceilings,
        )
    return replace(own, chain=tuple(chain))


def rule_for(tool: Tool[Any], holder: Rights, depth: int = 0) -> Rule:
    if tool.code not in holder.tools:
        return "not_allowed"
    if tool.kind in ("delegate", "consult") and depth >= MAX_DEPTH:
        return "not_allowed"
    if tool.kind in ("read", "ask", "note", "consult", "request"):
        return "allowed"
    allowed = holder.level(tool.action_type, tool.code)
    if allowed == "advisory":
        return "not_allowed"
    if tool.kind in ("draft", "delegate"):
        return "allowed"
    if allowed != "controlled_autonomous" or _always_asks(tool, holder):
        return "needs_approval"
    return "allowed"


def _always_asks(tool: Tool[Any], holder: Rights) -> bool:
    return ACTION_TYPES[tool.action_type].category in holder.approval_categories


async def _approved_beforehand(
    ctx: WorkspaceContext, tool: Tool[Any], holder: Rights
) -> UUID | None:
    """A standing approval, for everyone in the chain who may only act under one."""
    if _always_asks(tool, holder):
        return None
    used: UUID | None = None
    for one in holder.chain:
        allowed = one.level(tool.action_type, tool.code)
        if allowed == "controlled_autonomous":
            continue
        found = None
        if allowed == "approved_autonomous":
            found = await autonomy.covers(ctx, one.agent.id, tool.code)
        if found is None:
            return None
        used = used or found
    return used


WHY = "why"


def input_schema(tool: Tool[Any]) -> dict[str, Any]:
    """What a model fills in. For an action it also says why, for the person who may have to
    approve it. That is not part of the action."""
    schema: dict[str, Any] = tool.input.model_json_schema()
    if tool.kind != "act":
        return schema
    why = {"type": "string", "description": "Why this is needed, in one or two sentences"}
    return {
        **schema,
        "properties": {**schema["properties"], WHY: why},
        "required": [*schema.get("required", []), WHY],
    }


def _split(tool: Tool[Any], sent: Any) -> tuple[Any, str]:
    if tool.kind != "act" or not isinstance(sent, dict):
        return sent, ""
    return {k: v for k, v in sent.items() if k != WHY}, str(sent.get(WHY) or "")[:2000]


def fits(tool: Tool[Any], run: Run) -> bool:
    """Some tools only make sense in one place of an initiative. The Chief passes work on with a
    plan that a person sees, so it can't use the tools that would go around it."""
    if run.part == "chief":
        return tool.place in ("any", "chief") and tool.code not in ("work.delegate", "tasks.create")
    if run.part in REPORTING:
        # Reporting looks and writes. It never acts, asks others or starts more work.
        return tool.place == run.part or (tool.kind == "read" and tool.place == "any")
    if tool.place == "item":
        return run.part == "item"
    return tool.place == "any"


def offered(ctx: WorkspaceContext, holder: Rights, run: Run) -> list[Tool[Any]]:
    """What a model is told about. Being told is not permission: carry_out() checks again."""
    return [
        tool
        for tool in REGISTRY.values()
        if fits(tool, run)
        and rule_for(tool, holder, run.depth) != "not_allowed"
        and (tool.permission is None or ctx.can(tool.permission))
        and (tool.kind != "delegate" or colleagues(holder.agent))
    ]


def _shown(output: dict[str, Any]) -> str:
    text = json.dumps({k: v for k, v in output.items() if k != "evidence"}, ensure_ascii=False)
    return text if len(text) <= _LONGEST else text[:_LONGEST] + " … (cut)"


class _Refused(Exception):
    pass


async def _check(ctx: WorkspaceContext, run: Run, tool: Tool[Any], arguments: Any) -> Any:
    """Everyone's rights and the input. Returns the AI employee's rights and the input."""
    holder = await rights(ctx, run)
    if not fits(tool, run) or rule_for(tool, holder, run.depth) == "not_allowed":
        raise _Refused("You are not allowed to use this tool.")
    if tool.permission and not ctx.can(tool.permission):
        raise _Refused("The person you work for is not allowed to do this.")
    body = tool.input.model_validate(arguments)
    if tool.check:
        try:
            await tool.check(ctx, holder.agent, body)
        except AppError as exc:
            raise _Refused(exc.message) from exc
    return holder, body


async def _prepare(
    session: RunSession, ai: AI, services: Services, tool: Tool[Any], call: Call
) -> Any:
    """Asks another service, if the call is allowed. If it isn't, carry_out() says why."""
    assert tool.prepare is not None  # noqa: S101 - checked by the caller
    async with session.open() as ctx:
        run = await load_run(ctx, session.claim.execution_id)
        if await fetch_one(
            ctx.conn,
            "select 1 from app.tool_calls where execution_id = %s and call_ref = %s"
            " and tenant_id = %s",
            (run.id, call["id"], ctx.tenant_id),
        ):
            return None  # done before: the saved result is used
        try:
            holder, body = await _check(ctx, run, tool, call["arguments"])
        except (_Refused, ValidationError):
            return None
    try:
        async with asyncio.timeout(tool.timeout_seconds):
            return await tool.prepare(
                Before(session, ai, services, run.id, run.task_id, holder.agent), body
            )
    except AppError as exc:
        return exc
    except TimeoutError:
        return AppError(503, "too_slow", "The service took too long to answer.")


async def carry_out(session: RunSession, ai: AI, services: Services, call: Call) -> Outcome:
    """Safe to repeat: the same call finds its earlier result."""
    tool = BY_MODEL_NAME.get(call["name"])
    if tool is None:
        return Outcome("There is no such tool.", is_error=True)
    prepared = await _prepare(session, ai, services, tool, call) if tool.prepare else None
    # Reading only adds a record, so it doesn't hold up the rest of the company.
    async with session.open("share" if tool.kind == "read" else "update") as ctx:
        run = await load_run(ctx, session.claim.execution_id)
        earlier = await fetch_one(
            ctx.conn,
            "select * from app.tool_calls where execution_id = %s and call_ref = %s"
            " and tenant_id = %s",
            (run.id, call["id"], ctx.tenant_id),
        )
        if earlier and not earlier["status"].startswith("waiting"):
            return Outcome(_shown(earlier["output"]), is_error=earlier["status"] != "succeeded")
        try:
            sent, why = _split(tool, call["arguments"])
            if earlier:
                sent = earlier["arguments"]
            holder, body = await _check(ctx, run, tool, sent)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors()
            )
            return await _end(
                ctx, run, tool, call, earlier, "refused", f"The input is wrong. {problems}"
            )
        except _Refused as exc:
            return await _end(ctx, run, tool, call, earlier, "refused", str(exc))
        arguments = body.model_dump(mode="json")
        job = Job(ctx, run.id, run.task_id, holder.agent, run.part, prepared)
        try:
            if isinstance(prepared, AppError):
                raise prepared
            if tool.kind in ("delegate", "consult"):
                return await _delegate(job, run, tool, call, earlier, body, arguments)
            if tool.kind == "request":
                return await _request(job, run, tool, call, earlier, body, arguments)
            message = ""
            standing: UUID | None = None
            asks = tool.kind == "ask" or rule_for(tool, holder, run.depth) == "needs_approval"
            if asks and earlier is None and tool.kind == "act":
                standing = await _approved_beforehand(ctx, tool, holder)
            if asks and standing is None:
                action = Action(
                    ctx.tenant_id,
                    run.id,
                    holder.agent.id,
                    holder.agent.version,
                    tool.code,
                    tool.version,
                    arguments,
                )
                if earlier is None:
                    return await _ask_first(job, run, tool, call, action, why, body)
                verdict = await governance.use(ctx, earlier["approval_id"], action.fingerprint)
                if verdict.outcome == "waiting":
                    return Outcome("", waiting=True)
                if verdict.outcome == "refused":
                    raise _Refused(verdict.message)
                message = verdict.message
            output: Output = (
                Decision(
                    decision=message + (BY_PERSON if tool.code == "actions.propose" else ""),
                    evidence=[
                        Evidence(
                            type="approval",
                            id=str(earlier and earlier["approval_id"]),
                            label=arguments["title"],
                            did="answered",
                        )
                    ],
                )
                if tool.run is None
                else await _run(tool, job, body)
            )
        except _Refused as exc:
            return await _end(ctx, run, tool, call, earlier, "refused", str(exc), arguments)
        except AppError as exc:
            return await _end(ctx, run, tool, call, earlier, "failed", exc.message, arguments)
        except TimeoutError:
            return await _end(
                ctx, run, tool, call, earlier, "failed", "The tool took too long.", arguments
            )
        return await _succeed(ctx, run, tool, call, earlier, output, arguments, standing)


async def _run(tool: Tool[Any], job: Job, body: Any) -> Output:
    assert tool.run is not None  # noqa: S101 - checked by the caller
    for attempt in range(1, tool.attempts + 1):
        try:
            # A savepoint: if the tool fails, its changes go and the record of it stays.
            async with asyncio.timeout(tool.timeout_seconds), job.ctx.conn.transaction():
                result = await tool.run(job, body)
            return tool.output.model_validate(result)
        except TimeoutError:
            if attempt == tool.attempts:
                raise
    raise AssertionError("unreachable")


async def _save(
    ctx: WorkspaceContext,
    run: Run,
    tool: Tool[Any],
    call: Call,
    earlier: Any,
    status: str,
    output: dict[str, Any] | None,
    arguments: dict[str, Any] | None = None,
    approval_id: UUID | None = None,
    child_id: UUID | None = None,
    standing: UUID | None = None,
    request_id: UUID | None = None,
) -> None:
    done = not status.startswith("waiting")
    if done:
        details = {
            "tool": tool.code,
            "approval_id": earlier and earlier["approval_id"],
            "standing_approval_id": standing,
            "reason": (output or {}).get("message", "")[:300] if status != "succeeded" else "",
        }
        await lifecycle.record(
            ctx, run.id, _RECORDED[status], {k: str(v) for k, v in details.items() if v}
        )
    if earlier:
        await ctx.conn.execute(
            "update app.tool_calls set status = %s, output = %s, finished_at = now()"
            " where id = %s and tenant_id = %s",
            (status, Jsonb(output), earlier["id"], ctx.tenant_id),
        )
        return
    raw = json.dumps(call["arguments"], default=str)
    await ctx.conn.execute(
        "insert into app.tool_calls (tenant_id, execution_id, call_ref, tool, arguments, risk,"
        " status, output, approval_id, child_execution_id, standing_approval_id,"
        " document_request_id, finished_at) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
        " case when %s then now() end)",
        (
            ctx.tenant_id,
            run.id,
            call["id"],
            tool.code,
            Jsonb(arguments if arguments is not None else {"as_sent": raw[:5000]}),
            tool.risk,
            status,
            Jsonb(output) if output is not None else None,
            approval_id,
            child_id,
            standing,
            request_id,
            done,
        ),
    )


async def _end(
    ctx: WorkspaceContext,
    run: Run,
    tool: Tool[Any],
    call: Call,
    earlier: Any,
    status: Literal["refused", "failed"],
    message: str,
    arguments: dict[str, Any] | None = None,
) -> Outcome:
    await _save(ctx, run, tool, call, earlier, status, {"message": message}, arguments)
    word = "was refused" if status == "refused" else "failed"
    await lifecycle.event(ctx, run.id, f"tool_{status}", f"{tool.name} {word}: {message}")
    return Outcome(_shown({"message": message}), is_error=True)


async def _succeed(
    ctx: WorkspaceContext,
    run: Run,
    tool: Tool[Any],
    call: Call,
    earlier: Any,
    output: Output,
    arguments: dict[str, Any],
    standing: UUID | None = None,
) -> Outcome:
    saved = output.model_dump(mode="json") | {"evidence": [e.model_dump() for e in output.evidence]}
    await _save(ctx, run, tool, call, earlier, "succeeded", saved, arguments, standing=standing)
    await lifecycle.event(
        ctx, run.id, "tool_succeeded", f"{tool.name}: done", details={"tool": tool.code}
    )
    return Outcome(_shown(saved))


async def _seen(ctx: WorkspaceContext, run: Run) -> tuple[dict[str, Any], ...]:
    """What this work has read and made so far, from the platform's own records."""
    rows = await fetch_all(
        ctx.conn,
        "select e.type, e.id, e.label, e.did from app.tool_calls c,"
        " jsonb_to_recordset(c.output -> 'evidence') as e(type text, id text, label text, did text)"
        " where c.tenant_id = %s and c.execution_id = %s and c.status = 'succeeded'"
        " group by 1, 2, 3, 4 order by min(c.created_at) limit 40",
        (ctx.tenant_id, run.id),
    )
    return tuple(dict(row) for row in rows)


def _about(tool: Tool[Any], arguments: dict[str, Any], why: str) -> About:
    if tool.code != "actions.propose":
        return About(tool.action_type, tool.risk, why, impact=tool.effect)
    return About(
        arguments["action_type"],
        arguments["risk"],
        arguments["reason"],
        impact=arguments["impact"],
        amount=Decimal(str(arguments["amount"])) if arguments["amount"] is not None else None,
        currency=arguments["currency"],
        needs_person=True,
    )


async def _ask_first(
    job: Job, run: Run, tool: Tool[Any], call: Call, action: Action, why: str, body: Any
) -> Outcome:
    ctx, agent = job.ctx, job.agent
    subject = await tool.check(ctx, agent, body) if tool.check else ""
    if tool.kind == "ask":
        title, details = action.arguments["title"], action.arguments.get("details", "") or subject
    else:
        about = subject or action.arguments.get("title") or action.arguments.get("channel") or ""
        title = f"{agent.display_name} wants to: {tool.name.lower()}"
        title += f" ({about})" if about else ""
        details = "This is carried out exactly as shown if you approve it."
    approval_id = await governance.ask_for_action(
        ctx,
        action,
        replace(_about(tool, action.arguments, why), evidence=await _seen(ctx, run)),
        title=title,
        details=details,
        department_id=agent.department_id,
    )
    await _save(ctx, run, tool, call, None, "waiting_approval", None, action.arguments, approval_id)
    await lifecycle.event(
        ctx,
        run.id,
        "waiting_approval",
        f"Waiting for a person: {title}",
        details={"approval_id": str(approval_id)},
    )
    asked = await governance.people_to_ask(ctx, approval_id, {run.requested_by})
    for user_id in asked | {run.requested_by}:
        await notify(ctx, user_id, "run_waiting", f"Decision needed: {title}", run.id)
    return Outcome("", waiting=True)


async def _request(
    job: Job,
    run: Run,
    tool: Tool[Any],
    call: Call,
    earlier: Any,
    body: RequestDocument,
    arguments: dict[str, Any],
) -> Outcome:
    ctx = job.ctx
    if earlier is None:
        request_id, number, is_new = await _ask_for_file(job, run, body)
        if not body.waits:
            said = "has been asked for" if is_new else "had been asked for already"
            answer = DocumentAnswer(
                document=None,
                answer=f"{body.title} {said} (request {number}). Go on without it, and say in"
                " your result that it is still missing.",
            )
            return await _succeed(ctx, run, tool, call, None, answer, arguments)
        await _save(
            ctx, run, tool, call, None, "waiting_approval", None, arguments, request_id=request_id
        )
        await lifecycle.event(
            ctx,
            run.id,
            "waiting_document",
            f"Waiting for a document: {body.title}",
            details={"document_request_id": str(request_id)},
        )
        return Outcome("", waiting=True)
    request = await fetch_one(
        ctx.conn,
        # Row level security leaves out a file that the person it works for may not see.
        "select q.status, q.closed_at, q.note, q.document_id, f.name, f.text_status"
        " from app.information_requests q left join app.documents f on f.id = q.document_id"
        " where q.id = %s and q.tenant_id = %s",
        (earlier["document_request_id"], ctx.tenant_id),
    )
    assert request is not None  # noqa: S101 - a foreign key keeps it
    if request["closed_at"] is None:
        return Outcome("", waiting=True)
    if request["status"] == "cancelled":
        answer = DocumentAnswer(
            document=None, answer=f"Nobody has to give it any more. {_note(request)}"
        )
        return await _succeed(ctx, run, tool, call, earlier, answer, arguments)
    if request["status"] == "never_provided":
        answer = DocumentAnswer(
            document=None, answer=f"There is no such document. {_note(request)}"
        )
        return await _succeed(ctx, run, tool, call, earlier, answer, arguments)
    if request["name"] is None:
        raise AppError(
            409, "not_visible", "A file was given, but the person you work for can't see it."
        )
    if request["text_status"] != "ready":
        # A person looked at it and confirmed it. A model can't.
        raise AppError(409, "not_readable", f"{request['name']} was given, but can't be read.")
    answer = DocumentAnswer(
        document=request["name"],
        answer=f"You have it now, and it was checked. Look in it with documents_search."
        f" {_note(request)}",
        evidence=[
            Evidence(
                type="document",
                id=str(request["document_id"]),
                label=request["name"],
                did="answered",
            )
        ],
    )
    return await _succeed(ctx, run, tool, call, earlier, answer, arguments)


async def _ask_for_file(job: Job, run: Run, body: RequestDocument) -> tuple[UUID, int, bool]:
    """The same question is never asked twice while it is open."""
    ctx = job.ctx
    entry = None
    if body.record_id:
        if body.register_id is None:
            raise AppError(422, "invalid_value", "Say in which list the entry is.")
        ctx.require(Permission.RECORDS_READ)
        entry = await records.get(ctx, body.register_id, body.record_id)
    found = await requests.same_question(ctx, job.agent.id, body.title, body.record_id)
    rules = await fetch_one(
        ctx.conn,
        "select s.due_days, (now() at time zone c.timezone)::date as today"
        " from app.information_settings s join app.company_settings c on c.tenant_id = s.tenant_id"
        " where s.tenant_id = %s",
        (ctx.tenant_id,),
    )
    assert rules is not None  # noqa: S101 - a trigger adds it with the company
    asked = found or await requests.ask(
        ctx,
        requests.New(
            agent_id=job.agent.id,
            agent_name=job.agent.display_name,
            department_id=job.agent.department_id,
            requested_from=run.requested_by,
            title=body.title,
            reason=body.reason,
            due_on=rules["today"] + timedelta(days=rules["due_days"]),
            today=rules["today"],
            register_id=body.register_id if entry else None,
            record_id=body.record_id,
            record_label=entry.title if entry else "",
            execution_id=run.id,
            task_id=run.task_id,
            waits=body.waits,
        ),
    )
    # None: another run of this AI employee asked at the same moment.
    request_id = asked or await requests.same_question(
        ctx, job.agent.id, body.title, body.record_id
    )
    assert request_id is not None  # noqa: S101 - one of the two is there
    if found is None and asked:
        kind: Literal["run_waiting", "information_needed"] = (
            "run_waiting" if body.waits else "information_needed"
        )
        await notify(
            ctx, run.requested_by, kind, f"Document needed: {body.title}", run.id,
            information_request_id=request_id,
        )  # fmt: skip
    row = await fetch_one(
        ctx.conn,
        "select number from app.information_requests where id = %s and tenant_id = %s",
        (request_id, ctx.tenant_id),
    )
    assert row is not None  # noqa: S101 - it was added or found just now
    return request_id, row["number"], found is None


def _note(request: Any) -> str:
    return f"They wrote: {request['note']}" if request["note"] else ""


def _work(body: Delegate) -> str:
    parts = [body.work]
    if body.deliverable:
        parts.append(f"What a good result is: {body.deliverable}")
    parts.append(f"Priority: {body.priority}." + (f" Due on {body.due_on}." if body.due_on else ""))
    return "\n\n".join(parts)[:5000]


async def _delegate(
    job: Job,
    run: Run,
    tool: Tool[Any],
    call: Call,
    earlier: Any,
    body: Delegate | AskTeammate,
    arguments: dict[str, Any],
) -> Outcome:
    ctx = job.ctx
    if earlier:
        child = await fetch_one(
            ctx.conn,
            "select e.id, e.status, e.result, e.error_message, a.display_name"
            " from app.executions e join app.agents a on a.id = e.agent_id"
            " where e.id = %s and e.tenant_id = %s",
            (earlier["child_execution_id"], ctx.tenant_id),
        )
        assert child is not None  # noqa: S101 - a foreign key keeps it
        if child["status"] == "failed" or child["status"] == "cancelled":
            why = child["error_message"] or "The work was stopped."
            await messages.close_request(ctx, child["id"], "failed")
            return await _end(ctx, run, tool, call, earlier, "failed", why)
        if child["status"] != "succeeded":
            return Outcome("", waiting=True)
        answer = {k: v for k, v in child["result"].items() if k != "evidence"}
        if asked := await messages.close_request(ctx, child["id"], "answered"):
            await messages.send(
                ctx,
                "result",
                answer["summary"],
                initiative_id=run.initiative_id,
                parent_task_id=run.task_id,
                task_id=run.task_id,
                sender=asked["recipient_agent_id"],
                recipient=job.agent.id,
                context=answer["answer"],
                execution_id=child["id"],
                reply_to_id=asked["id"],
            )
        output = Delegated(
            answer=answer,
            evidence=[
                Evidence(
                    type="run", id=str(child["id"]), label=child["display_name"], did="answered"
                )
            ],
        )
        return await _succeed(ctx, run, tool, call, earlier, output, arguments)

    question = isinstance(body, AskTeammate)
    allowed = await lead.teammates(ctx, run.task_id) if question else colleagues(job.agent)
    if body.agent_id not in allowed:
        raise _Refused(
            "You can only ask the teammates you were told about."
            if question
            else "That isn't one of your colleagues."
        )
    above = await fetch_all(
        ctx.conn,
        "with recursive up as (select agent_id, parent_id from app.executions where id = %s"
        " union all select e.agent_id, e.parent_id from app.executions e"
        " join up on e.id = up.parent_id) select agent_id from up",
        (run.id,),
    )
    if body.agent_id in [row["agent_id"] for row in above]:
        raise _Refused("That colleague is waiting for this work already.")
    colleague = await agents.get_active(ctx, body.agent_id)
    await entitlements.require_ai_run(ctx)
    child_id = await lifecycle.insert(
        ctx,
        task_id=run.task_id,
        agent_id=colleague.id,
        department_id=colleague.department_id,
        instruction=body.question if isinstance(body, AskTeammate) else _work(body),
        category="general",
        complexity="standard",
        parent={"id": run.id, "root_id": run.root_id, "depth": run.depth},
    )
    await messages.send(
        ctx,
        "question" if isinstance(body, AskTeammate) else "assignment",
        body.question if isinstance(body, AskTeammate) else body.work,
        initiative_id=run.initiative_id,
        parent_task_id=run.task_id,
        task_id=run.task_id,
        sender=job.agent.id,
        recipient=colleague.id,
        context=body.reason if isinstance(body, AskTeammate) else "",
        deliverable="An answer" if isinstance(body, AskTeammate) else body.deliverable,
        due_on=None if isinstance(body, AskTeammate) else body.due_on,
        priority="normal" if isinstance(body, AskTeammate) else body.priority,
        execution_id=child_id,
    )
    await _save(ctx, run, tool, call, None, "waiting_colleague", None, arguments, child_id=child_id)
    await lifecycle.event(
        ctx,
        run.id,
        "waiting_colleague",
        f"{'Asked' if question else 'Passed work to'} {colleague.display_name}",
        details={"execution_id": str(child_id)},
    )
    return Outcome("", waiting=True)
