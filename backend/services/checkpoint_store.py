"""SQLite-backed LangGraph checkpointer with WAL configuration and async support."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

from backend.api.deps import configure_sqlite_wal

_ALLOWED_MSGPACK_MODULES = [
    ("google.genai.types", "Content"),
    ("google.genai.types", "Part"),
]


class AsyncCompatibleSqliteSaver(SqliteSaver):
    """LangGraph SqliteSaver supporting both sync and async graph execution.

    `langgraph.checkpoint.sqlite.SqliteSaver` raises NotImplementedError for async
    methods (`aget_tuple`, `aput`, etc.). Delegating them to worker threads via
    `asyncio.to_thread` keeps the FastAPI event loop responsive while preserving a
    single WAL-configured SQLite connection safe across TestClient requests.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        serde = JsonPlusSerializer(allowed_msgpack_modules=_ALLOWED_MSGPACK_MODULES)
        super().__init__(conn, serde=serde)
        self.setup()

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return await asyncio.to_thread(self.get_tuple, config)

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await asyncio.to_thread(
            self.put, config, checkpoint, metadata, new_versions
        )

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        items = await asyncio.to_thread(
            lambda: list(self.list(config, filter=filter, before=before, limit=limit))
        )
        for item in items:
            yield item

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)

    def close(self) -> None:
        with self.lock:
            try:
                self.conn.close()
            except sqlite3.Error:
                pass


def create_sqlite_checkpointer(
    db_path: str | Path,
    *,
    dataset_dir: str | Path | None = None,
) -> AsyncCompatibleSqliteSaver:
    """Open a WAL-mode SQLite checkpointer outside dataset/."""
    conn = configure_sqlite_wal(db_path, dataset_dir=dataset_dir)
    return AsyncCompatibleSqliteSaver(conn)
