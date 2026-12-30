"""Ghi nhật ký kiểm toán — chỉ INSERT (INV-4, DEC-021).

Gọi trong **cùng transaction** với thay đổi được ghi (docs/09); hàm không commit.
TASK-005 dùng tiếp cho chuyển trạng thái gói và KQ chuyên gia.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog


async def record(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    entity: str,
    entity_id: uuid.UUID | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    """Thêm một dòng audit. `actor_id=None` = hệ thống. Không đưa mật khẩu/nội dung hồ sơ vào before/after."""
    session.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            before=before,
            after=after,
            ip=ip,
        )
    )
    await session.flush()
