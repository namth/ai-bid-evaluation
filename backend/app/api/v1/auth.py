"""/auth: đăng nhập, xoay vòng refresh, đăng xuất, thông tin tôi (docs/07, docs/10, TC-26, TC-28)."""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import case, delete, select, update

from app.core.config import Settings
from app.core.deps import CurrentUser, RateLimitsDep, SessionDep, SettingsDep, client_ip, rate_limited
from app.core.errors import AppError, ErrorCode
from app.core.security import (
    ACCESS_COOKIE,
    ACCESS_COOKIE_PATH,
    LOCKOUT_MINUTES,
    MAX_FAILED_LOGINS,
    REFRESH_COOKIE,
    REFRESH_COOKIE_PATH,
    create_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    password_needs_rehash,
    utcnow,
    verify_password,
)
from app.models import RefreshToken, User
from app.schemas.users import LoginIn, MeOut

router = APIRouter(prefix="/auth", tags=["auth"])

LOCKED_MESSAGE = "Tài khoản tạm khoá do đăng nhập sai nhiều lần"
# Hai tab cùng refresh một lúc: request đến sau thấy token vừa bị thu hồi. Trong khoảng này coi là
# tranh chấp vô hại (401, không đụng cookie mới); quá khoảng này là dùng lại token cũ → thu hồi cả họ.
REFRESH_REUSE_GRACE_S = 10


def _seconds_until(t: datetime, now: datetime) -> int:
    return max(1, math.ceil((t - now).total_seconds()))


def _set_cookie(response: Response, key: str, value: str, path: str, max_age: int) -> None:
    response.set_cookie(key, value, max_age=max_age, path=path, secure=True, httponly=True, samesite="lax")


def _clear_cookies(response: Response) -> None:
    for key, path in ((ACCESS_COOKIE, ACCESS_COOKIE_PATH), (REFRESH_COOKIE, REFRESH_COOKIE_PATH)):
        response.delete_cookie(key, path=path, secure=True, httponly=True, samesite="lax")


async def _issue_tokens(
    session: SessionDep, response: Response, user_id: uuid.UUID, settings: Settings, now: datetime
) -> None:
    raw = new_refresh_token()
    session.add(
        RefreshToken(
            user_id=user_id,
            token_hash=hash_refresh_token(raw),
            expires_at=now + timedelta(days=settings.REFRESH_TOKEN_TTL_DAYS),
        )
    )
    _set_cookie(
        response,
        ACCESS_COOKIE,
        create_access_token(user_id, settings, now),
        ACCESS_COOKIE_PATH,
        settings.ACCESS_TOKEN_TTL_MIN * 60,
    )
    _set_cookie(response, REFRESH_COOKIE, raw, REFRESH_COOKIE_PATH, settings.REFRESH_TOKEN_TTL_DAYS * 86400)


async def _revoke_all(session: SessionDep, user_id: uuid.UUID, now: datetime) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


@router.post("/login", response_model=MeOut)
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    limits: RateLimitsDep,
) -> User:
    retry = limits.login.hit(client_ip(request) or "unknown")
    if retry is not None:
        raise rate_limited(retry)

    now = utcnow()
    user = await session.scalar(select(User).where(User.email == body.email.strip()))
    if user is not None and user.locked_until is not None and user.locked_until > now:
        raise rate_limited(_seconds_until(user.locked_until, now), LOCKED_MESSAGE)

    if not verify_password(user.password_hash if user else None, body.password):
        if user is not None:
            # Tăng bộ đếm nguyên tử; lần sai thứ MAX_FAILED_LOGINS → khoá LOCKOUT_MINUTES, đếm lại từ 0
            reached = User.failed_logins + 1 >= MAX_FAILED_LOGINS
            locked_until = await session.scalar(
                update(User)
                .where(User.id == user.id)
                .values(
                    failed_logins=case((reached, 0), else_=User.failed_logins + 1),
                    locked_until=case(
                        (reached, now + timedelta(minutes=LOCKOUT_MINUTES)), else_=User.locked_until
                    ),
                )
                .returning(User.locked_until)
            )
            await session.commit()
            if locked_until is not None and locked_until > now:
                raise rate_limited(_seconds_until(locked_until, now), LOCKED_MESSAGE)
        raise AppError(ErrorCode.INVALID_CREDENTIALS)
    if not user or not user.is_active:
        raise AppError(ErrorCode.INVALID_CREDENTIALS)

    user.failed_logins = 0
    user.locked_until = None
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    # Dọn refresh hết hạn của người này; token đã thu hồi còn hạn được giữ để phát hiện dùng lại
    await session.execute(
        delete(RefreshToken).where(RefreshToken.user_id == user.id, RefreshToken.expires_at <= now)
    )
    await _issue_tokens(session, response, user.id, settings, now)
    await session.commit()
    return user


@router.post("/refresh", response_model=MeOut)
async def refresh(request: Request, response: Response, session: SessionDep, settings: SettingsDep) -> User:
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise AppError(ErrorCode.UNAUTHENTICATED)
    now = utcnow()
    token = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw)).with_for_update()
    )
    if token is None or token.expires_at <= now:
        raise AppError(ErrorCode.UNAUTHENTICATED)
    if token.revoked_at is not None:
        if (now - token.revoked_at).total_seconds() > REFRESH_REUSE_GRACE_S:
            # Token cũ bị dùng lại → có thể đã lộ: thu hồi mọi phiên của người dùng
            await _revoke_all(session, token.user_id, now)
            await session.commit()
        raise AppError(ErrorCode.UNAUTHENTICATED)

    user = await session.get(User, token.user_id)
    if user is None or not user.is_active:
        raise AppError(ErrorCode.UNAUTHENTICATED)
    token.revoked_at = now
    await _issue_tokens(session, response, user.id, settings, now)
    await session.commit()
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, session: SessionDep) -> Response:
    """Thu hồi refresh hiện tại và xoá cookie. Không đòi access còn hạn để luôn đăng xuất được."""
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.token_hash == hash_refresh_token(raw), RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        await session.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_cookies(response)
    return response


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser) -> User:
    return user
