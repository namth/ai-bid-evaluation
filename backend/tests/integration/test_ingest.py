"""TASK-011: ingest cuốn chiếu (TC-09, TC-15, TC-16), OCR, embedding, PII, lỗi tất định."""

from __future__ import annotations

import asyncio
import math
import resource
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx
import pymupdf
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, update

from app.core.llm_client import LlmClient
from app.models import Chunk, Document, Package, Page, PipelineStep
from app.models.enums import (
    DocumentKind,
    DocumentStatus,
    PackageStatus,
    StepStatus,
    StepType,
    TextSource,
)
from app.services import ingest
from app.services.llm_usage import DbUsageRecorder
from app.services.pii_store import DbTokenStore
from app.workers import handlers
from app.workers.runner import Handler, Worker
from tests.fakes.fake_llm import FakeLlm
from tests.integration.conftest import UserFactory, api_settings, login_as
from tests.integration.helpers import add_step, clear_open_steps, create_package, set_package_status

OCR_TEXT = "Nội dung trang scan do Vision đọc được"


def make_pdf(path: Path, pages: list[str | None]) -> None:
    """Mỗi phần tử là text của trang; None = trang chỉ có ảnh (scan)."""
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 60), False)
    pix.set_rect(pix.irect, (200, 200, 200))
    for text in pages:
        page = doc.new_page()
        if text is None:
            page.insert_image(pymupdf.Rect(50, 50, 300, 300), pixmap=pix)
        else:
            page.insert_text((72, 100), text, fontsize=11)
    doc.save(path)
    doc.close()


class Env:
    def __init__(self, app: FastAPI, upload: Path, pid: uuid.UUID, fake: FakeLlm) -> None:
        self.app, self.upload, self.pid, self.fake = app, upload, pid, fake
        self.settings = api_settings(UPLOAD_DIR=str(upload), PDF_BATCH_PAGES=8)

    async def add_doc(self, pages: list[str | None], name: str = "a.pdf") -> uuid.UUID:
        rel = f"{self.pid}/{uuid.uuid4().hex}.pdf"
        (self.upload / rel).parent.mkdir(parents=True, exist_ok=True)
        make_pdf(self.upload / rel, pages)
        return await self.add_doc_row(rel, name)

    async def add_doc_row(self, rel: str, name: str) -> uuid.UUID:
        async with self.app.state.db.sessionmaker() as s:
            doc = Document(
                kind=DocumentKind.HSMT,
                package_id=self.pid,
                original_name=name,
                original_path=rel,
                sha256="0" * 64,
                size_bytes=1,
                status=DocumentStatus.UPLOADED,
            )
            s.add(doc)
            await s.commit()
            doc_id = doc.id
        await add_step(self.app, self.pid, StepType.CONVERT, str(doc_id), document_id=doc_id)
        return doc_id

    def registry(self, only: set[StepType] | None = None) -> dict[StepType, Handler]:
        reg: dict[StepType, Handler] = {}
        handlers.register(reg)
        return {k: v for k, v in reg.items() if only is None or k in only}

    async def run(
        self, reg: dict[StepType, Handler] | None = None, seconds: float = 30, until: Any = None
    ) -> None:
        worker = Worker(self.app.state.db, self.settings, reg or self.registry(), poll_s=0.05)
        stop = asyncio.Event()
        task = asyncio.create_task(worker.run(stop))
        try:
            for _ in range(int(seconds / 0.1)):
                if until is not None:
                    if await until():
                        break
                elif await self.pkg_status() is not PackageStatus.PROCESSING:
                    break
                await asyncio.sleep(0.1)
        finally:
            stop.set()
            await asyncio.wait_for(task, 20)

    async def pkg_status(self) -> PackageStatus:
        async with self.app.state.db.sessionmaker() as s:
            status = await s.scalar(select(Package.status).where(Package.id == self.pid))
            assert status is not None
            return status

    async def count(self, model: Any, *where: Any) -> int:
        async with self.app.state.db.sessionmaker() as s:
            extra = (PipelineStep.package_id == self.pid,) if model is PipelineStep else ()
            return int(await s.scalar(select(func.count()).select_from(model).where(*where, *extra)) or 0)


@pytest.fixture
async def env(
    client: httpx.AsyncClient,
    make_user: UserFactory,
    api_app: FastAPI,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Env:
    await clear_open_steps(api_app)
    await login_as(client, await make_user())
    pid = uuid.UUID(str((await create_package(client))["id"]))
    await set_package_status(api_app, pid, PackageStatus.PROCESSING)
    fake = FakeLlm(dim=1024, default_reply=OCR_TEXT)
    sm = api_app.state.db.sessionmaker

    def _make_llm(ctx: Any) -> LlmClient:
        return LlmClient(
            ctx.settings,
            store_factory=lambda package_id: DbTokenStore(sm, package_id),  # type: ignore[arg-type]
            usage_recorder=DbUsageRecorder(sm),
            http_client=fake.client(),
        )

    monkeypatch.setattr(handlers, "make_llm", _make_llm)
    return Env(api_app, tmp_path / "uploads", pid, fake)


async def _doc(env: Env, doc_id: uuid.UUID) -> Document:
    async with env.app.state.db.sessionmaker() as s:
        doc = await s.get(Document, doc_id)
        assert doc is not None
        return doc


async def test_ingest_day_du_va_trang_scan_chi_goi_vision_mot_lan_tc15(env: Env) -> None:
    doc_id = await env.add_doc(["Dieu kien ve nang luc tai chinh", None, "Doanh thu binh quan 3 nam"])
    await env.run()
    assert await env.pkg_status() is PackageStatus.EXPERT_REVIEW
    doc = await _doc(env, doc_id)
    assert (doc.status, doc.page_count) == (DocumentStatus.READY, 3)

    async with env.app.state.db.sessionmaker() as s:
        pages = (
            await s.scalars(select(Page).where(Page.document_id == doc_id).order_by(Page.page_number))
        ).all()
    assert [(p.page_number, p.is_scanned, p.text_source) for p in pages] == [
        (1, False, TextSource.PDF_TEXT),
        (2, True, TextSource.OCR),
        (3, False, TextSource.PDF_TEXT),
    ]
    assert pages[1].text == OCR_TEXT and "nang luc tai chinh" in pages[0].text
    assert len(env.fake.bodies("/v1/chat/completions")) == 1  # đúng một lần Vision

    async with env.app.state.db.sessionmaker() as s:
        chunks = (
            await s.scalars(select(Chunk).where(Chunk.document_id == doc_id).order_by(Chunk.page_start))
        ).all()
    assert [c.page_start for c in chunks] == [1, 2, 3]
    assert all(c.embedding is not None and len(c.embedding) == 1024 for c in chunks)


async def test_chay_lai_khong_nhan_doi_trang_chunk_tc16(env: Env) -> None:
    doc_id = await env.add_doc(["Trang mot", "Trang hai"])
    await env.run()
    before = (
        await env.count(Page, Page.document_id == doc_id),
        await env.count(Chunk, Chunk.document_id == doc_id),
    )
    assert before == (2, 2)
    # Đặt lại READ_BATCH + EMBED_BATCH về PENDING (như retry thủ công) rồi chạy lại
    async with env.app.state.db.sessionmaker() as s:
        await s.execute(
            update(PipelineStep)
            .where(
                PipelineStep.document_id == doc_id,
                PipelineStep.step_type.in_([StepType.READ_BATCH, StepType.EMBED_BATCH]),
            )
            .values(status=StepStatus.PENDING, attempts=0)
        )
        await s.commit()
    await set_package_status(env.app, env.pid, PackageStatus.PROCESSING)
    await env.run()
    after = (
        await env.count(Page, Page.document_id == doc_id),
        await env.count(Chunk, Chunk.document_id == doc_id),
    )
    assert after == before


async def test_pii_khong_lot_len_embedding_va_vision(env: Env) -> None:
    await env.add_doc(["Nguoi dai dien CCCD: 001203004567, Tel: 0912345678"])
    await env.run()
    sent = env.fake.sent_text()
    assert "001203004567" not in sent and "0912345678" not in sent
    assert "[CCCD_1]" in sent


async def test_500_trang_rss_va_so_cum_tc09(env: Env) -> None:
    doc_id = await env.add_doc([f"Trang so {i}. " + "Noi dung ho so du thau. " * 40 for i in range(1, 501)])
    reg = env.registry({StepType.CONVERT, StepType.READ_BATCH})

    async def all_read() -> bool:
        done = await env.count(
            PipelineStep,
            PipelineStep.step_type == StepType.READ_BATCH,
            PipelineStep.status == StepStatus.DONE,
        )
        return done == math.ceil(500 / 8)

    await env.run(reg, seconds=120, until=all_read)
    assert await env.count(PipelineStep, PipelineStep.step_type == StepType.READ_BATCH) == 63
    assert await env.count(Page, Page.document_id == doc_id) == 500
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_mb = peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024
    assert peak_mb <= 600, f"RSS đỉnh {peak_mb:.0f} MB"


async def test_pdf_hong_loi_tat_dinh_va_tai_lieu_failed(env: Env) -> None:
    rel = f"{env.pid}/hong.pdf"
    (env.upload / rel).parent.mkdir(parents=True, exist_ok=True)
    (env.upload / rel).write_bytes(b"%PDF-1.7\nkhong phai pdf that")
    doc_id = await env.add_doc_row(rel, "hong.pdf")
    await env.run()
    async with env.app.state.db.sessionmaker() as s:
        step = await s.scalar(select(PipelineStep).where(PipelineStep.document_id == doc_id))
    assert step is not None and step.status is StepStatus.LOI and step.attempts == 1
    assert "hỏng" in (step.last_error or "")
    assert (await _doc(env, doc_id)).status is DocumentStatus.FAILED
    assert await env.pkg_status() is PackageStatus.EXPERT_REVIEW


async def test_vision_tra_rong_loi_ngay_va_khong_tao_embed_cho_cum(env: Env) -> None:
    env.fake.default_reply = "   "
    doc_id = await env.add_doc([None])
    await env.run()
    async with env.app.state.db.sessionmaker() as s:
        ocr = await s.scalar(
            select(PipelineStep).where(
                PipelineStep.package_id == env.pid, PipelineStep.step_type == StepType.OCR_PAGE
            )
        )
    assert ocr is not None and ocr.status is StepStatus.LOI and "rỗng" in (ocr.last_error or "")
    assert await env.count(PipelineStep, PipelineStep.step_type == StepType.EMBED_BATCH) == 0
    assert (await _doc(env, doc_id)).status is DocumentStatus.FAILED


async def test_embedding_sai_chieu_loi_tat_dinh(env: Env) -> None:
    env.fake.dim = 768
    doc_id = await env.add_doc(["Trang mot"])
    await env.run()
    async with env.app.state.db.sessionmaker() as s:
        step = await s.scalar(
            select(PipelineStep).where(
                PipelineStep.step_type == StepType.EMBED_BATCH, PipelineStep.document_id == doc_id
            )
        )
    assert step is not None and step.status is StepStatus.LOI and step.attempts == 1
    assert await env.count(Chunk, Chunk.document_id == doc_id) == 0


async def test_cum_nhieu_trang_scan_chi_tao_embed_mot_lan_sau_ocr_cuoi(env: Env) -> None:
    doc_id = await env.add_doc([None, "Trang chu", None, None])
    await env.run()
    assert await env.count(PipelineStep, PipelineStep.step_type == StepType.OCR_PAGE) == 3
    assert await env.count(PipelineStep, PipelineStep.step_type == StepType.EMBED_BATCH) == 1
    assert await env.count(Chunk, Chunk.document_id == doc_id) == 4
    assert len(env.fake.bodies("/v1/chat/completions")) == 3


async def test_docx_chuyen_pdf_qua_libreoffice(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    rel = f"{env.pid}/ho-so.docx"
    (env.upload / rel).parent.mkdir(parents=True, exist_ok=True)
    (env.upload / rel).write_bytes(b"PK\x03\x04gia")

    async def fake_soffice(src: Path, outdir: Path, timeout_s: int) -> Path:
        out = outdir / f"{src.stem}.pdf"
        make_pdf(out, ["Noi dung tu docx"])
        return out

    monkeypatch.setattr(ingest, "run_soffice", fake_soffice)
    doc_id = await env.add_doc_row(rel, "ho-so.docx")
    await env.run()
    doc = await _doc(env, doc_id)
    assert doc.status is DocumentStatus.READY and doc.pdf_path and doc.pdf_path != rel
    assert doc.pdf_path.endswith(".pdf") and (env.upload / doc.pdf_path).is_file()
    assert (env.upload / rel).is_file()  # giữ bản gốc


async def test_thieu_libreoffice_loi_tat_dinh_co_thong_bao(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.ingest.shutil.which", lambda _name: None)
    rel = f"{env.pid}/b.xlsx"
    (env.upload / rel).parent.mkdir(parents=True, exist_ok=True)
    (env.upload / rel).write_bytes(b"PK\x03\x04gia")
    doc_id = await env.add_doc_row(rel, "b.xlsx")
    await env.run()
    async with env.app.state.db.sessionmaker() as s:
        step = await s.scalar(select(PipelineStep).where(PipelineStep.document_id == doc_id))
    assert step is not None and step.status is StepStatus.LOI and "LibreOffice" in (step.last_error or "")
