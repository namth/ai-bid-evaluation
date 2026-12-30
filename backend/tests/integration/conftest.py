"""Hạ tầng test integration: Postgres thật từ deploy/docker-compose.test.yml (docs/13, DEC-044).

DB không chạy → bỏ qua kèm hướng dẫn; đặt `DAUTHAU_REQUIRE_DB=1` (CI) để biến thành lỗi.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from sqlalchemy import pool
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.core.config import Settings
from app.core.security import RateLimiter, hash_password
from app.main import create_app
from app.models import User
from app.models.enums import UserRole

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


# ---- App FastAPI trỏ vào DB test bằng role ứng dụng (TASK-004 trở đi) ------------------------------

API_HOST = "testserver"
API_ORIGIN = f"https://{API_HOST}"  # khớp DOMAIN → qua kiểm Origin
DEFAULT_PASSWORD = "mat-khau-thu-nghiem-01"


def api_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "APP_ENV": "test",
        "SECRET_KEY": "test-secret-key-0123456789abcdef",
        "DATABASE_URL": APP_URL,
        "LLM_BASE_URL": "http://fake-llm.local/v1",
        "LLM_API_KEY": "fake",
        "LLM_MODEL": "fake-model",
        "VISION_MODEL": "fake-vision",
        "DOMAIN": API_HOST,
        **overrides,
    }
    return Settings(**values)


@pytest.fixture
async def api_app(migrated_db: None) -> AsyncIterator[FastAPI]:
    app = create_app(api_settings())
    # Mỗi test dựng app mới; nới hạn mức đăng nhập theo IP để test khác không vướng (test riêng đặt lại)
    app.state.rate_limits.login = RateLimiter(1000, 60)
    yield app
    await app.state.db.dispose()


@pytest.fixture
async def client(api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(
        transport=transport, base_url=API_ORIGIN, headers={"Origin": API_ORIGIN}
    ) as c:
        yield c


@dataclass
class SeedUser:
    id: uuid.UUID
    email: str
    password: str
    role: UserRole


UserFactory = Callable[..., Awaitable[SeedUser]]


@pytest.fixture
def make_user(api_app: FastAPI) -> UserFactory:
    """Tạo user (đã commit) bằng session của app; email ngẫu nhiên nên không cần dọn."""

    async def _make(
        role: UserRole = UserRole.CHUYEN_VIEN, password: str = DEFAULT_PASSWORD, is_active: bool = True
    ) -> SeedUser:
        email = f"u-{uuid.uuid4().hex[:10]}@example.test"
        async with api_app.state.db.sessionmaker() as s:
            user = User(
                email=email,
                full_name="Người dùng thử",
                role=role,
                password_hash=hash_password(password),
                is_active=is_active,
            )
            s.add(user)
            await s.commit()
            return SeedUser(user.id, email, password, role)

    return _make


async def login(client: httpx.AsyncClient, user: SeedUser, password: str | None = None) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": password or user.password}
    )


async def login_as(client: httpx.AsyncClient, user: SeedUser) -> None:
    r = await login(client, user)
    assert r.status_code == 200, r.text
