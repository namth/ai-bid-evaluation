"""/packages/{id}/summary (BR-17) và /packages/{id}/llm-usage (DEC-059)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter
from sqlalchemy import Integer, case, func, select

from app.core.deps import AdminUser, ScopedPackage, SessionDep
from app.core.errors import AppError, ErrorCode
from app.models import LlmUsage, Package, PipelineStep
from app.schemas.summary import BidderSummaryOut, LlmUsageOut, LlmUsageRow, SummaryOut
from app.services.excel.load import load_report
from app.services.summary import summarize

router = APIRouter(tags=["summary"])


@router.get("/packages/{package_id}/summary", response_model=SummaryOut)
async def get_summary(package: ScopedPackage, session: SessionDep) -> SummaryOut:
    report = await load_report(session, package.id, datetime.now(UTC))
    s = summarize(report)
    return SummaryOut(
        forms=list(s.forms),
        is_draft=report.is_draft,
        items=[BidderSummaryOut.model_validate(b, from_attributes=True) for b in s.bidders],
        min_price_vnd=s.min_price_vnd,
        avg_price_vnd=s.avg_price_vnd,
    )


@router.get("/packages/{package_id}/llm-usage", response_model=LlmUsageOut)
async def get_llm_usage(package_id: uuid.UUID, _: AdminUser, session: SessionDep) -> LlmUsageOut:
    if await session.get(Package, package_id) is None:
        raise AppError(ErrorCode.PACKAGE_NOT_FOUND)
    rows = await session.execute(
        select(
            LlmUsage.role,
            LlmUsage.model,
            PipelineStep.step_type,
            func.count(),
            func.sum(case((LlmUsage.ok.is_(False), 1), else_=0)),
            func.sum(LlmUsage.prompt_tokens),
            func.sum(LlmUsage.completion_tokens),
            func.sum(LlmUsage.cost_usd),
            func.cast(func.round(func.avg(LlmUsage.latency_ms)), Integer),
        )
        .outerjoin(PipelineStep, PipelineStep.id == LlmUsage.step_id)
        .where(LlmUsage.package_id == package_id)
        .group_by(LlmUsage.role, LlmUsage.model, PipelineStep.step_type)
        .order_by(LlmUsage.role, LlmUsage.model, PipelineStep.step_type)
    )
    items = [
        LlmUsageRow(
            role=role.value,
            model=model,
            step_type=step_type.value if step_type is not None else None,
            calls=int(calls),
            failed_calls=int(failed or 0),
            prompt_tokens=int(pt or 0),
            completion_tokens=int(ct or 0),
            cost_usd=cost,
            avg_latency_ms=int(lat or 0),
        )
        for role, model, step_type, calls, failed, pt, ct, cost, lat in rows
    ]
    costs = [i.cost_usd for i in items if i.cost_usd is not None]
    return LlmUsageOut(
        items=items,
        total_calls=sum(i.calls for i in items),
        total_prompt_tokens=sum(i.prompt_tokens for i in items),
        total_completion_tokens=sum(i.completion_tokens for i in items),
        total_cost_usd=sum(costs, Decimal(0)) if costs else None,
    )
