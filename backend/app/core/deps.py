"""Dependency dùng chung: settings, session, người dùng hiện tại, RBAC (docs/09).

`get_package_scoped` (phạm vi gói, BR-18) thêm ở TASK-005.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_session
from app.core.errors import AppError, ErrorCode
from app.core.security import (
    ACCESS_COOKIE,
    API_RATE_PER_MIN,
    LOGIN_RATE_PER_MIN,
    RateLimiter,
    decode_access_token,
)
from app.models import User
from app.models.enums import UserRole


@dataclass
class RateLimits:
    """Bộ đếm trong bộ nhớ của một app (DEC-054); upload 30/giờ thêm ở TASK-008."""

    login: RateLimiter = field(default_factory=lambda: RateLimiter(LOGIN_RATE_PER_MIN, 60))
    api: RateLimiter = field(default_factory=lambda: RateLimiter(API_RATE_PER_MIN, 60))


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_rate_limits(request: Request) -> RateLimits:
    limits: RateLimits = request.app.state.rate_limits
    return limits


def client_ip(request: Request) -> str | None:
    """IP thật của client — uvicorn `--proxy-headers` đã lấy từ X-Forwarded-For do Caddy đặt.

    Trả None nếu không phải địa chỉ IP (cột `audit_logs.ip` kiểu INET).
    """
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
RateLimitsDep = Annotated[RateLimits, Depends(get_rate_limits)]


def rate_limited(retry_after_s: int, message: str | None = None) -> AppError:
    return AppError(ErrorCode.RATE_LIMITED, message, details={"retry_after_s": retry_after_s})


async def get_current_user(
    request: Request, session: SessionDep, settings: SettingsDep, limits: RateLimitsDep
) -> User:
    """Đọc cookie access, nạp lại user từ DB mỗi request (đổi vai trò/khoá có hiệu lực ngay)."""
    token = request.cookies.get(ACCESS_COOKIE)
    user_id = decode_access_token(token, settings) if token else None
    user = await session.get(User, user_id) if user_id else None
    if user is None or not user.is_active:
        raise AppError(ErrorCode.UNAUTHENTICATED)
    retry = limits.api.hit(str(user.id))
    if retry is not None:
        raise rate_limited(retry)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: UserRole) -> Callable[[User], Awaitable[User]]:
    """Dependency: người dùng hiện tại phải thuộc một trong `roles`, nếu không → 403 FORBIDDEN."""
    allowed = frozenset(roles)

    async def _check(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise AppError(ErrorCode.FORBIDDEN)
        return user

    return _check


AdminUser = Annotated[User, Depends(require_role(UserRole.ADMIN))]
