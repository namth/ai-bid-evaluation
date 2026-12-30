"""Tạo tài khoản ADMIN đầu tiên từ BOOTSTRAP_ADMIN_EMAIL/PASSWORD (docs/15 bước 6).

    docker compose exec api python -m app.scripts.bootstrap_admin

Chạy lại an toàn: email đã tồn tại → không đổi gì. Chạy xong thì xoá hai biến khỏi `.env`.
"""

from __future__ import annotations

import asyncio
import sys
from enum import StrEnum

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.db import Database
from app.core.security import PASSWORD_MIN_LENGTH, hash_password
from app.models import User
from app.models.enums import UserRole
from app.services import audit

ADMIN_FULL_NAME = "Quản trị hệ thống"


class Outcome(StrEnum):
    CREATED = "CREATED"
    EXISTS = "EXISTS"


class BootstrapError(Exception):
    pass


async def bootstrap(settings: Settings) -> Outcome:
    email = (settings.BOOTSTRAP_ADMIN_EMAIL or "").strip()
    password = settings.BOOTSTRAP_ADMIN_PASSWORD or ""
    if not email or not password:
        raise BootstrapError("Thiếu BOOTSTRAP_ADMIN_EMAIL hoặc BOOTSTRAP_ADMIN_PASSWORD")
    if len(password) < PASSWORD_MIN_LENGTH:
        raise BootstrapError(f"BOOTSTRAP_ADMIN_PASSWORD phải ≥ {PASSWORD_MIN_LENGTH} ký tự")

    db = Database.from_url(settings.DATABASE_URL)
    try:
        async with db.sessionmaker() as session:
            if await session.scalar(select(User.id).where(User.email == email)):
                return Outcome.EXISTS
            user = User(
                email=email,
                full_name=ADMIN_FULL_NAME,
                role=UserRole.ADMIN,
                password_hash=hash_password(password),
            )
            session.add(user)
            await session.flush()
            await audit.record(
                session,
                actor_id=None,
                action="USER_CREATED",
                entity="users",
                entity_id=user.id,
                after={"email": email, "full_name": ADMIN_FULL_NAME, "role": "ADMIN", "is_active": True},
            )
            await session.commit()
            return Outcome.CREATED
    finally:
        await db.dispose()


def main() -> int:
    try:
        outcome = asyncio.run(bootstrap(get_settings()))
    except BootstrapError as e:
        print(f"Lỗi: {e}", file=sys.stderr)
        return 1
    if outcome is Outcome.CREATED:
        print("Đã tạo tài khoản ADMIN. Hãy xoá BOOTSTRAP_ADMIN_* khỏi .env.")
    else:
        print("Email đã có tài khoản — không thay đổi gì.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
