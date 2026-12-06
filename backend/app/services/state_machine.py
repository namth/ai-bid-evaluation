"""Máy trạng thái gói thầu (BR-01, DEC-021): mọi chuyển trạng thái đi qua `transition`.

Gọi trong transaction của request/worker; hàm khoá dòng gói (`FOR UPDATE`), kiểm quyền + guard,
áp side-effect, ghi audit `PACKAGE_STATUS_CHANGED` rồi flush — **không commit** (docs/09).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.core.security import utcnow
from app.models import Bidder, CriteriaSet, Criterion, Document, Evaluation, Package, PipelineStep, User
from app.models.enums import (
    CriterionKind,
    DocumentKind,
    PackageStatus,
    StepQueue,
    StepStatus,
    StepType,
    UserRole,
)
from app.services import audit

RETURN_REASON_MIN_LENGTH = 10


@dataclass(frozen=True)
class Rule:
    """Ai được chuyển; `roles` rỗng = chỉ hệ thống (actor None)."""

    roles: frozenset[UserRole]


_A, _C, _L = UserRole.ADMIN, UserRole.CHUYEN_VIEN, UserRole.LANH_DAO
S = PackageStatus

TRANSITIONS: dict[tuple[PackageStatus, PackageStatus], Rule] = {
    (S.DRAFT, S.PROCESSING): Rule(frozenset({_A, _C})),
    (S.PROCESSING, S.EXPERT_REVIEW): Rule(frozenset()),
    (S.EXPERT_REVIEW, S.LEADER_REVIEW): Rule(frozenset({_C})),
    (S.LEADER_REVIEW, S.COMPLETED): Rule(frozenset({_L})),
    (S.LEADER_REVIEW, S.EXPERT_REVIEW): Rule(frozenset({_L})),
}


def _invalid(guard: str, message: str) -> AppError:
    return AppError(ErrorCode.INVALID_STATE, message, {"guard": guard})


async def _count(session: AsyncSession, stmt: object) -> int:
    return int(await session.scalar(stmt) or 0)  # type: ignore[call-overload]


async def _guard_start(session: AsyncSession, package: Package) -> list[Document]:
    """DRAFT → PROCESSING: có E-HSMT (DEC-049), ≥ 1 nhà thầu, mỗi nhà thầu ≥ 1 E-HSDT, có tiêu chí."""
    docs = list(
        (
            await session.scalars(
                select(Document).where(
                    Document.package_id == package.id,
                    Document.kind.in_([DocumentKind.HSMT, DocumentKind.EHSDT]),
                )
            )
        ).all()
    )
    if not any(d.kind is DocumentKind.HSMT for d in docs):
        raise _invalid("HSMT_REQUIRED", "Cần tải lên E-HSMT trước khi bắt đầu xử lý")
    bidder_ids = set((await session.scalars(select(Bidder.id).where(Bidder.package_id == package.id))).all())
    if not bidder_ids:
        raise _invalid("BIDDER_REQUIRED", "Gói thầu chưa có nhà thầu nào")
    with_ehsdt = {d.bidder_id for d in docs if d.kind is DocumentKind.EHSDT}
    missing = bidder_ids - with_ehsdt
    if missing:
        raise AppError(
            ErrorCode.INVALID_STATE,
            "Có nhà thầu chưa có tệp E-HSDT",
            {"guard": "BIDDER_WITHOUT_EHSDT", "bidder_ids": sorted(str(b) for b in missing)},
        )
    usable = 0
    if package.criteria_set_id is not None:
        usable = await _count(
            session,
            select(func.count(Criterion.id)).where(
                Criterion.set_id == package.criteria_set_id, Criterion.kind != CriterionKind.GROUP
            ),
        )
    if usable == 0:
        raise _invalid("CRITERIA_REQUIRED", "Bộ tiêu chí cần có ít nhất một tiêu chí đánh giá")
    return docs


async def _apply_start(session: AsyncSession, package: Package, docs: list[Document]) -> None:
    """Khoá bộ tiêu chí và tạo bước CONVERT cho HSMT + mọi E-HSDT (cùng transaction, BR-01)."""
    if package.criteria_set_id is not None:
        criteria_set = await session.get(CriteriaSet, package.criteria_set_id)
        if criteria_set is not None and criteria_set.locked_at is None:
            criteria_set.locked_at = utcnow()
    for d in docs:
        session.add(
            PipelineStep(
                package_id=package.id,
                document_id=d.id,
                bidder_id=d.bidder_id,
                step_type=StepType.CONVERT,
                queue=StepQueue.HEAVY,
                step_key=str(d.id),
            )
        )
    await session.flush()  # trigger pg_notify đánh thức worker khi commit


async def _guard_processed(session: AsyncSession, package: Package) -> None:
    """PROCESSING → EXPERT_REVIEW: mọi bước ở DONE hoặc LOI (BR-08)."""
    open_steps = await _count(
        session,
        select(func.count(PipelineStep.id)).where(
            PipelineStep.package_id == package.id,
            PipelineStep.status.in_([StepStatus.PENDING, StepStatus.RUNNING]),
        ),
    )
    if open_steps:
        raise _invalid("STEPS_NOT_FINISHED", "Còn bước xử lý chưa hoàn tất")


async def _guard_submit(session: AsyncSession, package: Package) -> None:
    """EXPERT_REVIEW → LEADER_REVIEW: mọi evaluation có KQ chuyên gia (BR-16), không còn bước mở."""
    await _guard_processed(session, package)
    unreviewed = await _count(
        session,
        select(func.count(Evaluation.id))
        .join(Bidder, Bidder.id == Evaluation.bidder_id)
        .where(Bidder.package_id == package.id, Evaluation.expert_result.is_(None)),
    )
    if unreviewed:
        raise AppError(
            ErrorCode.REVIEW_INCOMPLETE,
            details={"guard": "REVIEW_INCOMPLETE", "unreviewed": unreviewed},
        )


async def transition(
    session: AsyncSession,
    package_id: uuid.UUID,
    to: PackageStatus,
    *,
    actor: User | None,
    ip: str | None = None,
    reason: str | None = None,
) -> Package:
    """Chuyển gói sang `to`. Cặp không có trong BR-01 → 409 `INVALID_STATE`; actor sai vai trò → 403."""
    package = await session.scalar(select(Package).where(Package.id == package_id).with_for_update())
    if package is None:
        raise AppError(ErrorCode.PACKAGE_NOT_FOUND)
    frm = package.status
    rule = TRANSITIONS.get((frm, to))
    if rule is None:
        raise AppError(
            ErrorCode.INVALID_STATE,
            f"Không thể chuyển gói từ {frm.value} sang {to.value}",
            {"guard": "TRANSITION_NOT_ALLOWED", "from": frm.value, "to": to.value},
        )
    if (actor is None) != (not rule.roles) or (actor is not None and actor.role not in rule.roles):
        raise AppError(ErrorCode.FORBIDDEN)

    docs: list[Document] = []
    if (frm, to) == (S.DRAFT, S.PROCESSING):
        docs = await _guard_start(session, package)
    elif (frm, to) == (S.PROCESSING, S.EXPERT_REVIEW):
        await _guard_processed(session, package)
    elif (frm, to) == (S.EXPERT_REVIEW, S.LEADER_REVIEW):
        await _guard_submit(session, package)
    elif (frm, to) == (S.LEADER_REVIEW, S.EXPERT_REVIEW):
        text = (reason or "").strip()
        if len(text) < RETURN_REASON_MIN_LENGTH:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                details={"reason": [f"Lý do trả lại phải có ít nhất {RETURN_REASON_MIN_LENGTH} ký tự"]},
            )
        package.return_reason = text

    package.status = to
    if to is S.COMPLETED:
        package.completed_at = utcnow()
    await session.flush()
    if (frm, to) == (S.DRAFT, S.PROCESSING):
        await _apply_start(session, package, docs)

    after: dict[str, str] = {"status": to.value}
    if package.return_reason and (frm, to) == (S.LEADER_REVIEW, S.EXPERT_REVIEW):
        after["return_reason"] = package.return_reason
    await audit.record(
        session,
        actor_id=actor.id if actor else None,
        action="PACKAGE_STATUS_CHANGED",
        entity="packages",
        entity_id=package.id,
        before={"status": frm.value},
        after=after,
        ip=ip,
    )
    return package
