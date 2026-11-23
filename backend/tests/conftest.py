from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS = REPO_ROOT / "docs"

BASE_ENV: dict[str, str] = {
    "APP_ENV": "test",
    "SECRET_KEY": "test-secret-key-0123456789abcdef",
    "DATABASE_URL": "postgresql+asyncpg://dauthau:test@localhost:55432/dauthau_test",
    "LLM_BASE_URL": "http://fake-llm.local/v1",
    "LLM_API_KEY": "fake",
    "LLM_MODEL": "fake-model",
    "VISION_MODEL": "fake-vision",
}


@pytest.fixture
def make_settings(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Settings]:
    """Tạo Settings từ env sạch: BASE_ENV + overrides (giá trị None = bỏ biến)."""

    def _make(**overrides: str | None) -> Settings:
        for name in Settings.model_fields:
            monkeypatch.delenv(name, raising=False)
        env = {**BASE_ENV, **overrides}
        for k, v in env.items():
            if v is not None:
                monkeypatch.setenv(k, v)
        get_settings.cache_clear()
        return Settings()  # type: ignore[call-arg]

    return _make
