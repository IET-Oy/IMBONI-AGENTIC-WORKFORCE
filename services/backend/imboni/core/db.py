"""Database access as the restricted imboni_api role.

Context is set with set_config(..., is_local => true), so it ends with the
transaction and cannot leak to the next request through the pool.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from imboni.core.config import Settings

Connection = AsyncConnection[DictRow]
Pool = AsyncConnectionPool[Connection]


def create_pool(settings: Settings) -> Pool:
    return AsyncConnectionPool(
        settings.database_url,
        connection_class=AsyncConnection[DictRow],
        # No server-side prepared statements: they break behind a transaction pooler.
        kwargs={"row_factory": dict_row, "prepare_threshold": None},
        min_size=1,
        max_size=settings.db_pool_size,
        open=False,
    )


async def assert_restricted_role(pool: Pool) -> None:
    """Refuse to start with a role that ignores row level security."""
    async with pool.connection() as conn:
        row = await fetch_one(
            conn,
            "select rolname, rolsuper or rolbypassrls as unsafe from pg_roles"
            " where rolname = current_user",
        )
    if row is None or row["unsafe"]:
        raise RuntimeError("DATABASE_URL must use a role that cannot bypass row level security")


@asynccontextmanager
async def user_transaction(pool: Pool, user_id: UUID) -> AsyncIterator[Connection]:
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("select set_config('app.user_id', %s, true)", (str(user_id),))
        yield conn


async def set_tenant(conn: Connection, tenant_id: UUID) -> None:
    """Only call after membership has been verified."""
    await conn.execute("select set_config('app.tenant_id', %s, true)", (str(tenant_id),))


async def fetch_one(conn: Connection, query: Any, params: Any = None) -> DictRow | None:
    return await (await conn.execute(query, params)).fetchone()


async def fetch_all(conn: Connection, query: Any, params: Any = None) -> list[DictRow]:
    return await (await conn.execute(query, params)).fetchall()
