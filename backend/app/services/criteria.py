"""Bộ tiêu chí: nhân bản bộ mẫu cho gói (docs/06, DEC-030). TASK-012 mở rộng (API, khoá, params)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CriteriaSet, Criterion


async def clone_template(
    session: AsyncSession, template_id: uuid.UUID, package_id: uuid.UUID
) -> CriteriaSet | None:
    """Nhân bản sâu bộ mẫu (giữ cây cha–con) thành bộ riêng của gói. Không phải bộ mẫu → None."""
    template = await session.get(CriteriaSet, template_id)
    if template is None or not template.is_template:
        return None
    new_set = CriteriaSet(
        name=template.name, is_template=False, source_set_id=template.id, package_id=package_id
    )
    session.add(new_set)
    await session.flush()

    rows = (
        await session.scalars(
            select(Criterion).where(Criterion.set_id == template.id).order_by(Criterion.sort_order)
        )
    ).all()
    copies: dict[uuid.UUID, Criterion] = {}
    for c in rows:
        copy = Criterion(
            set_id=new_set.id,
            form=c.form,
            code=c.code,
            title=c.title,
            requirement=c.requirement,
            kind=c.kind,
            params=c.params,
            requires_visual=c.requires_visual,
            mandatory=c.mandatory,
            sort_order=c.sort_order,
        )
        copies[c.id] = copy
        session.add(copy)
    await session.flush()
    for c in rows:  # nối cha–con sau khi mọi dòng đã có id
        if c.parent_id is not None and c.parent_id in copies:
            copies[c.id].parent_id = copies[c.parent_id].id
    await session.flush()
    return new_set
