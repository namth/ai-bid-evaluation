"""Điểm vào FastAPI: `uvicorn --factory app.main:create_app` (không tạo app lúc import)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_router
from app.core.config import Settings, get_settings
from app.core.db import Database
from app.core.deps import RateLimits
from app.core.errors import register_error_handlers
from app.core.security import OriginCheckMiddleware, UploadSizeLimitMiddleware, allowed_origins


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    await app.state.db.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="dauthau API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs" if settings.APP_ENV != "production" else None,
        redoc_url=None,
        lifespan=_lifespan,
    )
    app.state.settings = settings
    app.state.db = Database.from_url(settings.DATABASE_URL)
    app.state.rate_limits = RateLimits()

    # Thêm sau = bọc ngoài: CORS (preflight) → kiểm Origin (CSRF) → router
    app.add_middleware(OriginCheckMiddleware, allowed=allowed_origins(settings))
    app.add_middleware(UploadSizeLimitMiddleware, max_file_bytes=settings.max_upload_bytes)
    if settings.CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.CORS_ORIGINS,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Content-Type"],
        )
    register_error_handlers(app)
    app.include_router(api_router)
    return app
