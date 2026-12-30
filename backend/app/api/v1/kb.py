"""Kho tri thức: tải lên văn bản pháp lý có phiên bản, liệt kê, xem chunk (docs/07, BR-12, DEC-041, DEC-074).

Cùng `doc_key` → bản mới `version + 1` ACTIVE, bản cũ SUPERSEDED trong cùng transaction; ingest chạy qua
hàng đợi như tài liệu gói nhưng bước không thuộc gói nào (`package_id` null).
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile, status
from sqlalchemy import func, select

from app.core.deps import (
    AdminUser,
    CurrentUser,
    RateLimitsDep,
    SessionDep,
    SettingsDep,
    client_ip,
    rate_limited,
)
from app.core.errors import AppError, ErrorCode
from app.models import Chunk, Document, KbDocument
from app.models.enums import ChunkScope, DocumentKind, DocumentStatus, KbStatus, KbType, StepType
from app.schemas.kb import KbChunkOut, KbDocumentDetail, KbDocumentList, KbDocumentOut, KbVersionOut
from app.services import audit
from app.services import documents as store
from app.services.pipeline import NewStep, _add_children

router = APIRouter(prefix="/kb", tags=["kb"])

DOC_KEY_MAX = 100
TITLE_MAX = 500


def _out(kb: KbDocument, doc: Document) -> KbDocumentOut:
    return KbDocumentOut(
        id=kb.id,
        document_id=kb.document_id,
        doc_key=kb.doc_key,
        title=kb.title,
        kb_type=kb.kb_type,
        version=kb.version,
        effective_date=kb.effective_date,
        status=kb.status,
        original_name=doc.original_name,
        page_count=doc.page_count,
        processing_status=doc.status,
        created_at=kb.created_at,
    )


def _clean(value: str, field: str, limit: int) -> str:
    v = value.strip()
    if not v or len(v) > limit:
        raise AppError(ErrorCode.VALIDATION_ERROR, details={field: [f"Bắt buộc, tối đa {limit} ký tự"]})
    return v


@router.get("/documents", response_model=KbDocumentList)
async def list_kb_documents(
    _: CurrentUser, session: SessionDep, include_superseded: bool = False
) -> KbDocumentList:
    q = select(KbDocument, Document).join(Document, Document.id == KbDocument.document_id)
    if not include_superseded:
        q = q.where(KbDocument.status == KbStatus.ACTIVE)
    rows = (await session.execute(q.order_by(KbDocument.doc_key, KbDocument.version.desc()))).tuples()
    return KbDocumentList(items=[_out(kb, doc) for kb, doc in rows.all()])


@router.get("/documents/{kb_id}", response_model=KbDocumentDetail)
async def get_kb_document(kb_id: uuid.UUID, _: CurrentUser, session: SessionDep) -> KbDocumentDetail:
    row = (
        await session.execute(
            select(KbDocument, Document)
            .join(Document, Document.id == KbDocument.document_id)
            .where(KbDocument.id == kb_id)
        )
    ).first()
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND)
    kb, doc = row.tuple()
    chunks = await session.scalars(
        select(Chunk)
        .where(Chunk.document_id == doc.id, Chunk.scope == ChunkScope.KB)
        .order_by(Chunk.page_start, Chunk.id)
    )
    versions = await session.scalars(
        select(KbDocument).where(KbDocument.doc_key == kb.doc_key).order_by(KbDocument.version.desc())
    )
    return KbDocumentDetail(
        **_out(kb, doc).model_dump(),
        chunks=[KbChunkOut.model_validate(c) for c in chunks.all()],
        versions=[KbVersionOut.model_validate(v) for v in versions.all()],
    )


@router.post("/documents", response_model=KbDocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_kb_document(
    request: Request,
    user: AdminUser,
    session: SessionDep,
    settings: SettingsDep,
    limits: RateLimitsDep,
    file: Annotated[UploadFile, File()],
    doc_key: Annotated[str, Form()],
    title: Annotated[str, Form()],
    kb_type: Annotated[KbType, Form()],
    effective_date: Annotated[date | None, Form()] = None,
) -> KbDocumentOut:
    retry = limits.upload.hit(str(user.id))
    if retry is not None:
        raise rate_limited(retry)
    key = _clean(doc_key, "doc_key", DOC_KEY_MAX)
    name = _clean(title, "title", TITLE_MAX)

    stored = await store.store_upload(
        file,
        original_name=file.filename,
        package_id=None,
        upload_dir=settings.UPLOAD_DIR,
        max_bytes=settings.max_upload_bytes,
        min_free_gb=settings.DISK_MIN_FREE_GB,
    )
    try:
        # Khoá theo doc_key: hai lần tải song song cùng doc_key xếp hàng thay vì đụng unique index
        await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"kb:{key}"))))
        previous = await session.scalar(
            select(KbDocument)
            .where(KbDocument.doc_key == key, KbDocument.status == KbStatus.ACTIVE)
            .with_for_update()
        )
        last_version = await session.scalar(
            select(func.max(KbDocument.version)).where(KbDocument.doc_key == key)
        )
        if previous is not None:
            previous.status = KbStatus.SUPERSEDED
            await session.flush()  # trước khi chèn bản ACTIVE mới (unique index một ACTIVE/doc_key)

        doc = Document(
            kind=DocumentKind.KB,
            package_id=None,
            original_name=stored.original_name,
            original_path=stored.relative_path,
            sha256=stored.sha256,
            size_bytes=stored.size_bytes,
            status=DocumentStatus.PROCESSING,
        )
        session.add(doc)
        await session.flush()
        kb = KbDocument(
            doc_key=key,
            title=name,
            kb_type=kb_type,
            version=(last_version or 0) + 1,
            effective_date=effective_date,
            status=KbStatus.ACTIVE,
            document_id=doc.id,
        )
        session.add(kb)
        await session.flush()
        await _add_children(session, None, [NewStep(StepType.CONVERT, str(doc.id), document_id=doc.id)])
        await audit.record(
            session,
            actor_id=user.id,
            action="KB_DOCUMENT_UPLOADED",
            entity="kb_documents",
            entity_id=kb.id,
            before={"superseded_id": str(previous.id), "version": previous.version} if previous else None,
            after={
                "doc_key": key,
                "version": kb.version,
                "kb_type": kb_type.value,
                "document_id": str(doc.id),
                "size_bytes": stored.size_bytes,
                "sha256": stored.sha256,
            },
            ip=client_ip(request),
        )
        await session.commit()
    except BaseException:
        store.remove_file(settings.UPLOAD_DIR, stored.relative_path)
        raise
    await session.refresh(kb)
    await session.refresh(doc)
    return _out(kb, doc)
