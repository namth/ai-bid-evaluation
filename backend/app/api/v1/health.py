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
    # "unknown" cho tới khi có worker_heartbeats (TASK-010)
    worker: Literal["ok", "stale", "unknown"]


def get_db_pinger(request: Request) -> DbPinger:
    return get_database(request).ping


@router.get("/health", response_model=HealthOut)
async def health(response: Response, pinger: DbPinger = Depends(get_db_pinger)) -> HealthOut:  # noqa: B008
    db_ok = await pinger()
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthOut(db="ok" if db_ok else "error", worker="unknown")
