"""GET /api/v1/health — kiểm tra DB và worker (docs/07)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel

from app.core.db import get_database

router = APIRouter(tags=["health"])

DbPinger = Callable[[], Awaitable[bool]]


class HealthOut(BaseModel):
    db: Literal["ok", "error"]
    # ok = có worker báo cáo trong 60 s; stale = có bản ghi nhưng cũ; unknown = chưa có/không đọc được
    worker: Literal["ok", "stale", "unknown"]


def get_db_pinger(request: Request) -> DbPinger:
    return get_database(request).ping


@router.get("/health", response_model=HealthOut)
async def health(
    request: Request,
    response: Response,
    pinger: DbPinger = Depends(get_db_pinger),  # noqa: B008
) -> HealthOut:
    db_ok = await pinger()
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthOut(db="error", worker="unknown")
    return HealthOut(db="ok", worker=await get_database(request).worker_status())
