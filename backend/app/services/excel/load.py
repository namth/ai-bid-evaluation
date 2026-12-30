"""Nạp dữ liệu báo cáo từ DB thành `PackageReport` (chỉ đọc)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.models import Bidder, Citation, Criterion, Evaluation, Package
from app.models.enums import CriteriaForm, CriterionKind, PackageStatus
from app.services.excel.model import BidderReport, PackageReport, Row


def _depth(c: Criterion, by_id: dict[uuid.UUID, Criterion]) -> int:
    d, cur = 0, c
    while cur.parent_id is not None and cur.parent_id in by_id and d < 10:
        cur = by_id[cur.parent_id]
        d += 1
    return d


def _ordered(criteria: list[Criterion]) -> list[Criterion]:
    """Cây theo `sort_order`: cha ngay trước con (duyệt trước)."""
    kids: dict[uuid.UUID | None, list[Criterion]] = defaultdict(list)
    ids = {c.id for c in criteria}
    for c in sorted(criteria, key=lambda x: (x.sort_order, x.code)):
        kids[c.parent_id if c.parent_id in ids else None].append(c)
    out: list[Criterion] = []

    def walk(parent: uuid.UUID | None) -> None:
        for c in kids.get(parent, []):
            out.append(c)
            walk(c.id)

    walk(None)
    return out


async def load_report(session: AsyncSession, package_id: uuid.UUID, now: datetime) -> PackageReport:
    package = await session.get(Package, package_id)
    if package is None:
        raise AppError(ErrorCode.PACKAGE_NOT_FOUND)
    criteria = (
        []
        if package.criteria_set_id is None
        else list(
            await session.scalars(
                select(Criterion).where(
                    Criterion.set_id == package.criteria_set_id,
                    Criterion.form.in_(list(CriteriaForm)),
                )
            )
        )
    )
    ordered = _ordered([c for c in criteria if c.form is CriteriaForm.MAU_01])
    ordered02 = _ordered([c for c in criteria if c.form is CriteriaForm.MAU_02])
    ordered02b = _ordered([c for c in criteria if c.form is CriteriaForm.MAU_02B])
    by_id = {c.id: c for c in criteria}
    bidders = list(
        await session.scalars(
            select(Bidder).where(Bidder.package_id == package_id).order_by(Bidder.created_at, Bidder.id)
        )
    )

    evals = {
        (e.bidder_id, e.criterion_id): e
        for e in await session.scalars(
            select(Evaluation).where(
                Evaluation.bidder_id.in_([b.id for b in bidders]),
                Evaluation.criterion_id.in_([c.id for c in criteria]),
            )
        )
    }
    cites: dict[uuid.UUID, list[str]] = defaultdict(list)
    if evals:
        for ev_id, file_name, page in await session.execute(
            select(Citation.evaluation_id, Citation.file_name, Citation.page_number)
            .where(Citation.evaluation_id.in_([e.id for e in evals.values()]))
            .order_by(Citation.created_at, Citation.id)
        ):
            ref = f"{file_name} — tr. {page}"
            if ref not in cites[ev_id]:
                cites[ev_id].append(ref)

    def build_rows(b: Bidder, items: list[Criterion]) -> tuple[Row, ...]:
        rows: list[Row] = []
        for c in items:
            is_group = c.kind is CriterionKind.GROUP
            ev = evals.get((b.id, c.id))
            rows.append(
                Row(
                    code=c.code,
                    title=c.title,
                    requirement=c.requirement,
                    is_group=is_group,
                    depth=_depth(c, by_id),
                    mandatory=c.mandatory,
                    ai_result=None if is_group or ev is None else ev.ai_result,
                    ai_reason=(ev.ai_reason if ev else ""),
                    reason_codes=tuple(ev.uncertain_reasons) if ev else (),
                    citations=tuple(cites.get(ev.id, ())) if ev else (),
                    expert_result=ev.expert_result if ev else None,
                    expert_comment=ev.expert_comment if ev else None,
                    fields=tuple(
                        (k, str(v.get("value") or ""))
                        for k, v in (ev.extracted_fields or {}).items()
                        if isinstance(v, dict)
                    )
                    if ev and not is_group
                    else (),
                )
            )
        return tuple(rows)

    reports = [
        BidderReport(
            name=b.name,
            tax_code=b.tax_code,
            rows=build_rows(b, ordered),
            rows02=build_rows(b, ordered02),
            rows02b=build_rows(b, ordered02b),
        )
        for b in bidders
    ]
    return PackageReport(
        code=package.code,
        name=package.name,
        is_draft=package.status is not PackageStatus.COMPLETED,
        generated_at=now,
        bidders=tuple(reports),
    )
