"""TASK-010: bước pipeline — idempotent (TC-16), retry/backoff (TC-17), bước con cùng transaction, API."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from app.models import AuditLog, Package, PipelineStep
from app.models.enums import PackageStatus, StepStatus, StepType, UserRole
from app.services import pipeline
from app.services.pipeline import NewStep, StepError
from app.workers.runner import StepContext, Worker, classify
from tests.integration.conftest import UserFactory, api_settings, login_as
from tests.integration.helpers import (
    PACKAGES,
    add_step,
    clear_open_steps,
    create_package,
    get_step,
    set_package_status,
)

EVAL = StepType.EVALUATE


@pytest.fixture
async def world(client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI) -> dict[str, Any]:
    await clear_open_steps(api_app)
    owner, outsider = await make_user(), await make_user()
    leader = await make_user(UserRole.LANH_DAO)
    await login_as(client, owner)
    pid = uuid.UUID(str((await create_package(client))["id"]))
    other = uuid.UUID(str((await create_package(client))["id"]))
    for p in (pid, other):
        await set_package_status(api_app, p, PackageStatus.PROCESSING)
    return {"owner": owner, "outsider": outsider, "leader": leader, "pid": pid, "other": other}


async def _pkg_status(app: FastAPI, pid: uuid.UUID) -> PackageStatus:
    async with app.state.db.sessionmaker() as s:
        status = await s.scalar(select(Package.status).where(Package.id == pid))
        assert status is not None
        return status


async def _complete(app: FastAPI, step_id: uuid.UUID, children: list[NewStep]) -> bool:
    async with app.state.db.sessionmaker() as s:
        ok = await pipeline.complete_step(s, step_id, children)
        await s.commit()
        return ok


async def _fail(app: FastAPI, step_id: uuid.UUID, msg: str = "x", *, transient: bool) -> StepStatus | None:
    async with app.state.db.sessionmaker() as s:
        res = await pipeline.fail_step(s, step_id, msg, transient=transient)
        await s.commit()
        return res


async def _running(app: FastAPI, pid: uuid.UUID, key: str | None = None, attempts: int = 1) -> uuid.UUID:
    return await add_step(app, pid, EVAL, key, status=StepStatus.RUNNING, attempts=attempts)


# ---- Idempotent / bước con ------------------------------------------------------------------------


async def test_hoan_tat_hai_lan_khong_nhan_doi_buoc_con(api_app: FastAPI, world: dict[str, Any]) -> None:
    pid = world["pid"]
    step = await _running(api_app, pid)
    child = NewStep(StepType.EMBED_BATCH, "c1")
    assert await _complete(api_app, step, [child]) is True
    assert await _complete(api_app, step, [child]) is False  # không còn RUNNING → no-op
    async with api_app.state.db.sessionmaker() as s:
        n = await s.scalar(select(func.count(PipelineStep.id)).where(PipelineStep.package_id == pid))
    assert n == 2
    assert await _pkg_status(api_app, pid) is PackageStatus.PROCESSING  # còn con PENDING


async def test_buoc_con_da_done_giu_nguyen_buoc_con_loi_chay_lai_day_chuyen(
    api_app: FastAPI, world: dict[str, Any]
) -> None:
    pid = world["pid"]
    done = await add_step(api_app, pid, StepType.EMBED_BATCH, "d", status=StepStatus.DONE, attempts=1)
    loi = await add_step(api_app, pid, StepType.EMBED_BATCH, "l", status=StepStatus.LOI, attempts=4)
    await add_step(api_app, pid, StepType.EXPORT, status=StepStatus.DONE)  # để gói không kẹt
    parent = await _running(api_app, pid)
    await _complete(api_app, parent, [NewStep(StepType.EMBED_BATCH, "d"), NewStep(StepType.EMBED_BATCH, "l")])
    d, lo = await get_step(api_app, done), await get_step(api_app, loi)
    assert (d.status, d.attempts) == (StepStatus.DONE, 1)  # type: ignore[attr-defined]
    assert (lo.status, lo.attempts, lo.last_error) == (StepStatus.PENDING, 0, None)  # type: ignore[attr-defined]


async def test_hai_buoc_cuoi_xong_dong_thoi_chi_chuyen_goi_mot_lan(
    api_app: FastAPI, world: dict[str, Any]
) -> None:
    pid = world["pid"]
    a, b = await _running(api_app, pid), await _running(api_app, pid)
    # Xác định: A hoàn tất nhưng chưa commit; B hoàn tất song song phải chờ khoá gói rồi mới đếm
    async with api_app.state.db.sessionmaker() as sa:
        assert await pipeline.complete_step(sa, a, [])
        task_b = asyncio.create_task(_complete(api_app, b, []))
        await asyncio.sleep(0.3)
        await sa.commit()
    assert await task_b
    assert await _pkg_status(api_app, pid) is PackageStatus.EXPERT_REVIEW
    async with api_app.state.db.sessionmaker() as s:
        n = await s.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.entity_id == pid,
                AuditLog.action == "PACKAGE_STATUS_CHANGED",
                AuditLog.after["status"].astext == "EXPERT_REVIEW",
            )
        )
    assert n == 1


async def test_buoc_loi_cuoi_cung_cung_chuyen_goi(api_app: FastAPI, world: dict[str, Any]) -> None:
    pid = world["pid"]
    ok, bad = await _running(api_app, pid), await _running(api_app, pid)
    await _complete(api_app, ok, [])
    assert await _fail(api_app, bad, "hỏng", transient=False) is StepStatus.LOI
    assert await _pkg_status(api_app, pid) is PackageStatus.EXPERT_REVIEW


async def test_buoc_khong_con_running_bi_bo_qua(api_app: FastAPI, world: dict[str, Any]) -> None:
    dead = await add_step(api_app, world["pid"], EVAL, status=StepStatus.LOI)
    assert await _complete(api_app, dead, []) is False
    assert await _fail(api_app, dead, "x", transient=True) is None
    assert (await get_step(api_app, dead)).status is StepStatus.LOI  # type: ignore[attr-defined]


# ---- Retry / backoff (BR-08, TC-17) -----------------------------------------------------------------


async def test_backoff_2_8_32_roi_loi_o_lan_thu_4(api_app: FastAPI, world: dict[str, Any]) -> None:
    pid = world["pid"]
    for attempt, wait in ((1, 2), (2, 8), (3, 32)):
        step = await _running(api_app, pid, attempts=attempt)
        assert await _fail(api_app, step, "429", transient=True) is StepStatus.PENDING
        async with api_app.state.db.sessionmaker() as s:
            delay = await s.scalar(
                select(func.extract("epoch", PipelineStep.run_after - func.now())).where(
                    PipelineStep.id == step
                )
            )
        assert delay is not None and wait - 1.5 < delay <= wait
    last = await _running(api_app, pid, attempts=4)
    assert await _fail(api_app, last, "429", transient=True) is StepStatus.LOI
    assert (await get_step(api_app, last)).last_error == "429"  # type: ignore[attr-defined]


async def test_loi_tat_dinh_loi_ngay(api_app: FastAPI, world: dict[str, Any]) -> None:
    step = await _running(api_app, world["pid"], attempts=1)
    assert await _fail(api_app, step, "PDF hỏng", transient=False) is StepStatus.LOI


async def _run_until_settled(app: FastAPI, handler: Any, pid: uuid.UUID, seconds: float = 4) -> None:
    worker = Worker(app.state.db, api_settings(), {EVAL: handler}, poll_s=0.05)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    try:
        for _ in range(int(seconds / 0.1)):
            if await _pkg_status(app, pid) is not PackageStatus.PROCESSING:
                break
            await asyncio.sleep(0.1)
    finally:
        stop.set()
        await asyncio.wait_for(task, 10)


@pytest.fixture
def fast_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "BACKOFF_S", (0, 0, 0))


@pytest.mark.usefixtures("fast_backoff")
async def test_429_hai_lan_roi_thanh_cong_attempts_3(api_app: FastAPI, world: dict[str, Any]) -> None:
    pid = world["pid"]
    step = await add_step(api_app, pid, EVAL)

    async def handler(ctx: StepContext) -> list[NewStep]:
        if ctx.attempt <= 2:
            raise StepError("429 Too Many Requests", transient=True)
        return []

    await _run_until_settled(api_app, handler, pid)
    done = await get_step(api_app, step)
    assert (done.status, done.attempts) == (StepStatus.DONE, 3)  # type: ignore[attr-defined]


@pytest.mark.usefixtures("fast_backoff")
async def test_429_bon_lan_loi_roi_retry_thu_cong_thanh_cong(
    client: httpx.AsyncClient, api_app: FastAPI, world: dict[str, Any]
) -> None:
    pid = world["pid"]
    step = await add_step(api_app, pid, EVAL)
    calls = {"n": 0}

    async def handler(ctx: StepContext) -> list[NewStep]:
        calls["n"] += 1
        if calls["n"] <= 4:
            raise StepError("429", transient=True)
        return []

    await _run_until_settled(api_app, handler, pid)
    failed = await get_step(api_app, step)
    assert (failed.status, failed.attempts) == (StepStatus.LOI, 4)  # type: ignore[attr-defined]
    assert await _pkg_status(api_app, pid) is PackageStatus.EXPERT_REVIEW

    r = await client.post(f"{PACKAGES}/{pid}/steps/{step}/retry")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["attempts"], r.json()["last_error"]) == ("PENDING", 0, None)
    worker = Worker(api_app.state.db, api_settings(), {EVAL: handler}, poll_s=0.05)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    for _ in range(40):
        if (await get_step(api_app, step)).status is StepStatus.DONE:  # type: ignore[attr-defined]
            break
        await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(task, 10)
    assert (await get_step(api_app, step)).status is StepStatus.DONE  # type: ignore[attr-defined]
    assert await _pkg_status(api_app, pid) is PackageStatus.EXPERT_REVIEW  # giữ nguyên


@pytest.mark.parametrize(
    ("exc", "transient"),
    [
        (StepError("x", transient=True), True),
        (StepError("x"), False),
        (TimeoutError(), True),
        (ConnectionResetError(), True),
        (ValueError("nội dung hồ sơ bí mật"), False),
    ],
)
def test_phan_loai_loi(exc: Exception, transient: bool) -> None:
    got, message = classify(exc)
    assert got is transient
    assert "bí mật" not in message


# ---- API ------------------------------------------------------------------------------------------


async def test_api_steps_va_retry_phan_quyen(
    client: httpx.AsyncClient, api_app: FastAPI, world: dict[str, Any]
) -> None:
    pid, other = world["pid"], world["other"]
    loi = await add_step(api_app, pid, EVAL, status=StepStatus.LOI, attempts=4, last_error="hỏng")
    running = await _running(api_app, pid)
    foreign = await add_step(api_app, other, EVAL, status=StepStatus.LOI)

    r = await client.get(f"{PACKAGES}/{pid}/steps")
    assert r.status_code == 200
    assert {s["id"] for s in r.json()["items"]} == {str(loi), str(running)}
    assert all("locked_by" not in s for s in r.json()["items"])

    url = f"{PACKAGES}/{pid}/steps/{{}}/retry"
    assert (await client.post(url.format(running))).status_code == 409  # không phải LOI
    assert (await client.post(url.format(running))).json()["error"]["details"] == {"guard": "STEP_NOT_FAILED"}
    assert (await client.post(url.format(foreign))).status_code == 404  # bước của gói khác
    assert (await client.post(url.format(uuid.uuid4()))).status_code == 404

    await login_as(client, world["outsider"])
    assert (await client.get(f"{PACKAGES}/{pid}/steps")).status_code == 404
    assert (await client.post(url.format(loi))).status_code == 404
    await login_as(client, world["leader"])
    assert (await client.get(f"{PACKAGES}/{pid}/steps")).status_code == 200
    assert (await client.post(url.format(loi))).status_code == 403
    assert (await get_step(api_app, loi)).status is StepStatus.LOI  # type: ignore[attr-defined]

    await login_as(client, world["owner"])
    assert (await client.post(url.format(loi))).status_code == 200
    async with api_app.state.db.sessionmaker() as s:
        n = await s.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.entity_id == loi, AuditLog.action == "STEP_RETRIED"
            )
        )
    assert n == 1


async def test_retry_khi_goi_da_hoan_tat_409(
    client: httpx.AsyncClient, api_app: FastAPI, world: dict[str, Any]
) -> None:
    pid = world["pid"]
    loi = await add_step(api_app, pid, EVAL, status=StepStatus.LOI)
    await set_package_status(api_app, pid, PackageStatus.DRAFT)
    r = await client.post(f"{PACKAGES}/{pid}/steps/{loi}/retry")
    assert r.status_code == 409
    assert r.json()["error"]["details"] == {"guard": "PACKAGE_NOT_RETRYABLE"}


async def test_embeds_settled_dieu_kien_tao_evaluate(api_app: FastAPI, world: dict[str, Any]) -> None:
    from app.models import Bidder, Document
    from app.models.enums import DocumentKind

    pid = world["pid"]
    async with api_app.state.db.sessionmaker() as s:
        bidder = Bidder(package_id=pid, name="NT")
        s.add(bidder)
        await s.flush()
        hsmt = Document(
            kind=DocumentKind.HSMT,
            package_id=pid,
            original_name="a.pdf",
            original_path="a",
            sha256="0" * 64,
            size_bytes=1,
        )
        ehsdt = Document(
            kind=DocumentKind.EHSDT,
            package_id=pid,
            bidder_id=bidder.id,
            original_name="b.pdf",
            original_path="b",
            sha256="1" * 64,
            size_bytes=1,
        )
        s.add_all([hsmt, ehsdt])
        await s.commit()
        bid, d1, d2 = bidder.id, hsmt.id, ehsdt.id

    async def settled() -> bool:
        async with api_app.state.db.sessionmaker() as s:
            return await pipeline.embeds_settled(s, pid, bid)

    e1 = await add_step(api_app, pid, StepType.EMBED_BATCH, "h", document_id=d1, status=StepStatus.DONE)
    e2 = await add_step(api_app, pid, StepType.EMBED_BATCH, "e", document_id=d2, status=StepStatus.RUNNING)
    assert not await settled()  # E-HSDT còn chạy
    async with api_app.state.db.sessionmaker() as s:
        step = await s.get(PipelineStep, e2)
        assert step is not None
        step.status = StepStatus.LOI
        await s.commit()
    assert await settled()  # DONE hoặc LOI đều tính là xong
    await add_step(api_app, pid, StepType.READ_BATCH, "r", document_id=d1)
    assert not await settled()  # HSMT còn bước mở
    assert e1
