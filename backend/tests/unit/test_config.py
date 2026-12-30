"""TASK-001: core/config.py đọc toàn bộ biến docs/10."""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from tests.conftest import DOCS

MakeSettings = Callable[..., Settings]


def _env_example() -> dict[str, str]:
    text = (DOCS / "10-env-and-security.md").read_text(encoding="utf-8")
    block = re.search(r"```dotenv\n(.*?)```", text, re.S)
    assert block, "docs/10 phải có khối ```dotenv"
    values: dict[str, str] = {}
    for raw in block.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        # bỏ chú thích cuối dòng (sau ≥ 2 khoảng trắng + #)
        value = re.split(r"\s{2,}#", value, maxsplit=1)[0].strip()
        values[key.strip()] = value
    return values


def test_settings_khop_dung_bien_docs10() -> None:
    assert set(_env_example()) == set(Settings.model_fields)


def test_mac_dinh_khop_docs10() -> None:
    example = _env_example()
    for name, field in Settings.model_fields.items():
        if field.is_required() or field.default is None or isinstance(field.default, str):
            continue
        if isinstance(field.default, bool):
            assert str(field.default).lower() == example[name].lower(), name
        elif isinstance(field.default, int):
            assert field.default == int(example[name]), name


def test_doc_duoc_gia_tri_docs10(make_settings: MakeSettings) -> None:
    example = {k: v for k, v in _env_example().items() if k != "LLM_EXTRA_BODY_JSON"}
    s = make_settings(**example)
    assert s.APP_ENV == "development"
    assert s.CORS_ORIGINS == ["http://localhost:5173"]
    assert s.LLM_CONCURRENCY == 4 and s.HEAVY_CONCURRENCY == 1
    assert s.EMBEDDING_BASE_URL is None
    assert s.embedding_base_url == s.LLM_BASE_URL
    assert s.max_upload_bytes == 200 * 1024 * 1024


def test_thieu_bien_bat_buoc(make_settings: MakeSettings) -> None:
    with pytest.raises(ValidationError) as exc:
        make_settings(DATABASE_URL=None)
    assert "DATABASE_URL" in str(exc.value)


def test_cors_tach_dau_phay(make_settings: MakeSettings) -> None:
    s = make_settings(CORS_ORIGINS="https://a.vn, https://b.vn ,")
    assert s.CORS_ORIGINS == ["https://a.vn", "https://b.vn"]


def test_extra_body_json(make_settings: MakeSettings) -> None:
    assert make_settings(LLM_EXTRA_BODY_JSON="").LLM_EXTRA_BODY_JSON == {}
    s = make_settings(LLM_EXTRA_BODY_JSON='{"provider": {"zdr": true}}')
    assert s.LLM_EXTRA_BODY_JSON == {"provider": {"zdr": True}}
    with pytest.raises(ValidationError, match="không phải JSON hợp lệ"):
        make_settings(LLM_EXTRA_BODY_JSON="{zdr: true")
    with pytest.raises(ValidationError, match="object JSON"):
        make_settings(LLM_EXTRA_BODY_JSON="[1, 2]")


def test_embedding_rieng(make_settings: MakeSettings) -> None:
    s = make_settings(EMBEDDING_BASE_URL="http://emb.local/v1", EMBEDDING_API_KEY="k2")
    assert s.embedding_base_url == "http://emb.local/v1"
    assert s.embedding_api_key == "k2"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"SECRET_KEY": "change-me-64-random-chars-xxxxxxxxxxxxxxxx"}, "SECRET_KEY"),
        ({"SECRET_KEY": "short-but-sixteen!!"}, "SECRET_KEY"),
        ({"PII_REDACTION": "false"}, "PII_REDACTION"),
        ({"BOOTSTRAP_ADMIN_PASSWORD": "ngan"}, "BOOTSTRAP_ADMIN_PASSWORD"),
        ({"MIGRATION_DATABASE_URL": "postgresql+asyncpg://dauthau_app:x@db/d"}, "MIGRATION_DATABASE_URL"),
    ],
)
def test_chan_cau_hinh_yeu_o_production(
    make_settings: MakeSettings, overrides: dict[str, str | None], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        make_settings(**{**PROD, **overrides})


PROD: dict[str, str | None] = {
    "APP_ENV": "production",
    "SECRET_KEY": "x" * 48,
    "DATABASE_URL": "postgresql+asyncpg://dauthau_app:x@db/dauthau",
    "MIGRATION_DATABASE_URL": "postgresql+asyncpg://dauthau:y@db/dauthau",
}


def test_production_hop_le(make_settings: MakeSettings) -> None:
    s = make_settings(**PROD)
    assert s.PII_REDACTION is True
    assert s.migration_database_url.startswith("postgresql+asyncpg://dauthau:")


def test_worker_production_khong_can_url_chu_so_huu(make_settings: MakeSettings) -> None:
    s = make_settings(**{**PROD, "MIGRATION_DATABASE_URL": ""})
    assert s.migration_database_url == s.DATABASE_URL


def test_migration_url_mac_dinh_dung_database_url(make_settings: MakeSettings) -> None:
    s = make_settings()
    assert s.MIGRATION_DATABASE_URL is None
    assert s.migration_database_url == s.DATABASE_URL


def test_gia_tri_ngoai_mien(make_settings: MakeSettings) -> None:
    with pytest.raises(ValidationError):
        make_settings(LLM_CONCURRENCY="0")
    with pytest.raises(ValidationError):
        make_settings(APP_ENV="staging")
