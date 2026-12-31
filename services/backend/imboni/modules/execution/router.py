from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from imboni.core.context import Workspace, WorkspaceContext, WorkspaceSession, require, session
from imboni.core.pagination import Page, Paging
from imboni.core.permissions import Permission
from imboni.modules.execution import memory, registry, requests, sandbox, service
from imboni.modules.execution.memory import KeepMemory, Memory, SaveMemory
from imboni.modules.execution.registry import RegisteredTool
from imboni.modules.execution.requests import AnswerRequest, DocumentRequest
from imboni.modules.execution.sandbox import Check, SearchRequest, TestAnswer, TestRequest
from imboni.modules.execution.service import Ask, Run, RunDetail, RunView, StartRun
from imboni.modules.intelligence.router import UsesAI
from imboni.modules.knowledge.finding import Found
from imboni.modules.workforce.profile import AgentProfile

router = APIRouter(prefix="/v1/workspaces/{workspace_id}", tags=["execution"])
Starts = Annotated[WorkspaceContext, Depends(require(Permission.EXECUTIONS_START))]
ReadsAgents = Annotated[WorkspaceContext, Depends(require(Permission.AGENTS_READ))]
ManagesAgents = Annotated[WorkspaceContext, Depends(require(Permission.AGENTS_MANAGE))]
# Doesn't hold a database connection while an AI provider answers.
AgentSession = Annotated[WorkspaceSession, Depends(session(Permission.AGENTS_MANAGE))]


@router.post("/tasks/{task_id}/executions", status_code=201, operation_id="startRun")
async def start_run(task_id: UUID, body: StartRun, ctx: Starts, ai: UsesAI) -> RunDetail:
    return await service.start(ctx, ai, task_id, body)


@router.post("/tasks/{task_id}/ask", status_code=201, operation_id="askOnTask")
async def ask_on_task(task_id: UUID, body: Ask, ctx: Starts, ai: UsesAI) -> RunDetail:
    return await service.ask(ctx, ai, task_id, body)


@router.post("/agents/{agent_id}/conversations", status_code=201, operation_id="talkToAgent")
async def talk_to_agent(agent_id: UUID, body: Ask, ctx: Starts, ai: UsesAI) -> RunDetail:
    return await service.talk(ctx, ai, agent_id, body)


# Everyone sees what they were asked for. The query decides about the rest.
@router.get("/document-requests", operation_id="listDocumentRequests")
async def list_document_requests(
    ctx: Workspace, paging: Paging, waiting: bool = False, task_id: UUID | None = None
) -> Page[DocumentRequest]:
    return await requests.search(ctx, paging, waiting=waiting, task_id=task_id)


@router.post("/document-requests/{request_id}/answer", operation_id="answerDocumentRequest")
async def answer_document_request(
    request_id: UUID, body: AnswerRequest, ctx: Workspace
) -> DocumentRequest:
    return await requests.answer(ctx, request_id, body)


# Everyone may see the work they asked for. The query decides about the rest.
@router.get("/executions", operation_id="listRuns")
async def list_runs(
    ctx: Workspace,
    paging: Paging,
    view: RunView = "all",
    task_id: UUID | None = None,
    agent_id: UUID | None = None,
) -> Page[Run]:
    return await service.search(ctx, paging, view=view, task_id=task_id, agent_id=agent_id)


@router.get("/executions/{execution_id}", operation_id="getRun")
async def get_run(execution_id: UUID, ctx: Workspace) -> RunDetail:
    return await service.get(ctx, execution_id)


@router.post("/executions/{execution_id}/cancel", operation_id="cancelRun")
async def cancel_run(execution_id: UUID, ctx: Workspace) -> RunDetail:
    return await service.cancel(ctx, execution_id)


@router.post("/executions/{execution_id}/retry", operation_id="retryRun")
async def retry_run(execution_id: UUID, ctx: Starts, ai: UsesAI) -> RunDetail:
    return await service.retry(ctx, ai, execution_id)


@router.get("/ai/tools", operation_id="listTools")
async def list_tools(ctx: ReadsAgents) -> list[RegisteredTool]:
    return await registry.list_tools(ctx)


@router.get("/agents/{agent_id}/memories", operation_id="listMemories")
async def list_memories(agent_id: UUID, ctx: ReadsAgents) -> list[Memory]:
    return await memory.list_for(ctx, agent_id)


@router.post("/agents/{agent_id}/memories", operation_id="addMemory")
async def add_memory(agent_id: UUID, body: SaveMemory, ctx: ManagesAgents) -> list[Memory]:
    return await memory.add(ctx, agent_id, body)


@router.post("/agents/{agent_id}/memories/{memory_id}/accept", operation_id="acceptMemory")
async def accept_memory(agent_id: UUID, memory_id: UUID, ctx: ManagesAgents) -> list[Memory]:
    return await memory.accept(ctx, agent_id, memory_id)


@router.put("/agents/{agent_id}/memories/{memory_id}/expiry", operation_id="keepMemory")
async def keep_memory(
    agent_id: UUID, memory_id: UUID, body: KeepMemory, ctx: ManagesAgents
) -> list[Memory]:
    return await memory.keep(ctx, agent_id, memory_id, body)


@router.delete("/agents/{agent_id}/memories/{memory_id}", operation_id="deleteMemory")
async def delete_memory(agent_id: UUID, memory_id: UUID, ctx: ManagesAgents) -> list[Memory]:
    return await memory.forget(ctx, agent_id, memory_id)


@router.post("/agent-studio/permissions", operation_id="checkAgentPermissions")
async def check_agent_permissions(body: AgentProfile, ctx: ManagesAgents) -> list[Check]:
    return await sandbox.permissions(ctx, body)


@router.post("/agent-studio/search", operation_id="searchAsAgent")
async def search_as_agent(body: SearchRequest, session: AgentSession, ai: UsesAI) -> Found:
    return await sandbox.search(session, ai, body)


@router.post("/agent-studio/test", operation_id="testAgent")
async def test_agent(body: TestRequest, session: AgentSession, ai: UsesAI) -> TestAnswer:
    return await sandbox.test(session, ai, body)
