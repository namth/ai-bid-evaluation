"""DEC-047: hook chặn file dữ liệu/bí mật trên repo public."""

from __future__ import annotations

import importlib.util
from types import ModuleType

import pytest

from tests.conftest import REPO_ROOT


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_data_files", REPO_ROOT / "tools/check_data_files.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load()


@pytest.mark.parametrize(
    "path",
    [
        "File danh gia mau.xlsx",
        "samples/hoso-that.pdf",
        "data/uploads/a/b.pdf",
        "docs/bao-cao.xlsx",
        "backend/app/x.dump",
        ".env",
        "deploy/.env",
        ".env.production",
        "handoff/README.md",
        "scripts/handoff.py",
        "AGENTS.md",
    ],
)
def test_chan(path: str) -> None:
    assert mod.reason(path) is not None


@pytest.mark.parametrize(
    "path",
    [
        "samples/README.md",
        "samples/mau-an-danh.xlsx",
        "backend/tests/fixtures/hoso-500-trang.pdf",
        "deploy/.env.example",
        "backend/app/scripts/bootstrap_admin.py",
        "docs/14-decisions.md",
        "prototype/scr-05.html",
    ],
)
def test_cho_phep(path: str) -> None:
    assert mod.reason(path) is None


def test_main_tra_ma_loi() -> None:
    assert mod.main(["docs/05-architecture.md"]) == 0
    assert mod.main(["docs/05-architecture.md", "samples/x.pdf"]) == 1
