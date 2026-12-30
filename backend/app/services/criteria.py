"""Bộ tiêu chí: nhân bản, kiểm cây và `params`, đồng bộ cây (docs/06, BR-15, BR-21, DEC-050)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.models import CriteriaSet, Criterion
from app.models.enums import CriterionKind
from app.schemas.criteria import CriterionIn, CriterionOut, CriterionParams, FieldType
from app.services import calc_tool
from app.services.numbers import find_numbers

# Hằng chuẩn được dùng trong công thức dù requirement không nhắc (BR-06)
STANDARD_CONSTANTS = frozenset(Decimal(c) for c in (0, 1, 12, 100, 365))
_DUMMY: dict[FieldType, calc_tool.Value] = {
    FieldType.MONEY: Decimal(1),
    FieldType.NUMBER: Decimal(1),
    FieldType.PERCENT: Decimal(1),
    FieldType.DATE: date(2000, 1, 1),
    FieldType.BOOL: True,
}


async def clone_template(
    session: AsyncSession,
    template_id: uuid.UUID,
    package_id: uuid.UUID | None,
    name: str | None = None,
) -> CriteriaSet | None:
    """Nhân bản sâu bộ mẫu (giữ cây cha–con, `params`, cờ) — BR-15.

    `package_id` có → bộ riêng của gói; None → bộ mẫu mới. Nguồn không phải bộ mẫu → None.
    """
    template = await session.get(CriteriaSet, template_id)
    if template is None or not template.is_template:
        return None
    new_set = CriteriaSet(
        name=name or template.name,
        is_template=package_id is None,
        source_set_id=template.id,
        package_id=package_id,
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


# ---- Kiểm tra & đồng bộ cây (PUT /criteria-sets/{id}) ---------------------------------------------


def _check_formula(params: CriterionParams, formula: str, requirement: str) -> str | None:
    """Công thức hợp lệ: đúng cú pháp, chỉ dùng key đã khai báo, trả đúng/sai, hằng có trong yêu cầu."""
    inputs = {f.key: _DUMMY[f.type] for f in params.fields if f.type in _DUMMY}
    try:
        result = calc_tool.evaluate(formula, inputs)
        constants = calc_tool.extract_constants(formula)
    except calc_tool.CalcError as e:
        if e.code == "CALC_ERROR":  # lỗi giá trị giả (vd chia 0) không chứng minh công thức sai
            return None
        return f"Công thức không hợp lệ: {e}"
    if not isinstance(result, bool):
        return "Bước cuối của công thức phải là phép so sánh trả đúng/sai"
    allowed = STANDARD_CONSTANTS | set(find_numbers(requirement))
    bad = sorted({c for c in constants if c not in allowed})
    if bad:
        shown = ", ".join(format(c.normalize(), "f") for c in bad)
        return f"Hằng số {shown} không có trong yêu cầu của tiêu chí"
    return None


def validate_items(items: list[CriterionIn]) -> dict[str, list[str]]:
    """Trả `{ "items.N.trường": [thông báo] }`; rỗng = hợp lệ."""
    errors: dict[str, list[str]] = {}

    def err(i: int, field: str, msg: str) -> None:
        errors.setdefault(f"items.{i}.{field}", []).append(msg)

    by_key: dict[tuple[str, str], int] = {}
    for i, it in enumerate(items):
        key = (it.form.value, it.code)
        if key in by_key:
            err(i, "code", f"Mã {it.code} bị trùng trong {it.form.value}")
        by_key.setdefault(key, i)
    ids = [it.id for it in items if it.id is not None]
    if len(set(ids)) != len(ids):
        errors.setdefault("items", []).append("Có id tiêu chí bị lặp")

    for i, it in enumerate(items):
        if it.parent_code is not None:
            j = by_key.get((it.form.value, it.parent_code.strip()))
            if j is None:
                err(i, "parent_code", "Không tìm thấy tiêu chí cha trong cùng mẫu")
            elif items[j].kind is not CriterionKind.GROUP:
                err(i, "parent_code", "Tiêu chí cha phải thuộc loại GROUP")
            elif j == i:
                err(i, "parent_code", "Tiêu chí không thể là cha của chính nó")
        if it.kind is CriterionKind.GROUP:
            if it.params is not None or it.requires_visual:
                err(i, "kind", "Nhóm (GROUP) không có params hoặc cờ kiểm bằng mắt")
            continue
        if it.params is not None and it.params.formula is not None:
            msg = _check_formula(it.params, it.params.formula, it.requirement)
            if msg:
                err(i, "params.formula", msg)
    # Chu trình cha–con (A→B→A)
    parent = {
        (it.form.value, it.code): (it.form.value, (it.parent_code or "").strip())
        for it in items
        if it.parent_code
    }
    for start in parent:
        seen, cur = {start}, parent.get(start)
        while cur is not None and cur in parent:
            if cur in seen:
                errors.setdefault("items", []).append(f"Cây tiêu chí có vòng lặp tại {start[1]}")
                break
            seen.add(cur)
            cur = parent.get(cur)
    return errors


def to_out(rows: list[Criterion]) -> list[CriterionOut]:
    code_of = {c.id: c.code for c in rows}
    out = []
    for c in sorted(rows, key=lambda r: (r.form.value, r.sort_order)):
        out.append(
            CriterionOut(
                id=c.id,
                form=c.form,
                code=c.code,
                parent_code=code_of.get(c.parent_id) if c.parent_id else None,
                title=c.title,
                requirement=c.requirement,
                kind=c.kind,
                params=CriterionParams.model_validate(c.params) if c.params is not None else None,
                requires_visual=c.requires_visual,
                mandatory=c.mandatory,
            )
        )
    return out


async def load_items(session: AsyncSession, set_id: uuid.UUID) -> list[Criterion]:
    return list((await session.scalars(select(Criterion).where(Criterion.set_id == set_id))).all())


async def replace_items(session: AsyncSession, set_id: uuid.UUID, items: list[CriterionIn]) -> None:
    """Đồng bộ cây: dòng có `id` được cập nhật tại chỗ (giữ id), dòng mới được tạo, dòng vắng mặt bị xoá."""
    errors = validate_items(items)
    if errors:
        raise AppError(ErrorCode.VALIDATION_ERROR, details=errors)
    existing = {c.id: c for c in await load_items(session, set_id)}
    foreign = [it.id for it in items if it.id is not None and it.id not in existing]
    if foreign:
        raise AppError(ErrorCode.VALIDATION_ERROR, details={"items": ["Có id không thuộc bộ tiêu chí này"]})
    keep = {it.id for it in items if it.id is not None}
    # Xoá trước + tháo cha–con để không vướng unique (set, form, code) khi đổi mã giữa các dòng
    for cid, c in existing.items():
        if cid not in keep:
            await session.delete(c)
        else:
            c.parent_id = None
    await session.flush()
    for cid in keep:
        existing[cid].code = f"~{existing[cid].id.hex[:18]}"  # mã tạm duy nhất
    await session.flush()

    rows: list[Criterion] = []
    for order, it in enumerate(items, start=1):
        params = it.params.model_dump(mode="json") if it.params is not None else None
        if it.id is not None:
            row = existing[it.id]
        else:
            row = Criterion(set_id=set_id)
            session.add(row)
        row.form, row.code = it.form, it.code
        row.title, row.requirement, row.kind = it.title, it.requirement, it.kind
        row.params, row.requires_visual, row.mandatory = params, it.requires_visual, it.mandatory
        row.sort_order = order
        rows.append(row)
    await session.flush()
    by_key = {(r.form.value, r.code): r for r in rows}
    for it, row in zip(items, rows, strict=True):
        row.parent_id = by_key[(it.form.value, it.parent_code.strip())].id if it.parent_code else None
    await session.flush()
