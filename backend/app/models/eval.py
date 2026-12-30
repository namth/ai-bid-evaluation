"""Đánh giá, trích dẫn, tool call, hàng đợi pipeline, PII, chi phí LLM, kiểm toán (docs/06)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import (
    text as sql_text,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Timestamps, UuidPk, pg_enum
from app.models.enums import (
    AiResult,
    ExpertResult,
    LlmRole,
    PiiKind,
    StepQueue,
    StepStatus,
    StepType,
    ToolOrigin,
)


class Evaluation(UuidPk, Timestamps, Base):
    __tablename__ = "evaluations"
    __table_args__ = (UniqueConstraint("bidder_id", "criterion_id"),)

    bidder_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bidders.id", ondelete="CASCADE")
    )
    criterion_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("criteria.id", ondelete="CASCADE"), index=True
    )
    ai_result: Mapped[AiResult] = mapped_column(
        pg_enum(AiResult, "ai_result"), server_default=AiResult.PENDING.value
    )
    ai_reason: Mapped[str] = mapped_column(Text, server_default="")
    uncertain_reasons: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql_text("'{}'"))
    extracted_fields: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    calculation_steps: Mapped[list[Any]] = mapped_column(JSONB, server_default=sql_text("'[]'::jsonb"))
    replay_ok: Mapped[bool | None] = mapped_column(Boolean)
    legal_refs: Mapped[list[Any]] = mapped_column(JSONB, server_default=sql_text("'[]'::jsonb"))
    ai_changed: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))  # DEC-053
    expert_result: Mapped[ExpertResult | None] = mapped_column(pg_enum(ExpertResult, "expert_result"))
    expert_comment: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    model_name: Mapped[str] = mapped_column(String(200), server_default="")
    prompt_version: Mapped[str] = mapped_column(String(20), server_default="")


class Citation(UuidPk, CreatedAt, Base):
    __tablename__ = "citations"

    evaluation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evaluations.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    file_name: Mapped[str] = mapped_column(String(500))
    page_number: Mapped[int] = mapped_column(Integer)
    exact_quote: Mapped[str] = mapped_column(Text)  # đã hoàn nguyên PII
    quote_verified: Mapped[bool] = mapped_column(Boolean)
    field_path: Mapped[str | None] = mapped_column(String(200))


class ToolCall(UuidPk, CreatedAt, Base):
    __tablename__ = "tool_calls"
    __table_args__ = (UniqueConstraint("evaluation_id", "seq"),)

    evaluation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evaluations.id", ondelete="CASCADE")
    )
    seq: Mapped[int] = mapped_column(Integer)
    origin: Mapped[ToolOrigin] = mapped_column(pg_enum(ToolOrigin, "tool_origin"))
    expression: Mapped[str] = mapped_column(Text)
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB)  # {biến: {type, value: chuỗi, field_path}}
    result: Mapped[str] = mapped_column(Text)
    replay_result: Mapped[str | None] = mapped_column(Text)
    replay_match: Mapped[bool | None] = mapped_column(Boolean)


class PipelineStep(UuidPk, Timestamps, Base):
    """Bản ghi bước pipeline, đồng thời là hàng đợi (DEC-054, DEC-055)."""

    __tablename__ = "pipeline_steps"
    __table_args__ = (
        UniqueConstraint("step_type", "step_key"),
        CheckConstraint("package_id IS NOT NULL OR document_id IS NOT NULL", name="package_or_document"),
        Index("ix_pipeline_steps_package_id_status", "package_id", "status"),
        Index(
            "ix_pipeline_steps_pending",
            "queue",
            "run_after",
            postgresql_where=sql_text("status = 'PENDING'"),
        ),
    )

    # null = bước của tài liệu Kho tri thức (DEC-074), không thuộc gói nào
    package_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("packages.id", ondelete="CASCADE")
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    bidder_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bidders.id", ondelete="CASCADE"), index=True
    )
    criterion_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("criteria.id", ondelete="CASCADE")
    )
    step_type: Mapped[StepType] = mapped_column(pg_enum(StepType, "step_type"))
    queue: Mapped[StepQueue] = mapped_column(pg_enum(StepQueue, "step_queue"))
    step_key: Mapped[str] = mapped_column(String(200))
    status: Mapped[StepStatus] = mapped_column(
        pg_enum(StepStatus, "step_status"), server_default=StepStatus.PENDING.value
    )
    attempts: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    locked_by: Mapped[str | None] = mapped_column(String(100))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkerHeartbeat(CreatedAt, Base):
    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    queues: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql_text("'{}'"))


class PiiToken(UuidPk, CreatedAt, Base):
    """Ánh xạ token ↔ giá trị PII theo gói (DEC-057). Chỉ backend đọc, không trả qua API, không log."""

    __tablename__ = "pii_tokens"
    __table_args__ = (
        UniqueConstraint("package_id", "token"),
        UniqueConstraint("package_id", "kind", "value"),
    )

    package_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("packages.id", ondelete="CASCADE")
    )
    token: Mapped[str] = mapped_column(String(30))
    kind: Mapped[PiiKind] = mapped_column(pg_enum(PiiKind, "pii_kind"))
    value: Mapped[str] = mapped_column(Text)


class LlmUsage(UuidPk, CreatedAt, Base):
    """Một dòng mỗi lời gọi LLM (DEC-059) — không lưu nội dung prompt/response."""

    __tablename__ = "llm_usage"

    package_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("packages.id", ondelete="CASCADE"), index=True
    )
    step_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("pipeline_steps.id", ondelete="SET NULL")
    )
    role: Mapped[LlmRole] = mapped_column(pg_enum(LlmRole, "llm_role"))
    model: Mapped[str] = mapped_column(String(200))
    prompt_tokens: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    completion_tokens: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int] = mapped_column(Integer)
    ok: Mapped[bool] = mapped_column(Boolean)


class ReportExport(UuidPk, CreatedAt, Base):
    __tablename__ = "report_exports"

    package_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("packages.id", ondelete="CASCADE"), index=True
    )
    file_path: Mapped[str] = mapped_column(Text)
    is_draft: Mapped[bool] = mapped_column(Boolean)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))


class AuditLog(Base):
    """Nhật ký kiểm toán — chỉ INSERT (INV-4, DEC-021).

    Trigger chặn UPDATE/DELETE/TRUNCATE; role ứng dụng chỉ có INSERT, SELECT (DEC-061).
    """

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_entity", "entity", "entity_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(50))
    entity: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ip: Mapped[str | None] = mapped_column(INET)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatMessage(UuidPk, CreatedAt, Base):
    """Hỏi đáp AI về một nhà thầu (SCR-12, DEC-080): mỗi người dùng một luồng; chỉ đọc hồ sơ, không đổi KQ."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        Index("ix_chat_messages_thread", "bidder_id", "user_id", "created_at"),
    )

    bidder_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bidders.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)  # đã hoàn nguyên PII
    # [{document_id, file_name, page_number, exact_quote, quote_verified}]
    citations: Mapped[list[Any]] = mapped_column(JSONB, server_default=sql_text("'[]'::jsonb"))
