"""Schema xuất báo cáo (docs/07: /packages/{id}/exports, /exports/{id})."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class ExportStatus(StrEnum):
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"


class ExportOut(BaseModel):
    id: uuid.UUID
    package_id: uuid.UUID
    status: ExportStatus
    is_draft: bool
    created_at: datetime
    error: str | None = None


class ExportList(BaseModel):
    items: list[ExportOut]
