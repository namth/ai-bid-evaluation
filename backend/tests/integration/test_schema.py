"""TASK-003: schema + bất biến cấp DB — TC-04 (INV-3), TC-05 (INV-4), TC-06 phần trigger (INV-5).

Cùng kiểm: model khớp migration, downgrade được, HNSW một phần cho KB, pg_notify hàng đợi, quyền role app.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable

import asyncpg
import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.conftest import APP_ROLE, OWNER_URL, _asyncpg_dsn, alembic_config

pytestmark = pytest.mark.usefixtures("migrated_db")


def _sqlstate(exc: DBAPIError) -> str | None:
    orig = exc.orig
    return getattr(orig, "pgcode", None) or getattr(getattr(orig, "__cause__", None), "sqlstate", None)


async def _expect_sqlstate(conn: AsyncConnection, stmt: Awaitable[object], code: str) -> None:
    """Chạy `stmt` trong savepoint, phải lỗi với SQLSTATE `code`; transaction ngoài vẫn dùng tiếp được."""
    nested = await conn.begin_nested()
    with pytest.raises(DBAPIError) as exc:
        await stmt
    assert _sqlstate(exc.value) == code, exc.value
    await nested.rollback()


# ---------- Dữ liệu mẫu (sinh, không phải dữ liệu thật) ----------


async def _seed(conn: AsyncConnection) -> dict[str, uuid.UUID]:
    ids = {
        k: uuid.uuid4() for k in ("user", "package", "bidder", "set", "criterion", "document", "evaluation")
    }
    tag = ids["package"].hex[:8]
    q = [
        (
            "INSERT INTO users (id, email, password_hash, full_name, role) VALUES (:user, :email, 'x', 'Người Test', 'ADMIN')",
            {"email": f"test-{tag}@example.com"},
        ),
        (
            "INSERT INTO packages (id, code, name, created_by) VALUES (:package, :code, 'Gói test', :user)",
            {"code": f"TEST-{tag}"},
        ),
        (
            "INSERT INTO bidders (id, package_id, name, bid_price_vnd) VALUES (:bidder, :package, 'NT A', 8500000000)",
            {},
        ),
        (
            "INSERT INTO criteria_sets (id, name, is_template, package_id) VALUES (:set, 'Bộ gói', false, :package)",
            {},
        ),
        (
            "INSERT INTO criteria (id, set_id, form, code, title, kind) VALUES (:criterion, :set, 'MAU_01', '1', 'Tư cách', 'QUALITATIVE')",
            {},
        ),
        (
            "INSERT INTO documents (id, kind, package_id, bidder_id, original_name, original_path, sha256, size_bytes)"
            " VALUES (:document, 'EHSDT', :package, :bidder, 'hs.pdf', '/data/x', repeat('0', 64), 1)",
            {},
        ),
        (
            "INSERT INTO evaluations (id, bidder_id, criterion_id) VALUES (:evaluation, :bidder, :criterion)",
            {},
        ),
    ]
    for sql, extra in q:
        await conn.execute(text(sql), {**ids, **extra})
    return ids


async def _complete(conn: AsyncConnection, package_id: uuid.UUID) -> None:
    await conn.execute(
        text("UPDATE packages SET status = 'COMPLETED', completed_at = now() WHERE id = :id"),
        {"id": package_id},
    )


# ---------- TC-04: không float cho tiền (INV-3) ----------


async def test_khong_co_cot_so_thuc(owner_conn: AsyncConnection) -> None:
    rows = (
        await owner_conn.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns"
                " WHERE table_schema = 'public' AND data_type IN ('real', 'double precision')"
            )
        )
    ).all()
    assert rows == []
    money = (
        await owner_conn.execute(
            text(
                "SELECT data_type FROM information_schema.columns"
                " WHERE table_name = 'bidders' AND column_name = 'bid_price_vnd'"
            )
        )
    ).scalar_one()
    assert money == "bigint"


# ---------- TC-05: audit_logs chỉ INSERT (INV-4) ----------


async def test_audit_role_app_chi_insert(app_conn: AsyncConnection) -> None:
    row_id = (
        await app_conn.execute(
            text("INSERT INTO audit_logs (action, entity) VALUES ('TEST', 'test') RETURNING id")
        )
    ).scalar_one()
    assert (
        await app_conn.execute(text("SELECT action FROM audit_logs WHERE id = :id"), {"id": row_id})
    ).scalar_one()
    for sql in (
        "UPDATE audit_logs SET action = 'SUA' WHERE id = :id",
        "DELETE FROM audit_logs WHERE id = :id",
    ):
        await _expect_sqlstate(app_conn, app_conn.execute(text(sql), {"id": row_id}), "42501")
    await _expect_sqlstate(app_conn, app_conn.execute(text("TRUNCATE audit_logs")), "42501")


async def test_audit_trigger_chan_ca_chu_so_huu(owner_conn: AsyncConnection) -> None:
    row_id = (
        await owner_conn.execute(
            text("INSERT INTO audit_logs (action, entity) VALUES ('TEST', 'test') RETURNING id")
        )
    ).scalar_one()
    for sql in (
        "UPDATE audit_logs SET action = 'SUA' WHERE id = :id",
        "DELETE FROM audit_logs WHERE id = :id",
        "TRUNCATE audit_logs",
    ):
        await _expect_sqlstate(owner_conn, owner_conn.execute(text(sql), {"id": row_id}), "DT002")


async def test_quyen_role_app(owner_conn: AsyncConnection) -> None:
    async def priv(table: str, p: str) -> bool:
        q = text("SELECT has_table_privilege(:r, :t, :p)")
        return bool((await owner_conn.execute(q, {"r": APP_ROLE, "t": table, "p": p})).scalar_one())

    assert await priv("audit_logs", "INSERT")
    assert await priv("audit_logs", "SELECT")
    assert not await priv("audit_logs", "UPDATE")
    assert not await priv("audit_logs", "DELETE")
    assert not await priv("alembic_version", "UPDATE")
    for table in ("packages", "evaluations", "pipeline_steps", "pii_tokens"):
        assert await priv(table, "UPDATE"), table
    is_super = (
        await owner_conn.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = :r"), {"r": APP_ROLE})
    ).scalar_one()
    assert is_super is False


# ---------- TC-06: gói COMPLETED bất biến (INV-5, phần trigger) ----------


async def test_truoc_completed_sua_duoc(owner_conn: AsyncConnection) -> None:
    ids = await _seed(owner_conn)
    await owner_conn.execute(text("UPDATE evaluations SET ai_result = 'DAT' WHERE id = :evaluation"), ids)
    await owner_conn.execute(text("UPDATE bidders SET name = 'NT A sửa' WHERE id = :bidder"), ids)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE evaluations SET expert_result = 'DAT' WHERE id = :evaluation",
        "DELETE FROM evaluations WHERE id = :evaluation",
        "UPDATE criteria SET title = 'đổi' WHERE id = :criterion",
        "UPDATE criteria_sets SET name = 'đổi' WHERE id = :set",
        "UPDATE bidders SET bid_price_vnd = 1 WHERE id = :bidder",
        "INSERT INTO bidders (package_id, name) VALUES (:package, 'NT mới')",
        "UPDATE documents SET status = 'READY' WHERE id = :document",
        "INSERT INTO documents (kind, package_id, original_name, original_path, sha256, size_bytes)"
        " VALUES ('HSMT', :package, 'moi.pdf', '/data/y', repeat('0', 64), 1)",
        "UPDATE packages SET name = 'đổi' WHERE id = :package",
        "UPDATE packages SET status = 'EXPERT_REVIEW' WHERE id = :package",
        "DELETE FROM packages WHERE id = :package",
    ],
)
async def test_completed_bi_khoa(owner_conn: AsyncConnection, sql: str) -> None:
    ids = await _seed(owner_conn)
    await _complete(owner_conn, ids["package"])
    await _expect_sqlstate(owner_conn, owner_conn.execute(text(sql), ids), "DT001")


async def test_completed_chan_ca_role_app(app_conn: AsyncConnection) -> None:
    ids = await _seed(app_conn)
    await _complete(app_conn, ids["package"])
    await _expect_sqlstate(
        app_conn,
        app_conn.execute(text("UPDATE evaluations SET ai_changed = true WHERE id = :evaluation"), ids),
        "DT001",
    )


async def test_xoa_goi_chua_completed_xoa_day_chuyen(owner_conn: AsyncConnection) -> None:
    ids = await _seed(owner_conn)
    await owner_conn.execute(text("DELETE FROM packages WHERE id = :package"), ids)
    left = (
        await owner_conn.execute(text("SELECT count(*) FROM evaluations WHERE id = :evaluation"), ids)
    ).scalar_one()
    assert left == 0


# ---------- Ràng buộc docs/06 ----------


@pytest.mark.parametrize(
    "sql",
    [
        # EHSDT phải có nhà thầu
        "INSERT INTO documents (kind, package_id, original_name, original_path, sha256, size_bytes)"
        " VALUES ('EHSDT', :package, 'a.pdf', '/x', repeat('0', 64), 1)",
        # tài liệu làm rõ phải có vòng ≥ 1 (DEC-053)
        "INSERT INTO documents (kind, package_id, bidder_id, original_name, original_path, sha256, size_bytes)"
        " VALUES ('EHSDT_CLARIFICATION', :package, :bidder, 'a.pdf', '/x', repeat('0', 64), 1)",
        # KB không thuộc gói
        "INSERT INTO documents (kind, package_id, original_name, original_path, sha256, size_bytes)"
        " VALUES ('KB', :package, 'a.pdf', '/x', repeat('0', 64), 1)",
        # giá dự thầu không âm
        "UPDATE bidders SET bid_price_vnd = -1 WHERE id = :bidder",
        # bộ mẫu không gắn gói
        "INSERT INTO criteria_sets (name, is_template, package_id) VALUES ('x', true, :package)",
    ],
)
async def test_check_constraint(owner_conn: AsyncConnection, sql: str) -> None:
    ids = await _seed(owner_conn)
    await _expect_sqlstate(owner_conn, owner_conn.execute(text(sql), ids), "23514")


async def test_mst_trung_trong_goi(owner_conn: AsyncConnection) -> None:
    ids = await _seed(owner_conn)
    insert = text("INSERT INTO bidders (package_id, name, tax_code) VALUES (:package, :n, :mst)")
    await owner_conn.execute(insert, {**ids, "n": "B", "mst": "0100000001"})
    await owner_conn.execute(insert, {**ids, "n": "C", "mst": None})
    await owner_conn.execute(insert, {**ids, "n": "D", "mst": None})  # nhiều NT chưa có MST vẫn được
    await _expect_sqlstate(
        owner_conn, owner_conn.execute(insert, {**ids, "n": "E", "mst": "0100000001"}), "23505"
    )


async def test_hnsw_chi_cho_kb(owner_conn: AsyncConnection) -> None:
    defs = (
        (await owner_conn.execute(text("SELECT indexdef FROM pg_indexes WHERE tablename = 'chunks'")))
        .scalars()
        .all()
    )
    hnsw = [d for d in defs if "hnsw" in d]
    assert len(hnsw) == 1  # DEC-056
    assert "vector_cosine_ops" in hnsw[0]
    assert "WHERE (scope = 'KB'::chunk_scope)" in hnsw[0]


async def test_extension_vector(owner_conn: AsyncConnection) -> None:
    exts = (await owner_conn.execute(text("SELECT extname FROM pg_extension"))).scalars().all()
    assert {"vector", "citext"} <= set(exts)


# ---------- Hàng đợi: pg_notify khi có bước PENDING (DEC-054) ----------


async def test_notify_khi_buoc_pending() -> None:
    received: asyncio.Queue[str] = asyncio.Queue()
    listener = await asyncpg.connect(_asyncpg_dsn(OWNER_URL))
    writer = await asyncpg.connect(_asyncpg_dsn(OWNER_URL))
    tag = uuid.uuid4().hex[:8]
    try:
        await listener.add_listener("pipeline_steps", lambda *args: received.put_nowait(args[3]))
        user_id = await writer.fetchval(
            "INSERT INTO users (email, password_hash, full_name, role) VALUES ($1, 'x', 'T', 'ADMIN') RETURNING id",
            f"notify-{tag}@example.com",
        )
        pkg_id = await writer.fetchval(
            "INSERT INTO packages (code, name, created_by) VALUES ($1, 'Gói', $2) RETURNING id",
            f"N-{tag}",
            user_id,
        )
        step_id = await writer.fetchval(
            "INSERT INTO pipeline_steps (package_id, step_type, queue, step_key) VALUES ($1, 'EVALUATE', 'LLM', $2)"
            " RETURNING id",
            pkg_id,
            f"k-{tag}",
        )
        assert await asyncio.wait_for(received.get(), 3) == "LLM"
        await writer.execute("UPDATE pipeline_steps SET status = 'RUNNING' WHERE id = $1", step_id)
        await writer.execute("UPDATE pipeline_steps SET status = 'PENDING' WHERE id = $1", step_id)
        assert await asyncio.wait_for(received.get(), 3) == "LLM"  # chạy lại → đánh thức lại
        await asyncio.sleep(0.2)
        assert received.empty()  # chuyển sang RUNNING không đánh thức
        await writer.execute("DELETE FROM packages WHERE id = $1", pkg_id)
        await writer.execute("DELETE FROM users WHERE id = $1", user_id)
    finally:
        await listener.close()
        await writer.close()


# ---------- Model ↔ migration, downgrade (chạy cuối) ----------


def test_model_khop_migration() -> None:
    command.check(alembic_config())  # autogenerate không thấy khác biệt


async def _schema_objects() -> tuple[set[str], int]:
    conn = await asyncpg.connect(_asyncpg_dsn(OWNER_URL))
    try:
        rows = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        enums = await conn.fetchval(
            "SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace"
            " WHERE n.nspname = 'public' AND t.typtype = 'e'"
        )
    finally:
        await conn.close()
    return {r["tablename"] for r in rows}, int(enums)


def test_downgrade_roi_upgrade_lai() -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    tables, enums = asyncio.run(_schema_objects())
    assert tables <= {"alembic_version"}
    assert enums == 0
    command.upgrade(cfg, "head")
    tables, enums = asyncio.run(_schema_objects())
    assert {"audit_logs", "pipeline_steps", "pii_tokens", "llm_usage", "worker_heartbeats"} <= tables
    assert enums == 18
