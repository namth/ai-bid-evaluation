"""Cấu hình ứng dụng đọc từ biến môi trường (docs/10).

Mọi biến trong `.env.example` của docs/10 phải có trường tương ứng ở đây và ngược lại
(kiểm bằng tests/unit/test_config.py).
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url

_WEAK_SECRET_PREFIX = "change-me"  # noqa: S105 — giá trị giả trong .env.example


def _db_user(url: str) -> str | None:
    return make_url(url).username


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=True)

    # Chung
    APP_ENV: Literal["development", "test", "production"] = "development"
    DOMAIN: str = "localhost"
    ACME_EMAIL: str = ""
    SECRET_KEY: str = Field(min_length=16)
    ACCESS_TOKEN_TTL_MIN: int = Field(default=15, gt=0)
    REFRESH_TOKEN_TTL_DAYS: int = Field(default=7, gt=0)
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # DB (đồng thời là hàng đợi — DEC-054)
    DATABASE_URL: str
    # Role chủ sở hữu, chỉ dùng cho Alembic (DEC-061); trống = dùng DATABASE_URL (chỉ dev)
    MIGRATION_DATABASE_URL: str | None = None

    # LLM (OpenAI-compatible) — DEC-003
    LLM_BASE_URL: str
    LLM_API_KEY: str
    LLM_MODEL: str
    LLM_TIMEOUT_S: int = Field(default=120, gt=0)
    LLM_EXTRA_BODY_JSON: Annotated[dict[str, Any], NoDecode] = Field(default_factory=dict)
    PII_REDACTION: bool = True
    VISION_MODEL: str
    EMBEDDING_BASE_URL: str | None = None
    EMBEDDING_API_KEY: str | None = None
    EMBEDDING_MODEL: str = "bge-m3"
    EMBEDDING_DIM: int = Field(default=1024, gt=0)

    # Pipeline (DEC-055)
    HEAVY_CONCURRENCY: int = Field(default=1, ge=1)
    LLM_CONCURRENCY: int = Field(default=4, ge=1)
    STEP_STALE_MIN: int = Field(default=10, ge=1)
    PDF_BATCH_PAGES: int = Field(default=8, ge=1, le=50)
    OCR_DPI: int = Field(default=150, ge=72, le=400)
    EMBED_BATCH_SIZE: int = Field(default=16, ge=1)
    RETRIEVAL_TOP_K: int = Field(default=8, ge=1)
    EVAL_CONTEXT_MAX_CHARS: int = Field(default=24000, ge=1000)
    AGENT_MAX_STEPS: int = Field(default=12, ge=1)
    SOFFICE_TIMEOUT_S: int = Field(default=180, gt=0)

    # Lưu trữ
    UPLOAD_DIR: str = "/data/uploads"
    EXPORT_DIR: str = "/data/exports"
    MAX_UPLOAD_MB: int = Field(default=200, gt=0)
    DISK_MIN_FREE_GB: int = Field(default=5, ge=0)

    # Seed admin lần đầu
    BOOTSTRAP_ADMIN_EMAIL: str | None = None
    BOOTSTRAP_ADMIN_PASSWORD: str | None = None

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("LLM_EXTRA_BODY_JSON", mode="before")
    @classmethod
    def _parse_extra_body(cls, v: object) -> object:
        if v is None or (isinstance(v, str) and not v.strip()):
            return {}
        if isinstance(v, str):
            try:
                parsed = json.loads(v)
            except json.JSONDecodeError as e:
                raise ValueError(f"LLM_EXTRA_BODY_JSON không phải JSON hợp lệ: {e.msg}") from e
            if not isinstance(parsed, dict):
                raise ValueError("LLM_EXTRA_BODY_JSON phải là một object JSON")
            return parsed
        return v

    @field_validator(
        "MIGRATION_DATABASE_URL",
        "EMBEDDING_BASE_URL",
        "EMBEDDING_API_KEY",
        "BOOTSTRAP_ADMIN_EMAIL",
        "BOOTSTRAP_ADMIN_PASSWORD",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        if self.APP_ENV != "production":
            return self
        if self.SECRET_KEY.startswith(_WEAK_SECRET_PREFIX) or len(self.SECRET_KEY) < 32:
            raise ValueError("SECRET_KEY production phải ngẫu nhiên, ≥ 32 ký tự")
        if not self.PII_REDACTION:
            raise ValueError("Production bắt buộc PII_REDACTION=true (DEC-057)")
        # Worker cố ý không có URL chủ sở hữu (DEC-061); thiếu thì Alembic dùng role ứng dụng, bị từ chối DDL.
        mig = self.MIGRATION_DATABASE_URL
        if mig and _db_user(mig) == _db_user(self.DATABASE_URL):
            raise ValueError("Production cần MIGRATION_DATABASE_URL dùng role khác DATABASE_URL (DEC-061)")
        if self.BOOTSTRAP_ADMIN_PASSWORD and len(self.BOOTSTRAP_ADMIN_PASSWORD) < 12:
            raise ValueError("BOOTSTRAP_ADMIN_PASSWORD phải ≥ 12 ký tự")
        return self

    @property
    def embedding_base_url(self) -> str:
        """URL embedding thực dùng; mặc định dùng chung LLM (docs/05)."""
        return self.EMBEDDING_BASE_URL or self.LLM_BASE_URL

    @property
    def embedding_api_key(self) -> str:
        return self.EMBEDDING_API_KEY or self.LLM_API_KEY

    @property
    def migration_database_url(self) -> str:
        return self.MIGRATION_DATABASE_URL or self.DATABASE_URL

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # giá trị bắt buộc đến từ env
