"""Mật khẩu, token, rate limit, kiểm Origin (docs/10 — Chính sách bảo mật; DEC-027, DEC-054)."""

from __future__ import annotations

import hashlib
import math
import re
import secrets
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import ERROR_SPECS, ErrorCode, error_body

PASSWORD_MIN_LENGTH = 12
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
LOGIN_RATE_PER_MIN = 10  # theo IP
API_RATE_PER_MIN = 300  # theo người dùng
UPLOAD_RATE_PER_HOUR = 30  # tải tài liệu, theo người dùng

ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"
ACCESS_COOKIE_PATH = "/api"
REFRESH_COOKIE_PATH = "/api/v1/auth"  # refresh chỉ gửi kèm các endpoint auth

_JWT_ALG = "HS256"
_ACCESS_TYPE = "access"

# argon2id với tham số mặc định của argon2-cffi (RFC 9106, cấu hình "low memory": 64 MiB, t=3)
_hasher = PasswordHasher()
# Hash giả để so khi email không tồn tại — thời gian phản hồi như nhau, không lộ email nào có thật
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """So mật khẩu; `password_hash=None` vẫn tốn thời gian như thật (chống dò email)."""
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---- Access token (JWT) -------------------------------------------------------------------------


def create_access_token(user_id: uuid.UUID, settings: Settings, now: datetime | None = None) -> str:
    """JWT chỉ mang `sub`; vai trò và trạng thái khoá đọc lại từ DB mỗi request."""
    issued = now or utcnow()
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": _ACCESS_TYPE,
        "iat": issued,
        "exp": issued + timedelta(minutes=settings.ACCESS_TOKEN_TTL_MIN),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=_JWT_ALG)


def decode_access_token(token: str, settings: Settings) -> uuid.UUID | None:
    """Trả user id nếu token hợp lệ và còn hạn; ngược lại None (không ném lỗi)."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[_JWT_ALG],
            options={"require": ["sub", "exp", "iat", "type"]},
        )
        if payload.get("type") != _ACCESS_TYPE:
            return None
        return uuid.UUID(str(payload["sub"]))
    except (jwt.PyJWTError, ValueError):
        return None


# ---- Refresh token ------------------------------------------------------------------------------


def new_refresh_token() -> str:
    """Chuỗi ngẫu nhiên 256 bit; DB chỉ lưu hash (`hash_refresh_token`)."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    # Token đã đủ entropy nên SHA-256 là đủ (không cần hash chậm)
    return hashlib.sha256(token.encode()).hexdigest()


# ---- Rate limit trong bộ nhớ (DEC-054) ----------------------------------------------------------


class RateLimiter:
    """Cửa sổ trượt trong bộ nhớ tiến trình. Một uvicorn worker nên đủ; mất khi khởi động lại."""

    def __init__(self, limit: int, window_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window_s = window_s
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str) -> int | None:
        """Ghi một lượt; trả số giây phải chờ nếu vượt hạn mức, None nếu được phép."""
        now = self._clock()
        q = self._hits.setdefault(key, deque())
        cutoff = now - self.window_s
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= self.limit:
            return max(1, math.ceil(q[0] + self.window_s - now))
        q.append(now)
        if len(self._hits) > 10_000:  # chặn phình bộ nhớ khi bị quét nhiều IP
            self._prune(cutoff)
        return None

    def _prune(self, cutoff: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]:
            del self._hits[k]


# ---- Origin (chống CSRF) ------------------------------------------------------------------------


def allowed_origins(settings: Settings) -> frozenset[str]:
    """`https://DOMAIN` + `CORS_ORIGINS` (dev: Vite ở localhost:5173)."""
    origins: Iterable[str] = [f"https://{settings.DOMAIN}", *settings.CORS_ORIGINS]
    return frozenset(o.rstrip("/").lower() for o in origins)


_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class OriginCheckMiddleware:
    """ASGI: request đổi trạng thái tới `/api/` phải có `Origin` thuộc danh sách cho phép, nếu không → 403.

    Cookie SameSite=Lax đã chặn phần lớn CSRF; kiểm Origin là lớp thứ hai (docs/10, TC-28).
    Thiếu `Origin` cũng bị từ chối — trình duyệt hiện đại luôn gửi header này với POST/PUT/PATCH/DELETE.
    """

    def __init__(self, app: ASGIApp, allowed: frozenset[str]) -> None:
        self.app = app
        self.allowed = allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] in _UNSAFE_METHODS
            and str(scope["path"]).startswith("/api/")
        ):
            origin = Headers(scope=scope).get("origin")
            if origin is None or origin.rstrip("/").lower() not in self.allowed:
                code = ErrorCode.FORBIDDEN
                body = error_body(code, "Nguồn gửi yêu cầu không hợp lệ", {"guard": "ORIGIN_MISMATCH"})
                await JSONResponse(status_code=ERROR_SPECS[code][0], content=body)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class UploadSizeLimitMiddleware:
    """ASGI: từ chối sớm (413) POST tải tài liệu có `Content-Length` vượt giới hạn, trước khi đọc body.

    Giới hạn chính xác theo từng file vẫn kiểm khi ghi (services/documents.py); đây chỉ chặn sớm.
    """

    OVERHEAD = 1024 * 1024  # phần multipart ngoài nội dung file

    def __init__(self, app: ASGIApp, max_file_bytes: int) -> None:
        self.app = app
        self.limit = max_file_bytes + self.OVERHEAD

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] == "POST"
            and re.fullmatch(r"/api/v1/packages/[^/]+/documents", str(scope["path"]))
        ):
            raw = Headers(scope=scope).get("content-length")
            if raw is not None and raw.isdigit() and int(raw) > self.limit:
                code = ErrorCode.FILE_TOO_LARGE
                body = error_body(
                    code, ERROR_SPECS[code][1], {"max_mb": (self.limit - self.OVERHEAD) // 1048576}
                )
                await JSONResponse(status_code=ERROR_SPECS[code][0], content=body)(scope, receive, send)
                return
        await self.app(scope, receive, send)
