"""Schema tài liệu (docs/07 — documents)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import DocumentKind, DocumentStatus, TextSource


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: DocumentKind
    package_id: uuid.UUID | None
    bidder_id: uuid.UUID | None
    clarification_round: int | None
    original_name: str
    size_bytes: int
    sha256: str
    page_count: int | None
    status: DocumentStatus
    created_at: datetime


class DocumentList(BaseModel):
    items: list[DocumentOut]


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_number: int
    text: str
    text_source: TextSource
    is_scanned: bool
