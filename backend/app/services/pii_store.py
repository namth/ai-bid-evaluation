"""`TokenStore` lưu trong bảng `pii_tokens` (docs/06): token ổn định theo gói, chỉ backend đọc."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import PiiToken
from app.models.enums import PiiKind
from app.services.pii import format_token

_MAX_ATTEMPTS = 10


class DbTokenStore:
    """Mỗi thao tác dùng session riêng và commit ngay, để token còn nguyên dù bước gọi LLM bị rollback."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], package_id: uuid.UUID) -> None:
        self._sm = sessionmaker
        self._package_id = package_id
        self._cache: dict[tuple[PiiKind, str], str] = {}
        self._reverse: dict[str, str] = {}

    async def token_for(self, kind: PiiKind, value: str) -> str:
        cached = self._cache.get((kind, value))
        if cached:
            return cached
        async with self._sm() as s:
            for _ in range(_MAX_ATTEMPTS):
                existing = await s.scalar(
                    select(PiiToken.token).where(
                        PiiToken.package_id == self._package_id,
                        PiiToken.kind == kind,
                        PiiToken.value == value,
                    )
                )
                if existing:
                    return self._remember(kind, value, existing)
                n = (
                    await s.scalar(
                        select(func.count(PiiToken.id)).where(
                            PiiToken.package_id == self._package_id, PiiToken.kind == kind
                        )
                    )
                    or 0
                ) + 1
                token = format_token(kind, n)
                # Tranh chấp (cùng giá trị hoặc cùng số thứ tự) → không chèn, vòng sau đọc lại
                await s.execute(
                    insert(PiiToken)
                    .values(package_id=self._package_id, token=token, kind=kind, value=value)
                    .on_conflict_do_nothing()
                )
                await s.commit()
        raise RuntimeError("Không tạo được token PII sau nhiều lần thử")

    def _remember(self, kind: PiiKind, value: str, token: str) -> str:
        self._cache[(kind, value)] = token
        self._reverse[token] = value
        return token

    async def value_of(self, token: str) -> str | None:
        if token in self._reverse:
            return self._reverse[token]
        async with self._sm() as s:
            row = (
                await s.execute(
                    select(PiiToken.kind, PiiToken.value).where(
                        PiiToken.package_id == self._package_id, PiiToken.token == token
                    )
                )
            ).first()
        if row is None:
            return None
        self._reverse[token] = row.value
        return str(row.value)
