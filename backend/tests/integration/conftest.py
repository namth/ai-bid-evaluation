"""Hạ tầng test integration: Postgres thật từ deploy/docker-compose.test.yml (docs/13, DEC-044).

DB không chạy → bỏ qua kèm hướng dẫn; đặt `DAUTHAU_REQUIRE_DB=1` (CI) để biến thành lỗi.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import pool
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

BACKEND = Path(__file__).resolve().parents[2]
# Giá trị test giả của docker-compose.test.yml (DEC-061: hai role)
OWNER_URL = os.environ.get(
    "TEST_MIGRATION_DATABASE_URL", "postgresql+asyncpg://dauthau:test@localhost:55432/dauthau_test"
)
APP_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://dauthau_app:test_app@localhost:55432/dauthau_test"
)
APP_ROLE = make_url(APP_URL).username


def _asyncpg_dsn(url: str) -> str:
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


async def _reachable(url: str) -> bool:
    try:
        conn = await asyncpg.connect(_asyncpg_dsn(url), timeout=2)
    except (OSError, asyncpg.PostgresError, TimeoutError):
        return False
    await conn.close()
    return True


def alembic_config() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["url"] = OWNER_URL
    cfg.attributes["app_role"] = APP_ROLE
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def migrated_db() -> Iterator[None]:
    if not asyncio.run(_reachable(OWNER_URL)):
        msg = (
            "Postgres test chưa chạy: docker compose -f deploy/docker-compose.test.yml up -d --wait postgres"
        )
        if os.environ.get("DAUTHAU_REQUIRE_DB") == "1":
            pytest.fail(msg)
        pytest.skip(msg)
    cfg = alembic_config()
    command.downgrade(cfg, "base")  # DB test có thể còn schema từ lần trước
    command.upgrade(cfg, "head")
    yield


async def _conn(url: str) -> AsyncIterator[AsyncConnection]:
    engine = create_async_engine(url, poolclass=pool.NullPool)
    try:
        async with engine.connect() as conn:
            trans = await conn.begin()
            try:
                yield conn
            finally:
                if trans.is_active:
                    await trans.rollback()
    finally:
        await engine.dispose()


@pytest.fixture
async def owner_conn(migrated_db: None) -> AsyncIterator[AsyncConnection]:
    """Kết nối role chủ sở hữu trong một transaction, rollback sau test."""
    async for conn in _conn(OWNER_URL):
        yield conn


@pytest.fixture
async def app_conn(migrated_db: None) -> AsyncIterator[AsyncConnection]:
    """Kết nối role ứng dụng (quyền như api/worker), rollback sau test."""
    async for conn in _conn(APP_URL):
        yield conn
