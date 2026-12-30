"""TASK-004: /users chỉ ADMIN, đổi vai trò/khoá/đặt lại mật khẩu có hiệu lực ngay, audit, seed admin."""

from __future__ import annotations

import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.core.security import MAX_FAILED_LOGINS
from app.models import AuditLog
from app.models.enums import UserRole
from app.scripts.bootstrap_admin import BootstrapError, Outcome, bootstrap
from tests.integration.conftest import (
    DEFAULT_PASSWORD,
    SeedUser,
    UserFactory,
    api_settings,
    login,
    login_as,
)

USERS = "/api/v1/users"
ME = "/api/v1/auth/me"


def _new_user_body(**overrides: object) -> dict[str, object]:
    return {
        "email": f"moi-{uuid.uuid4().hex[:10]}@example.test",
        "full_name": "  Nguyễn Văn Thử  ",
        "role": "CHUYEN_VIEN",
        "password": "mat-khau-moi-du-dai",
        **overrides,
    }


async def _audits(app: FastAPI, entity_id: uuid.UUID) -> list[AuditLog]:
    async with app.state.db.sessionmaker() as s:
        rows = await s.scalars(select(AuditLog).where(AuditLog.entity_id == entity_id).order_by(AuditLog.id))
        return list(rows.all())


@pytest.fixture
async def admin(client: httpx.AsyncClient, make_user: UserFactory) -> SeedUser:
    user = await make_user(UserRole.ADMIN)
    await login_as(client, user)
    return user


# ---- Phân quyền ---------------------------------------------------------------------------------


async def test_chua_dang_nhap_401(client: httpx.AsyncClient) -> None:
    client.cookies.clear()
    assert (await client.get(USERS)).status_code == 401


@pytest.mark.parametrize("role", [UserRole.CHUYEN_VIEN, UserRole.LANH_DAO])
async def test_khong_phai_admin_403(
    client: httpx.AsyncClient, make_user: UserFactory, role: UserRole
) -> None:
    other = await make_user()
    await login_as(client, await make_user(role))
    for method, url, body in (
        ("GET", USERS, None),
        ("POST", USERS, _new_user_body()),
        ("PATCH", f"{USERS}/{other.id}", {"role": "ADMIN"}),
    ):
        r = await client.request(method, url, json=body)
        assert r.status_code == 403, (method, url)
        assert r.json()["error"]["code"] == "FORBIDDEN"


# ---- Liệt kê / tạo ------------------------------------------------------------------------------


async def test_admin_liet_ke_khong_lo_hash(client: httpx.AsyncClient, admin: SeedUser) -> None:
    r = await client.get(USERS)
    assert r.status_code == 200
    items = r.json()["items"]
    me = next(u for u in items if u["id"] == str(admin.id))
    assert set(me) == {"id", "email", "full_name", "role", "is_active", "locked_until", "created_at"}
    assert "argon2" not in r.text


async def test_tao_nguoi_dung_dang_nhap_duoc_va_co_audit(
    client: httpx.AsyncClient, admin: SeedUser, api_app: FastAPI
) -> None:
    body = _new_user_body()
    r = await client.post(USERS, json=body)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["email"] == body["email"]
    assert created["full_name"] == "Nguyễn Văn Thử"
    assert created["role"] == "CHUYEN_VIEN"
    assert created["is_active"] is True

    new_id = uuid.UUID(created["id"])
    [log] = await _audits(api_app, new_id)
    assert (log.action, log.entity, log.actor_id) == ("USER_CREATED", "users", admin.id)
    assert log.after is not None and log.after["role"] == "CHUYEN_VIEN"
    assert str(log.ip) == "127.0.0.1"
    assert "password" not in str(log.after) and "argon2" not in str(log.after)

    client.cookies.clear()
    r = await client.post("/api/v1/auth/login", json={"email": body["email"], "password": body["password"]})
    assert r.status_code == 200


async def test_trung_email_khong_phan_biet_hoa_thuong_409(client: httpx.AsyncClient, admin: SeedUser) -> None:
    r = await client.post(USERS, json=_new_user_body(email=admin.email.upper()))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "DUPLICATE"
    assert r.json()["error"]["details"] == {"email": ["Email đã tồn tại"]}


@pytest.mark.parametrize(
    ("overrides", "field", "message"),
    [
        ({"password": "ngan-qua"}, "password", "Mật khẩu phải có ít nhất 12 ký tự"),
        ({"email": "khong-phai-email"}, "email", "Email không hợp lệ"),
        ({"full_name": "   "}, "full_name", "Họ tên không được để trống"),
        ({"role": "SUPERUSER"}, "role", "Giá trị không nằm trong danh sách cho phép"),
        ({"is_active": False}, "is_active", "Trường không được phép"),
    ],
)
async def test_tao_nguoi_dung_du_lieu_sai_400(
    client: httpx.AsyncClient, admin: SeedUser, overrides: dict[str, object], field: str, message: str
) -> None:
    r = await client.post(USERS, json=_new_user_body(**overrides))
    assert r.status_code == 400
    assert r.json()["error"]["details"][field] == [message]


# ---- Sửa ----------------------------------------------------------------------------------------


async def test_doi_vai_tro_co_hieu_luc_ngay_va_thu_hoi_refresh(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    admin_user = await make_user(UserRole.ADMIN)
    target = await make_user(UserRole.CHUYEN_VIEN)
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(
        transport=transport, base_url=str(client.base_url), headers=dict(client.headers)
    ) as target_client:
        r = await login(target_client, target)
        target_refresh = r.cookies["refresh_token"]
        assert (await target_client.get(USERS)).status_code == 403

        await login_as(client, admin_user)
        r = await client.patch(f"{USERS}/{target.id}", json={"role": "ADMIN"})
        assert r.status_code == 200
        assert r.json()["role"] == "ADMIN"

        # Access token cũ vẫn còn hạn nhưng vai trò đọc lại từ DB → có quyền ngay
        assert (await target_client.get(USERS)).status_code == 200
        target_client.cookies.clear()
        r = await target_client.post(
            "/api/v1/auth/refresh", headers={"Cookie": f"refresh_token={target_refresh}"}
        )
        assert r.status_code == 401

    log = (await _audits(api_app, target.id))[-1]
    assert log.action == "USER_UPDATED"
    assert log.before is not None and log.before["role"] == "CHUYEN_VIEN"
    assert log.after is not None and log.after["role"] == "ADMIN"


async def test_khoa_nguoi_dung_chan_ngay_mo_lai_xoa_khoa_dang_nhap(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    admin_user = await make_user(UserRole.ADMIN)
    target = await make_user()
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(
        transport=transport, base_url=str(client.base_url), headers=dict(client.headers)
    ) as target_client:
        await login_as(target_client, target)
        await login_as(client, admin_user)

        r = await client.patch(f"{USERS}/{target.id}", json={"is_active": False})
        assert r.status_code == 200 and r.json()["is_active"] is False
        assert (await target_client.get(ME)).status_code == 401
        assert (await login(target_client, target)).status_code == 401

        # Mở lại: kể cả khi đang bị khoá do sai mật khẩu
        r = await client.patch(f"{USERS}/{target.id}", json={"is_active": True})
        assert r.status_code == 200
        for _ in range(MAX_FAILED_LOGINS):
            await login(target_client, target, "sai-mat-khau-hoan-toan")
        assert (await login(target_client, target)).status_code == 429
        r = await client.patch(f"{USERS}/{target.id}", json={"is_active": True})
        assert r.json()["locked_until"] is None
        assert (await login(target_client, target)).status_code == 200


async def test_dat_lai_mat_khau(
    client: httpx.AsyncClient, admin: SeedUser, make_user: UserFactory, api_app: FastAPI
) -> None:
    target = await make_user()
    r = await client.patch(
        f"{USERS}/{target.id}", json={"password": "mat-khau-dat-lai-moi", "full_name": "Tên Mới"}
    )
    assert r.status_code == 200
    assert r.json()["full_name"] == "Tên Mới"

    client.cookies.clear()
    assert (await login(client, target)).status_code == 401
    assert (await login(client, target, "mat-khau-dat-lai-moi")).status_code == 200

    log = (await _audits(api_app, target.id))[-1]
    assert log.after is not None and log.after["password_reset"] is True
    assert "argon2" not in str(log.before) + str(log.after)
    assert DEFAULT_PASSWORD not in str(log.before) + str(log.after)


async def test_admin_khong_tu_khoa_hay_tu_ha_quyen(client: httpx.AsyncClient, admin: SeedUser) -> None:
    for body in ({"is_active": False}, {"role": "LANH_DAO"}):
        r = await client.patch(f"{USERS}/{admin.id}", json=body)
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "INVALID_STATE"
        assert r.json()["error"]["details"] == {"guard": "SELF_LOCKOUT"}
    # Tự đổi tên vẫn được
    assert (await client.patch(f"{USERS}/{admin.id}", json={"full_name": "Quản trị"})).status_code == 200


async def test_sua_nguoi_dung_khong_ton_tai_404(client: httpx.AsyncClient, admin: SeedUser) -> None:
    r = await client.patch(f"{USERS}/{uuid.uuid4()}", json={"full_name": "Ai đó"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"
    r = await client.patch(f"{USERS}/khong-phai-uuid", json={"full_name": "Ai đó"})
    assert r.status_code == 400


# ---- Seed admin (docs/15 bước 6) ----------------------------------------------------------------


async def test_bootstrap_admin_tao_mot_lan(client: httpx.AsyncClient, api_app: FastAPI) -> None:
    email = f"admin-{uuid.uuid4().hex[:8]}@example.test"
    settings = api_settings(BOOTSTRAP_ADMIN_EMAIL=email, BOOTSTRAP_ADMIN_PASSWORD="mat-khau-admin-dau-tien")
    assert await bootstrap(settings) is Outcome.CREATED
    assert await bootstrap(settings) is Outcome.EXISTS

    r = await client.post("/api/v1/auth/login", json={"email": email, "password": "mat-khau-admin-dau-tien"})
    assert r.status_code == 200
    assert r.json()["role"] == "ADMIN"
    [log] = await _audits(api_app, uuid.UUID(r.json()["id"]))
    assert log.action == "USER_CREATED" and log.actor_id is None


@pytest.mark.parametrize(
    ("email", "password", "message"),
    [
        (None, "mat-khau-admin-dau-tien", "Thiếu BOOTSTRAP_ADMIN_EMAIL"),
        ("a@example.test", None, "Thiếu BOOTSTRAP_ADMIN_EMAIL"),
        ("a@example.test", "ngan", "≥ 12 ký tự"),
    ],
)
async def test_bootstrap_admin_thieu_cau_hinh(
    migrated_db: None, email: str | None, password: str | None, message: str
) -> None:
    settings = api_settings(BOOTSTRAP_ADMIN_EMAIL=email, BOOTSTRAP_ADMIN_PASSWORD=password)
    with pytest.raises(BootstrapError, match=message):
        await bootstrap(settings)


# ---- Nhật ký kiểm toán (SCR-11) -----------------------------------------------------------------

AUDIT = "/api/v1/audit-logs"


async def test_audit_logs_loc_theo_nguoi_va_thuc_the(client: httpx.AsyncClient, admin: SeedUser) -> None:
    r = await client.post(USERS, json=_new_user_body())
    assert r.status_code == 201
    new_id = r.json()["id"]

    r = await client.get(AUDIT, params={"actor_id": str(admin.id), "entity": "users"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["page"] == 1 and body["total"] >= 1
    top = body["items"][0]  # mới nhất trước
    assert (top["action"], top["entity_id"], top["actor_email"]) == ("USER_CREATED", new_id, admin.email)
    assert top["ip"] == "127.0.0.1"
    assert all(i["actor_id"] == str(admin.id) for i in body["items"])

    r = await client.get(AUDIT, params={"actor_id": str(admin.id), "from": "2000-01-01", "to": "2000-01-02"})
    assert r.json()["total"] == 0


@pytest.mark.parametrize("role", [UserRole.CHUYEN_VIEN, UserRole.LANH_DAO])
async def test_audit_logs_chi_admin(
    client: httpx.AsyncClient, make_user: UserFactory, role: UserRole
) -> None:
    await login_as(client, await make_user(role))
    assert (await client.get(AUDIT)).status_code == 403
