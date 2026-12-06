"""Đọc kết quả thật của một gói từ Postgres (chỉ SELECT) thành danh sách `Item`."""

from __future__ import annotations

import uuid
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import Bidder, Criterion, Package
from app.models.eval import Citation, Evaluation
from eval.model import FieldObs, Item


async def load_items(session: AsyncSession, package_id: uuid.UUID) -> tuple[list[Item], list[str], str]:
    """Trả (items, tên nhà thầu, model). Gói không tồn tại → ValueError."""
    if await session.get(Package, package_id) is None:
        raise ValueError("Không tìm thấy gói")
    bidders = (await session.scalars(select(Bidder).where(Bidder.package_id == package_id))).all()
    names = {b.id: b.name for b in bidders}
    rows = (
        await session.execute(
            select(Evaluation, Criterion)
            .join(Criterion, Criterion.id == Evaluation.criterion_id)
            .where(Evaluation.bidder_id.in_(list(names)))
        )
    ).all()
    eval_ids = [e.id for e, _c in rows]
    cites: dict[uuid.UUID, list[Citation]] = defaultdict(list)
    if eval_ids:
        for cit in (
            await session.scalars(select(Citation).where(Citation.evaluation_id.in_(eval_ids)))
        ).all():
            cites[cit.evaluation_id].append(cit)
    items: list[Item] = []
    models: set[str] = set()
    for ev, crit in rows:
        cs = cites[ev.id]
        verified_paths = {c.field_path for c in cs if c.quote_verified and c.field_path}
        fields: dict[str, FieldObs] = {}
        for key, raw in (ev.extracted_fields or {}).items():
            value = raw.get("value") if isinstance(raw, dict) else raw
            if value is None:
                continue
            fields[str(key)] = FieldObs(value=str(value), verified=str(key) in verified_paths)
        if ev.model_name:
            models.add(ev.model_name)
        items.append(
            Item(
                bidder=names[ev.bidder_id],
                form=crit.form.value,
                code=crit.code,
                ai_result=ev.ai_result.value if ev.ai_result is not None else "PENDING",
                citations_verified=tuple(c.quote_verified for c in cs),
                fields=fields,
            )
        )
    return items, sorted(names.values()), ", ".join(sorted(models)) or "(chưa rõ)"
