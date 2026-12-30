"""TASK-002: compose khớp docs/05 + docs/10 — TC-31 (DEC-004, DEC-032, DEC-054, DEC-058)."""

from __future__ import annotations

import re
from typing import Any

import pytest
import yaml

from tests.conftest import DOCS, REPO_ROOT

DEPLOY = REPO_ROOT / "deploy"
EXPECTED_SERVICES = {"caddy", "api", "worker", "postgres"}
MAX_TOTAL_BYTES = 3.1e9  # TC-31: tổng ≤ 3.1 GB trên VPS 4GB
_UNITS = {"k": 1024, "m": 1024**2, "g": 1024**3}


def _bytes(limit: str | int) -> int:
    if isinstance(limit, int):
        return limit
    m = re.fullmatch(r"(\d+)([kmg])b?", str(limit).strip().lower())
    assert m, f"mem_limit không đọc được: {limit!r}"
    return int(m[1]) * _UNITS[m[2]]


def _compose(name: str) -> dict[str, Any]:
    data = yaml.safe_load((DEPLOY / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


@pytest.fixture(scope="module")
def services() -> dict[str, dict[str, Any]]:
    svcs = _compose("docker-compose.yml")["services"]
    assert isinstance(svcs, dict)
    return svcs


def test_dung_bon_service(services: dict[str, dict[str, Any]]) -> None:
    assert set(services) == EXPECTED_SERVICES
    assert not {"redis", "web", "frontend"} & set(services)  # DEC-054, DEC-058


def test_moi_service_co_mem_limit_va_tong_trong_ngan_sach(services: dict[str, dict[str, Any]]) -> None:
    for name, svc in services.items():
        assert "mem_limit" in svc, f"{name} thiếu mem_limit"
    total = sum(_bytes(svc["mem_limit"]) for svc in services.values())
    assert total <= MAX_TOTAL_BYTES


def test_mem_limit_khop_docs05(services: dict[str, dict[str, Any]]) -> None:
    text = (DOCS / "05-architecture.md").read_text(encoding="utf-8")
    documented = dict(re.findall(r"^\| (caddy|api|worker|postgres) \|[^|]*\| (\d+[mg]) \|", text, re.M))
    assert set(documented) == EXPECTED_SERVICES
    for name, limit in documented.items():
        assert _bytes(services[name]["mem_limit"]) == _bytes(limit), name


def test_chi_caddy_publish_cong(services: dict[str, dict[str, Any]]) -> None:
    published = {name for name, svc in services.items() if svc.get("ports")}
    assert published == {"caddy"}  # DEC-032
    assert {p.split(":")[0] for p in services["caddy"]["ports"]} == {"80", "443"}


def test_postgres_cau_hinh_bo_nho(services: dict[str, dict[str, Any]]) -> None:
    pg = services["postgres"]
    assert pg["image"].startswith("pgvector/pgvector:pg16")
    cmd = " ".join(pg["command"])
    for opt in ("shared_buffers=192MB", "work_mem=8MB", "maintenance_work_mem=128MB"):
        assert opt in cmd


def test_api_va_worker_dung_dung_target(services: dict[str, dict[str, Any]]) -> None:
    assert services["api"]["build"]["target"] == "api"
    assert services["worker"]["build"]["target"] == "worker"
    dockerfile = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    stages = re.split(r"^FROM ", dockerfile, flags=re.M)
    api_stage = next(s for s in stages if re.match(r"\S+ AS api\b", s))
    worker_stage = next(s for s in stages if re.match(r"\S+ AS worker\b", s))
    assert "libreoffice" not in api_stage.lower()  # docs/05: api không chứa LibreOffice
    assert "libreoffice" in worker_stage.lower()


def test_role_db_tach_rieng(services: dict[str, dict[str, Any]]) -> None:
    # DEC-061: api/worker dùng role ứng dụng; chỉ api có URL role chủ sở hữu (chạy migration)
    for name in ("api", "worker"):
        assert "//dauthau_app:" in services[name]["environment"]["DATABASE_URL"]
    assert "//dauthau:" in services["api"]["environment"]["MIGRATION_DATABASE_URL"]
    assert not services["worker"]["environment"]["MIGRATION_DATABASE_URL"]
    assert "./initdb:/docker-entrypoint-initdb.d:ro" in services["postgres"]["volumes"]


def test_compose_test_chi_mo_localhost() -> None:
    svcs = _compose("docker-compose.test.yml")["services"]
    assert "127.0.0.1:55432:5432" in svcs["postgres"]["ports"]  # docs/15
    for svc in svcs.values():
        for port in svc.get("ports", []):
            assert port.startswith("127.0.0.1:"), port
        assert "mem_limit" in svc


def _env_keys(text: str) -> list[str]:
    keys = []
    for raw in text.splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            keys.append(line.partition("=")[0])
    return keys


def test_env_example_khop_docs10() -> None:
    docs = (DOCS / "10-env-and-security.md").read_text(encoding="utf-8")
    block = re.search(r"```dotenv\n(.*?)```", docs, re.S)
    assert block
    example = _env_keys((DEPLOY / ".env.example").read_text(encoding="utf-8"))
    assert len(example) == len(set(example)), "biến trùng trong .env.example"
    assert set(example) == set(_env_keys(block.group(1))) | {"POSTGRES_PASSWORD", "APP_DB_PASSWORD"}


def test_env_example_khong_co_chu_thich_cuoi_dong() -> None:
    # compose đọc `KEY=   # ghi chú` thành giá trị "# ghi chú" → LLM_EXTRA_BODY_JSON hỏng khi khởi động
    for raw in (DEPLOY / ".env.example").read_text(encoding="utf-8").splitlines():
        if raw.strip() and not raw.lstrip().startswith("#"):
            assert "#" not in raw.partition("=")[2], raw
