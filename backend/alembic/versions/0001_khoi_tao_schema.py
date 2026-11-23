"""Khởi tạo schema docs/06 + bất biến cấp DB (INV-3, INV-4, INV-5) + quyền role ứng dụng (DEC-061).

Revision ID: 0001
Revises:
Create Date: 2026-11-23 14:23:53.627756
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import make_url

from app.core.config import get_settings

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ENUM_TYPES = (
    "ai_result",
    "chunk_scope",
    "criteria_form",
    "criterion_kind",
    "document_kind",
    "document_status",
    "expert_result",
    "kb_status",
    "kb_type",
    "llm_role",
    "package_status",
    "pii_kind",
    "step_queue",
    "step_status",
    "step_type",
    "text_source",
    "tool_origin",
    "user_role",
)

# ---------- Bất biến cấp DB (docs/06 "Bất biến cấp DB") ----------
# SQLSTATE riêng để API ánh xạ: DT001 → 409 PACKAGE_COMPLETED, DT002 → audit chỉ INSERT.
DB_GUARDS_UP = [
    # INV-4: audit_logs chỉ INSERT, kể cả với role chủ sở hữu
    """
    CREATE FUNCTION audit_logs_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'audit_logs chỉ cho phép INSERT (INV-4)' USING ERRCODE = 'DT002';
    END $$
    """,
    "CREATE TRIGGER audit_logs_no_update_delete BEFORE UPDATE OR DELETE ON audit_logs"
    " FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only()",
    "CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs"
    " FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only()",
    # INV-5: gói COMPLETED không sửa/xoá được, kể cả dữ liệu con
    """
    CREATE FUNCTION packages_completed_lock() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'PACKAGE_COMPLETED: gói đã hoàn tất, không sửa được (INV-5)' USING ERRCODE = 'DT001';
    END $$
    """,
    "CREATE TRIGGER packages_completed_lock BEFORE UPDATE OR DELETE ON packages"
    " FOR EACH ROW WHEN (OLD.status = 'COMPLETED') EXECUTE FUNCTION packages_completed_lock()",
    """
    CREATE FUNCTION guard_completed_package() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE
        r jsonb;
        pkg uuid;
    BEGIN
        FOREACH r IN ARRAY ARRAY[
            CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END,
            CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END
        ] LOOP
            CONTINUE WHEN r IS NULL;
            pkg := CASE TG_TABLE_NAME
                WHEN 'bidders' THEN (r->>'package_id')::uuid
                WHEN 'criteria_sets' THEN (r->>'package_id')::uuid
                WHEN 'documents' THEN COALESCE(
                    (r->>'package_id')::uuid,
                    (SELECT b.package_id FROM bidders b WHERE b.id = (r->>'bidder_id')::uuid))
                WHEN 'evaluations' THEN
                    (SELECT b.package_id FROM bidders b WHERE b.id = (r->>'bidder_id')::uuid)
                WHEN 'criteria' THEN
                    (SELECT s.package_id FROM criteria_sets s WHERE s.id = (r->>'set_id')::uuid)
            END;
            IF pkg IS NOT NULL
               AND EXISTS (SELECT 1 FROM packages p WHERE p.id = pkg AND p.status = 'COMPLETED') THEN
                RAISE EXCEPTION 'PACKAGE_COMPLETED: gói đã hoàn tất, không sửa được (INV-5)'
                    USING ERRCODE = 'DT001';
            END IF;
        END LOOP;
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END $$
    """,
    *[
        f"CREATE TRIGGER {tbl}_completed_guard BEFORE INSERT OR UPDATE OR DELETE ON {tbl}"
        " FOR EACH ROW EXECUTE FUNCTION guard_completed_package()"
        for tbl in ("bidders", "documents", "evaluations", "criteria", "criteria_sets")
    ],
    # DEC-054: đánh thức worker khi có bước PENDING (payload = tên luồng)
    """
    CREATE FUNCTION notify_pipeline_step() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        PERFORM pg_notify('pipeline_steps', NEW.queue::text);
        RETURN NULL;
    END $$
    """,
    "CREATE TRIGGER pipeline_steps_notify AFTER INSERT OR UPDATE OF status ON pipeline_steps"
    " FOR EACH ROW WHEN (NEW.status = 'PENDING') EXECUTE FUNCTION notify_pipeline_step()",
]

DB_GUARDS_DOWN = [
    "DROP TRIGGER IF EXISTS pipeline_steps_notify ON pipeline_steps",
    "DROP FUNCTION IF EXISTS notify_pipeline_step()",
    *[
        f"DROP TRIGGER IF EXISTS {tbl}_completed_guard ON {tbl}"
        for tbl in ("bidders", "documents", "evaluations", "criteria", "criteria_sets")
    ],
    "DROP FUNCTION IF EXISTS guard_completed_package()",
    "DROP TRIGGER IF EXISTS packages_completed_lock ON packages",
    "DROP FUNCTION IF EXISTS packages_completed_lock()",
    "DROP TRIGGER IF EXISTS audit_logs_no_truncate ON audit_logs",
    "DROP TRIGGER IF EXISTS audit_logs_no_update_delete ON audit_logs",
    "DROP FUNCTION IF EXISTS audit_logs_append_only()",
]


# ---------- Quyền role ứng dụng (DEC-061) ----------


def _app_role() -> str | None:
    """Role trong DATABASE_URL; None nếu trùng role đang chạy migration (dev một role)."""
    name = op.get_context().config.attributes.get("app_role") if op.get_context().config else None
    name = name or make_url(get_settings().DATABASE_URL).username
    current = op.get_bind().execute(sa.text("SELECT current_user")).scalar_one()
    return None if not name or name == current else str(name)


def _role_exists(name: str) -> bool:
    q = sa.text("SELECT 1 FROM pg_roles WHERE rolname = :n")
    return op.get_bind().execute(q, {"n": name}).first() is not None


def _grant_app_role() -> None:
    name = _app_role()
    if name is None:
        return
    if not _role_exists(name):
        raise RuntimeError(f"Chưa có role {name!r}: tạo bằng deploy/initdb/10-app-role.sh (docs/15)")
    role = op.get_bind().dialect.identifier_preparer.quote(name)
    for stmt in (
        f"GRANT USAGE ON SCHEMA public TO {role}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}",
        # INV-4: role ứng dụng chỉ INSERT/SELECT audit_logs; không đụng bảng phiên bản migration
        f"REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM {role}",
        f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON alembic_version FROM {role}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {role}",
    ):
        op.execute(stmt)


def _revoke_app_role() -> None:
    name = _app_role()
    if name is None or not _role_exists(name):
        return
    role = op.get_bind().dialect.identifier_preparer.quote(name)
    for stmt in (
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {role}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM {role}",
        f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {role}",
        f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {role}",
        f"REVOKE USAGE ON SCHEMA public FROM {role}",
    ):
        op.execute(stmt)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "users",
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column(
            "role", postgresql.ENUM("ADMIN", "CHUYEN_VIEN", "LANH_DAO", name="user_role"), nullable=False
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("failed_logins", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.String(length=100), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("queues", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("worker_id", name=op.f("pk_worker_heartbeats")),
    )
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("entity", sa.String(length=50), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=True),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], name=op.f("fk_audit_logs_actor_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index("ix_audit_logs_entity", "audit_logs", ["entity", "entity_id"], unique=False)
    op.create_table(
        "packages",
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("closing_date", sa.Date(), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM(
                "DRAFT", "PROCESSING", "EXPERT_REVIEW", "LEADER_REVIEW", "COMPLETED", name="package_status"
            ),
            server_default="DRAFT",
            nullable=False,
        ),
        sa.Column("criteria_set_id", sa.UUID(), nullable=True),
        sa.Column("return_reason", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name=op.f("fk_packages_created_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_packages")),
        sa.UniqueConstraint("code", name=op.f("uq_packages_code")),
    )
    op.create_index(op.f("ix_packages_status"), "packages", ["status"], unique=False)
    op.create_table(
        "refresh_tokens",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_refresh_tokens_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refresh_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_refresh_tokens_token_hash")),
    )
    op.create_index(op.f("ix_refresh_tokens_user_id"), "refresh_tokens", ["user_id"], unique=False)
    op.create_table(
        "bidders",
        sa.Column("package_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("tax_code", sa.String(length=13), nullable=True),
        sa.Column("bid_price_vnd", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("bid_price_vnd >= 0", name=op.f("ck_bidders_bid_price_non_negative")),
        sa.ForeignKeyConstraint(
            ["package_id"], ["packages.id"], name=op.f("fk_bidders_package_id_packages"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bidders")),
    )
    op.create_index(op.f("ix_bidders_package_id"), "bidders", ["package_id"], unique=False)
    op.create_index(
        "uq_bidders_package_id_tax_code",
        "bidders",
        ["package_id", "tax_code"],
        unique=True,
        postgresql_where=sa.text("tax_code IS NOT NULL"),
    )
    op.create_table(
        "criteria_sets",
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("is_template", sa.Boolean(), nullable=False),
        sa.Column("source_set_id", sa.UUID(), nullable=True),
        sa.Column("package_id", sa.UUID(), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "is_template = (package_id IS NULL)", name=op.f("ck_criteria_sets_template_xor_package")
        ),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["packages.id"],
            name=op.f("fk_criteria_sets_package_id_packages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_set_id"],
            ["criteria_sets.id"],
            name=op.f("fk_criteria_sets_source_set_id_criteria_sets"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_criteria_sets")),
    )
    op.create_index(op.f("ix_criteria_sets_package_id"), "criteria_sets", ["package_id"], unique=False)
    # Vòng FK packages ↔ criteria_sets: tạo sau khi đủ hai bảng
    op.create_foreign_key(
        op.f("fk_packages_criteria_set_id_criteria_sets"),
        "packages",
        "criteria_sets",
        ["criteria_set_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_table(
        "package_assignments",
        sa.Column("package_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["packages.id"],
            name=op.f("fk_package_assignments_package_id_packages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_package_assignments_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("package_id", "user_id", name=op.f("pk_package_assignments")),
    )
    op.create_index(op.f("ix_package_assignments_user_id"), "package_assignments", ["user_id"], unique=False)
    op.create_table(
        "pii_tokens",
        sa.Column("package_id", sa.UUID(), nullable=False),
        sa.Column("token", sa.String(length=30), nullable=False),
        sa.Column("kind", postgresql.ENUM("CCCD", "PHONE", "EMAIL", name="pii_kind"), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["packages.id"],
            name=op.f("fk_pii_tokens_package_id_packages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pii_tokens")),
        sa.UniqueConstraint("package_id", "kind", "value", name=op.f("uq_pii_tokens_package_id_kind_value")),
        sa.UniqueConstraint("package_id", "token", name=op.f("uq_pii_tokens_package_id_token")),
    )
    op.create_table(
        "report_exports",
        sa.Column("package_id", sa.UUID(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("is_draft", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_report_exports_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["packages.id"],
            name=op.f("fk_report_exports_package_id_packages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_exports")),
    )
    op.create_index(op.f("ix_report_exports_package_id"), "report_exports", ["package_id"], unique=False)
    op.create_table(
        "criteria",
        sa.Column("set_id", sa.UUID(), nullable=False),
        sa.Column(
            "form", postgresql.ENUM("MAU_01", "MAU_02", "MAU_02B", name="criteria_form"), nullable=False
        ),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("parent_id", sa.UUID(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("requirement", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "kind",
            postgresql.ENUM("QUALITATIVE", "QUANTITATIVE", "GROUP", name="criterion_kind"),
            nullable=False,
        ),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("requires_visual", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("mandatory", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["criteria.id"], name=op.f("fk_criteria_parent_id_criteria"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["set_id"],
            ["criteria_sets.id"],
            name=op.f("fk_criteria_set_id_criteria_sets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_criteria")),
        sa.UniqueConstraint("set_id", "form", "code", name=op.f("uq_criteria_set_id_form_code")),
    )
    op.create_index(op.f("ix_criteria_parent_id"), "criteria", ["parent_id"], unique=False)
    op.create_table(
        "documents",
        sa.Column(
            "kind",
            postgresql.ENUM("HSMT", "EHSDT", "EHSDT_CLARIFICATION", "KB", name="document_kind"),
            nullable=False,
        ),
        sa.Column("package_id", sa.UUID(), nullable=True),
        sa.Column("bidder_id", sa.UUID(), nullable=True),
        sa.Column("clarification_round", sa.Integer(), nullable=True),
        sa.Column("original_name", sa.String(length=500), nullable=False),
        sa.Column("original_path", sa.Text(), nullable=False),
        sa.Column("pdf_path", sa.Text(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM("UPLOADED", "PROCESSING", "READY", "FAILED", name="document_status"),
            server_default="UPLOADED",
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "(kind = 'EHSDT_CLARIFICATION') = (clarification_round IS NOT NULL AND clarification_round >= 1)",
            name=op.f("ck_documents_clarification_round"),
        ),
        sa.CheckConstraint(
            "kind <> 'HSMT' OR (package_id IS NOT NULL AND bidder_id IS NULL)",
            name=op.f("ck_documents_hsmt_of_package"),
        ),
        sa.CheckConstraint("kind <> 'KB' OR package_id IS NULL", name=op.f("ck_documents_kb_no_package")),
        sa.CheckConstraint(
            "kind NOT IN ('EHSDT', 'EHSDT_CLARIFICATION') OR bidder_id IS NOT NULL",
            name=op.f("ck_documents_ehsdt_has_bidder"),
        ),
        sa.ForeignKeyConstraint(
            ["bidder_id"], ["bidders.id"], name=op.f("fk_documents_bidder_id_bidders"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["package_id"], ["packages.id"], name=op.f("fk_documents_package_id_packages"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
    )
    op.create_index(op.f("ix_documents_bidder_id"), "documents", ["bidder_id"], unique=False)
    op.create_index(op.f("ix_documents_package_id"), "documents", ["package_id"], unique=False)
    op.create_table(
        "chunks",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("scope", postgresql.ENUM("PACKAGE", "KB", name="chunk_scope"), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=False),
        sa.Column("page_end", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1024), nullable=True),
        sa.Column(
            "meta",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("page_start >= 1 AND page_end >= page_start", name=op.f("ck_chunks_page_range")),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_chunks_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chunks")),
    )
    op.create_index(op.f("ix_chunks_document_id"), "chunks", ["document_id"], unique=False)
    op.create_index(
        "ix_chunks_embedding_kb_hnsw",
        "chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
        postgresql_where=sa.text("scope = 'KB'"),
    )
    op.create_table(
        "evaluations",
        sa.Column("bidder_id", sa.UUID(), nullable=False),
        sa.Column("criterion_id", sa.UUID(), nullable=False),
        sa.Column(
            "ai_result",
            postgresql.ENUM("DAT", "KHONG_DAT", "CAN_LAM_RO", "PENDING", name="ai_result"),
            server_default="PENDING",
            nullable=False,
        ),
        sa.Column("ai_reason", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "uncertain_reasons", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column(
            "extracted_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "calculation_steps",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("replay_ok", sa.Boolean(), nullable=True),
        sa.Column(
            "legal_refs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("ai_changed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("expert_result", postgresql.ENUM("DAT", "KHONG_DAT", name="expert_result"), nullable=True),
        sa.Column("expert_comment", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.UUID(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("model_name", sa.String(length=200), server_default="", nullable=False),
        sa.Column("prompt_version", sa.String(length=20), server_default="", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["bidder_id"], ["bidders.id"], name=op.f("fk_evaluations_bidder_id_bidders"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["criterion_id"],
            ["criteria.id"],
            name=op.f("fk_evaluations_criterion_id_criteria"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], name=op.f("fk_evaluations_reviewed_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluations")),
        sa.UniqueConstraint("bidder_id", "criterion_id", name=op.f("uq_evaluations_bidder_id_criterion_id")),
    )
    op.create_index(op.f("ix_evaluations_criterion_id"), "evaluations", ["criterion_id"], unique=False)
    op.create_table(
        "kb_documents",
        sa.Column("doc_key", sa.String(length=100), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column(
            "kb_type",
            postgresql.ENUM("LAW", "DECREE", "CIRCULAR", "INTERNAL", name="kb_type"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM("ACTIVE", "SUPERSEDED", name="kb_status"),
            server_default="ACTIVE",
            nullable=False,
        ),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("version >= 1", name=op.f("ck_kb_documents_version_positive")),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_kb_documents_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kb_documents")),
        sa.UniqueConstraint("doc_key", "version", name=op.f("uq_kb_documents_doc_key_version")),
        sa.UniqueConstraint("document_id", name=op.f("uq_kb_documents_document_id")),
    )
    op.create_index(
        "uq_kb_documents_doc_key_active",
        "kb_documents",
        ["doc_key"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_table(
        "pages",
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "text_source",
            postgresql.ENUM("PDF_TEXT", "OCR", name="text_source"),
            server_default="PDF_TEXT",
            nullable=False,
        ),
        sa.Column("is_scanned", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("tables", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("page_number >= 1", name=op.f("ck_pages_page_number_positive")),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name=op.f("fk_pages_document_id_documents"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pages")),
        sa.UniqueConstraint("document_id", "page_number", name=op.f("uq_pages_document_id_page_number")),
    )
    op.create_table(
        "pipeline_steps",
        sa.Column("package_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=True),
        sa.Column("bidder_id", sa.UUID(), nullable=True),
        sa.Column("criterion_id", sa.UUID(), nullable=True),
        sa.Column(
            "step_type",
            postgresql.ENUM(
                "CONVERT", "READ_BATCH", "OCR_PAGE", "EMBED_BATCH", "EVALUATE", "EXPORT", name="step_type"
            ),
            nullable=False,
        ),
        sa.Column("queue", postgresql.ENUM("HEAVY", "LLM", name="step_queue"), nullable=False),
        sa.Column("step_key", sa.String(length=200), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM("PENDING", "RUNNING", "DONE", "LOI", name="step_status"),
            server_default="PENDING",
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("run_after", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("locked_by", sa.String(length=100), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["bidder_id"],
            ["bidders.id"],
            name=op.f("fk_pipeline_steps_bidder_id_bidders"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["criterion_id"],
            ["criteria.id"],
            name=op.f("fk_pipeline_steps_criterion_id_criteria"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_pipeline_steps_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["packages.id"],
            name=op.f("fk_pipeline_steps_package_id_packages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pipeline_steps")),
        sa.UniqueConstraint("step_type", "step_key", name=op.f("uq_pipeline_steps_step_type_step_key")),
    )
    op.create_index(op.f("ix_pipeline_steps_bidder_id"), "pipeline_steps", ["bidder_id"], unique=False)
    op.create_index(op.f("ix_pipeline_steps_document_id"), "pipeline_steps", ["document_id"], unique=False)
    op.create_index(
        "ix_pipeline_steps_package_id_status", "pipeline_steps", ["package_id", "status"], unique=False
    )
    op.create_index(
        "ix_pipeline_steps_pending",
        "pipeline_steps",
        ["queue", "run_after"],
        unique=False,
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_table(
        "citations",
        sa.Column("evaluation_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("file_name", sa.String(length=500), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("exact_quote", sa.Text(), nullable=False),
        sa.Column("quote_verified", sa.Boolean(), nullable=False),
        sa.Column("field_path", sa.String(length=200), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_citations_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id"],
            ["evaluations.id"],
            name=op.f("fk_citations_evaluation_id_evaluations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_citations")),
    )
    op.create_index(op.f("ix_citations_document_id"), "citations", ["document_id"], unique=False)
    op.create_index(op.f("ix_citations_evaluation_id"), "citations", ["evaluation_id"], unique=False)
    op.create_table(
        "llm_usage",
        sa.Column("package_id", sa.UUID(), nullable=True),
        sa.Column("step_id", sa.UUID(), nullable=True),
        sa.Column("role", postgresql.ENUM("CHAT", "VISION", "EMBEDDING", name="llm_role"), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["package_id"], ["packages.id"], name=op.f("fk_llm_usage_package_id_packages"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["step_id"],
            ["pipeline_steps.id"],
            name=op.f("fk_llm_usage_step_id_pipeline_steps"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_usage")),
    )
    op.create_index(op.f("ix_llm_usage_package_id"), "llm_usage", ["package_id"], unique=False)
    op.create_table(
        "tool_calls",
        sa.Column("evaluation_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("origin", postgresql.ENUM("AGENT", "FORMULA", name="tool_origin"), nullable=False),
        sa.Column("expression", sa.Text(), nullable=False),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("replay_result", sa.Text(), nullable=True),
        sa.Column("replay_match", sa.Boolean(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["evaluation_id"],
            ["evaluations.id"],
            name=op.f("fk_tool_calls_evaluation_id_evaluations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tool_calls")),
        sa.UniqueConstraint("evaluation_id", "seq", name=op.f("uq_tool_calls_evaluation_id_seq")),
    )
    # ### end Alembic commands ###
    for stmt in DB_GUARDS_UP:
        op.execute(stmt)
    _grant_app_role()


def downgrade() -> None:
    _revoke_app_role()
    for stmt in DB_GUARDS_DOWN:
        op.execute(stmt)
    op.drop_constraint(op.f("fk_packages_criteria_set_id_criteria_sets"), "packages", type_="foreignkey")
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_table("tool_calls")
    op.drop_index(op.f("ix_llm_usage_package_id"), table_name="llm_usage")
    op.drop_table("llm_usage")
    op.drop_index(op.f("ix_citations_evaluation_id"), table_name="citations")
    op.drop_index(op.f("ix_citations_document_id"), table_name="citations")
    op.drop_table("citations")
    op.drop_index(
        "ix_pipeline_steps_pending",
        table_name="pipeline_steps",
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.drop_index("ix_pipeline_steps_package_id_status", table_name="pipeline_steps")
    op.drop_index(op.f("ix_pipeline_steps_document_id"), table_name="pipeline_steps")
    op.drop_index(op.f("ix_pipeline_steps_bidder_id"), table_name="pipeline_steps")
    op.drop_table("pipeline_steps")
    op.drop_table("pages")
    op.drop_index(
        "uq_kb_documents_doc_key_active",
        table_name="kb_documents",
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.drop_table("kb_documents")
    op.drop_index(op.f("ix_evaluations_criterion_id"), table_name="evaluations")
    op.drop_table("evaluations")
    op.drop_index(
        "ix_chunks_embedding_kb_hnsw",
        table_name="chunks",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
        postgresql_where=sa.text("scope = 'KB'"),
    )
    op.drop_index(op.f("ix_chunks_document_id"), table_name="chunks")
    op.drop_table("chunks")
    op.drop_index(op.f("ix_documents_package_id"), table_name="documents")
    op.drop_index(op.f("ix_documents_bidder_id"), table_name="documents")
    op.drop_table("documents")
    op.drop_index(op.f("ix_criteria_parent_id"), table_name="criteria")
    op.drop_table("criteria")
    op.drop_index(op.f("ix_report_exports_package_id"), table_name="report_exports")
    op.drop_table("report_exports")
    op.drop_table("pii_tokens")
    op.drop_index(op.f("ix_package_assignments_user_id"), table_name="package_assignments")
    op.drop_table("package_assignments")
    op.drop_index(op.f("ix_criteria_sets_package_id"), table_name="criteria_sets")
    op.drop_table("criteria_sets")
    op.drop_index(
        "uq_bidders_package_id_tax_code",
        table_name="bidders",
        postgresql_where=sa.text("tax_code IS NOT NULL"),
    )
    op.drop_index(op.f("ix_bidders_package_id"), table_name="bidders")
    op.drop_table("bidders")
    op.drop_index(op.f("ix_refresh_tokens_user_id"), table_name="refresh_tokens")
    op.drop_table("refresh_tokens")
    op.drop_index(op.f("ix_packages_status"), table_name="packages")
    op.drop_table("packages")
    op.drop_index("ix_audit_logs_entity", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_table("worker_heartbeats")
    op.drop_table("users")
    # ### end Alembic commands ###
    for name in ENUM_TYPES:
        op.execute(f"DROP TYPE IF EXISTS {name}")
    # Giữ extension citext/vector: có thể dùng chung với DB khác, xoá cần superuser
