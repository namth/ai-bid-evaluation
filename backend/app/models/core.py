"""Người dùng, gói thầu, nhà thầu, tài liệu, tiêu chí (docs/06)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import (
    text as sql_text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Timestamps, UuidPk, pg_enum
from app.models.enums import (
    ChunkScope,
    CriteriaForm,
    CriterionKind,
    DocumentKind,
    DocumentStatus,
    KbStatus,
    KbType,
    PackageStatus,
    TextSource,
    UserRole,
)

EMBEDDING_DIM = 1024  # DEC-026: bge-m3; worker kiểm EMBEDDING_DIM khớp khi khởi động (TC-25)


class User(UuidPk, Timestamps, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    full_name: Mapped[str] = mapped_column(String(255))
    role: Mapped[UserRole] = mapped_column(pg_enum(UserRole, "user_role"))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("true"))
    failed_logins: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RefreshToken(UuidPk, CreatedAt, Base):
    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Package(UuidPk, Timestamps, Base):
    __tablename__ = "packages"

    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(500))
    closing_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[PackageStatus] = mapped_column(
        pg_enum(PackageStatus, "package_status"), server_default=PackageStatus.DRAFT.value, index=True
    )
    # Vòng FK packages ↔ criteria_sets → tạo sau bằng ALTER (use_alter)
    criteria_set_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("criteria_sets.id", use_alter=True, ondelete="SET NULL")
    )
    return_reason: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))


class PackageAssignment(CreatedAt, Base):
    __tablename__ = "package_assignments"

    package_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("packages.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Bidder(UuidPk, Timestamps, Base):
    __tablename__ = "bidders"
    __table_args__ = (
        CheckConstraint("bid_price_vnd >= 0", name="bid_price_non_negative"),
        Index(
            "uq_bidders_package_id_tax_code",
            "package_id",
            "tax_code",
            unique=True,
            postgresql_where=sql_text("tax_code IS NOT NULL"),
        ),
    )

    package_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("packages.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(500))
    tax_code: Mapped[str | None] = mapped_column(String(13))
    bid_price_vnd: Mapped[int | None] = mapped_column(BigInteger)  # tiền = bigint đồng (INV-3)


class Document(UuidPk, Timestamps, Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "kind NOT IN ('EHSDT', 'EHSDT_CLARIFICATION') OR bidder_id IS NOT NULL", name="ehsdt_has_bidder"
        ),
        CheckConstraint(
            "kind <> 'HSMT' OR (package_id IS NOT NULL AND bidder_id IS NULL)", name="hsmt_of_package"
        ),
        CheckConstraint("kind <> 'KB' OR package_id IS NULL", name="kb_no_package"),
        CheckConstraint(
            "(kind = 'EHSDT_CLARIFICATION') = (clarification_round IS NOT NULL AND clarification_round >= 1)",
            name="clarification_round",
        ),
    )

    kind: Mapped[DocumentKind] = mapped_column(pg_enum(DocumentKind, "document_kind"))
    package_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("packages.id", ondelete="CASCADE"), index=True
    )
    bidder_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bidders.id", ondelete="CASCADE"), index=True
    )
    clarification_round: Mapped[int | None] = mapped_column(Integer)
    original_name: Mapped[str] = mapped_column(String(500))
    original_path: Mapped[str] = mapped_column(Text)
    pdf_path: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    page_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[DocumentStatus] = mapped_column(
        pg_enum(DocumentStatus, "document_status"), server_default=DocumentStatus.UPLOADED.value
    )


class Page(UuidPk, CreatedAt, Base):
    __tablename__ = "pages"
    __table_args__ = (
        UniqueConstraint("document_id", "page_number"),
        CheckConstraint("page_number >= 1", name="page_number_positive"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE")
    )
    page_number: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, server_default="")
    text_source: Mapped[TextSource] = mapped_column(
        pg_enum(TextSource, "text_source"), server_default=TextSource.PDF_TEXT.value
    )
    is_scanned: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))
    tables: Mapped[list[Any] | None] = mapped_column(JSONB)


class Chunk(UuidPk, CreatedAt, Base):
    __tablename__ = "chunks"
    __table_args__ = (
        CheckConstraint("page_start >= 1 AND page_end >= page_start", name="page_range"),
        # DEC-056: HNSW chỉ cho Kho tri thức; chunk hồ sơ thầu quét chính xác theo document_id
        Index(
            "ix_chunks_embedding_kb_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_where=sql_text("scope = 'KB'"),
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    scope: Mapped[ChunkScope] = mapped_column(pg_enum(ChunkScope, "chunk_scope"))
    page_start: Mapped[int] = mapped_column(Integer)
    page_end: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))


class KbDocument(UuidPk, Timestamps, Base):
    __tablename__ = "kb_documents"
    __table_args__ = (
        UniqueConstraint("doc_key", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
        # DEC-041: mỗi văn bản chỉ một bản ACTIVE
        Index(
            "uq_kb_documents_doc_key_active",
            "doc_key",
            unique=True,
            postgresql_where=sql_text("status = 'ACTIVE'"),
        ),
    )

    doc_key: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(500))
    kb_type: Mapped[KbType] = mapped_column(pg_enum(KbType, "kb_type"))
    version: Mapped[int] = mapped_column(Integer)
    effective_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[KbStatus] = mapped_column(
        pg_enum(KbStatus, "kb_status"), server_default=KbStatus.ACTIVE.value
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), unique=True
    )


class CriteriaSet(UuidPk, Timestamps, Base):
    __tablename__ = "criteria_sets"
    __table_args__ = (CheckConstraint("is_template = (package_id IS NULL)", name="template_xor_package"),)

    name: Mapped[str] = mapped_column(String(255))
    is_template: Mapped[bool] = mapped_column(Boolean)
    source_set_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("criteria_sets.id", ondelete="SET NULL")
    )
    package_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("packages.id", ondelete="CASCADE"), index=True
    )
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Criterion(UuidPk, Timestamps, Base):
    __tablename__ = "criteria"
    __table_args__ = (UniqueConstraint("set_id", "form", "code"),)

    set_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("criteria_sets.id", ondelete="CASCADE")
    )
    form: Mapped[CriteriaForm] = mapped_column(pg_enum(CriteriaForm, "criteria_form"))
    code: Mapped[str] = mapped_column(String(20))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("criteria.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(Text)
    requirement: Mapped[str] = mapped_column(Text, server_default="")
    kind: Mapped[CriterionKind] = mapped_column(pg_enum(CriterionKind, "criterion_kind"))
    params: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # DEC-050, kiểm bằng Pydantic khi ghi
    requires_visual: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))
    mandatory: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("true"))
    sort_order: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
