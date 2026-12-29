"""Keeps LangGraph's saved steps in our own tables, under row level security.

Only the latest step is kept: enough to go on after a crash, a wait or a restart.
"""

from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)

from imboni.core.db import fetch_all, fetch_one
from imboni.modules.execution.session import RunSession


class Checkpoints(BaseCheckpointSaver[int]):
    def __init__(self, session: RunSession) -> None:
        super().__init__()
        self._session = session

    @property
    def _run(self) -> Any:
        return self._session.claim.execution_id

    @property
    def _tenant(self) -> Any:
        return self._session.claim.tenant_id

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        async with self._session.open() as ctx:
            row = await fetch_one(
                ctx.conn,
                "select * from app.execution_checkpoints where execution_id = %s"
                " and tenant_id = %s order by checkpoint_id desc limit 1",
                (self._run, self._tenant),
            )
            if row is None:
                return None
            writes = await fetch_all(
                ctx.conn,
                "select graph_task_id, channel, type, value from app.execution_checkpoint_writes"
                " where execution_id = %s and tenant_id = %s and checkpoint_id = %s"
                " order by graph_task_id, position",
                (self._run, self._tenant, row["checkpoint_id"]),
            )
        return CheckpointTuple(
            config=self._config(row["checkpoint_id"]),
            checkpoint=self.serde.loads_typed((row["type"], bytes(row["checkpoint"]))),
            metadata=self.serde.loads_typed((row["metadata_type"], bytes(row["metadata"]))),
            parent_config=None,
            pending_writes=[
                (
                    w["graph_task_id"],
                    w["channel"],
                    self.serde.loads_typed((w["type"], bytes(w["value"]))),
                )
                for w in writes
            ],
        )

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        found = await self.aget_tuple(config or {})
        if found:
            yield found

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        kind, content = self.serde.dumps_typed(checkpoint)
        meta_kind, meta = self.serde.dumps_typed(metadata)
        async with self._session.open("share") as ctx:
            for table in ("execution_checkpoint_writes", "execution_checkpoints"):
                await ctx.conn.execute(
                    f"delete from app.{table} where execution_id = %s and tenant_id = %s"  # noqa: S608
                    " and checkpoint_id < %s",
                    (self._run, self._tenant, checkpoint["id"]),
                )
            await ctx.conn.execute(
                "insert into app.execution_checkpoints (tenant_id, execution_id, checkpoint_id,"
                " type, checkpoint, metadata_type, metadata) values (%s, %s, %s, %s, %s, %s, %s)"
                " on conflict (execution_id, checkpoint_id) do update set type = excluded.type,"
                " checkpoint = excluded.checkpoint, metadata_type = excluded.metadata_type,"
                " metadata = excluded.metadata",
                (self._tenant, self._run, checkpoint["id"], kind, content, meta_kind, meta),
            )
        return self._config(checkpoint["id"])

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        checkpoint_id = config["configurable"]["checkpoint_id"]
        async with self._session.open("share") as ctx:
            for index, (channel, value) in enumerate(writes):
                kind, content = self.serde.dumps_typed(value)
                await ctx.conn.execute(
                    "insert into app.execution_checkpoint_writes (tenant_id, execution_id,"
                    " checkpoint_id, graph_task_id, position, channel, type, value)"
                    " values (%s, %s, %s, %s, %s, %s, %s, %s)"
                    " on conflict (execution_id, checkpoint_id, graph_task_id, position)"
                    " do update set channel = excluded.channel, type = excluded.type,"
                    " value = excluded.value",
                    (
                        self._tenant,
                        self._run,
                        checkpoint_id,
                        task_id,
                        WRITES_IDX_MAP.get(channel, index),
                        channel,
                        kind,
                        content,
                    ),
                )

    def _config(self, checkpoint_id: str) -> RunnableConfig:
        return {
            "configurable": {
                "thread_id": str(self._run),
                "checkpoint_ns": "",
                "checkpoint_id": checkpoint_id,
            }
        }
