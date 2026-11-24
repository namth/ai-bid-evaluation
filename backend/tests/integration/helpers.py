"""Seed dữ liệu cho test API gói thầu: ghi thẳng DB bằng session của app (đã commit)."""

from __future__ import annotations

import uuid

import httpx
from fastapi import FastAPI

from app.models import CriteriaSet, Criterion, Document, Evaluation
from app.models.enums import CriteriaForm, CriterionKind, DocumentKind, ExpertResult

PACKAGES = "/api/v1/packages"


def package_body(**overrides: object) -> dict[str, object]:
    return {"code": f"GT-{uuid.uuid4().hex[:8]}", "name": "Gói thầu thử nghiệm", **overrides}


async def seed_template(app: FastAPI) -> uuid.UUID:
    """Bộ mẫu 3 dòng: nhóm 1 → tiêu chí 1.1 (định tính), 1.2 (định lượng)."""
    async with app.state.db.sessionmaker() as s:
        tmpl = CriteriaSet(name=f"Mẫu {uuid.uuid4().hex[:6]}", is_template=True)
        s.add(tmpl)
        await s.flush()
        group = Criterion(
            set_id=tmpl.id,
            form=CriteriaForm.MAU_01,
            code="1",
            title="Nhóm",
            kind=CriterionKind.GROUP,
            sort_order=1,
        )
        s.add(group)
        await s.flush()
        for i, (code, kind) in enumerate(
            [("1.1", CriterionKind.QUALITATIVE), ("1.2", CriterionKind.QUANTITATIVE)]
        ):
            s.add(
                Criterion(
                    set_id=tmpl.id,
                    form=CriteriaForm.MAU_01,
                    code=code,
                    parent_id=group.id,
                    title=f"Tiêu chí {code}",
                    requirement="Yêu cầu",
                    kind=kind,
                    params={"fields": []} if i else None,
                    sort_order=2 + i,
                )
            )
        await s.commit()
        return tmpl.id


async def add_document(
    app: FastAPI, package_id: uuid.UUID, kind: DocumentKind, bidder_id: uuid.UUID | None = None
) -> uuid.UUID:
    async with app.state.db.sessionmaker() as s:
        doc = Document(
            kind=kind,
            package_id=package_id,
            bidder_id=bidder_id,
            clarification_round=1 if kind is DocumentKind.EHSDT_CLARIFICATION else None,
            original_name="tai-lieu.pdf",
            original_path=f"/data/{uuid.uuid4().hex}.pdf",
            sha256="0" * 64,
            size_bytes=1,
        )
        s.add(doc)
        await s.commit()
        return doc.id


async def add_evaluation(
    app: FastAPI, bidder_id: uuid.UUID, criterion_id: uuid.UUID, expert: ExpertResult | None = None
) -> uuid.UUID:
    async with app.state.db.sessionmaker() as s:
        ev = Evaluation(bidder_id=bidder_id, criterion_id=criterion_id, expert_result=expert)
        s.add(ev)
        await s.commit()
        return ev.id


async def create_package(client: httpx.AsyncClient, **overrides: object) -> dict[str, object]:
    r = await client.post(PACKAGES, json=package_body(**overrides))
    assert r.status_code == 201, r.text
    body: dict[str, object] = r.json()
    return body


async def add_bidder(client: httpx.AsyncClient, package_id: object, **overrides: object) -> dict[str, object]:
    r = await client.post(
        f"{PACKAGES}/{package_id}/bidders", json={"name": f"Nhà thầu {uuid.uuid4().hex[:4]}", **overrides}
    )
    assert r.status_code == 201, r.text
    body: dict[str, object] = r.json()
    return body
