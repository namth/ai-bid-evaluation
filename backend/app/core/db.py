"""Kết nối Postgres (SQLAlchemy async). Postgres đồng thời là hàng đợi pipeline (DEC-054)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

DB_PING_TIMEOUT_S = 3.0


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    settings = get_settings()
    return create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5)


@lru_cache(maxsize=1)
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """Dependency FastAPI: một session cho mỗi request."""
    async with get_sessionmaker()() as session:
        yield session


async def ping_db() -> bool:
    """`SELECT 1` có timeout; không ném lỗi ra ngoài."""
    try:
        async with asyncio.timeout(DB_PING_TIMEOUT_S):
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
