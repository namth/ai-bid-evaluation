"""Schema Kho tri thức (docs/07 — KB, BR-12, DEC-041)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models.enums import DocumentStatus, KbStatus, KbType


class KbDocumentOut(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    doc_key: str
    title: str
    kb_type: KbType
    version: int
    effective_date: date | None
    status: KbStatus
    original_name: str
    page_count: int | None
    processing_status: DocumentStatus
    created_at: datetime


class KbDocumentList(BaseModel):
    items: list[KbDocumentOut]


class KbChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_start: int
    page_end: int
    text: str
    meta: dict[str, Any]


class KbVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    status: KbStatus
    effective_date: date | None
    created_at: datetime


class KbDocumentDetail(KbDocumentOut):
    chunks: list[KbChunkOut]
    versions: list[KbVersionOut]
