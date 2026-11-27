"""Output có cấu trúc của Agent (docs/05 mục Đánh giá theo tiêu chí, BR-03…06)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class CitationIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    file_id: str
    page_number: int
    exact_quote: str


class FieldOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: Annotated[str, Field(max_length=60)]
    value: str | None = None
    type: Literal["money", "number", "percent", "date", "text", "bool"] = "text"
    citations: list[CitationIn] = []


class CalcStepOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    description: str = ""
    result: str = ""


class CriterionAssessment(BaseModel):
    model_config = ConfigDict(extra="ignore")

    result: Literal["DAT", "KHONG_DAT", "UNCERTAIN"]
    reason: str = ""
    extracted_fields: list[FieldOut] = []
    citations: list[CitationIn] = []
    calculation_steps: list[CalcStepOut] = []
    legal_refs: list[str] = []
