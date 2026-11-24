"""TASK-010: hàng đợi Postgres — SKIP LOCKED, NOTIFY, heartbeat/dọn bước chết, hai luồng (TC-44, TC-45)."""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import timedelta
from typing import cast

import asyncpg
import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, update

from app.models import AuditLog, Package, PipelineStep, WorkerHeartbeat
from app.models.enums import PackageStatus, StepQueue, StepStatus, StepType
from app.services.pipeline import NewStep
from app.workers import queue as q
from app.workers.runner import StepContext, Worker
from tests.integration.conftest import APP_URL, UserFactory, api_settings, login_as
from tests.integration.helpers import add_step, clear_open_steps, create_package, get_step, set_package_status

EVAL = StepType.EVALUATE
EXPORT = StepType.EXPORT


@pytest.fixture
async def pkg(client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI) -> uuid.UUID:
    await clear_open_steps(api_app)
    await login_as(client, await make_user())
    package_id = uuid.UUID(str((await create_package(client))["id"]))
    await set_package_status(api_app, package_id, PackageStatus.PROCESSING)
    return package_id


async def _status(app: FastAPI, package_id: uuid.UUID) -> PackageStatus:
    async with app.state.db.sessionmaker() as s:
        return cast(PackageStatus, await s.scalar(select(Package.status).where(Package.id == package_id)))


async def test_skip_locked_hai_worker_khong_lay_trung(api_app: FastAPI, pkg: uuid.UUID) -> None:
    step_id = await add_step(api_app, pkg, EVAL)
    sm = api_app.state.db.sessionmaker
    async with sm() as a, sm() as b:
        first = await q.claim(a, StepQueue.LLM, "w1", [EVAL])
        second = await asyncio.wait_for(
            q.claim(b, StepQueue.LLM, "w2", [EVAL]), 5
        )  # a chưa commit → dòng đang khoá
        assert first is not None and first.id == step_id
        assert second is None
        assert (first.status, first.attempts, first.locked_by) == (StepStatus.RUNNING, 1, "w1")
        await a.commit()
        await b.commit()
    assert await _claim_once(api_app, [EVAL]) is None  # đã RUNNING


async def _claim_once(
    app: FastAPI, types: list[StepType], queue: StepQueue = StepQueue.LLM
) -> uuid.UUID | None:
    async with app.state.db.sessionmaker() as s:
        step = await q.claim(s, queue, "w", types)
        await s.commit()
        return step.id if step else None


async def test_claim_ton_trong_run_after_luong_va_loai_buoc(api_app: FastAPI, pkg: uuid.UUID) -> None:
    later = await add_step(api_app, pkg, EVAL)
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(PipelineStep)
            .where(PipelineStep.id == later)
            .values(run_after=func.now() + timedelta(hours=1))
        )
        await s.commit()
    assert await _claim_once(api_app, [EVAL]) is None  # chưa đến hạn
    heavy = await add_step(api_app, pkg, EXPORT)
    assert await _claim_once(api_app, [EVAL]) is None  # sai loại
    assert await _claim_once(api_app, [EXPORT], StepQueue.LLM) is None  # sai luồng
    assert await _claim_once(api_app, [EXPORT], StepQueue.HEAVY) == heavy


async def test_reap_buoc_chet_sang_loi_va_chuyen_goi(api_app: FastAPI, pkg: uuid.UUID) -> None:
    dead = await add_step(api_app, pkg, EVAL, status=StepStatus.RUNNING)
    alive = await add_step(api_app, pkg, EVAL, status=StepStatus.RUNNING)
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(PipelineStep)
            .where(PipelineStep.id == dead)
            .values(heartbeat_at=func.now() - timedelta(minutes=11))
        )
        await s.execute(update(PipelineStep).where(PipelineStep.id == alive).values(heartbeat_at=func.now()))
        await s.commit()
    worker = Worker(api_app.state.db, api_settings(STEP_STALE_MIN=10), {})
    assert await worker.reap() == 1
    d, a = await get_step(api_app, dead), await get_step(api_app, alive)
    assert d.status is StepStatus.LOI and "heartbeat" in d.last_error  # type: ignore[attr-defined]
    assert a.status is StepStatus.RUNNING  # type: ignore[attr-defined]
    assert await _status(api_app, pkg) is PackageStatus.PROCESSING  # còn bước sống

    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(PipelineStep)
            .where(PipelineStep.id == alive)
            .values(heartbeat_at=func.now() - timedelta(minutes=11))
        )
        await s.commit()
    assert await worker.reap() == 1
    assert await _status(api_app, pkg) is PackageStatus.EXPERT_REVIEW


async def test_notify_danh_thuc_duoi_1_giay(api_app: FastAPI, pkg: uuid.UUID) -> None:
    dsn = APP_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    got: asyncio.Queue[str] = asyncio.Queue()
    await conn.add_listener("pipeline_steps", lambda _c, _p, _ch, payload: got.put_nowait(payload))
    try:
        t0 = time.monotonic()
        await add_step(api_app, pkg, EVAL)
        assert await asyncio.wait_for(got.get(), 1) == "LLM"
        assert time.monotonic() - t0 < 1
    finally:
        await conn.close()


async def _run_worker(app: FastAPI, handlers: dict, settings, seconds: float) -> Worker:  # type: ignore[type-arg]
    worker = Worker(app.state.db, settings, handlers, poll_s=0.05)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    await asyncio.sleep(seconds)
    stop.set()
    await asyncio.wait_for(task, 10)
    return worker


async def test_hai_luong_gioi_han_dong_thoi_tc45(api_app: FastAPI, pkg: uuid.UUID) -> None:
    for _ in range(8):
        await add_step(api_app, pkg, EVAL)
    for _ in range(3):
        await add_step(api_app, pkg, EXPORT)
    running: dict[StepQueue, int] = {StepQueue.LLM: 0, StepQueue.HEAVY: 0}
    peak = dict(running)

    def make(queue: StepQueue):  # type: ignore[no-untyped-def]
        async def handler(ctx: StepContext) -> list[NewStep]:
            running[queue] += 1
            peak[queue] = max(peak[queue], running[queue])
            await asyncio.sleep(0.15)
            running[queue] -= 1
            return []

        return handler

    settings = api_settings(LLM_CONCURRENCY=4, HEAVY_CONCURRENCY=1)
    await _run_worker(api_app, {EVAL: make(StepQueue.LLM), EXPORT: make(StepQueue.HEAVY)}, settings, 2.5)
    assert peak == {StepQueue.LLM: 4, StepQueue.HEAVY: 1}
    async with api_app.state.db.sessionmaker() as s:
        done = await s.scalar(
            select(func.count(PipelineStep.id)).where(
                PipelineStep.package_id == pkg, PipelineStep.status == StepStatus.DONE
            )
        )
    assert done == 11
    assert await _status(api_app, pkg) is PackageStatus.EXPERT_REVIEW


async def test_worker_buoc_con_cung_transaction_chuyen_goi_dung_luc(api_app: FastAPI, pkg: uuid.UUID) -> None:
    """Bước cha DONE sinh bước con trong cùng transaction → gói chưa sang EXPERT_REVIEW cho tới khi con xong."""
    await add_step(api_app, pkg, StepType.CONVERT, "root")
    seen_status: list[PackageStatus] = []

    async def convert(ctx: StepContext) -> list[NewStep]:
        return [NewStep(StepType.READ_BATCH, "child", document_id=None)]

    async def read(ctx: StepContext) -> list[NewStep]:
        seen_status.append(await _status(api_app, pkg))  # lúc con đang chạy gói vẫn PROCESSING
        return []

    await _run_worker(
        api_app,
        {StepType.CONVERT: convert, StepType.READ_BATCH: read},
        api_settings(),
        1.5,
    )
    assert seen_status == [PackageStatus.PROCESSING]
    assert await _status(api_app, pkg) is PackageStatus.EXPERT_REVIEW
    async with api_app.state.db.sessionmaker() as s:
        logs = (
            await s.scalars(
                select(AuditLog).where(AuditLog.entity_id == pkg, AuditLog.action == "PACKAGE_STATUS_CHANGED")
            )
        ).all()
    assert [lg.actor_id for lg in logs][-1] is None


async def test_heartbeat_worker_va_health(client: httpx.AsyncClient, api_app: FastAPI) -> None:
    worker_id = f"test-{uuid.uuid4().hex[:6]}"
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(WorkerHeartbeat.__table__.delete())  # type: ignore[attr-defined]
        await s.commit()
    assert (await client.get("/api/v1/health")).json()["worker"] == "unknown"
    async with api_app.state.db.sessionmaker() as s:
        await q.beat_worker(s, worker_id, ["HEAVY", "LLM"])
        await s.commit()
    assert (await client.get("/api/v1/health")).json()["worker"] == "ok"
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(WorkerHeartbeat)
            .where(WorkerHeartbeat.worker_id == worker_id)
            .values(seen_at=func.now() - timedelta(minutes=5))
        )
        await s.commit()
    assert (await client.get("/api/v1/health")).json()["worker"] == "stale"
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(WorkerHeartbeat.__table__.delete())  # type: ignore[attr-defined]
        await s.commit()
