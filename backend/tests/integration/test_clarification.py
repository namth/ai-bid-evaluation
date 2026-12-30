"""TASK-031: làm rõ E-HSDT (BR-19) — tải lên ở EXPERT_REVIEW, đánh giá lại, retry dây chuyền (TC-42, TC-43)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.models import AuditLog, Bidder, CriteriaSet, Criterion, Document, Package, PipelineStep
from app.models.enums import (
    CriteriaForm,
    CriterionKind,
    DocumentKind,
    DocumentStatus,
    PackageStatus,
    StepQueue,
    StepStatus,
    StepType,
)
from app.workers import queue
from tests.integration.conftest import UserFactory, api_settings, login_as
from tests.integration.helpers import (
    PACKAGES,
    add_document,
    add_step,
    clear_open_steps,
    create_package,
    set_package_status,
)

PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n" + b"x" * 3000


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    pid: uuid.UUID
    bidder: uuid.UUID
    crit: list[uuid.UUID]

    async def upload(self, kind: str = "EHSDT_CLARIFICATION") -> httpx.Response:
        return await self.client.post(
            f"{PACKAGES}/{self.pid}/documents",
            data={"kind": kind, "bidder_id": str(self.bidder)},
            files={"file": ("lam-ro.pdf", PDF)},
        )

    async def reevaluate(self, ids: list[uuid.UUID]) -> httpx.Response:
        return await self.client.post(
            f"{PACKAGES}/{self.pid}/bidders/{self.bidder}/reevaluate",
            json={"criterion_ids": [str(i) for i in ids]},
        )

    async def steps(self, step_type: StepType) -> list[PipelineStep]:
        async with self.app.state.db.sessionmaker() as s:
            rows = await s.scalars(
                select(PipelineStep).where(
                    PipelineStep.package_id == self.pid, PipelineStep.step_type == step_type
                )
            )
            return list(rows.all())


@pytest.fixture
async def world(client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI, tmp_path: Path) -> World:
    api_app.state.settings = api_settings(UPLOAD_DIR=str(tmp_path / "uploads"))
    await clear_open_steps(api_app)
    await login_as(client, await make_user())
    pid = uuid.UUID(str((await create_package(client))["id"]))
    await set_package_status(api_app, pid, PackageStatus.EXPERT_REVIEW)
    async with api_app.state.db.sessionmaker() as s:
        bidder = Bidder(package_id=pid, name="Nhà thầu A")
        cset = CriteriaSet(name="Bộ gói", is_template=False, package_id=pid)
        s.add_all([bidder, cset])
        await s.flush()
        crit = [
            Criterion(
                set_id=cset.id,
                form=CriteriaForm.MAU_01,
                code=str(i),
                title=f"TC {i}",
                requirement="yc",
                kind=CriterionKind.QUALITATIVE,
                sort_order=i,
            )
            for i in (1, 2)
        ]
        s.add_all(crit)
        await s.flush()
        pkg = await s.get(Package, pid)
        assert pkg is not None
        pkg.criteria_set_id = cset.id
        await s.commit()
        return World(api_app, client, pid, bidder.id, [c.id for c in crit])


async def test_tai_lam_ro_o_expert_review_vao_ingest_va_audit(world: World) -> None:
    r = await world.upload()
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "EHSDT_CLARIFICATION"
    [convert] = await world.steps(StepType.CONVERT)
    assert convert.status is StepStatus.PENDING and str(convert.document_id) == r.json()["id"]
    async with world.app.state.db.sessionmaker() as s:
        doc = await s.get(Document, uuid.UUID(r.json()["id"]))
        assert doc is not None and doc.clarification_round == 1
        assert doc.status is DocumentStatus.PROCESSING
        pkg = await s.get(Package, world.pid)
        assert pkg is not None and pkg.status is PackageStatus.EXPERT_REVIEW
        actions = (await s.scalars(select(AuditLog.action).where(AuditLog.entity_id == doc.id))).all()
    assert "CLARIFICATION_UPLOADED" in actions

    # Chưa yêu cầu đánh giá lại → file thứ hai cùng vòng; sau reevaluate → vòng mới
    assert (await world.upload()).json()["id"] != r.json()["id"]
    assert (await world.reevaluate(world.crit[:1])).status_code == 200
    r3 = await world.upload()
    async with world.app.state.db.sessionmaker() as s:
        d3 = await s.get(Document, uuid.UUID(r3.json()["id"]))
        assert d3 is not None and d3.clarification_round == 2


@pytest.mark.parametrize("status", [PackageStatus.DRAFT, PackageStatus.COMPLETED])
async def test_tai_lam_ro_sai_trang_thai_409(world: World, status: PackageStatus) -> None:
    await set_package_status(world.app, world.pid, status)
    r = await world.upload()
    assert r.status_code == 409
    assert r.json()["error"]["details"]["guard"] == "PACKAGE_NOT_EXPERT_REVIEW"


async def test_ehsdt_thuong_van_chi_o_draft(world: World) -> None:
    r = await world.upload("EHSDT")
    assert r.status_code == 409
    assert r.json()["error"]["details"]["guard"] == "PACKAGE_NOT_DRAFT"


async def test_reevaluate_dat_evaluate_ve_pending_va_audit(world: World) -> None:
    done = [
        await add_step(
            world.app,
            world.pid,
            StepType.EVALUATE,
            f"{world.bidder}:{c}",
            status=StepStatus.DONE,
            bidder_id=world.bidder,
            criterion_id=c,
        )
        for c in world.crit
    ]
    r = await world.reevaluate(world.crit[:1])
    assert r.status_code == 200
    by_id = {s.id: s for s in await world.steps(StepType.EVALUATE)}
    assert by_id[done[0]].status is StepStatus.PENDING
    assert by_id[done[1]].status is StepStatus.DONE  # tiêu chí không chọn giữ nguyên
    async with world.app.state.db.sessionmaker() as s:
        n = await s.scalar(
            select(AuditLog.id).where(
                AuditLog.action == "REEVALUATE_REQUESTED", AuditLog.entity_id == world.bidder
            )
        )
    assert n is not None


async def test_reevaluate_tao_buoc_neu_chua_co_va_kiem_tra_dau_vao(world: World) -> None:
    assert (await world.reevaluate(world.crit)).status_code == 200
    assert len(await world.steps(StepType.EVALUATE)) == 2
    assert (await world.reevaluate([uuid.uuid4()])).status_code == 400
    await set_package_status(world.app, world.pid, PackageStatus.COMPLETED)
    r = await world.reevaluate(world.crit)
    assert r.status_code == 409 and r.json()["error"]["details"]["guard"] == "PACKAGE_NOT_EXPERT_REVIEW"


async def test_retry_ocr_loi_keo_theo_embed_va_evaluate_tc43(world: World) -> None:
    doc = await add_document(world.app, world.pid, DocumentKind.EHSDT, world.bidder)
    ocr = await add_step(
        world.app,
        world.pid,
        StepType.OCR_PAGE,
        f"{doc}:1",
        status=StepStatus.LOI,
        document_id=doc,
        bidder_id=world.bidder,
    )
    await add_step(
        world.app,
        world.pid,
        StepType.EMBED_BATCH,
        f"{doc}:b1",
        status=StepStatus.DONE,
        document_id=doc,
        bidder_id=world.bidder,
    )
    for c in world.crit:
        await add_step(
            world.app,
            world.pid,
            StepType.EVALUATE,
            f"{world.bidder}:{c}",
            status=StepStatus.DONE,
            bidder_id=world.bidder,
            criterion_id=c,
        )
    r = await world.client.post(f"{PACKAGES}/{world.pid}/steps/{ocr}/retry")
    assert r.status_code == 200, r.text
    for t in (StepType.OCR_PAGE, StepType.EMBED_BATCH, StepType.EVALUATE):
        assert all(s.status is StepStatus.PENDING for s in await world.steps(t)), t
    async with world.app.state.db.sessionmaker() as s:
        pkg = await s.get(Package, world.pid)
        d = await s.get(Document, doc)
        assert pkg is not None and pkg.status is PackageStatus.EXPERT_REVIEW
        assert d is not None and d.status is DocumentStatus.PROCESSING


async def test_claim_cho_buoc_doc_xong_roi_moi_nhan_embed_va_evaluate(world: World) -> None:
    doc = await add_document(world.app, world.pid, DocumentKind.EHSDT, world.bidder)
    ocr = await add_step(
        world.app, world.pid, StepType.OCR_PAGE, f"{doc}:1", document_id=doc, bidder_id=world.bidder
    )
    await add_step(
        world.app, world.pid, StepType.EMBED_BATCH, f"{doc}:b1", document_id=doc, bidder_id=world.bidder
    )
    await add_step(
        world.app,
        world.pid,
        StepType.EVALUATE,
        f"{world.bidder}:{world.crit[0]}",
        bidder_id=world.bidder,
        criterion_id=world.crit[0],
    )
    sm = world.app.state.db.sessionmaker
    wanted = (StepType.EMBED_BATCH, StepType.EVALUATE)
    async with sm() as s:
        assert await queue.claim(s, StepQueue.LLM, "w1", wanted) is None  # còn OCR_PAGE mở
        await s.rollback()
    async with sm() as s:
        await s.execute(
            PipelineStep.__table__.update().where(PipelineStep.id == ocr).values(status=StepStatus.DONE)
        )
        await s.commit()
    async with sm() as s:
        first = await queue.claim(s, StepQueue.LLM, "w1", wanted)
        assert first is not None and first.step_type is StepType.EMBED_BATCH  # EVALUATE chờ EMBED
        await s.commit()
