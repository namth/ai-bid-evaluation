"""Schema API đánh giá và KQ chuyên gia (docs/07, BR-16)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import AiResult, CriteriaForm, CriterionKind, ExpertResult, TextSource, ToolOrigin

COMMENT_MIN_LENGTH = 10


class CriterionBrief(BaseModel):
    id: uuid.UUID
    form: CriteriaForm
    code: str
    title: str
    requirement: str
    kind: CriterionKind
    requires_visual: bool


class CitationOut(BaseModel):
    document_id: uuid.UUID
    file_name: str
    page_number: int
    exact_quote: str
    quote_verified: bool
    field_path: str | None
    text_source: TextSource | None


class ToolCallOut(BaseModel):
    seq: int
    origin: ToolOrigin
    expression: str
    inputs: dict[str, Any]
    result: str
    replay_result: str | None
    replay_match: bool | None


class EvaluationOut(BaseModel):
    id: uuid.UUID
    criterion: CriterionBrief
    ai_result: AiResult
    ai_reason: str
    uncertain_reasons: list[str]
    extracted_fields: dict[str, Any]
    calculation_steps: list[Any]
    legal_refs: list[Any]
    replay_ok: bool | None
    ai_changed: bool
    citations: list[CitationOut]
    tool_calls: list[ToolCallOut]
    expert_result: ExpertResult | None
    expert_comment: str | None
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None


class EvaluationList(BaseModel):
    items: list[EvaluationOut]


class ExpertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expert_result: ExpertResult
    expert_comment: str | None = Field(default=None, max_length=4000)


class ReevaluateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criterion_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class ReevaluateOut(BaseModel):
    criterion_ids: list[uuid.UUID]
