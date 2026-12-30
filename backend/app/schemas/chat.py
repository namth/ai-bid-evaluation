"""Schema hỏi đáp AI theo nhà thầu (docs/07: /packages/{id}/bidders/{bid}/chat, SCR-12)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

QUESTION_MAX_CHARS = 2000


Question = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=QUESTION_MAX_CHARS)
]


class ChatIn(BaseModel):
    question: Question


class ChatCitationOut(BaseModel):
    document_id: uuid.UUID | None  # None: LLM dẫn file ngoài phạm vi → luôn chưa xác minh
    file_name: str
    page_number: int
    exact_quote: str
    quote_verified: bool


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    citations: list[ChatCitationOut]
    created_at: datetime


class ChatThread(BaseModel):
    items: list[ChatMessageOut]


# ---- Output ép schema của LLM ----


class ChatCite(BaseModel):
    file_id: str
    page_number: int
    exact_quote: str


class ChatAnswer(BaseModel):
    answer: str
    citations: list[ChatCite] = Field(default_factory=list)
