"""/users: Admin tạo, liệt kê, đổi vai trò, khoá/mở, đặt lại mật khẩu (docs/07, SCR-11)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.deps import AdminUser, SessionDep, client_ip
from app.core.errors import AppError, ErrorCode
from app.core.security import hash_password, utcnow
from app.models import RefreshToken, User
from app.models.enums import UserRole
from app.schemas.users import UserCreate, UserList, UserOut, UserUpdate
from app.services import audit

router = APIRouter(prefix="/users", tags=["users"])

_DUPLICATE_EMAIL = AppError(ErrorCode.DUPLICATE, details={"email": ["Email đã tồn tại"]})


def _snapshot(user: User) -> dict[str, Any]:
    """Trường đưa vào audit — không bao giờ có password_hash."""
    return {
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.value,
        "is_active": user.is_active,
    }


@router.get("", response_model=UserList)
async def list_users(_: AdminUser, session: SessionDep) -> UserList:
    users = (await session.scalars(select(User).order_by(User.created_at, User.email))).all()
    return UserList(items=[UserOut.model_validate(u) for u in users])


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, admin: AdminUser, session: SessionDep, request: Request) -> User:
    if await session.scalar(select(User.id).where(User.email == body.email)):
        raise _DUPLICATE_EMAIL
    user = User(
        email=body.email,
        full_name=body.full_name,
        role=body.role,
        password_hash=hash_password(body.password),
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as e:  # tranh chấp hai request cùng email
        raise _DUPLICATE_EMAIL from e
    await session.refresh(user)
    await audit.record(
        session,
        actor_id=admin.id,
        action="USER_CREATED",
        entity="users",
        entity_id=user.id,
        after=_snapshot(user),
        ip=client_ip(request),
    )
    await session.commit()
    return user


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, admin: AdminUser, session: SessionDep, request: Request
) -> User:
    user = await session.get(User, user_id, with_for_update=True)
    if user is None:
        raise AppError(ErrorCode.NOT_FOUND)
    if user.id == admin.id and (
        (body.role is not None and body.role != UserRole.ADMIN) or body.is_active is False
    ):
        # Tránh Admin tự khoá mình / tự hạ quyền rồi không còn ai quản trị
        raise AppError(
            ErrorCode.INVALID_STATE,
            "Không thể tự khoá hoặc tự bỏ quyền quản trị của chính mình",
            {"guard": "SELF_LOCKOUT"},
        )

    before = _snapshot(user)
    revoke_sessions = False
    if body.full_name is not None:
        user.full_name = body.full_name
    if body.role is not None and body.role != user.role:
        user.role = body.role
        revoke_sessions = True
    if body.is_active is not None:
        if not body.is_active and user.is_active:
            revoke_sessions = True
        user.is_active = body.is_active
        if body.is_active:  # mở khoá cũng xoá khoá đăng nhập tạm thời
            user.failed_logins = 0
            user.locked_until = None
    if body.password is not None:
        user.password_hash = hash_password(body.password)
        revoke_sessions = True

    if revoke_sessions:
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
    after = _snapshot(user)
    if body.password is not None:
        after["password_reset"] = True
    await session.flush()
    await audit.record(
        session,
        actor_id=admin.id,
        action="USER_UPDATED",
        entity="users",
        entity_id=user.id,
        before=before,
        after=after,
        ip=client_ip(request),
    )
    await session.commit()
    await session.refresh(user)
    return user
