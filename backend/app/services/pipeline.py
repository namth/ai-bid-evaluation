"""Điều phối bước pipeline (BR-08, BR-19): hoàn tất/thất bại bước, bước con cùng transaction, retry.

Quy tắc cốt lõi: khoá dòng gói (`FOR UPDATE`) trước khi đổi bước để các worker kết thúc bước cuối
cùng của một gói nối đuôi nhau — người đến sau nhìn thấy thay đổi đã commit của người trước nên
luôn có đúng một bên chuyển gói sang EXPERT_REVIEW (không bỏ sót, không chuyển sớm).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.models import Document, Package, PipelineStep, User
from app.models.enums import DocumentStatus, PackageStatus, StepStatus, StepType
from app.services import audit
from app.services.state_machine import transition
from app.workers.queue import BACKOFF_S, QUEUE_OF, clip_error

OPEN = (StepStatus.PENDING, StepStatus.RUNNING)


@dataclass(frozen=True)
class NewStep:
    """Bước con do handler đề xuất; `queue` suy ra từ `step_type`."""

    step_type: StepType
    step_key: str
    document_id: uuid.UUID | None = None
    bidder_id: uuid.UUID | None = None
    criterion_id: uuid.UUID | None = None


# Bước con tính **sau khi đã khoá gói và đánh dấu bước cha DONE** (trong cùng transaction) — dùng khi
# bước con chỉ được tạo lúc anh em của nó đã xong (vd EMBED_BATCH sau OCR_PAGE cuối của cụm).
ChildResolver = Callable[[AsyncSession], Awaitable[list[NewStep]]]


class StepError(Exception):
    """Handler ném khi biết rõ loại lỗi. `transient=True` → retry theo backoff, ngược lại → LOI ngay.

    Thông báo hiển thị cho người dùng: không được chứa nội dung hồ sơ hay prompt.
    """

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


async def _lock_package(session: AsyncSession, package_id: uuid.UUID) -> Package:
    package = await session.scalar(
        select(Package)
        .where(Package.id == package_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if package is None:
        raise AppError(ErrorCode.PACKAGE_NOT_FOUND)
    return package


async def _lock_running_step(session: AsyncSession, step_id: uuid.UUID) -> PipelineStep | None:
    """Khoá gói rồi bước; trả None nếu bước không còn RUNNING (vd bị dọn LOI vì heartbeat cũ)."""
    package_id = await session.scalar(select(PipelineStep.package_id).where(PipelineStep.id == step_id))
    if package_id is None:
        return None
    await _lock_package(session, package_id)
    step = await session.scalar(
        select(PipelineStep)
        .where(PipelineStep.id == step_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if step is None or step.status is not StepStatus.RUNNING:
        return None
    return step


async def finish_package_if_done(session: AsyncSession, package_id: uuid.UUID) -> bool:
    """PROCESSING và không còn bước PENDING/RUNNING → EXPERT_REVIEW (hệ thống, audit). Gọi khi đã khoá gói."""
    package = await _lock_package(session, package_id)
    if package.status is not PackageStatus.PROCESSING:
        return False
    open_count = await session.scalar(
        select(func.count(PipelineStep.id)).where(
            PipelineStep.package_id == package_id, PipelineStep.status.in_(OPEN)
        )
    )
    if open_count:
        return False
    await transition(session, package_id, PackageStatus.EXPERT_REVIEW, actor=None)
    return True


async def _add_children(session: AsyncSession, package_id: uuid.UUID, children: list[NewStep]) -> None:
    for c in children:
        inserted = await session.scalar(
            pg_insert(PipelineStep)
            .values(
                package_id=package_id,
                document_id=c.document_id,
                bidder_id=c.bidder_id,
                criterion_id=c.criterion_id,
                step_type=c.step_type,
                queue=QUEUE_OF[c.step_type],
                step_key=c.step_key,
            )
            .on_conflict_do_nothing(index_elements=["step_type", "step_key"])
            .returning(PipelineStep.id)
        )
        if inserted is None:
            # Đã có: DONE → bỏ qua (idempotent); LOI → chạy lại theo dây chuyền (BR-19)
            await session.execute(
                update(PipelineStep)
                .where(
                    PipelineStep.step_type == c.step_type,
                    PipelineStep.step_key == c.step_key,
                    PipelineStep.status == StepStatus.LOI,
                )
                .values(
                    status=StepStatus.PENDING,
                    attempts=0,
                    last_error=None,
                    run_after=func.now(),
                    finished_at=None,
                    locked_by=None,
                )
            )


async def settle_document(session: AsyncSession, document_id: uuid.UUID | None) -> None:
    """Hết bước mở của tài liệu → READY (mọi bước DONE) hoặc FAILED (có bước LOI)."""
    if document_id is None:
        return
    doc = await session.get(Document, document_id)
    if doc is None or doc.status is not DocumentStatus.PROCESSING:
        return
    counts = dict(
        (
            await session.execute(
                select(PipelineStep.status, func.count(PipelineStep.id))
                .where(PipelineStep.document_id == document_id)
                .group_by(PipelineStep.status)
            )
        )
        .tuples()
        .all()
    )
    if counts.get(StepStatus.PENDING) or counts.get(StepStatus.RUNNING):
        return
    doc.status = DocumentStatus.FAILED if counts.get(StepStatus.LOI) else DocumentStatus.READY


async def complete_step(
    session: AsyncSession, step_id: uuid.UUID, children: list[NewStep] | ChildResolver
) -> bool:
    """Đánh dấu DONE + tạo bước con + kiểm chuyển gói, **trong một transaction** (BR-08). Không commit."""
    step = await _lock_running_step(session, step_id)
    if step is None:
        return False
    step.status = StepStatus.DONE
    step.finished_at = func.now()
    step.locked_by = None
    step.last_error = None
    await session.flush()
    resolved = await children(session) if callable(children) else children
    await _add_children(session, step.package_id, resolved)
    await settle_document(session, step.document_id)
    await finish_package_if_done(session, step.package_id)
    return True


async def fail_step(
    session: AsyncSession, step_id: uuid.UUID, error: str, *, transient: bool
) -> StepStatus | None:
    """Lỗi tạm thời → PENDING với `run_after` lùi 2/8/32 s; hết lượt hoặc lỗi tất định → LOI. Không commit."""
    step = await _lock_running_step(session, step_id)
    if step is None:
        return None
    step.last_error = clip_error(error)
    step.locked_by = None
    if transient and step.attempts <= len(BACKOFF_S):
        step.status = StepStatus.PENDING
        step.run_after = func.now() + timedelta(seconds=BACKOFF_S[step.attempts - 1])
    else:
        step.status = StepStatus.LOI
        step.finished_at = func.now()
    await session.flush()
    if step.status is StepStatus.LOI:
        await settle_document(session, step.document_id)
        await finish_package_if_done(session, step.package_id)
    return step.status


async def settle_reaped(session: AsyncSession, steps: list[PipelineStep]) -> None:
    """Sau `queue.reap_stale`: mỗi gói có bước vừa thành LOI có thể đã hết bước mở."""
    for document_id in sorted({s.document_id for s in steps if s.document_id}, key=str):
        await settle_document(session, document_id)
    for package_id in sorted({s.package_id for s in steps}, key=str):
        await finish_package_if_done(session, package_id)


async def retry_step(
    session: AsyncSession, package_id: uuid.UUID, step_id: uuid.UUID, *, actor: User, ip: str | None
) -> PipelineStep:
    """Chạy lại thủ công: chỉ bước LOI; PENDING, attempts=0 (BR-08). Không commit."""
    package = await _lock_package(session, package_id)
    step = await session.scalar(
        select(PipelineStep)
        .where(PipelineStep.id == step_id, PipelineStep.package_id == package_id)
        .with_for_update()
    )
    if step is None:
        raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy bước xử lý")
    if package.status not in (PackageStatus.PROCESSING, PackageStatus.EXPERT_REVIEW):
        raise AppError(ErrorCode.INVALID_STATE, details={"guard": "PACKAGE_NOT_RETRYABLE"})
    if step.status is not StepStatus.LOI:
        raise AppError(ErrorCode.INVALID_STATE, details={"guard": "STEP_NOT_FAILED"})
    step.status = StepStatus.PENDING
    step.attempts = 0
    step.last_error = None
    step.run_after = func.now()
    step.finished_at = None
    step.locked_by = None
    await session.flush()
    await audit.record(
        session,
        actor_id=actor.id,
        action="STEP_RETRIED",
        entity="pipeline_steps",
        entity_id=step.id,
        after={"step_type": step.step_type.value, "package_id": str(package_id)},
        ip=ip,
    )
    await session.refresh(step)
    return step


async def embeds_settled(session: AsyncSession, package_id: uuid.UUID, bidder_id: uuid.UUID) -> bool:
    """Điều kiện tạo EVALUATE của nhà thầu (BR-08): không còn bước mở (CONVERT…EMBED_BATCH) nào của tài liệu
    nhà thầu và của HSMT — chúng đã DONE hoặc LOI."""
    doc_ids = select(Document.id).where(
        Document.package_id == package_id,
        (Document.bidder_id == bidder_id) | Document.bidder_id.is_(None),
    )
    open_count = await session.scalar(
        select(func.count(PipelineStep.id)).where(
            PipelineStep.document_id.in_(doc_ids),
            PipelineStep.status.in_(OPEN),
            PipelineStep.step_type != StepType.EVALUATE,
        )
    )
    return not open_count
