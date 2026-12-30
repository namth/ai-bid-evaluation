"""/exports: xuất báo cáo Excel dạng zip qua bước EXPORT (docs/07, BR-13, BR-18)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.core.deps import CurrentUser, ScopedPackage, SessionDep, SettingsDep, client_ip, get_package_scoped
from app.core.errors import AppError, ErrorCode
from app.models import Package, ReportExport
from app.schemas.exports import ExportList, ExportOut, ExportStatus
from app.services import exports as svc
from app.services.documents import resolve
from app.services.excel.bundle import zip_name

router = APIRouter(tags=["exports"])
NOT_FOUND = "Không tìm thấy bản xuất báo cáo"


async def _scoped_export(export_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> ReportExport:
    export = await session.get(ReportExport, export_id)
    if export is None:
        raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND)
    try:
        await get_package_scoped(export.package_id, user, session)
    except AppError as e:
        if e.code is ErrorCode.PACKAGE_NOT_FOUND:
            raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND) from None
        raise
    return export


@router.post("/packages/{package_id}/exports", response_model=ExportOut, status_code=status.HTTP_202_ACCEPTED)
async def create_export(
    package: ScopedPackage, user: CurrentUser, session: SessionDep, request: Request
) -> ExportOut:
    if package.status not in svc.EXPORTABLE:
        raise AppError(
            ErrorCode.INVALID_STATE,
            "Chỉ xuất báo cáo khi gói đã có kết quả đánh giá",
            details={"guard": "EXPORT_NOT_ALLOWED", "status": package.status.value},
        )
    export = await svc.request_export(session, package, user, client_ip(request))
    await session.commit()
    await session.refresh(export)
    return await svc.status_of(session, export)


@router.get("/packages/{package_id}/exports", response_model=ExportList)
async def list_exports(package: ScopedPackage, session: SessionDep) -> ExportList:
    """Các bản xuất của gói, mới nhất trước (SCR-12 cột phải)."""
    rows = await session.scalars(
        select(ReportExport)
        .where(ReportExport.package_id == package.id)
        .order_by(ReportExport.created_at.desc())
        .limit(20)
    )
    return ExportList(items=[await svc.status_of(session, e) for e in rows.all()])


@router.get("/exports/{export_id}", response_model=ExportOut)
async def get_export(export_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> ExportOut:
    export = await _scoped_export(export_id, user, session)
    return await svc.status_of(session, export)


@router.get("/exports/{export_id}/download")
async def download_export(
    export_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> FileResponse:
    export = await _scoped_export(export_id, user, session)
    out = await svc.status_of(session, export)
    if out.status is not ExportStatus.READY:
        raise AppError(
            ErrorCode.INVALID_STATE,
            "Bản xuất chưa sẵn sàng",
            details={"guard": "EXPORT_NOT_READY", "status": out.status.value},
        )
    path = resolve(settings.EXPORT_DIR, export.file_path)
    if not path.is_file():
        raise AppError(ErrorCode.NOT_FOUND, NOT_FOUND)
    package = await session.get(Package, export.package_id)
    code = package.code if package else "GOI"
    created: datetime = export.created_at
    return FileResponse(
        path,
        media_type="application/zip",
        filename=zip_name(code, created, is_draft=export.is_draft),
    )
