"""Ghi `llm_usage` (DEC-059): mỗi lời gọi một dòng, không lưu nội dung prompt/response."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import LlmUsage
from app.models.enums import LlmRole

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UsageRecord:
    role: LlmRole
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal | None
    latency_ms: int
    ok: bool
    package_id: uuid.UUID | None = None
    step_id: uuid.UUID | None = None


class DbUsageRecorder:
    """Session riêng + commit ngay: chi phí vẫn được ghi dù bước gọi LLM bị rollback/retry."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sm = sessionmaker

    async def __call__(self, rec: UsageRecord) -> None:
        try:
            async with self._sm() as s:
                s.add(
                    LlmUsage(
                        package_id=rec.package_id,
                        step_id=rec.step_id,
                        role=rec.role,
                        model=rec.model[:200],
                        prompt_tokens=rec.prompt_tokens,
                        completion_tokens=rec.completion_tokens,
                        cost_usd=rec.cost_usd,
                        latency_ms=rec.latency_ms,
                        ok=rec.ok,
                    )
                )
                await s.commit()
        except Exception:  # không để lỗi ghi chi phí làm hỏng lời gọi LLM đã thành công
            logger.warning("Không ghi được llm_usage (role=%s)", rec.role.value)
