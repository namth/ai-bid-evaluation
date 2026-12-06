"""Dependency dùng chung: settings, session, người dùng hiện tại, RBAC (docs/09).

`get_package_scoped` (phạm vi gói, BR-18): CHUYEN_VIEN ngoài phân công → 404 như gói không tồn tại.
"""

from __future__ import annotations

import ipaddress
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_session
from app.core.errors import AppError, ErrorCode
from app.core.security import (
    ACCESS_COOKIE,
    API_RATE_PER_MIN,
    LOGIN_RATE_PER_MIN,
    UPLOAD_RATE_PER_HOUR,
    RateLimiter,
    decode_access_token,
)
from app.models import Document, Package, PackageAssignment, User
from app.models.enums import DocumentKind, UserRole


@dataclass
class RateLimits:
    """Bộ đếm trong bộ nhớ của một app (DEC-054); upload 30/giờ/người dùng."""

    login: RateLimiter = field(default_factory=lambda: RateLimiter(LOGIN_RATE_PER_MIN, 60))
    api: RateLimiter = field(default_factory=lambda: RateLimiter(API_RATE_PER_MIN, 60))
    upload: RateLimiter = field(default_factory=lambda: RateLimiter(UPLOAD_RATE_PER_HOUR, 3600))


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


async def get_package_scoped(package_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Package:
    """Nạp gói theo phạm vi dữ liệu (BR-18, INV-8): ngoài phạm vi → 404 `PACKAGE_NOT_FOUND`."""
    package = await session.get(Package, package_id)
    if package is None:
        raise AppError(ErrorCode.PACKAGE_NOT_FOUND)
    if user.role is UserRole.CHUYEN_VIEN:
        assigned = await session.scalar(
            select(PackageAssignment.user_id).where(
                PackageAssignment.package_id == package_id, PackageAssignment.user_id == user.id
            )
        )
        if assigned is None:
            raise AppError(ErrorCode.PACKAGE_NOT_FOUND)
    return package


ScopedPackage = Annotated[Package, Depends(get_package_scoped)]


async def get_package_for_write(package: ScopedPackage, user: CurrentUser) -> Package:
    """Như `get_package_scoped` nhưng LANH_DAO (chỉ xem) → 403; CV ngoài phạm vi vẫn 404 trước."""
    if user.role is UserRole.LANH_DAO:
        raise AppError(ErrorCode.FORBIDDEN)
    return package


WritablePackage = Annotated[Package, Depends(get_package_for_write)]


async def get_document_scoped(document_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Document:
    """Tài liệu theo phạm vi (INV-8): tài liệu KB mọi vai trò xem được; còn lại theo phạm vi gói → 404."""
    doc = await session.get(Document, document_id)
    if doc is None:
        raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy tài liệu")
    if doc.kind is DocumentKind.KB:
        return doc
    try:
        await get_package_scoped(doc.package_id, user, session)  # type: ignore[arg-type]
    except AppError as e:
        if e.code is ErrorCode.PACKAGE_NOT_FOUND:
            raise AppError(ErrorCode.NOT_FOUND, "Không tìm thấy tài liệu") from None
        raise
    return doc


ScopedDocument = Annotated[Document, Depends(get_document_scoped)]
