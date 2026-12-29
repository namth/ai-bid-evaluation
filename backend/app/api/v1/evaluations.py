"""/evaluations: xem kết quả AI theo nhà thầu và ghi KQ chuyên gia (docs/07, BR-02, BR-16, BR-18)."""

from __future__ import annotations

import uuid
from collections import defaultdict

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.core.deps import (
    CurrentUser,
    ScopedPackage,
    SessionDep,
    WritablePackage,
    client_ip,
    get_package_scoped,
)
from app.core.errors import AppError, ErrorCode
from app.core.security import utcnow
from app.models import Bidder, Citation, Criterion, Evaluation, Package, Page
from app.models import ToolCall as ToolCallRow
from app.models.enums import CriteriaForm, PackageStatus, UserRole
from app.schemas.review import (
    COMMENT_MIN_LENGTH,
    CitationOut,
    CriterionBrief,
    EvaluationList,
    EvaluationOut,
    ExpertIn,
    ReevaluateIn,
    ReevaluateOut,
    ToolCallOut,
)
from app.services import audit, pipeline

router = APIRouter(tags=["evaluations"])


async def _out(session: SessionDep, rows: list[tuple[Evaluation, Criterion]]) -> list[EvaluationOut]:
    ids = [e.id for e, _ in rows]
    cites: dict[uuid.UUID, list[CitationOut]] = defaultdict(list)
    calls: dict[uuid.UUID, list[ToolCallOut]] = defaultdict(list)
    if ids:
        cit_rows = (
            await session.execute(
                select(Citation, Page.text_source)
                .outerjoin(
                    Page,
                    (Page.document_id == Citation.document_id) & (Page.page_number == Citation.page_number),
                )
                .where(Citation.evaluation_id.in_(ids))
                .order_by(Citation.created_at, Citation.id)
            )
        ).all()
        for c, source in cit_rows:
            cites[c.evaluation_id].append(
                CitationOut(
                    document_id=c.document_id,
                    file_name=c.file_name,
                    page_number=c.page_number,
                    exact_quote=c.exact_quote,
                    quote_verified=c.quote_verified,
                    field_path=c.field_path,
                    text_source=source,
                )
            )
        for t in (
            await session.scalars(
                select(ToolCallRow).where(ToolCallRow.evaluation_id.in_(ids)).order_by(ToolCallRow.seq)
            )
        ).all():
            calls[t.evaluation_id].append(
                ToolCallOut(
                    seq=t.seq,
                    origin=t.origin,
                    expression=t.expression,
                    inputs=t.inputs,
                    result=t.result,
                    replay_result=t.replay_result,
                    replay_match=t.replay_match,
                )
            )
    return [
        EvaluationOut(
            id=e.id,
            criterion=CriterionBrief(
                id=c.id,
                form=c.form,
                code=c.code,
                title=c.title,
                requirement=c.requirement,
                kind=c.kind,
                requires_visual=c.requires_visual,
            ),
            ai_result=e.ai_result,
            ai_reason=e.ai_reason,
            uncertain_reasons=list(e.uncertain_reasons),
            extracted_fields=e.extracted_fields,
            calculation_steps=e.calculation_steps,
            legal_refs=e.legal_refs,
            replay_ok=e.replay_ok,
            ai_changed=e.ai_changed,
            citations=cites[e.id],
            tool_calls=calls[e.id],
            expert_result=e.expert_result,
            expert_comment=e.expert_comment,
            reviewed_by=e.reviewed_by,
            reviewed_at=e.reviewed_at,
        )
        for e, c in rows
    ]


@router.get("/packages/{package_id}/bidders/{bidder_id}/evaluations", response_model=EvaluationList)
async def list_evaluations(
    package: ScopedPackage,
    bidder_id: uuid.UUID,
    session: SessionDep,
    form: CriteriaForm | None = None,
) -> EvaluationList:
    bidder = await session.get(Bidder, bidder_id)
    if bidder is None or bidder.package_id != package.id:
        raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy nhà thầu")
    stmt = (
        select(Evaluation, Criterion)
        .join(Criterion, Criterion.id == Evaluation.criterion_id)
        .where(Evaluation.bidder_id == bidder_id)
        .order_by(Criterion.form, Criterion.sort_order, Criterion.code)
    )
    if form is not None:
        stmt = stmt.where(Criterion.form == form)
    rows = [(e, c) for e, c in (await session.execute(stmt)).all()]
    return EvaluationList(items=await _out(session, rows))


@router.put("/evaluations/{evaluation_id}/expert", response_model=EvaluationOut)
async def set_expert_result(
    evaluation_id: uuid.UUID, body: ExpertIn, user: CurrentUser, session: SessionDep, request: Request
) -> EvaluationOut:
    row = (
        await session.execute(
            select(Evaluation, Bidder.package_id)
            .join(Bidder, Bidder.id == Evaluation.bidder_id)
            .where(Evaluation.id == evaluation_id)
            .with_for_update(of=Evaluation)
        )
    ).first()
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy đánh giá")
    ev, package_id = row
    # Phạm vi gói (INV-8): CV ngoài phân công → 404 như gói không tồn tại
    try:
        package: Package = await get_package_scoped(package_id, user, session)
    except AppError as e:
        if e.code is ErrorCode.PACKAGE_NOT_FOUND:
            raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy đánh giá") from None
        raise
    if user.role is not UserRole.CHUYEN_VIEN:
        raise AppError(ErrorCode.FORBIDDEN)
    if package.status is not PackageStatus.EXPERT_REVIEW:
        raise AppError(
            ErrorCode.INVALID_STATE,
            "Chỉ ghi được kết quả chuyên gia khi gói ở bước Chuyên viên duyệt",
            {"guard": "NOT_EXPERT_REVIEW", "status": package.status.value},
        )
    comment = (body.expert_comment or "").strip() or None
    if body.expert_result.value != ev.ai_result.value and (
        comment is None or len(comment) < COMMENT_MIN_LENGTH
    ):
        raise AppError(
            ErrorCode.COMMENT_REQUIRED,
            details={"expert_comment": [f"Cần nhận xét ít nhất {COMMENT_MIN_LENGTH} ký tự"]},
        )
    before = {
        "expert_result": ev.expert_result.value if ev.expert_result else None,
        "expert_comment": ev.expert_comment,
    }
    ev.expert_result = body.expert_result
    ev.expert_comment = comment
    ev.reviewed_by = user.id
    ev.reviewed_at = utcnow()
    ev.ai_changed = False
    await audit.record(
        session,
        actor_id=user.id,
        action="EXPERT_RESULT_SET",
        entity="evaluations",
        entity_id=ev.id,
        before=before,
        after={"expert_result": body.expert_result.value, "expert_comment": comment},
        ip=client_ip(request),
    )
    await session.commit()
    crit = await session.get(Criterion, ev.criterion_id)
    if crit is None:
        raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy tiêu chí")
    return (await _out(session, [(ev, crit)]))[0]


@router.post("/packages/{package_id}/bidders/{bidder_id}/reevaluate", response_model=ReevaluateOut)
async def reevaluate(
    bidder_id: uuid.UUID,
    body: ReevaluateIn,
    request: Request,
    package: WritablePackage,
    user: CurrentUser,
    session: SessionDep,
) -> ReevaluateOut:
    """Đánh giá lại một số tiêu chí sau khi có tài liệu làm rõ (BR-19, TC-42)."""
    ids = await pipeline.request_reevaluate(
        session, package.id, bidder_id, body.criterion_ids, actor=user, ip=client_ip(request)
    )
    await session.commit()
    return ReevaluateOut(criterion_ids=ids)
