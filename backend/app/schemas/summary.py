"""Schema tổng hợp so sánh và chi phí LLM (docs/07: /packages/{id}/summary, /packages/{id}/llm-usage)."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel


class BidderSummaryOut(BaseModel):
    index: int
    name: str
    tax_code: str | None
    bid_price_vnd: int | None
    conclusions: dict[str, str]  # MAU_01/MAU_02/MAU_02B → "ĐẠT"/"KHÔNG ĐẠT" (KẾT LUẬN chuyên gia)
    fail_count: int
    unclear_count: int
    responsive: bool
    price_rank: int | None


class SummaryOut(BaseModel):
    forms: list[str]
    is_draft: bool
    items: list[BidderSummaryOut]  # theo xếp hạng giá; nhà thầu không xếp hạng ở cuối
    min_price_vnd: int | None
    avg_price_vnd: int | None


class LlmUsageRow(BaseModel):
    role: str
    model: str
    step_type: str | None
    calls: int
    failed_calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal | None  # NUMERIC → chuỗi JSON, không float
    avg_latency_ms: int


class LlmUsageOut(BaseModel):
    items: list[LlmUsageRow]
    total_calls: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_cost_usd: Decimal | None
