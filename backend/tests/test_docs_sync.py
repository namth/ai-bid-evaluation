"""TASK-030: docs là chuẩn duy nhất (DEC-015) — đỏ khi code có thứ mà docs chưa ghi.

Kiểm: route `/api/v1` ↔ bảng endpoint docs/07; bảng SQLAlchemy ↔ mục `### <bảng>` docs/06; biến Settings ↔
docs/10 và `deploy/.env.example`; DEC-NNN / TASK-NNN nhắc trong code ↔ docs/14 / docs/11.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from app.core.config import Settings
from app.main import create_app
from app.models import Base

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
CODE_DIRS = [ROOT / "backend" / d for d in ("app", "eval", "tests", "alembic")] + [ROOT / "deploy"]
PREFIX = "/api/v1"


def _doc(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def _norm_path(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", path.rstrip("/")) or "/"


def _documented_routes() -> set[tuple[str, str]]:
    """Các dòng bảng `| GET/POST | `/path` | …` của docs/07 → {(method, path chuẩn hoá)}."""
    out: set[tuple[str, str]] = set()
    for m in re.finditer(r"^\|\s*([A-Z/ ]+?)\s*\|\s*`([^`]+)`", _doc("07-api-contracts.md"), re.M):
        methods, path = m.group(1), m.group(2)
        path = path.split("?")[0]
        if path.startswith(PREFIX):
            path = path[len(PREFIX) :]
        for meth in methods.split("/"):
            out.add((meth.strip(), _norm_path(path)))
    return out


def _code_routes(settings: Settings) -> set[tuple[str, str]]:
    """Lấy từ OpenAPI (FastAPI ≥ 0.16x nạp router con lười nên `app.routes` không liệt kê đủ)."""
    out: set[tuple[str, str]] = set()
    for path, ops in create_app(settings).openapi()["paths"].items():
        if not path.startswith(PREFIX):
            continue
        for meth in ops:
            if meth.upper() not in {"HEAD", "OPTIONS"}:
                out.add((meth.upper(), _norm_path(path[len(PREFIX) :])))
    return out


def test_moi_route_co_trong_docs07(make_settings: Callable[..., Settings]) -> None:
    missing = sorted(_code_routes(make_settings()) - _documented_routes())
    assert not missing, f"Route có trong code nhưng docs/07 chưa có: {missing}"


def test_moi_bang_co_trong_docs06() -> None:
    documented = set(re.findall(r"^### (\w+)", _doc("06-database-schema.md"), re.M))
    missing = sorted(set(Base.metadata.tables) - documented)
    assert not missing, f"Bảng có trong models nhưng docs/06 chưa có mục '### <bảng>': {missing}"


@pytest.mark.parametrize("source", ["docs/10-env-and-security.md", "deploy/.env.example"])
def test_moi_bien_env_co_trong_docs(source: str) -> None:
    text = (ROOT / source).read_text(encoding="utf-8")
    present = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", text, re.M))
    missing = sorted(set(Settings.model_fields) - present)
    assert not missing, f"Biến Settings chưa có trong {source}: {missing}"


def _code_mentions(pattern: str) -> dict[str, list[str]]:
    rx = re.compile(pattern)
    found: dict[str, list[str]] = {}
    for d in CODE_DIRS:
        for p in d.rglob("*"):
            if not p.is_file() or "__pycache__" in p.parts or p.suffix in {".pyc", ".dump"}:
                continue
            if p.name == ".env" or (p.name.startswith(".env.") and p.name != ".env.example"):
                continue  # không đọc file bí mật
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for ident in set(rx.findall(text)):
                found.setdefault(ident, []).append(str(p.relative_to(ROOT)))
    return found


def _missing(pattern: str, doc: str, defined: str) -> list[str]:
    known = set(re.findall(defined, _doc(doc), re.M))
    return sorted(f"{k} ({v[0]})" for k, v in _code_mentions(pattern).items() if k not in known)


def test_dec_nhac_trong_code_co_trong_docs14() -> None:
    missing = _missing(r"\bDEC-\d{3}\b", "14-decisions.md", r"^\|\s*(DEC-\d{3})\s*\|")
    assert not missing, f"DEC nhắc trong code nhưng docs/14 chưa có: {missing}"


def test_task_nhac_trong_code_co_trong_docs11() -> None:
    missing = _missing(r"\bTASK-\d{3}\b", "11-tasks.md", r"^\|\s*(TASK-\d{3})\s*\|")
    assert not missing, f"TASK nhắc trong code nhưng docs/11 chưa có: {missing}"


def test_bo_kiem_bat_duoc_lech(make_settings: Callable[..., Settings]) -> None:
    """Tự kiểm: bộ đọc docs không rỗng và thật sự phân biệt có/không."""
    assert ("GET", "/auth/me") in _documented_routes()
    assert ("GET", "/khong-ton-tai") not in _documented_routes()
    assert len(_code_routes(make_settings())) > 20
    fake = "DEC-" + "999"  # ghép chuỗi để chính file này không bị coi là nhắc DEC lạ
    assert fake not in set(re.findall(r"^\|\s*(DEC-\d{3})\s*\|", _doc("14-decisions.md"), re.M))
