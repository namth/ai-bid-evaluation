"""Hàng đợi Postgres (DEC-054, DEC-055, BR-08): nhận bước, heartbeat, dọn bước chết, backoff.

Mọi hàm nhận `AsyncSession` và **không commit** — người gọi quyết định ranh giới transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, exists, func, not_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import Document, PipelineStep, WorkerHeartbeat
from app.models.enums import StepQueue, StepStatus, StepType

# BR-08: lỗi tạm thời retry 3 lần, lùi 2 s / 8 s / 32 s; lần thứ 4 thất bại → LOI
BACKOFF_S: tuple[int, ...] = (2, 8, 32)
MAX_ERROR_CHARS = 2000

QUEUE_OF: dict[StepType, StepQueue] = {
    StepType.CONVERT: StepQueue.HEAVY,
    StepType.READ_BATCH: StepQueue.HEAVY,
    StepType.EXPORT: StepQueue.HEAVY,
    StepType.OCR_PAGE: StepQueue.LLM,
    StepType.EMBED_BATCH: StepQueue.LLM,
    StepType.EVALUATE: StepQueue.LLM,
}


_OPEN = (StepStatus.PENDING, StepStatus.RUNNING)
_READ_STEPS = (StepType.CONVERT, StepType.READ_BATCH, StepType.OCR_PAGE)


def _waiting_on_dependencies() -> Any:
    """Bước chưa được nhận vì bước đọc của nó đang mở (BR-19: chạy lại theo dây chuyền).

    - EMBED_BATCH chờ CONVERT/READ_BATCH/OCR_PAGE của cùng tài liệu.
    - EVALUATE chờ mọi bước đọc/embed của tài liệu nhà thầu và HSMT (cùng điều kiện `embeds_settled`).
    """
    dep = aliased(PipelineStep)
    same_doc = exists().where(
        dep.document_id == PipelineStep.document_id, dep.status.in_(_OPEN), dep.step_type.in_(_READ_STEPS)
    )
    bidder_docs = select(Document.id).where(
        Document.package_id == PipelineStep.package_id,
        or_(Document.bidder_id == PipelineStep.bidder_id, Document.bidder_id.is_(None)),
    )
    any_doc = exists().where(
        dep.package_id == PipelineStep.package_id,
        dep.status.in_(_OPEN),
        dep.step_type.in_((*_READ_STEPS, StepType.EMBED_BATCH)),
        dep.document_id.in_(bidder_docs.correlate(PipelineStep)),
    )
    return or_(
        and_(PipelineStep.step_type == StepType.EMBED_BATCH, same_doc),
        and_(PipelineStep.step_type == StepType.EVALUATE, any_doc),
    )


async def claim(
    session: AsyncSession, queue: StepQueue, worker_id: str, step_types: Collection[StepType]
) -> PipelineStep | None:
    """Lấy một bước PENDING đến hạn của luồng `queue` bằng `FOR UPDATE SKIP LOCKED`, đặt RUNNING.

    `attempts` tăng ngay khi nhận (đếm số lần chạy). Trả None nếu không có việc.
    """
    if not step_types:
        return None
    step = await session.scalar(
        select(PipelineStep)
        .where(
            PipelineStep.status == StepStatus.PENDING,
            PipelineStep.queue == queue,
            PipelineStep.run_after <= func.now(),
            PipelineStep.step_type.in_(step_types),
            not_(_waiting_on_dependencies()),
        )
        .order_by(PipelineStep.run_after, PipelineStep.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if step is None:
        return None
    step.status = StepStatus.RUNNING
    step.attempts += 1
    step.locked_by = worker_id
    step.heartbeat_at = func.now()
    step.started_at = func.now()
    step.finished_at = None
    await session.flush()
    await session.refresh(step)
    return step


async def heartbeat(session: AsyncSession, step_id: uuid.UUID) -> None:
    await session.execute(
        update(PipelineStep)
        .where(PipelineStep.id == step_id, PipelineStep.status == StepStatus.RUNNING)
        .values(heartbeat_at=func.now())
    )


async def reap_stale(session: AsyncSession, stale_min: int) -> list[PipelineStep]:
    """Bước RUNNING có heartbeat cũ hơn `stale_min` phút (worker chết) → LOI (BR-08)."""
    rows = await session.scalars(
        update(PipelineStep)
        .where(
            PipelineStep.status == StepStatus.RUNNING,
            func.coalesce(PipelineStep.heartbeat_at, PipelineStep.started_at, PipelineStep.created_at)
            < func.now() - timedelta(minutes=stale_min),
        )
        .values(
            status=StepStatus.LOI,
            last_error="Worker ngừng phản hồi (quá hạn heartbeat)",
            finished_at=func.now(),
            locked_by=None,
        )
        .returning(PipelineStep)
    )
    return list(rows.all())


async def beat_worker(session: AsyncSession, worker_id: str, queues: list[str]) -> None:
    stmt = pg_insert(WorkerHeartbeat).values(worker_id=worker_id, seen_at=func.now(), queues=queues)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[WorkerHeartbeat.worker_id], set_={"seen_at": func.now(), "queues": queues}
        )
    )


def clip_error(message: str) -> str:
    return message[:MAX_ERROR_CHARS]
