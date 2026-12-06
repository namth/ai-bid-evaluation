"""TASK-004: đăng nhập, khoá, refresh xoay vòng, đăng xuất, cookie & CSRF (TC-26, TC-28)."""

from __future__ import annotations

from datetime import timedelta

import httpx
from fastapi import FastAPI
from sqlalchemy import select, text, update

from app.core.deps import RateLimits
from app.core.security import (
    LOCKOUT_MINUTES,
    MAX_FAILED_LOGINS,
    RateLimiter,
    create_access_token,
    utcnow,
)
from app.models import RefreshToken, User
from app.models.enums import UserRole
from tests.integration.conftest import (
    API_ORIGIN,
    SeedUser,
    UserFactory,
    api_settings,
    login,
    login_as,
)

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"


def _set_cookies(r: httpx.Response) -> dict[str, str]:
    """Tên cookie → chuỗi Set-Cookie gốc."""
    return {h.split("=", 1)[0]: h for h in r.headers.get_list("set-cookie")}


def _cookie_attrs(header: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for part in header.split(";")[1:]:
        k, _, v = part.strip().partition("=")
        attrs[k.lower()] = v
    return attrs


async def _refresh_with(client: httpx.AsyncClient, raw: str) -> httpx.Response:
    client.cookies.clear()
    return await client.post(REFRESH, headers={"Cookie": f"refresh_token={raw}"})


async def _user_row(app: FastAPI, user: SeedUser) -> User:
    async with app.state.db.sessionmaker() as s:
        row = await s.get(User, user.id)
        assert row is not None
        return row


# ---- Đăng nhập ----------------------------------------------------------------------------------


async def test_dang_nhap_dung_tra_thong_tin_va_cookie(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    user = await make_user(UserRole.LANH_DAO)
    r = await login(client, user)
    assert r.status_code == 200
    assert r.json() == {
        "id": str(user.id),
        "email": user.email,
        "full_name": "Người dùng thử",
        "role": "LANH_DAO",
    }

    r = await client.get(ME)
    assert r.status_code == 200
    assert r.json()["id"] == str(user.id)


async def test_tc28_cookie_httponly_secure_samesite(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    r = await login(client, await make_user())
    cookies = _set_cookies(r)
    assert set(cookies) == {"access_token", "refresh_token"}
    for name, header in cookies.items():
        attrs = _cookie_attrs(header)
        assert "httponly" in attrs, name
        assert "secure" in attrs, name
        assert attrs.get("samesite", "").lower() == "lax", name
    assert _cookie_attrs(cookies["access_token"])["path"] == "/api"
    assert _cookie_attrs(cookies["access_token"])["max-age"] == str(15 * 60)
    # Refresh chỉ đi kèm endpoint auth
    assert _cookie_attrs(cookies["refresh_token"])["path"] == "/api/v1/auth"
    assert _cookie_attrs(cookies["refresh_token"])["max-age"] == str(7 * 86400)


async def test_sai_mat_khau_va_email_la_cung_mot_loi(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    user = await make_user()
    r1 = await login(client, user, "sai-mat-khau-hoan-toan")
    r2 = await client.post(LOGIN, json={"email": "khong-ton-tai@example.test", "password": "bat-ky-123456"})
    for r in (r1, r2):
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"
        assert r.json()["error"]["message"] == "Email hoặc mật khẩu không đúng"
        assert "set-cookie" not in r.headers


async def test_email_khong_phan_biet_hoa_thuong(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    user = await make_user()
    r = await client.post(LOGIN, json={"email": f"  {user.email.upper()} ", "password": user.password})
    assert r.status_code == 200


async def test_tai_khoan_bi_khoa_khong_dang_nhap_duoc(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    user = await make_user(is_active=False)
    r = await login(client, user)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_tc26_sai_5_lan_khoa_15_phut(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    user = await make_user()
    for _ in range(MAX_FAILED_LOGINS - 1):
        r = await login(client, user, "sai-mat-khau-hoan-toan")
        assert r.status_code == 401
    r = await login(client, user, "sai-mat-khau-hoan-toan")
    assert r.status_code == 429
    err = r.json()["error"]
    assert err["code"] == "RATE_LIMITED"
    assert "khoá" in err["message"]
    assert LOCKOUT_MINUTES * 60 - 5 <= err["details"]["retry_after_s"] <= LOCKOUT_MINUTES * 60

    # Đang khoá: mật khẩu đúng vẫn 429
    r = await login(client, user)
    assert r.status_code == 429
    row = await _user_row(api_app, user)
    assert row.locked_until is not None
    assert row.locked_until - utcnow() > timedelta(minutes=LOCKOUT_MINUTES - 1)

    # Hết hạn khoá → đăng nhập được, bộ đếm về 0
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(User).where(User.id == user.id).values(locked_until=utcnow() - timedelta(seconds=1))
        )
        await s.commit()
    r = await login(client, user)
    assert r.status_code == 200
    row = await _user_row(api_app, user)
    assert row.failed_logins == 0
    assert row.locked_until is None


async def test_dang_nhap_dung_dat_lai_bo_dem(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    """Khoá sau 5 lần sai **liên tiếp**: lần đúng ở giữa đặt lại bộ đếm."""
    user = await make_user()
    for _ in range(MAX_FAILED_LOGINS - 1):
        assert (await login(client, user, "sai-mat-khau-hoan-toan")).status_code == 401
    assert (await login(client, user)).status_code == 200
    for _ in range(MAX_FAILED_LOGINS - 1):
        assert (await login(client, user, "sai-mat-khau-hoan-toan")).status_code == 401


async def test_rate_limit_dang_nhap_10_lan_moi_phut_moi_ip(
    client: httpx.AsyncClient, api_app: FastAPI
) -> None:
    api_app.state.rate_limits = RateLimits()  # hạn mức mặc định
    body = {"email": "khong-ton-tai@example.test", "password": "bat-ky-123456"}
    for _ in range(10):
        assert (await client.post(LOGIN, json=body)).status_code == 401
    r = await client.post(LOGIN, json=body)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"
    assert 1 <= r.json()["error"]["details"]["retry_after_s"] <= 60


# ---- Access token -------------------------------------------------------------------------------


async def test_me_thieu_hoac_sai_token_401(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    user = await make_user()
    settings = api_settings()
    expired = create_access_token(user.id, settings, now=utcnow() - timedelta(minutes=16))
    forged = create_access_token(user.id, api_settings(SECRET_KEY="khoa-khac-hoan-toan-0123456789abcdef"))
    for cookie in (None, "rac", expired, forged):
        client.cookies.clear()
        headers = {"Cookie": f"access_token={cookie}"} if cookie else {}
        r = await client.get(ME, headers=headers)
        assert r.status_code == 401, cookie
        assert r.json()["error"]["code"] == "UNAUTHENTICATED"

    valid = create_access_token(user.id, settings)
    client.cookies.clear()
    assert (await client.get(ME, headers={"Cookie": f"access_token={valid}"})).status_code == 200


async def test_refresh_token_khong_dung_lam_access(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    r = await login(client, await make_user())
    raw = r.cookies["refresh_token"]
    client.cookies.clear()
    assert (await client.get(ME, headers={"Cookie": f"access_token={raw}"})).status_code == 401


async def test_rate_limit_api_theo_nguoi_dung(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    await login_as(client, await make_user())
    api_app.state.rate_limits.api = RateLimiter(3, 60)
    for _ in range(3):
        assert (await client.get(ME)).status_code == 200
    r = await client.get(ME)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"


# ---- Refresh xoay vòng (TC-26) ------------------------------------------------------------------


async def test_tc26_refresh_xoay_vong_token_cu_bi_tu_choi(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    user = await make_user()
    r1 = await login(client, user)
    old = r1.cookies["refresh_token"]

    r2 = await _refresh_with(client, old)
    assert r2.status_code == 200
    assert r2.json()["id"] == str(user.id)
    new = r2.cookies["refresh_token"]
    assert new != old
    assert set(_set_cookies(r2)) == {"access_token", "refresh_token"}

    r3 = await _refresh_with(client, old)
    assert r3.status_code == 401
    assert r3.json()["error"]["code"] == "UNAUTHENTICATED"
    # Trong khoảng tranh chấp (2 tab cùng refresh) không xoá cookie mới, token mới vẫn dùng được
    assert "set-cookie" not in r3.headers
    assert (await _refresh_with(client, new)).status_code == 200


async def test_tc26_dung_lai_token_cu_sau_khoang_an_toan_thu_hoi_ca_ho(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    user = await make_user()
    old = (await login(client, user)).cookies["refresh_token"]
    current = (await _refresh_with(client, old)).cookies["refresh_token"]

    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            text(
                "UPDATE refresh_tokens SET revoked_at = now() - interval '1 minute' WHERE user_id = :u AND revoked_at IS NOT NULL"
            ),
            {"u": user.id},
        )
        await s.commit()
    assert (await _refresh_with(client, old)).status_code == 401
    # Token đang dùng hợp lệ cũng bị thu hồi (nghi lộ token)
    assert (await _refresh_with(client, current)).status_code == 401
    async with api_app.state.db.sessionmaker() as s:
        active = await s.scalars(
            select(RefreshToken).where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        )
        assert active.all() == []


async def test_refresh_thieu_het_han_hoac_la_401(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    client.cookies.clear()
    assert (await client.post(REFRESH)).status_code == 401
    assert (await _refresh_with(client, "khong-co-that")).status_code == 401

    user = await make_user()
    raw = (await login(client, user)).cookies["refresh_token"]
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id)
            .values(expires_at=utcnow() - timedelta(seconds=1))
        )
        await s.commit()
    assert (await _refresh_with(client, raw)).status_code == 401


async def test_refresh_khi_tai_khoan_bi_khoa_401(
    client: httpx.AsyncClient, make_user: UserFactory, api_app: FastAPI
) -> None:
    user = await make_user()
    raw = (await login(client, user)).cookies["refresh_token"]
    async with api_app.state.db.sessionmaker() as s:
        await s.execute(update(User).where(User.id == user.id).values(is_active=False))
        await s.commit()
    assert (await _refresh_with(client, raw)).status_code == 401
    client.cookies.clear()


# ---- Đăng xuất ----------------------------------------------------------------------------------


async def test_dang_xuat_thu_hoi_refresh_va_xoa_cookie(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    r = await login(client, await make_user())
    raw = r.cookies["refresh_token"]
    r = await client.post(LOGOUT)
    assert r.status_code == 204
    cleared = _set_cookies(r)
    assert set(cleared) == {"access_token", "refresh_token"}
    for header in cleared.values():
        assert _cookie_attrs(header)["max-age"] == "0"
    assert (await _refresh_with(client, raw)).status_code == 401


async def test_dang_xuat_khong_can_dang_nhap(client: httpx.AsyncClient) -> None:
    client.cookies.clear()
    assert (await client.post(LOGOUT)).status_code == 204


# ---- CSRF: kiểm Origin (TC-28) -------------------------------------------------------------------


async def test_tc28_post_voi_origin_la_403(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    user = await make_user()
    for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": "http://testserver"}):
        r = await client.post(LOGIN, json={"email": user.email, "password": user.password}, headers=headers)
        assert r.status_code == 403, headers
        assert r.json()["error"]["code"] == "FORBIDDEN"
        assert r.json()["error"]["details"] == {"guard": "ORIGIN_MISMATCH"}


async def test_tc28_post_thieu_origin_la_403(api_app: FastAPI, make_user: UserFactory) -> None:
    user = await make_user()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api_app), base_url=API_ORIGIN) as c:
        r = await c.post(LOGIN, json={"email": user.email, "password": user.password})
        assert r.status_code == 403
        # GET không đổi trạng thái → không cần Origin
        assert (await c.get("/api/v1/health")).status_code == 200


async def test_origin_dev_trong_cors_origins_duoc_phep(migrated_db: None, make_user: UserFactory) -> None:
    from app.main import create_app

    app = create_app(api_settings(CORS_ORIGINS="http://localhost:5173"))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=API_ORIGIN) as c:
            user = await make_user()
            r = await c.post(
                LOGIN,
                json={"email": user.email, "password": user.password},
                headers={"Origin": "http://localhost:5173"},
            )
            assert r.status_code == 200
            assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
            assert r.headers["access-control-allow-credentials"] == "true"
    finally:
        await app.state.db.dispose()
