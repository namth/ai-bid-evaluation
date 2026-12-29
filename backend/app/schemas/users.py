"""Schema người dùng và đăng nhập (docs/07 — /auth, /users)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.core.security import PASSWORD_MIN_LENGTH
from app.models.enums import UserRole

# Kiểm hình thức tối thiểu: email nội bộ có thể dùng tên miền .local nên không dùng email-validator
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _check_email(v: str) -> str:
    v = v.strip()
    if not _EMAIL_RE.fullmatch(v):
        raise ValueError("Email không hợp lệ")
    return v


def _check_name(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("Họ tên không được để trống")
    return v


def _check_password(v: str) -> str:
    if len(v) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Mật khẩu phải có ít nhất {PASSWORD_MIN_LENGTH} ký tự")
    return v


Email = Annotated[str, Field(max_length=254), AfterValidator(_check_email)]
NewPassword = Annotated[str, Field(max_length=256), AfterValidator(_check_password)]
FullName = Annotated[str, Field(max_length=255), AfterValidator(_check_name)]


class LoginIn(BaseModel):
    # Không kiểm định dạng email ở đây: sai gì cũng trả lỗi chung INVALID_CREDENTIALS
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class MeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole


class UserOut(MeOut):
    is_active: bool
    locked_until: datetime | None
    created_at: datetime


class UserList(BaseModel):
    items: list[UserOut]


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")  # không strip toàn cục: mật khẩu giữ nguyên khoảng trắng

    email: Email
    full_name: FullName
    role: UserRole
    password: NewPassword


class UserUpdate(BaseModel):
    """PATCH /users/{id}: trường nào không gửi thì giữ nguyên."""

    model_config = ConfigDict(extra="forbid")  # không strip toàn cục: mật khẩu giữ nguyên khoảng trắng

    full_name: FullName | None = None
    role: UserRole | None = None
    is_active: bool | None = None  # khoá/mở; mở cũng xoá khoá đăng nhập tạm thời
    password: NewPassword | None = None  # đặt lại mật khẩu


class AuditLogOut(BaseModel):
    id: int
    actor_id: uuid.UUID | None
    actor_email: str | None = None
    action: str
    entity: str
    entity_id: uuid.UUID | None
    before: dict[str, object] | None
    after: dict[str, object] | None
    ip: str | None
    created_at: datetime


class AuditLogList(BaseModel):
    items: list[AuditLogOut]
    total: int
    page: int
    page_size: int
