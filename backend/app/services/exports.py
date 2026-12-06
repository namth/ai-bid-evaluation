"""Xuất báo cáo (TASK-017, BR-13): tạo bước EXPORT, dựng zip trong worker, đọc trạng thái."""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import utcnow
from app.models import Package, PipelineStep, ReportExport, User
from app.models.enums import PackageStatus, StepStatus, StepType
from app.schemas.exports import ExportOut, ExportStatus
from app.services import audit
from app.services.documents import resolve
from app.services.excel.bundle import build_zip
from app.services.excel.load import load_report
from app.services.pipeline import StepError
from app.workers.queue import QUEUE_OF
from app.workers.runner import StepContext

# Chỉ xuất khi đã có kết quả để xuất (không xuất lúc DRAFT/PROCESSING)
EXPORTABLE = (PackageStatus.EXPERT_REVIEW, PackageStatus.LEADER_REVIEW, PackageStatus.COMPLETED)


async def request_export(session: AsyncSession, package: Package, user: User, ip: str | None) -> ReportExport:
    """Tạo bản ghi + bước EXPORT cùng transaction; người gọi commit."""
    export = ReportExport(
        package_id=package.id,
        file_path="",
        is_draft=package.status is not PackageStatus.COMPLETED,
        created_by=user.id,
    )
    session.add(export)
    await session.flush()
    export.file_path = f"{package.id}/{export.id}.zip"
    session.add(
        PipelineStep(
            package_id=package.id,
            step_type=StepType.EXPORT,
            queue=QUEUE_OF[StepType.EXPORT],
            step_key=str(export.id),
        )
    )
    await audit.record(
        session,
        actor_id=user.id,
        action="EXPORT_REQUESTED",
        entity="report_exports",
        entity_id=export.id,
        after={"package_id": str(package.id), "is_draft": export.is_draft},
        ip=ip,
    )
    return export


async def status_of(session: AsyncSession, export: ReportExport) -> ExportOut:
    step = await session.scalar(
        select(PipelineStep).where(
            PipelineStep.step_type == StepType.EXPORT, PipelineStep.step_key == str(export.id)
        )
    )
    match step.status if step else None:
        case StepStatus.DONE:
            status, error = ExportStatus.READY, None
        case StepStatus.LOI:
            status, error = ExportStatus.FAILED, step.last_error if step else None
        case _:
            status, error = ExportStatus.PROCESSING, None
    return ExportOut(
        id=export.id,
        package_id=export.package_id,
        status=status,
        is_draft=export.is_draft,
        created_at=export.created_at,
        error=error,
    )


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


async def run_export(ctx: StepContext) -> None:
    """Handler EXPORT: dựng zip ở thread riêng (CPU/IO), ghi tạm rồi đổi tên. Idempotent."""
    async with ctx.db.sessionmaker() as s:
        export = await s.get(ReportExport, uuid.UUID(ctx.step_key))
        if export is None or export.package_id != ctx.package_id:
            raise StepError("Không tìm thấy bản ghi xuất báo cáo")
        report = await load_report(s, ctx.package_id, utcnow())
        rel = export.file_path
    data = await asyncio.to_thread(build_zip, report)
    await asyncio.to_thread(_write_atomic, resolve(ctx.settings.EXPORT_DIR, rel), data)
