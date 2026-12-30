"""Kết nối Postgres (SQLAlchemy async). Postgres đồng thời là hàng đợi pipeline (DEC-054).

Mỗi app (create_app) giữ một `Database` riêng trong `app.state.db`, tạo từ Settings của app đó —
nhờ vậy test dựng app trỏ vào DB test mà không đụng cache toàn cục. Engine tạo lười, chưa kết nối
cho tới truy vấn đầu tiên.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

DB_PING_TIMEOUT_S = 3.0
WORKER_FRESH_S = 60  # worker báo cáo mỗi 30 s


@dataclass(frozen=True)
class Database:
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]

    @classmethod
    def from_url(cls, url: str) -> Database:
        engine = create_async_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)
        return cls(engine, async_sessionmaker(engine, expire_on_commit=False))

    async def dispose(self) -> None:
        await self.engine.dispose()

    async def worker_status(self) -> Literal["ok", "stale", "unknown"]:
        """Dựa vào `worker_heartbeats` (worker cập nhật mỗi 30 s). Không ném lỗi ra ngoài."""
        try:
            async with asyncio.timeout(DB_PING_TIMEOUT_S):
                async with self.engine.connect() as conn:
                    rows = await conn.execute(
                        text("SELECT extract(epoch FROM now() - max(seen_at)) FROM worker_heartbeats")
                    )
                    age = rows.scalar()
        except Exception:
            return "unknown"
        if age is None:
            return "unknown"
        return "ok" if age <= WORKER_FRESH_S else "stale"

    async def ping(self) -> bool:
        """`SELECT 1` có timeout; không ném lỗi ra ngoài."""
        try:
            async with asyncio.timeout(DB_PING_TIMEOUT_S):
                async with self.engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False


def get_database(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Dependency FastAPI: một session cho mỗi request; endpoint tự commit."""
    async with get_database(request).sessionmaker() as session:
        yield session
