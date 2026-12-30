"""TASK-004: mật khẩu argon2id, JWT, refresh token, rate limit trong bộ nhớ."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta

import jwt

from app.core.config import Settings
from app.core.security import (
    RateLimiter,
    allowed_origins,
    create_access_token,
    decode_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    utcnow,
    verify_password,
)


def test_hash_argon2id_va_kiem_mat_khau() -> None:
    h = hash_password("mat-khau-thu-nghiem-01")
    assert h.startswith("$argon2id$")
    assert hash_password("mat-khau-thu-nghiem-01") != h  # có salt
    assert verify_password(h, "mat-khau-thu-nghiem-01")
    assert not verify_password(h, "mat-khau-thu-nghiem-02")
    assert not verify_password("khong-phai-hash", "x")
    assert not verify_password(None, "bat-ky")  # email không tồn tại


def test_access_token(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    uid = uuid.uuid4()
    token = create_access_token(uid, settings)
    assert decode_access_token(token, settings) == uid
    # Payload không mang vai trò — vai trò đọc từ DB mỗi request
    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
    assert set(payload) == {"sub", "type", "iat", "exp"}
    assert payload["exp"] - payload["iat"] == settings.ACCESS_TOKEN_TTL_MIN * 60


def test_access_token_het_han_sai_khoa_sai_loai(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    uid = uuid.uuid4()
    expired = create_access_token(uid, settings, now=utcnow() - timedelta(minutes=16))
    assert decode_access_token(expired, settings) is None
    other = make_settings(SECRET_KEY="mot-khoa-hoan-toan-khac-0123456789abcdef")
    assert decode_access_token(create_access_token(uid, other), settings) is None
    wrong_type = jwt.encode(
        {"sub": str(uid), "type": "refresh", "iat": utcnow(), "exp": utcnow() + timedelta(minutes=5)},
        settings.SECRET_KEY,
        algorithm="HS256",
    )
    assert decode_access_token(wrong_type, settings) is None
    none_alg = jwt.encode({"sub": str(uid), "type": "access"}, key=None, algorithm="none")
    assert decode_access_token(none_alg, settings) is None
    assert decode_access_token("rac", settings) is None


def test_refresh_token_ngau_nhien_va_hash() -> None:
    a, b = new_refresh_token(), new_refresh_token()
    assert a != b and len(a) >= 43
    assert hash_refresh_token(a) == hash_refresh_token(a)
    assert hash_refresh_token(a) != a and len(hash_refresh_token(a)) == 64


def test_rate_limiter_cua_so_truot() -> None:
    now = [1000.0]
    rl = RateLimiter(limit=3, window_s=60, clock=lambda: now[0])
    assert [rl.hit("ip") for _ in range(3)] == [None, None, None]
    assert rl.hit("ip") == 60
    assert rl.hit("ip-khac") is None  # tách theo khoá
    now[0] += 30
    assert rl.hit("ip") == 30
    now[0] += 30.5
    assert rl.hit("ip") is None  # lượt đầu đã ra khỏi cửa sổ


def test_allowed_origins(make_settings: Callable[..., Settings]) -> None:
    s = make_settings(DOMAIN="dauthau.example.com", CORS_ORIGINS="http://localhost:5173/")
    assert allowed_origins(s) == frozenset({"https://dauthau.example.com", "http://localhost:5173"})
