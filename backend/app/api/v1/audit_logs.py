"""GET /audit-logs: Admin xem nhật ký kiểm toán, lọc theo người/thực thể/ngày (docs/07, SCR-11)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.core.deps import AdminUser, SessionDep
from app.models import AuditLog, User
from app.schemas.users import AuditLogList, AuditLogOut

router = APIRouter(prefix="/audit-logs", tags=["users"])

PAGE_SIZE = 50
VN_TZ = timezone(timedelta(hours=7))  # Việt Nam không có giờ mùa hè


def _start_of(d: date) -> datetime:
    """Ngày theo giờ Việt Nam → thời điểm đầu ngày (người dùng lọc theo ngày làm việc)."""
    return datetime.combine(d, time.min, tzinfo=VN_TZ)


@router.get("", response_model=AuditLogList)
async def list_audit_logs(
    _: AdminUser,
    session: SessionDep,
    actor_id: uuid.UUID | None = None,
    entity: Annotated[str | None, Query(max_length=50)] = None,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
) -> AuditLogList:
    conds = []
    if actor_id:
        conds.append(AuditLog.actor_id == actor_id)
    if entity:
        conds.append(AuditLog.entity == entity)
    if from_:
        conds.append(AuditLog.created_at >= _start_of(from_))
    if to:
        conds.append(AuditLog.created_at < _start_of(to + timedelta(days=1)))
    total = await session.scalar(select(func.count()).select_from(AuditLog).where(*conds)) or 0
    rows = await session.execute(
        select(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(*conds)
        .order_by(AuditLog.id.desc())
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    )
    items = []
    for log, email in rows.all():
        items.append(
            AuditLogOut(
                id=log.id,
                actor_id=log.actor_id,
                actor_email=email,
                action=log.action,
                entity=log.entity,
                entity_id=log.entity_id,
                before=log.before,
                after=log.after,
                ip=str(log.ip) if log.ip is not None else None,  # INET → IPv4Address
                created_at=log.created_at,
            )
        )
    return AuditLogList(items=items, total=total, page=page, page_size=PAGE_SIZE)
