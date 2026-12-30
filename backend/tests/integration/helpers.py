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


# ---- Hàng đợi / bước pipeline (TASK-010) ---------------------------------------------------------


async def clear_open_steps(app: FastAPI) -> None:
    """Xoá bước PENDING/RUNNING còn sót từ test khác để worker/claim trong test không nhặt nhầm."""
    from sqlalchemy import delete

    from app.models import PipelineStep
    from app.models.enums import StepStatus

    async with app.state.db.sessionmaker() as s:
        await s.execute(
            delete(PipelineStep).where(PipelineStep.status.in_([StepStatus.PENDING, StepStatus.RUNNING]))
        )
        await s.commit()


async def set_package_status(app: FastAPI, package_id: object, status: object) -> None:
    from sqlalchemy import update

    from app.models import Package

    async with app.state.db.sessionmaker() as s:
        await s.execute(update(Package).where(Package.id == package_id).values(status=status))
        await s.commit()


async def add_step(
    app: FastAPI,
    package_id: object,
    step_type: object,
    key: str | None = None,
    *,
    status: object = None,
    attempts: int = 0,
    **extra: object,
) -> uuid.UUID:
    from app.models import PipelineStep
    from app.models.enums import StepStatus
    from app.workers.queue import QUEUE_OF

    async with app.state.db.sessionmaker() as s:
        step = PipelineStep(
            package_id=package_id,
            step_type=step_type,
            queue=QUEUE_OF[step_type],  # type: ignore[index]
            step_key=key or uuid.uuid4().hex,
            status=status or StepStatus.PENDING,
            attempts=attempts,
            **extra,
        )
        s.add(step)
        await s.commit()
        return step.id


async def get_step(app: FastAPI, step_id: uuid.UUID) -> object:
    from app.models import PipelineStep

    async with app.state.db.sessionmaker() as s:
        return await s.get(PipelineStep, step_id)
