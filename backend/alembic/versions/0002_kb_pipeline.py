"""Bước pipeline của tài liệu Kho tri thức không thuộc gói (DEC-074).

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("pipeline_steps", "package_id", existing_type=sa.UUID(), nullable=True)
    op.create_check_constraint(
        op.f("ck_pipeline_steps_package_or_document"),
        "pipeline_steps",
        "package_id IS NOT NULL OR document_id IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_pipeline_steps_package_or_document"), "pipeline_steps", type_="check")
    op.execute("DELETE FROM pipeline_steps WHERE package_id IS NULL")
    op.alter_column("pipeline_steps", "package_id", existing_type=sa.UUID(), nullable=False)
