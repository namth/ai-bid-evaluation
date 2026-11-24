"""Tài liệu: tải lên, liệt kê, xoá, xem PDF (Range) và văn bản từng trang (docs/07, TC-27, INV-8)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import select

from app.core.deps import (
    CurrentUser,
    RateLimitsDep,
    ScopedDocument,
    ScopedPackage,
    SessionDep,
    SettingsDep,
    WritablePackage,
    client_ip,
    rate_limited,
)
from app.core.errors import AppError, ErrorCode
from app.models import Bidder, Document, Package, Page
from app.models.enums import DocumentKind, DocumentStatus, PackageStatus, UserRole
from app.schemas.documents import DocumentList, DocumentOut, PageOut
from app.services import audit
from app.services import documents as store

router = APIRouter(tags=["documents"])

_UPLOAD_KINDS = {DocumentKind.HSMT, DocumentKind.EHSDT}


@router.post(
    "/packages/{package_id}/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED
)
async def upload_document(
    request: Request,
    package: WritablePackage,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    limits: RateLimitsDep,
    file: Annotated[UploadFile, File()],
    kind: Annotated[DocumentKind, Form()],
    bidder_id: Annotated[uuid.UUID | None, Form()] = None,
) -> Document:
    retry = limits.upload.hit(str(user.id))
    if retry is not None:
        raise rate_limited(retry)
    if kind not in _UPLOAD_KINDS:
        # EHSDT_CLARIFICATION: TASK-031; KB: /kb/documents
        raise AppError(ErrorCode.VALIDATION_ERROR, details={"kind": ["Loại tài liệu chưa được hỗ trợ ở đây"]})
    if package.status is not PackageStatus.DRAFT:
        raise AppError(ErrorCode.INVALID_STATE, details={"guard": "PACKAGE_NOT_DRAFT"})
    if kind is DocumentKind.HSMT:
        if bidder_id is not None:
            raise AppError(ErrorCode.VALIDATION_ERROR, details={"bidder_id": ["HSMT không thuộc nhà thầu"]})
    else:
        if bidder_id is None:
            raise AppError(ErrorCode.VALIDATION_ERROR, details={"bidder_id": ["Bắt buộc với E-HSDT"]})
        bidder = await session.get(Bidder, bidder_id)
        if bidder is None or bidder.package_id != package.id:
            raise AppError(ErrorCode.VALIDATION_ERROR, details={"bidder_id": ["Nhà thầu không thuộc gói"]})

    stored = await store.store_upload(
        file,
        original_name=file.filename,
        package_id=package.id,
        upload_dir=settings.UPLOAD_DIR,
        max_bytes=settings.max_upload_bytes,
        min_free_gb=settings.DISK_MIN_FREE_GB,
    )
    try:
        doc = Document(
            kind=kind,
            package_id=package.id,
            bidder_id=bidder_id,
            original_name=stored.original_name,
            original_path=stored.relative_path,
            sha256=stored.sha256,
            size_bytes=stored.size_bytes,
            status=DocumentStatus.UPLOADED,
        )
        session.add(doc)
        await session.flush()
        await audit.record(
            session,
            actor_id=user.id,
            action="DOCUMENT_UPLOADED",
            entity="documents",
            entity_id=doc.id,
            after={
                "kind": kind.value,
                "package_id": str(package.id),
                "bidder_id": str(bidder_id) if bidder_id else None,
                "size_bytes": stored.size_bytes,
                "sha256": stored.sha256,
            },
            ip=client_ip(request),
        )
        await session.commit()
    except BaseException:
        store.remove_file(settings.UPLOAD_DIR, stored.relative_path)
        raise
    await session.refresh(doc)
    return doc


@router.get("/packages/{package_id}/documents", response_model=DocumentList)
async def list_documents(package: ScopedPackage, session: SessionDep) -> DocumentList:
    rows = await session.scalars(
        select(Document).where(Document.package_id == package.id).order_by(Document.created_at, Document.id)
    )
    return DocumentList(items=[DocumentOut.model_validate(d) for d in rows.all()])


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document: ScopedDocument, request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> Response:
    if user.role is UserRole.LANH_DAO or document.package_id is None:
        raise AppError(ErrorCode.FORBIDDEN)
    package = await session.get(Package, document.package_id)
    if package is None or package.status is not PackageStatus.DRAFT:
        raise AppError(ErrorCode.INVALID_STATE, details={"guard": "PACKAGE_NOT_DRAFT"})
    path = document.original_path
    await audit.record(
        session,
        actor_id=user.id,
        action="DOCUMENT_DELETED",
        entity="documents",
        entity_id=document.id,
        before={
            "kind": document.kind.value,
            "package_id": str(document.package_id),
            "sha256": document.sha256,
        },
        ip=client_ip(request),
    )
    await session.delete(document)
    await session.commit()
    store.remove_file(settings.UPLOAD_DIR, path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/documents/{document_id}/pdf")
async def get_pdf(document: ScopedDocument, settings: SettingsDep) -> FileResponse:
    """Stream PDF (Starlette `FileResponse` hỗ trợ `Range`). Tài liệu chưa chuyển PDF → 404."""
    rel = document.pdf_path or (document.original_path if document.original_path.endswith(".pdf") else None)
    if rel is None:
        raise AppError(ErrorCode.NOT_FOUND, "Tài liệu chưa có bản PDF")
    path = store.resolve(settings.UPLOAD_DIR, rel)
    if not path.is_file():
        raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy tệp PDF")
    return FileResponse(path, media_type="application/pdf", content_disposition_type="inline")


@router.get("/documents/{document_id}/pages/{page_number}", response_model=PageOut)
async def get_page(document: ScopedDocument, page_number: int, session: SessionDep) -> Page:
    page = await session.scalar(
        select(Page).where(Page.document_id == document.id, Page.page_number == page_number)
    )
    if page is None:
        raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy trang")
    return page
