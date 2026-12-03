"""Handler các bước ingest: CONVERT → READ_BATCH → (OCR_PAGE) → EMBED_BATCH (docs/04 UF-03, BR-08).

Mỗi handler idempotent: chạy lại cho cùng bước cho kết quả y hệt (ghi đè trang/chunk của đúng cụm).
EVALUATE (TASK-013) tạo khi EMBED_BATCH cuối của nhà thầu + HSMT xong (BR-08).
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.llm_client import CallContext, LlmClient, LlmError
from app.models import Chunk, Document, Page, PipelineStep
from app.models.enums import ChunkScope, DocumentStatus, StepType, TextSource
from app.services import evaluation, ingest
from app.services import exports as exports_svc
from app.services import pipeline as pipeline_svc
from app.services.documents import resolve
from app.services.llm_usage import DbUsageRecorder
from app.services.pii_store import DbTokenStore
from app.services.pipeline import OPEN, ChildResolver, NewStep, StepError
from app.workers.runner import Handler, StepContext

OCR_PROMPT = (
    "Chép lại chính xác toàn bộ chữ trong ảnh trang tài liệu (tiếng Việt), giữ thứ tự đọc, "
    "bảng thì mỗi hàng một dòng, các ô cách nhau bằng ' | '. Chỉ trả văn bản, không giải thích."
)


def make_llm(ctx: StepContext) -> LlmClient:
    """Tạo client cho một bước (đã gắn ẩn danh PII theo gói + ghi llm_usage). Test ghi đè hàm này."""
    sm = ctx.db.sessionmaker
    return LlmClient(
        ctx.settings,
        store_factory=lambda package_id: DbTokenStore(sm, package_id),  # type: ignore[arg-type]
        usage_recorder=DbUsageRecorder(sm),
    )


async def _document(session: AsyncSession, ctx: StepContext) -> Document:
    doc = await session.get(Document, ctx.document_id) if ctx.document_id else None
    if doc is None:
        raise StepError("Không tìm thấy tài liệu của bước")
    return doc


def _pdf_path(ctx: StepContext, doc: Document) -> Path:
    rel = doc.pdf_path
    if not rel:
        raise StepError("Tài liệu chưa có bản PDF (CONVERT chưa xong)")
    return resolve(ctx.settings.UPLOAD_DIR, rel)


# ---- CONVERT ---------------------------------------------------------------------------------------


async def convert(ctx: StepContext) -> list[NewStep] | ChildResolver:
    async with ctx.db.sessionmaker() as s:
        doc = await _document(s, ctx)
        doc.status = DocumentStatus.PROCESSING
        original, package_id = doc.original_path, doc.package_id
        await s.commit()
    pdf_rel, pages = await ingest.convert(ctx.settings, original, package_id)  # None → thư mục kb/
    async with ctx.db.sessionmaker() as s:
        doc = await _document(s, ctx)
        doc.pdf_path, doc.page_count = pdf_rel, pages
        await s.commit()
    return [
        NewStep(
            StepType.READ_BATCH,
            ingest.batch_key(doc.id, a, b),
            document_id=doc.id,
            bidder_id=doc.bidder_id,
        )
        for a, b in ingest.plan_batches(pages, ctx.settings.PDF_BATCH_PAGES)
    ]


# ---- READ_BATCH ------------------------------------------------------------------------------------


async def read_batch(ctx: StepContext) -> list[NewStep] | ChildResolver:
    start, end = ingest.parse_batch_key(ctx.step_key)
    async with ctx.db.sessionmaker() as s:
        doc = await _document(s, ctx)
        pdf = _pdf_path(ctx, doc)
        doc_id, bidder_id = doc.id, doc.bidder_id
    pages = await asyncio.to_thread(ingest.read_pages, pdf, start, end)
    async with ctx.db.sessionmaker() as s:  # một commit cho cả cụm (TC-09)
        for p in pages:
            stmt = pg_insert(Page).values(
                document_id=doc_id,
                page_number=p.number,
                text=p.text,
                text_source=TextSource.PDF_TEXT,
                is_scanned=p.is_scanned,
                tables=p.tables,
            )
            await s.execute(
                stmt.on_conflict_do_update(
                    index_elements=["document_id", "page_number"],
                    set_={
                        "text": stmt.excluded.text,
                        "text_source": stmt.excluded.text_source,
                        "is_scanned": stmt.excluded.is_scanned,
                        "tables": stmt.excluded.tables,
                    },
                )
            )
        await s.commit()
    scanned = [p.number for p in pages if p.is_scanned]
    if not scanned:
        return [_embed_step(doc_id, bidder_id, start, end)]
    return [
        NewStep(StepType.OCR_PAGE, ingest.page_key(doc_id, n), document_id=doc_id, bidder_id=bidder_id)
        for n in scanned
    ]


def _embed_step(doc_id: uuid.UUID, bidder_id: uuid.UUID | None, start: int, end: int) -> NewStep:
    return NewStep(
        StepType.EMBED_BATCH, ingest.batch_key(doc_id, start, end), document_id=doc_id, bidder_id=bidder_id
    )


# ---- OCR_PAGE --------------------------------------------------------------------------------------


async def ocr_page(ctx: StepContext) -> list[NewStep] | ChildResolver:
    number = int(ctx.step_key.rsplit(":p", 1)[1])
    async with ctx.db.sessionmaker() as s:
        doc = await _document(s, ctx)
        pdf = _pdf_path(ctx, doc)
        doc_id, bidder_id, page_count = doc.id, doc.bidder_id, doc.page_count or number
    png = await asyncio.to_thread(ingest.render_page_png, pdf, number, ctx.settings.OCR_DPI)
    llm = make_llm(ctx)
    try:
        text = await llm.vision(
            png, OCR_PROMPT, ctx=CallContext(package_id=ctx.package_id, step_id=ctx.step_id)
        )
    finally:
        await llm.aclose()
    del png
    if not text.strip():
        raise StepError("Vision trả về văn bản rỗng cho trang scan")
    async with ctx.db.sessionmaker() as s:
        page = await s.scalar(select(Page).where(Page.document_id == doc_id, Page.page_number == number))
        if page is None:
            raise StepError("Chưa có bản ghi trang để ghi kết quả OCR")
        page.text, page.text_source, page.is_scanned = text.replace("\x00", ""), TextSource.OCR, True
        await s.commit()

    size = ctx.settings.PDF_BATCH_PAGES
    start = ingest.batch_start_of(number, size)
    end = min(start + size - 1, page_count)

    async def followup(session: AsyncSession) -> list[NewStep]:
        """Chạy sau khi khoá gói: OCR cuối cùng của cụm mới tạo EMBED_BATCH của cụm."""
        keys = [ingest.page_key(doc_id, n) for n in range(start, end + 1)]
        open_ocr = await session.scalar(
            select(func.count(PipelineStep.id)).where(
                PipelineStep.step_type == StepType.OCR_PAGE,
                PipelineStep.step_key.in_(keys),
                PipelineStep.status.in_(OPEN),
            )
        )
        return [] if open_ocr else [_embed_step(doc_id, bidder_id, start, end)]

    return followup


# ---- EMBED_BATCH -----------------------------------------------------------------------------------


async def embed_batch(ctx: StepContext) -> list[NewStep] | ChildResolver:
    start, end = ingest.parse_batch_key(ctx.step_key)
    async with ctx.db.sessionmaker() as s:
        is_kb = ctx.package_id is None
        rows = (
            await s.execute(
                select(Page.page_number, Page.text)
                .where(Page.document_id == ctx.document_id, Page.page_number.between(start, end))
                .order_by(Page.page_number)
            )
        ).all()
    # KB: chunk theo Điều/Khoản kèm meta (BR-12); hồ sơ thầu: theo câu
    pieces: list[tuple[int, str, dict[str, str]]] = []
    article = heading = ""
    for n, text in rows:
        if is_kb:
            kb_chunks, article, heading = ingest.chunk_kb(text, article, heading)
            pieces += [(n, c, meta) for c, meta in kb_chunks]
        else:
            pieces += [(n, c, {}) for c in ingest.chunk_text(text)]
    scope = ChunkScope.KB if is_kb else ChunkScope.PACKAGE
    vectors: list[list[float]] = []
    if pieces:
        llm = make_llm(ctx)
        try:
            vectors = await llm.embed(
                [c for _, c, _ in pieces], ctx=CallContext(package_id=ctx.package_id, step_id=ctx.step_id)
            )
        finally:
            await llm.aclose()
    async with (
        ctx.db.sessionmaker() as s
    ):  # xoá-rồi-ghi trong một transaction → chạy lại không nhân đôi (TC-16)
        await s.execute(
            delete(Chunk).where(
                Chunk.document_id == ctx.document_id,
                Chunk.scope == scope,
                Chunk.page_start.between(start, end),
            )
        )
        s.add_all(
            Chunk(
                document_id=ctx.document_id,
                scope=scope,
                page_start=n,
                page_end=n,
                text=c,
                embedding=v,
                meta=meta,
            )
            for (n, c, meta), v in zip(pieces, vectors, strict=True)
        )
        await s.commit()
    return [] if is_kb else _plan_evaluations(ctx)


# ---- EVALUATE --------------------------------------------------------------------------------------


def _plan_evaluations(ctx: StepContext) -> ChildResolver:
    package_id, own_bidder = ctx.package_id, ctx.bidder_id
    if package_id is None:  # bước KB không lập EVALUATE
        raise StepError("Bước nhúng thiếu gói")

    async def plan(session: AsyncSession) -> list[NewStep]:
        """Sau khi khoá gói: nhà thầu đã xong mọi bước đọc (kèm HSMT) thì tạo EVALUATE từng tiêu chí."""
        bidders = [own_bidder] if own_bidder else await evaluation.bidders_with_docs(session, package_id)
        criteria = await evaluation.leaf_criteria(session, package_id) if bidders else []
        steps: list[NewStep] = []
        for b in bidders:
            if not await pipeline_svc.embeds_settled(session, package_id, b):
                continue
            steps += [
                NewStep(StepType.EVALUATE, f"{b}:{c.id}", bidder_id=b, criterion_id=c.id) for c in criteria
            ]
        return steps

    return plan


async def evaluate(ctx: StepContext) -> list[NewStep] | ChildResolver:
    if ctx.package_id is None or ctx.bidder_id is None or ctx.criterion_id is None:
        raise StepError("Bước EVALUATE thiếu gói, nhà thầu hoặc tiêu chí")
    llm = make_llm(ctx)
    try:
        await evaluation.evaluate_criterion(
            sessionmaker=ctx.db.sessionmaker,
            llm=llm,
            settings=ctx.settings,
            package_id=ctx.package_id,
            bidder_id=ctx.bidder_id,
            criterion_id=ctx.criterion_id,
            step_id=ctx.step_id,
        )
    except LlmError as e:
        raise StepError(str(e), transient=e.transient) from e
    finally:
        await llm.aclose()
    return []


async def export(ctx: StepContext) -> list[NewStep] | ChildResolver:
    await exports_svc.run_export(ctx)
    return []


def register(handlers: dict[StepType, Handler]) -> None:
    handlers[StepType.CONVERT] = convert
    handlers[StepType.READ_BATCH] = read_batch
    handlers[StepType.OCR_PAGE] = ocr_page
    handlers[StepType.EMBED_BATCH] = embed_batch
    handlers[StepType.EVALUATE] = evaluate
    handlers[StepType.EXPORT] = export
