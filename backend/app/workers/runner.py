"""Điểm vào worker: `python -m app.workers.runner` (docs/05, DEC-054, DEC-055, BR-08).

Hai luồng trong một tiến trình asyncio: HEAVY (`HEAVY_CONCURRENCY`) và LLM (`LLM_CONCURRENCY`).
Đánh thức bằng `LISTEN pipeline_steps` (poll dự phòng `POLL_S`). Handler đăng ký ở `HANDLERS`
(TASK-011+) nhận `StepContext`, tự lưu kết quả (idempotent) rồi trả danh sách bước con.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

import asyncpg
import httpx

from app.core.config import Settings, get_settings
from app.core.db import Database
from app.core.llm_client import LlmError
from app.models import PipelineStep
from app.models.enums import StepQueue, StepType
from app.services import pipeline
from app.services.pipeline import ChildResolver, NewStep, StepError
from app.workers import queue as q

logger = logging.getLogger("dauthau.worker")

POLL_S = 5.0
STEP_HEARTBEAT_S = 30.0
WORKER_HEARTBEAT_S = 30.0
REAP_EVERY_S = 60.0
LISTEN_CHANNEL = "pipeline_steps"


@dataclass(frozen=True)
class StepContext:
    db: Database
    settings: Settings
    step_id: uuid.UUID
    step_type: StepType
    step_key: str
    package_id: uuid.UUID | None  # null = bước tài liệu KB (DEC-074)
    document_id: uuid.UUID | None
    bidder_id: uuid.UUID | None
    criterion_id: uuid.UUID | None
    attempt: int


Handler = Callable[[StepContext], Awaitable[list[NewStep] | ChildResolver]]

# Đăng ký bởi các module bước (TASK-011: CONVERT/READ_BATCH/OCR_PAGE/EMBED_BATCH, TASK-013: EVALUATE…)
HANDLERS: dict[StepType, Handler] = {}


def classify(exc: BaseException) -> tuple[bool, str]:
    """(transient, thông báo an toàn — không chứa nội dung hồ sơ/prompt)."""
    if isinstance(exc, StepError):
        return exc.transient, str(exc)
    if isinstance(exc, LlmError):
        return exc.transient, str(exc)
    if isinstance(exc, TimeoutError | ConnectionError | OSError):
        return True, f"Lỗi tạm thời: {type(exc).__name__}"
    return False, f"Lỗi xử lý: {type(exc).__name__}"


def _listen_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


class Worker:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        handlers: Mapping[StepType, Handler] | None = None,
        *,
        worker_id: str | None = None,
        poll_s: float = POLL_S,
    ) -> None:
        self.db, self.settings = db, settings
        self.handlers = handlers if handlers is not None else HANDLERS
        self.worker_id = worker_id or f"{os.uname().nodename}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.poll_s = poll_s
        self.limits = {
            StepQueue.HEAVY: settings.HEAVY_CONCURRENCY,
            StepQueue.LLM: settings.LLM_CONCURRENCY,
        }
        self.wake = asyncio.Event()
        self._tasks: dict[StepQueue, set[asyncio.Task[None]]] = {k: set() for k in StepQueue}

    # ---- vòng lặp chính --------------------------------------------------------------------------

    async def run(self, stop: asyncio.Event) -> None:
        logger.info(
            "Worker khởi động id=%s HEAVY=%d LLM=%d bước=%s",
            self.worker_id,
            self.limits[StepQueue.HEAVY],
            self.limits[StepQueue.LLM],
            sorted(t.value for t in self.handlers),
        )
        side = [
            asyncio.create_task(self._listen(stop)),
            asyncio.create_task(self._maintenance(stop)),
        ]
        try:
            while not stop.is_set():
                claimed = 0
                for queue in StepQueue:
                    claimed += await self._fill(queue)
                if claimed:
                    continue  # còn việc → thử nhận tiếp ngay
                await self._sleep(stop)
        finally:
            for t in side:
                t.cancel()
            running = [t for ts in self._tasks.values() for t in ts]
            if running:
                logger.info("Chờ %d bước đang chạy…", len(running))
                await asyncio.gather(*running, return_exceptions=True)
            await asyncio.gather(*side, return_exceptions=True)
        logger.info("Worker dừng.")

    async def _sleep(self, stop: asyncio.Event) -> None:
        self.wake.clear()
        waiter = asyncio.create_task(self.wake.wait())
        stopper = asyncio.create_task(stop.wait())
        try:
            await asyncio.wait({waiter, stopper}, timeout=self.poll_s, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiter.cancel()
            stopper.cancel()

    async def _fill(self, queue: StepQueue) -> int:
        """Nhận tối đa số chỗ trống của luồng; trả số bước đã nhận."""
        tasks = self._tasks[queue]
        claimed = 0
        while len(tasks) < self.limits[queue]:
            try:
                async with self.db.sessionmaker() as s:
                    step = await q.claim(s, queue, self.worker_id, self.handlers.keys())
                    await s.commit()
            except Exception:
                logger.exception("Không nhận được bước từ hàng đợi")
                break
            if step is None:
                break
            task = asyncio.create_task(self._execute(step))
            tasks.add(task)
            task.add_done_callback(self._done_callback(queue))
            claimed += 1
        return claimed

    def _done_callback(self, queue: StepQueue) -> Callable[[asyncio.Task[None]], None]:
        def _done(task: asyncio.Task[None]) -> None:
            self._tasks[queue].discard(task)
            self.wake.set()

        return _done

    # ---- thực thi một bước -------------------------------------------------------------------------

    async def _execute(self, step: PipelineStep) -> None:
        ctx = StepContext(
            db=self.db,
            settings=self.settings,
            step_id=step.id,
            step_type=step.step_type,
            step_key=step.step_key,
            package_id=step.package_id,
            document_id=step.document_id,
            bidder_id=step.bidder_id,
            criterion_id=step.criterion_id,
            attempt=step.attempts,
        )
        beat = asyncio.create_task(self._step_heartbeat(step.id))
        try:
            children = await self.handlers[step.step_type](ctx)
            async with self.db.sessionmaker() as s:
                await pipeline.complete_step(s, step.id, children)
                await s.commit()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            transient, message = classify(exc)
            # Nhật ký chỉ ghi loại lỗi + mã bước, không ghi nội dung (CLAUDE.md — bảo mật)
            logger.warning(
                "Bước %s %s lỗi (%s, thử lần %d)",
                step.step_type.value,
                step.id,
                type(exc).__name__,
                step.attempts,
            )
            try:
                async with self.db.sessionmaker() as s:
                    await pipeline.fail_step(s, step.id, message, transient=transient)
                    await s.commit()
            except Exception:
                logger.exception("Không ghi được lỗi của bước %s", step.id)
        finally:
            beat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await beat

    async def _step_heartbeat(self, step_id: uuid.UUID) -> None:
        while True:
            await asyncio.sleep(STEP_HEARTBEAT_S)
            try:
                async with self.db.sessionmaker() as s:
                    await q.heartbeat(s, step_id)
                    await s.commit()
            except Exception:
                logger.exception("Heartbeat bước %s thất bại", step_id)

    # ---- phụ trợ -----------------------------------------------------------------------------------

    async def reap(self) -> int:
        async with self.db.sessionmaker() as s:
            reaped = await q.reap_stale(s, self.settings.STEP_STALE_MIN)
            await pipeline.settle_reaped(s, reaped)
            await s.commit()
        return len(reaped)

    async def _maintenance(self, stop: asyncio.Event) -> None:
        last_reap = 0.0
        loop = asyncio.get_running_loop()
        while not stop.is_set():
            try:
                async with self.db.sessionmaker() as s:
                    await q.beat_worker(s, self.worker_id, sorted(k.value for k in StepQueue))
                    await s.commit()
                if loop.time() - last_reap >= REAP_EVERY_S:
                    last_reap = loop.time()
                    if n := await self.reap():
                        logger.warning("Đã chuyển %d bước treo sang LOI", n)
            except Exception:
                logger.exception("Bảo trì hàng đợi thất bại")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), WORKER_HEARTBEAT_S)

    async def _listen(self, stop: asyncio.Event) -> None:
        """LISTEN/NOTIFY để đánh thức < 1 s; mất kết nối thì thử lại, trong lúc đó poll dự phòng vẫn chạy."""
        while not stop.is_set():
            conn: asyncpg.Connection | None = None
            try:
                conn = await asyncpg.connect(_listen_dsn(self.settings.DATABASE_URL), timeout=10)
                await conn.add_listener(LISTEN_CHANNEL, lambda *_: self.wake.set())
                while not stop.is_set() and not conn.is_closed():
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(stop.wait(), 5)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("LISTEN lỗi (%s) — dùng poll %.0fs", type(exc).__name__, self.poll_s)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), 5)
            finally:
                if conn is not None and not conn.is_closed():
                    with contextlib.suppress(Exception):
                        await conn.close(timeout=2)


async def startup_check(settings: Settings, http_client: httpx.AsyncClient | None = None) -> None:
    """TC-25: embedding trả sai chiều → dừng khởi động với lỗi rõ. Lỗi mạng chỉ cảnh báo (bước sẽ retry)."""
    from app.core.llm_client import EmbeddingDimMismatch, LlmClient

    llm = LlmClient(settings, http_client=http_client)
    try:
        await llm.verify_embedding_dim()
    except EmbeddingDimMismatch:
        raise
    except Exception as exc:
        logger.warning("Chưa kiểm được chiều embedding (%s) — sẽ thử lại khi chạy bước", type(exc).__name__)
    finally:
        await llm.aclose()


async def run(stop: asyncio.Event | None = None) -> None:
    settings = get_settings()  # cấu hình sai → dừng ngay, không chạy nửa vời
    stop = stop or asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    from app.workers import handlers

    handlers.register(HANDLERS)
    db = Database.from_url(settings.DATABASE_URL)
    check = asyncio.create_task(startup_check(settings))  # chạy nền: LLM chậm không chặn hàng đợi

    def _on_check_done(t: asyncio.Task[None]) -> None:
        if not t.cancelled() and (exc := t.exception()) is not None:
            logger.error("Dừng worker: %s", exc)
            stop.set()

    check.add_done_callback(_on_check_done)
    try:
        await Worker(db, settings).run(stop)
    finally:
        check.cancel()
        await asyncio.gather(check, return_exceptions=True)
        await db.dispose()
    if check.done() and not check.cancelled() and check.exception() is not None:
        raise SystemExit(1)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run())


if __name__ == "__main__":
    main()
